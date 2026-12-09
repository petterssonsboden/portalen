"""Koppla recept till Fortnox-artiklar i en lista (Mattias 2026-12-09: "på samma sätt som vi kopplar lagerartiklar till Fortnox").

En rad per aktiv Fortnox-artikel som säljs (fakturerat senaste 12 månaderna, emballage/frakt/kundersättning bortsorterade) eller som redan är
kopplad. Kolumner: försäljning i kr, kopplat recept och kg per såld enhet, samt ett förslag på recept ur benämningen.
Förslaget räknas fram ur orden i artikelns benämning och receptens namn, och om en annan artikel med samma namn redan är kopplad till ett
recept föreslås det receptet ("samma som 1007"). Säkra förslag kan kopplas på en gång.

Kopplingen sparas i r_recipe_fx (samma tabell som receptets egen Fortnox-koppling). En artikel kopplas till ett recept – en ny koppling
ersätter den gamla för artikeln. Kg per såld enhet tas ur Fortnox vikt om inget anges. Efter ändringen räknas färdigvarornas lagerpris om
(som vid andra ändringar i recepten). Inget skrivs till Fortnox.
"""
import re
from collections import defaultdict
from datetime import date, timedelta

srv = None
PERM = "rec_edit"
STOP = {"ca", "gr", "kp", "plb", "st", "lösvikt", "losvikt", "pack", "med", "och", "kg", "kilo", "gram", "styckevikt", "storpack", "vikt", "förp",
        "fryst", "hel", "x", "p", "g", "m", "the", "aktuell", "ny", "nytt", "test", "version", "v", "recept", "enligt", "skivad", "skiv"}


def init(server_module, c):
    global srv
    srv = server_module


def _tokens(s):
    s = (s or "").lower().replace("/", " ")
    return [t for t in re.findall(r"[a-zåäöéü]+", s) if len(t) >= 3 and t not in STOP]


def _flat(s):
    return re.sub(r"[^a-zåäöéü]", "", (s or "").lower())


def recipes_for(c, u=None):
    see_hidden = srv.can(u, "manage_users") if (u is not None and srv) else True
    linked = defaultdict(int)
    for rid, in c.execute("SELECT recipe_id FROM r_recipe_fx"):
        linked[rid] += 1
    out = []
    for r in c.execute("SELECT id, name, hidden, updated_at FROM r_recipes WHERE active=1 AND archived=0 ORDER BY name COLLATE NOCASE"):
        if r["hidden"] and not see_hidden:
            continue
        out.append({"id": r["id"], "name": r["name"], "updated_at": r["updated_at"] or "", "linked": linked.get(r["id"], 0),
                    "_tok": _tokens(r["name"]), "_flat": _flat(r["name"])})
    return out


def suggest(desc, recs, sibling=None, year=None):
    """(recept, säkert, motivering) eller None."""
    if sibling:
        return sibling[0], True, f"samma benämning som {sibling[1]}, som är kopplad till receptet"
    ta = _tokens(desc)
    if not ta:
        return None
    fa = _flat(desc)
    year = year or str(date.today().year)
    best = []
    for r in recs:
        if not r["_tok"]:
            continue
        hit_a = sum(1 for t in ta if t in r["_flat"]) / len(ta)
        hit_r = sum(1 for t in r["_tok"] if t in fa) / len(r["_tok"])
        if hit_a == 0 or hit_r == 0 or ta[0] not in r["_flat"] and r["_tok"][0] not in fa:
            continue
        sc = 0.6 * hit_a + 0.4 * hit_r
        if sc < 0.6:   # för lite gemensamt – t.ex. "Torkad hjortstek" mot "Torkad fläskfilé"
            continue
        if r["linked"]:
            sc += 0.12
        if year in r["name"] or (r["updated_at"] or "")[:4] == year:
            sc += 0.08
        if "test" in r["name"].lower():
            sc -= 0.15
        best.append((sc, hit_a, hit_r, r))
    if not best:
        return None
    # lika poäng: årtalet i namnet, sedan senast ändrad, sedan nyast upplagd
    best.sort(key=lambda x: (-round(x[0], 6), year not in x[3]["name"], -int(re.sub(r"\D", "", x[3]["updated_at"] or "0")[:14] or 0), -x[3]["id"]))
    sc, ha, hr, r = best[0]
    # äldre versioner av samma recept (samma ord i namnet, bara datum/år skiljer) räknas inte som konkurrerande förslag
    nxt = next((x[0] for x in best[1:] if set(x[3]["_tok"]) != set(r["_tok"])), 0)
    if sc < 0.55:
        return None
    sure = ha == 1 and hr == 1 and sc - nxt >= 0.1
    why = "alla ord i benämningen finns i receptnamnet" if ha == 1 else "liknande namn"
    if r["linked"]:
        why += f"; receptet är redan kopplat till {r['linked']} artiklar"
    return r, sure, why


def _core(desc):
    return " ".join(sorted(set(_tokens(desc))))


def build(c, u=None, today=None):
    today = today or date.today()
    import salesq
    lo = (today - timedelta(days=365)).isoformat()
    kr, qty = defaultdict(float), defaultdict(float)
    try:
        for d, cn, a, q, v, doc in salesq.lines(c, "fakturerat"):
            if d and d[:10] >= lo:
                kr[a] += v
                qty[a] += q
    except Exception:
        pass
    import recipes
    recs = recipes_for(c, u)
    rmap = {r["id"]: r for r in recs}
    links = defaultdict(list)
    for r in c.execute("SELECT f.article_number, f.recipe_id, f.kg, f.kg_set, r.name FROM r_recipe_fx f JOIN r_recipes r ON r.id=f.recipe_id "
                       "WHERE r.active=1 AND r.archived=0 ORDER BY r.updated_at DESC"):
        links[r["article_number"]].append({"recipe_id": r["recipe_id"], "name": r["name"], "kg": r["kg"], "kg_set": bool(r["kg_set"])})
    arts = [dict(r) for r in c.execute("SELECT article_number, description, unit, raw, active FROM fx_articles")]
    by_core = {}
    for a in arts:
        if links.get(a["article_number"]):
            by_core.setdefault(_core(a["description"]), (rmap.get(links[a["article_number"]][0]["recipe_id"]), a["article_number"]))
    rows = []
    for a in arts:
        nr = a["article_number"]
        ln = links.get(nr) or []
        if not ln and (not a["active"] or kr.get(nr, 0) <= 0):
            continue
        kg_fx, how = recipes._unit_kg({"unit": a["unit"], "kg": None, "kg_set": 0, "raw": a["raw"], "description": a["description"]})
        row = {"article": nr, "description": a["description"] or "", "unit": a["unit"] or "", "active": bool(a["active"]), "sales_kr": round(kr.get(nr, 0)),
               "sales_qty": round(qty.get(nr, 0), 1), "kg_fortnox": kg_fx, "kg_source": how,
               "links": [{**x, "kg_used": x["kg"] if x["kg_set"] else kg_fx} for x in ln], "suggestion": None}
        if not ln:
            sib = by_core.get(_core(a["description"]))
            s = suggest(a["description"], recs, sib if sib and sib[0] else None)
            if s:
                r, sure, why = s
                row["suggestion"] = {"recipe_id": r["id"], "name": r["name"], "sure": sure, "why": why}
        rows.append(row)
    rows.sort(key=lambda x: (-x["sales_kr"], x["article"]))
    n_lin = sum(1 for x in rows if x["links"])
    sold = [x for x in rows if x["sales_kr"] > 0]
    cov = sum(x["sales_kr"] for x in sold if x["links"]) / max(1, sum(x["sales_kr"] for x in sold)) * 100
    return {"rows": rows, "recipes": [{"id": r["id"], "name": r["name"], "linked": r["linked"]} for r in recs],
            "linked": n_lin, "unlinked": len(rows) - n_lin, "sure": sum(1 for x in rows if x["suggestion"] and x["suggestion"]["sure"]),
            "coverage_pct": round(cov, 1), "since": lo}


def api_get(h, u):
    with srv.db_lock:
        h.send_json(build(srv.db(), u))


def api_link(h, u):
    """Body: {"links": [{"article": "1007", "recipe_id": 12 | null, "kg": 0.5 (valfritt)}]} – null tar bort artikelns koppling."""
    d = h.body() or {}
    links = d.get("links") or []
    if not isinstance(links, list) or not links or len(links) > 500:
        raise srv.ApiError(400, "Inga kopplingar att spara")
    import recipes
    n = 0
    with srv.db_lock:
        c = srv.db()
        for ln in links:
            art = str(ln.get("article") or "").strip()
            if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
                raise srv.ApiError(400, f"Fortnox-artikel {art or '(tom)'} finns inte – hämta artiklar först")
            rid = ln.get("recipe_id")
            if rid in (None, "", 0):
                n += c.execute("DELETE FROM r_recipe_fx WHERE article_number=?", (art,)).rowcount
                continue
            try:
                rid = int(rid)
            except (TypeError, ValueError):
                raise srv.ApiError(400, "Ogiltigt recept")
            r = c.execute("SELECT id, active, archived FROM r_recipes WHERE id=?", (rid,)).fetchone()
            if not r or not r["active"] or r["archived"]:
                raise srv.ApiError(400, "Receptet finns inte")
            recipes._check_visible(c, rid, u)
            kg_set = 1 if ln.get("kg") not in (None, "") else 0
            kg = srv.num(ln.get("kg"), "Kg per enhet") if kg_set else 1
            if kg <= 0 or kg > 1000:
                raise srv.ApiError(400, "Kg per enhet måste vara större än 0")
            c.execute("DELETE FROM r_recipe_fx WHERE article_number=?", (art,))
            c.execute("INSERT INTO r_recipe_fx(recipe_id, article_number, kg, kg_set) VALUES(?,?,?,?)", (rid, art, kg, kg_set))
            n += 1
        c.commit()
    h.send_json({"ok": True, "count": n})


ROUTES = [("GET", r"/api/rec/fx-links", api_get, PERM),
          ("POST", r"/api/rec/fx-links", api_link, PERM)]
