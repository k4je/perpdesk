"""Core business logic for Perp Desk (control panel, TA/liquidity brief, wallet monitor, journal)."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from perpdesk.analytics import (
    analyze_crowding,
    analyze_l2_book,
    analyze_timeframe,
    calculate_position_sizing,
    rollup_closed_trades,
    round_px,
)
from perpdesk.config import Settings
from perpdesk.db import CATEGORIES, EXECUTION_TAGS, TOKEN_TIERS, Database, normalize_source_urls
from perpdesk.hyperliquid import HyperliquidClient, HyperliquidError, parse_coin_dex
from perpdesk.webhooks import post_webhook

log = logging.getLogger("perpdesk.service")


class ValidationError(ValueError):
    pass


class NotFoundError(KeyError):
    pass


def _decode_hip4_outcome(outcome_obj: dict[str, Any] | None, side_idx: int, encoding: str) -> tuple[str, str, str]:
    """Decode Hyperliquid HIP-4 outcomeMeta entry into (market_title, side_label, detail_note)."""
    default_side = "Yes" if side_idx == 0 else "No"
    if not outcome_obj:
        return f"HIP-4 #{encoding}", default_side, ""

    raw_name = str(outcome_obj.get("name") or "").strip()
    raw_desc = str(outcome_obj.get("description") or "").strip()

    kv: dict[str, str] = {}
    if "|" in raw_desc and ":" in raw_desc:
        for part in raw_desc.split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                kv[k.strip()] = v.strip()

    def fill_template(tmpl: str) -> str:
        s = tmpl[len("template:"):] if tmpl.startswith("template:") else tmpl
        return re.sub(r"\{([A-Za-z0-9_]+)\}", lambda m: kv.get(m.group(1), m.group(0)), s).strip()

    side_specs = outcome_obj.get("sideSpecs") or []
    side_label = default_side
    if 0 <= side_idx < len(side_specs):
        raw_side = str((side_specs[side_idx] or {}).get("name") or "").strip()
        if raw_side:
            side_label = fill_template(raw_side)

    detail = ""
    if raw_name.startswith("template:") and (kv.get("participantA") or kv.get("shortNameA")):
        prefix = kv.get("competition") or kv.get("sport") or ""
        a = kv.get("participantA") or kv.get("shortNameA") or ""
        b = kv.get("participantB") or kv.get("shortNameB") or ""
        matchup = f"{a} vs {b}".strip()
        market = f"{prefix}: {matchup}" if prefix else matchup
        sched = kv.get("scheduledStart") or ""
        if len(sched) >= 8 and sched[:8].isdigit():
            detail = f"{sched[:4]}-{sched[4:6]}-{sched[6:8]}"
    elif raw_name and not raw_name.startswith("template:"):
        market = fill_template(raw_name)
        if raw_desc and not kv:
            detail = raw_desc[:120]
    else:
        market = f"HIP-4 #{encoding}"

    return market, side_label, detail


class PerpDeskService:
    def __init__(self, db: Database, hl: HyperliquidClient, settings: Settings):
        self.db = db
        self.hl = hl
        self.settings = settings

    # --- Helpers ---

    def _is_xyz_offhours(self) -> bool:
        now_et = datetime.now(self.settings.tz)
        if now_et.weekday() >= 5:
            return True
        mins = now_et.hour * 60 + now_et.minute
        return mins < (9 * 60 + 30) or mins >= (16 * 60)

    def _tilt_status(self, account_value_usd: float) -> dict[str, Any]:
        rules = self.db.get_rules()
        recent = self.db.recent_stopouts_and_losses(hours=24)
        losses = [t for t in recent if float(t["net_ex_funding"]) < 0]
        net_24h = round(sum(float(t["net_incl_funding"]) for t in recent), 2)
        loss_pct_24h = (
            round((abs(min(net_24h, 0.0)) / account_value_usd) * 100.0, 2)
            if account_value_usd > 0
            else 0.0
        )

        stopout_threshold = int(rules.get("tilt_stopouts_24h", 2))
        loss_threshold = float(rules.get("tilt_loss_24h_pct", 5.0))
        cooldown_h = int(rules.get("same_coin_cooldown_hours", 12))
        now_ms = int(time.time() * 1000)

        recent_loss_coins = sorted(
            {
                t["coin"]
                for t in losses
                if cooldown_h > 0 and (now_ms - int(t["end_ts_ms"])) <= cooldown_h * 3600 * 1000
            }
        )

        reasons: list[str] = []
        if len(losses) >= stopout_threshold:
            reasons.append(f"{len(losses)} losing trades in last 24h (threshold {stopout_threshold})")
        if loss_pct_24h >= loss_threshold:
            reasons.append(f"24h drawdown {loss_pct_24h}% >= {loss_threshold}% threshold")

        manual_pause = bool(rules.get("manual_pause", False))
        warning_active = bool(reasons) and bool(rules.get("tilt_warning_enabled", True))
        halted = manual_pause or (bool(reasons) and bool(rules.get("tilt_hard_halt", False)))
        if manual_pause:
            reasons.insert(0, "Manual pause enabled in Rules & Risk")

        return {
            "halted": halted,
            "manual_pause": manual_pause,
            "warning_active": warning_active,
            "losses_24h": len(losses),
            "net_pnl_24h_usd": net_24h,
            "loss_pct_24h": loss_pct_24h,
            "cooldown_coins": recent_loss_coins,
            "reasons": reasons,
        }

    # --- Live User Book ---

    def get_live_book(self) -> dict[str, Any]:
        wallet = self.db.get_user_wallet()
        address = str(wallet.get("address") or "").strip()
        dexes = wallet.get("dexes") or ["", "xyz", "io"]
        if not address:
            tilt = self._tilt_status(0.0)
            return {
                "wallet_label": wallet.get("label") or "main-wallet",
                "wallet_address": "",
                "whole_account_usd": 0.0,
                "spot_usdc": 0.0,
                "spot_hype": 0.0,
                "hype_mid": 0.0,
                "open_positions": [],
                "open_positions_count": 0,
                "resting_entries": [],
                "hip4_outcomes": [],
                "hip4_total_value_usd": 0.0,
                "total_open_risk_usd": 0.0,
                "total_open_risk_pct": 0.0,
                "tilt": tilt,
                "unconfigured": True,
            }

        # Whole account value = spot USDC total + spot HYPE at mid (exclude MAX & HIP-4 outcomes; never add perp equity)
        spot = self.hl.get_spot_state(address)
        balances = spot.get("balances") or []
        usdc_total = 0.0
        hype_total = 0.0
        hip4_balances: dict[str, dict[str, float]] = {}
        for b in balances:
            raw_coin = str(b.get("coin") or "").strip()
            coin_u = raw_coin.upper()
            tot = float(b.get("total") or 0.0)
            if coin_u == "USDC":
                usdc_total += tot
            elif coin_u == "HYPE":
                hype_total += tot
            elif raw_coin.startswith("+") and raw_coin[1:].isdigit() and tot > 1e-12:
                hip4_balances[raw_coin[1:]] = {
                    "total": tot,
                    "hold": float(b.get("hold") or 0.0),
                    "entry_ntl": float(b.get("entryNtl") or 0.0),
                }

        mids: dict[str, float] | None = None
        hype_mid = 0.0
        if hype_total > 0:
            try:
                mids = self.hl.get_all_mids("")
                hype_mid = float(mids.get("HYPE") or 0.0)
            except Exception:
                hype_mid = 0.0
        whole_account_usd = round(usdc_total + hype_total * hype_mid, 2)

        positions: list[dict[str, Any]] = []
        resting_entries: list[dict[str, Any]] = []
        hip4_orders_by_enc: dict[str, list[dict[str, Any]]] = {}
        total_open_risk_usd = 0.0

        for dex in dexes:
            try:
                state = self.hl.get_perp_state(address, dex)
                orders = self.hl.get_open_orders(address, dex)
                universe, ctxs = self.hl.get_meta_and_asset_ctxs(dex)
                ctx_by_coin = {
                    str(m.get("name") or "").upper(): c for m, c in zip(universe, ctxs)
                }
            except Exception as e:
                log.warning("Failed reading dex '%s' for %s: %s", dex, address, e)
                continue

            # Index trigger stops/TPs by coin
            stops_by_coin: dict[str, list[dict[str, Any]]] = {}
            tps_by_coin: dict[str, list[dict[str, Any]]] = {}
            for o in orders:
                ocoin = str(o.get("coin") or "").strip()
                if ocoin.startswith("#") and ocoin[1:].isdigit():
                    if not dex:
                        hip4_orders_by_enc.setdefault(ocoin[1:], []).append(
                            {
                                "side": "Buy" if str(o.get("side") or "").upper() == "B" else "Sell",
                                "limit_px": round_px(float(o.get("limitPx") or 0.0)),
                                "size": float(o.get("sz") or 0.0),
                                "order_type": o.get("orderType") or "Limit",
                            }
                        )
                    continue
                if ocoin.startswith("@") or "/" in ocoin:
                    continue
                is_ro = bool(o.get("reduceOnly"))
                is_trig = bool(o.get("isTrigger"))
                otype = str(o.get("orderType") or "").lower()
                if is_ro and is_trig:
                    if "stop" in otype:
                        stops_by_coin.setdefault(ocoin.upper(), []).append(o)
                    elif "take profit" in otype or "tp" in otype:
                        tps_by_coin.setdefault(ocoin.upper(), []).append(o)
                elif not is_ro:
                    limit_px = float(o.get("limitPx") or 0.0)
                    size = float(o.get("sz") or 0.0)
                    ctx = ctx_by_coin.get(ocoin.upper()) or {}
                    raw_mark = float(ctx.get("markPx") or 0.0)
                    mark_px = round_px(raw_mark) if raw_mark > 0 else None
                    notional_usd = round(size * limit_px, 2) if (size > 0 and limit_px > 0) else 0.0
                    dist_pct = (
                        round(((limit_px - raw_mark) / raw_mark) * 100.0, 2)
                        if (raw_mark > 0 and limit_px > 0)
                        else None
                    )
                    resting_entries.append(
                        {
                            "coin": ocoin,
                            "dex": dex,
                            "side": "Long" if str(o.get("side") or "").upper() == "B" else "Short",
                            "limit_px": round_px(limit_px),
                            "size": size,
                            "order_type": o.get("orderType") or "Limit",
                            "mark_px": mark_px,
                            "notional_usd": notional_usd,
                            "dist_pct": dist_pct,
                        }
                    )

            for ap in state.get("assetPositions") or []:
                p = ap.get("position") or {}
                szi = float(p.get("szi") or 0.0)
                if abs(szi) < 1e-12:
                    continue
                coin = str(p.get("coin") or "")
                side = "Long" if szi > 0 else "Short"
                size = abs(szi)
                entry_px = float(p.get("entryPx") or 0.0)
                pos_val = abs(float(p.get("positionValue") or 0.0))
                upnl = float(p.get("unrealizedPnl") or 0.0)
                liq_px = float(p.get("liquidationPx") or 0.0) if p.get("liquidationPx") else None
                lev_obj = p.get("leverage") or {}
                lev_val = float(lev_obj.get("value") or 0.0)

                ctx = ctx_by_coin.get(coin.upper()) or {}
                mark_px = float(ctx.get("markPx") or entry_px)
                funding_hourly = float(ctx.get("funding") or 0.0)
                daily_funding_usd = round(
                    pos_val * funding_hourly * 24.0 * (-1.0 if side == "Long" else 1.0), 2
                )

                # Match real stop triggerPx
                coin_stops = stops_by_coin.get(coin.upper()) or []
                coin_tps = tps_by_coin.get(coin.upper()) or []
                stop_px = float(coin_stops[0].get("triggerPx") or 0.0) if coin_stops else None
                tp_px = float(coin_tps[0].get("triggerPx") or 0.0) if coin_tps else None

                risk_usd = None
                if stop_px and entry_px > 0:
                    if (side == "Long" and stop_px < entry_px) or (side == "Short" and stop_px > entry_px):
                        risk_usd = round(size * abs(entry_px - stop_px), 2)
                        total_open_risk_usd += risk_usd
                    else:
                        risk_usd = 0.0  # Stop is already at or past breakeven!

                positions.append(
                    {
                        "coin": coin,
                        "dex": dex,
                        "side": side,
                        "size": size,
                        "entry_px": round_px(entry_px),
                        "mark_px": round_px(mark_px),
                        "notional_usd": round(pos_val, 2),
                        "unrealized_pnl": round(upnl, 2),
                        "stop_px": round_px(stop_px) if stop_px else None,
                        "tp_px": round_px(tp_px) if tp_px else None,
                        "risk_to_stop_usd": risk_usd,
                        "daily_funding_usd": daily_funding_usd,
                        "hl_leverage_setting": lev_val,
                        "hl_leverage_type": str(lev_obj.get("type") or "").lower(),
                        "effective_leverage": (
                            round(pos_val / whole_account_usd, 2) if whole_account_usd > 0 else 0.0
                        ),
                        "liquidation_px": round_px(liq_px) if liq_px else None,
                    }
                )

        # Decode open HIP-4 outcome positions (read-only visibility; excluded from perp 1R & journal)
        hip4_outcomes: list[dict[str, Any]] = []
        hip4_total_value_usd = 0.0
        hip4_encs = sorted(set(hip4_balances.keys()) | set(hip4_orders_by_enc.keys()))
        if hip4_encs:
            if mids is None:
                try:
                    mids = self.hl.get_all_mids("")
                except Exception:
                    mids = {}
            outcome_meta: dict[int, dict[str, Any]] = {}
            if hasattr(self.hl, "get_outcome_meta"):
                try:
                    outcome_meta = self.hl.get_outcome_meta()
                except Exception as e:
                    log.warning("Failed reading HIP-4 outcomeMeta: %s", e)

            for enc in hip4_encs:
                enc_int = int(enc)
                outcome_id = enc_int // 10
                side_idx = enc_int % 10
                market, side_label, detail = _decode_hip4_outcome(outcome_meta.get(outcome_id), side_idx, enc)
                bal = hip4_balances.get(enc) or {"total": 0.0, "hold": 0.0, "entry_ntl": 0.0}
                shares = bal["total"]
                cost_usd = bal["entry_ntl"]
                mark_val = (mids or {}).get(f"#{enc}")
                mark_px = float(mark_val) if mark_val is not None else None
                value_usd = round(shares * mark_px, 2) if (mark_px is not None and shares > 0) else None
                if value_usd is not None:
                    hip4_total_value_usd += value_usd
                upnl = round(value_usd - cost_usd, 2) if (value_usd is not None and shares > 0) else None
                hip4_outcomes.append(
                    {
                        "encoding": enc,
                        "outcome_id": outcome_id,
                        "side_index": side_idx,
                        "coin": f"#{enc}",
                        "market": market,
                        "side_label": side_label,
                        "detail": detail,
                        "shares": round(shares, 4),
                        "hold_shares": round(bal["hold"], 4),
                        "avg_cost_px": round_px(cost_usd / shares) if (shares > 0 and cost_usd > 0) else None,
                        "cost_usd": round(cost_usd, 2),
                        "mark_px": round_px(mark_px) if mark_px is not None else None,
                        "value_usd": value_usd,
                        "unrealized_pnl": upnl,
                        "max_payout_usd": round(shares, 2),
                        "resting_orders": hip4_orders_by_enc.get(enc, []),
                    }
                )

        open_risk_pct = (
            round((total_open_risk_usd / whole_account_usd) * 100.0, 2)
            if whole_account_usd > 0
            else 0.0
        )
        tilt = self._tilt_status(whole_account_usd)
        return {
            "wallet_label": wallet.get("label") or "main-wallet",
            "wallet_address": address,
            "whole_account_usd": whole_account_usd,
            "spot_usdc": round(usdc_total, 2),
            "spot_hype": round(hype_total, 4),
            "hype_mid": round_px(hype_mid),
            "open_positions": positions,
            "open_positions_count": len(positions),
            "resting_entries": resting_entries,
            "hip4_outcomes": hip4_outcomes,
            "hip4_total_value_usd": round(hip4_total_value_usd, 2),
            "total_open_risk_usd": round(total_open_risk_usd, 2),
            "total_open_risk_pct": open_risk_pct,
            "tilt": tilt,
        }

    # --- Scan Config for Grok ---

    def get_scan_config(self, *, include_live_book: bool = True) -> dict[str, Any]:
        rules = self.db.get_rules()
        accounts = self.db.list_x_accounts(active_only=True)
        grouped: dict[str, list[dict[str, Any]]] = {cat: [] for cat in CATEGORIES}
        for a in accounts:
            grouped.setdefault(a["category"], []).append(
                {
                    "rank": a["rank"],
                    "handle": a["handle"],
                    "display_name": a["display_name"],
                    "signal_role": a.get("signal_role") or "full",
                    "feed_type": a["feed_type"],
                    "feed_notes": a["feed_notes"],
                    "specialties": a["specialties"],
                    "notes": a["notes"],
                }
            )

        tiers = self.db.list_token_tiers()
        token_tiers = {
            "favorites_long_bias": [t["coin"] for t in tiers if t["tier"] == "favorite"],
            "neutral": [t["coin"] for t in tiers if t["tier"] == "neutral"],
            "short_candidates": [t["coin"] for t in tiers if t["tier"] == "short_candidate"],
        }

        wallets = [
            {
                "label": w["label"],
                "address": w["address"],
                "linked_handle": w["linked_handle"],
                "confirmed": bool(w["confirmed"]),
                "wallet_kind": w["wallet_kind"],
            }
            for w in self.db.list_tracked_wallets(active_only=True)
        ]

        live_book = None
        if include_live_book:
            try:
                live_book = self.get_live_book()
            except Exception as e:
                log.warning("Live book unavailable during scan config: %s", e)

        tilt = (live_book or {}).get("tilt") or self._tilt_status(0.0)
        unseen_wallet_alerts = self.db.list_wallet_events(unseen_only=True, limit=10)

        return {
            "halted": bool(tilt["halted"]),
            "tilt_status": tilt,
            "accounts_by_category": grouped,
            "token_tiers": token_tiers,
            "tracked_wallets": wallets,
            "unseen_wallet_alerts_count": len(unseen_wallet_alerts),
            "rules": {
                "standard_risk_pct": rules["standard_risk_pct"],
                "high_conviction_risk_pct": rules["high_conviction_risk_pct"],
                "max_risk_pct": rules["max_risk_pct"],
                "preferred_max_leverage": rules["preferred_max_leverage"],
                "max_open_positions": rules["max_open_positions"],
                "max_open_risk_pct": rules["max_open_risk_pct"],
                "allow_scaled_averaging": rules["allow_scaled_averaging"],
                "starter_tranche_pct": rules["starter_tranche_pct"],
                "add_tranche_pct": rules["add_tranche_pct"],
                "tp1_r_reference": rules["tp1_r_reference"],
                "tp1_scale_out_pct": rules["tp1_scale_out_pct"],
                "tp2_r_reference": rules["tp2_r_reference"],
                "anchor_tp_to_chart_levels": rules["anchor_tp_to_chart_levels"],
                "liquidity_gate_enabled": rules["liquidity_gate_enabled"],
                "max_spread_bps": rules["max_spread_bps"],
                "min_depth_1pct_usd": rules["min_depth_1pct_usd"],
                "warn_offhours_xyz": rules["warn_offhours_xyz"],
                "scan_times_et": rules["scan_times_et"],
                "journal_sync_time_et": rules["journal_sync_time_et"],
            },
            "live_book_summary": (
                {
                    "whole_account_usd": live_book["whole_account_usd"],
                    "open_positions_count": live_book["open_positions_count"],
                    "open_slots_remaining": max(
                        0, int(rules["max_open_positions"]) - int(live_book["open_positions_count"])
                    ),
                    "total_open_risk_pct": live_book["total_open_risk_pct"],
                    "available_risk_pct": round(
                        max(0.0, float(rules["max_open_risk_pct"]) - float(live_book["total_open_risk_pct"])), 2
                    ),
                    "open_coins": [f"{p['coin']} ({p['side']})" for p in live_book["open_positions"]],
                }
                if live_book
                else None
            ),
            "category_guidance": {
                "Market": (
                    "Direct momentum/conviction calls (e.g., 'going long BTC here'). "
                    "Do not wait for a deep pullback unless hyper-extended. On high-conviction longs, "
                    "offer optional starter + add-lower scaled tranches that stay inside total 1R risk."
                ),
                "Technical Setups": (
                    "Key-level, chart-zone, and dip-bid traders. For zone/path setups (not exact entries), use "
                    "entry_style='zone_limit': place resting limit entry near the zone edge cross-checked against "
                    "4H/1H swing levels and L2 walls; put stop beyond the zone with 1H ATR room; anchor targets "
                    "to the stated path levels plus real 4H S/R; include Cancel-if invalidation and 48h expiry. "
                    "Countertrend fades into clear invalidation zones are allowed — add a trend-risk warning line "
                    "instead of auto-passing."
                ),
                "Macro Analysis": (
                    "Themes, catalysts, and sentiment. Use for bias/confluence, or surface a standalone "
                    "trade only when tied to a concrete catalyst + clean chart & liquidity structure."
                ),
            },
            "source_role_guidance": (
                "Each account carries signal_role ('full' | 'confirmation'). 'full' accounts should be evaluated "
                "on their own TA, liquidity, and risk merits and can produce standalone tickets (set confluence=true "
                "and consider lifting conviction/sizing when another active source or tracked wallet agrees). "
                "'confirmation' accounts only add confluence to another signal and do not trigger standalone tickets."
            ),
            "surfacing_guidance": (
                "Use live_book_summary (open_positions_count, open_slots_remaining, total_open_risk_pct, "
                "available_risk_pct) in pass/send decisions. When open positions and open risk are low, lean toward "
                "surfacing a clean standalone setup rather than passing."
            ),
            "signal_logging_guidance": (
                "For public X-originated ideas, pass tweet_url (the direct https://x.com/<handle>/status/<id> link) "
                "or source_urls when calling calculate_trade_ticket or log_signal. For feed_type='protected' accounts, "
                "NEVER pass tweet_url or source_urls, paraphrase thesis with zero direct quotes, and credit by handle "
                "only (Perp Desk also strips URLs server-side for protected sources). Pass confluence=true when a "
                "second X source or tracked wallet agrees."
            ),
        }

    # --- Chart & Liquidity Brief (for AI Technical Analysis) ---

    def get_chart_and_liquidity(
        self, coin: str, side: str | None = None, *, include_candles: bool = False
    ) -> dict[str, Any]:
        dex, norm = parse_coin_dex(coin)
        rules = self.db.get_rules()
        now_ms = int(time.time() * 1000)

        ctx = self.hl.get_asset_context(norm)
        if ctx is None:
            raise NotFoundError(f"Coin '{norm}' not found on Hyperliquid dex '{dex or 'main'}'")
        exact_coin = ctx["coin"]

        # Multi-timeframe candles (1D=90d, 4H=20d, 1H=4d)
        c_1d = self.hl.get_candles(exact_coin, "1d", now_ms - 95 * 86400 * 1000, now_ms)
        c_4h = self.hl.get_candles(exact_coin, "4h", now_ms - 22 * 86400 * 1000, now_ms)
        c_1h = self.hl.get_candles(exact_coin, "1h", now_ms - 5 * 86400 * 1000, now_ms)

        ta_1d = analyze_timeframe(c_1d, "1d")
        ta_4h = analyze_timeframe(c_4h, "4h")
        ta_1h = analyze_timeframe(c_1h, "1h")

        # BTC 4h context (skip duplicate fetch if target is BTC)
        if exact_coin.upper() == "BTC":
            btc_regime = {
                "trend_4h": ta_4h.get("trend"),
                "close": ta_4h.get("close"),
                "ema20_4h": ta_4h.get("ema20"),
                "rsi14_4h": ta_4h.get("rsi14"),
            }
        else:
            btc_4h_raw = self.hl.get_candles("BTC", "4h", now_ms - 15 * 86400 * 1000, now_ms)
            btc_ta = analyze_timeframe(btc_4h_raw, "4h")
            btc_regime = {
                "trend_4h": btc_ta.get("trend"),
                "close": btc_ta.get("close"),
                "ema20_4h": btc_ta.get("ema20"),
                "rsi14_4h": btc_ta.get("rsi14"),
            }

        # L2 order book (tight + wider sigFigs for macro walls)
        book_tight = self.hl.get_l2_book(exact_coin)
        try:
            book_wide = self.hl.get_l2_book(exact_coin, n_sig_figs=4)
        except Exception:
            book_wide = None
        liquidity = analyze_l2_book(book_tight, wide_book=book_wide, rules=rules)

        # OI deltas from our 15-min SQLite snapshots + cross-venue funding
        oi_4h_ref = self.db.get_oi_reference(exact_coin, now_ms - 4 * 3600 * 1000)
        oi_24h_ref = self.db.get_oi_reference(exact_coin, now_ms - 24 * 3600 * 1000)
        try:
            pred = self.hl.get_predicted_fundings().get(exact_coin.upper(), {})
        except Exception:
            pred = {}
        crowding = analyze_crowding(
            funding_annual_pct=ctx["funding_annual_pct"],
            oi_usd=ctx["oi_usd"],
            oi_4h_ago_usd=(oi_4h_ref or {}).get("oi_usd"),
            oi_24h_ago_usd=(oi_24h_ref or {}).get("oi_usd"),
            cross_venue_funding=pred,
        )

        # Token tier directional bias (informational, never restrictive)
        tier_row = self.db.get_token_tier_map().get(exact_coin.upper())
        tier_name = tier_row["tier"] if tier_row else "unranked"
        tier_bias_note = {
            "favorite": "Favorite Token (Long Bias): comfortable sizing up on high-conviction longs.",
            "neutral": "Neutral Token: trade either direction at standard sizing.",
            "short_candidate": "Least-Favorite Token (Short Candidate): strong candidate for shorts on pops; stay selective on longs.",
            "unranked": "Unranked token: standard evaluation.",
        }[tier_name]

        warnings: list[str] = []
        if liquidity.get("gate_status") == "fail":
            warnings.append(f"Liquidity gate failed: {liquidity.get('gate_note')}")
        elif liquidity.get("gate_status") == "warn":
            warnings.append(f"Liquidity caution: {liquidity.get('gate_note')}")
        if dex == "xyz" and bool(rules.get("warn_offhours_xyz", True)) and self._is_xyz_offhours():
            warnings.append("Off-hours xyz: equity perp — book thins after 4 PM ET / weekends; stops can slip.")
        if side and side.lower() == "long" and crowding["crowding_signal"] == "crowded_long_caution":
            warnings.append("Crowded long positioning (elevated funding/OI) — watch for flush before entering.")
        if side and side.lower() == "short" and crowding["crowding_signal"] == "crowded_short_squeeze_risk":
            warnings.append("Crowded short positioning (negative funding) — elevated short-squeeze risk.")

        pref_max_lev = float(rules.get("preferred_max_leverage") or 0.0)
        eff_max_lev = min(ctx["max_leverage"], pref_max_lev) if pref_max_lev > 0 else ctx["max_leverage"]

        out: dict[str, Any] = {
            "coin": exact_coin,
            "dex": dex or "main",
            "side_requested": side,
            "token_tier": tier_name,
            "token_tier_note": tier_bias_note,
            "market": {
                "mark_px": round_px(ctx["mark_px"]),
                "mid_px": round_px(ctx["mid_px"]),
                "oracle_px": round_px(ctx["oracle_px"]),
                "day_change_pct": (
                    round(((ctx["mark_px"] - ctx["prev_day_px"]) / ctx["prev_day_px"]) * 100.0, 2)
                    if ctx["prev_day_px"] > 0
                    else None
                ),
                "day_ntl_vlm_usd": ctx["day_ntl_vlm"],
                "max_leverage": ctx["max_leverage"],
                "effective_max_leverage": eff_max_lev,
                "preferred_max_leverage": pref_max_lev,
                "sz_decimals": ctx["sz_decimals"],
            },
            "btc_regime": btc_regime,
            "technicals": {
                "1d": ta_1d,
                "4h": ta_4h,
                "1h": ta_1h,
            },
            "liquidity_orderbook": liquidity,
            "oi_and_crowding": crowding,
            "warnings": warnings,
        }
        if include_candles:
            from perpdesk.analytics import ema_series

            def pack_series(raw: list[dict[str, Any]], bars: int = 72) -> list[dict[str, Any]]:
                if not raw:
                    return []
                closes = [float(c["c"]) for c in raw]
                e20 = ema_series(closes, 20)
                e50 = ema_series(closes, 50)
                start = max(0, len(raw) - bars)
                packed = []
                for i in range(start, len(raw)):
                    c = raw[i]
                    packed.append(
                        {
                            "t": c["t"],
                            "o": round_px(c["o"]),
                            "h": round_px(c["h"]),
                            "l": round_px(c["l"]),
                            "c": round_px(c["c"]),
                            "v": round(c["v"], 2),
                            "e20": round_px(e20[i]) if i >= 19 else None,
                            "e50": round_px(e50[i]) if i >= 49 else None,
                        }
                    )
                return packed

            out["chart_series"] = {
                "1h": pack_series(c_1h, 72),
                "4h": pack_series(c_4h, 72),
                "1d": pack_series(c_1d, 72),
            }
        return out

    # --- Trade Ticket Calculator + Optional Signal Logging ---

    def calculate_trade_ticket(self, params: dict[str, Any]) -> dict[str, Any]:
        coin = str(params.get("coin") or "").strip()
        side = str(params.get("side") or "").strip().lower()
        entry_px = float(params.get("entry_px") or 0.0)
        stop_px = float(params.get("stop_px") or 0.0)
        tp1_px = float(params["tp1_px"]) if params.get("tp1_px") is not None else None
        tp2_px = float(params["tp2_px"]) if params.get("tp2_px") is not None else None
        add_px = float(params["add_px"]) if params.get("add_px") is not None else None
        conviction = str(params.get("conviction") or "standard").strip().lower()
        sources = params.get("sources") or []
        if isinstance(sources, str):
            sources = [s.strip() for s in sources.split("+") if s.strip()]
        source_urls = normalize_source_urls(params)
        prot = self.db.protected_handles()
        if any(str(s).strip().lstrip("@").lower() in prot for s in sources):
            source_urls = []
        raw_confluence = params.get("confluence")
        confluence_val: bool | None = bool(raw_confluence) if raw_confluence is not None else None
        category = str(params.get("category") or "Market").strip()
        entry_style = str(params.get("entry_style") or ("scaled_tranches" if add_px else "market")).strip()
        thesis = str(params.get("thesis") or "").strip()
        ta_summary = str(params.get("ta_summary") or "").strip()
        log_to_desk = bool(params.get("log_signal", True))

        if not coin or side not in ("long", "short"):
            raise ValidationError("coin and side ('long' or 'short') are required")
        if entry_px <= 0 or stop_px <= 0:
            raise ValidationError("entry_px and stop_px must be positive numbers")

        dex, norm = parse_coin_dex(coin)
        rules = self.db.get_rules()
        ctx = self.hl.get_asset_context(norm)
        if ctx is None:
            raise NotFoundError(f"Coin '{norm}' not found on Hyperliquid")
        exact_coin = ctx["coin"]

        # Fetch live account value + open positions
        book = self.get_live_book()
        account_usd = book["whole_account_usd"]
        if account_usd <= 0:
            raise ValidationError("Could not determine positive whole account value from configured Hyperliquid wallet")

        # Determine risk %
        if params.get("risk_pct") is not None:
            risk_pct = float(params["risk_pct"])
        elif conviction == "high":
            risk_pct = float(rules.get("high_conviction_risk_pct", 3.0))
        else:
            risk_pct = float(rules.get("standard_risk_pct", 2.0))
        max_risk_pct = float(rules.get("max_risk_pct", 4.0))
        risk_pct = min(max(risk_pct, 0.25), max_risk_pct)

        # Fetch 1h ATR + live L2 book for exact slippage & stop-floor check
        now_ms = int(time.time() * 1000)
        c_1h = self.hl.get_candles(exact_coin, "1h", now_ms - 4 * 86400 * 1000, now_ms)
        ta_1h = analyze_timeframe(c_1h, "1h")
        atr_1h = ta_1h.get("atr14")

        sizing = calculate_position_sizing(
            account_value_usd=account_usd,
            side=side,
            entry_px=entry_px,
            stop_px=stop_px,
            tp1_px=tp1_px,
            tp2_px=tp2_px,
            add_px=add_px if bool(rules.get("allow_scaled_averaging", True)) else None,
            risk_pct=risk_pct,
            max_leverage=ctx["max_leverage"],
            sz_decimals=ctx["sz_decimals"],
            funding_hourly=ctx["funding_hourly"],
            atr_1h=atr_1h,
            rules=rules,
        )

        # L2 liquidity gate at actual proposed notional
        l2_raw = self.hl.get_l2_book(exact_coin)
        try:
            l2_wide = self.hl.get_l2_book(exact_coin, n_sig_figs=4)
        except Exception:
            l2_wide = None
        liq = analyze_l2_book(
            l2_raw,
            wide_book=l2_wide,
            test_notional_usd=max(sizing["notional_usd"], 500.0),
            rules=rules,
        )

        warnings = list(sizing["warnings"])
        if liq.get("gate_status") == "fail":
            warnings.append(f"Liquidity gate FAILED: {liq.get('gate_note')}")
        elif liq.get("gate_status") == "warn":
            warnings.append(f"Liquidity caution: {liq.get('gate_note')}")

        if dex == "xyz" and bool(rules.get("warn_offhours_xyz", True)) and self._is_xyz_offhours():
            warnings.append("Off-hours xyz: stock perp — wide spreads & gap risk after 4 PM ET / weekends.")

        # Portfolio exposure & tilt checks
        max_pos = int(rules.get("max_open_positions", 5))
        max_open_risk = float(rules.get("max_open_risk_pct", 10.0))
        projected_open_count = book["open_positions_count"] + 1
        projected_open_risk_pct = round(book["total_open_risk_pct"] + sizing["planned_risk_pct"], 2)
        if projected_open_count > max_pos:
            warnings.append(f"Open position cap: would be {projected_open_count} open (cap {max_pos}).")
        if projected_open_risk_pct > max_open_risk:
            warnings.append(
                f"Open risk cap: projected {projected_open_risk_pct}% open risk exceeds {max_open_risk}% cap."
            )

        tilt = book["tilt"]
        if exact_coin in tilt["cooldown_coins"]:
            warnings.append(
                f"Same-coin cooldown notice: {exact_coin} had a recent loss within {rules.get('same_coin_cooldown_hours', 12)}h."
            )
        if tilt["warning_active"]:
            warnings.append("Tilt guardrail notice: " + "; ".join(tilt["reasons"]) + " — consider smaller size.")

        tier_row = self.db.get_token_tier_map().get(exact_coin.upper())
        tier_name = tier_row["tier"] if tier_row else "unranked"

        signal_row = None
        if log_to_desk:
            signal_row = self.db.insert_signal(
                {
                    "coin": exact_coin,
                    "dex": dex,
                    "side": side,
                    "sources": sources,
                    "source_urls": source_urls,
                    "category": category,
                    "entry_style": entry_style,
                    "entry_px": sizing["entry_px"],
                    "add_px": add_px,
                    "stop_px": sizing["stop_px"],
                    "tp1_px": sizing["tp1_px"],
                    "tp2_px": sizing["tp2_px"],
                    "recommended_size": sizing["recommended_size"],
                    "planned_risk_usd": sizing["planned_risk_usd"],
                    "planned_risk_pct": sizing["planned_risk_pct"],
                    "status": "surfaced",
                    "confluence": confluence_val,
                    "thesis": thesis,
                    "ta_summary": ta_summary,
                    "liquidity": {
                        "spread_bps": liq.get("spread_bps"),
                        "bid_depth_1pct_usd": liq.get("bid_depth_1pct_usd"),
                        "ask_depth_1pct_usd": liq.get("ask_depth_1pct_usd"),
                        "gate_status": liq.get("gate_status"),
                    },
                    "warnings": warnings,
                }
            )

        return {
            "signal_id": signal_row["id"] if signal_row else None,
            "coin": exact_coin,
            "dex": dex or "main",
            "side": side,
            "token_tier": tier_name,
            "sources": sources,
            "source_urls": source_urls,
            "tweet_url": source_urls[0] if source_urls else "",
            "confluence": (
                bool(signal_row["confluence"])
                if signal_row
                else (confluence_val if confluence_val is not None else len(sources) > 1)
            ),
            "category": category,
            "entry_style": entry_style,
            "account_value_usd": account_usd,
            "sizing": sizing,
            "liquidity_check": {
                "gate_status": liq.get("gate_status"),
                "gate_note": liq.get("gate_note"),
                "spread_bps": liq.get("spread_bps"),
                "est_slippage_bps": (
                    liq.get("est_buy_slippage_bps") if side == "long" else liq.get("est_sell_slippage_bps")
                ),
                "bid_depth_1pct_usd": liq.get("bid_depth_1pct_usd"),
                "ask_depth_1pct_usd": liq.get("ask_depth_1pct_usd"),
            },
            "portfolio_check": {
                "current_open_positions": book["open_positions_count"],
                "projected_open_positions": projected_open_count,
                "max_open_positions": max_pos,
                "current_open_risk_pct": book["total_open_risk_pct"],
                "projected_open_risk_pct": projected_open_risk_pct,
                "max_open_risk_pct": max_open_risk,
            },
            "tilt": tilt,
            "warnings": warnings,
        }

    # --- Background OI Snapshots ---

    def snapshot_open_interest(self) -> int:
        now_ms = int(time.time() * 1000)
        tiers = {t["coin"].upper() for t in self.db.list_token_tiers()}
        watch_set = tiers | {"BTC", "ETH", "SOL", "ZEC", "HYPE"}
        rows: list[dict[str, Any]] = []
        for dex in ("", "xyz", "io"):
            try:
                universe, ctxs = self.hl.get_meta_and_asset_ctxs(dex)
            except Exception as e:
                log.warning("OI snapshot failed for dex '%s': %s", dex, e)
                continue
            for meta, ctx in zip(universe, ctxs):
                name = str(meta.get("name") or "")
                full = name if (not dex or ":" in name) else f"{dex}:{name}"
                if full.upper() not in watch_set and name.upper() not in watch_set:
                    continue
                mark = float(ctx.get("markPx") or 0.0)
                oi = float(ctx.get("openInterest") or 0.0)
                rows.append(
                    {
                        "ts_ms": now_ms,
                        "coin": full,
                        "dex": dex,
                        "mark_px": mark,
                        "open_interest": oi,
                        "oi_usd": round(oi * mark, 2),
                        "funding_hourly": float(ctx.get("funding") or 0.0),
                        "day_ntl_vlm": float(ctx.get("dayNtlVlm") or 0.0),
                        "max_leverage": float(meta.get("maxLeverage") or 1.0),
                    }
                )
        return self.db.insert_oi_snapshots(rows)

    # --- Native Tracked Wallet Poller ---

    def poll_tracked_wallets(self) -> list[dict[str, Any]]:
        wallets = self.db.list_tracked_wallets(active_only=True)
        now_ms = int(time.time() * 1000)
        new_events: list[dict[str, Any]] = []

        for w in wallets:
            addr = w["address"]
            prev = json.loads(w.get("last_state_json") or "{}")
            is_baseline = not prev

            if w.get("wallet_kind") == "stake":
                try:
                    ds = self.hl.get_delegator_summary(addr)
                    cur_hype = float(ds.get("delegated") or 0.0) + float(ds.get("undelegated") or 0.0)
                except Exception as e:
                    log.warning("Stake poll failed for %s: %s", w["label"], e)
                    continue
                cur_state = {"hype_staked": round(cur_hype, 2)}
                if not is_baseline:
                    old_hype = float(prev.get("hype_staked") or 0.0)
                    if old_hype > 0:
                        pct = ((cur_hype - old_hype) / old_hype) * 100.0
                        if abs(pct) >= float(w.get("min_change_pct") or 10.0):
                            ev = self.db.insert_wallet_event(
                                {
                                    "ts_ms": now_ms,
                                    "wallet_id": w["id"],
                                    "wallet_label": w["label"],
                                    "linked_handle": w["linked_handle"],
                                    "confirmed": bool(w["confirmed"]),
                                    "coin": "HYPE",
                                    "event_type": "stake_change",
                                    "side": "increase" if pct > 0 else "decrease",
                                    "details": {
                                        "old_hype": old_hype,
                                        "new_hype": round(cur_hype, 2),
                                        "change_pct": round(pct, 2),
                                    },
                                }
                            )
                            new_events.append(ev)
                self.db.update_wallet_snapshot(w["id"], cur_state)
                continue

            # Perp wallet across main + xyz + io
            cur_positions: dict[str, dict[str, Any]] = {}
            dex_failed = False
            for dex in ("", "xyz", "io"):
                try:
                    st = self.hl.get_perp_state(addr, dex)
                except Exception as e:
                    log.warning("Perp poll failed for %s dex '%s': %s; skipping diff", w["label"], dex, e)
                    dex_failed = True
                    break
                for ap in st.get("assetPositions") or []:
                    p = ap.get("position") or {}
                    szi = float(p.get("szi") or 0.0)
                    if abs(szi) < 1e-12:
                        continue
                    coin = str(p.get("coin") or "")
                    cur_positions[coin] = {
                        "szi": szi,
                        "entry_px": float(p.get("entryPx") or 0.0),
                        "notional_usd": round(abs(float(p.get("positionValue") or 0.0)), 2),
                    }
            if dex_failed:
                continue

            if not is_baseline:
                prev_pos = prev.get("positions") or {}
                prev_pending = prev.get("pending_closes") or {}
                pending_closes: dict[str, Any] = {}
                min_pct = float(w.get("min_change_pct") or 25.0)
                min_usd = float(w.get("min_notional_usd") or 25000.0)
                all_coins = set(prev_pos.keys()) | set(cur_positions.keys())
                for coin in all_coins:
                    old = prev_pos.get(coin)
                    cur = cur_positions.get(coin)
                    if old is not None and cur is None and coin not in prev_pending:
                        # First poll where the position is missing: could be a transient/empty
                        # API response. Carry it forward and only alert if still gone next poll.
                        pending_closes[coin] = {"first_missing_ms": now_ms}
                        cur_positions[coin] = old
                        continue
                    if old is None and cur is not None:
                        if cur["notional_usd"] >= min_usd or bool(w["confirmed"]):
                            ev = self.db.insert_wallet_event(
                                {
                                    "ts_ms": now_ms,
                                    "wallet_id": w["id"],
                                    "wallet_label": w["label"],
                                    "linked_handle": w["linked_handle"],
                                    "confirmed": bool(w["confirmed"]),
                                    "coin": coin,
                                    "event_type": "open",
                                    "side": "Long" if cur["szi"] > 0 else "Short",
                                    "details": cur,
                                }
                            )
                            new_events.append(ev)
                    elif old is not None and cur is None:
                        if old.get("notional_usd", 0) >= min_usd or bool(w["confirmed"]):
                            ev = self.db.insert_wallet_event(
                                {
                                    "ts_ms": now_ms,
                                    "wallet_id": w["id"],
                                    "wallet_label": w["label"],
                                    "linked_handle": w["linked_handle"],
                                    "confirmed": bool(w["confirmed"]),
                                    "coin": coin,
                                    "event_type": "close",
                                    "side": "Long" if old["szi"] > 0 else "Short",
                                    "details": {
                                        "previous": old,
                                        "confirmed_after_ms": now_ms
                                        - int((prev_pending.get(coin) or {}).get("first_missing_ms") or now_ms),
                                    },
                                }
                            )
                            new_events.append(ev)
                    elif old is not None and cur is not None:
                        if (old["szi"] > 0) != (cur["szi"] > 0):
                            ev = self.db.insert_wallet_event(
                                {
                                    "ts_ms": now_ms,
                                    "wallet_id": w["id"],
                                    "wallet_label": w["label"],
                                    "linked_handle": w["linked_handle"],
                                    "confirmed": bool(w["confirmed"]),
                                    "coin": coin,
                                    "event_type": "flip",
                                    "side": "Long" if cur["szi"] > 0 else "Short",
                                    "details": {"previous": old, "current": cur},
                                }
                            )
                            new_events.append(ev)
                        else:
                            # Size alerts are driven by szi (contracts), never by notional drift from price.
                            delta_sz = abs(cur["szi"]) - abs(old["szi"])
                            if abs(delta_sz) <= 1e-9 * max(1.0, abs(old["szi"])):
                                continue
                            pct = (abs(delta_sz) / abs(old["szi"])) * 100.0 if abs(old["szi"]) > 0 else 0.0
                            mark_px = (cur["notional_usd"] / abs(cur["szi"])) if abs(cur["szi"]) > 0 else 0.0
                            delta_usd = abs(delta_sz) * mark_px
                            if pct >= min_pct or delta_usd >= min_usd:
                                ev = self.db.insert_wallet_event(
                                    {
                                        "ts_ms": now_ms,
                                        "wallet_id": w["id"],
                                        "wallet_label": w["label"],
                                        "linked_handle": w["linked_handle"],
                                        "confirmed": bool(w["confirmed"]),
                                        "coin": coin,
                                        "event_type": "size_increase" if delta_sz > 0 else "size_decrease",
                                        "side": "Long" if cur["szi"] > 0 else "Short",
                                        "details": {
                                            "previous": old,
                                            "current": cur,
                                            "change_pct": round(pct, 1),
                                            "delta_usd": round(delta_usd, 2),
                                        },
                                    }
                                )
                                new_events.append(ev)

            snapshot: dict[str, Any] = {"positions": cur_positions}
            if not is_baseline and pending_closes:
                snapshot["pending_closes"] = pending_closes
            self.db.update_wallet_snapshot(w["id"], snapshot)

        return new_events

    def get_wallet_alerts(
        self,
        *,
        mark_seen: bool = False,
        refresh_now: bool = False,
        include_seen: bool = False,
        lookback_hours: float | None = None,
        mark_seen_ids: list[Any] | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        """Wallet alerts.

        Recommended flow: read with mark_seen=false, then acknowledge exactly what was read
        with mark_seen_ids=[...] so alerts arriving in between are never consumed unread.
        include_seen / lookback_hours re-read recent alerts (never marks anything).
        Legacy mark_seen=true (no IDs) atomically claims all unseen alerts.
        """
        limit = max(1, min(int(limit or 30), 200))
        if mark_seen_ids is not None:
            if not isinstance(mark_seen_ids, list):
                raise ValueError("mark_seen_ids must be a list of alert IDs")
            ids: list[int] = []
            for v in mark_seen_ids[:500]:
                try:
                    iv = int(v)
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid alert id: {v!r}")
                if iv > 0:
                    ids.append(iv)
            marked = self.db.mark_wallet_events_seen(ids)
            return {
                "marked_seen_ids": ids,
                "marked_count": marked,
                "unseen_remaining": self.db.count_wallet_events(unseen_only=True),
            }
        if refresh_now:
            self.poll_tracked_wallets()
        if include_seen or lookback_hours:
            hours = float(lookback_hours or 24)
            hours = max(1.0, min(hours, 720.0))
            since_ms = int(time.time() * 1000 - hours * 3600 * 1000)
            events = self.db.list_wallet_events(unseen_only=not include_seen, limit=limit, since_ts_ms=since_ms)
            return {
                "alerts": events,
                "count": len(events),
                "lookback_hours": hours,
                "include_seen": bool(include_seen),
                "total_in_window": self.db.count_wallet_events(unseen_only=not include_seen, since_ts_ms=since_ms),
                "unseen_remaining": self.db.count_wallet_events(unseen_only=True),
            }
        if mark_seen:
            events = self.db.claim_unseen_wallet_events(limit=limit)
        else:
            events = self.db.list_wallet_events(unseen_only=True, limit=limit)
        return {
            "alerts": events,
            "count": len(events),
            "unseen_remaining": self.db.count_wallet_events(unseen_only=True),
        }

    # --- Journal Push Cursor ---

    def _journal_push_state(self) -> dict[str, Any]:
        st = self.db.get_setting("journal_push_state", {}) or {}
        return st if isinstance(st, dict) else {}

    def _journal_push_extras(self) -> dict[str, Any]:
        """Trades covered by the last journal push + trades added since (not yet pushed)."""
        st = self._journal_push_state()
        last_ids = [int(i) for i in (st.get("trade_ids") or [])]
        cursor = int(st.get("last_trade_id") or 0)
        return {
            "last_journal_push": {
                "pushed_at": st.get("pushed_at"),
                "slot_et": st.get("slot_et"),
                "trade_ids": last_ids,
                "trades": self.db.list_trades_by_ids(last_ids),
            },
            "unpushed_trades": self.db.list_trades_after_id(cursor, limit=100),
        }

    # --- Automated Execution Review & Tagging ---

    @staticmethod
    def _assess_trade_execution(
        trade: dict[str, Any],
        matched_signal: dict[str, Any] | None,
        prior_trades: list[dict[str, Any]],
        rules: dict[str, Any],
    ) -> dict[str, Any]:
        """Deterministically evaluate a closed trade against its matched plan and rules."""
        cooldown_h = float(rules.get("same_coin_cooldown_hours", 12))
        trade_start_ms = int(trade["start_ts_ms"])
        coin_upper = str(trade["coin"]).upper()
        net_ex = float(trade["net_ex_funding"])

        recent_same_coin_loss_hours: float | None = None
        for prev in sorted(prior_trades, key=lambda x: int(x["end_ts_ms"]), reverse=True):
            prev_end_ms = int(prev["end_ts_ms"])
            if prev_end_ms > trade_start_ms:
                continue
            if str(prev["coin"]).upper() != coin_upper:
                continue
            if float(prev["net_ex_funding"]) < 0:
                gap_h = (trade_start_ms - prev_end_ms) / 3_600_000.0
                if gap_h <= cooldown_h:
                    recent_same_coin_loss_hours = round(gap_h, 2)
                break

        planned_scaled = bool(
            matched_signal
            and (
                matched_signal.get("entry_style") == "scaled_tranches"
                or matched_signal.get("add_px") is not None
            )
        )

        size_vs_plan_ratio: float | None = None
        if matched_signal and matched_signal.get("recommended_size"):
            rec_sz = float(matched_signal["recommended_size"])
            if rec_sz > 0:
                size_vs_plan_ratio = round(float(trade["max_size"]) / rec_sz, 2)

        loss_vs_planned_risk_ratio: float | None = None
        if net_ex < 0 and matched_signal and matched_signal.get("planned_risk_usd"):
            planned_risk = float(matched_signal["planned_risk_usd"])
            if planned_risk > 0:
                loss_vs_planned_risk_ratio = round(abs(net_ex) / planned_risk, 2)

        exit_vs_tp1_progress: float | None = None
        if (
            net_ex > 0
            and matched_signal
            and matched_signal.get("entry_px") is not None
            and matched_signal.get("tp1_px") is not None
        ):
            sig_entry = float(matched_signal["entry_px"])
            sig_tp1 = float(matched_signal["tp1_px"])
            tr_entry = float(trade["entry_avg"])
            tr_exit = float(trade["exit_avg"])
            direction = str(trade["direction"]).lower()
            if direction == "long" and sig_tp1 > sig_entry:
                exit_vs_tp1_progress = round((tr_exit - tr_entry) / (sig_tp1 - sig_entry), 2)
            elif direction == "short" and sig_entry > sig_tp1:
                exit_vs_tp1_progress = round((tr_entry - tr_exit) / (sig_entry - sig_tp1), 2)

        entry_fills_count = int(trade.get("entry_fills_count") or 1)
        averaged_into_loss = bool(trade.get("averaged_into_loss"))

        reasons: list[str] = []
        suggested = ""

        def _pick(tag: str, reason: str) -> None:
            nonlocal suggested
            reasons.append(reason)
            if not suggested:
                suggested = tag

        if recent_same_coin_loss_hours is not None:
            _pick(
                "Chased Loss",
                f"Re-entered {trade['coin']} {recent_same_coin_loss_hours}h after a prior loss (cooldown {cooldown_h}h).",
            )
        if averaged_into_loss and not planned_scaled:
            _pick(
                "Added Unplanned",
                "Multiple entry fills averaged into a losing trade without a planned scaled-tranche setup.",
            )
        if size_vs_plan_ratio is not None and size_vs_plan_ratio > 1.25:
            _pick(
                "Oversized",
                f"Max size was {size_vs_plan_ratio}x the planned recommended_size.",
            )
        if planned_scaled and entry_fills_count >= 2:
            _pick(
                "Scaled Plan",
                f"Executed {entry_fills_count} entry fills on a planned scaled-tranche signal.",
            )
        if exit_vs_tp1_progress is not None and exit_vs_tp1_progress < 0.5:
            _pick(
                "Early Exit",
                f"Winning exit captured {int(round(exit_vs_tp1_progress * 100))}% of the move to TP1.",
            )
        if loss_vs_planned_risk_ratio is not None and loss_vs_planned_risk_ratio > 1.5:
            _pick(
                "Oversized",
                f"Realized loss was {loss_vs_planned_risk_ratio}x the planned_risk_usd.",
            )
        if matched_signal is not None:
            _pick(
                "Followed Plan",
                f"Matched surfaced signal #{matched_signal['id']} with no rule violations detected.",
            )

        sig_summary = (
            {
                "id": matched_signal["id"],
                "entry_style": matched_signal.get("entry_style"),
                "entry_px": matched_signal.get("entry_px"),
                "add_px": matched_signal.get("add_px"),
                "stop_px": matched_signal.get("stop_px"),
                "tp1_px": matched_signal.get("tp1_px"),
                "tp2_px": matched_signal.get("tp2_px"),
                "recommended_size": matched_signal.get("recommended_size"),
                "planned_risk_usd": matched_signal.get("planned_risk_usd"),
                "sources": matched_signal.get("sources") or [],
            }
            if matched_signal
            else None
        )

        return {
            "trade_id": trade.get("id"),
            "current_execution_tag": str(trade.get("execution_tag") or ""),
            "suggested_execution_tag": suggested,
            "review_reasons": reasons,
            "plan_vs_actual": {
                "size_vs_plan_ratio": size_vs_plan_ratio,
                "loss_vs_planned_risk_ratio": loss_vs_planned_risk_ratio,
                "exit_vs_tp1_progress": exit_vs_tp1_progress,
                "entry_fills_count": entry_fills_count,
                "averaged_into_loss": averaged_into_loss,
                "planned_scaled": planned_scaled,
                "recent_same_coin_loss_hours": recent_same_coin_loss_hours,
            },
            "matched_signal": sig_summary,
        }

    # --- Journal Auto-Sync & Scoreboard ---

    def sync_journal(self) -> dict[str, Any]:
        wallet = self.db.get_user_wallet()
        address = str(wallet.get("address") or "").strip()
        if not address:
            return {"synced_count": 0, "newly_added_count": 0, "newly_added": [], "unconfigured": True}
        rules = self.db.get_rules()
        start_ms = int(rules.get("journal_start_ts_ms") or 0)
        # Fetch 14 days earlier so open positions that started before v1 close cleanly with accurate entry avg
        fetch_start = max(0, start_ms - 14 * 86400 * 1000)

        fills = self.hl.get_user_fills_by_time(address, fetch_start)
        funding = self.hl.get_user_funding(address, fetch_start)
        rolled = rollup_closed_trades(
            fills,
            funding,
            tz_name=self.settings.timezone_name,
            min_end_ts_ms=start_ms,
        )

        # Match any recent surfaced/taken signal on same coin/direction within 72h prior to trade entry
        recent_signals = self.db.list_signals(limit=80)
        existing_trades = self.db.list_trades(limit=None)
        prior_trades: list[dict[str, Any]] = list(existing_trades)
        seen_keys = {str(t["trade_key"]) for t in existing_trades}
        newly_added: list[dict[str, Any]] = []
        max_match_window_ms = 72 * 3600 * 1000

        for tr in sorted(rolled, key=lambda x: int(x["end_ts_ms"])):
            matched_credit = "Unassigned"
            matched_cat = ""
            matched_sig_id = None
            matched_sig_obj: dict[str, Any] | None = None
            trade_start_ms = int(tr["start_ts_ms"])
            for s in recent_signals:
                if s.get("status") not in ("surfaced", "taken"):
                    continue
                if s["coin"].upper() != tr["coin"].upper() or s["side"].lower() != tr["direction"].lower():
                    continue
                try:
                    sig_ms = int(
                        datetime.strptime(str(s["created_at"]), "%Y-%m-%dT%H:%M:%SZ")
                        .replace(tzinfo=timezone.utc)
                        .timestamp()
                        * 1000
                    )
                except (KeyError, ValueError):
                    continue
                if sig_ms <= trade_start_ms + 60_000 and (trade_start_ms - sig_ms) <= max_match_window_ms:
                    if s["sources"]:
                        matched_credit = " + ".join(s["sources"])
                    matched_cat = s.get("category") or ""
                    matched_sig_id = s["id"]
                    matched_sig_obj = s
                    break

            tr["credit"] = matched_credit
            tr["category"] = matched_cat
            tr["signal_id"] = matched_sig_id
            assessment = self._assess_trade_execution(tr, matched_sig_obj, prior_trades, rules)
            tr["execution_tag"] = assessment["suggested_execution_tag"]
            row, created = self.db.upsert_trade(tr)
            if created:
                newly_added.append(row)
            if str(row["trade_key"]) not in seen_keys:
                prior_trades.append(row)
                seen_keys.add(str(row["trade_key"]))

        extras = self._journal_push_extras()
        all_recent_trades = self.db.list_trades(limit=30)
        needs_review_trades = [
            t
            for t in all_recent_trades
            if not str(t.get("execution_tag") or "").strip() or not str(t.get("why_takeaway") or "").strip()
        ][:15]

        review_map: dict[str, dict[str, Any]] = {}
        trades_for_review: dict[int, dict[str, Any]] = {}
        for lst in (
            newly_added,
            extras["last_journal_push"]["trades"],
            extras["unpushed_trades"],
            needs_review_trades,
        ):
            for t in lst:
                tid = t.get("id")
                if tid is not None:
                    trades_for_review[int(tid)] = t

        sig_cache: dict[int, dict[str, Any] | None] = {}
        all_trades_for_ctx = self.db.list_trades(limit=None)
        for tid, t in trades_for_review.items():
            sig_obj = None
            sid = t.get("signal_id")
            if sid is not None:
                sid_i = int(sid)
                if sid_i not in sig_cache:
                    sig_cache[sid_i] = self.db.get_signal(sid_i)
                sig_obj = sig_cache[sid_i]
            others = [x for x in all_trades_for_ctx if int(x["id"]) != tid]
            review_map[str(tid)] = self._assess_trade_execution(t, sig_obj, others, rules)

        return {
            "synced_count": len(rolled),
            "newly_added_count": len(newly_added),
            "newly_added": newly_added,
            **extras,
            "needs_review_trades": needs_review_trades,
            "execution_reviews": review_map,
            "auto_tagging_guidance": (
                "Proactively review execution_reviews and recent chat context, then call tag_trade for every "
                "newly closed trade and item in needs_review_trades (do not wait for Zachary). Confirm or refine "
                "execution_tag, source credit/category, and a concise 1-line why_takeaway, and summarize what you tagged."
            ),
        }

    def tag_trade(self, trade_id: int, patch: dict[str, Any]) -> dict[str, Any]:
        if "category" in patch and patch["category"] and patch["category"] not in (*CATEGORIES, "Self", ""):
            raise ValidationError(f"Invalid category: {patch['category']}")
        if "execution_tag" in patch and patch["execution_tag"] not in EXECUTION_TAGS:
            raise ValidationError(f"Invalid execution_tag: {patch['execution_tag']}")
        try:
            return self.db.update_trade(int(trade_id), patch)
        except KeyError as e:
            raise NotFoundError(str(e)) from e

    def get_scoreboard(self) -> dict[str, Any]:
        trades = self.db.list_trades(limit=None)
        accounts = self.db.list_x_accounts()
        tier_map = self.db.get_token_tier_map()

        wins = [t for t in trades if float(t["net_ex_funding"]) > 0]
        losses = [t for t in trades if float(t["net_ex_funding"]) < 0]
        total_ex = round(sum(float(t["net_ex_funding"]) for t in trades), 2)
        total_fund = round(sum(float(t["funding"]) for t in trades), 2)
        total_incl = round(sum(float(t["net_incl_funding"]) for t in trades), 2)
        win_rate = round((len(wins) / len(trades)) * 100.0, 1) if trades else 0.0

        biggest_win = max(trades, key=lambda t: float(t["net_ex_funding"]), default=None)
        biggest_loss = min(trades, key=lambda t: float(t["net_ex_funding"]), default=None)

        # P&L by Coin
        by_coin: dict[str, dict[str, Any]] = {}
        for t in trades:
            c = t["coin"]
            entry = by_coin.setdefault(
                c,
                {
                    "coin": c,
                    "tier": (tier_map.get(c.upper()) or {}).get("tier", "unranked"),
                    "trades": 0,
                    "wins": 0,
                    "net_ex_funding": 0.0,
                    "funding": 0.0,
                    "net_incl_funding": 0.0,
                },
            )
            entry["trades"] += 1
            if float(t["net_ex_funding"]) > 0:
                entry["wins"] += 1
            entry["net_ex_funding"] = round(entry["net_ex_funding"] + float(t["net_ex_funding"]), 2)
            entry["funding"] = round(entry["funding"] + float(t["funding"]), 2)
            entry["net_incl_funding"] = round(entry["net_incl_funding"] + float(t["net_incl_funding"]), 2)
        for v in by_coin.values():
            v["win_rate"] = round((v["wins"] / v["trades"]) * 100.0, 1) if v["trades"] else 0.0
        pnl_by_coin = sorted(by_coin.values(), key=lambda x: x["net_incl_funding"], reverse=True)

        # P&L by X Account (personal priority order + credited P&L of trades taken)
        handle_lookup: dict[str, str] = {}
        for a in accounts:
            handle_lookup[a["handle"].lower()] = a["handle"]
            handle_lookup[a["display_name"].lower()] = a["handle"]

        credit_stats: dict[str, dict[str, Any]] = {}
        for t in trades:
            raw_credit = str(t.get("credit") or "Unassigned").strip() or "Unassigned"
            parts = [p.strip() for p in raw_credit.split("+") if p.strip()]
            credits = list(dict.fromkeys(handle_lookup.get(p.lower(), p) for p in parts)) or ["Unassigned"]
            share_count = len(credits)
            is_conf = share_count > 1
            share_ex = float(t["net_ex_funding"]) / share_count
            share_incl = float(t["net_incl_funding"]) / share_count
            is_win = float(t["net_ex_funding"]) > 0
            for canonical in credits:
                st = credit_stats.setdefault(
                    canonical,
                    {
                        "credit": canonical,
                        "trades": 0,
                        "wins": 0,
                        "pnl_ex": 0.0,
                        "pnl_incl": 0.0,
                        "solo_trades": 0,
                        "solo_wins": 0,
                        "solo_pnl": 0.0,
                        "confluence_trades": 0,
                        "confluence_wins": 0,
                        "confluence_pnl": 0.0,
                    },
                )
                st["trades"] += 1
                if is_win:
                    st["wins"] += 1
                st["pnl_ex"] += share_ex
                st["pnl_incl"] += share_incl
                if is_conf:
                    st["confluence_trades"] += 1
                    if is_win:
                        st["confluence_wins"] += 1
                    st["confluence_pnl"] += share_incl
                else:
                    st["solo_trades"] += 1
                    if is_win:
                        st["solo_wins"] += 1
                    st["solo_pnl"] += share_incl

        account_scoreboard: list[dict[str, Any]] = []
        seen_handles: set[str] = set()
        for a in accounts:
            h = a["handle"]
            seen_handles.add(h)
            st = credit_stats.get(
                h,
                {
                    "trades": 0,
                    "wins": 0,
                    "pnl_ex": 0.0,
                    "pnl_incl": 0.0,
                    "solo_trades": 0,
                    "solo_wins": 0,
                    "solo_pnl": 0.0,
                    "confluence_trades": 0,
                    "confluence_wins": 0,
                    "confluence_pnl": 0.0,
                },
            )
            account_scoreboard.append(
                {
                    "id": a["id"],
                    "rank": a["rank"],
                    "handle": h,
                    "display_name": a["display_name"],
                    "category": a["category"],
                    "signal_role": a.get("signal_role") or "full",
                    "active": bool(a["active"]),
                    "trades_credited": st["trades"],
                    "wins": st["wins"],
                    "win_rate": round((st["wins"] / st["trades"]) * 100.0, 1) if st["trades"] else 0.0,
                    "credited_pnl": round(st["pnl_incl"], 2),
                    "credited_pnl_ex_funding": round(st["pnl_ex"], 2),
                    "solo_trades": st["solo_trades"],
                    "solo_win_rate": round((st["solo_wins"] / st["solo_trades"]) * 100.0, 1) if st["solo_trades"] else 0.0,
                    "solo_pnl": round(st["solo_pnl"], 2),
                    "confluence_trades": st["confluence_trades"],
                    "confluence_win_rate": (
                        round((st["confluence_wins"] / st["confluence_trades"]) * 100.0, 1)
                        if st["confluence_trades"]
                        else 0.0
                    ),
                    "confluence_pnl": round(st["confluence_pnl"], 2),
                    "notes": a["notes"],
                }
            )
        extra_credits = [
            {
                "credit": k,
                "trades_credited": v["trades"],
                "wins": v["wins"],
                "win_rate": round((v["wins"] / v["trades"]) * 100.0, 1) if v["trades"] else 0.0,
                "credited_pnl": round(v["pnl_incl"], 2),
            }
            for k, v in credit_stats.items()
            if k not in seen_handles
        ]

        # P&L by Execution Tag
        by_tag: dict[str, dict[str, Any]] = {}
        for t in trades:
            tag = str(t.get("execution_tag") or "Untagged").strip() or "Untagged"
            e = by_tag.setdefault(tag, {"tag": tag, "trades": 0, "wins": 0, "net_incl_funding": 0.0})
            e["trades"] += 1
            if float(t["net_ex_funding"]) > 0:
                e["wins"] += 1
            e["net_incl_funding"] = round(e["net_incl_funding"] + float(t["net_incl_funding"]), 2)
        pnl_by_tag = sorted(by_tag.values(), key=lambda x: x["net_incl_funding"], reverse=True)

        return {
            "totals": {
                "closed_trades": len(trades),
                "wins": len(wins),
                "losses": len(losses),
                "win_rate_pct": win_rate,
                "net_ex_funding": total_ex,
                "funding": total_fund,
                "net_incl_funding": total_incl,
                "biggest_win": (
                    f"{biggest_win['coin']} {biggest_win['direction']} +${biggest_win['net_ex_funding']:.2f}"
                    if biggest_win and float(biggest_win["net_ex_funding"]) > 0
                    else None
                ),
                "biggest_loss": (
                    f"{biggest_loss['coin']} {biggest_loss['direction']} ${biggest_loss['net_ex_funding']:.2f}"
                    if biggest_loss and float(biggest_loss["net_ex_funding"]) < 0
                    else None
                ),
            },
            "accounts": account_scoreboard,
            "other_credits": extra_credits,
            "pnl_by_coin": pnl_by_coin,
            "pnl_by_tag": pnl_by_tag,
            "trades": trades,
        }

    # --- Webhook Push Triggers (pi-server -> Grok Bot) ---

    def get_webhook_status(self) -> dict[str, Any]:
        saved = self.db.get_setting("webhook_status", {}) or {}
        return {
            "scan_configured": bool(self.settings.scan_webhook_url),
            "journal_configured": bool(self.settings.journal_webhook_url),
            "last_scan": saved.get("last_scan"),
            "last_journal": saved.get("last_journal"),
        }

    def _record_webhook_result(self, kind: str, result: dict[str, Any]) -> None:
        sanitized: dict[str, Any] = {
            "at": datetime.now(self.settings.tz).strftime("%Y-%m-%d %H:%M ET"),
        }
        for key in ("sent", "status", "skipped", "slot", "reason"):
            if key in result:
                sanitized[key] = result[key]
        if result.get("error"):
            sanitized["error"] = str(result["error"])[:200]
        self.db.update_setting_dict("webhook_status", {kind: sanitized})

    def trigger_scan_webhook(self, *, slot: str = "manual", force: bool = False, opener: Any = None) -> dict[str, Any]:
        url = self.settings.scan_webhook_url
        if not url:
            res = {"sent": False, "slot": slot, "reason": "PERPDESK_SCAN_WEBHOOK_URL not configured in .env"}
            self._record_webhook_result("last_scan", res)
            return res

        # Refresh wallet alerts + live scan config before waking Grok
        try:
            self.poll_tracked_wallets()
        except Exception as e:
            log.warning("Pre-webhook wallet poll warning: %s", e)

        cfg = self.get_scan_config(include_live_book=True)
        if cfg.get("halted") and not force:
            res = {"sent": False, "slot": slot, "skipped": True, "reason": "halted_or_paused"}
            self._record_webhook_result("last_scan", res)
            return res

        # Trigger-only payload: Grok fetches scan config + wallet alerts live via MCP
        # (get_scan_config / get_wallet_alerts). Alerts are NOT marked seen here; they
        # stay unseen until Grok calls get_wallet_alerts(mark_seen=true).
        payload = {
            "event": "perpdesk_signal_scan",
            "slot_et": slot,
            "triggered_at_et": datetime.now(self.settings.tz).strftime("%Y-%m-%d %H:%M ET"),
            "unseen_wallet_alerts_count": self.db.count_wallet_events(unseen_only=True),
            "fetch_via_mcp": ["get_scan_config", "get_wallet_alerts"],
        }
        res = post_webhook(
            url,
            payload,
            secret=self.settings.scan_webhook_secret,
            opener=opener,
        )
        res["slot"] = slot
        self._record_webhook_result("last_scan", res)
        return res

    def trigger_journal_webhook(self, *, slot: str = "manual", force: bool = False, opener: Any = None) -> dict[str, Any]:
        url = self.settings.journal_webhook_url
        if not url:
            res = {"sent": False, "slot": slot, "reason": "PERPDESK_JOURNAL_WEBHOOK_URL not configured in .env"}
            self._record_webhook_result("last_journal", res)
            return res

        sync_res = self.sync_journal()
        now_et = datetime.now(self.settings.tz)
        is_sunday = now_et.weekday() == 6
        # Report every trade added since the previous successful journal push (not just
        # what this push's own sync added; the 30m background sync usually gets there first).
        prev_cursor = int(self._journal_push_state().get("last_trade_id") or 0)
        pending = self.db.list_trades_after_id(prev_cursor, limit=100)
        has_new = len(pending) > 0

        if not force and not has_new and not is_sunday:
            res = {"sent": False, "slot": slot, "skipped": True, "reason": "no_new_closed_trades"}
            self._record_webhook_result("last_journal", res)
            return res

        # Trigger-only payload (no embedded trades/scoreboard) to stay well under
        # Grok webhook body limits. Compact trade IDs let Grok fetch details via MCP.
        new_ids = [int(t["id"]) for t in pending]
        payload: dict[str, Any] = {
            "event": "perpdesk_daily_journal",
            "slot_et": slot,
            "triggered_at_et": now_et.strftime("%Y-%m-%d %H:%M ET"),
            "is_sunday_scoreboard": is_sunday or force,
            "newly_added_count": len(new_ids),
            "newly_added_trade_ids": new_ids,
            "since_trade_id": prev_cursor,
            "fetch_via_mcp": ["sync_journal", "get_scoreboard"],
        }

        res = post_webhook(
            url,
            payload,
            secret=self.settings.journal_webhook_secret,
            opener=opener,
        )
        if res.get("sent"):
            self.db.set_setting(
                "journal_push_state",
                {
                    "last_trade_id": max(new_ids) if new_ids else prev_cursor,
                    "trade_ids": new_ids,
                    "pushed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "slot_et": slot,
                },
            )
        res["slot"] = slot
        res["trade_ids"] = new_ids
        self._record_webhook_result("last_journal", res)
        return res

    # --- Dashboard Aggregate Payload (UI) ---

    def get_dashboard_payload(self, *, refresh_live: bool = True) -> dict[str, Any]:
        live_book = None
        live_error = None
        if refresh_live:
            try:
                live_book = self.get_live_book()
            except Exception as e:
                live_error = str(e)
        return {
            "wallet": self.db.get_user_wallet(),
            "rules": self.db.get_rules(),
            "webhooks": self.get_webhook_status(),
            "x_accounts": self.db.list_x_accounts(),
            "tracked_wallets": self.db.list_tracked_wallets(),
            "token_tiers": self.db.list_token_tiers(),
            "signals": self.db.list_signals(limit=40),
            "wallet_events": self.db.list_wallet_events(unseen_only=False, limit=25),
            "scoreboard": self.get_scoreboard(),
            "live_book": live_book,
            "live_error": live_error,
            "categories": list(CATEGORIES),
            "token_tier_options": list(TOKEN_TIERS),
            "execution_tags": list(EXECUTION_TAGS),
        }
