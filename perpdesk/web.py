"""Zero-CDN, dark, mobile-friendly interactive Web UI for Perp Desk (LAN & Tailnet only)."""

from __future__ import annotations


def render_app_html() -> str:
    return _APP_HTML


_APP_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Perp Desk v1</title>
<style>
  :root {
    --bg: #0b0f17;
    --panel: #121826;
    --panel2: #171f31;
    --border: #253049;
    --text: #e6edf7;
    --muted: #8b9bb8;
    --accent: #38bdf8;
    --green: #22c55e;
    --red: #ef4444;
    --amber: #f59e0b;
    --purple: #a855f7;
    --radius: 10px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    font-size: 14px;
    line-height: 1.45;
  }
  a { color: var(--accent); text-decoration: none; }
  .wrap { max-width: 1320px; margin: 0 auto; padding: 14px 16px 60px; }
  header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; padding: 12px 16px; background: var(--panel);
    border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 14px;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand h1 { margin: 0; font-size: 18px; letter-spacing: 0.2px; }
  .pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--panel2); border: 1px solid var(--border); color: var(--text);
  }
  .pill.green { color: #86efac; border-color: #166534; background: rgba(34,197,94,0.12); }
  .pill.red { color: #fca5a5; border-color: #991b1b; background: rgba(239,68,68,0.12); }
  .pill.amber { color: #fcd34d; border-color: #92400e; background: rgba(245,158,11,0.14); }
  .pill.blue { color: #7dd3fc; border-color: #075985; background: rgba(56,189,248,0.12); }
  .pill.purple { color: #d8b4fe; border-color: #6b21a8; background: rgba(168,85,247,0.14); }
  .hdr-right { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .tabs {
    display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px;
  }
  .tab {
    padding: 8px 14px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--panel); color: var(--muted); cursor: pointer; font-weight: 600; font-size: 13px;
  }
  .tab.active { background: var(--accent); color: #06131f; border-color: var(--accent); }
  .tab:hover:not(.active) { color: var(--text); border-color: #3a4a6e; }
  .panel {
    background: var(--panel); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 14px 16px; margin-bottom: 14px;
  }
  .panel h2 {
    margin: 0 0 10px; font-size: 15px; display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }
  .kpi-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px;
  }
  .kpi {
    background: var(--panel); border: 1px solid var(--border); border-radius: var(--radius); padding: 11px 13px;
  }
  .kpi .lbl { font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); }
  .kpi .val { font-size: 20px; font-weight: 700; margin-top: 3px; }
  .kpi .sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .pos { color: var(--green); }
  .neg { color: var(--red); }
  .muted { color: var(--muted); }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
  @media (max-width: 900px) { .grid-2, .grid-3 { grid-template-columns: 1fr; } }
  .tbl-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td {
    text-align: left; padding: 8px 9px; border-bottom: 1px solid var(--border); vertical-align: middle;
  }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; white-space: nowrap; }
  tr:hover td { background: rgba(255,255,255,0.02); }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  button, .btn {
    background: var(--panel2); color: var(--text); border: 1px solid var(--border);
    padding: 6px 11px; border-radius: 7px; cursor: pointer; font-size: 12px; font-weight: 600;
  }
  button:hover { border-color: var(--accent); }
  button.primary { background: var(--accent); color: #05131f; border-color: var(--accent); }
  button.danger { border-color: #7f1d1d; color: #fca5a5; }
  button.danger:hover { background: rgba(239,68,68,0.16); }
  button.sm { padding: 3px 7px; font-size: 11px; }
  input, select, textarea {
    background: #0d1320; color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: 7px 9px; font-size: 13px; font-family: inherit;
  }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent); }
  .form-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin-bottom: 10px; }
  .field { display: flex; flex-direction: column; gap: 4px; min-width: 130px; flex: 1; }
  .field label { font-size: 11px; color: var(--muted); font-weight: 600; text-transform: uppercase; }
  .rules-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
  .rule-card {
    background: var(--panel2); border: 1px solid var(--border); border-radius: 8px; padding: 12px;
  }
  .rule-card h3 { margin: 0 0 10px; font-size: 13px; color: var(--accent); }
  .chk-row { display: flex; align-items: center; gap: 8px; margin: 7px 0; cursor: pointer; }
  .chk-row input[type="checkbox"] { width: 16px; height: 16px; }
  .tier-col {
    background: var(--panel2); border: 1px solid var(--border); border-radius: 9px; padding: 12px; min-height: 220px;
  }
  .tier-col h3 { margin: 0 0 4px; font-size: 14px; }
  .tier-desc { font-size: 11px; color: var(--muted); margin-bottom: 10px; }
  .token-card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
    padding: 9px 10px; margin-bottom: 8px; display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }
  .token-card .sym { font-weight: 700; font-size: 14px; }
  .token-card .note { font-size: 11px; color: var(--muted); }
  .hidden { display: none !important; }
  .toast {
    position: fixed; bottom: 18px; right: 18px; background: #0f172a; color: var(--text);
    border: 1px solid var(--accent); padding: 10px 14px; border-radius: 8px;
    font-size: 13px; font-weight: 600; z-index: 999; box-shadow: 0 8px 24px rgba(0,0,0,0.45);
  }
  .modal-bg {
    position: fixed; inset: 0; background: rgba(0,0,0,0.68); display: flex;
    align-items: center; justify-content: center; padding: 16px; z-index: 900;
  }
  .modal {
    background: var(--panel); border: 1px solid var(--border); border-radius: 11px;
    padding: 18px; width: 100%; max-width: 540px; max-height: 90vh; overflow-y: auto;
  }
  .modal h3 { margin: 0 0 12px; }
  .chart-out {
    background: #090d15; border: 1px solid var(--border); border-radius: 8px;
    padding: 12px; margin-top: 10px; font-size: 12.5px;
  }
  .svg-chart-wrap {
    margin: 10px 0 12px; background: #070b12; border: 1px solid var(--border);
    border-radius: 8px; padding: 8px 10px 6px;
  }
  .chart-toolbar {
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 8px; margin-bottom: 6px; font-size: 12px;
  }
  .chart-legend { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; font-size: 11.5px; color: var(--muted); }
  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .sig-table { width: 100%; border-collapse: collapse; }
  .sig-table th, .sig-table td { padding: 9px 8px; vertical-align: top; }
  .sig-sources { display: flex; flex-wrap: wrap; gap: 3px 6px; max-width: 155px; line-height: 1.35; overflow-wrap: anywhere; }
  .sig-levels { font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; line-height: 1.45; }
  .sig-notes { font-size: 12.5px; line-height: 1.45; min-width: 220px; overflow-wrap: break-word; }
  .sig-sub { font-size: 11px; color: var(--muted); margin-top: 3px; line-height: 1.35; }
  .hip4-box { margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--border); }
  .hip4-hdr { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 12.5px; font-weight: 700; color: var(--muted); }
  .trades-table { width: 100%; border-collapse: collapse; }
  .trades-table th, .trades-table td { padding: 9px 8px; vertical-align: top; }
  .tr-meta { white-space: nowrap; }
  .tr-window { font-size: 12px; white-space: nowrap; font-variant-numeric: tabular-nums; line-height: 1.4; }
  .tr-levels { font-size: 12.5px; font-variant-numeric: tabular-nums; white-space: nowrap; line-height: 1.4; }
  .tr-credit { max-width: 175px; line-height: 1.35; overflow-wrap: anywhere; }
  .tr-notes { font-size: 12.5px; line-height: 1.45; min-width: 240px; overflow-wrap: break-word; }
  .coin-link { color: var(--text); display: inline-flex; align-items: center; gap: 3px; }
  .coin-link:hover { color: var(--accent); }
  .coin-ext { font-size: 10px; color: var(--muted); }
  .coin-link:hover .coin-ext { color: var(--accent); }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <h1>Perp Desk <span class="muted" style="font-weight:500">v1</span></h1>
      <span id="hdr-wallet" class="pill blue">main-wallet</span>
      <span id="hdr-status" class="pill green">Active</span>
    </div>
    <div class="hdr-right">
      <span id="hdr-acct" class="pill">Acct: --</span>
      <span id="hdr-risk" class="pill">Open Risk: --</span>
      <button onclick="syncNow()" id="btn-sync">Sync HL Now</button>
      <button onclick="loadDashboard(true)">Refresh</button>
    </div>
  </header>

  <nav class="tabs">
    <button class="tab active" data-tab="journal" onclick="switchTab('journal')">Journal &amp; Scoreboard</button>
    <button class="tab" data-tab="signals" onclick="switchTab('signals')">Signals &amp; Live TA</button>
    <button class="tab" data-tab="accounts" onclick="switchTab('accounts')">X Accounts &amp; Wallets</button>
    <button class="tab" data-tab="tokens" onclick="switchTab('tokens')">Token Tier List</button>
    <button class="tab" data-tab="rules" onclick="switchTab('rules')">Rules &amp; Risk</button>
  </nav>

  <!-- TAB 1: JOURNAL & SCOREBOARD -->
  <section id="tab-journal">
    <div class="kpi-grid" id="kpi-strip"></div>

    <div class="panel">
      <h2>
        <span>Live Open Positions &amp; Resting Orders</span>
        <span id="open-meta" class="muted" style="font-size:12px"></span>
      </h2>
      <div class="tbl-wrap" id="open-positions-box">Loading...</div>
    </div>

    <div class="panel">
      <h2>
        <span>X Account Scoreboard (Graded on Trades Taken)</span>
        <div style="display:flex;gap:6px">
          <button class="sm" id="btn-sort-rank" onclick="setAccountSort('rank')">Sort: Priority Rank</button>
          <button class="sm" id="btn-sort-pnl" onclick="setAccountSort('pnl')">Sort: Credited P&amp;L</button>
        </div>
      </h2>
      <div class="tbl-wrap" id="account-scoreboard-box"></div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <h2><span>P&amp;L by Coin</span></h2>
        <div class="tbl-wrap" id="coin-pnl-box"></div>
      </div>
      <div class="panel">
        <h2><span>P&amp;L by Execution Tag</span></h2>
        <div class="tbl-wrap" id="tag-pnl-box"></div>
      </div>
    </div>

    <div class="panel">
      <h2>
        <span>Closed Trades (Perp Desk v1)</span>
        <span class="muted" style="font-size:12px">Auto-synced from Hyperliquid · Click Edit to assign Credit / Tag / Takeaway</span>
      </h2>
      <div class="tbl-wrap" id="trades-table-box"></div>
    </div>
  </section>

  <!-- TAB 2: SIGNALS & LIVE TA -->
  <section id="tab-signals" class="hidden">
    <div class="panel">
      <h2><span>Live Hyperliquid Chart &amp; L2 Order Book Scanner</span></h2>
      <div class="form-row">
        <div class="field" style="max-width:200px">
          <label>Coin (main, xyz:, io:)</label>
          <input id="scan-coin" placeholder="BTC, ZEC, xyz:NVDA" value="BTC">
        </div>
        <div class="field" style="max-width:140px">
          <label>Side Bias</label>
          <select id="scan-side">
            <option value="">Any</option>
            <option value="long">Long</option>
            <option value="short">Short</option>
          </select>
        </div>
        <button class="primary" onclick="runLiveChartScan()">Analyze Chart &amp; Book</button>
      </div>
      <div id="live-chart-result" class="chart-out hidden"></div>
    </div>

    <div class="panel">
      <h2><span>Surfaced Signals</span></h2>
      <div class="tbl-wrap" id="signals-box"></div>
    </div>

    <div class="panel">
      <h2>
        <span>Tracked Wallet Events (Native Pi Poller)</span>
        <button class="sm" onclick="pollWalletsNow()">Poll Wallets Now</button>
      </h2>
      <div class="tbl-wrap" id="wallet-events-box"></div>
    </div>
  </section>

  <!-- TAB 3: X ACCOUNTS & WALLETS -->
  <section id="tab-accounts" class="hidden">
    <div class="panel">
      <h2><span>Favorite X Accounts (Reorder · Categorize · Edit)</span></h2>
      <div class="tbl-wrap" id="x-accounts-box"></div>
      <h3 style="margin:14px 0 8px;font-size:13px;color:var(--accent)">+ Add X Account</h3>
      <div class="form-row">
        <div class="field"><label>Handle</label><input id="new-x-handle" placeholder="handle (no @)"></div>
        <div class="field"><label>Display Name</label><input id="new-x-name" placeholder="Name"></div>
        <div class="field"><label>Category</label>
          <select id="new-x-cat">
            <option value="Market">Market</option>
            <option value="Technical Setups" selected>Technical Setups</option>
            <option value="Macro Analysis">Macro Analysis</option>
          </select>
        </div>
        <div class="field"><label>Role</label>
          <select id="new-x-role">
            <option value="full" selected>Full Signal</option>
            <option value="confirmation">Confirmation</option>
          </select>
        </div>
        <div class="field"><label>Feed</label>
          <select id="new-x-feed">
            <option value="public">Public X</option>
            <option value="protected">Protected</option>
          </select>
        </div>
        <div class="field" style="flex:2"><label>Notes</label><input id="new-x-notes" placeholder="Why you follow / style"></div>
        <button class="primary" onclick="addXAccount()">Add Account</button>
      </div>
    </div>

    <div class="panel">
      <h2><span>Tracked Hyperliquid Wallets</span></h2>
      <div class="tbl-wrap" id="wallets-box"></div>
      <h3 style="margin:14px 0 8px;font-size:13px;color:var(--accent)">+ Add Tracked Wallet</h3>
      <div class="form-row">
        <div class="field"><label>Label</label><input id="new-w-label" placeholder="e.g. Trader XYZ"></div>
        <div class="field" style="flex:2"><label>Address (0x...)</label><input id="new-w-addr" placeholder="0x..."></div>
        <div class="field"><label>Linked X Handle</label><input id="new-w-handle" placeholder="optional"></div>
        <div class="field"><label>Kind</label>
          <select id="new-w-kind"><option value="perp">Perp</option><option value="stake">Stake</option></select>
        </div>
        <div class="field"><label>Confirmed?</label>
          <select id="new-w-conf"><option value="1">Confirmed</option><option value="0" selected>Unconfirmed</option></select>
        </div>
        <button class="primary" onclick="addWallet()">Add Wallet</button>
      </div>
    </div>
  </section>

  <!-- TAB 4: TOKEN TIER LIST -->
  <section id="tab-tokens" class="hidden">
    <div class="panel">
      <h2><span>Add or Update Token Tier</span></h2>
      <div class="form-row">
        <div class="field" style="max-width:180px"><label>Ticker (e.g. BTC, xyz:NVDA)</label><input id="new-tok-coin" placeholder="SOL or xyz:MU"></div>
        <div class="field" style="max-width:220px"><label>Tier</label>
          <select id="new-tok-tier">
            <option value="favorite">Top Favorites (Long Bias)</option>
            <option value="neutral">Neutral</option>
            <option value="short_candidate">Least Favorite (Short Candidate)</option>
          </select>
        </div>
        <div class="field" style="flex:2"><label>Notes</label><input id="new-tok-notes" placeholder="Optional trading notes"></div>
        <button class="primary" onclick="addToken()">Save Token</button>
      </div>
    </div>

    <div class="grid-3">
      <div class="tier-col">
        <h3 style="color:var(--green)">Top Favorites (Long Bias)</h3>
        <div class="tier-desc">Tokens you love trading &amp; are comfortable sizing larger on longs.</div>
        <div id="tier-favorite"></div>
      </div>
      <div class="tier-col">
        <h3 style="color:var(--accent)">Neutral / Opportunistic</h3>
        <div class="tier-desc">Standard sizing either direction when setups align.</div>
        <div id="tier-neutral"></div>
      </div>
      <div class="tier-col">
        <h3 style="color:var(--red)">Least Favorite (Short Candidates)</h3>
        <div class="tier-desc">Preferred short candidates on pops — never blocks trading.</div>
        <div id="tier-short_candidate"></div>
      </div>
    </div>
  </section>

  <!-- TAB 5: RULES & RISK -->
  <section id="tab-rules" class="hidden">
    <div class="panel">
      <h2>
        <span>Live Rules &amp; Risk Controls (Read by Grok on Every Scan)</span>
        <button class="primary" onclick="saveRules()">Save All Rules</button>
      </h2>
      <div class="rules-grid" id="rules-form"></div>
    </div>
  </section>
</div>

<!-- EDIT TRADE MODAL -->
<div id="trade-modal" class="modal-bg hidden" onclick="if(event.target===this)closeModal('trade-modal')">
  <div class="modal">
    <h3>Edit Closed Trade <span id="tm-title" class="muted"></span></h3>
    <input type="hidden" id="tm-id">
    <div class="form-row">
      <div class="field">
        <label>Credit (X handle or multi: a + b, or Self)</label>
        <input id="tm-credit" list="credit-datalist">
        <datalist id="credit-datalist"></datalist>
      </div>
    </div>
    <div class="form-row">
      <div class="field">
        <label>Category</label>
        <select id="tm-cat">
          <option value="">(None)</option>
          <option value="Market">Market</option>
          <option value="Technical Setups">Technical Setups</option>
          <option value="Macro Analysis">Macro Analysis</option>
          <option value="Self">Self</option>
        </select>
      </div>
      <div class="field">
        <label>Execution Tag</label>
        <select id="tm-tag"></select>
      </div>
    </div>
    <div class="form-row">
      <div class="field">
        <label>Why / Takeaway</label>
        <textarea id="tm-why" rows="4" placeholder="What happened &amp; key lesson..."></textarea>
      </div>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px">
      <button onclick="closeModal('trade-modal')">Cancel</button>
      <button class="primary" onclick="saveTradeEdit()">Save Trade</button>
    </div>
  </div>
</div>

<!-- EDIT X ACCOUNT MODAL -->
<div id="acc-modal" class="modal-bg hidden" onclick="if(event.target===this)closeModal('acc-modal')">
  <div class="modal">
    <h3>Edit X Account</h3>
    <input type="hidden" id="am-id">
    <div class="form-row">
      <div class="field"><label>Handle</label><input id="am-handle"></div>
      <div class="field"><label>Display Name</label><input id="am-name"></div>
    </div>
    <div class="form-row">
      <div class="field"><label>Category</label>
        <select id="am-cat">
          <option value="Market">Market</option>
          <option value="Technical Setups">Technical Setups</option>
          <option value="Macro Analysis">Macro Analysis</option>
        </select>
      </div>
      <div class="field"><label>Role</label>
        <select id="am-role"><option value="full">Full Signal</option><option value="confirmation">Confirmation</option></select>
      </div>
      <div class="field"><label>Feed Type</label>
        <select id="am-feed"><option value="public">Public X</option><option value="protected">Protected</option></select>
      </div>
    </div>
    <div class="form-row">
      <div class="field"><label>Specialties</label><input id="am-spec"></div>
    </div>
    <div class="form-row">
      <div class="field"><label>Feed / Privacy Notes</label><input id="am-fnotes"></div>
    </div>
    <div class="form-row">
      <div class="field"><label>Trading Notes</label><textarea id="am-notes" rows="3"></textarea></div>
    </div>
    <label class="chk-row"><input type="checkbox" id="am-active"> Active in Grok Scans</label>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px">
      <button onclick="closeModal('acc-modal')">Cancel</button>
      <button class="primary" onclick="saveAccountEdit()">Save Account</button>
    </div>
  </div>
</div>

<div id="toast" class="toast hidden"></div>

<script>
let STATE = null;
let ACCOUNT_SORT = 'rank';

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}
function fmtUsd(v, signed=false) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '--';
  const n = Number(v);
  const abs = Math.abs(n).toLocaleString(undefined, {minimumFractionDigits:2, maximumFractionDigits:2});
  if (signed) return (n > 0 ? '+$' : n < 0 ? '-$' : '$') + abs;
  return (n < 0 ? '-$' : '$') + abs;
}
function pnlCls(v) {
  const n = Number(v || 0);
  return n > 0 ? 'pos' : n < 0 ? 'neg' : 'muted';
}
function shortEt(s) {
  const str = String(s || '');
  return /^\d{4}-\d{2}-\d{2}\s/.test(str) ? str.slice(5) : str;
}
function hlTradeUrl(coin) {
  const clean = String(coin || '').trim();
  if (!clean) return '';
  return 'https://app.hyperliquid.xyz/trade/' + clean.split(':').map(encodeURIComponent).join(':');
}
function hlCoinLink(coin) {
  const url = hlTradeUrl(coin);
  if (!url) return `<strong>${esc(coin)}</strong>`;
  return `<a class="coin-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="Open ${esc(coin)} on Hyperliquid"><strong>${esc(coin)}</strong><span class="coin-ext">↗</span></a>`;
}
function fmtLev(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return '--';
  return (Number.isInteger(n) ? String(n) : String(Number(n.toFixed(2)))) + 'x';
}
function catBadge(c) {
  if (c === 'Market') return '<span class="pill blue">Market</span>';
  if (c === 'Technical Setups') return '<span class="pill purple">Technical Setups</span>';
  if (c === 'Macro Analysis') return '<span class="pill amber">Macro Analysis</span>';
  return c ? `<span class="pill">${esc(c)}</span>` : '<span class="muted">--</span>';
}
function tierBadge(t) {
  if (t === 'favorite') return '<span class="pill green">Favorite</span>';
  if (t === 'short_candidate') return '<span class="pill red">Short Cand</span>';
  if (t === 'neutral') return '<span class="pill">Neutral</span>';
  return '<span class="muted">--</span>';
}
function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(window._toastT);
  window._toastT = setTimeout(() => el.classList.add('hidden'), 2800);
}
async function api(path, opts={}) {
  const r = await fetch('/ui/api' + path, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      'X-PerpDesk-UI': '1',
      ...(opts.headers || {}),
    },
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.message || ('HTTP ' + r.status));
  return data;
}
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  ['journal','signals','accounts','tokens','rules'].forEach(t => {
    document.getElementById('tab-' + t).classList.toggle('hidden', t !== name);
  });
}
function closeModal(id) { document.getElementById(id).classList.add('hidden'); }

async function loadDashboard(refreshLive=true) {
  try {
    STATE = await api('/dashboard?live=' + (refreshLive ? '1' : '0'));
    renderAll();
  } catch (e) {
    toast('Error: ' + e.message);
  }
}

function renderAll() {
  if (!STATE) return;
  renderHeader();
  renderJournal();
  renderSignals();
  renderAccountsAndWallets();
  renderTokens();
  renderRules();
}

function renderHeader() {
  const lb = STATE.live_book;
  const rules = STATE.rules;
  document.getElementById('hdr-wallet').textContent = STATE.wallet.label || 'main-wallet';
  const st = document.getElementById('hdr-status');
  if (rules.manual_pause || (lb && lb.tilt && lb.tilt.halted)) {
    st.textContent = 'Paused'; st.className = 'pill red';
  } else if (lb && lb.tilt && lb.tilt.warning_active) {
    st.textContent = 'Tilt Caution'; st.className = 'pill amber';
  } else {
    st.textContent = 'Active'; st.className = 'pill green';
  }
  document.getElementById('hdr-acct').textContent = lb ? ('Acct: ' + fmtUsd(lb.whole_account_usd)) : 'Acct: --';
  document.getElementById('hdr-risk').textContent = lb
    ? `Open Risk: ${lb.total_open_risk_pct}% (${lb.open_positions_count}/${rules.max_open_positions})`
    : 'Open Risk: --';
}

function setAccountSort(mode) {
  ACCOUNT_SORT = mode;
  renderJournal();
}

function renderJournal() {
  const sb = STATE.scoreboard;
  const tot = sb.totals;
  const lb = STATE.live_book;
  const hip4Sub = (lb && lb.hip4_total_value_usd > 0) ? ` · HIP-4 ${fmtUsd(lb.hip4_total_value_usd)} excl.` : '';
  document.getElementById('kpi-strip').innerHTML = `
    <div class="kpi"><div class="lbl">Whole Account</div><div class="val">${lb ? fmtUsd(lb.whole_account_usd) : '--'}</div><div class="sub">${lb ? `USDC ${fmtUsd(lb.spot_usdc)} · HYPE ${esc(lb.spot_hype)}${hip4Sub}` : esc(STATE.live_error || 'Live offline')}</div></div>
    <div class="kpi"><div class="lbl">Closed Trades (v1)</div><div class="val">${esc(tot.closed_trades)}</div><div class="sub">${esc(tot.wins)}W / ${esc(tot.losses)}L (${esc(tot.win_rate_pct)}%)</div></div>
    <div class="kpi"><div class="lbl">Net P&amp;L (ex-Fund)</div><div class="val ${pnlCls(tot.net_ex_funding)}">${fmtUsd(tot.net_ex_funding, true)}</div><div class="sub">Funding: ${fmtUsd(tot.funding, true)}</div></div>
    <div class="kpi"><div class="lbl">Net P&amp;L (incl-Fund)</div><div class="val ${pnlCls(tot.net_incl_funding)}">${fmtUsd(tot.net_incl_funding, true)}</div><div class="sub">Best: ${esc(tot.biggest_win || '--')}</div></div>
    <div class="kpi"><div class="lbl">Open Exposure</div><div class="val">${lb ? esc(lb.open_positions_count) + ' pos' : '--'}</div><div class="sub">${lb ? `Risk ${fmtUsd(lb.total_open_risk_usd)} (${esc(lb.total_open_risk_pct)}%)` : '--'}</div></div>
  `;

  // Open positions (+ optional auto-hiding read-only HIP-4 Outcomes strip)
  const ob = document.getElementById('open-positions-box');
  const openMeta = document.getElementById('open-meta');
  const hip4List = (lb && lb.hip4_outcomes) || [];
  if (openMeta) {
    if (!lb) {
      openMeta.textContent = '';
    } else {
      const parts = [`${lb.open_positions.length} open`, `${lb.resting_entries.length} resting`];
      if (hip4List.length) parts.push(`${hip4List.length} HIP-4`);
      openMeta.textContent = parts.join(' · ');
    }
  }
  if (!lb) {
    ob.innerHTML = `<div class="muted">Live book unavailable: ${esc(STATE.live_error || 'offline')}</div>`;
  } else if (!lb.open_positions.length && !lb.resting_entries.length && !hip4List.length) {
    ob.innerHTML = '<div class="muted">No open perp positions or resting entry orders on Hyperliquid.</div>';
  } else {
    let html = '';
    if (lb.open_positions.length) {
      html += `<table><thead><tr><th>Coin</th><th>Side</th><th class="num">Lev</th><th class="num">Size</th><th class="num">Entry</th><th class="num">Mark</th><th class="num">uPnL</th><th class="num">Stop</th><th class="num">TP</th><th class="num">Risk $</th><th class="num">Fund/d</th></tr></thead><tbody>`;
      for (const p of lb.open_positions) {
        const levStr = fmtLev(p.hl_leverage_setting);
        const levParts = [];
        if (levStr !== '--') levParts.push(levStr + (p.hl_leverage_type ? ' ' + p.hl_leverage_type : ''));
        if (p.effective_leverage !== null && p.effective_leverage !== undefined && Number(p.effective_leverage) > 0) {
          levParts.push(fmtLev(p.effective_leverage) + ' eff');
        }
        const levTitle = levParts.join(' · ');
        html += `<tr>
          <td>${hlCoinLink(p.coin)}</td>
          <td><span class="pill ${p.side==='Long'?'green':'red'}">${esc(p.side)}</span></td>
          <td class="num">${levStr !== '--' ? `<span class="pill"${levTitle ? ` title="${esc(levTitle)}"` : ''}>${esc(levStr)}</span>` : '<span class="muted">--</span>'}</td>
          <td class="num">${esc(p.size)}</td>
          <td class="num">${esc(p.entry_px)}</td>
          <td class="num">${esc(p.mark_px)}</td>
          <td class="num ${pnlCls(p.unrealized_pnl)}">${fmtUsd(p.unrealized_pnl, true)}</td>
          <td class="num">${p.stop_px !== null && p.stop_px !== undefined ? esc(p.stop_px) : '<span class="neg">None</span>'}</td>
          <td class="num">${p.tp_px !== null && p.tp_px !== undefined ? esc(p.tp_px) : '--'}</td>
          <td class="num">${p.risk_to_stop_usd !== null ? fmtUsd(p.risk_to_stop_usd) : '--'}</td>
          <td class="num ${pnlCls(p.daily_funding_usd)}">${fmtUsd(p.daily_funding_usd, true)}</td>
        </tr>`;
      }
      html += '</tbody></table>';
    } else {
      html += '<div class="muted">No open perp positions on Hyperliquid.</div>';
    }
    if (lb.resting_entries.length) {
      const restCount = lb.resting_entries.length;
      const ordLbl = `${restCount} ${restCount === 1 ? 'order' : 'orders'}`;
      const totalRestNotional = lb.resting_entries.reduce((sum, r) => {
        const ntl = r.notional_usd !== null && r.notional_usd !== undefined
          ? Number(r.notional_usd)
          : (Number(r.size || 0) * Number(r.limit_px || 0));
        return sum + (Number.isFinite(ntl) ? ntl : 0);
      }, 0);
      html += `<div class="hip4-box">
        <div class="hip4-hdr">
          <span>Resting Perp Orders</span>
          <span class="pill blue">${esc(ordLbl)}</span>
          <span class="pill">${fmtUsd(totalRestNotional)} notional</span>
        </div>
        <table><thead><tr><th>Coin</th><th>Side</th><th>Type</th><th class="num">Size</th><th class="num">Limit</th><th class="num">Mark</th><th class="num">Dist</th><th class="num">Notional</th></tr></thead><tbody>`;
      for (const r of lb.resting_entries) {
        const ntl = r.notional_usd !== null && r.notional_usd !== undefined
          ? Number(r.notional_usd)
          : (Number(r.size || 0) * Number(r.limit_px || 0));
        const hasDist = r.dist_pct !== null && r.dist_pct !== undefined && !Number.isNaN(Number(r.dist_pct));
        const distVal = hasDist ? Number(r.dist_pct) : 0;
        const distStr = hasDist ? `${distVal > 0 ? '+' : ''}${distVal.toFixed(2)}%` : '--';
        html += `<tr>
          <td>${hlCoinLink(r.coin)}</td>
          <td><span class="pill ${r.side==='Long'?'green':'red'}">${esc(r.side)}</span></td>
          <td><span class="pill">${esc(r.order_type || 'Limit')}</span></td>
          <td class="num">${esc(r.size)}</td>
          <td class="num"><strong>${esc(r.limit_px)}</strong></td>
          <td class="num">${r.mark_px !== null && r.mark_px !== undefined ? esc(r.mark_px) : '--'}</td>
          <td class="num muted">${distStr}</td>
          <td class="num">${fmtUsd(ntl)}</td>
        </tr>`;
      }
      html += '</tbody></table></div>';
    }
    if (hip4List.length) {
      html += `<div class="hip4-box">
        <div class="hip4-hdr">
          <span>Open HIP-4 Outcomes</span>
          <span class="pill">Read-Only · Excl. from Perp 1R &amp; Journal</span>
        </div>
        <table><thead><tr><th>Market</th><th>Side</th><th class="num">Shares</th><th class="num">Avg Cost</th><th class="num">Mark</th><th class="num">Value</th><th class="num">uPnL</th><th>Resting Orders</th></tr></thead><tbody>`;
      for (const h of hip4List) {
        const ordersTxt = (h.resting_orders || []).length
          ? h.resting_orders.map(o => `${esc(o.side)} ${esc(o.size)} @ ${esc(o.limit_px)}`).join(' · ')
          : '<span class="muted">--</span>';
        html += `<tr>
          <td><strong>${esc(h.market)}</strong>${h.detail ? `<div class="sig-sub">${esc(h.detail)} · <span class="mono">${esc(h.coin)}</span></div>` : `<div class="sig-sub mono">${esc(h.coin)}</div>`}</td>
          <td><span class="pill purple">${esc(h.side_label)}</span></td>
          <td class="num">${esc(h.shares)}</td>
          <td class="num">${h.avg_cost_px !== null ? esc(h.avg_cost_px) : '--'}</td>
          <td class="num">${h.mark_px !== null ? esc(h.mark_px) : '--'}</td>
          <td class="num">${h.value_usd !== null ? fmtUsd(h.value_usd) : '--'}</td>
          <td class="num ${pnlCls(h.unrealized_pnl)}">${h.unrealized_pnl !== null ? fmtUsd(h.unrealized_pnl, true) : '--'}</td>
          <td style="font-size:12px">${ordersTxt}</td>
        </tr>`;
      }
      html += '</tbody></table></div>';
    }
    ob.innerHTML = html;
  }

  // X Account Scoreboard
  const accs = [...sb.accounts];
  if (ACCOUNT_SORT === 'pnl') accs.sort((a,b) => b.credited_pnl - a.credited_pnl || a.rank - b.rank);
  else accs.sort((a,b) => a.rank - b.rank);
  let aHtml = `<table><thead><tr><th>#</th><th>Handle</th><th>Name</th><th>Category</th><th class="num">Trades</th><th class="num">Win%</th><th class="num" title="Multi-credited trades are split equally across all credited accounts">Credited P&amp;L</th><th>Solo / Conf</th><th>Notes</th></tr></thead><tbody>`;
  for (const a of accs) {
    const soloConf = a.trades_credited
      ? `${a.solo_trades} (${fmtUsd(a.solo_pnl, true)}) / ${a.confluence_trades} (${fmtUsd(a.confluence_pnl, true)})`
      : '<span class="muted">--</span>';
    aHtml += `<tr style="${a.active?'':'opacity:0.45'}">
      <td class="num">${a.rank}</td>
      <td class="mono">${esc(a.handle)}</td>
      <td><strong>${esc(a.display_name)}</strong></td>
      <td>${catBadge(a.category)}</td>
      <td class="num">${a.trades_credited}</td>
      <td class="num">${a.trades_credited ? a.win_rate + '%' : '--'}</td>
      <td class="num ${pnlCls(a.credited_pnl)}"><strong>${fmtUsd(a.credited_pnl, true)}</strong></td>
      <td style="font-size:11px;white-space:nowrap">${soloConf}</td>
      <td class="muted" style="font-size:12px">${esc(a.notes)}</td>
    </tr>`;
  }
  for (const ex of (sb.other_credits || [])) {
    aHtml += `<tr>
      <td class="num">--</td>
      <td class="mono">${esc(ex.credit)}</td>
      <td><em>Other</em></td>
      <td>--</td>
      <td class="num">${ex.trades_credited}</td>
      <td class="num">${ex.win_rate}%</td>
      <td class="num ${pnlCls(ex.credited_pnl)}"><strong>${fmtUsd(ex.credited_pnl, true)}</strong></td>
      <td class="muted">--</td>
      <td class="muted">Self / Unassigned</td>
    </tr>`;
  }
  aHtml += '</tbody></table>';
  document.getElementById('account-scoreboard-box').innerHTML = aHtml;

  // Coin P&L
  const cb = document.getElementById('coin-pnl-box');
  if (!sb.pnl_by_coin.length) {
    cb.innerHTML = '<div class="muted">No closed trades logged under Perp Desk v1 yet.</div>';
  } else {
    cb.innerHTML = `<table><thead><tr><th>Coin</th><th>Tier</th><th class="num">Trades</th><th class="num">Win%</th><th class="num">Net incl. Fund</th></tr></thead><tbody>` +
      sb.pnl_by_coin.map(c => `<tr>
        <td><strong>${esc(c.coin)}</strong></td>
        <td>${tierBadge(c.tier)}</td>
        <td class="num">${c.trades}</td>
        <td class="num">${c.win_rate}%</td>
        <td class="num ${pnlCls(c.net_incl_funding)}"><strong>${fmtUsd(c.net_incl_funding, true)}</strong></td>
      </tr>`).join('') + '</tbody></table>';
  }

  // Execution tag P&L
  const tb = document.getElementById('tag-pnl-box');
  if (!sb.pnl_by_tag.length) {
    tb.innerHTML = '<div class="muted">Tag closed trades to see how execution impacts P&amp;L.</div>';
  } else {
    tb.innerHTML = `<table><thead><tr><th>Execution Tag</th><th class="num">Trades</th><th class="num">Net incl. Fund</th></tr></thead><tbody>` +
      sb.pnl_by_tag.map(g => `<tr>
        <td><strong>${esc(g.tag)}</strong></td>
        <td class="num">${g.trades}</td>
        <td class="num ${pnlCls(g.net_incl_funding)}"><strong>${fmtUsd(g.net_incl_funding, true)}</strong></td>
      </tr>`).join('') + '</tbody></table>';
  }

  // Closed trades table
  const trBox = document.getElementById('trades-table-box');
  if (!sb.trades.length) {
    trBox.innerHTML = '<div class="muted">Fresh start under Perp Desk v1 — closed trades on your configured Hyperliquid wallet from now onward will auto-sync here.</div>';
  } else {
    trBox.innerHTML = `<table class="trades-table"><thead><tr>
      <th>Trade</th><th>Window (ET)</th><th class="num">Entry / Exit</th>
      <th class="num">Net P&amp;L</th><th>Credit &amp; Tag</th><th>Why / Takeaway</th><th></th>
    </tr></thead><tbody>` + sb.trades.map((t, idx) => `<tr>
      <td class="tr-meta">
        <div><span class="muted" style="font-size:11px">#${sb.trades.length - idx}</span> <strong>${esc(t.coin)}</strong></div>
        <div style="margin-top:4px"><span class="pill ${t.direction==='Long'?'green':'red'}">${esc(t.direction)}</span>${t.averaged_into_loss ? ' <span class="pill amber" title="Multiple entries averaged into a losing trade">AvgDn</span>' : ''}</div>
      </td>
      <td class="tr-window" title="${esc(t.start_et)} → ${esc(t.end_et)} ET">
        <div>${esc(shortEt(t.start_et))} <span class="muted">· ${esc(t.hold_hours)}h</span></div>
        <div><span class="muted">→</span> ${esc(shortEt(t.end_et))}</div>
      </td>
      <td class="num tr-levels">
        <div>${esc(t.entry_avg)} <span class="muted">→</span> ${esc(t.exit_avg)}</div>
        <div class="sig-sub">Sz ${esc(t.max_size)}</div>
      </td>
      <td class="num tr-levels">
        <div><strong class="${pnlCls(t.net_incl_funding)}">${fmtUsd(t.net_incl_funding, true)}</strong></div>
        <div class="sig-sub">Ex-F ${fmtUsd(t.net_ex_funding, true)} · F <span class="${pnlCls(t.funding)}">${fmtUsd(t.funding, true)}</span></div>
      </td>
      <td>
        <div class="tr-credit"><strong>${esc(t.credit)}</strong></div>
        <div style="margin-top:4px">${t.execution_tag ? `<span class="pill">${esc(t.execution_tag)}</span>` : '<span class="muted">--</span>'}</div>
      </td>
      <td><div class="tr-notes">${esc(t.why_takeaway || '--')}</div></td>
      <td style="text-align:right;white-space:nowrap"><button class="sm" onclick="openTradeModal(${Number(t.id)})">Edit</button></td>
    </tr>`).join('') + '</tbody></table>';
  }
}

function signalTweetUrls(s) {
  const urls = [];
  const seen = new Set();
  const add = u => {
    const clean = String(u || '').trim();
    if (!/^https?:\/\//i.test(clean) || seen.has(clean)) return;
    seen.add(clean);
    urls.push(clean);
  };
  for (const u of (s.source_urls || [])) add(u);
  if (s.tweet_url) add(s.tweet_url);
  if (!urls.length) {
    const txt = `${s.thesis || ''} ${s.ta_summary || ''}`;
    const matches = txt.match(/https?:\/\/(?:www\.|mobile\.)?(?:x|twitter)\.com\/[A-Za-z0-9_]+\/status\/\d+/gi) || [];
    for (const m of matches) add(m);
  }
  return urls;
}

function renderSignalSources(s, knownHandles) {
  const list = s.sources || [];
  if (!list.length) return '<span class="muted">--</span>';
  const items = list.map(src => {
    const clean = String(src || '').trim().replace(/^@/, '');
    if (clean && knownHandles.has(clean.toLowerCase())) {
      return `<a href="https://x.com/${encodeURIComponent(clean)}" target="_blank" rel="noopener noreferrer" title="Open @${esc(clean)} on X">@${esc(clean)}</a>`;
    }
    return `<span>${esc(src)}</span>`;
  });
  return `<div class="sig-sources">${items.join('')}</div>`;
}

function renderSignalTweetLinks(s) {
  const urls = signalTweetUrls(s);
  if (!urls.length) return '<span class="muted">--</span>';
  if (urls.length === 1) {
    return `<a class="pill blue" href="${esc(urls[0])}" target="_blank" rel="noopener noreferrer" title="${esc(urls[0])}" style="white-space:nowrap">Tweet ↗</a>`;
  }
  const handles = urls.map(u => {
    const m = u.match(/(?:x|twitter)\.com\/([A-Za-z0-9_]+)\/status\//i);
    return m ? m[1] : null;
  });
  const distinctHandles = new Set(handles.filter(Boolean).map(h => h.toLowerCase()));
  const useHandles = handles.every(Boolean) && distinctHandles.size === urls.length;
  return `<div style="display:flex;flex-wrap:wrap;gap:4px">` + urls.map((u, i) => {
    const label = useHandles ? `@${handles[i]} ↗` : `Tweet ${i + 1} ↗`;
    return `<a class="pill blue" href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${esc(u)}" style="white-space:nowrap">${esc(label)}</a>`;
  }).join('') + `</div>`;
}

function renderSignalLevels(s) {
  const hasEntry = s.entry_px !== null && s.entry_px !== undefined;
  const hasStop = s.stop_px !== null && s.stop_px !== undefined;
  const hasTp = (s.tp1_px !== null && s.tp1_px !== undefined) || (s.tp2_px !== null && s.tp2_px !== undefined);
  if (!hasEntry && !hasStop && !hasTp) return '<span class="muted">--</span>';
  const line1 = hasEntry
    ? `<div><span class="muted">E</span> <strong>${esc(s.entry_px)}</strong>${s.add_px ? ` <span class="muted">· Add</span> ${esc(s.add_px)}` : ''}</div>`
    : '';
  const tpStr = hasTp ? `${esc(s.tp1_px ?? '--')}${s.tp2_px ? '/' + esc(s.tp2_px) : ''}` : '';
  const line2Parts = [];
  if (hasStop) line2Parts.push(`<span class="muted">SL</span> ${esc(s.stop_px)}`);
  if (tpStr) line2Parts.push(`<span class="muted">TP</span> ${tpStr}`);
  const line2 = line2Parts.length ? `<div>${line2Parts.join(' <span class="muted">·</span> ')}</div>` : '';
  return `<div class="sig-levels">${line1}${line2}</div>`;
}

function renderSignalNotes(s) {
  const ta = String(s.ta_summary || '').trim();
  const th = String(s.thesis || '').trim();
  if (ta && th && ta !== th) {
    return `<div class="sig-notes"><div>${esc(ta)}</div><div class="sig-sub"><strong>Lead:</strong> ${esc(th)}</div></div>`;
  }
  return `<div class="sig-notes">${esc(ta || th || '--')}</div>`;
}

function renderSignals() {
  const sBox = document.getElementById('signals-box');
  const knownHandles = new Set((STATE.x_accounts || []).map(a => String(a.handle || '').toLowerCase()).filter(Boolean));
  if (!STATE.signals.length) {
    sBox.innerHTML = '<div class="muted">No signals logged yet. When Grok evaluates ideas via Perp Desk MCP, they appear here.</div>';
  } else {
    sBox.innerHTML = `<table class="sig-table"><thead><tr><th>Time</th><th>Setup</th><th>Sources</th><th>Tweet</th><th>Levels</th><th>Status</th><th>TA / Thesis</th></tr></thead><tbody>` +
      STATE.signals.map(s => {
        const ts = String(s.created_at || '');
        const day = ts.slice(5, 10);
        const hm = ts.slice(11, 16);
        const liq = s.liquidity && s.liquidity.gate_status
          ? `<div style="margin-top:4px"><span class="pill ${s.liquidity.gate_status==='pass'?'green':s.liquidity.gate_status==='fail'?'red':'amber'}">Liq: ${esc(s.liquidity.gate_status)}</span></div>`
          : '';
        const styleBadge = s.entry_style === 'zone_limit'
          ? ' <span class="pill blue">Zone Limit</span>'
          : (s.entry_style === 'scaled_tranches' ? ' <span class="pill amber">Scaled</span>' : '');
        const confBadge = s.confluence ? ' <span class="pill green">Confluence</span>' : '';
        return `<tr>
        <td style="font-size:11px;white-space:nowrap" title="${esc(ts)}"><div>${esc(day)}</div><div class="muted">${esc(hm)} UTC</div></td>
        <td style="white-space:nowrap">
          <div style="display:flex;align-items:center;gap:5px"><strong>${esc(s.coin)}</strong><span class="pill ${s.side==='long'?'green':'red'}">${esc(s.side)}</span></div>
          <div style="margin-top:4px">${catBadge(s.category)}${styleBadge}${confBadge}</div>
        </td>
        <td>${renderSignalSources(s, knownHandles)}</td>
        <td>${renderSignalTweetLinks(s)}</td>
        <td>${renderSignalLevels(s)}</td>
        <td style="white-space:nowrap">
          <select style="padding:3px 5px;font-size:11px" onchange="setSignalStatus(${s.id}, this.value)">
            ${['surfaced','taken','passed','expired'].map(st => `<option value="${st}" ${s.status===st?'selected':''}>${st}</option>`).join('')}
          </select>
          ${liq}
        </td>
        <td>${renderSignalNotes(s)}</td>
      </tr>`;
      }).join('') + '</tbody></table>';
  }

  const wBox = document.getElementById('wallet-events-box');
  if (!STATE.wallet_events.length) {
    wBox.innerHTML = '<div class="muted">No tracked wallet deltas detected yet (first poll sets baseline).</div>';
  } else {
    wBox.innerHTML = `<table><thead><tr><th>Time</th><th>Wallet</th><th>Event</th><th>Coin</th><th>Side</th><th>Details</th></tr></thead><tbody>` +
      STATE.wallet_events.map(e => `<tr>
        <td style="font-size:11px;white-space:nowrap">${esc(e.created_at.replace('T',' ').slice(0,16))}</td>
        <td><strong>${esc(e.wallet_label)}</strong>${e.confirmed ? ' <span class="pill green">Confirmed</span>' : ' <span class="pill">Unconf</span>'}</td>
        <td><span class="pill blue">${esc(e.event_type)}</span></td>
        <td><strong>${esc(e.coin)}</strong></td>
        <td>${esc(e.side)}</td>
        <td class="mono" style="font-size:11px;overflow-wrap:anywhere">${esc(JSON.stringify(e.details))}</td>
      </tr>`).join('') + '</tbody></table>';
  }
}

function renderAccountsAndWallets() {
  const accs = STATE.x_accounts;
  let html = `<table><thead><tr><th>Rank</th><th>Move</th><th>Handle</th><th>Name</th><th>Category</th><th>Role</th><th>Feed</th><th>Active</th><th>Notes</th><th></th></tr></thead><tbody>`;
  accs.forEach((a, i) => {
    const role = a.signal_role || 'full';
    html += `<tr style="${a.active?'':'opacity:0.45'}">
      <td class="num"><strong>${a.rank}</strong></td>
      <td style="white-space:nowrap">
        <button class="sm" onclick="moveAccount(${i}, -1)" ${i===0?'disabled':''}>↑</button>
        <button class="sm" onclick="moveAccount(${i}, 1)" ${i===accs.length-1?'disabled':''}>↓</button>
      </td>
      <td class="mono">${esc(a.handle)}</td>
      <td><strong>${esc(a.display_name)}</strong></td>
      <td>
        <select style="padding:4px 6px;font-size:12px" onchange="quickUpdateAccount(${a.id}, {category:this.value})">
          ${STATE.categories.map(c => `<option value="${esc(c)}" ${a.category===c?'selected':''}>${esc(c)}</option>`).join('')}
        </select>
      </td>
      <td>
        <select style="padding:4px 6px;font-size:12px" onchange="quickUpdateAccount(${a.id}, {signal_role:this.value})">
          <option value="full" ${role==='full'?'selected':''}>Full Signal</option>
          <option value="confirmation" ${role==='confirmation'?'selected':''}>Confirmation</option>
        </select>
      </td>
      <td><span class="pill ${a.feed_type==='protected'?'amber':''}">${esc(a.feed_type)}</span></td>
      <td><input type="checkbox" ${a.active?'checked':''} onchange="quickUpdateAccount(${a.id}, {active:this.checked})"></td>
      <td style="font-size:12px;max-width:260px" class="muted">${esc(a.notes)}</td>
      <td style="white-space:nowrap">
        <button class="sm" onclick="openAccountModal(${Number(a.id)})">Edit</button>
        <button class="sm danger" onclick="deleteAccount(${Number(a.id)})">Del</button>
      </td>
    </tr>`;
  });
  html += '</tbody></table>';
  document.getElementById('x-accounts-box').innerHTML = html;

  // Wallets
  const ws = STATE.tracked_wallets;
  document.getElementById('wallets-box').innerHTML = `<table><thead><tr><th>Label</th><th>Address</th><th>Linked X</th><th>Kind</th><th>Status</th><th>Active</th><th></th></tr></thead><tbody>` +
    ws.map(w => `<tr style="${w.active?'':'opacity:0.45'}">
      <td><strong>${esc(w.label)}</strong><div class="muted" style="font-size:11px">${esc(w.notes)}</div></td>
      <td class="mono" style="font-size:11px">${esc(w.address)}</td>
      <td>${esc(w.linked_handle || '--')}</td>
      <td><span class="pill">${esc(w.wallet_kind)}</span></td>
      <td>${w.confirmed ? '<span class="pill green">Confirmed</span>' : '<span class="pill amber">Unconfirmed</span>'}</td>
      <td><input type="checkbox" ${w.active?'checked':''} onchange="toggleWallet(${w.id}, this.checked)"></td>
      <td><button class="sm danger" onclick="deleteWallet(${Number(w.id)})">Del</button></td>
    </tr>`).join('') + '</tbody></table>';
}

function renderTokens() {
  const buckets = {favorite: [], neutral: [], short_candidate: []};
  for (const t of STATE.token_tiers) {
    (buckets[t.tier] || buckets.neutral).push(t);
  }
  for (const [tier, list] of Object.entries(buckets)) {
    const el = document.getElementById('tier-' + tier);
    if (!list.length) {
      el.innerHTML = '<div class="muted" style="font-size:12px">No tokens in this tier.</div>';
      continue;
    }
    el.innerHTML = list.map(t => `<div class="token-card">
      <div>
        <div class="sym">${esc(t.coin)}</div>
        <div class="note">${esc(t.notes || '')}</div>
      </div>
      <div style="display:flex;gap:4px">
        ${tier!=='favorite' ? `<button class="sm" title="Move to Favorites" onclick="moveToken(${Number(t.id)}, 'favorite')">Fav</button>` : ''}
        ${tier!=='neutral' ? `<button class="sm" title="Move to Neutral" onclick="moveToken(${Number(t.id)}, 'neutral')">Neut</button>` : ''}
        ${tier!=='short_candidate' ? `<button class="sm" title="Move to Short Candidates" onclick="moveToken(${Number(t.id)}, 'short_candidate')">Short</button>` : ''}
        <button class="sm danger" onclick="deleteToken(${Number(t.id)})">×</button>
      </div>
    </div>`).join('');
  }
}

function renderRules() {
  const r = STATE.rules;
  const w = STATE.wallet || {label:'main-wallet', address:'', dexes:['','xyz','io']};
  const wh = STATE.webhooks || {};
  const fmtWh = (ok, last) => {
    if (!ok) return '<span class="pill amber">Not Configured (.env)</span>';
    if (!last) return '<span class="pill green">Connected</span> <span class="muted">awaiting first push</span>';
    if (last.skipped) return `<span class="pill green">Connected</span> <span class="muted">Last (${esc(last.at)}): skipped (${esc(last.reason)})</span>`;
    return last.sent
      ? `<span class="pill green">Connected</span> <span class="muted">Last (${esc(last.at)}): HTTP ${esc(last.status)}</span>`
      : `<span class="pill red">Push Failed</span> <span class="muted">${esc(last.at)}: ${esc(last.error || last.reason || '')}</span>`;
  };
  document.getElementById('rules-form').innerHTML = `
    <div class="rule-card">
      <h3>Hyperliquid Account (Read-Only)</h3>
      <div class="field"><label>Wallet Label</label><input id="w-label" value="${esc(w.label || '')}" placeholder="my-wallet"></div>
      <div class="field" style="margin-top:8px"><label>Wallet Address (0x...)</label><input id="w-addr" value="${esc(w.address || '')}" placeholder="0x..."></div>
      <div class="muted" style="font-size:11px;margin-top:8px">Read-only Hyperliquid Info API only. Perp Desk never stores private keys or places orders.</div>
      <button style="margin-top:10px" onclick="saveWalletSettings()">Save Wallet</button>
      <hr style="border:0;border-top:1px solid var(--border);margin:12px 0">
      <h3 style="margin-bottom:8px">Push Schedule to Grok (7 Days / Week)</h3>
      <div class="field"><label>Daily Signal Scan Times (ET, 24h comma-separated)</label><input id="r-scan-times" value="${esc(r.scan_times_et || '07:00, 11:00, 16:00, 20:00')}" placeholder="07:00, 11:00, 16:00, 20:00"></div>
      <div class="field" style="margin-top:8px"><label>Daily Journal Sync Time (ET)</label><input id="r-journal-time" value="${esc(r.journal_sync_time_et || '06:30')}" placeholder="06:30"></div>
      <div style="margin-top:8px;font-size:11.5px;line-height:1.8">
        <div><strong>Scan Push:</strong> ${fmtWh(wh.scan_configured, wh.last_scan)}</div>
        <div><strong>Journal Push:</strong> ${fmtWh(wh.journal_configured, wh.last_journal)}</div>
      </div>
      <div class="muted" style="font-size:11px;margin-top:4px">pi-server pushes signed webhooks to Grok automatically at these exact times (skipped when paused).</div>
      <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap">
        <button onclick="pushWebhookNow('scan')" ${wh.scan_configured?'':'disabled'}>Push Scan Now</button>
        <button onclick="pushWebhookNow('journal')" ${wh.journal_configured?'':'disabled'}>Push Journal Now</button>
      </div>
    </div>

    <div class="rule-card">
      <h3>Position Sizing (% of Account)</h3>
      <div class="field"><label>Standard Risk %</label><input type="number" step="0.25" id="r-std-risk" value="${esc(r.standard_risk_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>High-Conviction Risk %</label><input type="number" step="0.25" id="r-hi-risk" value="${esc(r.high_conviction_risk_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>Hard Max Risk %</label><input type="number" step="0.25" id="r-max-risk" value="${esc(r.max_risk_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>Optional Max Leverage Cap (0 = HL Max)</label><input type="number" step="1" min="0" id="r-pref-lev" value="${esc(r.preferred_max_leverage ?? 0)}"></div>
      <div class="muted" style="font-size:11px;margin-top:4px">Leave at 0 to allow up to Hyperliquid's max leverage per coin (sizing is driven by % risk &amp; stop distance, never forced to max lev).</div>
      <div class="field" style="margin-top:8px"><label>Max Open Positions</label><input type="number" step="1" id="r-max-pos" value="${esc(r.max_open_positions)}"></div>
      <div class="field" style="margin-top:8px"><label>Max Total Open Risk %</label><input type="number" step="0.5" id="r-max-open-risk" value="${esc(r.max_open_risk_pct)}"></div>
    </div>

    <div class="rule-card">
      <h3>Scaled Averaging (High-Conviction)</h3>
      <label class="chk-row"><input type="checkbox" id="r-scale-avg" ${r.allow_scaled_averaging?'checked':''}> Allow Starter + Add-Lower Tranches (within 1R)</label>
      <div class="field" style="margin-top:8px"><label>Starter Tranche %</label><input type="number" step="5" id="r-t1-pct" value="${esc(r.starter_tranche_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>Add-Lower Tranche %</label><input type="number" step="5" id="r-t2-pct" value="${esc(r.add_tranche_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>Min Stop Distance (× 1h ATR)</label><input type="number" step="0.1" id="r-min-atr" value="${esc(r.min_stop_atr_mult)}"></div>
    </div>

    <div class="rule-card">
      <h3>Targets &amp; Funding</h3>
      <label class="chk-row"><input type="checkbox" id="r-anchor-tp" ${r.anchor_tp_to_chart_levels?'checked':''}> Anchor TP1/TP2 to Chart Levels &amp; Book Walls</label>
      <div class="field" style="margin-top:8px"><label>TP1 Reference R</label><input type="number" step="0.25" id="r-tp1-r" value="${esc(r.tp1_r_reference)}"></div>
      <div class="field" style="margin-top:8px"><label>TP1 Scale-Out %</label><input type="number" step="5" id="r-tp1-pct" value="${esc(r.tp1_scale_out_pct)}"></div>
      <div class="field" style="margin-top:8px"><label>TP2 Reference R</label><input type="number" step="0.25" id="r-tp2-r" value="${esc(r.tp2_r_reference)}"></div>
      <div class="field" style="margin-top:8px"><label>Max 3d Funding Drag (% of Target)</label><input type="number" step="5" id="r-fund-cap" value="${esc(r.max_funding_profit_pct)}"></div>
    </div>

    <div class="rule-card">
      <h3>Liquidity Gate &amp; Tilt Notices</h3>
      <label class="chk-row"><input type="checkbox" id="r-liq-gate" ${r.liquidity_gate_enabled?'checked':''}> Liquidity &amp; Spread Gate ON</label>
      <div class="field" style="margin-top:6px"><label>Max Spread (bps)</label><input type="number" step="1" id="r-max-spread" value="${esc(r.max_spread_bps)}"></div>
      <div class="field" style="margin-top:6px"><label>Min ±1% Book Depth ($)</label><input type="number" step="5000" id="r-min-depth" value="${esc(r.min_depth_1pct_usd)}"></div>
      <label class="chk-row"><input type="checkbox" id="r-xyz-off" ${r.warn_offhours_xyz?'checked':''}> Warn on Off-Hours xyz: Equity Perps</label>
      <hr style="border:0;border-top:1px solid var(--border);margin:10px 0">
      <label class="chk-row"><input type="checkbox" id="r-tilt-warn" ${r.tilt_warning_enabled?'checked':''}> Show Tilt / Loss-Chasing Warning on Tickets</label>
      <label class="chk-row"><input type="checkbox" id="r-tilt-halt" ${r.tilt_hard_halt?'checked':''}> Hard-Halt Grok Scans on Tilt Trigger</label>
      <label class="chk-row"><input type="checkbox" id="r-pause" ${r.manual_pause?'checked':''}> Manual Pause All Grok Scans</label>
      <div class="form-row" style="margin-top:6px">
        <div class="field"><label>24h Losses Trigger</label><input type="number" id="r-tilt-n" value="${esc(r.tilt_stopouts_24h)}"></div>
        <div class="field"><label>24h Loss %</label><input type="number" step="0.5" id="r-tilt-pct" value="${esc(r.tilt_loss_24h_pct)}"></div>
        <div class="field"><label>Coin Cooldown (h)</label><input type="number" id="r-cd-h" value="${esc(r.same_coin_cooldown_hours)}"></div>
      </div>
    </div>
  `;
}

// --- Actions ---

async function syncNow() {
  const btn = document.getElementById('btn-sync');
  btn.disabled = true; btn.textContent = 'Syncing...';
  try {
    const res = await api('/journal/sync', {method:'POST'});
    toast(`Synced Hyperliquid (${res.newly_added_count} new closed trades)`);
    await loadDashboard(true);
  } catch (e) { toast('Sync error: ' + e.message); }
  finally { btn.disabled = false; btn.textContent = 'Sync HL Now'; }
}

async function pollWalletsNow() {
  try {
    const res = await api('/tracked-wallets/poll', {method:'POST'});
    toast(`Polled wallets (${res.new_events_count} new events)`);
    await loadDashboard(false);
  } catch (e) { toast('Poll error: ' + e.message); }
}

let LAST_CHART_DATA = null;
let ACTIVE_CHART_TF = '4h';
let SHOW_L2_WALLS = true;

function fmtPrice(p) {
  if (p === null || p === undefined || Number.isNaN(Number(p))) return '--';
  const n = Number(p);
  const a = Math.abs(n);
  if (a >= 1000) return n.toLocaleString(undefined, {minimumFractionDigits:1, maximumFractionDigits:1});
  if (a >= 10) return n.toLocaleString(undefined, {minimumFractionDigits:2, maximumFractionDigits:3});
  if (a >= 1) return n.toFixed(4);
  return n.toFixed(5);
}

function switchChartTf(tf) {
  ACTIVE_CHART_TF = tf;
  renderChartSvg();
}

function toggleL2Walls(checked) {
  SHOW_L2_WALLS = checked;
  renderChartSvg();
}

function renderChartSvg() {
  const container = document.getElementById('svg-chart-container');
  if (!container || !LAST_CHART_DATA) return;
  const d = LAST_CHART_DATA;
  const series = (d.chart_series && d.chart_series[ACTIVE_CHART_TF]) || [];
  const ta = (d.technicals && d.technicals[ACTIVE_CHART_TF]) || {};
  const l2 = d.liquidity_orderbook || {};
  if (!series.length) {
    container.innerHTML = '<div class="muted" style="padding:18px;text-align:center">No candle data available for ' + esc(ACTIVE_CHART_TF) + '.</div>';
    return;
  }

  document.querySelectorAll('.tf-btn').forEach(b => {
    b.classList.toggle('primary', b.dataset.tf === ACTIVE_CHART_TF);
  });

  const W = 960, H = 350;
  const padL = 12, padR = 92, padT = 18, padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  let lo = Infinity, hi = -Infinity;
  for (const c of series) {
    if (c.l < lo) lo = c.l;
    if (c.h > hi) hi = c.h;
    if (c.e20 && c.e20 < lo) lo = c.e20;
    if (c.e20 && c.e20 > hi) hi = c.e20;
    if (c.e50 && c.e50 < lo) lo = c.e50;
    if (c.e50 && c.e50 > hi) hi = c.e50;
  }
  const span0 = Math.max(hi - lo, hi * 0.005 || 1);
  // Include nearby swing levels within 15% of visible candle range
  const resLevels = (ta.resistance_above || []).filter(lv => lv <= hi + span0 * 0.25 && lv >= lo - span0 * 0.1);
  const supLevels = (ta.support_below || []).filter(lv => lv >= lo - span0 * 0.25 && lv <= hi + span0 * 0.1);
  for (const lv of [...resLevels, ...supLevels]) {
    if (lv < lo) lo = lv;
    if (lv > hi) hi = lv;
  }
  const margin = Math.max((hi - lo) * 0.07, hi * 0.002);
  lo -= margin; hi += margin;
  const yOf = px => padT + ((hi - px) / (hi - lo)) * plotH;
  const stepX = plotW / series.length;
  const xOf = i => padL + (i + 0.5) * stepX;

  let svg = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block" id="perp-svg">`;

  // Horizontal grid lines (5 ticks)
  for (let k = 0; k <= 4; k++) {
    const px = hi - ((hi - lo) * k) / 4;
    const y = yOf(px);
    svg += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#1c2538" stroke-width="1"/>`;
    svg += `<text x="${W - padR + 6}" y="${(y + 4).toFixed(1)}" fill="#6f82a3" font-size="11" font-family="ui-monospace,monospace">${esc(fmtPrice(px))}</text>`;
  }

  // Time axis labels (every ~12 candles)
  const labelEvery = Math.max(1, Math.floor(series.length / 6));
  for (let i = 0; i < series.length; i += labelEvery) {
    const dt = new Date(series[i].t);
    const lbl = ACTIVE_CHART_TF === '1d'
      ? dt.toLocaleDateString(undefined, {month:'short', day:'numeric'})
      : dt.toLocaleDateString(undefined, {month:'numeric', day:'numeric'}) + ' ' + String(dt.getHours()).padStart(2,'0') + ':00';
    svg += `<text x="${xOf(i).toFixed(1)}" y="${H - 7}" fill="#6f82a3" font-size="10.5" text-anchor="middle" font-family="ui-monospace,monospace">${esc(lbl)}</text>`;
  }

  // Swing Resistance & Support overlays
  for (const lv of resLevels) {
    const y = yOf(lv);
    svg += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#ef4444" stroke-opacity="0.7" stroke-width="1.2" stroke-dasharray="5,4"/>`;
    svg += `<rect x="${W - padR + 2}" y="${(y - 8).toFixed(1)}" width="86" height="16" rx="3" fill="rgba(239,68,68,0.22)" stroke="#991b1b"/>`;
    svg += `<text x="${W - padR + 6}" y="${(y + 3.5).toFixed(1)}" fill="#fca5a5" font-size="10.5" font-family="ui-monospace,monospace">R ${esc(fmtPrice(lv))}</text>`;
  }
  for (const lv of supLevels) {
    const y = yOf(lv);
    svg += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#22c55e" stroke-opacity="0.7" stroke-width="1.2" stroke-dasharray="5,4"/>`;
    svg += `<rect x="${W - padR + 2}" y="${(y - 8).toFixed(1)}" width="86" height="16" rx="3" fill="rgba(34,197,94,0.20)" stroke="#166534"/>`;
    svg += `<text x="${W - padR + 6}" y="${(y + 3.5).toFixed(1)}" fill="#86efac" font-size="10.5" font-family="ui-monospace,monospace">S ${esc(fmtPrice(lv))}</text>`;
  }

  // L2 Order Book Walls (only those within visible y-range)
  if (SHOW_L2_WALLS && l2.available) {
    const drawWalls = (walls, color, labelPrefix) => {
      for (const w of (walls || [])) {
        if (w.px < lo || w.px > hi) continue;
        const y = yOf(w.px);
        const kUsd = w.usd >= 1e6 ? (w.usd / 1e6).toFixed(1) + 'M' : Math.round(w.usd / 1e3) + 'k';
        svg += `<line x1="${W - padR - 140}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${color}" stroke-opacity="0.85" stroke-width="2" stroke-dasharray="2,2"/>`;
        svg += `<text x="${W - padR - 144}" y="${(y + 3.5).toFixed(1)}" fill="${color}" font-size="10" text-anchor="end" font-family="ui-monospace,monospace">${labelPrefix} $${kUsd} @ ${esc(fmtPrice(w.px))}</text>`;
      }
    };
    drawWalls(l2.top_ask_walls, '#f472b6', 'ASK');
    drawWalls(l2.top_bid_walls, '#2dd4bf', 'BID');
  }

  // EMA 50 & EMA 20 polylines
  const buildPath = key => {
    let pts = [];
    series.forEach((c, i) => {
      if (c[key] !== null && c[key] !== undefined) pts.push(`${xOf(i).toFixed(1)},${yOf(c[key]).toFixed(1)}`);
    });
    return pts.join(' ');
  };
  const p50 = buildPath('e50');
  const p20 = buildPath('e20');
  if (p50) svg += `<polyline fill="none" stroke="#f59e0b" stroke-width="1.5" stroke-opacity="0.9" points="${p50}"/>`;
  if (p20) svg += `<polyline fill="none" stroke="#38bdf8" stroke-width="1.6" stroke-opacity="0.95" points="${p20}"/>`;

  // Candlesticks + invisible hover hitbars
  const bodyW = Math.max(2, Math.min(stepX * 0.66, 10));
  series.forEach((c, i) => {
    const x = xOf(i);
    const up = c.c >= c.o;
    const col = up ? '#22c55e' : '#ef4444';
    const yH = yOf(c.h), yL = yOf(c.l), yO = yOf(c.o), yC = yOf(c.c);
    const top = Math.min(yO, yC);
    const bh = Math.max(Math.abs(yC - yO), 1.4);
    svg += `<line x1="${x.toFixed(1)}" y1="${yH.toFixed(1)}" x2="${x.toFixed(1)}" y2="${yL.toFixed(1)}" stroke="${col}" stroke-width="1.1"/>`;
    svg += `<rect x="${(x - bodyW/2).toFixed(1)}" y="${top.toFixed(1)}" width="${bodyW.toFixed(1)}" height="${bh.toFixed(1)}" fill="${col}" rx="0.8"/>`;
    svg += `<rect x="${(x - stepX/2).toFixed(1)}" y="${padT}" width="${stepX.toFixed(1)}" height="${plotH}" fill="transparent" onmouseenter="showCandleTip(${i})" onclick="showCandleTip(${i})"/>`;
  });

  // Current Mark Price pill
  const mark = d.market.mark_px;
  if (mark >= lo && mark <= hi) {
    const ym = yOf(mark);
    svg += `<line x1="${padL}" y1="${ym.toFixed(1)}" x2="${W - padR}" y2="${ym.toFixed(1)}" stroke="#38bdf8" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="3,3"/>`;
    svg += `<rect x="${W - padR + 2}" y="${(ym - 9).toFixed(1)}" width="86" height="18" rx="4" fill="#38bdf8"/>`;
    svg += `<text x="${W - padR + 6}" y="${(ym + 4).toFixed(1)}" fill="#04121e" font-size="11" font-weight="700" font-family="ui-monospace,monospace">${esc(fmtPrice(mark))}</text>`;
  }

  svg += '</svg>';
  container.innerHTML = svg;
  showCandleTip(series.length - 1);
}

function showCandleTip(idx) {
  const el = document.getElementById('chart-hover-tip');
  if (!el || !LAST_CHART_DATA) return;
  const series = (LAST_CHART_DATA.chart_series && LAST_CHART_DATA.chart_series[ACTIVE_CHART_TF]) || [];
  const c = series[idx];
  if (!c) return;
  const dt = new Date(c.t).toLocaleString(undefined, {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'});
  const cls = c.c >= c.o ? 'pos' : 'neg';
  el.innerHTML = `<span class="muted">${esc(dt)}</span> · O <strong>${fmtPrice(c.o)}</strong> H <strong>${fmtPrice(c.h)}</strong> L <strong>${fmtPrice(c.l)}</strong> C <strong class="${cls}">${fmtPrice(c.c)}</strong>` +
    (c.e20 ? ` · <span style="color:#38bdf8">EMA20 ${fmtPrice(c.e20)}</span>` : '') +
    (c.e50 ? ` · <span style="color:#f59e0b">EMA50 ${fmtPrice(c.e50)}</span>` : '');
}

async function runLiveChartScan() {
  const coin = document.getElementById('scan-coin').value.trim();
  const side = document.getElementById('scan-side').value;
  if (!coin) return;
  const out = document.getElementById('live-chart-result');
  out.classList.remove('hidden');
  out.innerHTML = '<div class="muted">Fetching live Hyperliquid candles, L2 order book, OI &amp; funding...</div>';
  try {
    const q = '/chart?candles=1&coin=' + encodeURIComponent(coin) + (side ? '&side=' + side : '');
    const d = await api(q);
    LAST_CHART_DATA = d;
    const l2 = d.liquidity_orderbook;
    const t4 = d.technicals['4h'];
    const t1d = d.technicals['1d'];
    const t1h = d.technicals['1h'];
    const cr = d.oi_and_crowding;
    const effLev = d.market.effective_max_leverage ?? d.market.max_leverage;
    const hlLev = d.market.max_leverage;
    const levText = effLev < hlLev
      ? `Custom Lev Cap ${effLev}x (HL ${hlLev}x)`
      : `HL Max ${hlLev}x (1R Risk-Sized)`;
    out.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px">
        <strong style="font-size:16px">${esc(d.coin)}</strong>
        <span class="pill blue">Mark ${esc(d.market.mark_px)}</span>
        <span class="pill" title="Sizing uses % risk & stop distance, capped by min(HL max leverage, your Preferred Max Leverage rule)">${esc(levText)}</span>
        ${tierBadge(d.token_tier)}
        <span class="pill ${l2.gate_status==='pass'?'green':l2.gate_status==='fail'?'red':'amber'}">Liq Gate: ${esc(l2.gate_status)} (${esc(l2.gate_note)})</span>
        <span class="pill">BTC 4H: ${esc(d.btc_regime.trend_4h)} (${esc(d.btc_regime.close)})</span>
      </div>

      <div class="svg-chart-wrap">
        <div class="chart-toolbar">
          <div style="display:flex;gap:6px;align-items:center">
            <button class="sm tf-btn" data-tf="1h" onclick="switchChartTf('1h')">1H</button>
            <button class="sm tf-btn primary" data-tf="4h" onclick="switchChartTf('4h')">4H</button>
            <button class="sm tf-btn" data-tf="1d" onclick="switchChartTf('1d')">1D</button>
            <label style="display:inline-flex;align-items:center;gap:4px;margin-left:6px;color:var(--muted);cursor:pointer">
              <input type="checkbox" ${SHOW_L2_WALLS?'checked':''} onchange="toggleL2Walls(this.checked)"> L2 Walls
            </label>
          </div>
          <div class="chart-legend">
            <span><span class="dot" style="background:#38bdf8"></span>EMA 20</span>
            <span><span class="dot" style="background:#f59e0b"></span>EMA 50</span>
            <span><span class="dot" style="background:#ef4444"></span>Swing Res</span>
            <span><span class="dot" style="background:#22c55e"></span>Swing Sup</span>
            <span><span class="dot" style="background:#f472b6"></span>Ask Wall</span>
            <span><span class="dot" style="background:#2dd4bf"></span>Bid Wall</span>
          </div>
        </div>
        <div id="chart-hover-tip" class="mono" style="font-size:11.5px;margin-bottom:4px"></div>
        <div id="svg-chart-container"></div>
      </div>

      <div class="grid-3">
        <div>
          <strong>Structure (1D / 4H / 1H)</strong><br>
          1D: ${esc(t1d.trend)} · RSI ${esc(t1d.rsi14 ?? '--')} · EMA20 ${esc(t1d.ema20 ?? '--')}<br>
          4H: ${esc(t4.trend)} · RSI ${esc(t4.rsi14 ?? '--')} · EMA20 ${esc(t4.ema20 ?? '--')} (${esc(t4.dist_from_ema20_atrs ?? '--')} ATR)<br>
          1H: ${esc(t1h.trend)} · ATR ${esc(t1h.atr14 ?? '--')} (${esc(t1h.atr_pct ?? '--')}%)<br>
          4H Res: ${esc((t4.resistance_above||[]).join(', ') || '--')}<br>
          4H Sup: ${esc((t4.support_below||[]).join(', ') || '--')}
        </div>
        <div>
          <strong>L2 Order Book</strong><br>
          Spread: <strong>${esc(l2.spread_bps)} bps</strong> (Slip Buy ${esc(l2.est_buy_slippage_bps)} / Sell ${esc(l2.est_sell_slippage_bps)} bps)<br>
          ±1% Depth: Bid ${fmtUsd(l2.bid_depth_1pct_usd)} · Ask ${fmtUsd(l2.ask_depth_1pct_usd)} (${esc(l2.bid_ask_imbalance_1pct)}x)<br>
          Bid Walls: ${esc((l2.top_bid_walls||[]).map(w=>`${w.px} ($${Math.round(w.usd/1000)}k)`).join(', ') || '--')}<br>
          Ask Walls: ${esc((l2.top_ask_walls||[]).map(w=>`${w.px} ($${Math.round(w.usd/1000)}k)`).join(', ') || '--')}
        </div>
        <div>
          <strong>OI &amp; Funding Crowding</strong><br>
          OI: ${fmtUsd(cr.oi_usd)} (4h: ${esc(cr.oi_change_4h_pct ?? '--')}% · 24h: ${esc(cr.oi_change_24h_pct ?? '--')}%)<br>
          HL Funding: <strong>${esc(cr.hl_funding_annual_pct)}%/yr</strong><br>
          Cross-Venue: ${esc(JSON.stringify(cr.cross_venue_funding_annual_pct))}<br>
          Signal: <span class="pill">${esc(cr.crowding_signal)}</span>
        </div>
      </div>
      ${d.warnings.length ? `<div style="margin-top:8px;color:var(--amber)"><strong>Warnings:</strong> ${esc(d.warnings.join(' | '))}</div>` : ''}
    `;
    renderChartSvg();
  } catch (e) {
    out.innerHTML = `<div class="neg">Error: ${esc(e.message)}</div>`;
  }
}

async function moveAccount(idx, delta) {
  const arr = [...STATE.x_accounts];
  const j = idx + delta;
  if (j < 0 || j >= arr.length) return;
  [arr[idx], arr[j]] = [arr[j], arr[idx]];
  try {
    await api('/accounts/reorder', {method:'POST', body:JSON.stringify({ordered_ids: arr.map(a=>a.id)})});
    toast('Reordered X accounts');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function quickUpdateAccount(id, patch) {
  const cur = STATE.x_accounts.find(a => a.id === id);
  if (!cur) return;
  try {
    await api('/accounts/' + id, {method:'PUT', body:JSON.stringify({...cur, ...patch})});
    toast('Updated ' + cur.display_name);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

function openAccountModal(id) {
  const a = STATE.x_accounts.find(x => x.id === id);
  if (!a) return;
  document.getElementById('am-id').value = a.id;
  document.getElementById('am-handle').value = a.handle;
  document.getElementById('am-name').value = a.display_name;
  document.getElementById('am-cat').value = a.category;
  document.getElementById('am-role').value = a.signal_role || 'full';
  document.getElementById('am-feed').value = a.feed_type;
  document.getElementById('am-spec').value = a.specialties || '';
  document.getElementById('am-fnotes').value = a.feed_notes || '';
  document.getElementById('am-notes').value = a.notes || '';
  document.getElementById('am-active').checked = !!a.active;
  document.getElementById('acc-modal').classList.remove('hidden');
}

async function saveAccountEdit() {
  const id = Number(document.getElementById('am-id').value);
  const body = {
    handle: document.getElementById('am-handle').value.trim(),
    display_name: document.getElementById('am-name').value.trim(),
    category: document.getElementById('am-cat').value,
    signal_role: document.getElementById('am-role').value,
    feed_type: document.getElementById('am-feed').value,
    specialties: document.getElementById('am-spec').value.trim(),
    feed_notes: document.getElementById('am-fnotes').value.trim(),
    notes: document.getElementById('am-notes').value.trim(),
    active: document.getElementById('am-active').checked,
  };
  try {
    await api('/accounts/' + id, {method:'PUT', body:JSON.stringify(body)});
    closeModal('acc-modal');
    toast('Saved X account');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function addXAccount() {
  const body = {
    handle: document.getElementById('new-x-handle').value.trim(),
    display_name: document.getElementById('new-x-name').value.trim(),
    category: document.getElementById('new-x-cat').value,
    signal_role: document.getElementById('new-x-role').value,
    feed_type: document.getElementById('new-x-feed').value,
    notes: document.getElementById('new-x-notes').value.trim(),
  };
  if (!body.handle) return toast('Handle is required');
  try {
    await api('/accounts', {method:'POST', body:JSON.stringify(body)});
    document.getElementById('new-x-handle').value = '';
    document.getElementById('new-x-name').value = '';
    document.getElementById('new-x-notes').value = '';
    toast('Added @' + body.handle);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function deleteAccount(id) {
  const a = STATE.x_accounts.find(x => x.id === id);
  const label = a ? '@' + a.handle : ('#' + id);
  if (!confirm('Delete ' + label + '?')) return;
  try {
    await api('/accounts/' + id, {method:'DELETE'});
    toast('Deleted ' + label);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function addWallet() {
  const body = {
    label: document.getElementById('new-w-label').value.trim(),
    address: document.getElementById('new-w-addr').value.trim(),
    linked_handle: document.getElementById('new-w-handle').value.trim(),
    wallet_kind: document.getElementById('new-w-kind').value,
    confirmed: document.getElementById('new-w-conf').value === '1',
  };
  try {
    await api('/tracked-wallets', {method:'POST', body:JSON.stringify(body)});
    document.getElementById('new-w-label').value = '';
    document.getElementById('new-w-addr').value = '';
    document.getElementById('new-w-handle').value = '';
    toast('Added wallet');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function toggleWallet(id, active) {
  const w = STATE.tracked_wallets.find(x => x.id === id);
  if (!w) return;
  try {
    await api('/tracked-wallets/' + id, {method:'PUT', body:JSON.stringify({...w, active})});
    toast('Updated wallet');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function deleteWallet(id) {
  const w = STATE.tracked_wallets.find(x => x.id === id);
  const label = w ? w.label : ('#' + id);
  if (!confirm('Delete wallet ' + label + '?')) return;
  try {
    await api('/tracked-wallets/' + id, {method:'DELETE'});
    toast('Deleted wallet');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function addToken() {
  const body = {
    coin: document.getElementById('new-tok-coin').value.trim(),
    tier: document.getElementById('new-tok-tier').value,
    notes: document.getElementById('new-tok-notes').value.trim(),
  };
  if (!body.coin) return toast('Enter a coin ticker');
  try {
    await api('/tokens', {method:'POST', body:JSON.stringify(body)});
    document.getElementById('new-tok-coin').value = '';
    document.getElementById('new-tok-notes').value = '';
    toast('Saved ' + body.coin);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function moveToken(id, tier) {
  const t = STATE.token_tiers.find(x => x.id === id);
  if (!t) return;
  try {
    await api('/tokens/' + id, {method:'PUT', body:JSON.stringify({coin: t.coin, tier, notes: t.notes || ''})});
    toast(`Moved ${t.coin} → ${tier}`);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function deleteToken(id) {
  try {
    await api('/tokens/' + id, {method:'DELETE'});
    toast('Removed token');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function setSignalStatus(id, status) {
  try {
    await api('/signals/' + id, {method:'PATCH', body:JSON.stringify({status})});
    toast('Signal #' + id + ' → ' + status);
  } catch (e) { toast('Error: ' + e.message); }
}

function openTradeModal(id) {
  const t = STATE.scoreboard.trades.find(x => x.id === id);
  if (!t) return;
  document.getElementById('tm-id').value = t.id;
  document.getElementById('tm-title').textContent = `${t.coin} ${t.direction} (${fmtUsd(t.net_incl_funding, true)})`;
  document.getElementById('tm-credit').value = t.credit || '';
  document.getElementById('tm-cat').value = t.category || '';
  document.getElementById('tm-why').value = t.why_takeaway || '';
  document.getElementById('tm-tag').innerHTML = STATE.execution_tags.map(tg =>
    `<option value="${esc(tg)}" ${t.execution_tag===tg?'selected':''}>${esc(tg || '(None)')}</option>`
  ).join('');
  document.getElementById('credit-datalist').innerHTML =
    STATE.x_accounts.map(a => `<option value="${esc(a.handle)}">${esc(a.display_name)}</option>`).join('') +
    '<option value="Self">Self</option><option value="Unassigned">Unassigned</option>';
  document.getElementById('trade-modal').classList.remove('hidden');
}

async function saveTradeEdit() {
  const id = Number(document.getElementById('tm-id').value);
  const body = {
    credit: document.getElementById('tm-credit').value.trim() || 'Unassigned',
    category: document.getElementById('tm-cat').value,
    execution_tag: document.getElementById('tm-tag').value,
    why_takeaway: document.getElementById('tm-why').value.trim(),
  };
  try {
    await api('/trades/' + id, {method:'PATCH', body:JSON.stringify(body)});
    closeModal('trade-modal');
    toast('Saved trade #' + id);
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function saveWalletSettings() {
  const body = {
    label: document.getElementById('w-label').value.trim() || 'main-wallet',
    address: document.getElementById('w-addr').value.trim(),
    dexes: (STATE.wallet && STATE.wallet.dexes) || ['', 'xyz', 'io'],
  };
  try {
    await api('/wallet', {method:'PUT', body:JSON.stringify(body)});
    toast('Saved Hyperliquid wallet');
    await loadDashboard(true);
  } catch (e) { toast('Error: ' + e.message); }
}

async function saveRules() {
  const body = {
    standard_risk_pct: Number(document.getElementById('r-std-risk').value),
    high_conviction_risk_pct: Number(document.getElementById('r-hi-risk').value),
    max_risk_pct: Number(document.getElementById('r-max-risk').value),
    preferred_max_leverage: Number(document.getElementById('r-pref-lev').value),
    max_open_positions: Number(document.getElementById('r-max-pos').value),
    max_open_risk_pct: Number(document.getElementById('r-max-open-risk').value),
    allow_scaled_averaging: document.getElementById('r-scale-avg').checked,
    starter_tranche_pct: Number(document.getElementById('r-t1-pct').value),
    add_tranche_pct: Number(document.getElementById('r-t2-pct').value),
    min_stop_atr_mult: Number(document.getElementById('r-min-atr').value),
    anchor_tp_to_chart_levels: document.getElementById('r-anchor-tp').checked,
    tp1_r_reference: Number(document.getElementById('r-tp1-r').value),
    tp1_scale_out_pct: Number(document.getElementById('r-tp1-pct').value),
    tp2_r_reference: Number(document.getElementById('r-tp2-r').value),
    max_funding_profit_pct: Number(document.getElementById('r-fund-cap').value),
    liquidity_gate_enabled: document.getElementById('r-liq-gate').checked,
    max_spread_bps: Number(document.getElementById('r-max-spread').value),
    min_depth_1pct_usd: Number(document.getElementById('r-min-depth').value),
    warn_offhours_xyz: document.getElementById('r-xyz-off').checked,
    tilt_warning_enabled: document.getElementById('r-tilt-warn').checked,
    tilt_hard_halt: document.getElementById('r-tilt-halt').checked,
    manual_pause: document.getElementById('r-pause').checked,
    tilt_stopouts_24h: Number(document.getElementById('r-tilt-n').value),
    tilt_loss_24h_pct: Number(document.getElementById('r-tilt-pct').value),
    same_coin_cooldown_hours: Number(document.getElementById('r-cd-h').value),
    scan_times_et: document.getElementById('r-scan-times').value.trim() || '07:00, 11:00, 16:00, 20:00',
    journal_sync_time_et: document.getElementById('r-journal-time').value.trim() || '06:30',
  };
  try {
    await api('/rules', {method:'PUT', body:JSON.stringify(body)});
    toast('Saved Rules & Risk settings');
    await loadDashboard(false);
  } catch (e) { toast('Error: ' + e.message); }
}

async function pushWebhookNow(kind) {
  const path = kind === 'scan' ? '/webhooks/trigger-scan' : '/webhooks/trigger-journal';
  try {
    toast('Pushing ' + kind + ' webhook to Grok...');
    const res = await api(path, {method:'POST', body:JSON.stringify({force:true})});
    if (res.sent) toast(`Pushed ${kind} to Grok (HTTP ${res.status})`);
    else toast(`Push ${kind}: ${res.error || res.reason || 'not sent'}`);
    await loadDashboard(false);
  } catch (e) { toast('Push error: ' + e.message); }
}

loadDashboard(true);
</script>
</body>
</html>
"""
