"""Fakturerad försäljning (kundfakturor + kreditfakturor från Fortnox) – Petterssons 4.0.

Definitioner (PROJECT_PLAN §5):
- Fakturerad nettoförsäljning = fakturornas nettobelopp exkl. moms (Net) + frakt- och fakturaavgifter, i SEK
  (× valutakurs). Kreditfakturor räknas negativt. Makulerade fakturor räknas inte.
- Orderingång och fakturerad försäljning summeras ALDRIG ihop. Ordrar = vad som beställts (kpi.py),
  fakturor = vad som sålts/fakturerats (här).
- Artikelförsäljning = fakturarader exkl. moms (radsumma × valutakurs). Rader utan artikel (text, frakt) räknas
  bara i totalen.
- Produktgrupp = lagerkategorin för artikeln om den är kopplad i lagret, annars försäljningskontot, annars "Okategoriserad".
"""
import time
from collections import defaultdict
from datetime import date, timedelta

srv = None
_cache = {"key": None, "inv": None, "rows": None}


def init(server_module, conn):
    global srv
    srv = server_module


def has_invoices(c):
    try:
        return bool(c.execute("SELECT 1 FROM fx_cinvoices WHERE cancelled=0 AND rows_fetched=1 LIMIT 1").fetchone())
    except Exception:
        return False


def _load(c):
    key = (c.execute("SELECT COUNT(*), MAX(fetched_at), SUM(rows_fetched) FROM fx_cinvoices").fetchone()[:], int(time.time() // 120))
    if _cache["key"] == key:
        return _cache["inv"], _cache["rows"]
    inv = []
    for r in c.execute("SELECT doc, customer_number, customer_name, invoice_date, net, total, vat, freight, admin_fee, credit, rate, our_ref, rows_fetched "
                       "FROM fx_cinvoices WHERE cancelled=0 AND invoice_date<>''"):
        rate = r["rate"] or 1
        if r["rows_fetched"] and r["net"] is not None:
            net = ((r["net"] or 0) + (r["freight"] or 0) + (r["admin_fee"] or 0)) * rate
        else:  # bara huvud hämtat än: total inkl. moms / 1,12 som tillfällig uppskattning (märks i vyerna)
            # Kreditfaktura alltid negativ oavsett tecknet i huvudet (lagras negativ efter hämtning, fortnox._sign) –
            # förut blev en redan negativ kredit positiv här (nattpass 2026-12-10, test_fakturor.py).
            est = (r["total"] or 0) * rate / 1.12
            net = -abs(est) if r["credit"] else est
        inv.append({"doc": r["doc"], "cn": r["customer_number"], "name": r["customer_name"], "d": r["invoice_date"], "net": net,
                    "goods": (r["net"] or 0) * rate if r["net"] is not None else None, "freight": ((r["freight"] or 0) + (r["admin_fee"] or 0)) * rate,
                    "credit": bool(r["credit"]), "ref": r["our_ref"], "estimated": not r["rows_fetched"]})
    rates = {x["doc"]: 1 for x in inv}
    for r in c.execute("SELECT doc, rate FROM fx_cinvoices"):
        rates[r[0]] = r[1] or 1
    dates = {x["doc"]: (x["d"], x["cn"]) for x in inv}
    rows = []
    for r in c.execute("SELECT doc, article_number, description, qty, total, account FROM fx_cinvoice_rows WHERE article_number<>''"):
        if r["doc"] not in dates:
            continue
        d, cn = dates[r["doc"]]
        rows.append((d, cn, r["article_number"], r["qty"] or 0, (r["total"] or 0) * rates.get(r["doc"], 1), r["account"] or "", r["doc"]))
    _cache.update(key=key, inv=inv, rows=rows)
    return inv, rows


def monthly(c):
    """{'YYYY-MM': fakturerad nettoförsäljning SEK}"""
    inv, _ = _load(c)
    m = defaultdict(float)
    for x in inv:
        m[x["d"][:7]] += x["net"]
    return dict(m)


def daily(c):
    inv, _ = _load(c)
    m = defaultdict(float)
    for x in inv:
        m[x["d"]] += x["net"]
    return dict(m)


def article_lines(c):
    """[(datum, kundnr, artikel, antal, värde SEK, konto, faktura)]"""
    return _load(c)[1]


def invoices(c):
    return _load(c)[0]


def groups(c):
    """Artikel -> produktgrupp (lagerkategori via koppling, annars försäljningskonto)."""
    g = {}
    try:
        for art, cat in c.execute("SELECT i.fx_article, k.name FROM items i JOIN categories k ON k.id=i.category_id WHERE i.fx_article IS NOT NULL AND i.fx_article<>''"):
            g[art] = cat
    except Exception:
        pass
    return g


def _ly(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d - timedelta(days=365)


def summary(c, today=None):
    """Fakturerad försäljning: perioder mot förra året, år/kvartal/månad, kreditandel, avstämningsunderlag."""
    today = today or date.today()
    inv, rows = _load(c)
    if not inv:
        return {"available": False}
    first = min(x["d"] for x in inv)
    dd = daily(c)

    def s(a, b):
        return sum(v for k, v in dd.items() if a.isoformat() <= k <= b.isoformat())
    ws, ms, ys = today - timedelta(days=today.weekday()), today.replace(day=1), today.replace(month=1, day=1)
    per = {}
    for nm, a in (("week", ws), ("month", ms), ("year", ys), ("r12", _ly(today) + timedelta(days=1))):
        per[nm] = {"value": round(s(a, today)), "ly": round(s(_ly(a), _ly(today))), "ly_ok": _ly(a).isoformat() >= first}
    years, quarters, months = defaultdict(float), defaultdict(float), defaultdict(float)
    credits, n_cred = defaultdict(float), defaultdict(int)
    for x in inv:
        y = x["d"][:4]
        years[y] += x["net"]
        quarters[f"{y}-K{(int(x['d'][5:7]) - 1) // 3 + 1}"] += x["net"]
        months[x["d"][:7]] += x["net"]
        if x["credit"]:
            credits[y] += x["net"]
            n_cred[y] += 1
    recon = [{"month": m, "net": round(months[m]), "invoices": sum(1 for x in inv if x["d"][:7] == m), "credits": round(sum(x["net"] for x in inv if x["d"][:7] == m and x["credit"])),
              "goods": round(sum((x["goods"] or 0) for x in inv if x["d"][:7] == m)), "freight_fees": round(sum(x["freight"] for x in inv if x["d"][:7] == m)),
              "credit_count": sum(1 for x in inv if x["d"][:7] == m and x["credit"]), "estimated": sum(1 for x in inv if x["d"][:7] == m and x["estimated"])}
             for m in sorted(months)[-24:]]
    return {"available": True, "history_from": first, "estimated": sum(1 for x in inv if x["estimated"]), "invoices": len(inv), "periods": per,
            "years": [{"y": y, "v": round(v), "credits": round(credits[y]), "credit_count": n_cred[y]} for y, v in sorted(years.items())],
            "quarters": [{"q": q, "v": round(v)} for q, v in sorted(quarters.items())],
            "months": [{"m": m, "v": round(v)} for m, v in sorted(months.items())],
            "reconciliation": recon}


def breakdown(c, a, b, today=None):
    """Fakturerad försäljning a..b per kund, säljare (ansvarig), artikel och produktgrupp, med samma period förra året."""
    inv, rows = _load(c)
    import insikter
    try:
        import crm
        own = insikter._owners(c, today or date.today())
    except Exception:
        own = {}
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    grp = groups(c)
    A, B = a.isoformat(), b.isoformat()
    LA, LB = _ly(a).isoformat(), _ly(b).isoformat()
    out = {k: defaultdict(lambda: [0.0, 0.0]) for k in ("customer", "seller", "article", "group")}
    cname = {}
    for x in inv:
        k = 0 if A <= x["d"] <= B else 1 if LA <= x["d"] <= LB else None
        if k is None:
            continue
        cname[x["cn"]] = x["name"]
        out["customer"][x["cn"]][k] += x["net"]
        out["seller"][own.get(x["cn"]) or "(saknar säljare)"][k] += x["net"]
    for d, cn, art, q, v, acc, doc in rows:
        k = 0 if A <= d <= B else 1 if LA <= d <= LB else None
        if k is None:
            continue
        out["article"][art][k] += v
        out["group"][grp.get(art) or (f"Konto {acc}" if acc else "Okategoriserad")][k] += v

    def fin(dct, label=None):
        return sorted(({"key": key, "name": label(key) if label else key, "value": round(v[0]), "ly": round(v[1])} for key, v in dct.items()),
                      key=lambda x: -x["value"])
    return {"customer": fin(out["customer"], lambda k: cname.get(k, k))[:200], "seller": fin(out["seller"]),
            "article": fin(out["article"], lambda k: names.get(k, k))[:200], "group": fin(out["group"])}


def api_summary(h, u):
    qs = getattr(h, "query", {}) or {}
    today = date.today()
    a = date.fromisoformat(qs["from"]) if qs.get("from") else today.replace(month=1, day=1)
    b = date.fromisoformat(qs["to"]) if qs.get("to") else today
    with srv.db_lock:
        c = srv.db()
        sm = summary(c)
        br = breakdown(c, a, b) if sm.get("available") else None
        orders_month = None
        try:
            import kpi
            ov = kpi.overview(c)
            orders_month = {"month": ov["k"]["month"]["value"], "year": ov["k"]["year"]["value"]}
        except Exception:
            pass
    h.send_json({"summary": sm, "breakdown": br, "from": a.isoformat(), "to": b.isoformat(), "orders_for_comparison": orders_month,
                 "note": "Fakturerad nettoförsäljning exkl. moms efter krediteringar. Orderingång visas separat och adderas aldrig."})


def month_invoices(c, month):
    """Alla fakturor (och krediter) en månad, en rad per faktura – för avstämning faktura för faktura mot Fortnox (återkoppling [9])."""
    inv, _ = _load(c)
    xs = sorted((x for x in inv if x["d"][:7] == month), key=lambda x: (x["d"], len(str(x["doc"])), str(x["doc"])))
    out = [{"doc": x["doc"], "date": x["d"], "customer": x["cn"], "name": x["name"], "goods": None if x["goods"] is None else round(x["goods"], 2),
            "freight_fees": round(x["freight"], 2), "net": round(x["net"], 2), "credit": x["credit"], "estimated": x["estimated"]} for x in xs]
    return {"month": month, "invoices": out, "count": len(out), "credit_count": sum(1 for x in out if x["credit"]),
            "net": round(sum(x["net"] for x in out), 2), "goods": round(sum(x["goods"] or 0 for x in out), 2),
            "freight_fees": round(sum(x["freight_fees"] for x in out), 2), "estimated": sum(1 for x in out if x["estimated"])}


def api_month(h, u):
    import re
    m = (getattr(h, "query", {}) or {}).get("m", "")
    if not re.fullmatch(r"\d{4}-\d{2}", m or ""):
        raise srv.ApiError(400, "Ange månad som ÅÅÅÅ-MM")
    with srv.db_lock:
        h.send_json(month_invoices(srv.db(), m))


ROUTES = [("GET", r"/api/forsaljning", api_summary, "mgmt_view"),
          ("GET", r"/api/forsaljning/manad", api_month, "mgmt_view")]
