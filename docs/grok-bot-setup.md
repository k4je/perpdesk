# Grok Bot Cutover & Setup Guide for Perp Desk

Perp Desk runs on your home server (e.g., Raspberry Pi at `http://<pi-ip>:8097`) and owns all live rules, 7-day scan push scheduling, X account rankings/categories, Token Tier List, Hyperliquid TA & L2 order book math, Open Interest tracking, wallet polling, and trade journaling.

---

## Step 1: Expose `/mcp` & `/api/*` via Tailscale Funnel

On your home server (using port `:8443` if `:443` is already used by another app like `FITstack`, or `:443` if free):

```bash
sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8097
tailscale funnel status
```

Verify external security from a device **outside** your Tailnet (Web UI must return `403`, unauthenticated `/mcp` must return `401`):

```bash
curl -s -o /dev/null -w "UI: %{http_code}\n" https://pi-server.<your-tailnet>.ts.net:8443/
curl -s -o /dev/null -w "MCP no-auth: %{http_code}\n" -X POST https://pi-server.<your-tailnet>.ts.net:8443/mcp -d '{}'
```

Print your Bearer token from `.env`:

```bash
grep PERPDESK_API_TOKEN ~/docker/perpdesk/.env
```

---

## Step 2: Add Perp Desk as a Connected App (Remote MCP) in Grok Bot

- **Server URL:** `https://pi-server.<your-tailnet>.ts.net:8443/mcp`
- **HTTP Headers:**
  - **Key:** `Authorization`
  - **Value:** `Bearer <your-PERPDESK_API_TOKEN>` *(paste only the token string after `=`)*
- **Client ID / Secret:** Leave blank (Bearer token auth, no OAuth).

---

## Step 3: Wire Webhook-Triggered Routines (Recommended — Dashboard Controls All Schedules)

Instead of managing cron schedules inside Grok chat, create **two Webhook-triggered routines** in Grok Bot and add their Webhook URLs + signing keys to `~/docker/perpdesk/.env` (`PERPDESK_SCAN_WEBHOOK_URL`, `PERPDESK_SCAN_WEBHOOK_SECRET`, `PERPDESK_JOURNAL_WEBHOOK_URL`, `PERPDESK_JOURNAL_WEBHOOK_SECRET`), then run `docker compose up -d`.

From that point on, editing **Daily Signal Scan Times (ET)** (7 days/week) or **Manual Pause** in the Perp Desk UI takes effect automatically within 30 seconds — and you can trigger on-demand pushes via **Push Scan Now** / **Push Journal Now**.

### Routine 1 — Perp Signal Scan (Webhook Trigger)
> When triggered by the `perpdesk_signal_scan` webhook, use the attached `scan_config` and `wallet_alerts` to scan only the active X accounts since your last seen ID (respecting any privacy notes on protected accounts — paraphrase in chat only). Ignore pure banter/noise. For genuine directional leads or wallet alerts, call `get_chart_and_liquidity(coin, side)` and `calculate_trade_ticket` (or `log_signal` for notable passes) — always include `tweet_url` (the direct `https://x.com/<handle>/status/<id>` link) so Perp Desk's Surfaced Signals table links to the tweet. Apply your AI technical analysis (anchoring TP1/TP2 to chart levels & L2 walls, using scaled 2-tranche entries on high-conviction Market longs when appropriate), and send tight 6-line trade tickets here. Stay silent if nothing qualifies.

### Routine 2 — Perp Daily Journal (Webhook Trigger)
> When triggered by the `perpdesk_daily_journal` webhook, summarize any `newly_added` closed trades (2–3 lines with `trade_id`, coin, side, net P&L ex/incl funding, and auto-matched credit so I can reply to tag them via `tag_trade`). If `is_sunday_scoreboard` is true, also send a tight 6–8 line weekly scoreboard from the attached `scoreboard`.

---

## Step 4: One-Time Initial Prompt in Perp Chat

```text
We have connected Perp Desk running on my home server as a Streamable HTTP MCP server, and both Signal Scan and Daily Journal pushes are driven by Perp Desk webhooks.

Going forward:
1. You are strictly a lean X scanner, AI technical analyst, and trade-idea surfacer. I approve and place all orders myself. Do not keep local journal files or pull raw Hyperliquid candle JSON manually.
2. Use the Perp Desk MCP tools for all reads and trade math (`get_scan_config`, `get_chart_and_liquidity`, `calculate_trade_ticket`, `get_wallet_alerts`, `get_live_book`, `sync_journal`, `tag_trade`, `get_scoreboard`).
3. Keep trade alerts to 6 tight lines (Setup, Order/Tranches/Eff. Leverage, Levels & Risk, AI TA & Liquidity, Management Plan, Warnings/Book).

Test the connection by calling `get_scan_config` and `get_live_book`.
```
