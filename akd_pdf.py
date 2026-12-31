"""Read an AKD Securities trade confirmation PDF. Every row and total is checked before it is accepted."""
import io, re
from datetime import datetime
from pypdf import PdfReader


class PdfError(Exception):
    pass


MONEY = re.compile(r"\d[\d,]*\.\d+")
WHOLE = re.compile(r"(?<![A-Z\d.,\-])\d[\d,]*(?![\d.,A-Z\-])")


def lines(data):
    """Text pieces grouped into printed lines (top to bottom), each sorted left to right."""
    out = []
    for page in PdfReader(io.BytesIO(data)).pages:
        rows = {}

        def visit(text, cm, tm, font, size):
            text = text.strip()
            if text:
                x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                key = next((k for k in rows if abs(k - y) <= 2.5), y)
                rows.setdefault(key, []).append((x, text))

        page.extract_text(visitor_text=visit)
        for y in sorted(rows, reverse=True):
            out.append(" ".join(t for _, t in sorted(rows[y], key=lambda p: p[0])))
    return [re.sub(r"\s+", " ", l) for l in out]


def split(line):
    """The PDF library can return cells out of order, so cells are told apart by format, not position:
    rate has 4 decimals, quantity none, money 2."""
    f = lambda x: float(x.replace(",", ""))
    dec = MONEY.findall(line)
    rest = MONEY.sub(" ", line)
    whole = [int(f(x)) for x in WHOLE.findall(rest)]
    return ([f(d) for d in dec if len(d.split(".")[1]) == 4], [f(d) for d in dec if len(d.split(".")[1]) != 4],
            whole, WHOLE.sub(" ", rest).split())


def parse(data):
    if not data.startswith(b"%PDF"):
        raise PdfError("Ye PDF file nahi hai.")
    try:
        ls = lines(data)
    except Exception:
        raise PdfError("PDF khul nahi saki. File kharab ya password wali ho sakti hai.")
    text = "\n".join(ls)
    if "AKD SECURITIES" not in text.upper() or "TRADE CONFIRMATION" not in text.upper():
        raise PdfError("Ye AKD Securities ki Trade Confirmation nahi lagti.")
    memo = re.search(r"\b(\d{6})/([A-Z0-9]+)\b", text)
    day = re.search(r"((?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4})", text)
    if not memo or not day:
        raise PdfError("PDF mein date ya memo number nahi mila.")
    day = datetime.strptime(day[1], "%B %d, %Y").date().isoformat()

    side, trades, section = None, [], []
    for l in ls:
        flat = l.replace(" ", "").upper()
        if flat in ("PURCHASE", "SALE"):
            side, section = ("BUY" if flat == "PURCHASE" else "SELL"), []
            continue
        if not side:
            continue
        rates, money, whole, words = split(l)
        if "CLIENTTOTAL" in flat:
            break
        if "TOTAL:" in flat:
            if not section or len(money) < 2 or len(whole) != 1:
                raise PdfError("PDF ka total parha nahi gaya. Kuch save nahi kiya.")
            if (sum(t["qty"] for t in section) != whole[0]
                    or abs(sum(t["amount"] for t in section) - max(money)) > 0.02 * len(section) + 0.01):
                raise PdfError("PDF ki rows ka jor us ke total se nahi milta. Kuch save nahi kiya.")
            side = None
            continue
        if not rates and not money:
            continue
        symbol = next((w for w in words if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]+", w)), None)
        if not symbol or len(rates) != 1 or len(whole) != 1 or len(money) != 9:
            raise PdfError(f"Ye row samajh nahi aayi: \"{l[:60]}\". Kuch save nahi kiya.")
        amount = max(money)
        charges = round(sum(money) - amount, 2)
        expect = whole[0] * rates[0] + (charges if side == "BUY" else -charges)
        if whole[0] <= 0 or abs(expect - amount) > 0.06:
            raise PdfError(f"{symbol} ki row ka hisaab nahi milta. Kuch save nahi kiya.")
        t = dict(date=day, symbol=symbol, side=side, qty=whole[0], rate=rates[0], charges=charges, amount=amount)
        trades.append(t)
        section.append(t)
    if not trades or side:
        raise PdfError("PDF ki trades poori parhi nahi gayin. Kuch save nahi kiya.")
    return dict(memo=memo[0], client=memo[2], date=day, trades=trades)
