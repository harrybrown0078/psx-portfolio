"""python -m unittest discover tests   (no internet needed; real PDFs are used if the Desktop/AKd folder exists)"""
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["PSX_DATA"] = tempfile.mkdtemp()
import akd_pdf, app, market, portfolio
app.PUBLIC = False

PDFS = sorted((Path.home() / "Desktop" / "AKd").glob("*.pdf"))


def t(i, d, side, qty, rate, fee=0, sym="FFC"):
    return dict(id=i, date=d, symbol=sym, side=side, qty=qty, rate=rate, charges=fee,
                amount=qty * rate + (fee if side == "BUY" else -fee))


class Maths(unittest.TestCase):
    def test_profit_per_purchase(self):
        s = portfolio.summary([t(1, "2026-01-01", "BUY", 20, 100, 10), t(2, "2026-02-01", "BUY", 10, 130)],
                              {"FFC": dict(price=120, change=2)}, "2026-03-05")
        a, b = s["holdings"][0]["lots"]
        self.assertAlmostEqual(a["pl"], 390)
        self.assertAlmostEqual(b["pl"], -100)
        self.assertAlmostEqual(s["totals"]["net"], 290)
        self.assertAlmostEqual(s["totals"]["day"], 60)
        self.assertEqual([m["bought"] for m in s["months"]], [2010, 1300, 0])

    def test_sale_uses_oldest_first(self):
        s = portfolio.summary([t(1, "2026-01-01", "BUY", 20, 100), t(2, "2026-02-01", "BUY", 10, 130),
                               t(3, "2026-02-02", "SELL", 25, 140)], {"FFC": dict(price=120)}, "2026-02-05")
        self.assertAlmostEqual(s["realised"][0]["pl"], 25 * 140 - 2000 - 650)
        self.assertEqual(s["holdings"][0]["qty"], 5)
        self.assertAlmostEqual(s["totals"]["unrealised"], 600 - 650)

    def test_missing_price_and_oversold_are_flagged(self):
        s = portfolio.summary([t(1, "2026-01-01", "BUY", 5, 10), t(2, "2026-01-02", "SELL", 3, 10, sym="OGDC")], {}, "2026-01-05")
        self.assertEqual((s["unpriced"], s["oversold"], s["totals"]["net"]), (["FFC"], {"OGDC": 3}, 0))

    def test_history(self):
        h = portfolio.history([t(1, "2026-01-02", "BUY", 10, 10), t(2, "2026-01-04", "SELL", 5, 12)],
                              {"FFC": {"2026-01-01": 9, "2026-01-02": 11, "2026-01-04": 12}})
        self.assertEqual(h, [["2026-01-02", 110, 100], ["2026-01-04", 60, 50]])


class Dividends(unittest.TestCase):
    CAL = ["2026-03-04", "2026-03-05", "2026-03-06", "2026-03-09", "2026-03-10"]

    def one(self, trades, closure="2026-03-09", today="2026-04-01", fixes={}):
        return portfolio.dividends(trades, {"FFC": [[closure, 8.5]]}, self.CAL, 15, fixes, today)

    def test_only_settled_shares_count(self):
        self.assertEqual(self.one([t(1, "2026-03-06", "BUY", 10, 1)]), [])  # settles on closure day: too late
        d = self.one([t(1, "2026-03-05", "BUY", 10, 1), t(2, "2026-03-06", "SELL", 4, 1)])[0]
        self.assertEqual((d["qty"], d["gross"], d["net"]), (10, 85, 72.25))

    def test_two_day_settlement_before_change_and_weekend(self):
        self.assertEqual(portfolio.settled("2026-02-05", []), "2026-02-09")
        self.assertEqual(portfolio.settled("2026-12-31", self.CAL), "2027-01-01")
        self.assertEqual(portfolio.settled("2026-03-06", self.CAL), "2026-03-09")

    def test_profit_includes_dividend_but_not_upcoming(self):
        tr = [t(1, "2026-03-04", "BUY", 10, 100), t(2, "2026-03-20", "SELL", 4, 100)]
        s = portfolio.summary(tr, {"FFC": dict(price=100)}, "2026-04-01", self.one(tr))
        self.assertAlmostEqual(s["totals"]["net"], 72.25)
        self.assertAlmostEqual(s["holdings"][0]["pl"], 72.25 * .6)
        s = portfolio.summary(tr, {"FFC": dict(price=100)}, "2026-03-05", self.one(tr, today="2026-03-05"))
        self.assertEqual(s["totals"]["net"], 0)

    def test_real_amount_wins(self):
        self.assertEqual(self.one([t(1, "2026-03-04", "BUY", 10, 1)], fixes={("FFC", "2026-03-09", 8.5): 70})[0]["net"], 70)

    def test_parse(self):
        row = lambda a, k, p, c: f"<tr><td>{a}</td><td><span>{k}</span></td><td><b>85%</b><div>{p}</div></td><td>{c}</td></tr>"
        page = (row("Feb 24, 2026", "Cash", "Rs 5.00 per share", "Mar 9 – Mar 11, 2025") +  # wrong year on the site
                row("Dec 18, 2025", "Cash", "Rs 0.63 per share", "Dec 30 – Jan 1, 2026") +
                row("Dec 18, 2025", "Cash", "Rs 2 per share", "Jan 5 – Jan 7, 2026") +
                row("Dec 18, 2025", "Bonus", "10%", "Jan 5 – Jan 7, 2026"))
        self.assertEqual(market.parse_dividends(page), [["2025-12-30", .63], ["2026-01-05", 2.0], ["2026-03-09", 5.0]])


class Pbkdf2(unittest.TestCase):
    def test_same_as_hashlib(self):
        import hashlib, pbkdf2
        for pw, salt, n in ((b"1234", b"s" * 16, 1), (b"", b"", 3), (b"x" * 64, b"ab", 50), (b"y" * 90, bytes(range(16)), 1000)):
            self.assertEqual(pbkdf2.pbkdf2_hmac("sha256", pw, salt, n), hashlib.pbkdf2_hmac("sha256", pw, salt, n))


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.setup()

    def user(self, name, pin=None):
        with app.Db() as c:
            return c.execute("insert into users(name,pin) values(?,?)", (name, app.check_pin(pin))).lastrowid

    def test_pin(self):
        u = self.user("pin", "1234")
        go = lambda pin: app.login(dict(id=u, pin=pin), "1.1.1.1")
        self.assertEqual(app.session_user(go("1234")), u)
        for _ in range(5):
            with self.assertRaises(app.Bad): go("0000")
        with self.assertRaises(app.Bad) as e: go("1234")
        self.assertEqual(e.exception.code, 429)

    def test_old_database_is_backed_up_and_upgraded(self):
        import sqlite3
        old, app.DATA = app.DATA, Path(tempfile.mkdtemp())
        try:
            con = sqlite3.connect(app.DATA / "portfolio.db")
            con.executescript("create table users(id integer primary key, name text, pin text, client text, target real); insert into users values(1,'Me',null,null,5);")
            con.close()
            (app.DATA / 'logos').mkdir()
            (app.DATA / 'logos' / 'FFC').write_bytes(b'img')
            app.setup(); app.setup()
            with app.Db() as c: self.assertEqual(c.execute('select image from logos').fetchone()[0], b'img')
            self.assertEqual(app.view(1)["user"]["tax"], 15)
            self.assertTrue((app.DATA / "portfolio-backup.db").exists())
        finally:
            app.DATA = old

    def test_cannot_sell_more_than_held(self):
        u = self.user("sell")
        row = dict(date="2026-01-05", symbol="ffc", side="BUY", qty="10", rate="100", charges="1")
        app.manual(u, row)
        for bad in (dict(row, side="SELL", qty="11"), dict(row, side="SELL", date="2026-01-04"),
                    dict(row, qty="1.5"), dict(row, rate="nan"), dict(row, date="2999-01-01"), dict(row, symbol="<b>")):
            with self.assertRaises(app.Bad): app.manual(u, bad)
        self.assertEqual(len(app.view(u)["trades"]), 1)

    @unittest.skipUnless(PDFS, "no AKD PDFs here")
    def test_real_pdfs(self):
        u = self.user("pdf")
        res = [app.upload(u, f.read_bytes()) for f in PDFS]
        self.assertFalse(any(r["duplicate"] for r in res))
        self.assertTrue(app.upload(u, PDFS[0].read_bytes())["duplicate"])
        v = app.view(u)
        want = {}
        for x in (x for r in res for x in r["trades"]):
            want[x["symbol"]] = want.get(x["symbol"], 0) + (x["qty"] if x["side"] == "BUY" else -x["qty"])
        self.assertEqual({h["symbol"]: h["qty"] for h in v["holdings"]}, {s: n for s, n in want.items() if n})
        self.assertEqual(v["oversold"], {})
        with app.Db() as c:
            c.execute("update users set client='OTHER' where id=?", (u,))
        with self.assertRaises(app.Bad): app.upload(u, PDFS[0].read_bytes())

    def test_scrambled_cells(self):
        self.assertEqual(akd_pdf.split("0.00Ready 16 652.08 40.6800 BOP"), ([40.68], [0.0, 652.08], [16], ["Ready", "BOP"]))

    def test_not_a_pdf(self):
        for b in (b"hello", b"%PDF-1.4 broken"):
            with self.assertRaises(akd_pdf.PdfError): akd_pdf.parse(b)


class Market(unittest.TestCase):
    PAGE = '''<section aria-label="Quote"><h1>FFC</h1><span title="Shariah compliant: x"></span><a href="https://sharespk.com/sectors/f" class="c">FERT</a>
      <p class="x">Fauji &amp; Co</p><div class="text-3xl">1,575.71<span>PKR</span></div><span>-2.12</span> <span class="c">-0.37%</span>
      <span>Market closed<!--[x]--> · Dec 31</span></section><script>{"series":{"time":["2026-12-31"],"close":[575.7]}}</script>'''

    def test_stock(self):
        q = market.parse_stock(self.PAGE, "FFC")
        self.assertEqual((q["price"], q["change"], q["pct"], q["name"], q["shariah"]), (1575.71, -2.12, -0.37, "Fauji & Co", True))
        with self.assertRaises(market.MarketError): market.parse_stock("<html>changed</html>", "FFC")


    def test_price_table(self):
        row = lambda s, p, m: f'''<tr><td><a href="https://sharespk.com/stocks/{s}" class="sym">{s}</a><div class="truncate" title="A &amp; B">A</div></td>
          <td class="num">{p}</td><td><span>{m[0]}%</span><div>{m[1]}</div></td></tr>'''
        q = market.parse_quotes("<tr><th>x</th></tr>" + row("FFC", "1,575.71", ("-1.11", "-0.21")) + row("NEW", "–", ("", "")))
        self.assertEqual(q, {"FFC": dict(name="A & B", price=1575.71, pct=-1.11, change=-.21, shariah=False)})


class Build(unittest.TestCase):
    """The GitHub Pages build, without internet."""
    def test_keeps_old_prices_when_a_source_fails(self):
        import build_site as b, contextlib, io, json
        was = b.market.quotes, b.market.stock, b.market.logo, b.wanted, b.OUT, b.PREVIOUS, b.time.sleep
        tmp, stock = Path(tempfile.mkdtemp()), dict(price=5.0, change=1.0, pct=1.0, name="F", shariah=True, sector="X", asof="Dec 31",
                                                    site="https://x", closes={"2026-12-31": 5.0}, dividends=[])
        def fail(*a): raise OSError("down")
        def refuse(s): raise market.MarketError(s)
        try:
            b.time.sleep = lambda s: None
            b.wanted, b.market.logo = lambda: ["FFC"], lambda u: b"img"
            b.market.quotes, b.market.stock, b.OUT = lambda: {"ZZ": dict(price=1.0)}, lambda s: dict(stock), tmp / "one"
            with contextlib.redirect_stdout(io.StringIO()):
                b.main("full")
                b.market.quotes, b.market.stock, b.PREVIOUS, b.OUT = fail, refuse, str(tmp / "one"), tmp / "two"
                b.main("full")
            one, two = (json.loads((tmp / d / "data/prices.json").read_text("utf8")) for d in ("one", "two"))
            self.assertEqual(one, two)  # including the time of the last real update
            self.assertEqual((two["detail"], two["logos"], sorted(two["stocks"])), (["FFC"], ["FFC"], ["FFC", "ZZ"]))
            self.assertTrue((tmp / "two/data/h/FFC.json").exists() and (tmp / "two/py/app.py").exists())
            self.assertIn("browser.js", (tmp / "two/index.html").read_text("utf8"))
        finally:
            b.market.quotes, b.market.stock, b.market.logo, b.wanted, b.OUT, b.PREVIOUS, b.time.sleep = was

if __name__ == "__main__":
    unittest.main()
