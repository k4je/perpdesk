"""Unit and integration tests for Perp Desk (DB, analytics, fill rollup, MCP, security invariants)."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from datetime import datetime
from zoneinfo import ZoneInfo

from perpdesk.analytics import (
    analyze_l2_book,
    analyze_timeframe,
    calculate_position_sizing,
    rollup_closed_trades,
)
from perpdesk.config import Settings
from perpdesk.db import DEFAULT_RULES, Database
from perpdesk.scheduler import BackgroundScheduler, parse_hhmm_list
from perpdesk.server import PerpDeskHTTPServer
from perpdesk.service import PerpDeskService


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
        self.assertAlmostEqual(mom["credited_pnl"], 39.00, places=2)
        self.assertAlmostEqual(ch["credited_pnl"], 39.00, places=2)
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


if __name__ == "__main__":
    unittest.main()
