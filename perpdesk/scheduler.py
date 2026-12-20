"""Background scheduler for OI snapshots, wallet/journal sync, Grok webhook pushes, and DB backups."""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime

from perpdesk.config import Settings
from perpdesk.service import PerpDeskService

log = logging.getLogger("perpdesk.scheduler")

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_hhmm_list(raw: str) -> list[str]:
    """Parse comma-separated 24h times like '7:00, 11:00, 16:00, 20:00' into normalized ['07:00', ...]."""
    out: list[str] = []
    for part in str(raw or "").split(","):
        m = _TIME_RE.match(part.strip())
        if not m:
            continue
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            norm = f"{hh:02d}:{mm:02d}"
            if norm not in out:
                out.append(norm)
    return sorted(out)


class BackgroundScheduler:
    def __init__(self, service: PerpDeskService, settings: Settings):
        self.service = service
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_oi_ts = 0.0
        self._last_sync_ts = 0.0
        self._last_backup_date = ""
        self._fired_slots: set[tuple[str, str, str]] = set()

    def start(self) -> None:
        if not self.settings.scheduler_enabled:
            log.info("Background scheduler disabled via config.")
            return
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="perpdesk-scheduler", daemon=True)
        self._thread.start()
        log.info(
            "Scheduler started (OI every %dm, sync every %dm, scan_webhook=%s, journal_webhook=%s).",
            self.settings.oi_poll_minutes,
            self.settings.sync_poll_minutes,
            bool(self.settings.scan_webhook_url),
            bool(self.settings.journal_webhook_url),
        )

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)

    def check_scheduled_webhooks(self, now_local: datetime | None = None) -> list[dict]:
        """Fire any due scan or journal webhooks matching current HH:MM in local TZ (deduped per day+slot)."""
        now_local = now_local or datetime.now(self.settings.tz)
        day_str = now_local.strftime("%Y-%m-%d")
        hhmm = now_local.strftime("%H:%M")

        # Prune old days from fired_slots
        self._fired_slots = {k for k in self._fired_slots if k[0] == day_str}

        rules = self.service.db.get_rules()
        results: list[dict] = []

        # 1. Signal Scan slots (7 days/week)
        if self.settings.scan_webhook_url:
            scan_slots = parse_hhmm_list(rules.get("scan_times_et", ""))
            if hhmm in scan_slots and (day_str, "scan", hhmm) not in self._fired_slots:
                self._fired_slots.add((day_str, "scan", hhmm))
                res = self.service.trigger_scan_webhook(slot=hhmm, force=False)
                log.info("Scheduled scan webhook (%s): %s", hhmm, res)
                results.append({"kind": "scan", **res})

        # 2. Daily Journal Sync slot (7 days/week; silent Mon-Sat if 0 closes; always fires Sunday)
        if self.settings.journal_webhook_url:
            j_slots = parse_hhmm_list(rules.get("journal_sync_time_et", ""))
            if hhmm in j_slots and (day_str, "journal", hhmm) not in self._fired_slots:
                self._fired_slots.add((day_str, "journal", hhmm))
                res = self.service.trigger_journal_webhook(slot=hhmm, force=False)
                log.info("Scheduled journal webhook (%s): %s", hhmm, res)
                results.append({"kind": "journal", **res})

        return results

    def _loop(self) -> None:
        if self._stop.wait(5.0):
            return
        while not self._stop.is_set():
            now = time.time()
            try:
                if now - self._last_oi_ts >= self.settings.oi_poll_minutes * 60:
                    count = self.service.snapshot_open_interest()
                    self._last_oi_ts = now
                    log.info("OI snapshot stored for %d coins.", count)
            except Exception as e:
                log.warning("Scheduled OI snapshot error: %s", e)

            try:
                if now - self._last_sync_ts >= self.settings.sync_poll_minutes * 60:
                    ev = self.service.poll_tracked_wallets()
                    sync_res = self.service.sync_journal()
                    self._last_sync_ts = now
                    log.info(
                        "Scheduled sync done: %d wallet events, %d new closed trades.",
                        len(ev),
                        sync_res.get("newly_added_count", 0),
                    )
            except Exception as e:
                log.warning("Scheduled wallet/journal sync error: %s", e)

            try:
                self.check_scheduled_webhooks()
            except Exception as e:
                log.warning("Scheduled webhook check error: %s", e)

            try:
                now_local = datetime.now(self.settings.tz)
                today_str = now_local.strftime("%Y-%m-%d")
                if now_local.hour == 3 and self._last_backup_date != today_str:
                    bpath = self.service.db.create_backup(self.settings.backup_dir)
                    self._last_backup_date = today_str
                    log.info("Daily SQLite backup created: %s", bpath)
            except Exception as e:
                log.warning("Scheduled DB backup error: %s", e)

            self._stop.wait(30.0)
