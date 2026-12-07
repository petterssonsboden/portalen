"""Petterssons Kontrollcenter – ett ställe för allt som kräver åtgärd idag, och avvikelsekontroll av inkommande ordrar.

Avvikelsekontrollen (beslut d-efficiency A) jämför varje kommande order i Fortnox med kundens egen historik och flaggar
det som ser ut som fel innan plock. Allt är deterministiskt och visar sitt underlag. Ordrarna ändras aldrig – Lagersaldo
läser bara från Fortnox. Den som kontrollerat en order markerar den som kontrollerad (sparas med namn och tid).

Kontroller per order (bara ordrar som inte är makulerade, inte är fakturerade – de kan inte ändras i Fortnox – och har leveransdatum från igår och framåt):
  * Ovanligt stor mängd: antal > 3 × kundens median för artikeln (minst 3 tidigare ordrar senaste 180 dagarna). 10 × = hög.
  * Ovanligt liten mängd: antal < 25 % av medianen.
  * Pris 0 kr på en rad som brukar ha pris.
  * Pris avviker mer än 10 % från samma kunds senaste pris på artikeln.
  * Ny artikel som kunden inte beställt senaste året (information).
  * Brukar ingå: artikel som funnits i minst 70 % av kundens senaste 8 ordrar saknas (information).
  * Två ordrar till samma kund med samma leveransdag.
  * Ordervärdet > 3 × kundens medianorder.
  * Leveransdagen är inte en av kundens leveransdagar i ringlistan (bara egen utkörning – Fortnox leveransdag = avgång från fabriken).
"""
import json
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS cc_review (
  doc TEXT PRIMARY KEY, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', username TEXT, at TEXT, signature TEXT
);
"""
SEV = {"hög": 3, "medel": 2, "info": 1}
WD = ["", "mån", "tis", "ons", "tor", "fre", "lör", "sön"]


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    try:
        import notify
        if _check not in notify.CHECKS:
            notify.CHECKS.append(_check)
    except Exception:
        pass


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_orders(c, today=None):
    today = today or date.today()
    lo = (today - timedelta(days=1)).isoformat()
    h180 = (today - timedelta(days=180)).isoformat()
    h365 = (today - timedelta(days=365)).isoformat()
    orders = [dict(r) for r in c.execute(
        "SELECT doc, customer_number, customer_name, order_date, delivery_date, total, our_ref FROM fx_orders "
        "WHERE cancelled=0 AND rows_fetched=1 AND delivery_date>=? AND COALESCE(invoice_ref,'')='' ORDER BY delivery_date, customer_name", (lo,))]
    if not orders:
        return []
    import signage   # ordervärde exkl. moms och utan emballage – samma regel i hela systemet (Mattias 2026-12-07)
    custs = {o["customer_number"] for o in orders}
    # historik per kund (alla ordrar senaste året, utom makulerade)
    hist = defaultdict(list)  # kund -> [(datum, doc, total)]
    rows = defaultdict(list)  # doc -> [(artikel, antal, pris, beskrivning)]
    q = ",".join("?" * len(custs))
    for r in c.execute(f"SELECT doc, customer_number, COALESCE(NULLIF(order_date,''), delivery_date) d, total FROM fx_orders "
                       f"WHERE cancelled=0 AND customer_number IN ({q}) AND COALESCE(NULLIF(order_date,''), delivery_date)>=?", (*custs, h365)):
        hist[r[1]].append((r[2], r[0], r[3]))
    docs = {d for v in hist.values() for _, d, _ in v} | {o["doc"] for o in orders}
    try:
        dv = signage.doc_values(c, docs)
        hist = defaultdict(list, {k: [(d, doc, dv.get(doc, t)) for d, doc, t in v] for k, v in hist.items()})
        for o in orders:
            o["total"] = dv.get(o["doc"], o["total"])
    except Exception:
        pass
    dl = list(docs)
    for i in range(0, len(dl), 500):
        part = dl[i:i + 500]
        for r in c.execute(f"SELECT doc, article_number, ordered, price, description FROM fx_order_rows WHERE doc IN ({','.join('?' * len(part))})", part):
            if r[1]:
                rows[r[0]].append((r[1], _f(r[2]) or 0, _f(r[3]), r[4] or ""))
    # leveransdagar ur ringlistan (om den finns)
    # Fortnox leveransdag = avgångsdag från fabriken. Bara för egen utkörning är avgång = kundens leveransdag, så
    # kontrollen av leveransdag görs bara för kunder med egen utkörning (leveransform med "egen" i namnet).
    ddays = defaultdict(set)
    try:
        for cn, dd in c.execute("SELECT p.customer_number, p.delivery_days FROM rl_profiles p JOIN dl_forms f ON f.id=p.form_id "
                                "WHERE p.active=1 AND p.customer_number IS NOT NULL AND lower(f.name) LIKE '%egen%'"):
            for x in json.loads(dd or "[]"):
                ddays[cn].add(int(x))
    except Exception:
        pass
    reviews = {r[0]: dict(r) for r in c.execute("SELECT * FROM cc_review")}
    out = []
    for o in orders:
        cn, doc = o["customer_number"], o["doc"]
        prev = sorted([h for h in hist[cn] if h[1] != doc and h[0] <= (o["order_date"] or o["delivery_date"])], reverse=True)
        flags = []
        # per artikel
        qty_hist, last_price = defaultdict(list), {}
        for d, pdoc, _ in prev:
            for art, qn, pr, _ in rows.get(pdoc, []):
                if d >= h180 and qn > 0:
                    qty_hist[art].append(qn)
                if pr and art not in last_price:
                    last_price[art] = (pr, d)
        seen_year = {art for _, pdoc, _ in prev for art, *_ in rows.get(pdoc, [])}
        mine = rows.get(doc, [])
        for art, qn, pr, desc in mine:
            name = desc or art
            hq = qty_hist.get(art, [])
            if len(hq) >= 3 and qn > 0:
                med = statistics.median(hq)
                if med > 0 and qn > 3 * med:
                    flags.append({"sev": "hög" if qn >= 10 * med else "medel", "kind": "qty_high", "article": art,
                                  "text": f"{name}: {qn:g} st – brukar vara {med:g} (median av {len(hq)} ordrar)",
                                  "basis": f"{qn:g} är {qn / med:.1f} × medianen"})
                elif med > 0 and qn < 0.25 * med:
                    flags.append({"sev": "medel", "kind": "qty_low", "article": art, "text": f"{name}: {qn:g} st – brukar vara {med:g}",
                                  "basis": f"{qn / med * 100:.0f} % av medianen ({len(hq)} ordrar)"})
            if pr is not None and art in last_price:
                lp, ld = last_price[art]
                if pr == 0 and lp > 0:
                    flags.append({"sev": "hög", "kind": "price_zero", "article": art, "text": f"{name}: pris 0 kr – senast {lp:.2f} kr ({ld})",
                                  "basis": "raden har inget pris"})
                elif lp > 0 and abs(pr / lp - 1) > 0.10:
                    flags.append({"sev": "medel", "kind": "price_diff", "article": art, "text": f"{name}: {pr:.2f} kr – senast {lp:.2f} kr ({ld})",
                                  "basis": f"{(pr / lp - 1) * 100:+.0f} % mot förra ordern"})
            if prev and art not in seen_year:
                flags.append({"sev": "info", "kind": "new_article", "article": art, "text": f"{name}: ny artikel för kunden", "basis": "inte beställd senaste året"})
        # brukar ingå
        last8 = prev[:8]
        if len(last8) >= 5:
            cnt = Counter(a for _, pdoc, _ in last8 for a in {x[0] for x in rows.get(pdoc, [])})
            # flera ordrar till samma leverans (tilläggsorder) räknas tillsammans
            have = {x[0] for oo in orders if oo["customer_number"] == cn and oo["delivery_date"] == o["delivery_date"] for x in rows.get(oo["doc"], [])}
            names = {x[0]: x[3] for _, pdoc, _ in last8 for x in rows.get(pdoc, [])}
            for art, k in cnt.items():
                if k / len(last8) >= 0.7 and art not in have:
                    flags.append({"sev": "info", "kind": "missing_usual", "article": art, "text": f"{names.get(art) or art}: brukar ingå men saknas",
                                  "basis": f"fanns i {k} av senaste {len(last8)} ordrar"})
        # dubbel order samma leveransdag
        same = [x for x in orders if x["customer_number"] == cn and x["delivery_date"] == o["delivery_date"] and x["doc"] != doc]
        if same:
            flags.append({"sev": "hög", "kind": "duplicate", "text": f"Ytterligare order till samma kund och leveransdag: {', '.join(x['doc'] for x in same)}",
                          "basis": "kan vara dubbelregistrering – eller avsiktlig tilläggsorder"})
        # ordervärde
        tots = [t for _, _, t in prev if t]
        tot = _f(o["total"]) or sum((pr or 0) * qn for _, qn, pr, _ in mine)
        if len(tots) >= 5 and tot:
            mt = statistics.median(tots)
            if mt > 0 and tot > 3 * mt:
                flags.append({"sev": "medel", "kind": "value_high", "text": f"Ordervärde {tot:,.0f} kr – brukar vara {mt:,.0f} kr".replace(",", " "),
                              "basis": f"{tot / mt:.1f} × medianorder ({len(tots)} ordrar)"})
        # leveransdag
        try:
            wd = date.fromisoformat(o["delivery_date"]).isoweekday()
            if ddays.get(cn) and wd not in ddays[cn]:
                flags.append({"sev": "medel", "kind": "delivery_day", "text": f"Leverans {WD[wd]} – kundens leveransdagar är {', '.join(WD[x] for x in sorted(ddays[cn]))}",
                              "basis": "enligt kundprofilen i ringlistan"})
        except ValueError:
            pass
        if not flags:
            continue
        flags.sort(key=lambda f: -SEV[f["sev"]])
        sig = "|".join(sorted(f["kind"] + ":" + str(f.get("article", "")) for f in flags))
        rv = reviews.get(doc)
        if rv and rv["signature"] != sig:
            rv = None  # ordern har ändrats sedan kontrollen – visa igen
        out.append({"doc": doc, "customer_number": cn, "customer": o["customer_name"], "order_date": o["order_date"], "delivery_date": o["delivery_date"],
                    "our_ref": o["our_ref"] or "", "flags": flags, "max": flags[0]["sev"], "signature": sig, "review": rv})
    out.sort(key=lambda x: (bool(x["review"]), -SEV[x["max"]], x["delivery_date"]))
    return out


def _check(c):
    """En samlad notis när kommande ordrar har avvikelser med hög prioritet som ingen kontrollerat."""
    import notify
    try:
        hi = [x for x in check_orders(c) if x["max"] == "hög" and not x["review"]]
    except Exception:
        return
    if hi:
        notify.notify("control", f"{len(hi)} ordrar behöver kontrolleras före plock", ", ".join(f"{x['customer']} ({x['doc']})" for x in hi[:5]),
                      "high", "calls", link="/admin/kontrollcenter#ordrar", action="Öppna Kontrollcentret och kontrollera ordrarna.",
                      dedup_key="control:orders", c=c)
    else:
        notify.resolve("control:orders", c=c)


# ------------------------------------------------------------------ API
def _send(fn):
    def w(h, u, *a):
        h.send_json(fn(h, u, *a))
    w.__name__ = fn.__name__
    return w


def api_overview(h, u):
    ps = srv.perms_of(u)
    out = {"today": date.today().isoformat(), "sections": {}}
    with srv.db_lock:
        c = srv.db()
        if {"calls", "calls_admin", "sale", "manage_users"} & ps:
            oc = check_orders(c)
            out["orders"] = oc
            out["sections"]["orders"] = {"open": sum(1 for x in oc if not x["review"]), "high": sum(1 for x in oc if x["max"] == "hög" and not x["review"])}
            try:
                import ringlista
                s = ringlista.summary(c)
                cd = [g for g in s["countdown"] if g.get("remaining")]
                out["calls"] = {"planned": s["planned"], "remaining": s["remaining"], "risk": s["risk"], "callbacks": s["callbacks"],
                                "next": [{"form": g["form"], "deadline": g["deadline"], "remaining": g["remaining"], "status": g["status"]} for g in cd[:5]]}
            except Exception as e:
                out["calls"] = {"error": str(e)}
            try:
                out["tasks"] = [dict(r) for r in c.execute(
                    "SELECT id, direction, customer_number, kind, text, to_seller, created_at FROM rl_tasks WHERE status='open' ORDER BY id DESC LIMIT 30")]
            except Exception:
                out["tasks"] = []
        notes = [dict(r) for r in c.execute("SELECT id, module, priority, title, link, perm, created_at FROM notifications WHERE status!='done' "
                                            "AND priority IN ('high','critical') ORDER BY id DESC LIMIT 50")]
        out["notes"] = [n for n in notes if not n["perm"] or n["perm"] in ps][:15]
        if "profit" in ps:
            try:
                out["profit_due"] = [dict(r) for r in c.execute("SELECT id, title, owner, follow_up, status FROM profit_opps WHERE status IN ('beslutad','genomförd') "
                                                                 "AND follow_up<>'' AND follow_up<=? ORDER BY follow_up", (date.today().isoformat(),))]
            except Exception:
                out["profit_due"] = []
        try:
            import systatus
            _, out["system"], _ = systatus.lights(c, u)
        except Exception:
            out["system"] = []
    return out


def api_review(h, u, doc):
    doc = str(doc)
    b = h.body() or {}
    st = b.get("status")
    if st not in ("checked", "fixed", "reopen"):
        raise srv.ApiError(400, "Okänd status")
    with srv.db_lock:
        c = srv.db()
        if st == "reopen":
            c.execute("DELETE FROM cc_review WHERE doc=?", (doc,))
        else:
            x = next((o for o in check_orders(c) if o["doc"] == doc), None)
            if not x:
                raise srv.ApiError(404, "Ordern har inga avvikelser längre")
            c.execute("INSERT INTO cc_review(doc,status,note,username,at,signature) VALUES(?,?,?,?,?,?) ON CONFLICT(doc) DO UPDATE SET "
                      "status=excluded.status, note=excluded.note, username=excluded.username, at=excluded.at, signature=excluded.signature",
                      (doc, st, str(b.get("note") or "")[:300], u["username"], srv.now(), x["signature"]))
        c.commit()
    return {"ok": True}


ROUTES = [
    ("GET", r"/api/kontrollcenter", _send(api_overview), "any"),
    ("PUT", r"/api/kontrollcenter/order/([A-Za-z0-9\-]+)", _send(api_review), ("calls", "calls_admin", "sale", "manage_users")),
]
