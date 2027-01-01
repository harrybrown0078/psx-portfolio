'use strict';
const $ = (s, r = document) => r.querySelector(s), app = $('#app'), dlg = $('#dlg');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const S = { data: null, users: [], tab: 'stocks', open: null, range: 'ALL', sort: 'value', busy: false, companies: null };
const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { } } };
S.div = store.get('div') !== 'no';
document.documentElement.dataset.theme = store.get('theme') || (matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light');

// ---------- formatting ----------
const nf = (n, d = 0) => Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const rs = (n, d = 0) => n == null ? '–' : (n < 0 && +Math.abs(n).toFixed(d) ? '−' : '') + 'Rs ' + nf(n, d);
const sign = (n, d = 0) => n == null ? '–' : !+Math.abs(n).toFixed(d) ? 'Rs 0' : (n < 0 ? '−' : '+') + 'Rs ' + nf(n, d);
const pc = n => n == null ? '' : (+Math.abs(n).toFixed(2) ? (n < 0 ? '−' : '+') : '') + nf(n, 2) + '%';
const cls = n => n == null || Math.abs(n) < .005 ? 'flat' : n < 0 ? 'down' : 'up';
const arrow = n => ({ up: '▲ ', down: '▼ ', flat: '' })[cls(n)];
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const dt = d => `${+d.slice(8, 10)} ${MON[d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
const mon = m => `${MON[m.slice(5, 7) - 1]} ${m.slice(0, 4)}`;
const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const HUES = ['#1f5fa8', '#a8481b', '#0b7564', '#7a5a00', '#a03468', '#26702f', '#5a41bd', '#a83238', '#3f5a70', '#7b4a2e'];
const icon = s => {
  if (S.data.logos.includes(s)) return `<span class="ic"><img src="${window.LOCAL ? LOCAL.logo(s) : `/logo/${esc(s)}?${S.logoV || 0}`}" alt=""></span>`;
  const h = [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  return `<span class="ic" style="background:${HUES[h % HUES.length]}" aria-hidden="true">${esc(s.slice(0, 5))}</span>`;
};

// ---------- server ----------
async function api(path, body, method = 'POST') {
  const raw = body instanceof Blob;
  let r, j;
  try {
    r = await (window.LOCAL || window).fetch(path, body === undefined && method === 'POST' ? {} : { method, headers: { 'X-App': 'psx' }, body: raw ? body : JSON.stringify(body || {}) });
    j = await r.json();
  } catch (e) { throw window.LOCAL ? e : Error('App se rabta nahi hua. ' + (S.public ? 'Internet check karein.' : 'start.bat wali window khuli honi chahiye.')); }
  if (r.status === 401 && S.data) { S.data = S.as = null; if (dlg.open) dlg.close(); start(); }
  if (!r.ok) throw Error(j.error || 'Masla aa gaya');
  return j;
}
let tt;
function toast(m) { $('#toast').textContent = m; clearTimeout(tt); tt = setTimeout(() => $('#toast').textContent = '', 4500); }
async function load() { const as = S.as, d = await (as ? api('/api/admin/portfolio/' + as) : api('/api/portfolio')); if (S.as !== as) return; if (window.LOCAL) await LOCAL.logos(d.logos); S.data = d; if (!as) S.me = d.user.id; render(); }
async function refresh(force) {
  if (S.busy || !S.data) return;
  const id = S.data.user.id, user = S.as || undefined;
  S.busy = true; busy();
  try {
    const r = await api('/api/refresh', { force, user });
    if (S.data?.user.id !== id) return;
    await load();
    api('/api/extras', { user }).then(x => x.logos && S.data?.user.id === id && load()).catch(() => { });
    if (r.errors.length) toast('Kuch prices nahi mili: ' + r.errors.join(', '));
    else if (force) toast(r.updated ? 'Prices update ho gayin' : 'Prices pehle se taza hain');
  } catch (e) { toast(e.message); } finally { S.busy = false; busy(); }
  if (S.data && S.data.user.id !== id) refresh(false); // another portfolio was opened meanwhile
}
function busy() { const b = $('[data-a=refresh]'); if (b) { b.disabled = S.busy; b.textContent = S.busy ? 'Update ho rahi hain…' : 'Prices update'; } }

// ---------- charts ----------
/* o: {rows:[[day, v1, v2?]], colors, dash, names, marks, h, label} */
function lineChart(el, o) {
  const W = Math.max(280, el.clientWidth), H = o.h, L = 46, B = 22, T = 10, R = 8, rows = o.rows;
  const vals = rows.flatMap(r => r.slice(1)).concat((o.marks || []).map(m => m.y));
  let lo = Math.min(...vals), hi = Math.max(...vals); const padY = (hi - lo || hi * .1 || 1) * .08; lo = Math.max(0, lo - padY); hi += padY;
  const step = [1, 2, 2.5, 5, 10].map(k => k * 10 ** Math.floor(Math.log10((hi - lo) / 3))).find(s => (hi - lo) / s <= 4.2) || (hi - lo) / 3;
  const x = i => L + (W - L - R) * (rows.length < 2 ? .5 : i / (rows.length - 1)), y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const short = v => v >= 1e6 ? +(v / 1e6).toFixed(2) + 'M' : v >= 1e4 ? +(v / 1e3).toFixed(1) + 'K' : +v.toFixed(2);
  let s = '';
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="currentColor" opacity=".13"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${short(v)}</text>`;
  const n = Math.min(rows.length, W < 480 ? 3 : 5), seen = new Set();
  for (let k = 0; k < n; k++) {
    const i = n < 2 ? 0 : Math.round(k * (rows.length - 1) / (n - 1)); if (seen.has(i)) continue; seen.add(i);
    s += `<text x="${x(i)}" y="${H - 4}" text-anchor="${n < 2 ? 'middle' : k ? k === n - 1 ? 'end' : 'middle' : 'start'}">${+rows[i][0].slice(8)} ${MON[rows[i][0].slice(5, 7) - 1]}</text>`;
  }
  for (let c = rows[0].length - 1; c > 0; c--) {
    s += rows.length < 2 ? `<circle cx="${x(0)}" cy="${y(rows[0][c])}" r="4" fill="${o.colors[c - 1]}"/>` :
      `<polyline fill="none" stroke="${o.colors[c - 1]}" stroke-width="2" stroke-linejoin="round" ${o.dash?.[c - 1] ? 'stroke-dasharray="5 4"' : ''} points="${rows.map((r, i) => x(i).toFixed(1) + ',' + y(r[c]).toFixed(1)).join(' ')}"/>`;
  }
  for (const m of o.marks || []) s += `<circle cx="${x(m.i)}" cy="${y(m.y)}" r="5" fill="${o.markColor}" stroke="var(--soft)" stroke-width="2"/>`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(o.label)}">${s}<line class="x" y1="${T}" y2="${H - B}" stroke="currentColor" opacity=".5" visibility="hidden"/></svg><div class="tip" hidden></div>`;
  const tip = $('.tip', el), hair = $('.x', el), svg = $('svg', el);
  svg.onpointermove = e => {
    const px = (e.clientX - svg.getBoundingClientRect().left) * W / svg.clientWidth;
    const i = Math.max(0, Math.min(rows.length - 1, Math.round((px - L) / (W - L - R) * (rows.length - 1))));
    hair.setAttribute('x1', x(i)); hair.setAttribute('x2', x(i)); hair.setAttribute('visibility', 'visible');
    tip.innerHTML = o.tip(rows[i], i); tip.hidden = false;
    const w = tip.offsetWidth, p = x(i) * el.clientWidth / W; tip.style.left = (p + w + 14 > el.clientWidth ? Math.max(0, p - w - 12) : p + 12) + 'px';
  };
  svg.onpointerleave = () => { tip.hidden = true; hair.setAttribute('visibility', 'hidden'); };
}
function barChart(el, months, target) {
  const W = Math.max(280, el.clientWidth), H = 220, L = 46, B = 24, T = 14, hi = Math.max(target, ...months.map(m => m.bought), 1) * 1.08;
  const step = [1, 2, 2.5, 5, 10].map(k => k * 10 ** Math.floor(Math.log10(hi / 3))).find(s => hi / s <= 4.5), y = v => T + (H - T - B) * (1 - v / hi);
  const slot = (W - L) / months.length, bw = Math.min(38, slot * .62), every = Math.ceil(40 / slot);
  let s = '';
  for (let v = 0; v <= hi; v += step) s += `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="currentColor" opacity=".12"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v >= 1e3 ? +(v / 1e3).toFixed(1) + 'K' : v}</text>`;
  months.forEach((m, i) => {
    const x = L + slot * i + (slot - bw) / 2, h = y(0) - y(m.bought), r = Math.min(4, h);
    if (h > 0) s += `<path fill="var(--bar)" d="M${x},${y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${bw - 2 * r}q${r},0 ${r},${r}v${h - r}z"/>`;
    if (i % every === 0) s += `<text x="${x + bw / 2}" y="${H - 5}" text-anchor="middle">${MON[m.month.slice(5) - 1]}</text>`;
    s += `<rect class="hit" data-i="${i}" x="${L + slot * i}" y="${T}" width="${slot}" height="${H - T - B}" fill="transparent"/>`;
  });
  if (target) s += `<line x1="${L}" x2="${W}" y1="${y(target)}" y2="${y(target)}" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" opacity=".7" pointer-events="none"/><text x="${W}" y="${y(target) - 5}" text-anchor="end">Target ${rs(target)}</text>`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="Har mahine ki khareedari. Tafseel neeche table mein hai.">${s}</svg><div class="tip" hidden></div>`;
  const tip = $('.tip', el);
  el.onpointermove = e => {
    const i = e.target.dataset?.i; if (i == null) { tip.hidden = true; return; }
    const m = months[i]; tip.innerHTML = `<b>${rs(m.bought)}</b><br><span class="mute">${mon(m.month)}${m.stocks.length ? ' · ' + esc(m.stocks.join(', ')) : ''}</span>`; tip.hidden = false;
    tip.style.left = Math.max(0, Math.min(el.clientWidth - tip.offsetWidth, (L + slot * i + slot / 2) * el.clientWidth / W - tip.offsetWidth / 2)) + 'px';
  };
  el.onpointerleave = () => tip.hidden = true;
}

// ---------- start screen ----------
const backupLinks = (save = true) => window.LOCAL ? `<p class="sm mute">Record sirf isi browser mein hai. ${save ? '<button class="link" data-a="backup">Backup download</button>' : ''}<button class="link" data-a="restore">Backup wapas layein</button></p>` : '';
async function start() {
  const r = await api('/api/users'); S.users = r.users; S.public = r.public;
  if (r.current) return enter();
  if (r.public) return app.innerHTML = `<main class="start"><div class="card"><h1>PSX Portfolio</h1><p class="mute">Apne account se login karein.</p><form class="f" data-f="login"><label>Naam ya email<input name="name" required autocomplete="username"></label><label>Password<input name="pin" type="password" required autocomplete="current-password"></label><p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="newUser">Naya account</button><button class="btn main">Login</button></div></form></div></main>`;
  app.innerHTML = `<main class="start"><div class="card"><h1>PSX Portfolio</h1>${S.users.length ? `<p class="mute">Kis ka portfolio kholna hai?</p><div class="users">${S.users.map(u =>
    `<button class="btn" data-a="login" data-id="${u.id}"><span>${esc(u.name)}</span><span class="mute sm">${u.pin ? 'PIN' : ''}</span></button>`).join('')}</div><button class="btn" data-a="newUser">Naya user banayein</button>`
    : `<p class="mute">Apna user banayein, phir AKD ki PDFs upload karein.</p>${userForm()}`}${backupLinks(S.users.length > 0)}</div></main>`;
}
const pinField = label => S.public ? `<label>${label === 'new' ? 'Naya password (badalna ho to)' : 'Password (kam az kam 10 characters)'}<input name="pin" type="password" minlength="10" ${label === 'new' ? '' : 'required'} autocomplete="new-password"></label>`
  : `<label>${label === 'new' ? 'Naya PIN' : 'PIN'} (marzi ho to)<input name="pin" type="password" inputmode="numeric" pattern="[0-9]{4,8}" title="4 se 8 digits" autocomplete="new-password"></label>`;
const emailField = (v = '') => S.public ? `<label>Email (marzi ho to, login ke liye)<input name="email" type="email" maxlength="120" value="${esc(v)}" autocomplete="email"></label>` : '';
const userForm = () => `<form class="f" data-f="user"><label>Naam<input name="name" required maxlength="40" autocomplete="username"></label>${emailField()}${pinField()}${S.public ? '<label>Invite code<input name="invite" required autocomplete="off"></label>' : ''}<p class="err" role="alert"></p><div class="acts">${S.public || S.users.length ? '<button type="button" class="btn" data-a="close">Cancel</button>' : ''}<button class="btn main">User banayein</button></div></form>`;
async function enter() { S.open = S.as = null; S.tab = 'stocks'; await load(); refresh(false); }
function show(html) { dlg.innerHTML = html; if (!dlg.open) dlg.showModal(); }

// ---------- dashboard ----------
/* The data as shown: with "baghair dividend", every profit figure leaves the dividend out. */
function shown() {
  const d = S.data; if (S.div) return d;
  const cut = o => { const pl = o.pl == null ? null : o.pl - o.div; return { ...o, div: 0, pl, pct: pl == null || !o.cost ? null : pl / o.cost * 100 }; };
  return { ...d, totals: { ...d.totals, net: d.totals.net - d.totals.dividends }, holdings: d.holdings.map(h => ({ ...cut(h), lots: h.lots.map(cut) })), months: d.months.map(m => ({ ...m, div: 0 })) };
}
function render() {
  const d = shown(), t = d.totals, has = d.trades.length, asof = d.holdings.find(h => h.asof)?.asof;
  const keep = scrollY;
  app.innerHTML = `<div class="wrap ${S.as ? 'ro' : ''}"><header class="top"><h1 class="brand">PSX Portfolio</h1>
    <button class="btn main" data-a="pdf">AKD PDF upload</button><button class="btn" data-a="add">Trade likhein</button>
    ${S.as || d.user.admin ? '<button class="btn" data-a="users">Users</button>' : ''}<button class="btn who" data-a="user">${esc(d.user.name)}</button><button class="btn" data-a="theme" aria-label="Light ya dark theme badlein">${document.documentElement.dataset.theme === 'dark' ? '☀' : '☾'}</button></header>
  ${S.as ? `<div class="note as"><span><b>${esc(d.user.name)}</b> ka portfolio, sirf dekhne ke liye</span><button class="btn" data-a="mine">Apna portfolio</button></div>` : ''}
  ${!has ? S.as ? '<section class="card empty"><h2>Abhi koi trade nahi</h2><p class="mute">Is user ne abhi koi PDF upload nahi ki.</p></section>' : `<section class="card empty"><h2>Pehli PDF upload karein</h2><p class="mute">AKD ki Trade Confirmation PDFs chunein ya yahan drag karein. Sab ek saath bhi ho sakti hain.</p><button class="btn main" data-a="pdf">PDFs chunein</button></section>` : `
  <section class="hero"><div><p class="mute">Kul ${t.net < 0 ? 'nuqsan' : 'profit'}</p><p class="big num ${cls(t.net)}">${sign(t.net)}</p>
    <p class="mute sm">${S.div ? 'Charges aur dividend shamil hain' : 'Charges shamil hain, dividend shamil nahi'}</p>
    <dl class="num"><div><dt>Aaj ki value</dt><dd>${rs(t.value)}</dd></div><div><dt>Lagaya hua paisa</dt><dd>${rs(t.cost)}</dd></div>
    <div><dt>Mojooda shares par</dt><dd class="${cls(t.unrealised)}">${sign(t.unrealised)} (${pc(t.unrealisedPct)})</dd></div>
    <div><dt>Beche hue shares par</dt><dd class="${cls(t.realised)}">${sign(t.realised)}</dd></div>
    <div><dt>Dividend (tax ke baad)${S.div ? '' : ', shamil nahi'}</dt><dd class="${cls(t.dividends)}">${sign(t.dividends)}</dd></div>
    <div><dt>Aakhri session</dt><dd class="${cls(t.day)}">${sign(t.day)}${t.day == null ? '' : ` (${pc(t.dayPct)})`}</dd></div></dl></div>
    <div><div class="chead"><span class="key"><i></i>Value</span><span class="key b"><i></i>Lagaya hua paisa</span><span class="seg">${['1M', '3M', '6M', 'ALL'].map(r => `<button data-a="range" data-r="${r}" aria-pressed="${S.range === r}">${r === 'ALL' ? 'Sab' : r}</button>`).join('')}</span></div><div class="chart" id="main"></div></div></section>
  ${d.unpriced.length ? `<p class="note">In ki price nahi mili, is liye ye upar ke total mein shamil nahi: <b>${esc(d.unpriced.join(', '))}</b></p>` : ''}
  ${Object.keys(d.oversold).length ? `<p class="note">In ki sale ka record hai lekin khareedari ka nahi: <b>${esc(Object.entries(d.oversold).map(([s, n]) => `${s} (${n} shares)`).join(', '))}</b>. Purani PDF upload karein ya trade likhein.</p>` : ''}
  <div class="tabs"><div role="tablist">${[['stocks', 'Stocks'], ['sip', 'Monthly SIP'], ['div', 'Dividend'], ['rec', 'Record']].map(([k, n]) => `<button role="tab" data-a="tab" data-t="${k}" aria-selected="${S.tab === k}">${n}</button>`).join('')}</div>
  <div class="sort">${S.tab === 'stocks' || S.tab === 'sip' ? `<label class="sm mute">Profit <select id="div"><option value="yes">Dividend ke sath</option><option value="no" ${S.div ? '' : 'selected'}>Baghair dividend</option></select></label>` : ''}
  ${S.tab === 'stocks' ? `<label class="sm mute">Tarteeb <select id="sort">${[['value', 'Value'], ['pl', 'Profit Rs'], ['pct', 'Profit %'], ['symbol', 'Naam']].map(([k, n]) => `<option value="${k}" ${S.sort === k ? 'selected' : ''}>${n}</option>`).join('')}</select></label>` : ''}</div></div>
  <main>${{ stocks, sip, div: divs, rec }[S.tab]()}</main>`}
  <footer class="sm mute">${has ? `<button class="link" data-a="refresh"></button> ${d.fetched ? `sharespk.com · ${esc(asof || '')} · check: ${new Date(d.fetched * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true })}` : 'Prices abhi nahi aayin'}` : ''}${backupLinks()}</footer></div>`;
  busy(); charts(); scrollTo(0, keep);
}
function stocks() {
  const hs = [...shown().holdings].sort((a, b) => S.sort === 'symbol' ? a.symbol.localeCompare(b.symbol) : (b[S.sort] ?? -1e15) - (a[S.sort] ?? -1e15));
  if (!hs.length) return '<section class="card empty"><h2>Is waqt koi share nahi</h2><p class="mute">Purani trades Record mein hain.</p></section>';
  return `<section class="card"><div class="row head"><span>Stock</span><span class="r">Shares</span><span class="r">Ausat lagat</span><span class="r">Aaj ki price</span><span class="r">Value</span><span class="r">Profit / nuqsan</span><span></span></div>${hs.map(h => {
    const o = S.open === h.symbol;
    return `<button class="row num" data-a="open" data-s="${esc(h.symbol)}" aria-expanded="${o}"><span class="co">${icon(h.symbol)}<span><b>${esc(h.symbol)}</b><small title="${esc(h.name)}">${esc(h.name || '')}</small></span></span>
    <span class="r qty"><b>${nf(h.qty)}<span class="mute sm"> shares</span></b></span><span class="r hide">${rs(h.avg, 2)}</span><span class="r hide">${rs(h.price, 2)}<small class="${cls(h.changePct)}">${pc(h.changePct)}</small></span>
    <span class="r val"><b>${rs(h.value)}</b><small>${h.share == null ? '' : h.share.toFixed(1) + '% hissa'}</small><span class="share hide" style="display:block"><i style="width:${h.share || 0}%"></i></span></span>
    <span class="r pl"><b class="${cls(h.pl)}">${sign(h.pl)}</b><small class="${cls(h.pl)}">${arrow(h.pct)}${pc(h.pct)}</small>${h.div ? `<small class="dv">dividend ${rs(h.div)}</small>` : ''}</span><span class="chev" aria-hidden="true">⌄</span></button>${o ? detail(h) : ''}`;
  }).join('')}</section>`;
}
function detail(h) {
  return `<div class="open"><div class="tools"><span class="sm mute">${esc([h.sector, h.shariah ? 'Shariah compliant' : ''].filter(Boolean).join(' · '))}</span><span><a class="link" href="https://sharespk.com/stocks/${encodeURIComponent(h.symbol)}" target="_blank" rel="noopener">sharespk.com par dekhein</a><button class="link" data-a="logo" data-s="${esc(h.symbol)}">Logo badlein</button></span></div>
  <div class="chart" id="stock"></div><div class="lots scroll"><table><thead><tr><th>Kab liya</th><th>Shares</th><th>Kis rate par</th><th class="m">Kul lagat</th><th class="m">Aaj ki price</th><th class="m">Aaj ki value</th><th class="m">Dividend</th><th>Profit / nuqsan</th><th></th></tr></thead><tbody>${h.lots.map(l =>
    `<tr><td>${dt(l.date)}</td><td>${nf(l.qty)}${l.qty < l.bought ? ` <span class="mute">/ ${nf(l.bought)}</span>` : ''}</td><td>${rs(l.rate, 2)}</td><td class="m">${rs(l.cost, 2)}</td><td class="m">${rs(h.price, 2)}</td><td class="m">${rs(l.value, 2)}</td><td class="m">${l.div ? rs(l.div, 2) : '–'}</td><td class="${cls(l.pl)}"><b>${sign(l.pl, 2)}</b></td><td><span class="pill ${cls(l.pl)}">${arrow(l.pct)}${pc(l.pct) || '–'}</span></td></tr>`).join('')}</tbody></table></div></div>`;
}
function sip() {
  const d = shown(), ms = d.months, now = ms.at(-1), tg = d.user.target, active = ms.filter(m => m.bought);
  return `<section class="card pad"><div class="sip num"><div><p class="mute sm">Ab tak kul khareedari</p><p class="v">${rs(ms.reduce((a, m) => a + m.bought, 0))}</p></div><div><p class="mute sm">Khareedari wale mahine</p><p class="v">${active.length} / ${ms.length}</p></div>
  <div class="prog"><p class="sm"><b>${mon(now.month)}</b> <span class="mute">${tg ? `${rs(now.bought)} / ${rs(tg)}${now.bought >= tg ? ' · target poora' : ` · ${rs(tg - now.bought)} baqi`}` : `${rs(now.bought)} lagaya`}</span></p>${tg ? `<div class="share"><i style="width:${Math.min(100, now.bought / tg * 100)}%"></i></div>` : ''}</div>
  <button class="btn" data-a="user">${tg ? 'Target badlein' : 'Monthly target set karein'}</button></div><div class="chart" id="bars"></div></section>
  <section class="card scroll"><table class="num"><thead><tr><th>Mahina</th><th class="l">Stocks</th><th>Khareeda</th><th>Becha</th><th>Jo shares ab hain: lagat</th><th>Aaj ki value</th><th>Dividend</th><th>Profit / nuqsan</th><th></th></tr></thead><tbody>${[...ms].reverse().map(m => {
    const pl = m.value - m.cost + m.div, ok = m.cost > 0;
    return `<tr><td><b>${mon(m.month)}</b></td><td class="l">${esc(m.stocks.join(', ')) || '<span class="mute">Khareedari nahi hui</span>'}</td><td>${m.bought ? rs(m.bought) : '–'}</td><td>${m.sold ? rs(m.sold) : '–'}</td><td>${ok ? rs(m.cost) : '–'}</td><td>${ok ? rs(m.value) : '–'}${m.missing ? ' *' : ''}</td><td>${m.div ? rs(m.div) : '–'}</td><td class="${cls(ok ? pl : null)}">${ok ? `<b>${sign(pl)}</b>` : '–'}</td><td>${ok ? `<span class="pill ${cls(pl)}">${arrow(pl)}${pc(pl / m.cost * 100)}</span>` : ''}</td></tr>`;
  }).join('')}</tbody></table>${ms.some(m => m.missing) ? '<p class="pad sm mute">* Kuch stocks ki price nahi mili, wo shamil nahi.</p>' : ''}</section>`;
}
function divs() {
  const ds = S.data.dividends, t = S.data.totals, soon = ds.filter(d => d.upcoming).reduce((a, d) => a + d.net, 0);
  if (!ds.length) return '<section class="card empty"><h2>Abhi koi dividend nahi</h2><p class="mute">Book closure se pehle jo shares aap ke paas hon, un ka dividend yahan khud aa jata hai.</p><button class="btn" data-a="addDiv">Dividend likhein</button></section>';
  return `<section class="card"><div class="pad"><div class="sip num" style="margin:0"><div><p class="mute sm">Ab tak dividend (tax ke baad)</p><p class="v">${rs(t.dividends)}</p></div>${soon ? `<div><p class="mute sm">Aane wala</p><p class="v">${rs(soon)}</p></div>` : ''}<p class="sm mute" style="flex:1;min-width:240px">${S.data.user.tax}% tax kaat kar andaza. Bank mein asal raqam alag aaye to "Raqam badlein" se likh dein. Aane wala dividend profit mein shamil nahi.</p><button class="btn" data-a="addDiv">Dividend likhein</button><button class="btn" data-a="user">Tax badlein</button></div></div>
  <div class="scroll"><table class="num"><thead><tr><th>Book closure</th><th class="l">Stock</th><th>Shares</th><th>Fi share</th><th>Tax se pehle</th><th>Tax ke baad</th><th class="l"></th><th></th></tr></thead><tbody>${ds.map((d, i) => `<tr><td>${dt(d.closure)}</td><td class="l"><b>${esc(d.symbol)}</b></td><td>${nf(d.qty)}</td><td>${d.per ? rs(d.per, 2) : '–'}</td><td>${d.per ? rs(d.gross, 2) : '–'}</td><td><b>${rs(d.net, 2)}</b></td><td class="l mute">${d.upcoming ? 'Aane wala' : d.fixed ? 'Aap ne likha' : 'Andaza'}</td><td><button class="link" data-a="fixDiv" data-i="${i}">Raqam badlein</button></td></tr>`).join('')}</tbody></table></div></section>`;
}
function rec() {
  const d = S.data, seen = new Set();
  return `${d.realised.length ? `<section class="card scroll"><h2 class="pad" style="padding-bottom:8px">Beche hue shares</h2><table class="num"><thead><tr><th>Kab becha</th><th class="l">Stock</th><th class="l">Kab liya tha</th><th>Shares</th><th>Lagat</th><th>Mila</th><th>Profit / nuqsan</th><th></th></tr></thead><tbody>${d.realised.map(r =>
    `<tr><td>${dt(r.date)}</td><td class="l"><b>${esc(r.symbol)}</b></td><td class="l">${r.bought.map(dt).join(', ')}</td><td>${nf(r.qty)}</td><td>${rs(r.cost, 2)}</td><td>${rs(r.got, 2)}</td><td class="${cls(r.pl)}"><b>${sign(r.pl, 2)}</b></td><td><span class="pill ${cls(r.pl)}">${arrow(r.pct)}${pc(r.pct)}</span></td></tr>`).join('')}</tbody></table></section>` : ''}
  <section class="card scroll"><h2 class="pad" style="padding-bottom:8px">Sab trades</h2><table class="num"><thead><tr><th>Date</th><th class="l">Stock</th><th class="l">Buy / Sell</th><th>Shares</th><th>Rate</th><th>Charges</th><th>Kul raqam</th><th class="l">Zariya</th><th></th></tr></thead><tbody>${d.trades.map(t => {
    const first = t.memo && !seen.has(t.memo); if (first) seen.add(t.memo);
    return `<tr><td>${dt(t.date)}</td><td class="l"><b>${esc(t.symbol)}</b></td><td class="l">${t.side === 'BUY' ? 'Buy' : 'Sell'}</td><td>${nf(t.qty)}</td><td>${rs(t.rate, 4).replace(/0{1,2}$/, '')}</td><td>${rs(t.charges, 2)}</td><td>${rs(t.amount, 2)}</td><td class="l mute">${t.memo ? 'AKD PDF' : 'Khud likha'}</td><td>${t.memo ? first ? `<button class="link" data-a="delMemo" data-m="${esc(t.memo)}" data-d="${t.date}">PDF hatayein</button>` : '' : `<button class="link" data-a="delTrade" data-id="${t.id}">Hatayein</button>`}</td></tr>`;
  }).join('')}</tbody></table></section>`;
}
function charts() {
  const d = S.data; let el;
  if (el = $('#main')) {
    let rows = d.history;
    if (S.range !== 'ALL' && rows.length) { const c = new Date(rows.at(-1)[0]); c.setMonth(c.getMonth() - parseInt(S.range)); rows = rows.filter(r => r[0] >= c.toISOString().slice(0, 10)); }
    if (!rows.length) el.innerHTML = `<p class="mute" style="padding:60px 0;text-align:center">${S.busy || !d.fetched ? 'Price history aa rahi hai…' : 'In stocks ki price history nahi mili'}</p>`;
    else lineChart(el, { rows, h: 290, colors: ['#4a9bf2', '#c3ced8'], dash: [0, 1], label: `Portfolio value ${rs(rows.at(-1)[1])}, lagaya hua paisa ${rs(rows.at(-1)[2])}`,
      tip: r => `<span class="mute" style="color:var(--mute)">${dt(r[0])}</span><br><b>${rs(r[1])}</b> value<br><b>${rs(r[2])}</b> lagaya<br><b>${sign(r[1] - r[2])}</b> farq` });
  }
  const h = d.holdings.find(h => h.symbol === S.open);
  if ((el = $('#stock')) && h) {
    const rows = d.closes[h.symbol] || [], marks = [];
    for (const l of h.lots) { const i = rows.findIndex(r => r[0] >= l.date); if (i >= 0 && l.date >= rows[0][0]) marks.push({ i, y: l.rate, l }); }
    if (!rows.length) el.innerHTML = '<p class="mute sm">Is ki price history nahi mili.</p>';
    else {
      lineChart(el, { rows, marks, h: 200, colors: ['var(--bar)'], markColor: '#f47230', label: h.symbol + ' ki price aur aap ki khareedari',
        tip: (r, i) => `<b>${rs(r[1], 2)}</b> <span class="mute">${dt(r[0])}</span>` + marks.filter(m => Math.abs(m.i - i) <= 2).map(m => `<br>${dt(m.l.date)}: <b>${nf(m.l.bought)}</b> shares liye @ <b>${rs(m.l.rate, 2)}</b>`).join('') });
      el.insertAdjacentHTML('beforeend', '<p class="sm mute" style="margin-top:8px"><span style="color:#f47230">●</span> aap ki khareedari</p>');
    }
  }
  if (el = $('#bars')) barChart(el, d.months, d.user.target);
}

// ---------- PDFs ----------
async function uploads(files) {
  files = [...files]; if (!files.length || !S.data) return;
  const out = []; let added = 0;
  for (const [i, f] of files.entries()) {
    toast(`PDF ${i + 1} / ${files.length} parh raha hoon…`);
    try { const r = await api('/api/upload', f); if (!r.duplicate) added += r.trades.length; out.push([f.name, r]); } catch (e) { if (!S.data) return; out.push([f.name, null, e.message]); }
  }
  $('#toast').textContent = '';
  await load();
  show(`<h2>${added ? added + ' trades save ho gayin' : 'Koi nayi trade save nahi hui'}</h2><ul class="res">${out.map(([n, r, e]) => `<li>${r ? `<b>${dt(r.date)}</b> ${r.duplicate ? '<span class="mute">pehle se save hai</span>' : `<br><span class="sm num">${r.trades.map(t => `${t.side === 'BUY' ? 'Buy' : 'Sell'} ${nf(t.qty)} ${esc(t.symbol)} @ ${nf(t.rate, 2)}`).join('<br>')}</span>`}` : `<b class="down">${esc(n)}</b><br><span class="sm">${esc(e)}</span>`}</li>`).join('')}</ul><div class="acts"><button class="btn main" data-a="close">Theek hai</button></div>`);
  if (added) refresh(false);
}

// ---------- actions ----------
const ask = (title, text, yes, fn) => { show(`<h2>${title}</h2><p style="margin:10px 0 22px">${text}</p><p class="err" role="alert"></p><div class="acts"><button class="btn" data-a="close">Cancel</button><button class="btn red" id="yes">${yes}</button></div>`); $('#yes').onclick = async () => { try { await fn(); dlg.close(); } catch (e) { $('.err', dlg).textContent = e.message; } }; };
let logoSym;
const A = {
  close: () => dlg.close(),
  pdf: () => $('#pdfs').click(),
  refresh: () => refresh(true),
  backup: () => LOCAL.backup(),
  restore: () => $('#backupFile').click(),
  range: b => { S.range = b.dataset.r; render(); $(`[data-r="${S.range}"]`)?.focus(); },
  tab: b => { S.tab = b.dataset.t; render(); $(`[data-t="${S.tab}"]`)?.focus(); },
  open: b => { S.open = S.open === b.dataset.s ? null : b.dataset.s; const s = b.dataset.s; render(); $(`[data-a=open][data-s="${CSS.escape(s)}"]`)?.focus({ preventScroll: true }); },
  theme: () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; store.set('theme', t); render(); },
  logo: b => { logoSym = b.dataset.s; $('#logoFile').click(); },
  newUser: () => show(`<h2>Naya user</h2>${userForm()}`),
  login: async b => {
    const u = S.users.find(u => u.id == b.dataset.id);
    if (!u.pin) { await api('/api/login', { id: u.id }); dlg.close(); return enter(); }
    show(`<h2>${esc(u.name)}</h2><form class="f" data-f="login"><input type="hidden" name="id" value="${u.id}"><label>PIN<input name="pin" type="password" inputmode="numeric" required autofocus autocomplete="current-password"></label><p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="close">Cancel</button><button class="btn main">Kholein</button></div></form>`);
  },
  users: async () => {
    const us = await api('/api/admin/users');
    show(`<h2>Users</h2><p class="mute sm">Naam dabayein to us ka portfolio khulega.</p><ul class="res us">${us.map(u => `<li><button class="link" data-a="see" data-id="${u.id}"><b>${esc(u.name)}</b><span class="sm mute">${u.email ? esc(u.email) + ' · ' : ''}${u.trades ? `${nf(u.trades)} trades · aakhri ${dt(u.last)}` : 'koi trade nahi'}</span></button>${u.id === S.me ? '<span class="sm mute">Aap</span>' : `<span class="do"><button class="link" data-a="newPass" data-id="${u.id}" data-n="${esc(u.name)}">Password badlein</button><button class="link down" data-a="dropUser" data-id="${u.id}" data-n="${esc(u.name)}" data-t="${u.trades}">Delete</button></span>`}</li>`).join('')}</ul><div class="acts"><button class="btn" data-a="close">Band karein</button><button class="btn main" data-a="addUser">Naya user</button></div>`);
  },
  see: async b => { const id = +b.dataset.id; dlg.close(); await see(id === S.me ? null : id); },
  mine: () => see(null),
  addUser: () => show(`<h2>Naya user</h2><p class="mute sm">Naam aur password us shakhs ko de dein. Wo login karke password badal sakta hai.</p><form class="f" data-f="addUser"><label>Naam<input name="name" required maxlength="40" autocomplete="off"></label>${emailField()}${pinField()}<p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="users">Wapas</button><button class="btn main">User banayein</button></div></form>`),
  newPass: b => show(`<h2>${esc(b.dataset.n)} ka password</h2><p class="mute sm">Ye user har device se logout ho jayega aur naye password se login karega.</p><form class="f" data-f="newPass"><input type="hidden" name="id" value="${b.dataset.id}">${pinField()}<p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="users">Wapas</button><button class="btn main">Save</button></div></form>`),
  dropUser: b => {
    const { id, n, t } = b.dataset;
    ask('User delete karein?', `<b>${esc(n)}</b> ka account aur us ki ${nf(t)} trades hamesha ke liye khatam ho jayengi. Ye wapas nahi aa sakta.`, 'Delete karein', async () => {
      await api('/api/admin/delete', { id: +id }); toast(n + ' ka account delete ho gaya'); if (S.as === +id) await see(null);
    });
  },
  logout: async () => { await api('/api/logout', {}); dlg.close(); S.data = S.as = null; start(); },
  user: () => {
    const u = S.data.user;
    show(`<h2>${esc(u.name)}</h2><p class="mute sm">${u.client ? 'AKD account ' + esc(u.client) : 'AKD account pehli PDF se jur jayega'}</p><form class="f" data-f="settings"><label>Naam<input name="name" required maxlength="40" value="${esc(u.name)}" ${u.admin ? 'readonly' : ''}></label>${emailField(u.email || '')}<label>Har mahine ka SIP target (Rs)<input name="target" type="number" min="0" step="1" value="${u.target || ''}"></label><label>Dividend par tax %<input name="tax" type="number" min="0" max="100" step="any" required value="${u.tax}"></label>${pinField(u.pin ? 'new' : '')}${u.pin && !S.public ? '<label class="check"><input type="checkbox" name="removePin"> PIN khatam karein</label>' : ''}<p class="err" role="alert"></p><div class="acts">${u.admin ? '' : '<button type="button" class="link" data-a="delUser" style="margin-right:auto">User delete karein</button>'}<button type="button" class="btn" data-a="logout">${S.public ? 'Logout' : 'User badlein'}</button><button class="btn main">Save</button></div></form>`);
  },
  delUser: () => ask('User delete karein?', `<b>${esc(S.data.user.name)}</b> ki ${S.data.trades.length} trades hamesha ke liye khatam ho jayengi.`, 'Delete karein', async () => { await api('/api/user', {}, 'DELETE'); S.data = null; start(); }),
  delTrade: b => ask('Trade hatayein?', 'Ye trade record se khatam ho jayegi.', 'Hatayein', async () => { await api('/api/trades/' + b.dataset.id, {}, 'DELETE'); await load(); }),
  delMemo: b => ask('PDF ki trades hatayein?', `${dt(b.dataset.d)} wali PDF ki sab trades record se khatam ho jayengi. PDF dobara upload ho sakti hai.`, 'Hatayein', async () => { await api('/api/memo/' + b.dataset.m, {}, 'DELETE'); await load(); }),
  fixDiv: b => {
    const d = S.data.dividends[b.dataset.i];
    show(`<h2>${esc(d.symbol)} dividend</h2><p class="mute sm">${dt(d.closure)} · ${nf(d.qty)} shares${d.per ? ' · tax se pehle ' + rs(d.gross, 2) : ''}</p><form class="f" data-f="div"><input type="hidden" name="symbol" value="${esc(d.symbol)}"><input type="hidden" name="closure" value="${d.closure}"><input type="hidden" name="per" value="${d.per}"><label>Bank mein aayi raqam (Rs)<input name="net" type="number" min="0" step="any" value="${d.fixed ? d.net : ''}" placeholder="${d.net}"></label><p class="sm mute">${d.per ? 'Khali chorein to andaza wapas aa jayega. Dividend nahi mila to 0 likhein.' : 'Khali chorein to ye dividend hat jayega.'}</p><p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="close">Cancel</button><button class="btn main">Save</button></div></form>`);
  },
  addDiv: () => show(`<h2>Dividend likhein</h2><p class="mute sm">Agar koi dividend list mein nahi hai.</p><form class="f" data-f="div"><input type="hidden" name="per" value="0"><label>Stock<select name="symbol">${[...new Set(S.data.trades.map(t => t.symbol))].sort().map(s => `<option>${esc(s)}</option>`).join('')}</select></label><label>Book closure ki date<input name="closure" type="date" required max="${today()}"></label><label>Bank mein aayi raqam (Rs)<input name="net" type="number" min="0.01" step="any" required></label><p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="close">Cancel</button><button class="btn main">Save</button></div></form>`),
  add: async () => {
    if (!S.companies?.length) S.companies = await api('/api/companies').catch(() => []);
    show(`<h2>Trade likhein</h2><form class="f" data-f="trade"><div class="two"><label>Buy ya Sell<select name="side"><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label><label>Date<input name="date" type="date" required max="${today()}" value="${today()}"></label></div><label>Stock<input name="symbol" list="cos" required autocomplete="off" placeholder="FFC" style="text-transform:uppercase"></label><datalist id="cos">${S.companies.map(([s, n]) => `<option value="${esc(s)}">${esc(n)}</option>`).join('')}</datalist><div class="two"><label>Shares<input name="qty" type="number" min="1" step="1" required></label><label>Rate (Rs)<input name="rate" type="number" min="0" step="any" required></label></div><label>Charges (commission, tax, CDC)<input name="charges" type="number" min="0" step="any" placeholder="0"></label><p class="sm mute">Bonus shares ke liye Buy chunein aur rate 0 rakhein.</p><p class="err" role="alert"></p><div class="acts"><button type="button" class="btn" data-a="close">Cancel</button><button class="btn main">Save</button></div></form>`);
  },
};
// Looking at someone else's portfolio: these would change one's own record, so they are off.
const OWN = ['pdf', 'add', 'user', 'logo', 'addDiv', 'fixDiv', 'delTrade', 'delMemo', 'delUser'];
async function see(id) { S.as = id; S.open = null; S.tab = 'stocks'; await load(); scrollTo(0, 0); refresh(false); }
const F = {
  addUser: async v => { await api('/api/admin/users', v); await A.users(); toast(v.name + ' ka account ban gaya'); },
  newPass: async v => { await api('/api/admin/password', { id: +v.id, pin: v.pin }); await A.users(); toast('Password badal gaya'); },
  user: async v => { await api('/api/users', v); if (dlg.open) dlg.close(); await enter(); },
  login: async v => { await api('/api/login', { id: +v.id, name: v.name, pin: v.pin }); if (dlg.open) dlg.close(); await enter(); },
  settings: async v => { await api('/api/settings', { ...v, removePin: !!v.removePin }); await load(); dlg.close(); toast('Save ho gaya'); },
  div: async v => { await api('/api/dividend', v); await load(); dlg.close(); toast('Save ho gaya'); },
  trade: async v => { await api('/api/trades', v); await load(); dlg.close(); toast('Trade save ho gayi'); refresh(false); },
};
document.addEventListener('click', async e => { const b = e.target.closest('[data-a]'); if (b && !(S.as && OWN.includes(b.dataset.a))) try { await A[b.dataset.a](b); } catch (x) { toast(x.message); } });
document.addEventListener('submit', async e => {
  e.preventDefault(); const f = e.target, btn = $('.main', f), err = $('.err', f); btn.disabled = true; err.textContent = '';
  try { await F[f.dataset.f](Object.fromEntries(new FormData(f))); } catch (x) { err.textContent = x.message; } finally { btn.disabled = false; }
});
document.addEventListener('change', e => { if (e.target.id === 'sort') { S.sort = e.target.value; render(); $('#sort').focus(); }
  if (e.target.id === 'div') { S.div = e.target.value === 'yes'; store.set('div', e.target.value); render(); $('#div').focus(); } });
$('#pdfs').onchange = e => { const f = [...e.target.files]; e.target.value = ''; uploads(f); };
$('#logoFile').onchange = async e => { const f = e.target.files[0]; e.target.value = ''; if (f) try { await api('/api/logo/' + logoSym, f); S.logoV = Date.now(); await load(); } catch (x) { toast(x.message); } };
$('#backupFile').onchange = e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  ask('Backup wapas layein?', 'Is browser ka mojooda record hat jayega aur us ki jagah backup file ka record aa jayega.', 'Wapas layein', async () => { const n = await LOCAL.restore(f); S.data = null; await start(); toast(n + ' trades wapas aa gayin'); });
};
let depth = 0;
const files = e => S.data && !S.as && e.dataTransfer?.types.includes('Files');
addEventListener('dragenter', e => { if (files(e)) { depth++; $('#drop').hidden = false; } });
addEventListener('dragleave', e => { if (files(e) && --depth <= 0) { depth = 0; $('#drop').hidden = true; } });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); depth = 0; $('#drop').hidden = true; if (files(e)) uploads(e.dataTransfer.files); });
let rz; addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => S.data && charts(), 150); });
setInterval(() => { if (!document.hidden && !dlg.open) refresh(false); }, 3e5);
start().catch(e => app.innerHTML = `<main class="start"><div class="card">${esc(e.message)}</div></main>`);
