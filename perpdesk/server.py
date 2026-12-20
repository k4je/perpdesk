"""HTTP server exposing Perp Desk private Web UI (/ & /ui/api/*), REST API (/api/*), and Streamable HTTP MCP (/mcp)."""

from __future__ import annotations

import hmac
import json
import logging
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from perpdesk import __version__
from perpdesk.config import Settings
from perpdesk.mcp_server import MCPHandler
from perpdesk.service import NotFoundError, PerpDeskService, ValidationError
from perpdesk.web import render_app_html

log = logging.getLogger("perpdesk.server")


class PerpDeskHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], service: PerpDeskService, settings: Settings):
        self.service = service
        self.settings = settings
        self.mcp = MCPHandler(service)
        super().__init__(server_address, PerpDeskRequestHandler)


class PerpDeskRequestHandler(BaseHTTPRequestHandler):
    server: PerpDeskHTTPServer

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)

    # --- Security Helpers ---

    def _is_funnel_request(self) -> bool:
        val = (self.headers.get("Tailscale-Funnel-Request") or "").strip()
        return bool(val and val != "0" and val.lower() != "false")

    def _check_bearer_auth(self) -> bool:
        expected = self.server.settings.api_token
        if not expected:
            return True
        auth = (self.headers.get("Authorization") or "").strip()
        if not auth.lower().startswith("bearer "):
            return False
        supplied = auth[7:].strip()
        return hmac.compare_digest(supplied, expected)

    def _require_api_auth(self) -> bool:
        if not self._check_bearer_auth():
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "Unauthorized", "message": "Valid Bearer token required."},
                extra_headers={"WWW-Authenticate": 'Bearer realm="PerpDesk"'},
            )
            return False
        return True

    def _require_private_ui(self) -> bool:
        if self.server.settings.block_ui_on_funnel and self._is_funnel_request():
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {
                    "error": "Forbidden",
                    "message": "Perp Desk Web UI is private to home LAN and Tailnet.",
                },
            )
            return False
        return True

    # --- Response Helpers ---

    def _send_json(
        self,
        status: int,
        payload: Any,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8") if payload is not None else b""
        self.send_response(status)
        if body:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_sse_json(self, status: int, payload: Any) -> None:
        data = f"event: message\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, status: int, html_text: str) -> None:
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Any:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValidationError("Request body exceeds 2 MB limit.")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise ValidationError(f"Invalid JSON body: {e}") from e

    # --- Dispatch ---

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Allow", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _dispatch(self, method: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items() if v}

        try:
            # Public healthcheck
            if method == "GET" and path == "/healthz":
                self._send_json(200, {"status": "ok", "service": "PerpDesk", "version": __version__})
                return

            # Private Web UI (LAN / Tailnet only — 403 via Tailscale Funnel)
            if method == "GET" and path in ("/", "/dashboard"):
                if not self._require_private_ui():
                    return
                self._send_html(200, render_app_html())
                return

            # Private UI JSON endpoints (LAN / Tailnet only — 403 via Tailscale Funnel)
            if path.startswith("/ui/api/"):
                if not self._require_private_ui():
                    return
                self._handle_shared_api(method, "/api/" + path[len("/ui/api/"):], query)
                return

            # Streamable HTTP MCP endpoint (Bearer auth required)
            if path == "/mcp":
                if not self._require_api_auth():
                    return
                if method == "POST":
                    body = self._read_json_body()
                    status, resp = self.server.mcp.handle_payload(body)
                    if resp is None:
                        self._send_json(status, None)
                        return
                    accept = (self.headers.get("Accept") or "").lower()
                    if "text/event-stream" in accept and "application/json" not in accept:
                        self._send_sse_json(status, resp)
                    else:
                        self._send_json(status, resp)
                    return
                if method == "DELETE":
                    self._send_json(204, None)
                    return
                self._send_json(
                    405,
                    {"error": "MethodNotAllowed", "message": "Use POST /mcp for MCP JSON-RPC calls."},
                    extra_headers={"Allow": "POST, DELETE, OPTIONS"},
                )
                return

            # Authenticated REST API (/api/*)
            if path.startswith("/api/"):
                if not self._require_api_auth():
                    return
                self._handle_shared_api(method, path, query)
                return

            self._send_json(404, {"error": "NotFound", "message": f"No route for {method} {path}"})

        except (ValidationError, ValueError) as e:
            self._send_json(400, {"error": "ValidationError", "message": str(e)})
        except (NotFoundError, KeyError) as e:
            self._send_json(404, {"error": "NotFound", "message": str(e)})
        except Exception as e:
            log.exception("Unhandled error for %s %s", method, path)
            self._send_json(500, {"error": "InternalServerError", "message": str(e)})

    def _handle_shared_api(self, method: str, path: str, query: dict[str, str]) -> None:
        s = self.server.service

        # Aggregate Dashboard
        if path == "/api/dashboard" and method == "GET":
            refresh = (query.get("live") or "1").lower() not in ("0", "false", "no")
            self._send_json(200, s.get_dashboard_payload(refresh_live=refresh))
            return

        # Scan Config
        if path == "/api/config" and method == "GET":
            live = (query.get("live") or "1").lower() not in ("0", "false", "no")
            self._send_json(200, s.get_scan_config(include_live_book=live))
            return

        # Rules
        if path == "/api/rules":
            if method == "GET":
                self._send_json(200, s.db.get_rules())
                return
            if method in ("PUT", "PATCH"):
                self._send_json(200, s.db.update_rules(self._read_json_body()))
                return

        # User Wallet
        if path == "/api/wallet":
            if method == "GET":
                self._send_json(200, s.db.get_user_wallet())
                return
            if method == "PUT":
                self._send_json(200, s.db.set_user_wallet(self._read_json_body()))
                return

        # X Accounts
        if path == "/api/accounts":
            if method == "GET":
                self._send_json(200, {"accounts": s.db.list_x_accounts()})
                return
            if method == "POST":
                self._send_json(201, s.db.upsert_x_account(self._read_json_body()))
                return

        if path == "/api/accounts/reorder" and method in ("POST", "PUT"):
            body = self._read_json_body()
            ids = body.get("ordered_ids") or []
            if not isinstance(ids, list) or not ids:
                raise ValidationError("ordered_ids must be a non-empty list")
            self._send_json(200, {"accounts": s.db.reorder_x_accounts([int(x) for x in ids])})
            return

        if path.startswith("/api/accounts/"):
            acc_id = int(path[len("/api/accounts/"):])
            if method in ("PUT", "PATCH"):
                body = self._read_json_body()
                body["id"] = acc_id
                self._send_json(200, s.db.upsert_x_account(body))
                return
            if method == "DELETE":
                ok = s.db.delete_x_account(acc_id)
                if not ok:
                    raise NotFoundError(f"X account {acc_id} not found")
                self._send_json(200, {"deleted": True, "id": acc_id})
                return

        # Tracked Wallets
        if path == "/api/tracked-wallets":
            if method == "GET":
                self._send_json(200, {"wallets": s.db.list_tracked_wallets()})
                return
            if method == "POST":
                self._send_json(201, s.db.upsert_tracked_wallet(self._read_json_body()))
                return

        if path == "/api/tracked-wallets/poll" and method == "POST":
            ev = s.poll_tracked_wallets()
            self._send_json(200, {"new_events_count": len(ev), "events": ev})
            return

        if path.startswith("/api/tracked-wallets/"):
            wid = int(path[len("/api/tracked-wallets/"):])
            if method in ("PUT", "PATCH"):
                body = self._read_json_body()
                body["id"] = wid
                self._send_json(200, s.db.upsert_tracked_wallet(body))
                return
            if method == "DELETE":
                if not s.db.delete_tracked_wallet(wid):
                    raise NotFoundError(f"Tracked wallet {wid} not found")
                self._send_json(200, {"deleted": True, "id": wid})
                return

        # Token Tiers
        if path == "/api/tokens":
            if method == "GET":
                self._send_json(200, {"tokens": s.db.list_token_tiers()})
                return
            if method == "POST":
                self._send_json(201, s.db.upsert_token_tier(self._read_json_body()))
                return

        if path.startswith("/api/tokens/"):
            tid = int(path[len("/api/tokens/"):])
            if method in ("PUT", "PATCH"):
                body = self._read_json_body()
                body["id"] = tid
                self._send_json(200, s.db.upsert_token_tier(body))
                return
            if method == "DELETE":
                if not s.db.delete_token_tier(tid):
                    raise NotFoundError(f"Token {tid} not found")
                self._send_json(200, {"deleted": True, "id": tid})
                return

        # Chart & Liquidity Brief
        if path == "/api/chart" and method == "GET":
            coin = query.get("coin") or ""
            if not coin:
                raise ValidationError("coin query param is required")
            inc_candles = (query.get("candles") or "").lower() in ("1", "true", "yes")
            self._send_json(
                200,
                s.get_chart_and_liquidity(coin, side=query.get("side"), include_candles=inc_candles),
            )
            return

        # Trade Ticket Calculator
        if path == "/api/ticket" and method == "POST":
            self._send_json(200, s.calculate_trade_ticket(self._read_json_body()))
            return

        # Live Book
        if path == "/api/live-book" and method == "GET":
            self._send_json(200, s.get_live_book())
            return

        # Signals
        if path == "/api/signals":
            if method == "GET":
                self._send_json(200, {"signals": s.db.list_signals(limit=int(query.get("limit") or "40"))})
                return
            if method == "POST":
                self._send_json(201, s.db.insert_signal(self._read_json_body()))
                return

        if path.startswith("/api/signals/") and method in ("PATCH", "PUT"):
            sid = int(path[len("/api/signals/"):])
            body = self._read_json_body()
            patch: dict[str, Any] = {}
            if "status" in body and body["status"] is not None:
                status = str(body.get("status") or "").strip()
                if status not in ("surfaced", "taken", "passed", "expired"):
                    raise ValidationError("status must be surfaced, taken, passed, or expired")
                patch["status"] = status
            for k in ("tweet_url", "source_url", "tweet_urls", "source_urls"):
                if k in body:
                    patch[k] = body[k]
            if not patch:
                raise ValidationError("Provide status and/or tweet_url/source_urls to update")
            self._send_json(200, s.db.update_signal(sid, patch))
            return

        # Webhook Status & Manual Triggers
        if path == "/api/webhooks/status" and method == "GET":
            self._send_json(200, s.get_webhook_status())
            return

        if path == "/api/webhooks/trigger-scan" and method == "POST":
            body = self._read_json_body()
            self._send_json(200, s.trigger_scan_webhook(slot="manual", force=bool(body.get("force", True))))
            return

        if path == "/api/webhooks/trigger-journal" and method == "POST":
            body = self._read_json_body()
            self._send_json(200, s.trigger_journal_webhook(slot="manual", force=bool(body.get("force", True))))
            return

        # Journal Sync & Trades
        if path == "/api/journal/sync" and method == "POST":
            self._send_json(200, s.sync_journal())
            return

        if path == "/api/scoreboard" and method == "GET":
            self._send_json(200, s.get_scoreboard())
            return

        if path.startswith("/api/trades/"):
            tid = int(path[len("/api/trades/"):])
            if method in ("PATCH", "PUT"):
                self._send_json(200, s.tag_trade(tid, self._read_json_body()))
                return
            if method == "DELETE":
                if not s.db.delete_trade(tid):
                    raise NotFoundError(f"Trade {tid} not found")
                self._send_json(200, {"deleted": True, "id": tid})
                return

        self._send_json(404, {"error": "NotFound", "message": f"Unknown API endpoint: {method} {path}"})
