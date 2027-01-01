"""The internet version, called the way a web host calls it."""
import io, json, os, sqlite3, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.setdefault("PSX_DATA", tempfile.mkdtemp())
import app, market, store


def call(method, path, body=None, cookie="", ip="9.9.9.9", xapp="psx", size=None):
    raw = body if isinstance(body, bytes) else json.dumps(body or {}).encode() if method != "GET" else b""
    got = {}
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(size or len(raw)), "wsgi.input": io.BytesIO(raw),
           "HTTP_COOKIE": cookie, "REMOTE_ADDR": ip}
    if xapp: env["HTTP_X_APP"] = xapp
    out = b"".join(app.wsgi(env, lambda s, h: got.update(code=int(s[:3]), head=dict(h))))
    return got["code"], got["head"], out


class Public(unittest.TestCase):
    def setUp(self):
        self.old = app.PUBLIC, app.INVITE, app.DATA
        app.PUBLIC, app.INVITE, app.DATA = True, "secret-code", Path(tempfile.mkdtemp())
        app.READY.clear()

    def tearDown(self):
        app.PUBLIC, app.INVITE, app.DATA = self.old

    def join(self, name, ip="9.9.9.9"):
        code, head, _ = call("POST", "/api/users", dict(name=name, pin="long password 1", invite="secret-code"), ip=ip)
        self.assertEqual(code, 200)
        self.assertIn("Secure", head["Set-Cookie"])
        return head["Set-Cookie"].split(";")[0]

    def test_signup_needs_invite_and_strong_password(self):
        for b in (dict(name="A", pin="long password 1"), dict(name="A", pin="1234", invite="secret-code"), dict(name="A", invite="secret-code")):
            self.assertIn(call("POST", "/api/users", b)[0], (400, 403))
        app.INVITE = ""
        self.assertEqual(call("POST", "/api/users", dict(name="A", pin="long password 1", invite=""))[0], 403)

    def test_invite_guessing_is_limited(self):
        codes = [call("POST", "/api/users", dict(name="A", pin="long password 1", invite="x"))[0] for _ in range(6)]
        self.assertEqual(codes, [403] * 5 + [429])

    def test_names_do_not_leak_and_login_is_limited(self):
        self.join("Ali")
        self.assertEqual(json.loads(call("GET", "/api/users")[2])["users"], [])
        a = call("POST", "/api/login", dict(name="Ali", pin="wrong"))
        b = call("POST", "/api/login", dict(name="Nobody", pin="wrong"))
        self.assertEqual((a[0], a[2]), (b[0], b[2]))
        self.assertEqual(call("POST", "/api/login", dict(id=1))[0], 403)
        for _ in range(4): call("POST", "/api/login", dict(name="Ali", pin="wrong"))
        self.assertEqual(call("POST", "/api/login", dict(name="Ali", pin="long password 1"))[0], 429)
        self.assertEqual(call("POST", "/api/login", dict(name="ali", pin="long password 1"), ip="8.8.8.8")[0], 200)

    def test_one_account_from_many_addresses(self):
        self.join("Ali")
        codes = [call("POST", "/api/login", dict(name=" ALI", pin="x"), ip=f"1.1.1.{i}")[0] for i in range(31)]
        self.assertEqual((codes[0], codes[29], codes[30]), (403, 403, 429))

    def test_follows_the_wsgi_rules(self):
        from wsgiref.util import setup_testing_defaults
        from wsgiref.validate import validator
        env = {"QUERY_STRING": ""}; setup_testing_defaults(env)
        r = validator(app.wsgi)(env, lambda s, h, e=None: self.assertEqual(s, "200 OK"))
        self.assertIn(b"PSX Portfolio", b"".join(r)); r.close()

    def test_users_are_separate(self):
        a, b = self.join("Ali"), self.join("Bina")
        row = dict(date="2026-05-05", symbol="FFC", side="BUY", qty=5, rate=100)
        self.assertEqual(call("POST", "/api/trades", row, a)[0], 200)
        tid = json.loads(call("GET", "/api/portfolio", cookie=a)[2])["trades"][0]["id"]
        call("DELETE", f"/api/trades/{tid}", cookie=b)
        self.assertEqual(len(json.loads(call("GET", "/api/portfolio", cookie=a)[2])["trades"]), 1)
        self.assertEqual(json.loads(call("GET", "/api/portfolio", cookie=b)[2])["trades"], [])

    def test_closed_without_login(self):
        for m, p in (("GET", "/api/portfolio"), ("GET", "/api/companies"), ("POST", "/api/upload"), ("POST", "/api/refresh"),
                     ("POST", "/api/logo/FFC"), ("DELETE", "/api/user"), ("POST", "/api/dividend"), ("POST", "/api/settings")):
            self.assertEqual(call(m, p)[0], 401, p)
        for p in ("/data/portfolio.db", "/app.py", "/logo/../portfolio.db", "/../app.py"):
            self.assertEqual(call("GET", p)[0], 404)

    def test_other_sites_big_files_and_logout(self):
        c = self.join("Ali")
        self.assertEqual(call("DELETE", "/api/user", cookie=c, xapp=None)[0], 403)
        self.assertEqual(call("POST", "/api/upload", b"", c, size=9_000_000)[0], 413)
        self.assertEqual(call("POST", "/api/settings", dict(name="Ali", removePin=True), c)[0], 200)
        self.assertEqual(call("POST", "/api/login", dict(name="Ali", pin=""))[0], 403)
        call("POST", "/api/logout", cookie=c)
        self.assertEqual(call("GET", "/api/portfolio", cookie=c)[0], 401)


class FakeTurso(BaseHTTPRequestHandler):
    """Speaks Turso's documented /v2/pipeline format on top of a SQLite file."""
    protocol_version = "HTTP/1.1"
    streams, count, delay, calls = {}, 0, 0, 0

    def log_message(self, *a): pass

    def do_POST(self):
        cls, q = FakeTurso, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/v2/pipeline" and self.headers["Authorization"] == "Bearer tok"
        time.sleep(cls.delay); cls.calls += 1
        con = cls.streams.pop(q["baton"]) if q["baton"] else sqlite3.connect(cls.file, isolation_level=None, check_same_thread=False, timeout=5)
        out, closed = [], False
        for r in q["requests"]:
            try:
                res = dict(type=r["type"])
                if r["type"] == "close": con.close(); closed = True
                elif r["type"] == "sequence": con.executescript(r["sql"])
                else:
                    cur = con.execute(r["stmt"]["sql"], [store.decode(a) for a in r["stmt"]["args"]])
                    rows = [[store.encode(v) for v in row] for row in cur.fetchall()]
                    res["result"] = dict(cols=[dict(name=d[0]) for d in cur.description or []], rows=rows, affected_row_count=0,
                                         last_insert_rowid=str(cur.lastrowid) if cur.lastrowid else None)
                out.append(dict(type="ok", response=res))
            except sqlite3.Error as e:
                out.append(dict(type="error", error=dict(message="SQLite error: " + str(e))))
        baton = None
        if not closed:
            cls.count += 1; baton = f"b{cls.count}"; cls.streams[baton] = con
        body = json.dumps(dict(baton=baton, base_url=None, results=out)).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)


class PublicOnTurso(Public):
    """Every test above again, with the online database."""
    def setUp(self):
        super().setUp()
        FakeTurso.file = str(app.DATA / "turso.db")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeTurso)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, args=(.02,), daemon=True).start()
        store.URL, store.TOKEN = f"http://127.0.0.1:{self.srv.server_port}", "tok"

    def tearDown(self):
        store.URL = store.TOKEN = ""
        FakeTurso.delay = 0
        while store.IDLE: store.IDLE.pop()[1].close()
        self.srv.shutdown(); self.srv.server_close()
        self.assertFalse(FakeTurso.streams, "a database connection was left open")
        super().tearDown()

    def test_far_away_database(self):
        """Render in Singapore, database in Sydney: few round trips, and no transaction near Turso's 5 second limit."""
        c, real = self.join("Ali"), market.stock
        for i in range(12):
            self.assertEqual(call("POST", "/api/trades", dict(date="2026-05-05", symbol=f"S{i}", side="BUY", qty=5, rate=100), c)[0], 200)
        market.stock = lambda s: dict(price=5.0, change=1.0, pct=1.0, name=s, sector=None, shariah=False, asof="", site=None,
                                      closes={f"2026-{m:02}-{d:02}": 1.5 for m in range(1, 11) for d in range(1, 26)}, dividends=[["2026-06-01", 2.0]])
        FakeTurso.delay = .1
        try:
            for method, path, most in (("POST", "/api/refresh", 7), ("GET", "/api/portfolio", 2)):
                FakeTurso.calls, t = 0, time.time()
                code, _, body = call(method, path, cookie=c)
                self.assertEqual(code, 200)
                self.assertLessEqual(FakeTurso.calls, most, path)
                self.assertLess(time.time() - t, 3, path)
        finally:
            market.stock = real
        v = json.loads(body)
        self.assertEqual((len(v["holdings"]), len(v["closes"]["S3"]), len(v["dividends"])), (12, 250, 12))

    def test_closed_idle_connection_is_replaced(self):
        c = self.join("Ali")
        self.assertTrue(store.IDLE)
        for _, h in store.IDLE: h.sock.shutdown(2)
        self.assertEqual(call("GET", "/api/portfolio", cookie=c)[0], 200)

    def test_pdfs_bulk_rows_and_undo(self):
        c = self.join("Ali")
        for f in sorted((Path.home() / "Desktop" / "AKd").glob("*.pdf")):
            self.assertEqual(call("POST", "/api/upload", f.read_bytes(), c)[0], 200)
        with app.Db() as db:
            db.executemany("insert or replace into closes values(?,?,?)", [("X", f"d{i:04}", i / 2) for i in range(950)])
            self.assertEqual(db.execute("select count(*), max(close) from closes").fetchone()[:], (950, 474.5))
            db.execute("insert into logos values(?,?)", ("FFC", b"\x89PNG\x00\xff"))
        with self.assertRaises(ZeroDivisionError):
            with app.Db() as db:
                db.execute("delete from closes"); 1 / 0
        with app.Db() as db:
            self.assertEqual(db.execute("select count(*) as n from closes").fetchone()["n"], 950)
        self.assertEqual(call("GET", "/logo/FFC", cookie=c)[2], b"\x89PNG\x00\xff")
        self.assertEqual(call("POST", "/api/users", dict(name="ali", pin="long password 1", invite="secret-code"))[0], 400)
        self.assertEqual(call("DELETE", "/api/user", cookie=c)[0], 200)
        with app.Db() as db:
            self.assertEqual(db.execute("select count(*) from trades").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
