"""Prices from the user's own site, sharespk.com. It has no JSON API, so the public pages are read."""
import html, http.client, json, re, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime

BASE = "https://sharespk.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (PSX-Portfolio local app)"}
MAX_LOGO = 300_000


class MarketError(Exception):
    pass


def get(url, limit=5_000_000, timeout=25):
    url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
            return r.read(limit), r.url
    except http.client.HTTPException as e:
        raise OSError(repr(e))


def clean(s):
    s = re.sub(r"<!--.*?-->|<[^>]+>", " ", s, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_dividends(page):
    """Cash payouts as [book closure start, rupees per share]. The closure year is worked out from the
    announcement date, because the year printed with the closure is sometimes wrong."""
    out = {}
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [clean(c) for c in re.findall(r"<td.*?</td>", row, re.S)]
        if len(cells) != 4 or not cells[1].startswith("Cash"):
            continue
        pay, close = re.search(r"Rs ([\d,.]+) per share", cells[2]), re.match(r"([A-Z][a-z]{2}) (\d{1,2})", cells[3])
        try:
            said = datetime.strptime(cells[0], "%b %d, %Y").date()
            start = datetime.strptime(f"{close[1]} {close[2]} {said.year}", "%b %d %Y").date()
            if start < said:
                start = date(said.year + 1, start.month, start.day)
            out[start.isoformat(), float(pay[1].replace(",", ""))] = 1
        except (ValueError, TypeError):
            continue
    return [list(k) for k in sorted(out)]


def parse_stock(page, symbol):
    i = page.find('aria-label="Quote"')
    head = page[i:i + 9000] if i > 0 else ""
    price = re.search(r"text-3xl[^>]*>\s*([\d,]+(?:\.\d+)?)\s*<", head)
    move = re.search(r"<span>\s*([+\-−]?[\d,.]+)\s*</span>\s*<span[^>]*>\s*([+\-−]?[\d,.]+)%", head)
    name = re.search(r"</h1>.*?<p[^>]*>(.*?)</p>", head, re.S)
    sector = re.search(r'/sectors/[^"]+"[^>]*>(.*?)</a>', head, re.S)
    status = re.search(r"Market (?:open|closed).*?</span>", head, re.S | re.I)
    closes, j = {}, page.find('{"series":{"time"')
    if j > 0:
        try:
            s = json.JSONDecoder().raw_decode(page[j:])[0]["series"]
            closes = {d: float(c) for d, c in zip(s["time"], s["close"]) if c}
        except (ValueError, KeyError, TypeError):
            pass
    n = lambda s: float(s.replace(",", "").replace("−", "-"))
    value = n(price[1]) if price else closes.get(max(closes)) if closes else None
    if not value:
        raise MarketError(f"{symbol} ki price page par nahi mili")
    site = next((u for u in re.findall(r'href="(https://[^"]+)"', page)
                 if not re.search(r"sharespk|google|gstatic|psx\.com\.pk|facebook|whatsapp|twitter|x\.com", u)), None)
    return dict(price=value, change=n(move[1]) if move else None, pct=n(move[2]) if move else None,
                name=clean(name[1]) if name else symbol, sector=clean(sector[1]).title() if sector else None,
                shariah="Shariah compliant" in head, asof=clean(status[0]) if status else None,
                site=site, closes=closes, dividends=parse_dividends(page))


def stock(symbol):
    try:
        page, _ = get(f"{BASE}/stocks/{urllib.parse.quote(symbol)}")
    except urllib.error.HTTPError as e:
        raise MarketError(f"{symbol} sharespk.com par nahi mila" if e.code == 404 else f"sharespk.com error {e.code}")
    except OSError:
        raise MarketError("sharespk.com se rabta nahi hua")
    return parse_stock(page.decode("utf8", "replace"), symbol)


def parse_list(page):
    return [(s, html.unescape(n)) for s, n in
            re.findall(r'/stocks/([A-Z0-9.\-]+)" class="sym">.*?title="([^"]+)">\s*[^<]*</div>\s*</td>', page, re.S)]


def parse_quotes(page):
    """{symbol: name, price, change, pct, shariah} from one page of the market table."""
    out, n = {}, lambda s: float(s.replace(",", "").replace("−", "-"))
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        sym = re.search(r'/stocks/([A-Z0-9.\-]+)" class="sym"', row)
        cells = [clean(c) for c in re.findall(r"<td.*?</td>", row, re.S)]
        if not sym or len(cells) < 3 or not re.fullmatch(r"[\d,.]+", cells[1]):
            continue
        name = re.search(r'truncate[^>]*title="([^"]+)"', row)
        move = re.fullmatch(r"([+\-−]?[\d,.]+)%\s*([+\-−]?[\d,.]+)", cells[2])
        out[sym[1]] = dict(name=html.unescape(name[1]) if name else sym[1], price=n(cells[1]), pct=n(move[1]) if move else None,
                           change=n(move[2]) if move else None, shariah="Shariah compliant" in row)
    return out


def quotes():
    out, page = {}, 1
    while page <= 20:
        new = {s: q for s, q in parse_quotes(get(f"{BASE}/market?page={page}")[0].decode("utf8", "replace")).items() if s not in out}
        if not new:
            break
        out.update(new)
        page += 1
    return out


def index_symbols(index):
    page = get(f"{BASE}/indices/{index}")[0].decode("utf8", "replace")
    return set(re.findall(r'/stocks/([A-Z0-9.\-]+)"', page[page.find("<main"):]))


def companies():
    out, n = {}, 1
    while n <= 20:
        page = get(f"{BASE}/market?page={n}")[0].decode("utf8", "replace")
        new = [r for r in parse_list(page) if r[0] not in out]
        if not new:
            break
        out.update(new)
        n += 1
    return sorted(out.items())


def image_type(b):
    if b.startswith(b"\x89PNG"): return "image/png"
    if b.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if b.startswith(b"\0\0\1\0"): return "image/x-icon"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "image/webp"
    return None


def logo(site):
    """The icon a company publishes on its own website, or None. A site that refuses is left alone."""
    try:
        page, base = get(site, 400_000, 8)
        tags = [t for t in re.findall(r"<link[^>]+>", page.decode("utf8", "ignore")) if re.search(r"rel=[\"'][^\"']*icon", t)]
        tags.sort(key=lambda t: "apple-touch" not in t)
        for t in tags[:4]:
            m = re.search(r"href=[\"']([^\"']+)", t)
            url = urllib.parse.urljoin(base, html.unescape(m[1])) if m else ""
            if url.startswith("https://"):
                b, _ = get(url, MAX_LOGO + 1, 8)
                if len(b) <= MAX_LOGO and image_type(b):
                    return b
    except (OSError, ValueError):
        pass
    return None
