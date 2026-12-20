"""Lightweight background scheduler for OI snapshots, wallet polling, journal sync, and DB backups."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from perpdesk.config import Settings
from perpdesk.service import PerpDeskService

log = logging.getLogger("perpdesk.scheduler")


class BackgroundScheduler:
    def __init__(self, service: PerpDeskService, settings: Settings):
        self.service = service
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_oi_ts = 0.0
        self._last_sync_ts = 0.0
        self._last_backup_date = ""

    def start(self) -> None:
        if not self.settings.scheduler_enabled:
            log.info("Background scheduler disabled via config.")
            return
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="perpdesk-scheduler", daemon=True)
        self._thread.start()
        log.info(
            "Scheduler started (OI every %dm, wallet/journal sync every %dm).",
            self.settings.oi_poll_minutes,
            self.settings.sync_poll_minutes,
        )

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)

    def _loop(self) -> None:
        # Initial quick delay so HTTP server comes up immediately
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
                now_local = datetime.now(self.settings.tz)
                today_str = now_local.strftime("%Y-%m-%d")
                if now_local.hour == 3 and self._last_backup_date != today_str:
                    bpath = self.service.db.create_backup(self.settings.backup_dir)
                    self._last_backup_date = today_str
                    log.info("Daily SQLite backup created: %s", bpath)
            except Exception as e:
                log.warning("Scheduled DB backup error: %s", e)

            self._stop.wait(60.0)
