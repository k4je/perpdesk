"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    timezone_name: str
    data_dir: Path
    db_path: Path
    backup_dir: Path
    api_token: str
    block_ui_on_funnel: bool
    wallet_address: str
    wallet_label: str
    scheduler_enabled: bool
    oi_poll_minutes: int
    sync_poll_minutes: int
    scan_webhook_url: str = ""
    scan_webhook_secret: str = ""
    journal_webhook_url: str = ""
    journal_webhook_secret: str = ""
    hl_api_url: str = "https://api.hyperliquid.xyz/info"
    allowed_hosts: tuple[str, ...] = ()

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.environ.get("PERPDESK_DATA_DIR", "./data")).resolve()
        db_path = Path(os.environ.get("PERPDESK_DB_PATH", str(data_dir / "perpdesk.db"))).resolve()
        backup_dir = Path(os.environ.get("PERPDESK_BACKUP_DIR", str(data_dir / "backups"))).resolve()
        return cls(
            host=os.environ.get("PERPDESK_HOST", "0.0.0.0"),
            port=_env_int("PERPDESK_PORT", 8097),
            timezone_name=os.environ.get("PERPDESK_TIMEZONE", "America/New_York"),
            data_dir=data_dir,
            db_path=db_path,
            backup_dir=backup_dir,
            api_token=os.environ.get("PERPDESK_API_TOKEN", "").strip(),
            block_ui_on_funnel=_env_bool("PERPDESK_BLOCK_UI_ON_FUNNEL", True),
            wallet_address=os.environ.get("PERPDESK_WALLET_ADDRESS", "").strip(),
            wallet_label=os.environ.get("PERPDESK_WALLET_LABEL", "main-wallet").strip(),
            scheduler_enabled=_env_bool("PERPDESK_SCHEDULER_ENABLED", True),
            oi_poll_minutes=max(5, _env_int("PERPDESK_OI_POLL_MINUTES", 15)),
            sync_poll_minutes=max(5, _env_int("PERPDESK_SYNC_POLL_MINUTES", 30)),
            scan_webhook_url=os.environ.get("PERPDESK_SCAN_WEBHOOK_URL", "").strip(),
            scan_webhook_secret=os.environ.get("PERPDESK_SCAN_WEBHOOK_SECRET", "").strip(),
            journal_webhook_url=os.environ.get("PERPDESK_JOURNAL_WEBHOOK_URL", "").strip(),
            journal_webhook_secret=os.environ.get("PERPDESK_JOURNAL_WEBHOOK_SECRET", "").strip(),
            hl_api_url=os.environ.get("PERPDESK_HL_API_URL", "https://api.hyperliquid.xyz/info").strip(),
            allowed_hosts=tuple(
                h.strip().lower()
                for h in os.environ.get("PERPDESK_ALLOWED_HOSTS", "").split(",")
                if h.strip()
            ),
        )
