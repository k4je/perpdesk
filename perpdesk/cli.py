"""CLI entrypoint for Perp Desk (`python3 -m perpdesk serve|sync|oi|backup`)."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys

from perpdesk.config import Settings
from perpdesk.db import Database
from perpdesk.hyperliquid import HyperliquidClient
from perpdesk.scheduler import BackgroundScheduler
from perpdesk.server import PerpDeskHTTPServer
from perpdesk.service import PerpDeskService


def build_service(settings: Settings) -> PerpDeskService:
    db = Database(
        settings.db_path,
        wallet_address=settings.wallet_address,
        wallet_label=settings.wallet_label,
    )
    hl = HyperliquidClient(url=settings.hl_api_url)
    return PerpDeskService(db, hl, settings)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(prog="perpdesk", description="Perp Desk control panel & MCP server")
    sub = parser.add_subparsers(dest="cmd")
    serve_p = sub.add_parser("serve", help="Run HTTP/MCP server and background scheduler")
    serve_p.add_argument(
        "--allow-insecure-local",
        action="store_true",
        help="Allow starting without a strong PERPDESK_API_TOKEN (local dev only)",
    )
    sub.add_parser("sync", help="Run one-shot journal & tracked wallet sync")
    sub.add_parser("oi", help="Run one-shot Hyperliquid OI snapshot")
    sub.add_parser("backup", help="Create compressed online SQLite backup")
    chart_p = sub.add_parser("chart", help="Print Chart & Liquidity Brief for a coin")
    chart_p.add_argument("coin")
    chart_p.add_argument("--side", choices=["long", "short"], default=None)

    args = parser.parse_args(argv)
    cmd = args.cmd or "serve"
    settings = Settings.from_env()
    service = build_service(settings)

    if cmd == "sync":
        w_events = service.poll_tracked_wallets()
        j_res = service.sync_journal()
        print(json.dumps({"wallet_events": len(w_events), "journal": j_res}, indent=2))
        return 0

    if cmd == "oi":
        n = service.snapshot_open_interest()
        print(json.dumps({"snapshots_stored": n}, indent=2))
        return 0

    if cmd == "backup":
        path = service.db.create_backup(settings.backup_dir)
        print(json.dumps({"backup": str(path)}, indent=2))
        return 0

    if cmd == "chart":
        print(json.dumps(service.get_chart_and_liquidity(args.coin, side=args.side), indent=2))
        return 0

    if cmd == "serve":
        if not getattr(args, "allow_insecure_local", False) and (
            not settings.api_token
            or settings.api_token.startswith("change-me")
            or len(settings.api_token) < 24
        ):
            logging.getLogger("perpdesk").error(
                "Refusing to start: PERPDESK_API_TOKEN must be set to a strong random token (>= 24 chars). "
                "Generate one with: python3 -c \"import secrets; print(secrets.token_urlsafe(32))\" "
                "(or pass --allow-insecure-local for local development)."
            )
            return 2
        scheduler = BackgroundScheduler(service, settings)
        scheduler.start()
        httpd = PerpDeskHTTPServer((settings.host, settings.port), service, settings)

        def _shutdown(signum, _frame):
            logging.getLogger("perpdesk").info("Received signal %s, shutting down...", signum)
            scheduler.stop()
            httpd.shutdown()

        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGINT, _shutdown)
        logging.getLogger("perpdesk").info(
            "Perp Desk v1 listening on http://%s:%d (Funnel UI block=%s)",
            settings.host,
            settings.port,
            settings.block_ui_on_funnel,
        )
        try:
            httpd.serve_forever()
        finally:
            scheduler.stop()
            httpd.server_close()
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
