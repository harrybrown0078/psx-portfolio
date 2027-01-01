"""PSX Portfolio.
On this computer:  python app.py  ->  http://127.0.0.1:8766
On the internet:   wsgi.py, with the database in Turso: passwords, no user list, invite code to sign up."""
import hashlib, hmac, json, os, re, secrets, sqlite3, sys, threading, time, webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import akd_pdf, market, portfolio, store
from store import Db

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("PSX_DATA", ROOT / "data"))
PORT = int(os.environ.get("PSX_PORT", 8766))
PUBLIC = True  # only main(), which listens on this computer alone, turns this off
INVITE = os.environ.get("PSX_INVITE", "").strip()
ADMIN = os.environ.get("PSX_ADMIN", "").strip()  # name of the account that may see every portfolio; online only
FRESH, MAX_BODY, SESSION_DAYS = 300, 3_000_000, 30
SYM = r"[A-Z0-9][A-Z0-9.\-]{0,14}"
REFRESH_LOCK, READY = threading.Lock(), []
Db.folder = lambda self: DATA
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def setup():
    if not store.URL:
        DATA.mkdir(parents=True, exist_ok=True)
        upgrade()
    with Db() as c:
        c.executescript("""
        create table if not exists users(id integer primary key, name text not null unique collate nocase, pin text, client text, target real not null default 0, tax real not null default 15, email text);
        create table if not exists trades(id integer primary key, user_id integer not null references users(id) on delete cascade,
          date text not null, symbol text not null, side text not null check(side in ('BUY','SELL')), qty integer not null,
          rate real not null, charges real not null, amount real not null, memo text);
        create index if not exists trades_user on trades(user_id, date);
        create table if not exists quotes(symbol text primary key, body text not null, fetched real not null);
        create table if not exists closes(symbol text, day text, close real, primary key(symbol, day));
        create table if not exists companies(symbol text primary key, name text);
        create table if not exists meta(key text primary key, value text);
        create table if not exists dividends(symbol text, closure text, per real, primary key(symbol, closure, per));
        create table if not exists div_fix(user_id integer not null references users(id) on delete cascade, symbol text, closure text, per real,
          net real not null, primary key(user_id, symbol, closure, per));
        create table if not exists logos(symbol text primary key, image blob);
        create table if not exists sessions(token text primary key, user_id integer not null references users(id) on delete cascade, expires real not null);
        create table if not exists fails(key text primary key, n integer not null, at real not null);""")
    with Db() as c:
        c.execute("begin immediate")  # two servers may start at once
        if "email" not in c.execute("select sql from sqlite_master where type='table' and name='users'").fetchone()[0]:
            c.execute("alter table users add column email text")
        c.execute("create unique index if not exists users_email on users(email)")


def upgrade():
    """Databases made by earlier versions: keep a copy, add the tax column, move logo files into the database."""
    with Db() as c:
        cols = {r[1] for r in c.execute("pragma table_info(users)")}
        if cols and "tax" not in cols:
            with sqlite3.connect(DATA / "portfolio-backup.db") as copy:
                c.backup(copy)
            copy.close()
            c.execute("alter table users add column tax real not null default 15")
        if (DATA / "logos").is_dir() and not c.execute("select 1 from sqlite_master where name='logos'").fetchone():
            c.execute("create table logos(symbol text primary key, image blob)")
            c.executemany("insert into logos values(?,?)", [(f.name, f.read_bytes()) for f in (DATA / "logos").iterdir()
                                                            if re.fullmatch(SYM, f.name)])


# ---------- users ----------
def pin_hash(pin, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def check_pin(pin):
    pin = str(pin or "")
    if PUBLIC:
        if not 10 <= len(pin) <= 200:
            raise Bad("Password kam az kam 10 characters ka rakhein.")
        return pin_hash(pin)
    if pin and not re.fullmatch(r"\d{4,8}", pin):
        raise Bad("PIN 4 se 8 digits ka hona chahiye.")
    return pin_hash(pin) if pin else None


def check_name(name):
    name = str(name or "").strip()
    if not 1 <= len(name) <= 40:
        raise Bad("Naam likhein (40 letters tak).")
    return name


def check_email(email):
    email = str(email or "").strip().lower()
    if email and not (len(email) <= 120 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)):
        raise Bad("Email theek likhein.")
    return email or None


def is_admin(name):
    """Compared as the database compares names (only a-z ignore case), so no look-alike letter passes."""
    return bool(PUBLIC and ADMIN and name.encode().lower() == ADMIN.encode().lower())


def taken(e):
    return Bad("Is email ka account pehle se hai." if "email" in str(e) else "Is naam ka user pehle se hai.")


def check_money(v, what):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        raise Bad(f"{what} number hona chahiye.")
    if not 0 <= v < 1e10:
        raise Bad(f"{what} theek nahi.")
    return v


def limited(key, limit=5, wait=300):
    with Db() as c:
        f = c.execute("select n, at from fails where key=?", (key,)).fetchone()
        if f and f["n"] >= limit and time.time() - f["at"] < wait:
            raise Bad("Bohat ghalat koshishein. 5 minute baad try karein.", 429)


def failed(key, wait=300):
    now = time.time()
    with Db() as c:
        c.execute("delete from fails where at<?", (now - wait,))
        c.execute("insert into fails values(?,1,?) on conflict(key) do update set n=n+1, at=excluded.at", (key, now))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(uid):
    token = secrets.token_urlsafe(32)
    with Db() as c:
        c.execute("delete from sessions where expires<?", (time.time(),))
        c.execute("insert into sessions values(?,?,?)", (digest(token), uid, time.time() + SESSION_DAYS * 86400))
    return token


def session_user(token):
    if not token:
        return None
    r = store.read([("select user_id from sessions where token=? and expires>?", (digest(token), time.time()))])[0]
    return r[0][0] if r else None


def login(b, ip):
    """Locally a user is picked from the list; in public the name or email is typed and nothing reveals whether it exists."""
    pin, typed = str(b.get("pin") or "")[:200], str(b.get("name") or "").strip()
    with Db() as c:
        if PUBLIC:
            u = c.execute("select * from users where name=? or email=? order by name=? desc", (typed, typed.lower(), typed)).fetchone()
        else:
            u = c.execute("select * from users where id=?", (b.get("id"),)).fetchone()
    if not PUBLIC and not u:
        raise Bad("User nahi mila.", 404)
    if PUBLIC or u["pin"]:
        name = f"#{u['id']}" if u else digest(typed.lower())[:16]  # one limit, whether the name or the email is typed
        who, anyone = f"login:{ip}:{name}", "name:" + name
        limited(who)
        limited(anyone, 30)  # many addresses guessing at one account
        limited("ip:" + ip, 30)
        stored = u["pin"] if u and u["pin"] else pin_hash("x")
        ok = hmac.compare_digest(stored, pin_hash(pin, stored.split(":")[0]))
        if not (ok and u and u["pin"]):
            for key in (who, anyone, "ip:" + ip):
                failed(key)
            raise Bad("Naam ya password ghalat hai." if PUBLIC else "PIN ghalat hai.", 403)
        with Db() as c:
            c.execute("delete from fails where key=?", (who,))
    return new_session(u["id"])


def signup(b, ip):
    if PUBLIC:
        limited("invite:" + ip)
        limited("invite:all", 50)
        if not INVITE:
            raise Bad("Naye account band hain. PSX_INVITE set karein.", 403)
        if not hmac.compare_digest(str(b.get("invite") or "").strip().encode(), INVITE.encode()):
            failed("invite:" + ip)
            failed("invite:all")
            raise Bad("Invite code ghalat hai.", 403)
    return new_session(create_user(b))


def create_user(b):
    name, pin, email = check_name(b.get("name")), check_pin(b.get("pin")), check_email(b.get("email"))
    new_name(name)
    try:
        with Db() as c:
            if is_admin(name) and c.execute("select 1 from users limit 1").fetchone():
                raise Bad("Ye naam istemal nahi ho sakta.")
            return c.execute("insert into users(name,pin,email) values(?,?,?)", (name, pin, email)).lastrowid
    except sqlite3.IntegrityError as e:
        raise taken(e)


def delete_user(c, uid):
    if is_admin(c.execute("select name from users where id=?", (uid,)).fetchone()[0]):
        raise Bad("Admin account delete nahi ho sakta.")
    for table in ("trades", "div_fix", "sessions"):
        c.execute(f"delete from {table} where user_id=?", (uid,))
    c.execute("delete from users where id=?", (uid,))


def new_name(name):
    if PUBLIC and "@" in name:  # it could be mistaken for somebody's email at login
        raise Bad("Naam mein @ na likhein. Email apne khane mein likhein.")


# ---------- trades ----------
def user_trades(c, uid):
    return [dict(r) for r in c.execute("select * from trades where user_id=? order by date, id", (uid,))]


def add_trades(c, uid, trades, memo=None):
    c.executemany("insert into trades(user_id,date,symbol,side,qty,rate,charges,amount,memo) values(?,?,?,?,?,?,?,?,?)",
                  [(uid, t["date"], t["symbol"], t["side"], t["qty"], t["rate"], t["charges"], t["amount"], memo) for t in trades])


def upload(uid, data):
    p = akd_pdf.parse(data)
    with Db() as c:
        c.execute("begin immediate")
        u = c.execute("select * from users where id=?", (uid,)).fetchone()
        if u["client"] and u["client"] != p["client"]:
            raise Bad(f"Ye PDF account {p['client']} ki hai, lekin is user ka account {u['client']} hai. Pehle sahi user kholein.", 409)
        done = c.execute("select count(*) from trades where user_id=? and memo=?", (uid, p["memo"])).fetchone()[0]
        if not done:
            c.execute("update users set client=? where id=?", (p["client"], uid))
            add_trades(c, uid, p["trades"], p["memo"])
    return dict(date=p["date"], memo=p["memo"], duplicate=bool(done), trades=p["trades"])


def manual(uid, b):
    sym = str(b.get("symbol") or "").strip().upper()
    side = b.get("side")
    if not re.fullmatch(SYM, sym):
        raise Bad("Stock ka symbol likhein, jaise FFC.")
    if side not in ("BUY", "SELL"):
        raise Bad("Buy ya Sell chunein.")
    try:
        day = date.fromisoformat(str(b.get("date"))).isoformat()
        qty = int(str(b.get("qty")))
    except ValueError:
        raise Bad("Date aur shares (poora number) theek likhein.")
    if not "1990-01-01" <= day <= str(date.today()):
        raise Bad("Date aaj tak ki honi chahiye.")
    if not 0 < qty < 10**9:
        raise Bad("Shares 1 ya us se zyada hon.")
    rate, fee = check_money(b.get("rate"), "Rate"), check_money(b.get("charges"), "Charges")
    amount = round(qty * rate + (fee if side == "BUY" else -fee), 2)
    if amount < 0:
        raise Bad("Charges sale ki raqam se zyada hain.")
    with Db() as c:
        c.execute("begin immediate")
        known = c.execute("select count(*), sum(symbol=?) from companies", (sym,)).fetchone()
        if known[0] and not known[1]:
            raise Bad(f"{sym} sharespk.com ki list mein nahi hai. Symbol check karein.")
        before = portfolio.summary(user_trades(c, uid), {}, day)["oversold"].get(sym, 0)
        add_trades(c, uid, [dict(date=day, symbol=sym, side=side, qty=qty, rate=rate, charges=fee, amount=amount)])
        if side == "SELL" and portfolio.summary(user_trades(c, uid), {}, str(date.today()))["oversold"].get(sym, 0) > before:
            raise Bad(f"{day} tak aap ke paas {sym} ke itne shares nahi thay.")


def forget_client(c, uid):
    if not c.execute("select 1 from trades where user_id=? and memo is not null", (uid,)).fetchone():
        c.execute("update users set client=null where id=?", (uid,))


# ---------- market ----------
def refresh(uid, force):
    with REFRESH_LOCK:
        with Db() as c:
            syms = [r[0] for r in c.execute("select distinct symbol from trades where user_id=?", (uid,))]
            age = {r["symbol"]: time.time() - r["fetched"] for r in c.execute("select symbol, fetched from quotes")}
        due = [s for s in syms if age.get(s, 1e9) > (60 if force else FRESH)]
        errors = []

        def one(s):
            try:
                return s, market.stock(s)
            except market.MarketError as e:
                errors.append(str(e))
                return s, None

        with ThreadPoolExecutor(4) as pool:
            got = [r for r in pool.map(one, due) if r[1]]
        old = {(s, d): v for s, d, v in store.read([("select symbol, day, close from closes where symbol in"
                                                     " (select symbol from trades where user_id=?)", (uid,))])[0]}
        work, new = [], []  # sent together: Turso ends a transaction after 5 seconds
        for s, q in got:
            new += [(s, d, v) for d, v in q.pop("closes").items() if old.get((s, d)) != v]
            paid = q.pop("dividends")
            if paid:  # the site may correct a date or amount, so its list replaces ours for that period
                work.append(("delete from dividends where symbol=? and closure>=?", (s, paid[0][0])))
                work += store.inserts("insert or ignore into dividends values(?,?,?)", [(s, d, p) for d, p in paid])
            work.append(("insert or replace into quotes values(?,?,?)", (s, json.dumps(q), time.time())))
        if work:
            with Db() as c:
                store.batch(c, store.inserts("insert or replace into closes values(?,?,?)", new) + work)
    return dict(updated=len(got), errors=sorted(set(errors)))


def extras(uid):
    """Slow, once-only downloads: company logos and the company list. The page asks for them after the prices."""
    with Db() as c:
        due = [(r["symbol"], json.loads(r["body"]).get("site")) for r in c.execute(
            "select symbol, body from quotes where symbol in (select symbol from trades where user_id=?)"
            " and symbol not in (select symbol from logos)", (uid,))]
    with ThreadPoolExecutor(6) as pool:
        listing = pool.submit(load_companies)
        got = list(pool.map(lambda d: (d[0], market.logo(d[1]) if d[1] else None), due))
        listing.result()
    with Db() as c:
        c.executemany("insert or ignore into logos values(?,?)", got)
    return dict(logos=sum(1 for g in got if g[1]))


def load_companies():
    try:
        with Db() as c:
            r = c.execute("select value from meta where key='companies'").fetchone()
        if r and time.time() - float(r[0]) < 86400 * 7:
            return
        rows = market.companies()
        if rows:
            with Db() as c:
                c.executemany("insert or replace into companies values(?,?)", rows)
                c.execute("insert or replace into meta values('companies',?)", (time.time(),))
    except OSError:
        pass


def view(uid):
    mine, me = "(select symbol from trades where user_id=?)", (uid,)
    users, trades, quote_rows, close_rows, logo_rows, div_rows, fix_rows = store.read([
        ("select * from users where id=?", me),
        ("select * from trades where user_id=? order by date, id", me),
        (f"select * from quotes where symbol in {mine}", me),
        (f"select symbol, day, close from closes where symbol in {mine} order by day", me),
        (f"select symbol from logos where image is not null and symbol in {mine}", me),
        (f"select * from dividends where symbol in {mine} order by closure", me),
        ("select * from div_fix where user_id=?", me)])
    u, trades = users[0], [dict(t) for t in trades]
    syms = {t["symbol"] for t in trades}
    quotes, fetched = {r["symbol"]: json.loads(r["body"]) for r in quote_rows}, [r["fetched"] for r in quote_rows]
    closes, declared, names = {s: {} for s in syms}, {}, {r[0] for r in logo_rows}
    for s, d, v in close_rows:
        closes[s][d] = v
    for r in div_rows:
        declared.setdefault(r["symbol"], []).append([r["closure"], r["per"]])
    for r in fix_rows:
        if not r["per"]:  # typed in by the user
            declared.setdefault(r["symbol"], []).append([r["closure"], 0])
    fixes = {(r["symbol"], r["closure"], r["per"]): r["net"] for r in fix_rows}
    today = str(date.today())
    calendar = sorted({d for v in closes.values() for d in v})
    divs = portfolio.dividends(trades, declared, calendar, u["tax"], fixes, today)
    out = portfolio.summary(trades, quotes, today, divs)
    held = {h["symbol"] for h in out["holdings"]}
    return dict(out, user=dict(id=u["id"], name=u["name"], client=u["client"], target=u["target"], tax=u["tax"], pin=bool(u["pin"]),
                          email=u["email"], admin=is_admin(u["name"])),
                dividends=divs, trades=trades[::-1], history=portfolio.history(trades, closes), fetched=min(fetched) if fetched else None,
                closes={s: list(v.items()) for s, v in closes.items() if s in held}, logos=sorted(names & syms))


def existing(uid):
    with Db() as c:
        r = c.execute("select id from users where id=?", (uid if isinstance(uid, int) else 0,)).fetchone()
    if not r:
        raise Bad("User nahi mila.", 404)
    return r[0]


class Request:
    """One request, independent of the server that received it. answer = (status, headers, body)."""
    def __init__(self, method, path, cookie, xapp, raw, ip):
        self.method, self.path, self.cookie, self.xapp, self.raw, self.ip = method, path, cookie, xapp, raw, ip
        self.answer = None

    def send(self, code, body=b"", kind="application/json", cookie=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        h = [("Content-Type", kind + ("; charset=utf-8" if kind.startswith(("text", "application")) else "")),
             ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
             ("Referrer-Policy", "no-referrer"),
             ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")]
        if PUBLIC:
            h += [("Strict-Transport-Security", "max-age=31536000"), ("X-Robots-Tag", "noindex, nofollow")]
        if cookie is not None:
            h.append(("Set-Cookie", f"psx={cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_DAYS * 86400 if cookie else 0}"
                      + ("; Secure" if PUBLIC else "")))
        self.answer = code, h, body

    def token(self):
        try:
            c = SimpleCookie(self.cookie).get("psx")
        except CookieError:
            c = None
        return c.value if c else ""

    def uid(self):
        u = session_user(self.token())
        if not u:
            raise Bad("Pehle login karein.", 401)
        return u

    def admin(self):
        uid = self.uid()
        with Db() as c:
            if not is_admin(c.execute("select name from users where id=?", (uid,)).fetchone()[0]):
                raise Bad("Ye sirf admin ke liye hai.", 403)
        return uid

    def whose(self, b):
        """The user whose prices to update: oneself, or for the admin anyone."""
        if b.get("user") is None:
            return self.uid()
        self.admin()
        return existing(b["user"])

    def run(self):
        try:
            # A plain link or form on another site cannot send this header.
            if self.method != "GET" and self.xapp != "psx":
                raise Bad("Not allowed", 403)
            self.route(self.method, self.path.split("?")[0], self.raw)
        except (Bad, akd_pdf.PdfError) as e:
            self.send(getattr(e, "code", 422), dict(error=str(e)))
        except Exception as e:
            print("Error:", repr(e), file=sys.stderr)
            self.send(500, dict(error="App mein masla aa gaya. Dobara koshish karein."))
        return self.answer

    def route(self, method, path, raw):
        if method == "GET":
            if path in STATIC:
                f, kind = STATIC[path]
                return self.send(200, (ROOT / "web" / f).read_bytes(), kind)
            if path == "/api/users":
                rows = []
                if not PUBLIC:
                    with Db() as c:
                        rows = [dict(r) for r in c.execute("select id, name, pin is not null as pin from users order by id")]
                return self.send(200, dict(users=rows, public=PUBLIC, current=session_user(self.token())))
            if path == "/api/portfolio":
                return self.send(200, view(self.uid()))
            if path == "/api/admin/users":
                self.admin()
                with Db() as c:
                    return self.send(200, [dict(r) for r in c.execute(
                        "select id, name, email, (select count(*) from trades where user_id=users.id) as trades,"
                        " (select max(date) from trades where user_id=users.id) as last from users order by name collate nocase")])
            if m := re.fullmatch(r"/api/admin/portfolio/(\d{1,15})", path):
                self.admin()
                return self.send(200, view(existing(int(m[1]))))
            if path == "/api/companies":
                self.uid()
                with Db() as c:
                    return self.send(200, [list(r) for r in c.execute("select symbol, name from companies order by symbol")])
            if m := re.fullmatch(rf"/logo/({SYM})", path):
                self.uid()
                with Db() as c:
                    f = c.execute("select image from logos where symbol=?", (m[1],)).fetchone()
                if f and f[0]:
                    return self.send(200, f[0], market.image_type(f[0]) or "application/octet-stream")
            raise Bad("Nahi mila", 404)

        if path == "/api/upload" and method == "POST":
            return self.send(200, upload(self.uid(), raw))
        if (m := re.fullmatch(rf"/api/logo/({SYM})", path)) and method == "POST":
            self.uid()
            if len(raw) > market.MAX_LOGO or not market.image_type(raw):
                raise Bad("Logo PNG, JPG, WEBP ya ICO ho aur 300 KB se chota.")
            with Db() as c:
                c.execute("insert or replace into logos values(?,?)", (m[1], raw))
            return self.send(200, {})
        try:
            b = json.loads(raw or b"{}")
            assert isinstance(b, dict)
        except (ValueError, AssertionError):
            raise Bad("Request theek nahi.")

        if method == "POST":
            if path == "/api/users":
                return self.send(200, {}, cookie=signup(b, self.ip))
            if path == "/api/login":
                return self.send(200, {}, cookie=login(b, self.ip))
            if path == "/api/logout":
                with Db() as c:
                    c.execute("delete from sessions where token=?", (digest(self.token()),))
                return self.send(200, {}, cookie="")
            if path == "/api/refresh":
                return self.send(200, refresh(self.whose(b), bool(b.get("force"))))
            if path == "/api/extras":
                return self.send(200, extras(self.whose(b)))
            if path == "/api/admin/users":
                self.admin()
                create_user(b)
                return self.send(200, {})
            if path == "/api/admin/delete":
                self.admin()
                gone = existing(b.get("id"))
                with Db() as c:
                    delete_user(c, gone)
                return self.send(200, {})
            if path == "/api/admin/password":
                if self.admin() == existing(b.get("id")):
                    raise Bad("Apna password apne naam wale button se badlein.")
                pin = check_pin(b.get("pin"))
                with Db() as c:
                    c.execute("update users set pin=? where id=?", (pin, b["id"]))
                    c.execute("delete from sessions where user_id=?", (b["id"],))
                    c.execute("delete from fails where key=?", (f"name:#{b['id']}",))
                return self.send(200, {})
            uid = self.uid()
            if path == "/api/trades":
                manual(uid, b)
                return self.send(200, {})
            if path == "/api/dividend":
                key = (uid, str(b.get("symbol")).strip().upper(), str(b.get("closure")), check_money(b.get("per"), "Dividend"))
                with Db() as c:
                    if b.get("net") in (None, ""):
                        c.execute("delete from div_fix where user_id=? and symbol=? and closure=? and per=?", key)
                    else:
                        c.execute("insert or replace into div_fix values(?,?,?,?,?)", key + (check_money(b["net"], "Raqam"),))
                if b.get("net") and not any((d["symbol"], d["closure"]) == key[1:3] for d in view(uid)["dividends"]):
                    with Db() as c:
                        c.execute("delete from div_fix where user_id=? and symbol=? and closure=? and per=?", key)
                    raise Bad("Us book closure se pehle ye share aap ke paas nahi tha.")
                return self.send(200, {})
            if path == "/api/settings":
                name, target = check_name(b.get("name")), check_money(b.get("target"), "SIP target")
                tax = check_money(b.get("tax"), "Dividend tax")
                if tax > 100:
                    raise Bad("Dividend tax 0 se 100 ke darmiyan ho.")
                email = check_email(b.get("email"))
                try:
                    with Db() as c:
                        old = c.execute("select name from users where id=?", (uid,)).fetchone()[0]
                        if name != old:
                            new_name(name)
                            if is_admin(name) != is_admin(old):
                                raise Bad("Admin account ka naam nahi badal sakta." if is_admin(old) else "Ye naam istemal nahi ho sakta.")
                        c.execute("update users set name=?, target=?, tax=? where id=?", (name, target, tax, uid))
                        if PUBLIC and "email" in b:
                            c.execute("update users set email=? where id=?", (email, uid))
                        if b.get("removePin") and not PUBLIC:
                            c.execute("update users set pin=null where id=?", (uid,))
                        elif b.get("pin"):
                            c.execute("update users set pin=? where id=?", (check_pin(b["pin"]), uid))
                            c.execute("delete from sessions where user_id=? and token<>?", (uid, digest(self.token())))
                except sqlite3.IntegrityError as e:
                    raise taken(e)
                return self.send(200, {})
        if method == "DELETE":
            uid = self.uid()
            with Db() as c:
                if m := re.fullmatch(r"/api/trades/(\d+)", path):
                    c.execute("delete from trades where id=? and user_id=? and memo is null", (int(m[1]), uid))
                    return self.send(200, {})
                if m := re.fullmatch(r"/api/memo/(\d{6}/[A-Z0-9]+)", path):
                    c.execute("delete from trades where memo=? and user_id=?", (m[1], uid))
                    forget_client(c, uid)
                    return self.send(200, {})
                if path == "/api/user":
                    delete_user(c, uid)
                    return self.send(200, {}, cookie="")
        raise Bad("Nahi mila", 404)


TOO_BIG = json.dumps(dict(error="File bohat bari hai (3 MB tak).")).encode()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "PSXPortfolio", ""
    # Kept-open connections: with one per request, about 1 in 40 answers got stuck on the way to the browser on this PC.
    protocol_version, timeout = "HTTP/1.1", 60

    def log_message(self, *a):
        pass

    def handle_all(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
                code, head, body = 403, [("Content-Length", "0")], b""
                self.close_connection = True
            elif not 0 <= size <= MAX_BODY:
                code, head, body = 413, [("Content-Type", "application/json"), ("Content-Length", str(len(TOO_BIG)))], TOO_BIG
                self.close_connection = True
            else:
                code, head, body = Request(self.command, self.path, self.headers.get("Cookie", ""), self.headers.get("X-App"),
                                           self.rfile.read(size), self.client_address[0]).run()
            self.send_response(code)
            for k, v in head:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, ValueError):
            self.close_connection = True

    do_GET = do_POST = do_DELETE = handle_all


def wsgi(env, start):
    """Entry point for a web host. HTTPS is required: the login cookie is never sent over plain http."""
    on_vercel = bool(os.environ.get("VERCEL"))
    if on_vercel and not (store.URL and store.TOKEN):
        start("500 Internal Server Error", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"TURSO_DATABASE_URL aur TURSO_AUTH_TOKEN Vercel ki Environment Variables mein set karein, phir Redeploy karein."]
    if not READY:
        try:
            setup()
        except (OSError, sqlite3.Error, RuntimeError) as e:
            print("Database error:", repr(e), file=sys.stderr)
            start("500 Internal Server Error", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Database se rabta nahi hua. TURSO_DATABASE_URL aur TURSO_AUTH_TOKEN check karein."]
        READY.append(1)
    # On Vercel the visitor address is in this header. Guessing is also limited per account, whatever the address.
    ip = (on_vercel and env.get("HTTP_X_REAL_IP")) or env.get("REMOTE_ADDR") or ""
    path = env.get("PATH_INFO") or "/"
    try:
        size = int(env.get("CONTENT_LENGTH") or 0)
    except ValueError:
        size = -1
    if not 0 <= size <= MAX_BODY:
        code, head, body = 413, [("Content-Type", "application/json"), ("Content-Length", str(len(TOO_BIG)))], TOO_BIG
    else:
        raw = env["wsgi.input"].read(size) if size else b""
        code, head, body = Request(env["REQUEST_METHOD"], path, env.get("HTTP_COOKIE", ""), env.get("HTTP_X_APP"),
                                   raw, ip).run()
    start(f"{code} {HTTPStatus(code).phrase}", head)
    return [body]


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def main():
    global PUBLIC
    PUBLIC = False
    setup()
    url = f"http://127.0.0.1:{PORT}"
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print("App pehle se chal rahi hai:", url)
        webbrowser.open(url)
        return
    print("PSX Portfolio chal rahi hai:", url, "\nBand karne ke liye ye window band kar dein.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
