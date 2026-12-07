"""El- och fraktleverantörer – Mattias pekar ut vilka leverantörer som är el respektive frakt (beslut d-profit-costdata: "suppliers",
och i chatten 2026-12-04: "Visa en lista"). Kostnaden läses sedan ur leverantörsfakturorna i Fortnox (bara läsning).

Ingenting gissas: en leverantör räknas som el/frakt först när någon med behörigheten Lönsamhet har kryssat i den.
Listan visar ett FÖRSLAG när fakturornas kontering mest ligger på BAS-kontona 53xx (energi) eller 57xx (frakter och
transporter) – förslaget används aldrig i beräkningen förrän det är ikryssat.
Belopp = fakturans total minus moms (fx_sinvoices.total − vat), makulerade fakturor räknas inte.
Kostnaden visas på företagsnivå (kr per månad och andel av fakturerad försäljning). Den fördelas INTE på artiklar –
det kräver en fördelningsnyckel som Mattias inte har bestämt.
"""
from collections import defaultdict
from datetime import date, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS cost_suppliers (
  supplier_number TEXT PRIMARY KEY,
  supplier_name TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT '',          -- 'el' | 'frakt'
  set_by TEXT, set_at TEXT
);
"""
KINDS = {"el": "El / energi", "frakt": "Frakt / transport"}
HINT = {"53": "el", "57": "frakt"}  # BAS: 53xx energikostnader, 57xx frakter och transporter


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _kinds(c):
    return {r["supplier_number"]: r["kind"] for r in c.execute("SELECT supplier_number, kind FROM cost_suppliers WHERE kind<>''")}


def build(c, today=None):
    today = today or date.today()
    lo = (today.replace(day=1) - timedelta(days=365)).replace(day=1).isoformat()
    kinds = _kinds(c)
    accn = {r[0]: r[1] for r in c.execute("SELECT number, description FROM fx_accounts")}
    sup = {}
    monthly = defaultdict(lambda: defaultdict(float))
    for r in c.execute("SELECT given_number, supplier_number, supplier_name, invoice_date, COALESCE(total,0) total, COALESCE(vat,0) vat "
                       "FROM fx_sinvoices WHERE cancelled=0 AND invoice_date>=?", (lo,)):
        k = r["supplier_number"] or r["supplier_name"]
        s = sup.setdefault(k, {"supplier_number": r["supplier_number"], "name": r["supplier_name"], "invoices": 0, "net": 0.0, "last": "", "acc": defaultdict(float)})
        net = r["total"] - r["vat"]
        s["invoices"] += 1
        s["net"] += net
        s["last"] = max(s["last"], r["invoice_date"] or "")
        s["name"] = r["supplier_name"] or s["name"]
        kd = kinds.get(r["supplier_number"])
        if kd:
            monthly[r["invoice_date"][:7]][kd] += net
    # kontering per leverantör (kostnadskonton 4–7), bara som förslag och förklaring
    for r in c.execute("SELECT i.supplier_number sn, i.supplier_name nm, r.account acc, SUM(ABS(COALESCE(r.total,0))) t FROM fx_sinvoice_rows r "
                       "JOIN fx_sinvoices i ON i.given_number=r.given_number WHERE i.cancelled=0 AND i.invoice_date>=? AND substr(r.account,1,1) IN ('4','5','6','7') "
                       "GROUP BY 1, 2, 3", (lo,)):
        s = sup.get(r["sn"] or r["nm"])
        if s:
            s["acc"][r["acc"]] += r["t"] or 0
    out = []
    for s in sup.values():
        tot = sum(s["acc"].values())
        top = sorted(s["acc"].items(), key=lambda kv: -kv[1])[:3]
        hint = ""
        if tot > 0:
            by = defaultdict(float)
            for a, v in s["acc"].items():
                by[HINT.get(a[:2], "")] += v
            best = max(("el", "frakt"), key=lambda k: by[k])
            if by[best] / tot >= 0.6:
                hint = best
        out.append({"supplier_number": s["supplier_number"], "name": s["name"], "invoices": s["invoices"], "net": round(s["net"]), "last": s["last"],
                    "kind": kinds.get(s["supplier_number"], ""), "hint": hint,
                    "accounts": [{"account": a, "name": accn.get(a, ""), "share": round(v / tot * 100) if tot else 0} for a, v in top]})
    out.sort(key=lambda x: (0 if x["kind"] else 1 if x["hint"] else 2, -x["net"]))
    # fakturerad försäljning och fakturerad frakt per månad (för andel och jämförelse)
    rev, frt = {}, {}
    try:
        import sales
        sm = sales.summary(c, today)
        if sm.get("available"):
            for m in sm["reconciliation"]:
                rev[m["month"]] = m["net"]
                frt[m["month"]] = m["freight_fees"]
    except Exception:
        pass
    months = []
    for m in sorted(set(monthly) | {k for k in rev if k >= lo[:7]}):
        el, fr = monthly[m]["el"], monthly[m]["frakt"]
        months.append({"month": m, "el": round(el), "frakt": round(fr), "revenue": rev.get(m), "freight_invoiced": frt.get(m),
                       "el_pct": round(el / rev[m] * 100, 2) if rev.get(m) else None, "frakt_pct": round(fr / rev[m] * 100, 2) if rev.get(m) else None})
    tot = {k: round(sum(m[k] for m in months)) for k in ("el", "frakt")}
    trev = sum(m["revenue"] or 0 for m in months if (m["el"] or m["frakt"]))
    return {"from": lo, "to": today.isoformat(), "suppliers": out, "months": months, "total": tot, "chosen": {k: sum(1 for x in out if x["kind"] == k) for k in KINDS},
            "invoices": sum(x["invoices"] for x in out), "kinds": KINDS,
            "notes": ["Belopp är exklusive moms (fakturans total minus moms) och räknas på fakturadatum.",
                      "Förslag bygger bara på hur fakturorna är konterade (53xx = energi, 57xx = frakt) och räknas inte förrän du kryssat i.",
                      "Kostnaden visas för hela företaget. Den är inte fördelad på artiklar eller kunder – det kräver en fördelningsnyckel som du bestämmer."]}


def summary(c):
    """Kort status till Lönsamhet → Underlag."""
    k = _kinds(c)
    return {"el": sum(1 for v in k.values() if v == "el"), "frakt": sum(1 for v in k.values() if v == "frakt")}


def api_list(h, u):
    with srv.db_lock:
        out = build(srv.db())
    h.send_json(out)


def api_set(h, u):
    """Body: {"supplier_number": "123", "kind": "el"|"frakt"|""}"""
    d = h.body()
    sn = srv.txt(d, "supplier_number", 40)
    kind = d.get("kind") or ""
    if kind not in ("", "el", "frakt"):
        raise srv.ApiError(400, "Välj El, Frakt eller ingen")
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT supplier_name FROM fx_sinvoices WHERE supplier_number=? ORDER BY invoice_date DESC LIMIT 1", (sn,)).fetchone()
        if not sn or not r:
            raise srv.ApiError(404, "Leverantören finns inte bland leverantörsfakturorna")
        c.execute("INSERT INTO cost_suppliers(supplier_number, supplier_name, kind, set_by, set_at) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(supplier_number) DO UPDATE SET kind=excluded.kind, supplier_name=excluded.supplier_name, set_by=excluded.set_by, set_at=excluded.set_at",
                  (sn, r["supplier_name"], kind, u["username"], srv.now()))
        c.commit()
    h.send_json({"ok": True})


ROUTES = [
    ("GET", r"/api/lonsamhet/leverantorer", api_list, "profit"),
    ("PUT", r"/api/lonsamhet/leverantorer", api_set, "profit"),
]
