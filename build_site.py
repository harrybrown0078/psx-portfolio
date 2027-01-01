"""Build the GitHub Pages version into _site: the page, the Python files it runs in the browser, and the prices.

python build_site.py full   every index stock page (history, dividends, logos) and all prices
python build_site.py quick  all prices only; history is carried over from the last published version
PREVIOUS=<url or folder> says where that last version is."""
import json, os, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import market

ROOT, OUT = Path(__file__).parent, Path(os.environ.get("SITE_OUT", "_site"))
PREVIOUS = os.environ.get("PREVIOUS", "").rstrip("/")
CODE = ("app.py", "akd_pdf.py", "market.py", "portfolio.py", "store.py", "pbkdf2.py")


def old(name):
    try:
        if PREVIOUS.startswith("https://"):
            return market.get(f"{PREVIOUS}/data/{name}")[0]
        return (Path(PREVIOUS) / "data" / name).read_bytes() if PREVIOUS else None
    except OSError:
        return None


def old_json(name, default):
    try:
        return json.loads(old(name) or b"null") or default
    except ValueError:
        return default


def wanted():
    syms = set()
    for index in ("KSE100", "KMI30"):
        syms |= set(market.index_symbols(index))
    extra = (ROOT / "symbols.txt").read_text("utf8").split("\n")
    return sorted(syms | {l.strip().upper() for l in extra if l.strip() and not l.startswith("#")})


def details(sym):
    """One stock page, politely: at most 3 at a time with a pause after each."""
    try:
        return sym, market.stock(sym)
    except market.MarketError as e:
        return sym, str(e)
    finally:
        time.sleep(.3)


def main(mode):
    data = OUT / "data"
    shutil.rmtree(OUT, ignore_errors=True)
    for d in ("py", "data/h", "data/logo"):
        (OUT / d).mkdir(parents=True)
    page = (ROOT / "web/index.html").read_text("utf8")
    (OUT / "index.html").write_text(page.replace('<script src="app.js">', '<script src="browser.js"></script>\n<script src="app.js">'), "utf8")
    for f in ("app.js", "style.css", "browser.js"):
        shutil.copy(ROOT / "web" / f, OUT)
    for f in CODE:
        shutil.copy(ROOT / f, OUT / "py")
    wheel = next((ROOT / "vendor").glob("pypdf-*.whl"))
    shutil.copy(wheel, OUT / "py" / "pypdf.zip")
    (OUT / ".nojekyll").touch()

    last = old_json("prices.json", dict(stocks={}, detail=[], logos=[], asof=""))
    stocks, asof = last["stocks"], last["asof"]
    try:
        stocks.update(market.quotes())
        fresh = True
    except OSError as e:
        fresh = False
        print("Price list failed:", e)
    detail, logos, failed = {}, {}, []
    if mode == "full" or not last["detail"]:
        with ThreadPoolExecutor(3) as pool:
            for sym, q in pool.map(details, wanted()):
                if isinstance(q, str):
                    failed.append(q)
                    continue
                asof = q.pop("asof") or asof
                stocks[sym] = {k: q.pop(k) for k in ("price", "change", "pct", "name", "shariah")}
                detail[sym] = q
        known = set(last["logos"])
        todo = [(s, q["site"]) for s, q in detail.items() if q["site"] and s not in known]
        with ThreadPoolExecutor(8) as pool:
            logos = {s: b for s, b in pool.map(lambda t: (t[0], market.logo(t[1])), todo) if b}
    elif fresh:
        try:
            asof = market.stock("FFC")["asof"] or asof
        except market.MarketError:
            pass
    if not stocks:
        sys.exit("No prices at all: nothing to publish.")

    def keep(name):
        b = old(name)
        if b:
            (data / name).write_bytes(b)
        return bool(b)

    with ThreadPoolExecutor(8) as pool:
        kept = [s for s, ok in pool.map(lambda s: (s, keep(f"h/{s}.json")), [s for s in last["detail"] if s not in detail]) if ok]
        kept_logos = [s for s, ok in pool.map(lambda s: (s, keep(f"logo/{s}")), last["logos"]) if ok]
    for s, q in detail.items():
        (data / "h" / f"{s}.json").write_text(json.dumps(q, separators=(",", ":")), "utf8")
    for s, b in logos.items():
        (data / "logo" / s).write_bytes(b)
    ok = fresh or detail
    (data / "prices.json").write_text(json.dumps(dict(
        updated=time.time() if ok else last.get("updated", 0), asof=asof, stocks=stocks,
        detail=sorted([*detail, *kept]), logos=sorted([*logos, *kept_logos])), separators=(",", ":")), "utf8")
    print(f"{len(stocks)} prices, {len(detail)} new + {len(kept)} kept histories, {len(logos)} new + {len(kept_logos)} kept logos,"
          f" {len(failed)} failed", failed[:3], asof.encode("ascii", "replace").decode())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "full")
