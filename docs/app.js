(function () {
  "use strict";
  const D = window.__DATA || {};
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (v) => (v == null ? "—" : (v < 0 ? "-$" : "$") + Math.abs(v).toFixed(2));
  const signed = (v) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "-" : "") + "$" + Math.abs(v).toFixed(2));
  const cents = (p) => (p == null ? "—" : Math.round(p * 100) + "¢");
  const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
  const rec = (r) => (r && r.n ? `${r.w}–${r.l}${r.p ? "–" + r.p : ""}` : "0–0");
  const roi = (r) => (r && r.roi != null ? (r.roi > 0 ? "+" : "") + r.roi + "%" : "—");
  const ptTime = (ts) => (ts ? new Date(ts * 1000).toLocaleString("en-US", { timeZone: "America/Los_Angeles", weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " PT" : "");
  const S = D.sides || {}, K = S.kalshi || {}, P = S.poly || {}, O = S.optimal || {};
  const sideTag = (s) => (s === "kalshi" ? '<span class="tag k">Kalshi side</span>' : s === "poly" ? '<span class="tag p">Polymarket side</span>' : s === "optimal" ? '<span class="tag o">Optimal (test)</span>' : '<span class="tag">' + esc(s) + "</span>");

  const pc = (v) => (v == null ? "—" : Math.round(v * 1000) / 10 + "%");
  function helperCard() {
    const H = D.cashoutHelper || {};
    const hw = H.heldWouldBe || {};
    const net = H.netVsHold;
    return `<div class="card"><div class="card-kicker">Cash-out helper (paper)</div><div class="card-title">Lock-profit signal vs holding</div>
      <p class="note">Same rule the Kalshi scanner helper shows: sell only when one leg has won, the combo is worth at least 1.5× cost, and the last leg has dropped 8¢ from its high to 60¢ or less. Otherwise hold. This does not change how the race sells — it reports how that signal has done vs riding it out.</p>
      <div class="kv"><div><span>Signals sold</span><b>${H.sold || 0}</b></div><div><span>Sold P&amp;L</span><b class="${cls(H.soldPnl)}">${signed(H.soldPnl)}</b></div><div><span>If held instead</span><b class="${cls(H.heldPnl)}">${signed(H.heldPnl)}</b></div></div>
      <div class="kv"><div><span>Hold would have</span><b>${(hw.win||0)}W–${(hw.loss||0)}L${hw.push ? "–" + hw.push + "P" : ""}${(hw.pending||0) ? " · " + hw.pending + " pending" : ""}</b></div><div><span>Net vs hold</span><b class="${cls(net)}">${signed(net)}</b></div><div><span>Rule</span><b>Lock only</b></div></div>
    </div>`;
  }
  function bankCard(key, s) {
    const b = s.bankroll || {}, u = b.units || {}, sp = s.scorecardPrior || [0, 0];
    return `<div class="card"><div class="card-kicker">${sideTag(key)}</div><div class="card-title">Bankroll now</div>
      <div class="kv"><div><span>Balance · peak</span><b>${money(b.equity)} · ${money(b.peak)}</b></div><div><span>Cash · reserve</span><b>${money(b.cash)} · ${money(b.reserve)}</b></div><div><span>Brake</span><b class="${b.brake ? "down" : "up"}">${b.brake ? "ON (½ stakes)" : "Off"}</b></div></div>
      <div class="kv"><div><span>Double-Double combo</span><b>${money(u.comboDouble)}</b></div><div><span>Other combo</span><b>${money(u.combo)}</b></div><div><span>Max ticket</span><b>${money(b.maxTicket)}</b></div></div>
      <p class="note">Max ticket ${money(b.maxTicket)}. Drawdown from peak ${b.drawdownPct || 0}%. Scanner scorecard edge: ${sp[1] ? (sp[0] > 0 ? "+" : "") + (sp[0] * 100).toFixed(1) + "¢ over " + sp[1] + " graded picks" : "no graded picks yet"}.</p></div>`;
  }
  const catLabel = (c) => ((D.rules || {}).comboCats || {})[c] || c || "";
  function typeTable(s) {
    const T = Object.entries(s.comboTypes || {});
    if (!T.length) return '<p class="note">Combo types: nothing settled yet.</p>';
    return `<div class="table-wrap"><table class="t"><tr><th>Combo type</th><th>W–L</th><th>Cash-outs</th><th>Staked</th><th>P&amp;L</th><th>ROI</th><th>Funding weight</th></tr>${T.map(([k, x]) => `<tr><td>${esc(x.label || catLabel(k))}</td><td>${x.w}–${x.l}</td><td>${x.cashouts}</td><td>${money(x.staked)}</td><td class="${cls(x.pnl)}">${signed(x.pnl)}</td><td>${x.roi > 0 ? "+" : ""}${x.roi}%</td><td><b class="${x.weight > 1 ? "up" : x.weight < 1 ? "down" : ""}">${Number(x.weight).toFixed(2)}×</b>${x.n < ((D.rules || {}).learnMinN || 10) ? ` <span class="muted">(${x.n}/${(D.rules || {}).learnMinN || 10})</span>` : ""}</td></tr>`).join("")}</table></div>`;
  }
  function statCard(cl, label, val, sub, vc) { return `<div class="stat ${cl}"><div class="lbl">${label}</div><div class="val ${vc || ""}">${val}</div><div class="sub">${sub}</div></div>`; }

  function chart(series) {
    const a = (series || []).filter((p) => p && (p.poly != null || p.polyTotal != null || p.optimal != null || p.optimalTotal != null)).map((p) => ({
      ts: p.ts, poly: p.polyTotal ?? p.poly,
      optimal: p.optimalTotal ?? p.optimal
    }));
    if (a.length < 2) return '<p class="note">The equity chart fills in after a couple of 30-minute ticks.</p>';
    const w = 1050, h = 240, L = 58, R = 16, T = 16, B = 28;
    const nums = a.flatMap((p) => [p.poly].concat(p.optimal != null ? [p.optimal] : []).filter((n) => n != null));
    let min = Math.min(...nums), max = Math.max(...nums);
    if (max - min < 2) { min -= 1; max += 1; }
    const span = max - min; min -= span * 0.08; max += span * 0.08;
    const t0 = a[0].ts, t1 = a[a.length - 1].ts;
    const x = (t) => L + ((t - t0) / Math.max(t1 - t0, 1)) * (w - L - R), y = (v) => T + (1 - (v - min) / (max - min)) * (h - T - B);
    const path = (k) => a.filter((p) => p[k] != null).map((p, i) => (i ? "L" : "M") + x(p.ts).toFixed(1) + " " + y(p[k]).toFixed(1)).join(" ");
    let grid = "";
    for (let i = 0; i <= 4; i++) { const v = min + (max - min) * (i / 4), yy = y(v); grid += `<line x1="${L}" x2="${w - R}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="#E9E3FB"/><text x="${L - 8}" y="${(yy + 4).toFixed(1)}" text-anchor="end" fill="#8B7FA8" font-size="11">${money(v)}</text>`; }
    const base = `<line x1="${L}" x2="${w - R}" y1="${y(100).toFixed(1)}" y2="${y(100).toFixed(1)}" stroke="#C4B5FD" stroke-dasharray="4 4"/>`;
    const optPath = a.some((p) => p.optimal != null) ? `<path d="${path("optimal")}" fill="none" stroke="#D97706" stroke-width="2.4"/>` : "";
    return `<svg class="chart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${grid}${base}<path d="${path("poly")}" fill="none" stroke="#2563EB" stroke-width="2.4"/>${optPath}</svg>
      <div class="legend"><span><i style="background:#2563EB"></i>Polymarket side ${money((P.portfolio || {}).total ?? P.equity)}</span><span><i style="background:#D97706"></i>Optimal (test) ${money((O.portfolio || {}).total ?? O.equity)}</span><span class="muted">Dashed line = $100 start. Totals = cash + open positions at the live Kalshi price.</span></div>`;
  }

  function splitTable(obj, title) {
    const rows = Object.entries(obj || {});
    if (!rows.length) return `<p class="note">${title}: nothing settled yet.</p>`;
    return `<div class="table-wrap"><table class="t"><tr><th>${title}</th><th>W–L</th><th>Staked</th><th>P&amp;L</th><th>ROI</th></tr>${rows.map(([k, r]) => `<tr><td>${esc(k)}</td><td>${rec(r)}</td><td>${money(r.staked)}</td><td class="${cls(r.pnl)}">${signed(r.pnl)}</td><td>${roi(r)}</td></tr>`).join("")}</table></div>`;
  }

  function sideCard(key, s) {
    const n = s.notes || {}, sk = n.skipped || {};
    const skipTxt = Object.keys(sk).length ? Object.entries(sk).map(([k, v]) => `${v} ${esc(k)}`).join(" · ") : "none";
    const mode = s.mode === "full" ? "Reading the full (decrypted) picks with cappers and Double grade" : s.mode === "public" ? "Public mode: plain slate only, no capper names or Double grade" : s.mode === "test-lane" ? "Test lane: Golden/Ranked Poly picks with a live Kalshi price, plus native Kalshi $1k+ picks. Best 3 two-leg, two-game combos at $2–$5. regine and falcon999 demoted here only." : "Feed error";
    return `<div class="card"><div class="card-kicker">${sideTag(key)}</div><div class="card-title">${esc(s.name)}</div>
      <div class="kv"><div><span>Balance (equity)</span><b class="${cls(s.change)}">${money(s.equity)}</b></div><div><span>W–L · ROI</span><b>${rec(s.all)} · ${roi(s.all)}</b></div><div><span>Cash · open</span><b>${money(s.cash)} · ${s.open}</b></div></div>
      <div class="kv"><div><span>Singles</span><b>${rec(s.singles)} · ${roi(s.singles)}</b></div><div><span>Combos</span><b>${rec(s.combos)} · ${roi(s.combos)}</b></div><div><span>P&amp;L</span><b class="${cls(s.all && s.all.pnl)}">${signed(s.all && s.all.pnl)}</b></div></div>
      <p class="note">${mode}. Scanner updated ${esc(s.feedUpdated || "—")}${s.feedError ? " · " + esc(s.feedError) : ""}.<br>
      Last tick: ${n.picksInFeed || 0} picks in the scanner, ${n.preGame || 0} pre-game, ${n.doubleInFeed || 0} Double-grade. Entered ${n.enteredNow || 0} new. Skipped: ${skipTxt}.<br>
      Combos: ${esc(n.combo || "—")} (${n.comboLegsEligible || 0} legs qualified, ${n.comboPairs || 0} new pairs).</p>
      <p class="note">Cash-outs: ${(s.cashouts || {}).n || 0} · ${signed((s.cashouts || {}).pnl || 0)}. Combo types placed this run: ${esc((n.typesNow || []).map(catLabel).join(", ") || "—")}.</p>
      <h3 class="muted" style="margin-top:12px">Combo types</h3>${typeTable(s)}
      <h3 class="muted" style="margin-top:12px">Combos by grade</h3>${splitTable(s.byDoubleCombos, "Combo grade")}</div>`;
  }

  const isLive = (t) => (t.legs || [t]).some((l) => !l.result && l.startTs && l.startTs * 1000 <= Date.now());
  function portfolio(key, s, list, title) {
    const pf = s.portfolio || {};
    const rows = list.filter((t) => t.side === key);
    const head = `<div class="kv"><div><span>Cash</span><b>${money(pf.cash)}</b></div><div><span>Positions value</span><b>${money(pf.positionsValue)}</b></div><div><span>Total</span><b class="${cls((pf.total || 0) - 100)}">${money(pf.total)}</b></div></div>
      <p class="muted">Cost of open positions ${money(pf.cost)} · pays ${money(pf.payoutIfAllWin)} if every one wins · marked at the live Kalshi bid (what you could sell for now) as of ${esc(D.updatedAt || "")}.</p>`;
    if (!rows.length) return `<div class="card"><div class="card-kicker">${sideTag(key)}</div><div class="card-title">${title || "Portfolio"}</div>${head}<p class="note">No open positions.</p></div>`;
    const sideBadge = (t) => t.kind === "combo" ? '<span class="tag combo">Combo · Yes</span>' : `<span class="tag ${String(t.yesNo).toLowerCase() === "no" ? "loss" : "win"}">${esc(t.yesNo || "")}</span>`;
    const body = rows.map((t) => {
      const poly = t.venue === "Polymarket" || t.markSrc === "Polymarket";
      const sub = t.kind === "combo" ? (t.legs || []).map((l) => `${l.result ? (l.result === "win" ? "✓" : l.result === "loss" ? "✗" : "•") : "○"} ${esc(l.label)} (${esc(String(l.yesNo || ""))}) @ ${cents(l.entry)}${!l.result && l.startTs && l.startTs * 1000 <= Date.now() ? ' <span class="tag loss">LIVE</span>' : ""}`).join("<br>") : esc(t.game);
      const caps = (t.cappers || []).length ? esc(t.cappers.slice(0, 2).join(", ")) + (t.cappers.length > 2 ? ` +${t.cappers.length - 2}` : "") : "";
      return `<tr><td>${t.double ? '<span class="tag dbl">🎯</span>' : ""}${t.comboCat ? `<span class="tag combo">${esc(catLabel(t.comboCat))}</span>` : ""}${poly ? '<span class="tag p">Polymarket-only</span>' : ""}<b>${esc(t.label)}</b><div class="legs">${sub}</div><div class="muted">${caps}${caps ? " · " : ""}starts ${ptTime(t.startTs)}</div></td>
        <td>${sideBadge(t)}</td><td>${t.contracts != null ? Number(t.contracts).toFixed(2) : "—"}</td><td>${cents(t.avgPx)}</td><td>${money(t.cost)}</td>
        <td>${money(t.value)}<div class="muted">${cents(t.mark)}${t.markSrc && t.markSrc !== "Kalshi" ? " · " + esc(t.markSrc) : ""}</div></td><td>${money(t.payout)}</td>
        <td class="${cls(t.gl)}"><b>${signed(t.gl)}</b><div>${t.glPct != null ? (t.glPct > 0 ? "+" : "") + t.glPct + "%" : ""}</div></td></tr>`;
    }).join("");
    const sum = rows.reduce((acc, t) => { acc.c += t.cost || 0; acc.v += t.value || 0; acc.p += t.payout || 0; return acc; }, { c: 0, v: 0, p: 0 });
    const gl = sum.v - sum.c;
    return `<div class="card"><div class="card-kicker">${sideTag(key)}</div><div class="card-title">${title || "Portfolio"} · ${rows.length} positions${rows.some(isLive) ? ` <span class="tag loss">${rows.filter(isLive).length} live</span>` : ""}</div>${head}
      <div class="table-wrap"><table class="t"><tr><th>Market</th><th>Side</th><th>Contracts</th><th>Avg price</th><th>Cost</th><th>Market value</th><th>Payout if win</th><th>Gain / loss</th></tr>${body}
      <tr><td><b>Total</b></td><td></td><td></td><td></td><td><b>${money(sum.c)}</b></td><td><b>${money(sum.v)}</b></td><td><b>${money(sum.p)}</b></td><td class="${cls(gl)}"><b>${signed(gl)}</b><div>${sum.c ? (gl > 0 ? "+" : "") + (gl / sum.c * 100).toFixed(1) + "%" : ""}</div></td></tr></table></div></div>`;
  }
  function archivePanel() {
    const A = D.archives || [];
    if (!A.length) return '<div class="card"><p class="note">No archived races.</p></div>';
    return A.map((ar) => {
      const op = (ar.trades || []).filter((t) => t.status === "open"), dn = (ar.trades || []).filter((t) => t.status === "settled");
      const sd = (k) => { const x = (ar.sides || {})[k] || {}; const ct = Object.entries(x.comboTypes || {});
        return `<div><span>${esc(x.name || k)}</span><b>${x.bets || 0} bets · ${rec(x.settled)} · ${signed((x.settled || {}).pnl)}</b><span>Equity at reset ${money(x.equityAtReset != null ? x.equityAtReset : x.cashAtReset)} · cash ${money(x.cashAtReset)} · ${x.open || 0} still open (${money(x.openCost)} cost, ${money(x.openValue)} now)${(x.cashouts || {}).n ? ` · ${x.cashouts.n} cash-outs ${signed(x.cashouts.pnl)}` : ""}</span>${ct.length ? `<span>${ct.map(([n, r]) => `${esc(n)} ${rec(r)} (${roi(r)})`).join(" · ")}</span>` : ""}</div>`; };
      return `<div class="card"><div class="card-kicker">Archived</div><div class="card-title">${esc(ar.name)}</div><p class="note">${esc(ar.startedAt)} → ${esc(ar.endedAt)}. Kept for the record and still settling, but none of this money carries into the new race.</p>
        <div class="kv" style="grid-template-columns:repeat(${Object.keys(ar.sides || {poly:1}).filter((k) => k !== "kalshi").length || 1},minmax(0,1fr))">${Object.keys(ar.sides || {poly:1}).filter((k) => k !== "kalshi").map(sd).join("")}</div>
        <h3 class="muted" style="margin-top:10px">Still open</h3>${tradeTable(op.filter((t) => t.side !== "kalshi"), false)}<h3 class="muted" style="margin-top:10px">Settled</h3>${tradeTable(dn.filter((t) => t.side !== "kalshi"), true)}</div>`;
    }).join("");
  }
  function tradeTable(list, settled) {
    if (!list.length) return `<p class="note">${settled ? "No settled trades yet. Results post once the games finish and the markets settle." : "No open trades right now. New pre-game picks are entered on the next 30-minute tick after the scanner publishes them."}</p>`;
    return `<div class="table-wrap"><table class="t"><tr><th>Side</th><th>Pick</th><th>Capper(s)</th><th>Entry</th><th>Stake</th><th>${settled ? "Result" : "Starts"}</th></tr>${list.map((t) => {
      const legs = t.kind === "combo" ? `<div class="legs">${(t.legs || []).map((l) => `${l.result ? (l.result === "win" ? "✓" : l.result === "loss" ? "✗" : "•") : "○"} ${esc(l.label)} @ ${cents(l.entry)}${l.double ? " 🎯" : ""} · ${esc(l.game)}`).join("<br>")}</div>` : `<div class="legs">${esc(t.game)}${t.yesNo ? " · BUY " + esc(String(t.yesNo).toUpperCase()) : ""}</div>`;
      const caps = (t.cappers || []).length ? esc(t.cappers.slice(0, 3).join(", ")) + (t.cappers.length > 3 ? ` +${t.cappers.length - 3}` : "") : (t.capperCount ? `${t.capperCount} capper(s)` : "—");
      const co = t.result === "cashout" ? `<div class="muted">Sold at ${cents(t.cashoutPx)} for ${money(t.proceeds)} · ${esc(t.cashoutReason || "")}${t.heldWouldBe ? ` · holding would have been a ${esc(t.heldWouldBe)} (${signed(t.heldPnl)})` : " · hindsight pending"}</div>` : "";
      const res = settled ? `<span class="tag ${t.result === "cashout" ? "push" : t.result}">${t.result === "cashout" ? "cashed out" : esc(t.result)}</span> <b class="${cls(t.pnl)}">${signed(t.pnl)}</b>${co}<div class="muted">${ptTime(t.settledAt)}</div>` : `<span class="muted">${ptTime(t.startTs)}</span>`;
      return `<tr><td>${sideTag(t.side)}</td><td>${t.kind === "combo" ? `<span class="tag combo">${esc(t.comboCat ? catLabel(t.comboCat) : "2-pick combo")}</span>` : ""}${t.double ? '<span class="tag dbl">🎯 Double-grade</span>' : ""}<b>${esc(t.label)}</b>${legs}</td><td>${caps}${t.usd ? `<div class="muted">$${Number(t.usd).toLocaleString()} backing</div>` : ""}</td><td>${cents(t.entry)}${t.scannerPx != null ? `<div class="muted">scanner ${cents(t.scannerPx)}</div>` : ""}</td><td>${money(t.cost)}</td><td>${res}</td></tr>`;
    }).join("")}</table></div>`;
  }

  function learnedCard(key, s) {
    const L = s.learned || [];
    const act = L.filter((x) => x.active), wait = L.filter((x) => !x.active);
    const name = (f) => esc(f.replace(/^capper:/, "Capper: ").replace(/^sport:/, "Sport: ").replace(/^band:/, "Price ").replace(/^double:yes/, "Double-grade").replace(/^double:no/, "Non-Double").replace(/^double:unknown/, "Ungraded"));
    const row = (x) => `<tr><td>${name(x.feature)}</td><td>${x.w}–${x.l}</td><td>${x.meanRoi > 0 ? "+" : ""}${Math.round(x.meanRoi * 100)}%</td><td><b class="${x.weight > 1 ? "up" : x.weight < 1 ? "down" : ""}">${x.weight.toFixed(2)}×</b></td></tr>`;
    return `<div class="card"><div class="card-kicker">${sideTag(key)}</div><div class="card-title">What it learned</div>
      <h3 class="muted">Combo types (funding shifts toward winners after ${(D.rules || {}).learnMinN || 10}+ settled combos of a type)</h3>${typeTable(s)}<h3 class="muted" style="margin-top:10px">Patterns</h3>
      <p class="note">Every settled single and every combo leg is graded by capper, sport, price band and Double vs non-Double. Once a group has ${(D.rules || {}).learnMinN || 10}+ graded results, its weight moves slowly (capped at 0.70×–1.30×) and tilts which picks go into the hourly combo.</p>
      ${act.length ? `<div class="table-wrap"><table class="t"><tr><th>Pattern</th><th>W–L</th><th>Avg return</th><th>Combo weight</th></tr>${act.map(row).join("")}</table></div>` : '<p class="note"><b>Still collecting:</b> no pattern has enough results yet, so combo picks use the scanner ranking (Double-grade first).</p>'}
      ${wait.length ? `<details style="margin-top:10px"><summary class="muted">Building samples (${wait.length})</summary><div class="table-wrap"><table class="t">${wait.slice(0, 25).map(row).join("")}</table></div></details>` : ""}</div>`;
  }

  const trades = D.trades || [];
  const open = trades.filter((t) => t.status === "open" && t.side !== "kalshi"), done = trades.filter((t) => t.status === "settled" && t.side !== "kalshi");
  const ptot = (P.portfolio || {}).total ?? P.equity ?? 0, ot = (O.portfolio || {}).total ?? O.equity ?? 0;
  const ranked = [{n:"Polymarket", v:ptot},{n:"Optimal", v:ot}].sort((a,b) => b.v - a.v);
  const lead = Math.abs(ranked[0].v - ranked[1].v) < 0.005 ? "Tied" : ranked[0].n;
  const gap = Math.abs(ranked[0].v - ranked[1].v);

  const recFull = (r) => {
    if (!r) return "—";
    const core = `${r.w || 0}–${r.l || 0}`;
    const pend = r.pending ? ` · ${r.pending} pending` : "";
    return r.n || r.w || r.l ? core + pend : "0–0";
  };
  const verdictTag = (v) => v && v !== "thin" && v !== "mixed" ? `<span class="verdict ${esc(v)}">${v === "working" ? "Working" : v === "not-working" ? "Not working" : esc(v)}</span>` : "";
  const spark = (days) => {
    const a = days || [];
    if (!a.length) return "";
    const vals = a.map((d) => Number(d && d.pnl != null ? d.pnl : 0));
    const max = Math.max(0.5, ...vals.map((n) => Math.abs(n)));
    return `<div class="spark" title="Last 7 days, oldest left">${a.map((d) => {
      const n = d && d.pnl != null ? d.pnl : 0;
      const h = Math.max(3, Math.round((Math.abs(n) / max) * 22));
      const c = n > 0.005 ? "up" : n < -0.005 ? "down" : "zero";
      const lab = (d && d.date ? d.date.slice(5) : "") + " " + recFull(d) + " " + signed(d && d.pnl);
      return `<i class="${c}" style="height:${h}px" title="${esc(lab)}"></i>`;
    }).join("")}</div>`;
  };
  const streakTxt = (st) => {
    if (!st || !st.n || !st.result) return "—";
    return (st.result === "W" || st.result === "win" ? "W" : "L") + st.n;
  };
  function laneCard(key, s, isLeader) {
    const cl = key === "kalshi" ? "k" : key === "poly" ? "p" : "o";
    const title = esc(key === "kalshi" ? "Kalshi side" : key === "poly" ? "Polymarket side" : ((s && s.name) || (key === "optimal" ? "Optimal (test lane)" : key)));
    const eq = (s.portfolio || {}).total ?? s.equity;
    const cash = (s.portfolio || {}).cash ?? s.cash;
    const fresh = !!s.fresh;
    const all = s.fresh || s.all || {};
    const today = s.today || {};
    const last7 = s.last7rec || {};
    const openN = fresh ? (s.freshOpen || 0) : (s.open || 0);
    const preOpen = Math.max(0, (s.open || 0) - openN);
    return `<article class="board-lane ${cl}${isLeader ? " leader" : ""}">
      <div class="board-name"><h2>${title}</h2>${isLeader ? '<span class="pill-leader">LEADER</span>' : (key === "optimal" ? '<span class="pill-test">TEST LANE</span>' : "")}</div>
      <div class="wl-big">${rec(all)}</div>
      <div class="wl-sub">${(all.n || 0)} settled · ${openN} open${fresh ? " · since Fri Dec 4, 8:15 AM PT" : ""}</div>
      <div class="board-grid">
        <div><span>Net P&amp;L</span><b class="${cls(all.pnl)}">${signed(all.pnl)}</b></div>
        <div><span>ROI</span><b class="${cls(all.roi)}">${roi(all)}</b></div>
        <div><span>Bankroll</span><b class="${cls((eq || 0) - 100)}">${money(eq)}</b></div>
        <div><span>Cash</span><b>${money(cash)}</b></div>
        ${fresh ? `<div><span>Opened before 8:15</span><b>${preOpen} open · not counted</b></div>
        <div><span>Bankroll</span><b>Not reset (paper race keeps running)</b></div>` : `<div><span>Today</span><b>${recFull(today)}${today.pnl != null ? ` <span class="${cls(today.pnl)}">${signed(today.pnl)}</span>` : ""}</b></div>
        <div><span>Last 7 days</span><b>${recFull(last7)} · ${streakTxt(s.streak)} streak</b>${spark(s.last7)}</div>`}
      </div>
    </article>`;
  }
  function officialCell(row, officialDollars) {
    if (!row) return `<b>—</b><span class="muted" style="text-transform:none;letter-spacing:0;font-weight:650">No official card yet</span>`;
    const raw = officialDollars ? row.pnl : (row.pnl1 != null ? row.pnl1 : row.pnl);
    const eq = officialDollars && row.pnl1 != null ? ` <span class="muted">(${signed(row.pnl1)} at $1)</span>` : "";
    return `<b>${recFull(row)}</b><span class="${cls(row.pnl1 != null ? row.pnl1 : raw)}" style="text-transform:none;letter-spacing:0;font-weight:800">${signed(raw)}${eq}</span>`;
  }
  function officialCard(key, side) {
    const off = (side && side.official) || {};
    const cl = key === "kalshi" ? "k" : "p";
    const note = key === "poly" ? "Official card is flat $100; $1 equivalent in parentheses on all-time." : "Official card is flat $1 at the first shown price.";
    const all = off.all || {};
    const allExtra = key === "poly" && all.pnl != null ? ` <span class="muted">(${signed(all.pnl1)} at $1)</span>` : "";
    const offName = key === "kalshi" ? "Retired Kalshi Scanner" : ((side && side.name) || key);
    return `<div class="off-card ${cl}"><h3>${esc(offName)}</h3>
      <div class="off-grid">
        <div><span>Today</span>${officialCell(off.today, key === "poly")}</div>
        <div><span>Yesterday</span>${officialCell(off.yesterday, key === "poly")}</div>
        <div><span>Week</span>${officialCell(off.week, key === "poly")}</div>
        <div><span>All official cards</span><b>${off.all ? recFull(off.all) : "—"}</b><span class="${cls(all.pnl1 != null ? all.pnl1 : all.pnl)}" style="text-transform:none;letter-spacing:0;font-weight:800">${off.all ? signed(key === "poly" ? all.pnl : all.pnl1 != null ? all.pnl1 : all.pnl) : "—"}${allExtra}</span></div>
      </div>
      <p class="note" style="margin:8px 0 0">${esc(off.pnlNote || note)} Updated ${esc(off.updatedAt || "—")}.</p>
    </div>`;
  }
  function recRow(r) {
    const v = r.verdict || "thin";
    return `<tr class="${v === "working" || v === "not-working" ? v : ""}"><td>${esc(r.label || "")}${verdictTag(v)}</td><td>${recFull(r)}</td><td class="${cls(r.pnl)}">${signed(r.pnl)}</td><td>${r.roi == null ? "—" : (r.roi > 0 ? "+" : "") + r.roi + "%"}</td></tr>`;
  }
  function recTable(title, rows) {
    const a = rows || [];
    if (!a.length) return `<p class="note">${esc(title)}: not enough tagged picks yet.</p>`;
    return `<h3 class="muted" style="margin-top:10px">${esc(title)}</h3><div class="table-wrap"><table class="t"><tr><th>${esc(title)}</th><th>W–L</th><th>P&amp;L ($1)</th><th>ROI</th></tr>${a.map(recRow).join("")}</table></div>`;
  }
  function capperCol(title, rows, kind) {
    const a = rows || [];
    if (!a.length) return `<p class="note">${esc(title)}: ${kind === "poly" ? "public Polymarket history does not include capper names. Whale-agreement is the stand-in." : kind === "precision" ? "the Precision ledger is public and stores no capper names; see lanes above." : "none yet."}</p>`;
    return recTable(title, a);
  }
  function workChips(rows, clsName) {
    const a = rows || [];
    if (!a.length) return `<p class="note">No ${clsName === "working" ? "working" : "not-working"} bucket has enough graded picks (8+) yet.</p>`;
    return `<div class="work-list">${a.map((r) => `<div class="work-chip ${clsName}"><b>${esc(r.label)}</b>${recFull(r)} · ${signed(r.pnl)} · ${r.roi == null ? "—" : (r.roi > 0 ? "+" : "") + r.roi + "%"}</div>`).join("")}</div>`;
  }
  function pubSide(key, s) {
    const all = (s && s.all) || {};
    return `<div class="pub-card">
      <div class="board-name"><h2 style="margin:0;font-size:16px;color:${key === "kalshi" ? "#5B21B6" : key === "precision" ? "#047857" : "#1D4ED8"}">${esc(key === "kalshi" ? "Retired Kalshi Scanner" : key === "precision" ? "Kalshi Scanner" : ((s && s.name) || key))}</h2>${verdictTag(all.verdict)}</div>
      <div class="wl-big" style="font-size:32px">${rec(all)}</div>
      <div class="wl-sub">All published unique contracts · ${signed(all.pnl)} · ${roi(all)} at flat $1 · ${(s.counts || {}).graded || 0} graded, ${(s.counts || {}).pending || 0} pending</div>
      <div class="board-grid" style="margin-bottom:8px">
        <div><span>Today</span><b>${recFull(s.today)}${s.today && s.today.pnl != null ? " · " + signed(s.today.pnl) : ""}</b></div>
        <div><span>Week</span><b>${recFull(s.week)} · ${signed(s.week && s.week.pnl)}</b></div>
      </div>
      ${spark((s && s.trend) || [])}
      <p class="note" style="margin:8px 0 0">${(s && s.streak && s.streak.n) ? ("Current published streak " + streakTxt(s.streak) + ".") : ""} Ledger last 7 days, oldest left.</p>
      <h3 class="muted">Working</h3>${workChips(s.working, "working")}
      <h3 class="muted">Not working</h3>${workChips(s.notWorking, "not-working")}
      ${recTable("Tab / list", s.byTab)}
      ${recTable("Sport", s.bySport)}
      ${recTable("Price band", s.byBand)}
      ${recTable("Single vs combo", s.byKind)}
      ${recTable("Whale agreement", s.byAgree)}
      ${capperCol("Top carriers", (s.cappers || {}).carriers, key)}
      ${capperCol("Worst drags", (s.cappers || {}).drags, key)}
    </div>`;
  }
  function helperStrip() {
    const H = D.cashoutHelper || {};
    const hw = H.heldWouldBe || {};
    const net = H.netVsHold;
    return `<div class="helper-strip"><div class="scoreboard-kicker">Cash-out helper (paper)</div>
      <div style="display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px"><div class="card-title" style="margin:0">Lock-profit signal vs holding</div><b class="${cls(net)}">${signed(net)} vs hold</b></div>
      <div class="board-grid">
        <div><span>Signals sold</span><b>${H.sold || 0}</b></div>
        <div><span>Sold P&amp;L</span><b class="${cls(H.soldPnl)}">${signed(H.soldPnl)}</b></div>
        <div><span>If held instead</span><b class="${cls(H.heldPnl)}">${signed(H.heldPnl)}</b></div>
        <div><span>Hold would have</span><b>${(hw.win||0)}W–${(hw.loss||0)}L${hw.pending ? " · " + hw.pending + " pending" : ""}</b></div>
      </div>
      <p class="note" style="margin:8px 0 0">Same rule as the Kalshi helper: sell only when one leg has won, the combo is worth at least 1.5× cost, and the last leg has dropped 8¢ from its high to 60¢ or less. Otherwise hold. Display only — the race still sells only on that lock rule.</p>
    </div>`;
  }
  function preciseBoard(Pub) {
    const rows = (Pub.roiBoard || []).filter((r) => r.name !== "Kalshi Scanner");
    if (!rows.length) return "";
    const col = { "Polymarket Scanner": "#2563EB", "Precision Scanner": "#10B981" };
    const url = { "Polymarket Scanner": "https://nfm0984-png.github.io/whale-scanner-kexg2auz/", "Precision Scanner": "https://nfm0984-png.github.io/precision-scanner/" };
    const showName = (n) => n === "Precision Scanner" ? "Kalshi Scanner" : (n || "").replace(" Scanner", "");
    const most = rows.some((r) => r.name === Pub.mostPrecise) ? Pub.mostPrecise : (rows.slice().sort((a, b) => (b.roi == null ? -Infinity : b.roi) - (a.roi == null ? -Infinity : a.roi))[0] || {}).name;
    const leadName = most === "Precision Scanner" ? "Kalshi Scanner" : most;
    return `<div class="precise-board"><div class="pb-head"><div><div class="pb-kicker">Which scanner is most precise?</div><div class="pb-title">${leadName ? esc(leadName) + " leads on ROI per pick" : "Not enough graded picks yet"}</div></div><div class="pb-unit">flat $1 · every published pick</div></div>
      <div class="pb-tiles">${rows.map((r) => { const href = url[r.name]; const tag = href ? "a" : "div"; const link = href ? ` href="${href}" target="_blank" rel="noopener"` : ""; return `<${tag} class="pb-tile${r.name === most ? " lead" : ""}"${link} style="--c:${col[r.name] || "#64748B"}">
        <div class="pb-name">${esc(showName(r.name))}${r.name === most ? " 🎯" : ""}</div>
        <div class="pb-roi ${r.roi == null ? "" : r.roi >= 0 ? "pos" : "neg"}">${r.roi == null ? "—" : (r.roi > 0 ? "+" : "") + r.roi + "%"}</div>
        <div class="pb-sub">${r.w || 0}–${r.l || 0} · ${r.graded || 0} graded · ${r.pnl == null ? "$0.00" : signed(r.pnl)}</div></${tag}>`; }).join("")}</div>
      <p class="pb-note">ROI per graded pick at a flat $1 is the fair comparison — Precision started Nov 30 2026, so its totals are small until it has 10+ graded picks.</p></div>`;
  }
  function allRecordsBoard() {
    const B = D.allRecords || {};
    const hiddenIds = new Set(["kalshi-retired", "race-kalshi"]);
    const hiddenNames = new Set(["Retired Kalshi Scanner", "Paper race · Kalshi side", "Retired Kalshi"]);
    const rows = (B.rows || []).filter((r) => !hiddenIds.has(r.id) && !hiddenNames.has(r.name));
    if (!rows.length) return `<div class="records-board"><div class="scoreboard-kicker">All records · pulled every 30 minutes from each site</div><p class="note">Records will appear on the next scoreboard update.</p></div>`;
    const groups = B.groups || [];
    const byG = {};
    rows.forEach((r) => { (byG[r.group] = byG[r.group] || []).push(r); });
    const pill = (r) => {
      if (r.status === "live-money") return '<span class="pill-real">REAL MONEY</span>';
      if (r.status === "retired") return '<span class="pill-retired">RETIRED</span>';
      if (r.status === "test") return '<span class="pill-test">TEST LANE</span>';
      if (r.status === "starting") return '<span class="pill-retired">STARTING</span>';
      return "";
    };
    const nameCell = (r) => {
      const title = r.url ? `<a class="rec-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)}</a>` : `<span class="rec-link">${esc(r.name)}</span>`;
      return `<div class="rec-name">${title}${pill(r)}${r.subtitle ? `<span class="rec-sub">${esc(r.subtitle)}</span>` : ""}</div>`;
    };
    const recCell = (r) => {
      if (r.status === "starting") return '<span class="rec-starting">starting</span>';
      if (r.status === "unavailable") return '<span class="rec-starting">unavailable</span>';
      const pend = r.pending ? ` <span class="muted">· ${r.pending} open</span>` : "";
      return `<div>${r.w || 0}–${r.l || 0}${pend}</div>`;
    };
    const pnlCell = (r) => {
      if (r.status === "starting" || r.status === "unavailable") return "—";
      return `<div><span class="${cls(r.pnl)}">${signed(r.pnl)}</span>${r.unit ? `<div class="rec-unit">${esc(r.unit)}</div>` : ""}</div>`;
    };
    const wrCell = (r) => (r.status === "starting" || r.status === "unavailable" || r.winRate == null) ? "—" : (r.winRate + "%");
    const periodCell = (r) => {
      if (r.status === "starting") return '<span class="rec-starting">starting</span>';
      const bits = [];
      if (r.period) bits.push(esc(r.period));
      if (r.secondary && r.secondary.text) bits.push(`<div class="rec-unit">${esc(r.secondary.text)}</div>`);
      if (r.status === "live-money" && r.note) bits.push(`<div class="rec-unit">${esc(r.note)}</div>`);
      return bits.length ? `<div>${bits.join("")}</div>` : "—";
    };
    const block = (g) => {
      const list = byG[g.id] || [];
      if (!list.length) return "";
      return `<div class="rec-group"><div class="scoreboard-kicker">${esc(g.label)}</div>
        <div class="rec-table-wrap"><table class="t rec-table"><tr><th>Book</th><th>Record</th><th>Win rate</th><th>P&amp;L</th><th>Period</th></tr>
        ${list.map((r) => `<tr class="rec-${esc(r.status || "")}">
          <td>${nameCell(r)}</td>
          <td class="rec-wl">${recCell(r)}</td>
          <td>${wrCell(r)}</td>
          <td>${pnlCell(r)}</td>
          <td class="rec-period">${periodCell(r)}</td>
        </tr>`).join("")}</table></div></div>`;
    };
    const FS = B.freshStart;
    const banner = FS ? `<div class="fresh-banner" style="margin:0 0 12px;padding:10px 12px;border-radius:10px;background:#ECFDF5;border:1px solid #A7F3D0;color:#065F46"><b style="display:block;font-size:15px">${esc(FS.text)}</b><span style="font-size:12.5px">${esc(FS.note || "")} ${esc(FS.btcNote || "")}</span></div>` : "";
    return `<div class="records-board">
      <div class="scoreboard-kicker">All records · pulled every 30 minutes from each site</div>
      ${banner}
      ${groups.map(block).join("")}
      <p class="note" style="margin:8px 2px 0">${esc(B.note || "Each number is pulled on the scoreboard tick from that project's published record.")} Updated ${esc(B.updatedAt || D.updatedAt || "—")}.</p>
    </div>`;
  }
  function scoreboardBlock() {

    const Pub = D.published || {};
    const pLead = lead === "Polymarket" || lead === "Polymarket Scanner";
    const oLead = lead === "Optimal";
    const offStart = (((Pub.poly || {}).official || {}).history && ((Pub.poly || {}).official.history[0] || {}).date) || "when daily cards started";
    const hidePubLead = new Set(["Kalshi Scanner", "Retired Kalshi Scanner", "Retired Kalshi"]);
    let pubLead = Pub.leader || "";
    let pubGap = Pub.gap;
    if (hidePubLead.has(pubLead)) {
      const scored = [["Polymarket Scanner", Pub.poly], ["Kalshi Scanner", Pub.precision]].filter(([, side]) => side && side.all && side.all.pnl != null).map(([n, side]) => ({ n, v: side.all.pnl }));
      scored.sort((a, b) => b.v - a.v);
      if (scored.length) { pubLead = scored[0].n; pubGap = scored.length > 1 ? scored[0].v - scored[1].v : 0; }
      else { pubLead = ""; pubGap = 0; }
    } else if (pubLead === "Precision Scanner") {
      pubLead = "Kalshi Scanner";
    }
    return `<div class="scoreboard">
      ${allRecordsBoard()}
      <div class="scoreboard-kicker" style="margin-top:18px">Paper race · $100 lanes · Race ${D.race || 0}</div>
      <div class="board-lanes">${laneCard("poly", P, pLead)}${laneCard("optimal", O, oLead)}</div>
      <p class="note" style="margin:8px 2px 0">${lead === "Tied" ? "Race lanes are tied on bankroll." : esc(lead) + " leads the paper race by " + money(gap) + " of bankroll (cash + open positions)."} Optimal is a test lane and does not change the scanners.</p>
      <div class="scoreboard-kicker" style="margin-top:18px">Official daily scorecards · Polymarket Scanner · pre-reset history (not part of the fresh start)</div>
      <div class="off-row">${officialCard("poly", Pub.poly)}</div>
      <p class="note" style="margin:8px 2px 0">Today / Yesterday / Week / All official cards come from the site's public scorecard.json history. Official cards begin ${esc(offStart)}. The “what's working” board below uses the full published ledgers at a common flat $1 so the scanners are comparable.</p>
      ${helperStrip()}
      <div class="scoreboard-kicker" style="margin-top:18px">What's working · every published pick, flat $1 at the first-shown Kalshi price</div>
      <p class="note" style="margin:0 2px 10px">${esc(Pub.note || "Graded automatically on each paper-race tick from the scanners' scorecard, scanner_record, and history files. Green = working (enough sample and profit). Red = not working. Thin samples stay unmarked. This does not change pick logic.")} ${pubLead ? ("Ledger leader at flat $1: " + esc(pubLead) + (pubGap ? " by " + signed(pubGap) : "") + ".") : ""}</p>
      ${preciseBoard(Pub)}
      <div class="pub-grid">${pubSide("poly", Pub.poly || {})}${pubSide("precision", Pub.precision || {})}</div>
    </div>`;
  }

  const R = D.rules || {};
  document.getElementById("root").innerHTML = `<div class="wrap">
    <header class="hero"><div class="hero-row"><div class="hero-copy"><div class="hero-kicker">Paper money only · updates on GitHub every 30 min</div><h1>Scanner Scoreboard</h1>
      <p class="hero-sub">Every scanner's current record in one place — the live Kalshi Scanner, the Polymarket Scanner, the $100 paper race, the BTC bot (paper and live), and the Learning Bot's Pick Trading tab. The boards below still show what's working at a flat $1. Nothing here changes live pick logic.</p></div>
      <div class="hero-live"><div class="hero-live-label">Updated</div><div class="hero-refresh" style="font-size:15px;color:#fff;font-weight:800">${esc(D.updatedAt || "—")}</div><div class="hero-refresh">Race ${D.race || 0} started ${esc(D.startedAt || "—")}</div>
        <div class="herobtns"><button type="button" class="refresh-now" id="refresh-now" aria-label="Refresh now">↻ Refresh</button></div>
        <div class="hero-refresh">Auto-refreshes when new data is posted</div>
      </div></div></header>
    ${scoreboardBlock()}
    <nav class="tabs" role="tablist">${["Race", "Open", "Settled", "Learned", "Rules", "Archive"].map((t, i) => `<button type="button" data-tab="${t}" aria-selected="${i === 0}">${t}${t === "Open" ? " (" + open.length + ")" : t === "Settled" ? " (" + done.length + ")" : ""}</button>`).join("")}</nav>
    <section data-panel="Race"><div class="card"><div class="card-kicker">Equity</div><div class="card-title">Polymarket vs Optimal</div>${chart(D.equity)}</div><div class="grid2">${sideCard("poly", P)}${sideCard("optimal", O)}</div>${portfolio("poly", P, open, "Polymarket side · live bets")}${portfolio("optimal", O, open, "Optimal test lane · live bets")}</section>
    <section data-panel="Open" hidden>${portfolio("poly", P, open)}${portfolio("optimal", O, open)}</section>
    <section data-panel="Settled" hidden><div class="card"><div class="card-title">Settled trades</div>${tradeTable(done, true)}</div></section>
    <section data-panel="Learned" hidden><div class="grid2">${learnedCard("poly", P)}${learnedCard("optimal", O)}</div></section>
    <section data-panel="Archive" hidden>${archivePanel()}</section>
    <section data-panel="Rules" hidden><div class="grid2">${bankCard("poly", P)}${bankCard("optimal", O)}</div>${helperCard()}<div class="card"><div class="card-title">How the race works</div><ul class="note" style="padding-left:18px;line-height:1.7">
      <li><b>Paper money only.</b> No real orders, no account logins. Prices and results come from Kalshi's and Polymarket's public market data.</li>
      <li><b>Polymarket side</b> builds from the Polymarket Scanner's picks. Prices are the live Kalshi ask (Polymarket's price for Polymarket-only markets).</li>
      <li><b>Combo-only (since Race 1).</b> No new singles. Each run ranks every 2-pick pair from two different games and keeps only the best ${R.maxNewCombos || 5}: Double-grade + Double-grade first, then one Double-grade leg, then top-ranked legs (top ${pc(R.comboTopFrac)} with 2+ cappers or a 3x-usual bet), then the biggest combined edge. Pairs with a negative combined edge are dropped.</li>
      <li><b>Leg rules:</b> priced ${Math.round((R.comboLegBand || [0.35])[0] * 100)}–${Math.round((R.comboLegBand || [0, 0.9])[1] * 100)}¢, no stale line / stronger opposite side / fun-size bet, each leg's own edge at least zero, one leg in at most ${R.comboLegMaxUses} combos, and no repeated pairs.</li>
      <li><b>Soonest games first:</b> the chosen combos are funded by their earliest leg's start time; inside the same hour, higher grade first.</li>
 
      <li><b>Combo types:</b> each side builds different kinds of 2-pick combos from its data: Double + Double; the same capper's best two; capper consensus (2+ cappers on each leg); sport specialists (each leg backed by a capper with 20+ graded bets and 15%+ ROI in that sport); line moving our way (price up 1–6¢ since the cappers bought); favorite (65–90¢) + value underdog (35–50¢ with positive edge); and top-ranked pairs. Each run takes the best pair of each type first, then the best of the rest, up to ${R.maxNewCombos} new combos and ${R.maxSameType} per type. After ${R.learnMinN}+ settled combos of a type, its stake and priority shift 0.70×–1.30× toward the types that win.</li>
      <li><b>Combos ride to the end.</b> Every combo is held until it settles. No stop-loss and no trailing sells. The only early sale is <b>lock profit</b>: one leg already won, the combo is worth at least ${(R.co || {}).lockValue || 1.5}× its cost, and the last leg (in progress) has dropped ${Math.round(((R.co || {}).lockDrop || 0.08) * 100)}¢+ from its high to ${Math.round(((R.co || {}).lockMaxPx || 0.6) * 100)}¢ or less. Then it sells at the live Kalshi bid (fee included) to bank the gain. Checked every 30 minutes; each lock shows its reason, P&amp;L and what holding would have done.</li>
      <li><b>Stakes scale with the balance:</b> ${pc(R.pctComboDouble)} of the side's balance when both legs are Double-grade, ${pc(R.pctCombo)} otherwise ($3 / $2 at $100). A positive estimated edge can raise a stake by quarter-Kelly up to ${R.kellyMaxMult}x.</li>
      <li><b>Edge estimate:</b> damped blend of the race's own results, the capper's sport record, a 3x-usual bet, line movement since the cappers bought, and the scanner's graded scorecard history.</li>
      <li><b>Never more than ${pc(R.maxPct)} on one ticket.</b> ${pc(R.reservePct)} of the balance stays in cash for Double-Double combos only. If cash can't cover a stake, the combo is skipped as "no cash". No martingale.</li>
      <li><b>Drawdown brake:</b> if a side falls ${pc(R.brakeDD)} below its peak, stakes are halved until it's back within ${pc(R.brakeOffDD)} of the peak.</li>
      <li><b>Learning:</b> every bet is logged; every settled single and combo leg is graded by capper, sport, price band and Double vs non-Double. Patterns move only after ${R.learnMinN}+ results, within 0.70x–1.30x.</li>
      <li>Legs must start within 2 days. Race 0's single bets are archived on the Archive tab and still settle there, separate from the new balances.</li>
      <li><b>Optimal (test lane only).</b> Starts at $100 mid-race without resetting the Polymarket side. It copies Golden and Ranked Polymarket picks that have a live Kalshi price, plus native Kalshi $1,000+ picks. Futures and (when detectable) flipped-whale books are dropped. Soccer gets a soft boost and NBA a soft penalty. regine and falcon999 are demoted in this lane only — their live scanner exemptions are untouched. Each tick funds at most 3 two-leg, two-game combos in the 35–90¢ band, sized $2–$5. Same ride-to-settlement and lock-profit rule as the other lanes.</li></ul></div></section>
  </div>`;
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    document.querySelectorAll("[data-panel]").forEach((p) => { p.hidden = p.getAttribute("data-panel") !== b.getAttribute("data-tab"); });
  }));
  const refreshBtn = document.getElementById("refresh-now");
  if (refreshBtn) refreshBtn.addEventListener("click", () => {
    refreshBtn.disabled = true;
    refreshBtn.textContent = "Refreshing…";
    location.reload();
  });
  setInterval(() => {
    if (document.visibilityState === "hidden") return;
    if (typeof window.__RELOAD !== "function") return;
    window.__RELOAD().then((next) => {
      if (next && next.ts && D.ts && next.ts > D.ts) location.reload();
    }).catch(() => {});
  }, 180000);
})();
