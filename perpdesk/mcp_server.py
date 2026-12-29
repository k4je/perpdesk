"""Streamable HTTP MCP server wrapping PerpDeskService (zero external dependencies)."""

from __future__ import annotations

import json
import logging
from typing import Any

from perpdesk import __version__
from perpdesk.service import NotFoundError, PerpDeskService, ValidationError

log = logging.getLogger("perpdesk.mcp")

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_scan_config",
        "description": (
            "Fetch live Perp Desk configuration before scanning X: active X accounts grouped by category "
            "(Market, Technical Setups, Macro Analysis) including signal_role ('full' | 'confirmation'), "
            "Token Tier List (favorites/neutral/short candidates), tracked wallets, risk/liquidity rules, "
            "open risk summary (with open_slots_remaining and available_risk_pct), halt/tilt status, "
            "plus source_role_guidance and surfacing_guidance."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_live_book": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "get_chart_and_liquidity",
        "description": (
            "Fetch a compact multi-timeframe TA & Hyperliquid Liquidity Brief for any coin (main, xyz:, or io:). "
            "Returns 1D/4H/1H trend, EMAs, RSI, ATR, swing highs/lows, BTC 4H regime, live L2 order book "
            "spread/depth/walls/imbalance, Open Interest 4h/24h delta, cross-venue funding, maxLeverage, and Token Tier bias."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "coin": {"type": "string", "description": "Hyperliquid coin symbol, e.g. BTC, ZEC, HYPE, xyz:NVDA, io:PRL"},
                "side": {"type": "string", "enum": ["long", "short"], "description": "Optional directional bias being evaluated"},
            },
            "required": ["coin"],
        },
    },
    {
        "name": "calculate_trade_ticket",
        "description": (
            "Compute verified 1R position sizing (single entry OR 2-tranche scaled starter + add-lower entry), "
            "effective leverage vs Hyperliquid maxLeverage, L2 slippage & liquidity gate check, funding drag, "
            "portfolio exposure check, and tilt notices — and log the surfaced setup to Perp Desk. "
            "For public X-originated signals, pass tweet_url (or source_urls). For feed_type='protected' accounts, "
            "NEVER pass tweet_url/source_urls and keep thesis paraphrased."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "coin": {"type": "string"},
                "side": {"type": "string", "enum": ["long", "short"]},
                "entry_px": {"type": "number", "description": "Primary entry price (market or limit)"},
                "stop_px": {"type": "number", "description": "Structural stop-loss triggerPx"},
                "add_px": {
                    "type": "number",
                    "description": "Optional lower add-on limit price for high-conviction scaled longs (or higher for shorts). Combined risk stays within 1R.",
                },
                "tp1_px": {"type": "number", "description": "Chart-anchored first take-profit level"},
                "tp2_px": {"type": "number", "description": "Chart-anchored second/full target level"},
                "conviction": {"type": "string", "enum": ["standard", "high"], "default": "standard"},
                "risk_pct": {"type": "number", "description": "Optional explicit % account risk override (capped by max_risk_pct)"},
                "sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Originating X handle(s) or wallet label(s), e.g. ['example_momentum']",
                },
                "tweet_url": {
                    "type": "string",
                    "description": "Direct X/Twitter URL for public posts (e.g. https://x.com/handle/status/1234567890). Omit for feed_type='protected' accounts (stripped server-side).",
                },
                "source_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of direct X/Twitter URLs for public posts. Omit for feed_type='protected' accounts (stripped server-side).",
                },
                "category": {"type": "string", "enum": ["Market", "Technical Setups", "Macro Analysis"]},
                "entry_style": {"type": "string", "enum": ["market", "scaled_tranches", "limit", "zone_limit"]},
                "confluence": {
                    "type": "boolean",
                    "description": "True when a second active X source or tracked wallet agrees (auto-inferred true when sources has >1 entry).",
                },
                "thesis": {"type": "string", "description": "1-2 line summary of the signal (paraphrase any protected account)"},
                "ta_summary": {"type": "string", "description": "1-2 line AI TA rationale referencing chart levels & liquidity"},
                "log_signal": {"type": "boolean", "default": True},
            },
            "required": ["coin", "side", "entry_px", "stop_px"],
        },
    },
    {
        "name": "log_signal",
        "description": (
            "Log a passed or surfaced signal note to Perp Desk without recalculating sizing. "
            "Pass tweet_url (or source_urls) for public X posts; for feed_type='protected' accounts, "
            "omit URLs and paraphrase thesis (URLs are also stripped server-side)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "coin": {"type": "string"},
                "side": {"type": "string", "enum": ["long", "short"]},
                "sources": {"type": "array", "items": {"type": "string"}},
                "tweet_url": {
                    "type": "string",
                    "description": "Direct X/Twitter URL for public posts (e.g. https://x.com/handle/status/1234567890). Omit for protected accounts.",
                },
                "source_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of direct X/Twitter URLs for public posts. Omit for protected accounts.",
                },
                "category": {"type": "string"},
                "entry_style": {"type": "string", "enum": ["market", "scaled_tranches", "limit", "zone_limit"]},
                "confluence": {
                    "type": "boolean",
                    "description": "True when a second active X source or tracked wallet agrees (auto-inferred true when sources has >1 entry).",
                },
                "status": {"type": "string", "enum": ["surfaced", "passed"], "default": "passed"},
                "thesis": {"type": "string"},
                "ta_summary": {"type": "string"},
            },
            "required": ["coin", "side"],
        },
    },
    {
        "name": "get_wallet_alerts",
        "description": (
            "Fetch newly detected opens, closes, flips, or major size changes on tracked Hyperliquid wallets. "
            "Recommended: read with mark_seen=false, then call again with mark_seen_ids=[ids you read] to "
            "acknowledge exactly those alerts. include_seen=true and/or lookback_hours (1-720, default 24) "
            "re-read recent alerts including already-seen ones (never marks). Legacy mark_seen=true without "
            "IDs claims all unseen alerts (default false). Pass refresh_now=true to force an immediate live check."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mark_seen": {"type": "boolean", "default": False},
                "refresh_now": {"type": "boolean", "default": False},
                "mark_seen_ids": {"type": "array", "items": {"type": "integer"}},
                "include_seen": {"type": "boolean", "default": False},
                "lookback_hours": {"type": "number", "minimum": 1, "maximum": 720},
                "limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 200},
            },
        },
    },
    {
        "name": "get_live_book",
        "description": (
            "Fetch live whole account value (spot USDC + spot HYPE at mid, excluding MAX), "
            "open perp positions across main/xyz/io with stops/TPs/funding, resting orders, and tilt status."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sync_journal",
        "description": (
            "Sync newly closed Hyperliquid perp trades from your configured wallet into the Perp Desk v1 trade journal "
            "(net P&L after fees, funding separated). Auto-suggests execution_tag on new trades and returns "
            "newly_added, last_journal_push, unpushed_trades, needs_review_trades, execution_reviews (plan-vs-actual "
            "ratios & deterministic tag suggestions), and auto_tagging_guidance so you can proactively call tag_trade."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "tag_trade",
        "description": (
            "Update a closed trade in the journal with source credit (e.g. 'handle_a' or 'handle_a + handle_b', "
            "'Self'), category, execution_tag, and why_takeaway. Call proactively during journal sync/review using "
            "sync_journal's execution_reviews, needs_review_trades, and chat context (no need to wait for the user)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "trade_id": {"type": "integer"},
                "credit": {"type": "string"},
                "category": {"type": "string", "enum": ["Market", "Technical Setups", "Macro Analysis", "Self", ""]},
                "execution_tag": {
                    "type": "string",
                    "enum": [
                        "",
                        "Followed Plan",
                        "Scaled Plan",
                        "Chased Loss",
                        "Oversized",
                        "Added Unplanned",
                        "Early Exit",
                        "Bad Call",
                    ],
                },
                "why_takeaway": {"type": "string"},
            },
            "required": ["trade_id"],
        },
    },
    {
        "name": "get_scoreboard",
        "description": (
            "Fetch the Perp Desk v1 trade journal scoreboard: totals, P&L by X account (trades taken), "
            "P&L by coin, P&L by execution tag, and recent closed trades."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_trades": {"type": "boolean", "default": False},
                "trades_limit": {"type": "integer", "default": 15},
            },
        },
    },
]


class MCPHandler:
    """Stateless JSON-RPC 2.0 handler for Streamable HTTP MCP."""

    def __init__(self, service: PerpDeskService):
        self.service = service

    def handle_payload(self, payload: Any) -> tuple[int, Any]:
        if isinstance(payload, list):
            if not payload:
                return 400, self._error(None, -32600, "Empty batch")
            if len(payload) > 20:
                return 400, self._error(None, -32600, "Batch size exceeds maximum of 20")
            responses = []
            for item in payload:
                resp = self._handle_one(item)
                if resp is not None:
                    responses.append(resp)
            if not responses:
                return 202, None
            return 200, responses

        if not isinstance(payload, dict):
            return 400, self._error(None, -32600, "Invalid JSON-RPC request")

        resp = self._handle_one(payload)
        if resp is None:
            return 202, None
        return 200, resp

    def _handle_one(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            return self._error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")

        req_id = msg.get("id")
        method = str(msg["method"])
        params = msg.get("params") or {}

        if req_id is None and method.startswith("notifications/"):
            return None

        if method == "initialize":
            client_ver = str(params.get("protocolVersion") or "2025-03-26")
            proto = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
            return self._result(
                req_id,
                {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "PerpDesk", "version": __version__},
                },
            )

        if method == "ping":
            return self._result(req_id, {})

        if method == "tools/list":
            return self._result(req_id, {"tools": MCP_TOOLS})

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                return self._error(req_id, -32602, "Tool arguments must be an object")
            try:
                output = self._call_tool(tool_name, args)
                return self._result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(output, indent=2)}],
                        "structuredContent": output,
                        "isError": False,
                    },
                )
            except KeyError:
                return self._error(req_id, -32601, f"Unknown tool: {tool_name}")
            except (ValidationError, NotFoundError, ValueError) as e:
                err_payload = {"error": type(e).__name__, "message": str(e)}
                return self._result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(err_payload, indent=2)}],
                        "structuredContent": err_payload,
                        "isError": True,
                    },
                )
            except Exception:
                log.exception("MCP tool '%s' failed", tool_name)
                err_payload = {"error": "InternalError", "message": "Internal server error"}
                return self._result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(err_payload, indent=2)}],
                        "structuredContent": err_payload,
                        "isError": True,
                    },
                )

        if req_id is None:
            return None
        return self._error(req_id, -32601, f"Method not found: {method}")

    def _call_tool(self, name: str, args: dict[str, Any]) -> Any:
        s = self.service
        if name == "get_scan_config":
            return s.get_scan_config(include_live_book=bool(args.get("include_live_book", True)))
        if name == "get_chart_and_liquidity":
            return s.get_chart_and_liquidity(str(args.get("coin") or ""), side=args.get("side"))
        if name == "calculate_trade_ticket":
            return s.calculate_trade_ticket(args)
        if name == "log_signal":
            return s.db.insert_signal(args)
        if name == "get_wallet_alerts":
            lb = args.get("lookback_hours")
            return s.get_wallet_alerts(
                mark_seen=bool(args.get("mark_seen", False)),
                refresh_now=bool(args.get("refresh_now", False)),
                include_seen=bool(args.get("include_seen", False)),
                lookback_hours=float(lb) if lb is not None else None,
                mark_seen_ids=args.get("mark_seen_ids"),
                limit=int(args.get("limit") or 30),
            )
        if name == "get_live_book":
            return s.get_live_book()
        if name == "sync_journal":
            return s.sync_journal()
        if name == "tag_trade":
            tid = int(args.get("trade_id") or 0)
            if tid <= 0:
                raise ValidationError("trade_id is required")
            patch = {k: v for k, v in args.items() if k != "trade_id"}
            return s.tag_trade(tid, patch)
        if name == "get_scoreboard":
            sb = s.get_scoreboard()
            if not bool(args.get("include_trades", False)):
                sb = dict(sb)
                sb.pop("trades", None)
            else:
                lim = int(args.get("trades_limit") or 15)
                sb = dict(sb)
                sb["trades"] = sb["trades"][:lim]
            return sb
        raise KeyError(name)

    @staticmethod
    def _result(req_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
