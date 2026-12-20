"""SQLite WAL database layer for Perp Desk (zero external dependencies)."""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CATEGORIES = ("Market", "Technical Setups", "Macro Analysis")
TOKEN_TIERS = ("favorite", "neutral", "short_candidate")
EXECUTION_TAGS = (
    "",
    "Followed Plan",
    "Scaled Plan",
    "Chased Loss",
    "Oversized",
    "Added Unplanned",
    "Early Exit",
    "Bad Call",
)

DEFAULT_RULES: dict[str, Any] = {
    "standard_risk_pct": 2.0,
    "high_conviction_risk_pct": 3.0,
    "max_risk_pct": 4.0,
    "preferred_max_leverage": 0.0,
    "max_open_positions": 5,
    "max_open_risk_pct": 10.0,
    "allow_scaled_averaging": True,
    "starter_tranche_pct": 60,
    "add_tranche_pct": 40,
    "tp1_r_reference": 1.5,
    "tp1_scale_out_pct": 50,
    "tp2_r_reference": 2.5,
    "anchor_tp_to_chart_levels": True,
    "min_stop_atr_mult": 0.75,
    "max_funding_profit_pct": 25.0,
    "liquidity_gate_enabled": True,
    "max_spread_bps": 15.0,
    "min_depth_1pct_usd": 25000.0,
    "warn_offhours_xyz": True,
    "tilt_warning_enabled": True,
    "tilt_hard_halt": False,
    "tilt_stopouts_24h": 2,
    "tilt_loss_24h_pct": 5.0,
    "same_coin_cooldown_hours": 12,
    "manual_pause": False,
    "scan_times_et": "07:00, 11:00, 16:00, 20:00",
    "journal_sync_time_et": "06:30",
    "journal_start_ts_ms": 0,
}

DEFAULT_X_ACCOUNTS: list[dict[str, Any]] = [
    {
        "rank": 1,
        "handle": "example_momentum",
        "display_name": "Momentum Trader (Example)",
        "category": "Market",
        "feed_type": "public",
        "feed_notes": "",
        "specialties": "BTC, multi-day swings, direct calls",
        "notes": "Example Market account — replace or delete in the X Accounts tab.",
    },
    {
        "rank": 2,
        "handle": "example_chartist",
        "display_name": "Level Trader (Example)",
        "category": "Technical Setups",
        "feed_type": "public",
        "feed_notes": "",
        "specialties": "Key levels, deep bids, reversals",
        "notes": "Example Technical Setups account — replace or delete in the X Accounts tab.",
    },
    {
        "rank": 3,
        "handle": "example_macro",
        "display_name": "Macro Analyst (Example)",
        "category": "Macro Analysis",
        "feed_type": "public",
        "feed_notes": "",
        "specialties": "Catalysts, commodities, positioning",
        "notes": "Example Macro Analysis account — replace or delete in the X Accounts tab.",
    },
]

DEFAULT_TRACKED_WALLETS: list[dict[str, Any]] = []

DEFAULT_TOKEN_TIERS: list[dict[str, Any]] = [
    {"coin": "BTC", "tier": "favorite", "rank": 1, "notes": "Core market leader; highest liquidity"},
    {"coin": "SOL", "tier": "favorite", "rank": 2, "notes": "High-beta crypto favorite"},
    {"coin": "HYPE", "tier": "favorite", "rank": 3, "notes": "Ecosystem favorite"},
    {"coin": "xyz:NVDA", "tier": "favorite", "rank": 4, "notes": "HIP-3 equity perp"},
    {"coin": "ETH", "tier": "neutral", "rank": 1, "notes": "Trade selectively with clear trend"},
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_source_urls(data: dict[str, Any]) -> list[str]:
    """Extract, sanitize, and deduplicate http(s) tweet/source URLs from a payload."""
    raw_items: list[str] = []
    for key in ("tweet_url", "source_url", "tweet_urls", "source_urls"):
        val = data.get(key)
        if not val:
            continue
        if isinstance(val, str):
            raw_items.append(val)
        elif isinstance(val, (list, tuple)):
            for item in val:
                if isinstance(item, str):
                    raw_items.append(item)

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        u = raw.strip()
        if not u:
            continue
        low = u.lower()
        if low.startswith(("x.com/", "twitter.com/", "www.x.com/", "www.twitter.com/", "mobile.twitter.com/")):
            u = "https://" + u
        parsed = urllib.parse.urlsplit(u)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            continue
        if any(ch.isspace() for ch in u):
            continue
        if u not in seen:
            seen.add(u)
            cleaned.append(u)
    return cleaned


class Database:
    """Thread-safe SQLite WAL store for Perp Desk."""

    def __init__(self, db_path: Path, wallet_address: str = "", wallet_label: str = "main-wallet"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._wallet_address = wallet_address
        self._wallet_label = wallet_label
        self._init_schema()
        self._seed_defaults()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS x_accounts (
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

                    CREATE TABLE IF NOT EXISTS tracked_wallets (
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

                    CREATE TABLE IF NOT EXISTS token_tiers (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        coin TEXT UNIQUE NOT NULL,
                        tier TEXT NOT NULL DEFAULT 'neutral',
                        rank INTEGER NOT NULL DEFAULT 100,
                        notes TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS oi_snapshots (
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
                    CREATE INDEX IF NOT EXISTS idx_oi_coin_ts ON oi_snapshots(coin, ts_ms);

                    CREATE TABLE IF NOT EXISTS wallet_events (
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
                    CREATE INDEX IF NOT EXISTS idx_wallet_events_seen ON wallet_events(seen_by_grok, ts_ms);

                    CREATE TABLE IF NOT EXISTS signals (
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
                    CREATE INDEX IF NOT EXISTS idx_signals_created ON signals(created_at DESC);

                    CREATE TABLE IF NOT EXISTS trades (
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
                    CREATE INDEX IF NOT EXISTS idx_trades_end_ts ON trades(end_ts_ms DESC);
                    """
                )
                sig_cols = {r["name"] for r in conn.execute("PRAGMA table_info(signals)").fetchall()}
                if "source_urls_json" not in sig_cols:
                    conn.execute("ALTER TABLE signals ADD COLUMN source_urls_json TEXT NOT NULL DEFAULT '[]'")
                conn.commit()
            finally:
                conn.close()

    def _seed_defaults(self) -> None:
        now = utc_now_iso()
        now_ms = int(time.time() * 1000)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT value_json FROM settings WHERE key='rules'").fetchone()
                if row is None:
                    rules = dict(DEFAULT_RULES)
                    rules["journal_start_ts_ms"] = now_ms
                    conn.execute(
                        "INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)",
                        ("rules", json.dumps(rules), now),
                    )
                row = conn.execute("SELECT value_json FROM settings WHERE key='user_wallet'").fetchone()
                if row is None:
                    wallet = {
                        "label": self._wallet_label or "main-wallet",
                        "address": self._wallet_address or "",
                        "dexes": ["", "xyz", "io"],
                    }
                    conn.execute(
                        "INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)",
                        ("user_wallet", json.dumps(wallet), now),
                    )

                # Seed initial lists only on a brand-new DB
                if conn.execute("SELECT COUNT(*) FROM x_accounts").fetchone()[0] == 0:
                    for acc in DEFAULT_X_ACCOUNTS:
                        conn.execute(
                            """
                            INSERT INTO x_accounts(
                                rank, handle, display_name, category, feed_type,
                                feed_notes, specialties, notes, active, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                            """,
                            (
                                acc["rank"],
                                acc["handle"],
                                acc["display_name"],
                                acc["category"],
                                acc["feed_type"],
                                acc["feed_notes"],
                                acc["specialties"],
                                acc["notes"],
                                now,
                            ),
                        )

                if conn.execute("SELECT COUNT(*) FROM tracked_wallets").fetchone()[0] == 0:
                    for w in DEFAULT_TRACKED_WALLETS:
                        conn.execute(
                            """
                            INSERT INTO tracked_wallets(
                                label, address, linked_handle, confirmed, wallet_kind,
                                min_change_pct, min_notional_usd, notes, active, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                            """,
                            (
                                w["label"],
                                w["address"].lower(),
                                w["linked_handle"],
                                w["confirmed"],
                                w["wallet_kind"],
                                w["min_change_pct"],
                                w["min_notional_usd"],
                                w["notes"],
                                now,
                            ),
                        )

                if conn.execute("SELECT COUNT(*) FROM token_tiers").fetchone()[0] == 0:
                    for t in DEFAULT_TOKEN_TIERS:
                        conn.execute(
                            """
                            INSERT INTO token_tiers(coin, tier, rank, notes, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (t["coin"], t["tier"], t["rank"], t["notes"], now),
                        )

                conn.commit()
            finally:
                conn.close()

    # --- Settings ---

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
                if row is None:
                    return default
                return json.loads(row["value_json"])
            finally:
                conn.close()

    def set_setting(self, key: str, value: Any) -> Any:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                    """,
                    (key, json.dumps(value), now),
                )
                conn.commit()
                return value
            finally:
                conn.close()

    def get_rules(self) -> dict[str, Any]:
        stored = self.get_setting("rules", {}) or {}
        merged = dict(DEFAULT_RULES)
        merged.update(stored)
        return merged

    def update_rules(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.get_rules()
        for k, v in patch.items():
            if k in DEFAULT_RULES:
                current[k] = v
        self.set_setting("rules", current)
        return current

    def get_user_wallet(self) -> dict[str, Any]:
        return self.get_setting(
            "user_wallet",
            {
                "label": self._wallet_label,
                "address": self._wallet_address,
                "dexes": ["", "xyz", "io"],
            },
        )

    def set_user_wallet(self, wallet: dict[str, Any]) -> dict[str, Any]:
        return self.set_setting("user_wallet", wallet)

    # --- X Accounts ---

    def list_x_accounts(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM x_accounts"
                if active_only:
                    sql += " WHERE active = 1"
                sql += " ORDER BY rank ASC, id ASC"
                return [dict(r) for r in conn.execute(sql).fetchall()]
            finally:
                conn.close()

    def upsert_x_account(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        handle = str(data.get("handle") or "").strip().lstrip("@")
        if not handle:
            raise ValueError("handle is required")
        category = str(data.get("category") or "Technical Setups").strip()
        if category not in CATEGORIES:
            raise ValueError(f"category must be one of {CATEGORIES}")
        feed_type = str(data.get("feed_type") or "public").strip().lower()
        if feed_type not in ("public", "protected"):
            feed_type = "public"
        display_name = str(data.get("display_name") or handle).strip()
        feed_notes = str(data.get("feed_notes") or "").strip()
        specialties = str(data.get("specialties") or "").strip()
        notes = str(data.get("notes") or "").strip()
        active = 1 if bool(data.get("active", True)) else 0

        with self._lock:
            conn = self._connect()
            try:
                acc_id = data.get("id")
                if acc_id is not None:
                    existing = conn.execute("SELECT * FROM x_accounts WHERE id=?", (int(acc_id),)).fetchone()
                    if existing is None:
                        raise KeyError(f"X account {acc_id} not found")
                    rank = int(data.get("rank") or existing["rank"])
                    conn.execute(
                        """
                        UPDATE x_accounts
                        SET rank=?, handle=?, display_name=?, category=?, feed_type=?,
                            feed_notes=?, specialties=?, notes=?, active=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            rank, handle, display_name, category, feed_type,
                            feed_notes, specialties, notes, active, now, int(acc_id),
                        ),
                    )
                    conn.commit()
                    return dict(conn.execute("SELECT * FROM x_accounts WHERE id=?", (int(acc_id),)).fetchone())

                max_rank = conn.execute("SELECT COALESCE(MAX(rank), 0) FROM x_accounts").fetchone()[0]
                rank = int(data.get("rank") or (max_rank + 1))
                cur = conn.execute(
                    """
                    INSERT INTO x_accounts(
                        rank, handle, display_name, category, feed_type,
                        feed_notes, specialties, notes, active, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rank, handle, display_name, category, feed_type, feed_notes, specialties, notes, active, now),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM x_accounts WHERE id=?", (cur.lastrowid,)).fetchone())
            finally:
                conn.close()

    def reorder_x_accounts(self, ordered_ids: list[int]) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                for idx, acc_id in enumerate(ordered_ids, start=1):
                    conn.execute(
                        "UPDATE x_accounts SET rank=?, updated_at=? WHERE id=?",
                        (idx, now, int(acc_id)),
                    )
                conn.commit()
            finally:
                conn.close()
        return self.list_x_accounts()

    def delete_x_account(self, acc_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM x_accounts WHERE id=?", (int(acc_id),))
                conn.commit()
                # Renumber ranks cleanly
                rows = conn.execute("SELECT id FROM x_accounts ORDER BY rank ASC, id ASC").fetchall()
                for idx, r in enumerate(rows, start=1):
                    conn.execute("UPDATE x_accounts SET rank=? WHERE id=?", (idx, r["id"]))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    # --- Tracked Wallets ---

    def list_tracked_wallets(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM tracked_wallets"
                if active_only:
                    sql += " WHERE active = 1"
                sql += " ORDER BY confirmed DESC, id ASC"
                return [dict(r) for r in conn.execute(sql).fetchall()]
            finally:
                conn.close()

    def upsert_tracked_wallet(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        label = str(data.get("label") or "").strip()
        address = str(data.get("address") or "").strip().lower()
        if not label or not address.startswith("0x") or len(address) != 42:
            raise ValueError("Valid label and 42-char 0x Ethereum/Hyperliquid address are required")
        linked_handle = str(data.get("linked_handle") or "").strip().lstrip("@")
        confirmed = 1 if bool(data.get("confirmed", False)) else 0
        wallet_kind = str(data.get("wallet_kind") or "perp").strip().lower()
        if wallet_kind not in ("perp", "stake"):
            wallet_kind = "perp"
        min_change_pct = float(data.get("min_change_pct") if data.get("min_change_pct") is not None else 25.0)
        min_notional_usd = float(data.get("min_notional_usd") if data.get("min_notional_usd") is not None else 25000.0)
        notes = str(data.get("notes") or "").strip()
        active = 1 if bool(data.get("active", True)) else 0

        with self._lock:
            conn = self._connect()
            try:
                wid = data.get("id")
                if wid is not None:
                    existing = conn.execute("SELECT * FROM tracked_wallets WHERE id=?", (int(wid),)).fetchone()
                    if existing is None:
                        raise KeyError(f"Tracked wallet {wid} not found")
                    conn.execute(
                        """
                        UPDATE tracked_wallets
                        SET label=?, address=?, linked_handle=?, confirmed=?, wallet_kind=?,
                            min_change_pct=?, min_notional_usd=?, notes=?, active=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            label, address, linked_handle, confirmed, wallet_kind,
                            min_change_pct, min_notional_usd, notes, active, now, int(wid),
                        ),
                    )
                    conn.commit()
                    return dict(conn.execute("SELECT * FROM tracked_wallets WHERE id=?", (int(wid),)).fetchone())

                cur = conn.execute(
                    """
                    INSERT INTO tracked_wallets(
                        label, address, linked_handle, confirmed, wallet_kind,
                        min_change_pct, min_notional_usd, notes, active, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        label, address, linked_handle, confirmed, wallet_kind,
                        min_change_pct, min_notional_usd, notes, active, now,
                    ),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM tracked_wallets WHERE id=?", (cur.lastrowid,)).fetchone())
            finally:
                conn.close()

    def update_wallet_snapshot(self, wallet_id: int, state_obj: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE tracked_wallets SET last_state_json=?, last_checked_at=? WHERE id=?",
                    (json.dumps(state_obj), now, int(wallet_id)),
                )
                conn.commit()
            finally:
                conn.close()

    def delete_tracked_wallet(self, wallet_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM tracked_wallets WHERE id=?", (int(wallet_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    # --- Token Tiers ---

    def list_token_tiers(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM token_tiers
                    ORDER BY CASE tier WHEN 'favorite' THEN 1 WHEN 'neutral' THEN 2 ELSE 3 END,
                             rank ASC, coin ASC
                    """
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def upsert_token_tier(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        coin = str(data.get("coin") or "").strip()
        if not coin:
            raise ValueError("coin is required")
        # Preserve dex prefix lowercase (xyz:, io:) and ticker casing
        if ":" in coin:
            dex, sym = coin.split(":", 1)
            coin = f"{dex.lower()}:{sym.upper()}"
        elif not coin.startswith("k"):
            coin = coin.upper()
        tier = str(data.get("tier") or "favorite").strip().lower()
        if tier not in TOKEN_TIERS:
            raise ValueError(f"tier must be one of {TOKEN_TIERS}")
        notes = str(data.get("notes") or "").strip()

        with self._lock:
            conn = self._connect()
            try:
                tid = data.get("id")
                if tid is not None:
                    existing = conn.execute("SELECT * FROM token_tiers WHERE id=?", (int(tid),)).fetchone()
                    if existing is None:
                        raise KeyError(f"Token tier {tid} not found")
                    rank = int(data.get("rank") or existing["rank"])
                    conn.execute(
                        "UPDATE token_tiers SET coin=?, tier=?, rank=?, notes=?, updated_at=? WHERE id=?",
                        (coin, tier, rank, notes, now, int(tid)),
                    )
                    conn.commit()
                    return dict(conn.execute("SELECT * FROM token_tiers WHERE id=?", (int(tid),)).fetchone())

                max_rank = conn.execute(
                    "SELECT COALESCE(MAX(rank), 0) FROM token_tiers WHERE tier=?", (tier,)
                ).fetchone()[0]
                rank = int(data.get("rank") or (max_rank + 1))
                conn.execute(
                    """
                    INSERT INTO token_tiers(coin, tier, rank, notes, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(coin) DO UPDATE SET
                        tier=excluded.tier, rank=excluded.rank, notes=excluded.notes, updated_at=excluded.updated_at
                    """,
                    (coin, tier, rank, notes, now),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM token_tiers WHERE coin=?", (coin,)).fetchone())
            finally:
                conn.close()

    def delete_token_tier(self, tid: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM token_tiers WHERE id=?", (int(tid),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def get_token_tier_map(self) -> dict[str, dict[str, Any]]:
        return {t["coin"].upper(): t for t in self.list_token_tiers()}

    # --- OI Snapshots ---

    def insert_oi_snapshots(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        with self._lock:
            conn = self._connect()
            try:
                conn.executemany(
                    """
                    INSERT INTO oi_snapshots(
                        ts_ms, coin, dex, mark_px, open_interest, oi_usd,
                        funding_hourly, day_ntl_vlm, max_leverage
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            int(r["ts_ms"]),
                            str(r["coin"]),
                            str(r.get("dex") or ""),
                            r.get("mark_px"),
                            r.get("open_interest"),
                            r.get("oi_usd"),
                            r.get("funding_hourly"),
                            r.get("day_ntl_vlm"),
                            r.get("max_leverage"),
                        )
                        for r in rows
                    ],
                )
                # Keep 7 days of OI history
                cutoff = int(time.time() * 1000) - 7 * 86400 * 1000
                conn.execute("DELETE FROM oi_snapshots WHERE ts_ms < ?", (cutoff,))
                conn.commit()
                return len(rows)
            finally:
                conn.close()

    def get_oi_reference(self, coin: str, target_ts_ms: int, tolerance_ms: int = 3 * 3600 * 1000) -> dict[str, Any] | None:
        """Return the OI snapshot closest to target_ts_ms within tolerance."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT * FROM oi_snapshots
                    WHERE UPPER(coin) = UPPER(?)
                      AND ts_ms BETWEEN ? AND ?
                    ORDER BY ABS(ts_ms - ?) ASC
                    LIMIT 1
                    """,
                    (coin, target_ts_ms - tolerance_ms, target_ts_ms + tolerance_ms, target_ts_ms),
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    # --- Wallet Events ---

    def insert_wallet_event(self, event: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO wallet_events(
                        ts_ms, wallet_id, wallet_label, linked_handle, confirmed,
                        coin, event_type, side, details_json, seen_by_grok, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        int(event["ts_ms"]),
                        int(event["wallet_id"]),
                        str(event["wallet_label"]),
                        str(event.get("linked_handle") or ""),
                        1 if event.get("confirmed") else 0,
                        str(event["coin"]),
                        str(event["event_type"]),
                        str(event.get("side") or ""),
                        json.dumps(event.get("details") or {}),
                        now,
                    ),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM wallet_events WHERE id=?", (cur.lastrowid,)).fetchone())
            finally:
                conn.close()

    def list_wallet_events(self, *, unseen_only: bool = True, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM wallet_events"
                if unseen_only:
                    sql += " WHERE seen_by_grok = 0"
                sql += " ORDER BY ts_ms DESC LIMIT ?"
                rows = [dict(r) for r in conn.execute(sql, (int(limit),)).fetchall()]
                for r in rows:
                    r["details"] = json.loads(r.pop("details_json", "{}") or "{}")
                return rows
            finally:
                conn.close()

    def mark_wallet_events_seen(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        with self._lock:
            conn = self._connect()
            try:
                placeholders = ",".join("?" for _ in event_ids)
                conn.execute(f"UPDATE wallet_events SET seen_by_grok=1 WHERE id IN ({placeholders})", event_ids)
                conn.commit()
            finally:
                conn.close()

    # --- Signals ---

    def insert_signal(self, sig: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        source_urls = normalize_source_urls(sig)
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO signals(
                        created_at, coin, dex, side, sources_json, source_urls_json, category,
                        entry_style, entry_px, add_px, stop_px, tp1_px, tp2_px,
                        recommended_size, planned_risk_usd, planned_risk_pct,
                        status, thesis, ta_summary, liquidity_json, warnings_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now,
                        str(sig["coin"]),
                        str(sig.get("dex") or ""),
                        str(sig["side"]),
                        json.dumps(sig.get("sources") or []),
                        json.dumps(source_urls),
                        str(sig.get("category") or ""),
                        str(sig.get("entry_style") or "market"),
                        sig.get("entry_px"),
                        sig.get("add_px"),
                        sig.get("stop_px"),
                        sig.get("tp1_px"),
                        sig.get("tp2_px"),
                        sig.get("recommended_size"),
                        sig.get("planned_risk_usd"),
                        sig.get("planned_risk_pct"),
                        str(sig.get("status") or "surfaced"),
                        str(sig.get("thesis") or ""),
                        str(sig.get("ta_summary") or ""),
                        json.dumps(sig.get("liquidity") or {}),
                        json.dumps(sig.get("warnings") or []),
                    ),
                )
                conn.commit()
                return self._hydrate_signal(conn.execute("SELECT * FROM signals WHERE id=?", (cur.lastrowid,)).fetchone())
            finally:
                conn.close()

    def list_signals(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
                return [self._hydrate_signal(r) for r in rows]
            finally:
                conn.close()

    def update_signal_status(self, signal_id: int, status: str) -> dict[str, Any]:
        return self.update_signal(signal_id, {"status": status})

    def update_signal(self, signal_id: int, patch: dict[str, Any]) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if "status" in patch and patch["status"] is not None:
            updates["status"] = str(patch["status"]).strip()
        if any(k in patch for k in ("tweet_url", "source_url", "tweet_urls", "source_urls")):
            updates["source_urls_json"] = json.dumps(normalize_source_urls(patch))
        with self._lock:
            conn = self._connect()
            try:
                if not updates:
                    row = conn.execute("SELECT * FROM signals WHERE id=?", (int(signal_id),)).fetchone()
                    if row is None:
                        raise KeyError(f"Signal {signal_id} not found")
                    return self._hydrate_signal(row)
                sets = ", ".join(f"{k}=?" for k in updates)
                vals = list(updates.values()) + [int(signal_id)]
                cur = conn.execute(f"UPDATE signals SET {sets} WHERE id=?", vals)
                conn.commit()
                if cur.rowcount == 0:
                    raise KeyError(f"Signal {signal_id} not found")
                return self._hydrate_signal(conn.execute("SELECT * FROM signals WHERE id=?", (int(signal_id),)).fetchone())
            finally:
                conn.close()

    @staticmethod
    def _hydrate_signal(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["sources"] = json.loads(d.pop("sources_json", "[]") or "[]")
        d["source_urls"] = json.loads(d.pop("source_urls_json", "[]") or "[]")
        d["tweet_url"] = d["source_urls"][0] if d["source_urls"] else ""
        d["liquidity"] = json.loads(d.pop("liquidity_json", "{}") or "{}")
        d["warnings"] = json.loads(d.pop("warnings_json", "[]") or "[]")
        return d

    # --- Trades (Journal) ---

    def upsert_trade(self, trade: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Insert a closed trade by trade_key if not already present. Returns (row, created)."""
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                existing = conn.execute(
                    "SELECT * FROM trades WHERE trade_key=?", (str(trade["trade_key"]),)
                ).fetchone()
                if existing is not None:
                    return dict(existing), False
                cur = conn.execute(
                    """
                    INSERT INTO trades(
                        trade_key, coin, dex, direction, start_ts_ms, end_ts_ms,
                        start_et, end_et, entry_avg, exit_avg, max_size, hold_hours,
                        net_ex_funding, funding, net_incl_funding, fees,
                        entry_fills_count, averaged_into_loss, credit, category,
                        execution_tag, signal_id, why_takeaway, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(trade["trade_key"]),
                        str(trade["coin"]),
                        str(trade.get("dex") or ""),
                        str(trade["direction"]),
                        int(trade["start_ts_ms"]),
                        int(trade["end_ts_ms"]),
                        str(trade["start_et"]),
                        str(trade["end_et"]),
                        float(trade["entry_avg"]),
                        float(trade["exit_avg"]),
                        float(trade["max_size"]),
                        float(trade["hold_hours"]),
                        float(trade["net_ex_funding"]),
                        float(trade["funding"]),
                        float(trade["net_incl_funding"]),
                        float(trade.get("fees") or 0.0),
                        int(trade.get("entry_fills_count") or 1),
                        1 if trade.get("averaged_into_loss") else 0,
                        str(trade.get("credit") or "Unassigned"),
                        str(trade.get("category") or ""),
                        str(trade.get("execution_tag") or ""),
                        trade.get("signal_id"),
                        str(trade.get("why_takeaway") or ""),
                        now,
                        now,
                    ),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM trades WHERE id=?", (cur.lastrowid,)).fetchone()), True
            finally:
                conn.close()

    def list_trades(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM trades ORDER BY end_ts_ms DESC, id DESC LIMIT ?", (int(limit),)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_trade(self, trade_id: int) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM trades WHERE id=?", (int(trade_id),)).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def update_trade(self, trade_id: int, patch: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        allowed = ("credit", "category", "execution_tag", "why_takeaway", "signal_id")
        updates = {k: patch[k] for k in allowed if k in patch}
        if not updates:
            existing = self.get_trade(trade_id)
            if existing is None:
                raise KeyError(f"Trade {trade_id} not found")
            return existing
        with self._lock:
            conn = self._connect()
            try:
                sets = ", ".join(f"{k}=?" for k in updates)
                vals = list(updates.values()) + [now, int(trade_id)]
                cur = conn.execute(f"UPDATE trades SET {sets}, updated_at=? WHERE id=?", vals)
                conn.commit()
                if cur.rowcount == 0:
                    raise KeyError(f"Trade {trade_id} not found")
                return dict(conn.execute("SELECT * FROM trades WHERE id=?", (int(trade_id),)).fetchone())
            finally:
                conn.close()

    def delete_trade(self, trade_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM trades WHERE id=?", (int(trade_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def recent_stopouts_and_losses(self, hours: int = 24) -> list[dict[str, Any]]:
        cutoff_ms = int(time.time() * 1000) - hours * 3600 * 1000
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM trades WHERE end_ts_ms >= ? ORDER BY end_ts_ms DESC", (cutoff_ms,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    # --- Online SQLite Backup ---

    def create_backup(self, backup_dir: Path, keep_days: int = 30) -> Path:
        backup_dir = Path(backup_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
        raw_tmp = backup_dir / f"perpdesk-{stamp}.db"
        gz_path = backup_dir / f"perpdesk-{stamp}.db.gz"
        with self._lock:
            src = self._connect()
            try:
                dst = sqlite3.connect(str(raw_tmp))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
        with raw_tmp.open("rb") as f_in, gzip.open(gz_path, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
        raw_tmp.unlink(missing_ok=True)
        # Retention pruning
        existing = sorted(backup_dir.glob("perpdesk-*.db.gz"))
        for old in existing[:-keep_days]:
            old.unlink(missing_ok=True)
        return gz_path
