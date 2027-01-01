'use strict';
/* GitHub Pages version: the same Python app runs inside this browser. The record never leaves this device;
   it is a SQLite file kept in the browser's own storage (IndexedDB). Only price files are downloaded. */
(() => {
  const PY = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
  const note = t => { const a = document.getElementById('app'); if (!a.querySelector('.hero, form, .users')) a.innerHTML = `<main class="start"><div class="card"><h1>PSX Portfolio</h1><p class="mute">${t}</p></div></main>`; };
  let py, run, prices, cookie = '', queue = Promise.resolve();
  const logoUrls = new Map();
  const file = async (p, kind = 'json') => { const r = await fetch(p, { cache: 'no-cache' }); if (!r.ok) throw Error(p); return r[kind](); };
  const save = () => new Promise((ok, bad) => py.FS.syncfs(false, e => e ? bad(e) : ok()));

  const ready = (async () => {
    note('App khul rahi hai… pehli dafa thora waqt lagta hai.');
    // One tab at a time: two tabs writing the same record would overwrite each other.
    if (navigator.locks) await new Promise((ok, bad) => navigator.locks.request('psx-portfolio', { ifAvailable: true }, l => {
      if (!l) return bad(Error('App doosre tab mein khuli hai. Wo tab istemal karein, ya usay band karke ye page refresh karein.'));
      ok(); return new Promise(() => { });
    }));
    const s = document.createElement('script');
    s.src = PY + 'pyodide.js'; s.integrity = 'sha384-0Tw0jFeRF+UzB1HbzjzDi5ZNMyMclQPHmYkEquv9V+lAj/rZBHxu1c35Uq28kDPo'; s.crossOrigin = 'anonymous';
    await new Promise((ok, bad) => { s.onload = ok; s.onerror = () => bad(Error('Internet check karein aur page refresh karein.')); document.head.append(s); });
    py = await loadPyodide({ indexURL: PY });
    for (const d of ['/psx', '/record']) py.FS.mkdir(d);
    py.FS.mount(py.FS.filesystems.IDBFS, {}, '/record');
    await new Promise((ok, bad) => py.FS.syncfs(true, e => e ? bad(e) : ok()));
    await Promise.all(['app.py', 'akd_pdf.py', 'market.py', 'portfolio.py', 'store.py', 'pbkdf2.py', 'pypdf.zip'].map(async f =>
      py.FS.writeFile('/psx/' + f, new Uint8Array(await file('py/' + f, 'arrayBuffer')))));
    run = py.runPython(`
import os, sys, json, sqlite3, pathlib
os.environ["PSX_DATA"] = "/record"
sys.path[:0] = ["/psx", "/psx/pypdf.zip"]
import pbkdf2  # before app: adds what this Python build lacks
import app, market
app.PUBLIC = False

class Serial:  # browsers have no threads
    def __init__(self, *a): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def map(self, f, xs): return [f(x) for x in xs]
    def submit(self, f):
        v = f()
        return type("Done", (), {"result": lambda self: v})()
app.ThreadPoolExecutor = Serial

FILES = {}
def stock(s):
    p = FILES["prices"]["stocks"].get(s)
    if not p: raise market.MarketError(s + " ki price nahi mili")
    return {"sector": None, "closes": {}, "dividends": [], **FILES["h"].get(s, {}), **p, "asof": FILES["prices"]["asof"], "site": s}
market.stock = stock
market.logo = lambda s: FILES["logo"].get(s)
market.companies = lambda: sorted((s, p["name"]) for s, p in FILES["prices"]["stocks"].items())
app.setup()

def give(prices, h, logo):
    FILES.update(prices=json.loads(prices), h={k: json.loads(v) for k, v in h.to_py().items()},
                 logo={k: bytes(v) for k, v in logo.to_py().items()})

def symbols(cookie):
    u = app.session_user(cookie)
    with app.Db() as c:
        return [r[0] for r in c.execute("select distinct symbol from trades where user_id=?", (u,))]

def call(method, path, body, cookie):
    raw = bytes(body.to_py()) if hasattr(body, "to_py") else body.encode()
    code, head, out = app.Request(method, path, "psx=" + cookie, "psx", raw, "browser").run()
    head = dict(head)
    return code, head["Content-Type"], out, head.get("Set-Cookie")

def backup():
    return pathlib.Path("/record/portfolio.db").read_bytes()

def restore(data):
    new = pathlib.Path("/tmp/new.db")
    new.write_bytes(bytes(data.to_py()))
    try:
        c = sqlite3.connect(new)
        ok = c.execute("pragma integrity_check").fetchone()[0] == "ok"
        c.execute("select id, name, pin from users").fetchall(); n = c.execute("select count(*) from trades").fetchone()[0]
        c.execute("drop table if exists sessions"); c.commit(); c.close()
    except sqlite3.Error:
        ok = False
    if not ok: return -1
    pathlib.Path("/record/portfolio.db").write_bytes(new.read_bytes())
    app.setup()
    return n
(give, symbols, call, backup, restore)`).toJs();
    navigator.storage?.persist?.().catch(() => { });
    cookie = sessionStorage.getItem('psx') || '';
  })();
  ready.catch(() => { });

  /* Same answer as fetch(): the page's own code does not know there is no server. */
  const [GIVE, SYMBOLS, CALL, BACKUP, RESTORE] = [0, 1, 2, 3, 4];
  async function one(path, { method = 'GET', body = '' } = {}) {
    await ready;
    if (path === '/api/refresh' || path === '/api/extras') {
      try {
        if (path === '/api/refresh' || !prices) prices = await file('data/prices.json', 'text');
        const p = JSON.parse(prices), list = run[SYMBOLS](cookie), held = list.toJs(); list.destroy();
        const get = async (names, have, folder, kind) => Object.fromEntries((await Promise.all(names.filter(s => have.includes(s)).map(async s =>
          [s, await file(`data/${folder}/${encodeURIComponent(s)}${kind === 'text' ? '.json' : ''}`, kind).catch(() => null)]))).filter(x => x[1]));
        const logos = path === '/api/extras' ? await get(held, p.logos, 'logo', 'arrayBuffer') : {};
        for (const k in logos) logos[k] = new Uint8Array(logos[k]);
        run[GIVE](prices, await get(held, p.detail, 'h', 'text'), logos);
      } catch { return answer(200, { updated: 0, logos: 0, errors: ['price file nahi khuli, internet check karein'] }); }
    }
    const res = run[CALL](method, path, body instanceof Blob ? new Uint8Array(await body.arrayBuffer()) : body, cookie), [code, kind, out, set] = res.toJs(); res.destroy();
    const bytes = new Uint8Array(out);
    if (set != null) { cookie = /^psx=([^;]*)/.exec(set)[1]; cookie ? sessionStorage.setItem('psx', cookie) : sessionStorage.removeItem('psx'); logoUrls.clear(); }
    if (path.startsWith('/api/logo/')) logoUrls.clear();
    if (method !== 'GET') await save();
    return { ok: code < 300, status: code, json: async () => JSON.parse(new TextDecoder().decode(bytes)), blob: () => new Blob([bytes], { type: kind }) };
  }
  const answer = (status, v) => ({ ok: true, status, json: async () => v });
  const inOrder = f => { const p = queue.then(f); queue = p.catch(() => { }); return p; };

  window.LOCAL = {
    fetch: (path, o) => inOrder(() => one(path, o)),
    async logos(names) {
      for (const s of names) if (!logoUrls.has(s)) { const r = await this.fetch('/logo/' + s); if (r.ok) logoUrls.set(s, URL.createObjectURL(r.blob())); }
    },
    logo: s => logoUrls.get(s) || '',
    backup: () => inOrder(async () => {
      const b = run[BACKUP](), bytes = b.toJs(); b.destroy();
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([new Uint8Array(bytes)]));
      a.download = `psx-portfolio-backup-${new Date().toISOString().slice(0, 10)}.db`; a.click();
    }),
    restore: f => inOrder(async () => {
      const n = run[RESTORE](new Uint8Array(await f.arrayBuffer()));
      if (n < 0) throw Error('Ye PSX Portfolio ki backup file nahi hai. Kuch nahi badla.');
      await save(); cookie = ''; sessionStorage.removeItem('psx'); return n;
    }),
  };
})();
