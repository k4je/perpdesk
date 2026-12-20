"""Quantitative TA, L2 order book liquidity, OI crowding, risk sizing, and fill rollup engine."""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo


def ema_series(values: list[float], period: int) -> list[float]:
    if not values or period <= 0:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def rsi_value(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + l) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def atr_value(candles: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        prev_c = float(candles[i - 1]["c"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def find_swing_levels(candles: list[dict[str, Any]], lookback: int = 2, max_levels: int = 4) -> dict[str, list[float]]:
    """Find recent structural swing highs and swing lows from OHLC candles."""
    highs: list[float] = []
    lows: list[float] = []
    n = len(candles)
    if n < lookback * 2 + 1:
        return {"swing_highs": [], "swing_lows": []}

    for i in range(n - 1 - lookback, lookback - 1, -1):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        window = candles[i - lookback : i + lookback + 1]
        if all(h >= float(c["h"]) for c in window):
            if not highs or all(abs(h - x) / max(h, 1e-12) > 0.003 for x in highs):
                highs.append(h)
        if all(l <= float(c["l"]) for c in window):
            if not lows or all(abs(l - x) / max(l, 1e-12) > 0.003 for x in lows):
                lows.append(l)
        if len(highs) >= max_levels and len(lows) >= max_levels:
            break

    return {
        "swing_highs": [round_px(x) for x in highs[:max_levels]],
        "swing_lows": [round_px(x) for x in lows[:max_levels]],
    }


def analyze_timeframe(candles: list[dict[str, Any]], label: str) -> dict[str, Any]:
    if not candles:
        return {"timeframe": label, "available": False}
    closes = [float(c["c"]) for c in candles]
    highs = [float(c["h"]) for c in candles]
    lows = [float(c["l"]) for c in candles]
    last = closes[-1]

    e20 = ema_series(closes, 20)[-1] if len(closes) >= 20 else None
    e50 = ema_series(closes, 50)[-1] if len(closes) >= 50 else None
    e200 = ema_series(closes, 200)[-1] if len(closes) >= 200 else None
    rsi14 = rsi_value(closes, 14)
    atr14 = atr_value(candles, 14)

    trend = "mixed"
    if e20 is not None and e50 is not None:
        if last > e20 > e50:
            trend = "up"
        elif last < e20 < e50:
            trend = "down"
        elif last > e50 and last < e20:
            trend = "pullback_in_uptrend"
        elif last < e50 and last > e20:
            trend = "bounce_in_downtrend"

    ext_atr = None
    if e20 is not None and atr14 and atr14 > 0:
        ext_atr = round((last - e20) / atr14, 2)

    recent_slice = candles[-20:] if len(candles) >= 20 else candles
    r_high = max(float(c["h"]) for c in recent_slice)
    r_low = min(float(c["l"]) for c in recent_slice)
    range_pos_pct = round(((last - r_low) / (r_high - r_low)) * 100.0, 1) if r_high > r_low else 50.0

    swings = find_swing_levels(candles[-60:], lookback=2, max_levels=3)
    # Nearest levels above and below current price
    res_above = sorted([x for x in swings["swing_highs"] if x > last])[:3]
    sup_below = sorted([x for x in swings["swing_lows"] if x < last], reverse=True)[:3]

    return {
        "timeframe": label,
        "available": True,
        "close": round_px(last),
        "trend": trend,
        "ema20": round_px(e20) if e20 is not None else None,
        "ema50": round_px(e50) if e50 is not None else None,
        "ema200": round_px(e200) if e200 is not None else None,
        "rsi14": rsi14,
        "atr14": round_px(atr14) if atr14 is not None else None,
        "atr_pct": round((atr14 / last) * 100.0, 2) if atr14 and last > 0 else None,
        "dist_from_ema20_atrs": ext_atr,
        "recent_high": round_px(r_high),
        "recent_low": round_px(r_low),
        "range_position_pct": range_pos_pct,
        "resistance_above": res_above,
        "support_below": sup_below,
    }


def analyze_l2_book(
    book: dict[str, Any],
    *,
    wide_book: dict[str, Any] | None = None,
    test_notional_usd: float = 1500.0,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyze Hyperliquid L2 order book for spread, depth, walls, imbalance, and slippage."""
    levels = (book or {}).get("levels") or []
    if len(levels) < 2 or not levels[0] or not levels[1]:
        return {"available": False, "gate_status": "warn", "gate_note": "Order book unavailable"}

    bids = [(float(x["px"]), float(x["sz"])) for x in levels[0] if float(x["sz"]) > 0]
    asks = [(float(x["px"]), float(x["sz"])) for x in levels[1] if float(x["sz"]) > 0]
    if not bids or not asks:
        return {"available": False, "gate_status": "warn", "gate_note": "Order book empty"}

    best_bid = bids[0][0]
    best_ask = asks[0][0]
    mid = (best_bid + best_ask) / 2.0
    spread_bps = round(((best_ask - best_bid) / mid) * 10000.0, 2) if mid > 0 else 0.0

    # Use aggregated wide book if provided for ±1%/±2% depth & macro walls
    w_levels = (wide_book or {}).get("levels") or []
    w_bids = [(float(x["px"]), float(x["sz"])) for x in w_levels[0]] if len(w_levels) >= 2 and w_levels[0] else bids
    w_asks = [(float(x["px"]), float(x["sz"])) for x in w_levels[1]] if len(w_levels) >= 2 and w_levels[1] else asks

    def depth_within(side_levels: list[tuple[float, float]], pct: float, is_bid: bool) -> float:
        total = 0.0
        for px, sz in side_levels:
            dist = (mid - px) / mid if is_bid else (px - mid) / mid
            if 0 <= dist <= pct:
                total += px * sz
        return round(total, 2)

    bid_depth_1pct = max(depth_within(bids, 0.01, True), depth_within(w_bids, 0.01, True))
    ask_depth_1pct = max(depth_within(asks, 0.01, False), depth_within(w_asks, 0.01, False))
    bid_depth_2pct = max(depth_within(bids, 0.02, True), depth_within(w_bids, 0.02, True))
    ask_depth_2pct = max(depth_within(asks, 0.02, False), depth_within(w_asks, 0.02, False))

    imbalance_1pct = (
        round(bid_depth_1pct / ask_depth_1pct, 2)
        if ask_depth_1pct > 0
        else (9.99 if bid_depth_1pct > 0 else 1.0)
    )

    def top_walls(side_levels: list[tuple[float, float]], is_bid: bool) -> list[dict[str, Any]]:
        ranked = sorted(
            [
                {
                    "px": round_px(px),
                    "usd": round(px * sz, 0),
                    "dist_pct": round(((px - mid) / mid) * 100.0, 2),
                }
                for px, sz in side_levels
                if abs(px - mid) / mid <= 0.08
            ],
            key=lambda x: x["usd"],
            reverse=True,
        )
        return ranked[:3]

    def estimate_slippage_bps(side_levels: list[tuple[float, float]], notional: float, is_buy: bool) -> float:
        remaining = notional
        cost = 0.0
        qty = 0.0
        for px, sz in side_levels:
            lvl_usd = px * sz
            take_usd = min(remaining, lvl_usd)
            take_qty = take_usd / px if px > 0 else 0.0
            cost += take_usd
            qty += take_qty
            remaining -= take_usd
            if remaining <= 1e-6:
                break
        if qty <= 0 or mid <= 0:
            return 999.0
        avg_px = cost / qty
        slip = ((avg_px - mid) / mid) * 10000.0 if is_buy else ((mid - avg_px) / mid) * 10000.0
        return round(max(slip, 0.0), 2)

    buy_slip_bps = estimate_slippage_bps(asks, test_notional_usd, True)
    sell_slip_bps = estimate_slippage_bps(bids, test_notional_usd, False)

    min_side_1pct = min(bid_depth_1pct, ask_depth_1pct)
    max_spread = float((rules or {}).get("max_spread_bps", 15.0))
    min_depth = float((rules or {}).get("min_depth_1pct_usd", 25000.0))
    gate_enabled = bool((rules or {}).get("liquidity_gate_enabled", True))

    issues = []
    if spread_bps > max_spread:
        issues.append(f"spread {spread_bps} bps > {max_spread} bps cap")
    if min_side_1pct < min_depth:
        issues.append(f"thin ±1% depth (${min_side_1pct:,.0f} < ${min_depth:,.0f})")

    if not issues:
        gate_status = "pass"
        gate_note = "Liquid book"
    elif gate_enabled:
        gate_status = "fail"
        gate_note = "; ".join(issues)
    else:
        gate_status = "warn"
        gate_note = "; ".join(issues)

    return {
        "available": True,
        "best_bid": round_px(best_bid),
        "best_ask": round_px(best_ask),
        "mid": round_px(mid),
        "spread_bps": spread_bps,
        "bid_depth_1pct_usd": bid_depth_1pct,
        "ask_depth_1pct_usd": ask_depth_1pct,
        "bid_depth_2pct_usd": bid_depth_2pct,
        "ask_depth_2pct_usd": ask_depth_2pct,
        "bid_ask_imbalance_1pct": imbalance_1pct,
        "est_buy_slippage_bps": buy_slip_bps,
        "est_sell_slippage_bps": sell_slip_bps,
        "top_bid_walls": top_walls(w_bids, True),
        "top_ask_walls": top_walls(w_asks, False),
        "gate_status": gate_status,
        "gate_note": gate_note,
    }


def analyze_crowding(
    *,
    funding_annual_pct: float,
    oi_usd: float,
    oi_4h_ago_usd: float | None,
    oi_24h_ago_usd: float | None,
    cross_venue_funding: dict[str, float] | None = None,
) -> dict[str, Any]:
    oi_4h_pct = (
        round(((oi_usd - oi_4h_ago_usd) / oi_4h_ago_usd) * 100.0, 2)
        if oi_4h_ago_usd and oi_4h_ago_usd > 0
        else None
    )
    oi_24h_pct = (
        round(((oi_usd - oi_24h_ago_usd) / oi_24h_ago_usd) * 100.0, 2)
        if oi_24h_ago_usd and oi_24h_ago_usd > 0
        else None
    )

    signal = "neutral"
    if funding_annual_pct >= 40.0 and (oi_24h_pct is None or oi_24h_pct > 5.0):
        signal = "crowded_long_caution"
    elif funding_annual_pct <= -25.0:
        signal = "crowded_short_squeeze_risk"
    elif oi_24h_pct is not None and oi_24h_pct <= -8.0 and funding_annual_pct < 15.0:
        signal = "oi_flushed_clean"
    elif oi_4h_pct is not None and oi_4h_pct >= 12.0:
        signal = "rapid_oi_buildup"

    return {
        "oi_usd": round(oi_usd, 2),
        "oi_change_4h_pct": oi_4h_pct,
        "oi_change_24h_pct": oi_24h_pct,
        "hl_funding_annual_pct": round(funding_annual_pct, 2),
        "cross_venue_funding_annual_pct": cross_venue_funding or {},
        "crowding_signal": signal,
    }


def calculate_position_sizing(
    *,
    account_value_usd: float,
    side: str,
    entry_px: float,
    stop_px: float,
    tp1_px: float | None,
    tp2_px: float | None,
    add_px: float | None,
    risk_pct: float,
    max_leverage: float,
    sz_decimals: int,
    funding_hourly: float,
    atr_1h: float | None,
    rules: dict[str, Any],
) -> dict[str, Any]:
    """Size single-entry or 2-tranche scaled entry from exact 1R dollar risk."""
    side_l = side.strip().lower()
    if side_l not in ("long", "short"):
        raise ValueError("side must be 'long' or 'short'")
    if entry_px <= 0 or stop_px <= 0:
        raise ValueError("entry_px and stop_px must be positive")
    if side_l == "long" and stop_px >= entry_px:
        raise ValueError("For a long, stop_px must be below entry_px")
    if side_l == "short" and stop_px <= entry_px:
        raise ValueError("For a short, stop_px must be above entry_px")

    risk_usd = round(account_value_usd * (risk_pct / 100.0), 2)
    stop_dist = abs(entry_px - stop_px)
    stop_dist_pct = round((stop_dist / entry_px) * 100.0, 2)

    warnings: list[str] = []
    min_atr_mult = float(rules.get("min_stop_atr_mult", 0.75))
    if atr_1h and atr_1h > 0 and stop_dist < atr_1h * min_atr_mult:
        warnings.append(
            f"Tight stop: distance {round_px(stop_dist)} is under {min_atr_mult}x 1h ATR ({round_px(atr_1h)}) — high wick risk."
        )

    # Single entry sizing (0 = no custom cap; use Hyperliquid's live maxLeverage)
    pref_max_lev = float(rules.get("preferred_max_leverage") or 0.0)
    effective_max_lev = min(max(max_leverage, 1.0), pref_max_lev) if pref_max_lev > 0 else max(max_leverage, 1.0)
    raw_size = risk_usd / stop_dist if stop_dist > 0 else 0.0
    max_notional_allowed = account_value_usd * effective_max_lev
    capped_by_lev = False
    if raw_size * entry_px > max_notional_allowed * 0.98:
        raw_size = (max_notional_allowed * 0.98) / entry_px
        capped_by_lev = True
        if pref_max_lev > 0 and pref_max_lev < max_leverage:
            warnings.append(
                f"Size capped at {effective_max_lev:g}x custom max leverage (HL allows {max_leverage:g}x)."
            )
        else:
            warnings.append(f"Size capped at Hyperliquid maxLeverage ({max_leverage:g}x).")

    size = round_sz(raw_size, sz_decimals)
    notional = round(size * entry_px, 2)
    actual_risk_usd = round(size * stop_dist, 2)
    eff_leverage = round(notional / account_value_usd, 2) if account_value_usd > 0 else 0.0

    # Scaled 2-tranche sizing (starter + add-lower, combined risk STILL = 1R!)
    scaled_plan: dict[str, Any] | None = None
    if add_px is not None and add_px > 0:
        valid_add = (
            (side_l == "long" and stop_px < add_px < entry_px)
            or (side_l == "short" and entry_px < add_px < stop_px)
        )
        if valid_add:
            w1 = float(rules.get("starter_tranche_pct", 60)) / 100.0
            w2 = max(0.0, 1.0 - w1)
            avg_px = w1 * entry_px + w2 * add_px
            avg_stop_dist = abs(avg_px - stop_px)
            total_scaled_raw = risk_usd / avg_stop_dist if avg_stop_dist > 0 else 0.0
            if total_scaled_raw * avg_px > max_notional_allowed * 0.98:
                total_scaled_raw = (max_notional_allowed * 0.98) / avg_px
            t1_sz = round_sz(total_scaled_raw * w1, sz_decimals)
            t2_sz = round_sz(total_scaled_raw * w2, sz_decimals)
            tot_sz = round_sz(t1_sz + t2_sz, sz_decimals)
            actual_avg = (
                (t1_sz * entry_px + t2_sz * add_px) / tot_sz if tot_sz > 0 else avg_px
            )
            scaled_plan = {
                "starter_px": round_px(entry_px),
                "starter_size": t1_sz,
                "starter_notional_usd": round(t1_sz * entry_px, 2),
                "add_px": round_px(add_px),
                "add_size": t2_sz,
                "add_notional_usd": round(t2_sz * add_px, 2),
                "combined_size": tot_sz,
                "blended_avg_px": round_px(actual_avg),
                "combined_risk_usd": round(tot_sz * abs(actual_avg - stop_px), 2),
                "combined_eff_leverage": round((tot_sz * actual_avg) / account_value_usd, 2)
                if account_value_usd > 0
                else 0.0,
            }

    # R-multiple checks for TP1 / TP2
    tp1_r = (
        round(abs(tp1_px - entry_px) / stop_dist, 2)
        if tp1_px and ((side_l == "long" and tp1_px > entry_px) or (side_l == "short" and tp1_px < entry_px))
        else None
    )
    tp2_r = (
        round(abs(tp2_px - entry_px) / stop_dist, 2)
        if tp2_px and ((side_l == "long" and tp2_px > entry_px) or (side_l == "short" and tp2_px < entry_px))
        else None
    )
    ref_tp1 = round_px(entry_px + (1 if side_l == "long" else -1) * stop_dist * float(rules.get("tp1_r_reference", 1.5)))
    ref_tp2 = round_px(entry_px + (1 if side_l == "long" else -1) * stop_dist * float(rules.get("tp2_r_reference", 2.5)))

    # Funding projection (positive funding = longs pay shorts)
    annual_pct = round(funding_hourly * 876000.0, 2)
    daily_funding_usd = round(notional * funding_hourly * 24.0 * (-1.0 if side_l == "long" else 1.0), 2)
    three_day_funding_usd = round(daily_funding_usd * 3.0, 2)
    paying = (funding_hourly > 0 and side_l == "long") or (funding_hourly < 0 and side_l == "short")
    expected_profit_usd = round(actual_risk_usd * (tp2_r or 2.5), 2)
    max_fund_pct = float(rules.get("max_funding_profit_pct", 25.0))
    if paying and expected_profit_usd > 0 and abs(three_day_funding_usd) / expected_profit_usd * 100.0 > max_fund_pct:
        warnings.append(
            f"High funding drag: ~${abs(three_day_funding_usd):.2f} over 3d ({annual_pct}%/yr) exceeds {max_fund_pct:.0f}% of target profit."
        )

    return {
        "entry_px": round_px(entry_px),
        "stop_px": round_px(stop_px),
        "stop_distance_pct": stop_dist_pct,
        "recommended_size": size,
        "notional_usd": notional,
        "effective_leverage": eff_leverage,
        "effective_max_leverage": effective_max_lev,
        "hl_max_leverage": max_leverage,
        "capped_by_max_leverage": capped_by_lev,
        "planned_risk_usd": actual_risk_usd,
        "planned_risk_pct": round((actual_risk_usd / account_value_usd) * 100.0, 2) if account_value_usd > 0 else risk_pct,
        "tp1_px": round_px(tp1_px) if tp1_px else ref_tp1,
        "tp1_r": tp1_r if tp1_r is not None else float(rules.get("tp1_r_reference", 1.5)),
        "tp2_px": round_px(tp2_px) if tp2_px else ref_tp2,
        "tp2_r": tp2_r if tp2_r is not None else float(rules.get("tp2_r_reference", 2.5)),
        "reference_tp1_px": ref_tp1,
        "reference_tp2_px": ref_tp2,
        "scaled_plan": scaled_plan,
        "funding": {
            "annual_pct": annual_pct,
            "direction": "paying" if paying else "earning",
            "daily_usd": daily_funding_usd,
            "three_day_usd": three_day_funding_usd,
        },
        "warnings": warnings,
    }


def rollup_closed_trades(
    fills: list[dict[str, Any]],
    funding_events: list[dict[str, Any]],
    *,
    tz_name: str = "America/New_York",
    min_end_ts_ms: int = 0,
) -> list[dict[str, Any]]:
    """Group Hyperliquid perp fills into whole closed trades (open -> flat, splitting flips).

    Excludes spot fills ('@', '/') and HIP-4 outcome fills ('#', '+').
    """
    tz = ZoneInfo(tz_name)
    perp_fills = []
    for f in fills or []:
        coin = str(f.get("coin") or "")
        if not coin or coin.startswith(("@", "#", "+")) or "/" in coin:
            continue
        perp_fills.append(f)

    # Chronological sort by time, then tid/oid
    perp_fills.sort(key=lambda x: (int(x.get("time") or 0), int(x.get("tid") or 0)))

    # Group by coin
    by_coin: dict[str, list[dict[str, Any]]] = {}
    for f in perp_fills:
        by_coin.setdefault(str(f["coin"]), []).append(f)

    # Index funding by coin
    funding_by_coin: dict[str, list[tuple[int, float]]] = {}
    for ev in funding_events or []:
        delta = ev.get("delta") or {}
        if delta.get("type") != "funding":
            continue
        c = str(delta.get("coin") or "")
        ts = int(ev.get("time") or 0)
        usdc = float(delta.get("usdc") or 0.0)
        if c:
            funding_by_coin.setdefault(c, []).append((ts, usdc))

    closed_trades: list[dict[str, Any]] = []

    for coin, cfills in by_coin.items():
        dex = coin.split(":", 1)[0].lower() if ":" in coin else ""
        pos = 0.0
        cur: dict[str, Any] | None = None

        def start_trade(ts: int, direction: str, sz: float, px: float, fee: float) -> dict[str, Any]:
            return {
                "coin": coin,
                "dex": dex,
                "direction": direction,
                "start_ts_ms": ts,
                "end_ts_ms": ts,
                "entry_qty": sz,
                "entry_notional": sz * px,
                "exit_qty": 0.0,
                "exit_notional": 0.0,
                "max_size": sz,
                "closed_pnl": 0.0,
                "fees": fee,
                "entry_prices": [px],
            }

        def finalize_trade(tr: dict[str, Any]) -> None:
            if tr["end_ts_ms"] < min_end_ts_ms:
                return
            entry_avg = tr["entry_notional"] / tr["entry_qty"] if tr["entry_qty"] > 0 else 0.0
            exit_avg = tr["exit_notional"] / tr["exit_qty"] if tr["exit_qty"] > 0 else 0.0
            net_ex = round(tr["closed_pnl"] - tr["fees"], 2)
            # Sum funding strictly inside trade window
            fund = sum(
                usdc
                for ts_f, usdc in funding_by_coin.get(coin, [])
                if tr["start_ts_ms"] <= ts_f <= tr["end_ts_ms"]
            )
            fund = round(fund, 2)
            net_incl = round(net_ex + fund, 2)
            hold_h = round(max((tr["end_ts_ms"] - tr["start_ts_ms"]) / 3600000.0, 0.0), 1)

            # Detect averaging into a loser: multiple entries where later entry was at worse price and trade lost money
            e_prices = tr["entry_prices"]
            avg_down = False
            if len(e_prices) > 1 and net_ex < 0:
                if tr["direction"] == "Long" and any(p < e_prices[0] * 0.999 for p in e_prices[1:]):
                    avg_down = True
                elif tr["direction"] == "Short" and any(p > e_prices[0] * 1.001 for p in e_prices[1:]):
                    avg_down = True

            start_dt = datetime.fromtimestamp(tr["start_ts_ms"] / 1000.0, tz=timezone.utc).astimezone(tz)
            end_dt = datetime.fromtimestamp(tr["end_ts_ms"] / 1000.0, tz=timezone.utc).astimezone(tz)
            key_raw = f"{coin}|{tr['direction']}|{tr['start_ts_ms']}|{tr['end_ts_ms']}"
            trade_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:24]

            closed_trades.append(
                {
                    "trade_key": trade_key,
                    "coin": coin,
                    "dex": dex,
                    "direction": tr["direction"],
                    "start_ts_ms": tr["start_ts_ms"],
                    "end_ts_ms": tr["end_ts_ms"],
                    "start_et": start_dt.strftime("%Y-%m-%d %H:%M"),
                    "end_et": end_dt.strftime("%Y-%m-%d %H:%M"),
                    "entry_avg": round_px(entry_avg),
                    "exit_avg": round_px(exit_avg),
                    "max_size": round(tr["max_size"], 6),
                    "hold_hours": hold_h,
                    "net_ex_funding": net_ex,
                    "funding": fund,
                    "net_incl_funding": net_incl,
                    "fees": round(tr["fees"], 2),
                    "entry_fills_count": len(e_prices),
                    "averaged_into_loss": avg_down,
                }
            )

        for f in cfills:
            ts = int(f.get("time") or 0)
            sz = float(f.get("sz") or 0.0)
            px = float(f.get("px") or 0.0)
            fee = float(f.get("fee") or 0.0)
            closed_pnl = float(f.get("closedPnl") or 0.0)
            side_code = str(f.get("side") or "").upper()  # 'B' = buy, 'A' = ask/sell
            if sz <= 0 or side_code not in ("B", "A"):
                continue

            signed_delta = sz if side_code == "B" else -sz
            start_pos_field = f.get("startPosition")
            if cur is None and start_pos_field is not None:
                # Re-anchor if historical startPosition is non-zero before our fetch window
                sp = float(start_pos_field)
                if abs(sp) > 1e-9 and abs(pos) < 1e-9:
                    pos = sp
                    cur = start_trade(ts, "Long" if sp > 0 else "Short", abs(sp), px, 0.0)

            new_pos = pos + signed_delta
            if abs(new_pos) < 1e-9:
                new_pos = 0.0

            if cur is None:
                # Opening from flat
                direction = "Long" if signed_delta > 0 else "Short"
                cur = start_trade(ts, direction, sz, px, fee)
                pos = new_pos
                continue

            same_dir = (pos > 0 and signed_delta > 0) or (pos < 0 and signed_delta < 0)
            if same_dir:
                # Adding to position
                cur["entry_qty"] += sz
                cur["entry_notional"] += sz * px
                cur["fees"] += fee
                cur["closed_pnl"] += closed_pnl
                cur["max_size"] = max(cur["max_size"], abs(new_pos))
                cur["entry_prices"].append(px)
                cur["end_ts_ms"] = ts
                pos = new_pos
            else:
                # Closing or flipping
                close_qty = min(abs(pos), sz)
                open_qty = max(0.0, sz - close_qty)
                close_fee = fee * (close_qty / sz) if sz > 0 else fee
                open_fee = fee - close_fee

                cur["exit_qty"] += close_qty
                cur["exit_notional"] += close_qty * px
                cur["fees"] += close_fee
                cur["closed_pnl"] += closed_pnl
                cur["end_ts_ms"] = ts

                if abs(new_pos) < 1e-9:
                    finalize_trade(cur)
                    cur = None
                    pos = 0.0
                elif open_qty > 1e-9:
                    # Position flipped cleanly into opposite direction
                    finalize_trade(cur)
                    new_dir = "Long" if new_pos > 0 else "Short"
                    cur = start_trade(ts, new_dir, open_qty, px, open_fee)
                    pos = new_pos
                else:
                    # Partial trim, still open
                    pos = new_pos

    closed_trades.sort(key=lambda x: x["end_ts_ms"], reverse=True)
    return closed_trades


def round_px(val: float | None) -> float:
    if val is None or not math.isfinite(val):
        return 0.0
    av = abs(val)
    if av >= 1000:
        return round(val, 2)
    if av >= 10:
        return round(val, 3)
    if av >= 1:
        return round(val, 4)
    if av >= 0.01:
        return round(val, 5)
    return round(val, 6)


def round_sz(val: float, sz_decimals: int) -> float:
    if val <= 0 or not math.isfinite(val):
        return 0.0
    dec = max(0, min(int(sz_decimals), 6))
    return round(val, dec)
