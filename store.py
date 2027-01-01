"""Database access. On this computer: a SQLite file. Online: Turso (hosted SQLite) over HTTPS,
used when TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are set. Both give the same small interface."""
import base64, http.client, json, os, re, sqlite3
from urllib.parse import urlsplit

URL = os.environ.get("TURSO_DATABASE_URL", "").strip()
TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
ROWS_PER_INSERT = 200
IDLE = []  # open connections kept for the next use: (base address, connection)


class Row(tuple):
    """Like sqlite3.Row: by position, by name, and dict(row)."""
    def keys(self):
        return self.cols

    def __getitem__(self, k):
        return tuple.__getitem__(self, self.cols.index(k) if isinstance(k, str) else k)


def encode(v):
    if v is None: return {"type": "null"}
    if isinstance(v, (bool, int)): return {"type": "integer", "value": str(int(v))}
    if isinstance(v, float): return {"type": "float", "value": v}
    if isinstance(v, bytes): return {"type": "blob", "base64": base64.b64encode(v).decode()}
    return {"type": "text", "value": str(v)}


def decode(v):
    kind = v["type"]
    if kind == "null": return None
    if kind == "integer": return int(v["value"])
    if kind == "float": return float(v["value"])
    if kind == "blob": return base64.b64decode(v["base64"] + "=" * (-len(v["base64"]) % 4))
    return v["value"]


class Result:
    def __init__(self, r):
        cols = [c["name"] for c in r["cols"]]
        self.rows = []
        for raw in r["rows"]:
            row = Row(decode(v) for v in raw)
            row.cols = cols
            self.rows.append(row)
        self.lastrowid = int(r["last_insert_rowid"]) if r.get("last_insert_rowid") else None

    def __iter__(self): return iter(self.rows)
    def fetchall(self): return self.rows
    def fetchone(self): return self.rows[0] if self.rows else None


class Remote:
    """One Turso transaction. It starts with the first statement and must be ended with finish()."""
    def __init__(self):
        self.baton, self.begun, self.http, self.base = None, False, None, None
        try:
            self.base, self.http = IDLE.pop()
        except IndexError:
            pass
        if self.base != URL:
            self.connect(URL)
        self.path = urlsplit(URL).path.rstrip("/") + "/v2/pipeline"

    def connect(self, url):
        u = urlsplit(url.replace("libsql://", "https://", 1))
        local = u.hostname in ("127.0.0.1", "localhost")
        if u.scheme != "https" and not local:
            raise RuntimeError("TURSO_DATABASE_URL must start with libsql:// or https://")
        if self.http:
            self.http.close()
        self.base = url
        kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        self.http, self.path = kind(u.hostname, u.port, timeout=20), u.path.rstrip("/") + "/v2/pipeline"

    def send(self, requests):
        body = json.dumps(dict(baton=self.baton, requests=requests))
        head = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}
        try:
            self.http.request("POST", self.path, body, head)
            r = self.http.getresponse()
        except (ConnectionError, http.client.HTTPException):
            # A kept connection may have been closed meanwhile. Only a first request is repeated: nothing of it was committed.
            if self.baton:
                raise
            self.connect(URL)
            self.http.request("POST", self.path, body, head)
            r = self.http.getresponse()
        text = r.read()
        if r.status != 200:
            self.baton, self.begun = None, False
            raise sqlite3.OperationalError(f"Turso answered {r.status}")
        out = json.loads(text)
        self.baton = out.get("baton")
        if out.get("base_url"):
            self.connect(out["base_url"])
        for one in out["results"]:
            if one["type"] == "error":
                msg = one["error"].get("message", "")
                raise (sqlite3.IntegrityError if "constraint" in msg.lower() else sqlite3.OperationalError)(msg)
        return [one["response"].get("result") for one in out["results"]]

    @staticmethod
    def stmt(sql, args=()):
        return {"type": "execute", "stmt": {"sql": sql, "args": [encode(a) for a in args]}}

    def run(self, requests):
        first = [] if self.begun else [self.stmt("begin")]
        self.begun = True
        return self.send(first + requests)[len(first):]

    def execute(self, sql, args=()):
        if sql == "begin immediate":
            self.begun = True
            self.send([self.stmt(sql)])
            return None
        return Result(self.run([self.stmt(sql, args)])[0])

    def executemany(self, sql, rows):
        """Rows are joined into multi-row inserts, so thousands of prices need only a few round trips."""
        self.batch(inserts(sql, rows))

    def batch(self, statements):
        """Several (sql, args) in one round trip."""
        return [Result(r) for r in self.run([self.stmt(*s) for s in statements])] if statements else []

    def executescript(self, sql):
        self.send([{"type": "sequence", "sql": sql}, {"type": "close"}])

    def finish(self, ok):
        try:
            if self.begun:
                self.send([self.stmt("commit" if ok else "rollback"), {"type": "close"}])
        except Exception:
            if ok:
                raise
            self.http.close()
        else:
            if self.base == URL and len(IDLE) < 8:
                IDLE.append((self.base, self.http))
            else:
                self.http.close()


def inserts(sql, rows):
    """One single-row insert statement and many rows -> a few multi-row statements."""
    rows = [list(r) for r in rows]
    head, group = re.fullmatch(r"(.*values)\s*(\([?,]+\))", sql, re.S).groups()
    return [(head + ",".join([group] * len(part)), [v for r in part for v in r])
            for part in (rows[i:i + ROWS_PER_INSERT] for i in range(0, len(rows), ROWS_PER_INSERT))]


def batch(con, statements):
    return con.batch(statements) if URL else [con.execute(*s) for s in statements]


def read(statements):
    """Reads only, as one snapshot. Online this is a single round trip."""
    if not URL:
        with Db() as con:
            con.execute("begin")
            return [con.execute(*s).fetchall() for s in statements]
    r, ok = Remote(), False
    try:
        out = r.send([r.stmt("begin"), *(r.stmt(*s) for s in statements), r.stmt("commit"), {"type": "close"}])
        ok = True
    finally:
        if ok:
            r.finish(True)
        else:
            r.http.close()
    return [Result(x).rows for x in out[1:-2]]


class Db:
    """with Db() as con: one transaction, closed afterwards."""
    folder = None

    def __enter__(self):
        if URL:
            self.con = Remote()
        else:
            self.con = sqlite3.connect(self.folder() / "portfolio.db", timeout=15)
            self.con.row_factory = sqlite3.Row
        return self.con

    def __exit__(self, kind, *_):
        if URL:
            self.con.finish(kind is None)
        else:
            self.con.rollback() if kind else self.con.commit()
            self.con.close()
