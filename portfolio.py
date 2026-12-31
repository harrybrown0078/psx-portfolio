"""Portfolio maths. Shares sold are matched to the oldest purchase first (FIFO)."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta

T1_START = "2026-02-09"  # PSX trades settle in 1 trading day from here, 2 before it


def order(trades):
    return sorted(trades, key=lambda t: (t["date"], t["side"] != "BUY", t["id"]))


def apply(lots, t):
    """Apply one trade to {symbol: [lot]}. Returns (matched pieces, quantity sold without a purchase)."""
    if t["side"] == "BUY":
        lots[t["symbol"]].append(dict(id=t["id"], date=t["date"], rate=t["rate"], bought=t["qty"],
                                      qty=t["qty"], cost=t["amount"]))
        return [], 0
    left, used = t["qty"], []
    for lot in lots[t["symbol"]]:
        n = min(left, lot["qty"])
        if n:
            cost = lot["cost"] * n / lot["qty"]
            used.append(dict(bought=lot["date"], qty=n, cost=cost))
            lot["qty"] -= n
            lot["cost"] -= cost
            left -= n
    lots[t["symbol"]] = [l for l in lots[t["symbol"]] if l["qty"]]
    return used, left


def pct(a, b):
    return a / b * 100 if b else None


def settled(day, calendar):
    """The day a trade reaches the CDC account. calendar = known trading days; weekdays are used outside it."""
    for _ in range(1 if day >= T1_START else 2):
        i = bisect_right(calendar, day)
        if calendar and day >= calendar[0] and i < len(calendar):
            day = calendar[i]
        else:
            d = date.fromisoformat(day) + timedelta(1)
            while d.weekday() > 4:
                d += timedelta(1)
            day = d.isoformat()
    return day


def dividends(trades, declared, calendar, tax, fixes, today):
    """Dividends on shares that were settled before book closure started.
    declared {symbol: [[closure, per share]]}; fixes {(symbol, closure, per share): amount really received}."""
    out = []
    for sym, rows in declared.items():
        mine = [(settled(t["date"], calendar), t) for t in order(trades) if t["symbol"] == sym]
        for closure, per in rows:
            lots = defaultdict(list)
            for s, t in mine:
                if s < closure:
                    apply(lots, t)
            held = {l["id"]: l["qty"] for l in lots[sym]}
            qty = sum(held.values())
            if qty:
                gross = qty * per
                fix = fixes.get((sym, closure, per))
                net = round(gross * (1 - tax / 100), 2) if fix is None else fix
                out.append(dict(symbol=sym, closure=closure, per=per, qty=qty, gross=gross, net=net,
                                fixed=fix is not None, upcoming=closure > today, lots=held))
    return sorted(out, key=lambda d: d["closure"], reverse=True)


def summary(trades, quotes, today, divs=()):
    lots, realised, oversold = defaultdict(list), [], {}
    for t in order(trades):
        used, left = apply(lots, t)
        if left:
            oversold[t["symbol"]] = oversold.get(t["symbol"], 0) + left
        if used:
            cost, qty = sum(u["cost"] for u in used), t["qty"] - left
            got = t["amount"] * qty / t["qty"]
            realised.append(dict(date=t["date"], symbol=t["symbol"], qty=qty, rate=t["rate"], got=got, cost=cost,
                                 pl=got - cost, pct=pct(got - cost, cost), bought=sorted({u["bought"] for u in used})))
    holdings, months = [], {}
    for sym, ls in lots.items():
        if not ls:
            continue
        q = quotes.get(sym) or {}
        price = q.get("price")
        for l in ls:
            l["value"] = l["qty"] * price if price else None
            l["div"] = sum(d["net"] / d["qty"] * l["qty"] for d in divs if not d["upcoming"] and l["id"] in d["lots"])
            l["pl"] = l["value"] - l["cost"] + l["div"] if price else None
            l["pct"] = pct(l["pl"], l["cost"]) if price else None
        qty, cost = sum(l["qty"] for l in ls), sum(l["cost"] for l in ls)
        value = qty * price if price else None
        div = sum(l["div"] for l in ls)
        gain = value - cost + div if price else None
        holdings.append(dict(symbol=sym, qty=qty, cost=cost, avg=cost / qty, price=price, value=value,
                             div=div, pl=gain, pct=pct(gain, cost) if price else None,
                             day=qty * q["change"] if price and q.get("change") is not None else None,
                             name=q.get("name"), sector=q.get("sector"), shariah=q.get("shariah"),
                             changePct=q.get("pct"), asof=q.get("asof"), lots=ls))
    priced = [h for h in holdings if h["value"] is not None]
    value, cost = sum(h["value"] for h in priced), sum(h["cost"] for h in priced)
    for h in holdings:
        h["share"] = pct(h["value"], value) if h["value"] is not None else None
    holdings.sort(key=lambda h: -(h["value"] or 0))

    if trades:
        y, m = map(int, min(t["date"] for t in trades)[:7].split("-"))
        while f"{y}-{m:02}" <= today[:7]:
            months[f"{y}-{m:02}"] = dict(month=f"{y}-{m:02}", bought=0, sold=0, cost=0, value=0, div=0, missing=False, stocks=[])
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        for t in trades:
            row = months[t["date"][:7]]
            row["bought" if t["side"] == "BUY" else "sold"] += t["amount"]
            if t["side"] == "BUY" and t["symbol"] not in row["stocks"]:
                row["stocks"].append(t["symbol"])
        for h in holdings:
            for l in h["lots"]:
                row = months[l["date"][:7]]
                if l["value"] is None:
                    row["missing"] = True
                else:
                    row["cost"] += l["cost"]
                    row["value"] += l["value"]
                    row["div"] += l["div"]
    gain = sum(r["pl"] for r in realised)
    paid = sum(d["net"] for d in divs if not d["upcoming"])
    days = [h["day"] for h in priced if h["day"] is not None]
    return dict(holdings=holdings, realised=realised[::-1], months=list(months.values()),
                oversold=oversold, unpriced=[h["symbol"] for h in holdings if h["value"] is None],
                totals=dict(value=value, cost=cost, unrealised=value - cost, unrealisedPct=pct(value - cost, cost),
                            realised=gain, dividends=paid, net=value - cost + gain + paid, day=sum(days) if days else None,
                            dayPct=pct(sum(days), value - sum(days)) if days else None,
                            charges=sum(t["charges"] for t in trades)))


def history(trades, closes):
    """Daily market value against the cost of the shares held that day. Symbols with no price history are left out."""
    trades = [t for t in order(trades) if closes.get(t["symbol"])]
    if not trades:
        return []
    days = sorted({d for s in {t["symbol"] for t in trades} for d in closes[s] if d >= trades[0]["date"]})
    lots, last, out, i = defaultdict(list), {}, [], 0
    for d in days:
        while i < len(trades) and trades[i]["date"] <= d:
            apply(lots, trades[i])
            i += 1
        for s in lots:
            last[s] = closes[s].get(d, last.get(s))
        held = {s: ls for s, ls in lots.items() if ls}
        if held and all(last.get(s) for s in held):
            out.append([d, round(sum(l["qty"] * last[s] for s, ls in held.items() for l in ls), 2),
                        round(sum(l["cost"] for ls in held.values() for l in ls), 2)])
    return out

