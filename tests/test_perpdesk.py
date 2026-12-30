"""Unit and integration tests for Perp Desk (DB, analytics, fill rollup, MCP, security invariants)."""

from __future__ import annotations

import json
import dataclasses
import time
import os
import sqlite3
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from perpdesk import cli
from perpdesk.analytics import (
    analyze_l2_book,
    analyze_timeframe,
    calculate_position_sizing,
    rollup_closed_trades,
)
from perpdesk.config import Settings
from perpdesk.db import DEFAULT_RULES, Database
from perpdesk.hyperliquid import HyperliquidError
from perpdesk.scheduler import BackgroundScheduler, parse_hhmm_list
from perpdesk.server import PerpDeskHTTPServer
from perpdesk.service import PerpDeskService
from perpdesk.web import render_app_html
from perpdesk.webhooks import post_webhook


class FakeHyperliquidClient:
    """Deterministic fake HL client for unit/integration testing."""

    def get_all_mids(self, dex: str = "") -> dict[str, float]:
        return {"HYPE": 60.0, "BTC": 50000.0, "ZEC": 700.0}

    def get_spot_state(self, address: str) -> dict[str, Any]:
        return {
            "balances": [
                {"coin": "USDC", "total": "880.0"},
                {"coin": "HYPE", "total": "2.0"},
                {"coin": "MAX", "total": "9999.0"},
            ]
        }

    def get_perp_state(self, address: str, dex: str = "") -> dict[str, Any]:
        if dex:
            return {"assetPositions": []}
        return {
            "assetPositions": [
                {
                    "position": {
                        "coin": "ZEC",
                        "szi": "1.0",
                        "entryPx": "650.0",
                        "positionValue": "680.0",
                        "unrealizedPnl": "30.0",
                        "leverage": {"type": "cross", "value": 5},
                    }
                }
            ]
        }

    def get_open_orders(self, address: str, dex: str = "") -> list[dict[str, Any]]:
        if dex:
            return []
        return [
            {
                "coin": "ZEC",
                "side": "A",
                "reduceOnly": True,
                "isTrigger": True,
                "orderType": "Stop Market",
                "triggerPx": "630.0",
                "limitPx": "625.0",
                "sz": "0",
            }
        ]

    def get_meta_and_asset_ctxs(self, dex: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if dex:
            return [], []
        universe = [
            {"name": "BTC", "szDecimals": 4, "maxLeverage": 40},
            {"name": "ZEC", "szDecimals": 2, "maxLeverage": 10},
        ]
        ctxs = [
            {
                "markPx": "50000",
                "midPx": "50000",
                "oraclePx": "50000",
                "prevDayPx": "49000",
                "openInterest": "2000",
                "funding": "0.0000125",
                "dayNtlVlm": "500000000",
            },
            {
                "markPx": "680",
                "midPx": "680",
                "oraclePx": "680",
                "prevDayPx": "650",
                "openInterest": "50000",
                "funding": "0.00001",
                "dayNtlVlm": "45000000",
            },
        ]
        return universe, ctxs

    def get_asset_context(self, coin: str) -> dict[str, Any] | None:
        if coin.upper() == "ZEC":
            return {
                "coin": "ZEC",
                "dex": "",
                "mark_px": 680.0,
                "mid_px": 680.0,
                "oracle_px": 680.0,
                "prev_day_px": 650.0,
                "open_interest": 50000.0,
                "oi_usd": 34000000.0,
                "funding_hourly": 0.00001,
                "funding_annual_pct": 8.76,
                "day_ntl_vlm": 45000000.0,
                "max_leverage": 10.0,
                "sz_decimals": 2,
            }
        if coin.upper() == "BTC":
            return {
                "coin": "BTC",
                "dex": "",
                "mark_px": 50000.0,
                "mid_px": 50000.0,
                "oracle_px": 50000.0,
                "prev_day_px": 49000.0,
                "open_interest": 2000.0,
                "oi_usd": 100000000.0,
                "funding_hourly": 0.0000125,
                "funding_annual_pct": 10.95,
                "day_ntl_vlm": 500000000.0,
                "max_leverage": 40.0,
                "sz_decimals": 4,
            }
        return None

    def get_candles(self, coin: str, interval: str, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
        base = 650.0 if coin.upper() == "ZEC" else 49000.0
        step = 1.0 if coin.upper() == "ZEC" else 50.0
        candles = []
        for i in range(60):
            c = base + i * step * 0.5
            candles.append(
                {
                    "t": start_ms + i * 3600000,
                    "T": start_ms + (i + 1) * 3600000,
                    "o": c - step * 0.3,
                    "h": c + step * 1.2,
                    "l": c - step * 1.1,
                    "c": c,
                    "v": 1000.0,
                }
            )
        return candles

    def get_l2_book(self, coin: str, n_sig_figs: int | None = None) -> dict[str, Any]:
        mid = 680.0 if coin.upper() == "ZEC" else 50000.0
        return {
            "levels": [
                [
                    {"px": str(mid - 0.1), "sz": "100"},
                    {"px": str(mid - 2.0), "sz": "200"},
                    {"px": str(mid - 5.0), "sz": "300"},
                ],
                [
                    {"px": str(mid + 0.1), "sz": "100"},
                    {"px": str(mid + 2.0), "sz": "180"},
                    {"px": str(mid + 5.0), "sz": "250"},
                ],
            ]
        }

    def get_predicted_fundings(self) -> dict[str, dict[str, float]]:
        return {"ZEC": {"HlPerp": 8.76, "BinPerp": 9.1}, "BTC": {"HlPerp": 10.95}}

    def get_user_fills_by_time(self, address: str, start_time_ms: int, end_time_ms: int | None = None) -> list[dict[str, Any]]:
        t0 = start_time_ms + 20 * 86400 * 1000
        return [
            {"coin": "ZEC", "side": "B", "sz": "1.0", "px": "650.0", "fee": "0.30", "closedPnl": "0", "time": t0, "tid": 1},
            {"coin": "ZEC", "side": "A", "sz": "0.5", "px": "680.0", "fee": "0.15", "closedPnl": "15.0", "time": t0 + 3600000, "tid": 2},
            {"coin": "ZEC", "side": "A", "sz": "0.5", "px": "700.0", "fee": "0.15", "closedPnl": "25.0", "time": t0 + 7200000, "tid": 3},
            # Losing averaged-down trade + flip
            {"coin": "BTC", "side": "B", "sz": "0.02", "px": "50000", "fee": "0.50", "closedPnl": "0", "time": t0 + 10000, "tid": 4},
            {"coin": "BTC", "side": "B", "sz": "0.02", "px": "49500", "fee": "0.50", "closedPnl": "0", "time": t0 + 20000, "tid": 5},
            {"coin": "BTC", "side": "A", "sz": "0.04", "px": "49000", "fee": "1.00", "closedPnl": "-30.0", "time": t0 + 30000, "tid": 6},
        ]

    def get_user_funding(self, address: str, start_time_ms: int) -> list[dict[str, Any]]:
        t0 = start_time_ms + 20 * 86400 * 1000
        return [
            {"time": t0 + 3600000, "delta": {"type": "funding", "coin": "ZEC", "usdc": "-0.40"}},
        ]

    def get_delegator_summary(self, address: str) -> dict[str, Any]:
        return {"delegated": "300000", "undelegated": "0"}


class PerpDeskTests(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.db_path = Path(self.td.name) / "perpdesk.db"
        self.settings = Settings(
            host="127.0.0.1",
            port=0,
            timezone_name="America/New_York",
            data_dir=Path(self.td.name),
            db_path=self.db_path,
            backup_dir=Path(self.td.name) / "backups",
            api_token="super-secret-test-token",
            block_ui_on_funnel=True,
            wallet_address="0x1111111111111111111111111111111111111111",
            wallet_label="test-wallet",
            scheduler_enabled=False,
            oi_poll_minutes=15,
            sync_poll_minutes=30,
        )
        self.db = Database(
            self.db_path,
            wallet_address=self.settings.wallet_address,
            wallet_label=self.settings.wallet_label,
        )
        self.hl = FakeHyperliquidClient()
        self.service = PerpDeskService(self.db, self.hl, self.settings)

    def tearDown(self) -> None:
        self.td.cleanup()

    def test_seed_and_reordering_and_tokens(self) -> None:
        accs = self.db.list_x_accounts()
        self.assertEqual(len(accs), 3)
        self.assertEqual(accs[0]["handle"], "example_momentum")
        self.assertEqual(accs[0]["category"], "Market")

        # Reorder puts example_macro first
        ids = [a["id"] for a in accs]
        reordered_ids = [ids[2], ids[0], ids[1]]
        after = self.db.reorder_x_accounts(reordered_ids)
        self.assertEqual(after[0]["handle"], "example_macro")
        self.assertEqual(after[0]["rank"], 1)

        # Add & move token tier
        tok = self.db.upsert_token_tier({"coin": "xyz:tsla", "tier": "short_candidate", "notes": "Fade pops"})
        self.assertEqual(tok["coin"], "xyz:TSLA")
        self.assertEqual(tok["tier"], "short_candidate")

    def test_l2_book_and_liquidity_gate(self) -> None:
        good_book = self.hl.get_l2_book("ZEC")
        res = analyze_l2_book(good_book, rules=DEFAULT_RULES)
        self.assertTrue(res["available"])
        self.assertEqual(res["gate_status"], "pass")
        self.assertLess(res["spread_bps"], 5.0)

        thin_book = {
            "levels": [
                [{"px": "100.0", "sz": "10"}],
                [{"px": "100.5", "sz": "10"}],
            ]
        }
        bad = analyze_l2_book(thin_book, rules=DEFAULT_RULES)
        self.assertEqual(bad["gate_status"], "fail")

    def test_scaled_tranche_sizing_keeps_exact_1r(self) -> None:
        sizing = calculate_position_sizing(
            account_value_usd=1000.0,
            side="long",
            entry_px=100.0,
            stop_px=90.0,
            tp1_px=115.0,
            tp2_px=125.0,
            add_px=95.0,
            risk_pct=3.0,
            max_leverage=20.0,
            sz_decimals=2,
            funding_hourly=0.00001,
            atr_1h=3.0,
            rules=DEFAULT_RULES,
        )
        # Single entry: $30 risk / $10 stop = 3.0 coins
        self.assertAlmostEqual(sizing["recommended_size"], 3.0, places=2)
        self.assertAlmostEqual(sizing["planned_risk_usd"], 30.0, places=2)
        # Scaled 60/40 tranches: blended avg = 98, stop dist = 8 -> 3.75 coins total -> STILL ~$30 total risk!
        sp = sizing["scaled_plan"]
        self.assertIsNotNone(sp)
        self.assertAlmostEqual(sp["combined_risk_usd"], 30.0, delta=0.5)
        self.assertGreater(sp["combined_size"], sizing["recommended_size"])

    def test_preferred_max_leverage_cap_and_chart_candles(self) -> None:
        # Default (preferred_max_leverage=0) allows full HL maxLeverage (40x on BTC, so 20x tight-stop sizing is NOT capped!)
        tight_default = calculate_position_sizing(
            account_value_usd=1000.0,
            side="long",
            entry_px=50000.0,
            stop_px=49950.0,  # 0.1% stop -> raw 2% risk = 20x effective leverage
            tp1_px=50100.0,
            tp2_px=50200.0,
            add_px=None,
            risk_pct=2.0,
            max_leverage=40.0,
            sz_decimals=4,
            funding_hourly=0.00001,
            atr_1h=200.0,
            rules=DEFAULT_RULES,
        )
        self.assertEqual(tight_default["effective_max_leverage"], 40.0)
        self.assertFalse(tight_default["capped_by_max_leverage"])
        self.assertAlmostEqual(tight_default["effective_leverage"], 20.0, places=1)

        # Optional custom cap (e.g. 15x) caps when explicitly set > 0
        custom_rules = dict(DEFAULT_RULES, preferred_max_leverage=15.0)
        tight_capped = calculate_position_sizing(
            account_value_usd=1000.0,
            side="long",
            entry_px=50000.0,
            stop_px=49950.0,
            tp1_px=50100.0,
            tp2_px=50200.0,
            add_px=None,
            risk_pct=2.0,
            max_leverage=40.0,
            sz_decimals=4,
            funding_hourly=0.00001,
            atr_1h=200.0,
            rules=custom_rules,
        )
        self.assertEqual(tight_capped["effective_max_leverage"], 15.0)
        self.assertTrue(tight_capped["capped_by_max_leverage"])
        self.assertLessEqual(tight_capped["effective_leverage"], 15.0)

        # Chart brief: MCP stays lean (no candles), UI gets chart_series
        lean = self.service.get_chart_and_liquidity("BTC", side="long", include_candles=False)
        self.assertNotIn("chart_series", lean)
        self.assertEqual(lean["market"]["effective_max_leverage"], 40.0)
        self.assertEqual(lean["market"]["max_leverage"], 40.0)

        with_candles = self.service.get_chart_and_liquidity("BTC", side="long", include_candles=True)
        self.assertIn("chart_series", with_candles)
        self.assertGreater(len(with_candles["chart_series"]["4h"]), 20)

    def test_webhook_push_scheduling_and_pause_guard(self) -> None:
        self.assertEqual(parse_hhmm_list("7:00, 11:00, 16:00, 20:00, bad"), ["07:00", "11:00", "16:00", "20:00"])

        captured: list[tuple[str, dict[str, str], dict[str, Any]]] = []

        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"success":true}'

        def fake_opener(req, timeout=30):
            hdrs = {k.lower(): v for k, v in req.header_items()}
            captured.append((req.full_url, hdrs, json.loads(req.data.decode("utf-8"))))
            return FakeResp()

        wh_settings = Settings(
            host="127.0.0.1",
            port=0,
            timezone_name="America/New_York",
            data_dir=Path(self.td.name),
            db_path=self.db_path,
            backup_dir=Path(self.td.name) / "backups",
            api_token="tok",
            block_ui_on_funnel=True,
            wallet_address="0x1111111111111111111111111111111111111111",
            wallet_label="test-wallet",
            scheduler_enabled=False,
            oi_poll_minutes=15,
            sync_poll_minutes=30,
            scan_webhook_url="https://example.invalid/scan",
            scan_webhook_secret="scan-sec-123",
            journal_webhook_url="https://example.invalid/journal",
            journal_webhook_secret="jour-sec-456",
        )
        svc = PerpDeskService(self.db, self.hl, wh_settings)

        # Manual scan push sends Bearer + HMAC signature
        res = svc.trigger_scan_webhook(slot="07:00", opener=fake_opener)
        self.assertTrue(res["sent"])
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][1]["authorization"], "Bearer scan-sec-123")
        self.assertIn("x-perpdesk-signature", captured[0][1])
        self.assertEqual(captured[0][2]["event"], "perpdesk_signal_scan")
        # Trigger-only: no embedded config/alerts, small body, alerts left unseen
        self.assertNotIn("scan_config", captured[0][2])
        self.assertNotIn("wallet_alerts", captured[0][2])
        self.assertLess(len(json.dumps(captured[0][2])), 1024)
        self.db.insert_wallet_event({"ts_ms": 1, "wallet_label": "w", "coin": "BTC", "event_type": "open", "side": "long"})
        unseen_before = len(self.db.list_wallet_events(unseen_only=True, limit=50))
        self.assertGreaterEqual(unseen_before, 1)
        svc.trigger_scan_webhook(slot="07:30", force=True, opener=fake_opener)
        self.assertEqual(len(self.db.list_wallet_events(unseen_only=True, limit=50)), unseen_before)
        captured.pop()

        # Journal push is trigger-only too
        jres = svc.trigger_journal_webhook(slot="06:30", force=True, opener=fake_opener)
        self.assertTrue(jres["sent"])
        jbody = captured.pop()[2]
        self.assertEqual(jbody["event"], "perpdesk_daily_journal")
        self.assertNotIn("newly_added", jbody)
        self.assertNotIn("scoreboard", jbody)
        self.assertIn("newly_added_trade_ids", jbody)

        # Manual pause skips scheduled push (zero waste)
        self.db.update_rules({"manual_pause": True})
        skipped = svc.trigger_scan_webhook(slot="11:00", force=False, opener=fake_opener)
        self.assertFalse(skipped["sent"])
        self.assertTrue(skipped["skipped"])
        self.assertEqual(len(captured), 1)

        # Scheduler dedupes per day + HH:MM
        self.db.update_rules({"manual_pause": False, "scan_times_et": "07:00, 11:00"})
        sched = BackgroundScheduler(svc, wh_settings)
        # Monkeypatch trigger_scan_webhook to use fake_opener
        orig = svc.trigger_scan_webhook
        svc.trigger_scan_webhook = lambda **kw: orig(opener=fake_opener, **kw)
        tz = ZoneInfo("America/New_York")
        t1 = datetime(2026, 12, 21, 11, 0, tzinfo=tz)
        out1 = sched.check_scheduled_webhooks(t1)
        out2 = sched.check_scheduled_webhooks(t1)
        self.assertEqual(len(out1), 1)
        self.assertEqual(len(out2), 0)  # deduped!

    def test_wallet_alert_ack_by_id_and_lookback(self) -> None:
        now_ms = int(time.time() * 1000)
        e1 = self.db.insert_wallet_event({"ts_ms": now_ms - 1000, "wallet_label": "w", "coin": "BTC", "event_type": "open"})
        e2 = self.db.insert_wallet_event({"ts_ms": now_ms - 500, "wallet_label": "w", "coin": "ETH", "event_type": "close"})
        read = self.service.get_wallet_alerts(mark_seen=False)
        self.assertEqual(read["count"], 2)
        # Alert arrives between read and ack; must NOT be consumed
        self.db.insert_wallet_event({"ts_ms": now_ms, "wallet_label": "w", "coin": "SOL", "event_type": "open"})
        ack = self.service.get_wallet_alerts(mark_seen_ids=[a["id"] for a in read["alerts"]])
        self.assertEqual(ack["marked_count"], 2)
        self.assertEqual(ack["unseen_remaining"], 1)
        # Lookback re-reads seen alerts without marking
        lb = self.service.get_wallet_alerts(include_seen=True, lookback_hours=24)
        self.assertEqual(lb["count"], 3)
        self.assertEqual(lb["total_in_window"], 3)
        self.assertEqual(lb["unseen_remaining"], 1)
        self.assertEqual({e1["id"], e2["id"]} & {a["id"] for a in lb["alerts"]}, {e1["id"], e2["id"]})
        with self.assertRaises(ValueError):
            self.service.get_wallet_alerts(mark_seen_ids=["x"])

    def test_journal_push_covers_presynced_trades(self) -> None:
        captured: list[dict] = []

        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"success":true}'

        def fake_opener(req, timeout=30):
            captured.append(json.loads(req.data.decode("utf-8")))
            return FakeResp()

        self.service.settings = dataclasses.replace(
            self.service.settings, journal_webhook_url="https://example.invalid/journal", journal_webhook_secret="s"
        )
        self.db.update_rules({"journal_start_ts_ms": 1})
        # Background sync adds trades BEFORE the push
        pre = self.service.sync_journal()
        self.assertEqual(pre["newly_added_count"], 2)
        ids = sorted(t["id"] for t in pre["newly_added"])
        res = self.service.trigger_journal_webhook(slot="06:30", force=True, opener=fake_opener)
        self.assertTrue(res["sent"])
        self.assertEqual(sorted(captured[-1]["newly_added_trade_ids"]), ids)
        self.assertEqual(captured[-1]["newly_added_count"], 2)
        # sync_journal afterwards returns the pushed trades in full
        after = self.service.sync_journal()
        self.assertEqual(after["newly_added_count"], 0)
        self.assertEqual(sorted(t["id"] for t in after["last_journal_push"]["trades"]), ids)
        self.assertEqual(after["unpushed_trades"], [])
        # Next push has nothing new (cursor advanced)
        self.service.trigger_journal_webhook(slot="06:30", force=True, opener=fake_opener)
        self.assertEqual(captured[-1]["newly_added_trade_ids"], [])

    def test_fill_rollup_and_scoreboard(self) -> None:
        # Set journal_start_ts_ms to 0 for test fills
        self.db.update_rules({"journal_start_ts_ms": 1})
        res = self.service.sync_journal()
        self.assertEqual(res["newly_added_count"], 2)

        trades = self.db.list_trades()
        zec = next(t for t in trades if t["coin"] == "ZEC")
        btc = next(t for t in trades if t["coin"] == "BTC")

        # ZEC: +15 + 25 - (0.30 + 0.15 + 0.15) = +39.40 ex funding; -0.40 funding -> +39.00 incl
        self.assertAlmostEqual(zec["net_ex_funding"], 39.40, places=2)
        self.assertAlmostEqual(zec["funding"], -0.40, places=2)
        self.assertAlmostEqual(zec["net_incl_funding"], 39.00, places=2)
        self.assertEqual(zec["averaged_into_loss"], 0)

        # BTC averaged down into a loss
        self.assertEqual(btc["averaged_into_loss"], 1)
        self.assertEqual(btc["entry_fills_count"], 2)

        # Credit ZEC to example_momentum + example_chartist and check scoreboard
        self.service.tag_trade(
            zec["id"],
            {"credit": "example_momentum + example_chartist", "category": "Market", "execution_tag": "Followed Plan"},
        )
        sb = self.service.get_scoreboard()
        mom = next(a for a in sb["accounts"] if a["handle"] == "example_momentum")
        ch = next(a for a in sb["accounts"] if a["handle"] == "example_chartist")
        self.assertAlmostEqual(mom["credited_pnl"], 19.50, places=2)
        self.assertAlmostEqual(mom["credited_pnl_ex_funding"], 19.70, places=2)
        self.assertAlmostEqual(ch["credited_pnl"], 19.50, places=2)
        self.assertAlmostEqual(ch["credited_pnl_ex_funding"], 19.70, places=2)
        self.assertEqual(mom["trades_credited"], 1)

    def test_http_security_and_mcp_tools(self) -> None:
        httpd = PerpDeskHTTPServer(("127.0.0.1", 0), self.service, self.settings)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # 1. Healthcheck is public
            with urllib.request.urlopen(f"{base}/healthz") as r:
                self.assertEqual(r.status, 200)

            # 2. Private UI works on LAN
            with urllib.request.urlopen(f"{base}/") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("Perp Desk", r.read().decode("utf-8"))

            # 3. Private UI & /ui/api/* return 403 on Tailscale Funnel
            for blocked in ("/", "/ui/api/dashboard"):
                req = urllib.request.Request(f"{base}{blocked}", headers={"Tailscale-Funnel-Request": "1"})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req)
                self.assertEqual(ctx.exception.code, 403)

            # 4. /mcp and /api/* return 401 without Bearer token
            req = urllib.request.Request(f"{base}/api/config")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 401)

            # 5. Authenticated MCP tools/list & calculate_trade_ticket
            def mcp_call(payload: dict[str, Any]) -> dict[str, Any]:
                r = urllib.request.Request(
                    f"{base}/mcp",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": "Bearer super-secret-test-token",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(r) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            listed = mcp_call({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            tool_names = [t["name"] for t in listed["result"]["tools"]]
            self.assertIn("get_scan_config", tool_names)
            self.assertIn("get_chart_and_liquidity", tool_names)
            self.assertIn("calculate_trade_ticket", tool_names)

            brief = mcp_call(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "get_chart_and_liquidity", "arguments": {"coin": "ZEC", "side": "long"}},
                }
            )
            self.assertFalse(brief["result"]["isError"])
            sc = brief["result"]["structuredContent"]
            self.assertEqual(sc["coin"], "ZEC")
            self.assertEqual(sc["liquidity_orderbook"]["gate_status"], "pass")

            ticket = mcp_call(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "calculate_trade_ticket",
                        "arguments": {
                            "coin": "ZEC",
                            "side": "long",
                            "entry_px": 680.0,
                            "add_px": 665.0,
                            "stop_px": 650.0,
                            "tp1_px": 725.0,
                            "tp2_px": 760.0,
                            "conviction": "high",
                            "sources": ["example_momentum"],
                            "tweet_url": "https://x.com/example_momentum/status/1234567890",
                            "category": "Market",
                        },
                    },
                }
            )
            self.assertFalse(ticket["result"]["isError"])
            tsc = ticket["result"]["structuredContent"]
            # Whole account = 880 USDC + 2 * 60 HYPE = $1000 (MAX excluded!)
            self.assertAlmostEqual(tsc["account_value_usd"], 1000.0, places=2)
            self.assertIsNotNone(tsc["sizing"]["scaled_plan"])
            self.assertIsNotNone(tsc["signal_id"])
            self.assertEqual(tsc["tweet_url"], "https://x.com/example_momentum/status/1234567890")
            self.assertEqual(tsc["source_urls"], ["https://x.com/example_momentum/status/1234567890"])

            # 6. log_signal persists normalized URLs and rejects unsafe schemes
            logged = mcp_call(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "log_signal",
                        "arguments": {
                            "coin": "BTC",
                            "side": "short",
                            "sources": ["example_chartist"],
                            "tweet_url": "x.com/example_chartist/status/999888777",
                            "source_urls": [
                                "javascript:alert(1)",
                                "https://x.com/example_chartist/status/999888777",
                                "https://x.com/example_macro/status/555444333",
                            ],
                            "status": "passed",
                            "thesis": "Fading resistance pop",
                        },
                    },
                }
            )
            self.assertFalse(logged["result"]["isError"])
            lsc = logged["result"]["structuredContent"]
            self.assertEqual(
                lsc["source_urls"],
                [
                    "https://x.com/example_chartist/status/999888777",
                    "https://x.com/example_macro/status/555444333",
                ],
            )
            self.assertEqual(lsc["tweet_url"], "https://x.com/example_chartist/status/999888777")

            # 7. PATCH /api/signals/<id> can backfill tweet_url without requiring status
            patch_req = urllib.request.Request(
                f"{base}/api/signals/{lsc['id']}",
                data=json.dumps({"tweet_url": "https://x.com/example_chartist/status/111222333"}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer super-secret-test-token",
                },
                method="PATCH",
            )
            with urllib.request.urlopen(patch_req) as resp:
                patched = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(patched["tweet_url"], "https://x.com/example_chartist/status/111222333")
            self.assertEqual(patched["status"], "passed")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_signals_source_urls_migration_on_legacy_db(self) -> None:
        legacy_path = Path(self.td.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_path))
        try:
            conn.execute(
                """
                CREATE TABLE signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    coin TEXT NOT NULL,
                    dex TEXT NOT NULL DEFAULT '',
                    side TEXT NOT NULL,
                    sources_json TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    entry_style TEXT NOT NULL DEFAULT 'market',
                    entry_px REAL,
                    add_px REAL,
                    stop_px REAL,
                    tp1_px REAL,
                    tp2_px REAL,
                    recommended_size REAL,
                    planned_risk_usd REAL,
                    planned_risk_pct REAL,
                    status TEXT NOT NULL DEFAULT 'surfaced',
                    thesis TEXT NOT NULL DEFAULT '',
                    ta_summary TEXT NOT NULL DEFAULT '',
                    liquidity_json TEXT NOT NULL DEFAULT '{}',
                    warnings_json TEXT NOT NULL DEFAULT '[]'
                )
                """
            )
            conn.execute(
                "INSERT INTO signals(created_at, coin, side, sources_json, thesis) VALUES (?, ?, ?, ?, ?)",
                ("2026-12-20T15:00:00Z", "BTC", "long", '["example_momentum"]', "Legacy row"),
            )
            conn.commit()
        finally:
            conn.close()

        migrated_db = Database(legacy_path)
        sigs = migrated_db.list_signals()
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0]["source_urls"], [])
        self.assertEqual(sigs[0]["tweet_url"], "")

        inserted = migrated_db.insert_signal(
            {
                "coin": "ETH",
                "side": "long",
                "sources": ["example_momentum"],
                "tweet_url": "https://x.com/example_momentum/status/42",
            }
        )
        self.assertEqual(inserted["tweet_url"], "https://x.com/example_momentum/status/42")
        self.assertIn("signal_logging_guidance", self.service.get_scan_config(include_live_book=False))

    def test_hip4_excluded_from_perp_journal_and_decoded_read_only(self) -> None:
        # 1. HIP-4 fills (#715021) must never leak into perp closed trades
        t0 = 1797700000000
        fills = [
            {"coin": "#715021", "side": "B", "sz": "100.0", "px": "0.361", "fee": "0.0", "closedPnl": "0.0", "time": t0, "tid": 1},
            {"coin": "#715021", "side": "A", "sz": "100.0", "px": "0.84", "fee": "0.0", "closedPnl": "0.0", "time": t0 + 3600000, "tid": 2},
        ]
        rolled = rollup_closed_trades(fills, [], tz_name="America/New_York", min_end_ts_ms=0)
        self.assertEqual(rolled, [])

        # 2. Live book excludes HIP-4 from whole_account_usd and resting_entries, but decodes hip4_outcomes
        class Hip4HL(FakeHyperliquidClient):
            def get_all_mids(self, dex: str = "") -> dict[str, float]:
                return {"HYPE": 60.0, "BTC": 50000.0, "ZEC": 700.0, "#715021": 0.36091}

            def get_spot_state(self, address: str) -> dict[str, Any]:
                return {
                    "balances": [
                        {"coin": "USDC", "total": "880.0"},
                        {"coin": "HYPE", "total": "2.0"},
                        {"coin": "MAX", "total": "9999.0"},
                        {"coin": "+715021", "total": "100.0", "hold": "100.0", "entryNtl": "36.1"},
                    ]
                }

            def get_open_orders(self, address: str, dex: str = "") -> list[dict[str, Any]]:
                if dex:
                    return []
                return super().get_open_orders(address, dex) + [
                    {
                        "coin": "#715021",
                        "side": "A",
                        "reduceOnly": False,
                        "isTrigger": False,
                        "orderType": "Limit",
                        "limitPx": "0.84",
                        "sz": "100.0",
                    }
                ]

            def get_outcome_meta(self, cache_ttl_seconds: float = 300.0) -> dict[int, dict[str, Any]]:
                return {
                    71502: {
                        "outcome": 71502,
                        "name": "template:sportsContestWinner",
                        "description": (
                            "competition:NFL|participantA:Minnesota Vikings|participantB:Detroit Lions|"
                            "scheduledStart:20261221-0120|shortNameA:MIN|shortNameB:DET|sport:Football"
                        ),
                        "sideSpecs": [
                            {"name": "template:{shortNameA}"},
                            {"name": "template:{shortNameB}"},
                        ],
                    }
                }

        svc = PerpDeskService(self.db, Hip4HL(), self.settings)
        lb = svc.get_live_book()
        # Whole account stays strictly USDC (880) + HYPE (2 * 60) = $1000.00 (HIP-4 excluded!)
        self.assertAlmostEqual(lb["whole_account_usd"], 1000.0, places=2)
        # Resting perp entries must NOT include #715021
        self.assertEqual(lb["resting_entries"], [])
        # Decoded read-only HIP-4 outcome
        self.assertEqual(len(lb["hip4_outcomes"]), 1)
        h = lb["hip4_outcomes"][0]
        self.assertEqual(h["market"], "NFL: Minnesota Vikings vs Detroit Lions")
        self.assertEqual(h["side_label"], "DET")
        self.assertEqual(h["detail"], "2026-12-21")
        self.assertAlmostEqual(h["shares"], 100.0, places=2)
        self.assertAlmostEqual(h["cost_usd"], 36.1, places=2)
        self.assertAlmostEqual(h["value_usd"], 36.09, places=2)
        self.assertAlmostEqual(h["unrealized_pnl"], -0.01, places=2)
        self.assertEqual(len(h["resting_orders"]), 1)
        self.assertEqual(h["resting_orders"][0]["side"], "Sell")
        self.assertAlmostEqual(h["resting_orders"][0]["limit_px"], 0.84, places=2)

    def test_fail_closed_auth_and_cli_guard(self) -> None:
        # 1. Empty token and change-me placeholder fail closed (401)
        for bad_tok in ("", "change-me-generate-a-long-random-token"):
            bad_settings = Settings(
                host="127.0.0.1",
                port=0,
                timezone_name="America/New_York",
                data_dir=Path(self.td.name),
                db_path=self.db_path,
                backup_dir=Path(self.td.name) / "backups",
                api_token=bad_tok,
                block_ui_on_funnel=True,
                wallet_address="",
                wallet_label="test",
                scheduler_enabled=False,
                oi_poll_minutes=15,
                sync_poll_minutes=30,
            )
            httpd = PerpDeskHTTPServer(("127.0.0.1", 0), self.service, bad_settings)
            port = httpd.server_address[1]
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/config")
                self.assertEqual(ctx.exception.code, 401)
                req = urllib.request.Request(
                    f"{base}/mcp",
                    data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {bad_tok}"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req)
                self.assertEqual(ctx.exception.code, 401)
            finally:
                httpd.shutdown()
                httpd.server_close()

        # 2. CLI serve rejects blank/placeholder/short token
        old_env = {k: os.environ.get(k) for k in ("PERPDESK_API_TOKEN", "PERPDESK_DATA_DIR", "PERPDESK_DB_PATH")}
        try:
            os.environ["PERPDESK_DATA_DIR"] = self.td.name
            os.environ["PERPDESK_DB_PATH"] = str(self.db_path)
            for bad_tok in ("", "change-me-12345678901234567890", "short-token"):
                os.environ["PERPDESK_API_TOKEN"] = bad_tok
                self.assertEqual(cli.main(["serve"]), 2)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_csrf_dns_rebinding_security_headers_and_multi_funnel(self) -> None:
        httpd = PerpDeskHTTPServer(("127.0.0.1", 0), self.service, self.settings)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # 1. HTML security headers & CSP
            with urllib.request.urlopen(f"{base}/") as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")
                self.assertIn("default-src 'self'", r.headers.get("Content-Security-Policy") or "")

            # 2. Missing X-PerpDesk-UI on mutation -> 403
            req = urllib.request.Request(
                f"{base}/ui/api/rules",
                data=b'{"manual_pause": true}',
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)

            # 3. Non-JSON Content-Type on mutation -> 415
            req = urllib.request.Request(
                f"{base}/ui/api/rules",
                data=b'{"manual_pause": true}',
                headers={"Content-Type": "text/plain", "X-PerpDesk-UI": "1"},
                method="PUT",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 415)

            # 4. DNS rebinding Host -> 403
            req = urllib.request.Request(
                f"{base}/ui/api/dashboard",
                headers={"Host": f"evil-rebind.com:{port}"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)

            # 5. Mismatched Origin -> 403
            req = urllib.request.Request(
                f"{base}/ui/api/rules",
                data=b'{"manual_pause": true}',
                headers={
                    "Content-Type": "application/json",
                    "X-PerpDesk-UI": "1",
                    "Origin": "https://evil.example",
                },
                method="PUT",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)

            # 6. Valid same-origin mutation with X-PerpDesk-UI + application/json -> 200
            req = urllib.request.Request(
                f"{base}/ui/api/rules",
                data=b'{"manual_pause": true}',
                headers={
                    "Content-Type": "application/json",
                    "X-PerpDesk-UI": "1",
                    "Origin": f"http://127.0.0.1:{port}",
                },
                method="PUT",
            )
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 200)
                self.assertTrue(json.loads(r.read().decode("utf-8"))["manual_pause"])

            # 7. Multiple Tailscale-Funnel-Request headers ('0' and '1') -> 403
            import http.client
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.putrequest("GET", "/ui/api/dashboard")
                conn.putheader("Tailscale-Funnel-Request", "0")
                conn.putheader("Tailscale-Funnel-Request", "1")
                conn.endheaders()
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 403)
            finally:
                conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_input_validation_and_web_onclick_safety(self) -> None:
        # insert_signal rejects non-numeric entry_px and invalid side/status
        with self.assertRaises(ValueError):
            self.db.insert_signal({"coin": "BTC", "side": "long", "entry_px": "<img onerror=alert(1)>"})
        with self.assertRaises(ValueError):
            self.db.insert_signal({"coin": "BTC", "side": "moon"})
        with self.assertRaises(ValueError):
            self.db.insert_signal({"coin": "BTC", "side": "long", "status": "bogus"})

        # update_rules rejects string / NaN / bool-for-int
        with self.assertRaises(ValueError):
            self.db.update_rules({"standard_risk_pct": "2.0"})
        with self.assertRaises(ValueError):
            self.db.update_rules({"standard_risk_pct": float("nan")})
        with self.assertRaises(ValueError):
            self.db.update_rules({"max_open_positions": True})

        # set_user_wallet rejects malformed non-hex address
        with self.assertRaises(ValueError):
            self.db.set_user_wallet({"label": "bad", "address": "0x" + "z" * 40})

        # Web UI HTML contains no string-quoted args in inline deleteAccount/deleteWallet/moveToken handlers
        html = render_app_html()
        for fn in ("deleteAccount(", "deleteWallet(", "moveToken("):
            idx = 0
            while True:
                pos = html.find(f'onclick="{fn}', idx)
                if pos == -1:
                    break
                end = html.find('"', pos + 9)
                call = html[pos + 9 : end]
                self.assertNotIn("${esc(", call, f"Unsafe escaped string arg in {call}")
                idx = end + 1

    def test_mcp_batch_cap_and_webhook_https_only(self) -> None:
        httpd = PerpDeskHTTPServer(("127.0.0.1", 0), self.service, self.settings)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"
        try:
            batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(21)]
            req = urllib.request.Request(
                f"{base}/mcp",
                data=json.dumps(batch).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer super-secret-test-token",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 400)
        finally:
            httpd.shutdown()
            httpd.server_close()

        res = post_webhook("http://example.invalid/hook", {"ok": True}, secret="abc")
        self.assertFalse(res["sent"])
        self.assertEqual(res["reason"], "webhook_url_must_be_https")

    def test_db_v1_migration_fks_oi_index_and_backup_perms(self) -> None:
        legacy_path = Path(self.td.name) / "legacy_v0.db"
        conn = sqlite3.connect(str(legacy_path))
        try:
            conn.executescript(
                """
                CREATE TABLE tracked_wallets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    address TEXT UNIQUE NOT NULL,
                    linked_handle TEXT NOT NULL DEFAULT '',
                    confirmed INTEGER NOT NULL DEFAULT 0,
                    wallet_kind TEXT NOT NULL DEFAULT 'perp',
                    min_change_pct REAL NOT NULL DEFAULT 25.0,
                    min_notional_usd REAL NOT NULL DEFAULT 25000.0,
                    notes TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    last_state_json TEXT NOT NULL DEFAULT '{}',
                    last_checked_at TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE wallet_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_ms INTEGER NOT NULL,
                    wallet_id INTEGER NOT NULL,
                    wallet_label TEXT NOT NULL,
                    linked_handle TEXT NOT NULL DEFAULT '',
                    confirmed INTEGER NOT NULL DEFAULT 0,
                    coin TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    side TEXT NOT NULL DEFAULT '',
                    details_json TEXT NOT NULL,
                    seen_by_grok INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    coin TEXT NOT NULL,
                    dex TEXT NOT NULL DEFAULT '',
                    side TEXT NOT NULL,
                    sources_json TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    entry_style TEXT NOT NULL DEFAULT 'market',
                    entry_px REAL,
                    add_px REAL,
                    stop_px REAL,
                    tp1_px REAL,
                    tp2_px REAL,
                    recommended_size REAL,
                    planned_risk_usd REAL,
                    planned_risk_pct REAL,
                    status TEXT NOT NULL DEFAULT 'surfaced',
                    thesis TEXT NOT NULL DEFAULT '',
                    ta_summary TEXT NOT NULL DEFAULT '',
                    liquidity_json TEXT NOT NULL DEFAULT '{}',
                    warnings_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_key TEXT UNIQUE NOT NULL,
                    coin TEXT NOT NULL,
                    dex TEXT NOT NULL DEFAULT '',
                    direction TEXT NOT NULL,
                    start_ts_ms INTEGER NOT NULL,
                    end_ts_ms INTEGER NOT NULL,
                    start_et TEXT NOT NULL,
                    end_et TEXT NOT NULL,
                    entry_avg REAL NOT NULL,
                    exit_avg REAL NOT NULL,
                    max_size REAL NOT NULL,
                    hold_hours REAL NOT NULL,
                    net_ex_funding REAL NOT NULL,
                    funding REAL NOT NULL,
                    net_incl_funding REAL NOT NULL,
                    fees REAL NOT NULL DEFAULT 0.0,
                    entry_fills_count INTEGER NOT NULL DEFAULT 1,
                    averaged_into_loss INTEGER NOT NULL DEFAULT 0,
                    credit TEXT NOT NULL DEFAULT 'Unassigned',
                    category TEXT NOT NULL DEFAULT '',
                    execution_tag TEXT NOT NULL DEFAULT '',
                    signal_id INTEGER,
                    why_takeaway TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE oi_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_ms INTEGER NOT NULL,
                    coin TEXT NOT NULL,
                    dex TEXT NOT NULL DEFAULT '',
                    mark_px REAL,
                    open_interest REAL,
                    oi_usd REAL,
                    funding_hourly REAL,
                    day_ntl_vlm REAL,
                    max_leverage REAL
                );
                INSERT INTO tracked_wallets(id, label, address, updated_at)
                VALUES (1, 'Valid', '0x1111111111111111111111111111111111111111', '2026-12-20T00:00:00Z');
                INSERT INTO wallet_events(ts_ms, wallet_id, wallet_label, coin, event_type, details_json, created_at)
                VALUES (1000, 1, 'Valid', 'BTC', 'open', '{}', '2026-12-20T00:00:00Z'),
                       (2000, 999, 'Orphan', 'ETH', 'open', '{}', '2026-12-20T00:00:00Z');
                INSERT INTO trades(trade_key, coin, direction, start_ts_ms, end_ts_ms, start_et, end_et,
                    entry_avg, exit_avg, max_size, hold_hours, net_ex_funding, funding, net_incl_funding,
                    signal_id, created_at, updated_at)
                VALUES ('k1', 'BTC', 'Long', 1000, 2000, 's', 'e', 1, 2, 1, 1, 1, 0, 1, 888, 't', 't');
                INSERT INTO oi_snapshots(ts_ms, coin, mark_px, oi_usd)
                VALUES (100000, 'BTC', 50000, 1000), (100000, 'btc', 50500, 2000);
                """
            )
            conn.commit()
        finally:
            conn.close()

        mig = Database(legacy_path)
        c = sqlite3.connect(str(legacy_path))
        try:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            # Orphaned wallet_id and signal_id were nulled out
            self.assertEqual(c.execute("SELECT wallet_id FROM wallet_events WHERE ts_ms=2000").fetchone()[0], None)
            self.assertEqual(c.execute("SELECT wallet_id FROM wallet_events WHERE ts_ms=1000").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT signal_id FROM trades WHERE trade_key='k1'").fetchone()[0], None)
            # Duplicate oi_snapshots collapsed to latest row
            oi_rows = c.execute("SELECT oi_usd FROM oi_snapshots").fetchall()
            self.assertEqual(oi_rows, [(2000.0,)])
            # EXPLAIN QUERY PLAN for get_oi_reference uses a COLLATE NOCASE index (no full SCAN)
            plan = c.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM oi_snapshots WHERE coin = ? COLLATE NOCASE AND ts_ms BETWEEN ? AND ? ORDER BY ABS(ts_ms - ?) ASC LIMIT 1",
                ("BTC", 0, 200000, 100000),
            ).fetchall()
            plan_txt = " ".join(str(r) for r in plan)
            self.assertIn("SEARCH oi_snapshots USING INDEX", plan_txt)
            self.assertTrue(
                "idx_oi_coin_nocase_ts" in plan_txt or "idx_oi_unique_coin_ts" in plan_txt,
                plan_txt,
            )
        finally:
            c.close()

        # Deleting tracked wallet nulls wallet_events.wallet_id via ON DELETE SET NULL
        self.assertTrue(mig.delete_tracked_wallet(1))
        ev_after = mig.list_wallet_events(unseen_only=False)
        self.assertEqual(len(ev_after), 2)
        self.assertTrue(all(e["wallet_id"] is None for e in ev_after))

        # create_backup creates 0600 .db.gz with no leftover .tmp/.db files
        bdir = Path(self.td.name) / "btest"
        gz = mig.create_backup(bdir)
        self.assertTrue(gz.exists())
        self.assertEqual(stat.S_IMODE(gz.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in bdir.iterdir()], [gz.name])

    def test_poll_wallets_ignores_price_drift_and_transient_close(self) -> None:
        w = self.db.upsert_tracked_wallet(
            {"label": "Whale", "address": "0x3333333333333333333333333333333333333333", "confirmed": True}
        )
        btc = {"szi": 40.0, "entry_px": 53000.0, "notional_usd": 1_800_000.0}
        self.db.update_wallet_snapshot(w["id"], {"positions": {"BTC": dict(btc)}})
        state = {"positions": [{"coin": "BTC", "szi": "40.0", "entryPx": "53000", "positionValue": "1900000"}]}

        class ScriptedHL(FakeHyperliquidClient):
            def get_perp_state(self, address: str, dex: str = "") -> dict[str, Any]:
                if dex:
                    return {"assetPositions": []}
                return {"assetPositions": [{"position": p} for p in state["positions"]]}

        svc = PerpDeskService(self.db, ScriptedHL(), self.settings)
        # 1. Same szi, notional moved $100k on price -> no size alert
        self.assertEqual(svc.poll_tracked_wallets(), [])
        # 2. Transient empty response -> no close yet; position reappears -> no open/close at all
        state["positions"] = []
        self.assertEqual(svc.poll_tracked_wallets(), [])
        state["positions"] = [{"coin": "BTC", "szi": "40.0", "entryPx": "53000", "positionValue": "1900000"}]
        self.assertEqual(svc.poll_tracked_wallets(), [])
        # 3. Real size change on szi still alerts
        state["positions"] = [{"coin": "BTC", "szi": "20.0", "entryPx": "53000", "positionValue": "950000"}]
        ev = svc.poll_tracked_wallets()
        self.assertEqual([e["event_type"] for e in ev], ["size_decrease"])
        # 4. Real close alerts only after persisting across two polls
        state["positions"] = []
        self.assertEqual(svc.poll_tracked_wallets(), [])
        ev = svc.poll_tracked_wallets()
        self.assertEqual([e["event_type"] for e in ev], ["close"])
        # 5. mark_seen now defaults to False (read never consumes)
        self.assertEqual(svc.get_wallet_alerts()["count"], 2)
        self.assertEqual(svc.get_wallet_alerts()["unseen_remaining"], 2)

    def test_poll_wallets_aborts_on_partial_dex_error_and_sync_signal_matching(self) -> None:
        # 1. Partial dex outage must not emit false close events
        w = self.db.upsert_tracked_wallet(
            {
                "label": "Trader",
                "address": "0x2222222222222222222222222222222222222222",
                "confirmed": True,
            }
        )
        self.db.update_wallet_snapshot(
            w["id"],
            {"positions": {"BTC": {"szi": 1.0, "entry_px": 50000.0, "notional_usd": 50000.0}}},
        )

        class FailingDexHL(FakeHyperliquidClient):
            def get_perp_state(self, address: str, dex: str = "") -> dict[str, Any]:
                if dex == "xyz":
                    raise HyperliquidError("transient 503")
                return {"assetPositions": []}

        svc = PerpDeskService(self.db, FailingDexHL(), self.settings)
        events = svc.poll_tracked_wallets()
        self.assertEqual(events, [])
        self.assertEqual(self.db.list_wallet_events(unseen_only=False), [])
        # Snapshot preserved!
        saved = json.loads(self.db.list_tracked_wallets()[0]["last_state_json"])
        self.assertIn("BTC", saved["positions"])

        # 2. sync_journal ignores passed/expired and >72h signals, matches recent surfaced signal
        now_dt = datetime.now(timezone.utc)
        now_ms = int(now_dt.timestamp() * 1000)
        old_iso = (now_dt - timedelta(hours=96)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent_iso = (now_dt - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

        sig_old = self.db.insert_signal({"coin": "ZEC", "side": "long", "sources": ["old_src"], "status": "surfaced"})
        sig_passed = self.db.insert_signal({"coin": "ZEC", "side": "long", "sources": ["passed_src"], "status": "passed"})
        sig_good = self.db.insert_signal({"coin": "ZEC", "side": "long", "sources": ["good_src"], "status": "surfaced"})
        c = sqlite3.connect(str(self.db_path))
        try:
            c.execute("UPDATE signals SET created_at=? WHERE id=?", (old_iso, sig_old["id"]))
            c.execute("UPDATE signals SET created_at=? WHERE id=?", (recent_iso, sig_passed["id"]))
            c.execute("UPDATE signals SET created_at=? WHERE id=?", (recent_iso, sig_good["id"]))
            c.commit()
        finally:
            c.close()

        class TimedHL(FakeHyperliquidClient):
            def get_user_fills_by_time(self, address: str, start_time_ms: int, end_time_ms: int | None = None):
                return [
                    {"coin": "ZEC", "side": "B", "sz": "1.0", "px": "650.0", "fee": "0.1", "closedPnl": "0", "time": now_ms - 3600_000, "tid": 1},
                    {"coin": "ZEC", "side": "A", "sz": "1.0", "px": "670.0", "fee": "0.1", "closedPnl": "20.0", "time": now_ms - 60_000, "tid": 2},
                ]

            def get_user_funding(self, address: str, start_time_ms: int):
                return []

        self.db.update_rules({"journal_start_ts_ms": 1})
        sync_svc = PerpDeskService(self.db, TimedHL(), self.settings)
        res = sync_svc.sync_journal()
        self.assertEqual(res["newly_added_count"], 1)
        tr = res["newly_added"][0]
        self.assertEqual(tr["signal_id"], sig_good["id"])
        self.assertEqual(tr["credit"], "good_src")

    def test_v2_migration_signal_role_zone_limit_and_protected_url_strip(self) -> None:
        # 1. Simulate a v1 DB missing x_accounts.signal_role and signals.confluence
        v1_path = Path(self.td.name) / "v1_legacy.db"
        c = sqlite3.connect(str(v1_path))
        try:
            c.executescript(
                """
                CREATE TABLE x_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rank INTEGER NOT NULL,
                    handle TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Technical Setups',
                    feed_type TEXT NOT NULL DEFAULT 'public',
                    feed_notes TEXT NOT NULL DEFAULT '',
                    specialties TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    coin TEXT NOT NULL,
                    dex TEXT NOT NULL DEFAULT '',
                    side TEXT NOT NULL,
                    sources_json TEXT NOT NULL,
                    source_urls_json TEXT NOT NULL DEFAULT '[]',
                    category TEXT NOT NULL DEFAULT '',
                    entry_style TEXT NOT NULL DEFAULT 'market',
                    entry_px REAL,
                    add_px REAL,
                    stop_px REAL,
                    tp1_px REAL,
                    tp2_px REAL,
                    recommended_size REAL,
                    planned_risk_usd REAL,
                    planned_risk_pct REAL,
                    status TEXT NOT NULL DEFAULT 'surfaced',
                    thesis TEXT NOT NULL DEFAULT '',
                    ta_summary TEXT NOT NULL DEFAULT '',
                    liquidity_json TEXT NOT NULL DEFAULT '{}',
                    warnings_json TEXT NOT NULL DEFAULT '[]'
                );
                INSERT INTO x_accounts(rank, handle, display_name, category, feed_type, active, updated_at)
                VALUES (1, 'example_protected', 'ProtTrader', 'Technical Setups', 'protected', 1, '2026-12-20T00:00:00Z');
                INSERT INTO signals(created_at, coin, side, sources_json, status)
                VALUES ('2026-12-20T00:00:00Z', 'BTC', 'long', '["example_protected"]', 'surfaced');
                PRAGMA user_version = 1;
                """
            )
            c.commit()
        finally:
            c.close()

        migrated = Database(v1_path)
        c2 = sqlite3.connect(str(v1_path))
        try:
            ver = c2.execute("PRAGMA user_version").fetchone()[0]
        finally:
            c2.close()
        self.assertEqual(ver, 2)
        accs = migrated.list_x_accounts()
        self.assertEqual(accs[0]["signal_role"], "full")
        sigs = migrated.list_signals()
        self.assertFalse(sigs[0]["confluence"])

        # 2. signal_role CRUD, partial update preservation, and invalid role rejection
        prot_acc = self.db.upsert_x_account(
            {
                "handle": "example_protected",
                "display_name": "ProtTrader",
                "category": "Technical Setups",
                "feed_type": "protected",
                "signal_role": "confirmation",
            }
        )
        self.assertEqual(prot_acc["signal_role"], "confirmation")
        # Updating notes without signal_role preserves 'confirmation'
        prot_acc2 = self.db.upsert_x_account(
            {
                "id": prot_acc["id"],
                "handle": "example_protected",
                "display_name": "ProtTrader",
                "category": "Technical Setups",
                "feed_type": "protected",
                "notes": "updated note",
            }
        )
        self.assertEqual(prot_acc2["signal_role"], "confirmation")
        with self.assertRaises(ValueError):
            self.db.upsert_x_account({"handle": "bad_role", "signal_role": "invalid"})
        # Switch back to full
        prot_acc3 = self.db.upsert_x_account({**prot_acc2, "signal_role": "full"})
        self.assertEqual(prot_acc3["signal_role"], "full")

        # 3. get_scan_config exposes signal_role, open_slots_remaining, available_risk_pct & guidance
        cfg = self.service.get_scan_config(include_live_book=True)
        tech_accs = cfg["accounts_by_category"]["Technical Setups"]
        found = [a for a in tech_accs if a["handle"] == "example_protected"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["signal_role"], "full")
        self.assertEqual(cfg["live_book_summary"]["open_slots_remaining"], 4)
        self.assertGreater(cfg["live_book_summary"]["available_risk_pct"], 0)
        self.assertIn("source_role_guidance", cfg)
        self.assertIn("surfacing_guidance", cfg)
        self.assertIn("zone_limit", cfg["category_guidance"]["Technical Setups"])
        self.assertIn("protected", cfg["signal_logging_guidance"].lower())

        # 4. zone_limit, confluence auto/override, and protected-account URL stripping
        s_prot = self.db.insert_signal(
            {
                "coin": "BTC",
                "side": "short",
                "sources": ["example_protected"],
                "tweet_url": "https://x.com/example_protected/status/123456",
                "source_urls": ["https://x.com/example_protected/status/123456"],
                "entry_style": "zone_limit",
                "category": "Technical Setups",
                "thesis": "Paraphrased zone setup",
            }
        )
        self.assertEqual(s_prot["entry_style"], "zone_limit")
        self.assertFalse(s_prot["confluence"])
        self.assertEqual(s_prot["source_urls"], [])
        self.assertEqual(s_prot["tweet_url"], "")

        # Attempting to patch a URL onto a protected signal also strips it
        s_prot_upd = self.db.update_signal(
            s_prot["id"],
            {"tweet_url": "https://x.com/example_protected/status/999", "confluence": True},
        )
        self.assertEqual(s_prot_upd["source_urls"], [])
        self.assertTrue(s_prot_upd["confluence"])

        # Public multi-source auto-infers confluence and keeps URL
        s_pub = self.db.insert_signal(
            {
                "coin": "ZEC",
                "side": "long",
                "sources": ["example_momentum", "example_chartist"],
                "tweet_url": "https://x.com/example_momentum/status/777",
                "entry_style": "zone_limit",
            }
        )
        self.assertTrue(s_pub["confluence"])
        self.assertEqual(s_pub["source_urls"], ["https://x.com/example_momentum/status/777"])

        # calculate_trade_ticket also strips protected URLs and passes confluence + zone_limit
        ticket = self.service.calculate_trade_ticket(
            {
                "coin": "BTC",
                "side": "short",
                "entry_px": 51000.0,
                "stop_px": 52000.0,
                "tp1_px": 49500.0,
                "sources": ["example_protected"],
                "tweet_url": "https://x.com/example_protected/status/555",
                "entry_style": "zone_limit",
                "category": "Technical Setups",
                "confluence": True,
                "thesis": "Paraphrased zone fade",
            }
        )
        self.assertEqual(ticket["source_urls"], [])
        self.assertEqual(ticket["tweet_url"], "")
        self.assertEqual(ticket["entry_style"], "zone_limit")
        self.assertTrue(ticket["confluence"])
        logged = self.db.get_signal(ticket["signal_id"])
        self.assertEqual(logged["source_urls"], [])
        self.assertTrue(logged["confluence"])

    def test_scoreboard_solo_vs_confluence(self) -> None:
        self.db.upsert_x_account(
            {"handle": "example_protected", "display_name": "ProtTrader", "feed_type": "protected"}
        )
        base_ms = int(time.time() * 1000) - 86_400_000
        self.db.upsert_trade(
            {
                "trade_key": "t_solo",
                "coin": "BTC",
                "direction": "Short",
                "start_ts_ms": base_ms,
                "end_ts_ms": base_ms + 3600_000,
                "start_et": "2026-12-28 08:00",
                "end_et": "2026-12-28 09:00",
                "entry_avg": 51000.0,
                "exit_avg": 50000.0,
                "max_size": 0.1,
                "hold_hours": 1.0,
                "net_ex_funding": 100.0,
                "funding": 2.0,
                "net_incl_funding": 102.0,
                "credit": "example_protected",
            }
        )
        self.db.upsert_trade(
            {
                "trade_key": "t_conf",
                "coin": "ZEC",
                "direction": "Long",
                "start_ts_ms": base_ms + 7200_000,
                "end_ts_ms": base_ms + 10800_000,
                "start_et": "2026-12-28 10:00",
                "end_et": "2026-12-28 11:00",
                "entry_avg": 650.0,
                "exit_avg": 640.0,
                "max_size": 1.0,
                "hold_hours": 1.0,
                "net_ex_funding": -10.0,
                "funding": -1.0,
                "net_incl_funding": -11.0,
                "credit": "example_protected + example_momentum",
            }
        )
        sb = self.service.get_scoreboard()
        by_handle = {a["handle"]: a for a in sb["accounts"]}
        prot = by_handle["example_protected"]
        self.assertEqual(prot["signal_role"], "full")
        self.assertEqual(prot["solo_trades"], 1)
        self.assertEqual(prot["solo_win_rate"], 100.0)
        self.assertEqual(prot["solo_pnl"], 102.0)
        self.assertEqual(prot["confluence_trades"], 1)
        self.assertEqual(prot["confluence_win_rate"], 0.0)
        self.assertEqual(prot["confluence_pnl"], -5.5)
        self.assertEqual(prot["credited_pnl"], 96.5)
        mom = by_handle["example_momentum"]
        self.assertEqual(mom["solo_trades"], 0)
        self.assertEqual(mom["confluence_trades"], 1)
        self.assertEqual(mom["confluence_pnl"], -5.5)
        self.assertEqual(mom["credited_pnl"], -5.5)

        # 3-way split trade (+35.44 / 3 = 11.81 each) and duplicate alias dedupe (handle + display name)
        self.db.upsert_trade(
            {
                "trade_key": "t_three_way",
                "coin": "VVV",
                "direction": "Long",
                "start_ts_ms": base_ms + 14400_000,
                "end_ts_ms": base_ms + 18000_000,
                "start_et": "2026-12-28 12:00",
                "end_et": "2026-12-28 13:00",
                "entry_avg": 30.0,
                "exit_avg": 32.0,
                "max_size": 15.0,
                "hold_hours": 1.0,
                "net_ex_funding": 36.09,
                "funding": -0.65,
                "net_incl_funding": 35.44,
                "credit": "example_protected + ProtTrader + example_momentum + example_chartist",
            }
        )
        sb2 = self.service.get_scoreboard()
        by_handle2 = {a["handle"]: a for a in sb2["accounts"]}
        self.assertEqual(by_handle2["example_protected"]["confluence_trades"], 2)
        self.assertEqual(by_handle2["example_protected"]["confluence_pnl"], round(-5.5 + 35.44 / 3.0, 2))
        self.assertEqual(by_handle2["example_momentum"]["confluence_trades"], 2)
        self.assertEqual(by_handle2["example_momentum"]["confluence_pnl"], round(-5.5 + 35.44 / 3.0, 2))
        self.assertEqual(by_handle2["example_chartist"]["confluence_trades"], 1)
        self.assertEqual(by_handle2["example_chartist"]["confluence_pnl"], 11.81)
        self.assertEqual(by_handle2["example_chartist"]["credited_pnl"], 11.81)

    def test_sync_journal_auto_execution_tagging_and_mcp_schemas(self) -> None:
        now_dt = datetime.now(timezone.utc)
        now_ms = int(now_dt.timestamp() * 1000)
        sig_iso = (now_dt - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

        def _insert_sig_at(iso_ts: str, **kw: Any) -> dict[str, Any]:
            s = self.db.insert_signal(kw)
            c = sqlite3.connect(str(self.db_path))
            try:
                c.execute("UPDATE signals SET created_at=? WHERE id=?", (iso_ts, s["id"]))
                c.commit()
            finally:
                c.close()
            return self.db.get_signal(s["id"])

        # Signals for: Scaled Plan (BTC long), Early Exit (ETH long), Oversized (SOL long), Followed Plan (HYPE long)
        _insert_sig_at(
            sig_iso,
            coin="BTC",
            side="long",
            sources=["example_momentum"],
            entry_style="scaled_tranches",
            entry_px=50000.0,
            add_px=49500.0,
            stop_px=49000.0,
            tp1_px=51000.0,
            recommended_size=0.2,
            planned_risk_usd=100.0,
        )
        _insert_sig_at(
            sig_iso,
            coin="ETH",
            side="long",
            sources=["example_chartist"],
            entry_style="limit",
            entry_px=3000.0,
            stop_px=2900.0,
            tp1_px=3200.0,
            recommended_size=1.0,
            planned_risk_usd=100.0,
        )
        _insert_sig_at(
            sig_iso,
            coin="SOL",
            side="long",
            sources=["example_momentum"],
            entry_style="market",
            entry_px=150.0,
            stop_px=140.0,
            tp1_px=170.0,
            recommended_size=1.0,
            planned_risk_usd=10.0,
        )
        _insert_sig_at(
            sig_iso,
            coin="HYPE",
            side="long",
            sources=["example_chartist"],
            entry_style="zone_limit",
            entry_px=20.0,
            stop_px=18.0,
            tp1_px=24.0,
            recommended_size=5.0,
            planned_risk_usd=10.0,
        )

        # Deterministic fill sequences starting 25h ago
        t0 = now_ms - 25 * 3600_000

        class AutoTagHL(FakeHyperliquidClient):
            def get_user_fills_by_time(self, address: str, start_time_ms: int, end_time_ms: int | None = None):
                return [
                    # 1. BTC: 2 entry fills matching scaled_tranches plan -> Scaled Plan
                    {"coin": "BTC", "side": "B", "sz": "0.1", "px": "50000", "fee": "0.1", "closedPnl": "0", "time": t0, "tid": 1},
                    {"coin": "BTC", "side": "B", "sz": "0.1", "px": "49500", "fee": "0.1", "closedPnl": "0", "time": t0 + 60_000, "tid": 2},
                    {"coin": "BTC", "side": "A", "sz": "0.2", "px": "51000", "fee": "0.1", "closedPnl": "250.0", "time": t0 + 3600_000, "tid": 3},
                    # 2. ETH: exits at 3050 (25% of TP1 move 3000->3200) -> Early Exit
                    {"coin": "ETH", "side": "B", "sz": "1.0", "px": "3000", "fee": "0.1", "closedPnl": "0", "time": t0 + 1000, "tid": 4},
                    {"coin": "ETH", "side": "A", "sz": "1.0", "px": "3050", "fee": "0.1", "closedPnl": "50.0", "time": t0 + 3600_000, "tid": 5},
                    # 3. SOL: size 2.0 vs recommended 1.0 -> Oversized
                    {"coin": "SOL", "side": "B", "sz": "2.0", "px": "150", "fee": "0.1", "closedPnl": "0", "time": t0 + 2000, "tid": 6},
                    {"coin": "SOL", "side": "A", "sz": "2.0", "px": "160", "fee": "0.1", "closedPnl": "20.0", "time": t0 + 3600_000, "tid": 7},
                    # 4. HYPE: follows plan cleanly -> Followed Plan
                    {"coin": "HYPE", "side": "B", "sz": "5.0", "px": "20", "fee": "0.1", "closedPnl": "0", "time": t0 + 3000, "tid": 8},
                    {"coin": "HYPE", "side": "A", "sz": "5.0", "px": "24", "fee": "0.1", "closedPnl": "20.0", "time": t0 + 3600_000, "tid": 9},
                    # 5. ZEC: averaged into loss with no scaled plan -> Added Unplanned
                    {"coin": "ZEC", "side": "B", "sz": "1.0", "px": "680", "fee": "0.1", "closedPnl": "0", "time": t0 + 4000, "tid": 10},
                    {"coin": "ZEC", "side": "B", "sz": "1.0", "px": "670", "fee": "0.1", "closedPnl": "0", "time": t0 + 5000, "tid": 11},
                    {"coin": "ZEC", "side": "A", "sz": "2.0", "px": "660", "fee": "0.1", "closedPnl": "-30.0", "time": t0 + 1800_000, "tid": 12},
                    # 6. ZEC: re-entered 1h after loss -> Chased Loss
                    {"coin": "ZEC", "side": "B", "sz": "1.0", "px": "662", "fee": "0.1", "closedPnl": "0", "time": t0 + 5400_000, "tid": 13},
                    {"coin": "ZEC", "side": "A", "sz": "1.0", "px": "665", "fee": "0.1", "closedPnl": "3.0", "time": t0 + 7200_000, "tid": 14},
                ]

            def get_user_funding(self, address: str, start_time_ms: int):
                return []

        self.db.update_rules({"journal_start_ts_ms": 1})
        svc = PerpDeskService(self.db, AutoTagHL(), self.settings)
        res = svc.sync_journal()
        self.assertEqual(res["newly_added_count"], 6)
        tags_by_key = {(t["coin"], round(t["net_ex_funding"])): t["execution_tag"] for t in res["newly_added"]}
        self.assertEqual(tags_by_key[("BTC", 250)], "Scaled Plan")
        self.assertEqual(tags_by_key[("ETH", 50)], "Early Exit")
        self.assertEqual(tags_by_key[("SOL", 20)], "Oversized")
        self.assertEqual(tags_by_key[("HYPE", 20)], "Followed Plan")
        self.assertEqual(tags_by_key[("ZEC", -30)], "Added Unplanned")
        self.assertEqual(tags_by_key[("ZEC", 3)], "Chased Loss")

        # execution_reviews, needs_review_trades (no why_takeaway yet), and auto_tagging_guidance populated
        self.assertIn("auto_tagging_guidance", res)
        self.assertEqual(len(res["needs_review_trades"]), 6)
        for t in res["newly_added"]:
            self.assertIn(str(t["id"]), res["execution_reviews"])

        # Manual override is NOT overwritten by subsequent sync_journal()
        hype_trade = next(t for t in res["newly_added"] if t["coin"] == "HYPE")
        svc.tag_trade(hype_trade["id"], {"execution_tag": "Early Exit", "why_takeaway": "Manual review note"})
        res2 = svc.sync_journal()
        self.assertEqual(res2["newly_added_count"], 0)
        self.assertEqual(self.db.get_trade(hype_trade["id"])["execution_tag"], "Early Exit")

        # MCP tools/list exposes zone_limit and confluence
        from perpdesk.mcp_server import MCPHandler

        handler = MCPHandler(svc)
        status, body = handler.handle_payload({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(status, 200)
        tools = {t["name"]: t for t in body["result"]["tools"]}
        self.assertIn("zone_limit", tools["calculate_trade_ticket"]["inputSchema"]["properties"]["entry_style"]["enum"])
        self.assertIn("confluence", tools["calculate_trade_ticket"]["inputSchema"]["properties"])
        self.assertIn("zone_limit", tools["log_signal"]["inputSchema"]["properties"]["entry_style"]["enum"])
        self.assertIn("confluence", tools["log_signal"]["inputSchema"]["properties"])
        self.assertIn("signal_role", tools["get_scan_config"]["description"])
        self.assertIn("execution_reviews", tools["sync_journal"]["description"])

    def test_resting_entries_enrichment_and_ui_tables(self) -> None:
        class RestingHL(FakeHyperliquidClient):
            def get_open_orders(self, address: str, dex: str = "") -> list[dict[str, Any]]:
                if dex:
                    return []
                return [
                    {
                        "coin": "BTC",
                        "side": "B",
                        "reduceOnly": False,
                        "isTrigger": False,
                        "orderType": "Limit",
                        "limitPx": "48500.0",
                        "sz": "0.02",
                    }
                ]

        svc = PerpDeskService(self.db, RestingHL(), self.settings)
        lb = svc.get_live_book()
        self.assertEqual(len(lb["resting_entries"]), 1)
        r = lb["resting_entries"][0]
        self.assertEqual(r["coin"], "BTC")
        self.assertEqual(r["dex"], "")
        self.assertEqual(r["side"], "Long")
        self.assertEqual(r["limit_px"], 48500.0)
        self.assertEqual(r["size"], 0.02)
        self.assertEqual(r["order_type"], "Limit")
        self.assertEqual(r["mark_px"], 50000.0)
        self.assertEqual(r["notional_usd"], 970.0)
        self.assertEqual(r["dist_pct"], -3.0)

        self.assertEqual(len(lb["open_positions"]), 1)
        op = lb["open_positions"][0]
        self.assertEqual(op["hl_leverage_setting"], 5.0)
        self.assertEqual(op["hl_leverage_type"], "cross")
        self.assertEqual(op["effective_leverage"], 0.68)

        html = render_app_html()
        self.assertIn("Resting Perp Orders", html)
        self.assertIn("trades-table", html)
        self.assertIn("https://app.hyperliquid.xyz/trade/", html)
        self.assertIn("hlCoinLink", html)


if __name__ == "__main__":
    unittest.main()
