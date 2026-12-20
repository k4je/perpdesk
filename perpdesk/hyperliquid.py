"""Zero-dependency client for the free Hyperliquid Info API (main + HIP-3 xyz/io dexes)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any


class HyperliquidError(RuntimeError):
    """Raised when a Hyperliquid API call fails."""


def parse_coin_dex(coin: str) -> tuple[str, str]:
    """Return (dex, normalized_coin) e.g. 'xyz:NVDA' -> ('xyz', 'xyz:NVDA'), 'BTC' -> ('', 'BTC')."""
    raw = str(coin or "").strip()
    if not raw:
        raise ValueError("coin is required")
    if ":" in raw:
        dex, sym = raw.split(":", 1)
        dex = dex.strip().lower()
        sym = sym.strip().upper()
        return dex, f"{dex}:{sym}"
    # Preserve Hyperliquid k-prefix memes like kPEPE, kBONK, kSHIB
    if len(raw) > 1 and raw[0] in ("k", "K") and raw[1:].isalpha() and raw.upper() in (
        "KPEPE", "KBONK", "KSHIB", "KFLOKI", "KLUNC", "KNEIRO", "KDOGS",
    ):
        return "", "k" + raw[1:].upper()
    return "", raw.upper()


class HyperliquidClient:
    """Read-only HTTP client for https://api.hyperliquid.xyz/info."""

    def __init__(self, url: str = "https://api.hyperliquid.xyz/info", timeout: float = 12.0):
        self.url = url
        self.timeout = timeout
        self._outcome_meta_cache: tuple[float, dict[int, dict[str, Any]]] | None = None

    def post(self, payload: dict[str, Any]) -> Any:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "PerpDesk/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise HyperliquidError(f"Hyperliquid HTTP {e.code}: {body}") from e
        except Exception as e:
            raise HyperliquidError(f"Hyperliquid request failed: {e}") from e

    # --- Market Data ---

    def get_all_mids(self, dex: str = "") -> dict[str, float]:
        payload: dict[str, Any] = {"type": "allMids"}
        if dex:
            payload["dex"] = dex
        raw = self.post(payload) or {}
        return {k: float(v) for k, v in raw.items()}

    def get_meta_and_asset_ctxs(self, dex: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        payload: dict[str, Any] = {"type": "metaAndAssetCtxs"}
        if dex:
            payload["dex"] = dex
        raw = self.post(payload)
        if not isinstance(raw, list) or len(raw) < 2:
            return [], []
        universe = (raw[0] or {}).get("universe") or []
        ctxs = raw[1] or []
        return universe, ctxs

    def get_asset_context(self, coin: str) -> dict[str, Any] | None:
        dex, norm = parse_coin_dex(coin)
        universe, ctxs = self.get_meta_and_asset_ctxs(dex)
        target_upper = norm.upper()
        for meta, ctx in zip(universe, ctxs):
            name = str(meta.get("name") or "")
            if name.upper() == target_upper or (dex and f"{dex}:{name}".upper() == target_upper):
                mark = _flt(ctx.get("markPx"))
                mid = _flt(ctx.get("midPx")) or mark
                oracle = _flt(ctx.get("oraclePx")) or mark
                oi = _flt(ctx.get("openInterest"))
                funding = _flt(ctx.get("funding"))
                day_vlm = _flt(ctx.get("dayNtlVlm"))
                prev_day_px = _flt(ctx.get("prevDayPx"))
                return {
                    "coin": name,
                    "dex": dex,
                    "mark_px": mark,
                    "mid_px": mid,
                    "oracle_px": oracle,
                    "prev_day_px": prev_day_px,
                    "open_interest": oi,
                    "oi_usd": round(oi * mark, 2) if oi and mark else 0.0,
                    "funding_hourly": funding,
                    "funding_annual_pct": round(funding * 876000.0, 2),
                    "day_ntl_vlm": round(day_vlm, 2),
                    "max_leverage": float(meta.get("maxLeverage") or 1),
                    "sz_decimals": int(meta.get("szDecimals") or 2),
                }
        return None

    def get_l2_book(self, coin: str, n_sig_figs: int | None = None) -> dict[str, Any]:
        _, norm = parse_coin_dex(coin)
        payload: dict[str, Any] = {"type": "l2Book", "coin": norm}
        if n_sig_figs is not None:
            payload["nSigFigs"] = int(n_sig_figs)
        return self.post(payload) or {}

    def get_candles(
        self, coin: str, interval: str, start_time_ms: int, end_time_ms: int
    ) -> list[dict[str, Any]]:
        _, norm = parse_coin_dex(coin)
        raw = self.post(
            {
                "type": "candleSnapshot",
                "req": {
                    "coin": norm,
                    "interval": interval,
                    "startTime": int(start_time_ms),
                    "endTime": int(end_time_ms),
                },
            }
        )
        if not isinstance(raw, list):
            return []
        out = []
        for c in raw:
            out.append(
                {
                    "t": int(c.get("t", 0)),
                    "T": int(c.get("T", 0)),
                    "o": _flt(c.get("o")),
                    "h": _flt(c.get("h")),
                    "l": _flt(c.get("l")),
                    "c": _flt(c.get("c")),
                    "v": _flt(c.get("v")),
                }
            )
        out.sort(key=lambda x: x["t"])
        return out

    def get_predicted_fundings(self) -> dict[str, dict[str, float]]:
        """Return {COIN_UPPER: {venue: annual_pct}} from HL predictedFundings."""
        raw = self.post({"type": "predictedFundings"})
        result: dict[str, dict[str, float]] = {}
        if not isinstance(raw, list):
            return result
        for entry in raw:
            if not isinstance(entry, list) or len(entry) < 2:
                continue
            coin = str(entry[0]).upper()
            venues = entry[1] or []
            vmap: dict[str, float] = {}
            for item in venues:
                if not isinstance(item, list) or len(item) < 2 or not isinstance(item[1], dict):
                    continue
                vname = str(item[0])
                rate = _flt(item[1].get("fundingRate"))
                interval_h = _flt(item[1].get("fundingIntervalHours")) or 1.0
                hourly = rate / interval_h if interval_h else rate
                vmap[vname] = round(hourly * 876000.0, 2)
            if vmap:
                result[coin] = vmap
        return result

    # --- User / Wallet State ---

    def get_spot_state(self, address: str) -> dict[str, Any]:
        return self.post({"type": "spotClearinghouseState", "user": address}) or {}

    def get_perp_state(self, address: str, dex: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {"type": "clearinghouseState", "user": address}
        if dex:
            payload["dex"] = dex
        return self.post(payload) or {}

    def get_open_orders(self, address: str, dex: str = "") -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"type": "frontendOpenOrders", "user": address}
        if dex:
            payload["dex"] = dex
        res = self.post(payload)
        return res if isinstance(res, list) else []

    def get_user_fills_by_time(
        self, address: str, start_time_ms: int, end_time_ms: int | None = None
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "type": "userFillsByTime",
            "user": address,
            "startTime": int(start_time_ms),
            "aggregateByTime": False,
        }
        if end_time_ms is not None:
            payload["endTime"] = int(end_time_ms)
        res = self.post(payload)
        return res if isinstance(res, list) else []

    def get_user_funding(self, address: str, start_time_ms: int) -> list[dict[str, Any]]:
        res = self.post(
            {
                "type": "userFunding",
                "user": address,
                "startTime": int(start_time_ms),
            }
        )
        return res if isinstance(res, list) else []

    def get_delegator_summary(self, address: str) -> dict[str, Any]:
        return self.post({"type": "delegatorSummary", "user": address}) or {}

    def get_outcome_meta(self, cache_ttl_seconds: float = 300.0) -> dict[int, dict[str, Any]]:
        """Return {outcome_id: outcome_dict} from Hyperliquid HIP-4 outcomeMeta (cached)."""
        now = time.monotonic()
        if self._outcome_meta_cache and (now - self._outcome_meta_cache[0]) < cache_ttl_seconds:
            return self._outcome_meta_cache[1]
        raw = self.post({"type": "outcomeMeta"}) or {}
        by_id: dict[int, dict[str, Any]] = {}
        for item in raw.get("outcomes") or []:
            oid = item.get("outcome")
            if oid is not None:
                try:
                    by_id[int(oid)] = item
                except (TypeError, ValueError):
                    continue
        self._outcome_meta_cache = (now, by_id)
        return by_id


def _flt(val: Any) -> float:
    try:
        return float(val) if val is not None else 0.0
    except (TypeError, ValueError):
        return 0.0
