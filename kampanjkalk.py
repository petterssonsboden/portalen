"""Kampanjkalkyl – lönar sig kampanjen? (etapp 3 i sälj- och marknadsstödet, Mattias 2026-12-09).

Jämför ordinarie pris och normal volym med kampanjpris och flera volymer för EN artikel:
  * produktkostnad per såld enhet: receptkalkylens material (råvara + tarm + förpackning + övrigt material per kg,
    plus förpackningsmaterial per såld enhet) + ANTAGANDE om arbete och indirekta kostnader per kg.
    Råvarupriset hämtas antingen ur receptpriset (lagerartikelns receptpris, annars lagerpriset) eller ur lagerpriset – valbart,
    eftersom de två skiljer sig för många råvaror. Receptets egen arbetsschablon ersätts av antagandet, så arbetet räknas en gång.
    Artikel utan recept: lagerpris eller Fortnox inköpspris (profit.unit_costs) – inget arbete läggs på (köpt vara).
  * kampanjkostnader: rabatt (via kampanjpriset), kundersättning per enhet och i kronor, demo, övriga direkta kostnader.
  * bruttovinst i kr och per kg, bidrag efter kampanjkostnader, skillnad mot normalfallet,
    volym och extra kg som krävs för samma bidrag som utan kampanj, och bidrag per extra kg med varning när det är noll eller negativt.
Antagande: hela volymen under kampanjperioden säljs till kampanjpris (även det kunderna annars hade köpt till ordinarie pris).

Bara beräkning. Inget sparas, inget ändras i recept, priser eller Fortnox. Lagersaldot används inte.
Känsligt: kostnader och marginaler kräver behörigheten "profit" (Lönsamhet).
"""
import re
from datetime import date, timedelta

srv = None
PERM = "profit"
WORK_PER_KG = 26.27      # antagande: arbete + indirekta kostnader per kg färdig vara (uppskattning december 2026) – ändras per kalkyl
SOURCES = {"recept": "Receptpris på råvarorna (lagerartikelns receptpris, annars lagerpriset)", "lager": "Lagerpris på råvarorna"}
DEFAULT_MULT = (1.0, 1.5, 2.0, 3.0)
REF_WEEKS = 8


def init(server_module, c):
    global srv
    srv = server_module


def _f(v, name, lo=None, hi=None, default=None):
    if v in (None, ""):
        return default
    try:
        x = float(str(v).replace(",", ".").replace(" ", "").replace(" ", ""))
    except ValueError:
        raise ValueError(f"{name} ska vara ett tal")
    if x != x or (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ValueError(f"{name} är utanför tillåtet intervall")
    return x


def _r(x, n=2):
    return None if x is None else round(x, n) + 0.0


def _sv(x, n=0):
    return f"{x:,.{n}f}".replace(",", " ").replace(".", ",")


# ------------------------------------------------------------------ produktkostnad
def _last_inv(c):
    """Senaste fakturerade inköpspris per artikel (leverantörsfakturor, ej makulerade) – samma regel som receptmodulen, läses direkt."""
    out = {}
    try:
        for art, price in c.execute("SELECT r.article_number, r.price FROM fx_sinvoice_rows r JOIN fx_sinvoices i ON i.given_number=r.given_number "
                                    "WHERE r.article_number<>'' AND r.price IS NOT NULL AND i.cancelled=0 ORDER BY i.invoice_date, i.given_number"):
            out[art] = price
    except Exception:
        pass
    return out


def _raw_per_kg(c, rid, source):
    """Material per kg färdig vara ur receptet med vald råvaruprissättning. Returnerar dict eller None."""
    import recipes
    r = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
    if not r:
        return None
    has_rp = "recipe_price" in {x[1] for x in c.execute("PRAGMA table_info(items)")}
    total = raw = 0.0
    missing, diff = [], []
    inv = None
    for l in c.execute("SELECT l.weight, g.name AS gname, g.item_id, g.item_factor, g.price, g.fx_article, i.price AS ip, i.needs_price AS inp, "
                       f"{'i.recipe_price' if has_rp else 'NULL'} AS irp, i.kg_per_unit AS ikg, i.active AS iact, fa.purchase_price AS fxp "
                       "FROM r_lines l JOIN r_ingredients g ON g.id=l.ingredient_id LEFT JOIN items i ON i.id=g.item_id "
                       "LEFT JOIN fx_articles fa ON fa.article_number=g.fx_article WHERE l.recipe_id=?", (rid,)):
        w = l["weight"] or 0
        total += w
        if l["item_id"] and l["iact"]:
            fac = (l["ikg"] or l["item_factor"]) or 1
            stock = (0 if l["inp"] else (l["ip"] or 0)) / fac
            rec = (l["irp"] / fac) if l["irp"] is not None else stock
            p = rec if source == "recept" else stock
            if w > 0 and rec and stock and abs(rec - stock) / max(rec, stock) > 0.05:
                diff.append(l["gname"])
        elif l["fx_article"]:
            if not l["fxp"] and inv is None:
                inv = _last_inv(c)
            p = (l["fxp"] or (inv or {}).get(l["fx_article"]) or 0) / (l["item_factor"] or 1)
        else:
            p = l["price"] or 0
        if w > 0 and not p:
            missing.append(l["gname"])
        raw += w * p
    red = r["reduction"] or 0
    final = total * (1 - red / 100)
    if final <= 0:
        return None
    casing = r["casing_cost"] or 0
    cc = recipes._jobj(r["casing_calc"])
    if cc and cc.get("item_id"):
        it = c.execute("SELECT price, needs_price, active FROM items WHERE id=?", (int(cc["item_id"]),)).fetchone()
        if it and it["active"] and not it["needs_price"]:
            v = recipes.casing_cost_from(cc, it["price"], red)
            if v is not None:
                casing = v
    other = sum((m["qty"] or 0) * (m["price"] or 0) for m in c.execute(
        "SELECT m.qty, i.price FROM r_recipe_materials m JOIN items i ON i.id=m.item_id WHERE m.recipe_id=? AND i.active=1", (rid,)))
    return {"recipe": r["name"], "recipe_id": rid, "raw": raw / final, "casing": casing, "pack": r["pack_cost"] or 0, "other": other,
            "recipe_work": r["work_cost"] or 0, "missing": missing, "price_diff": diff}


def product_cost(c, art, source="recept", work_per_kg=WORK_PER_KG, recipe_id=None):
    """Kostnad per såld enhet för en Fortnox-artikel. {per_unit, kg, parts, source, label, missing, notes} eller {error}.
    recipe_id: räkna på ett valt recept när artikeln inte är kopplad till något (vikten tas då ur Fortnox eller benämningen)."""
    import recipes
    a = c.execute("SELECT article_number, description, unit, raw FROM fx_articles WHERE article_number=?", (art,)).fetchone()
    if not a:
        return {"error": f"Artikeln {art} finns inte i Fortnox-registret"}
    notes = []
    if recipe_id:
        r = c.execute("SELECT id FROM r_recipes WHERE id=? AND active=1", (int(recipe_id),)).fetchone()
        if not r:
            return {"error": "Receptet finns inte"}
        fx = {"recipe_id": r[0], "kg": None, "kg_set": 0}
        notes.append("Receptet är valt i kalkylen – artikeln är inte kopplad till det i receptregistret.")
    else:
        fx = c.execute("SELECT f.recipe_id, f.kg, f.kg_set FROM r_recipe_fx f JOIN r_recipes r ON r.id=f.recipe_id AND r.active=1 AND r.archived=0 "
                       "WHERE f.article_number=? ORDER BY r.updated_at DESC LIMIT 1", (art,)).fetchone()
    if fx:
        kg, how = recipes._unit_kg({"unit": a["unit"], "kg": fx["kg"], "kg_set": fx["kg_set"], "raw": a["raw"], "description": a["description"]})
        m = _raw_per_kg(c, fx["recipe_id"], source)
        if m and kg:
            pm = sum((x["qty"] or 0) * (x["price"] or 0) for x in c.execute(
                "SELECT m.qty, i.price FROM r_fx_materials m JOIN items i ON i.id=m.item_id WHERE m.article_number=? AND i.active=1", (art,)))
            parts = {"ravara": m["raw"] * kg, "tarm": m["casing"] * kg, "forpackning": m["pack"] * kg + pm, "ovrigt_material": m["other"] * kg,
                     "arbete_indirekt": work_per_kg * kg}
            if m["missing"]:
                notes.append("Pris saknas på " + ", ".join(m["missing"][:6]) + (" m.fl." if len(m["missing"]) > 6 else "") + " – kostnaden blir för låg.")
            if m["price_diff"]:
                notes.append(f"Lagerpris och receptpris skiljer sig mer än 5 % för {len(m['price_diff'])} råvaror i receptet ("
                             + ", ".join(m["price_diff"][:4]) + (" m.fl." if len(m["price_diff"]) > 4 else "") + "). Jämför de två råvarukällorna.")
            if not parts["forpackning"]:
                notes.append("Förpackningskostnad saknas i receptet och på artikeln – kostnaden blir för låg om varan förpackas.")
            if m["recipe_work"]:
                notes.append(f"Receptets arbetsschablon {_sv(m['recipe_work'], 2)} kr/kg är ersatt av antagandet {_sv(work_per_kg, 2)} kr/kg.")
            return {"per_unit": sum(parts.values()), "kg": kg, "kg_source": how, "recipe_id": fx["recipe_id"], "parts": {k: _r(v, 4) for k, v in parts.items()},
                    "source": "recept", "label": f"Receptkalkyl: {m['recipe']} ({SOURCES[source].split(' (')[0].lower()})",
                    "missing": m["missing"], "notes": notes, "work_per_kg": work_per_kg}
        notes.append("Receptet saknar vikt" if not m else "Vikten per såld enhet saknas – receptkalkylen kan inte användas.")
    import profit
    uc = profit.unit_costs(c).get(art)
    import kpi
    kg = kpi._weights(c).get(art)
    if not uc:
        return {"error": "Ingen produktkostnad finns för artikeln (recept, lagerpris eller Fortnox inköpspris saknas)", "notes": notes, "kg": kg}
    notes.append("Ingen receptkalkyl: kostnaden är " + uc["label"].lower() + ". Arbete och indirekta kostnader är inte pålagda (köpt eller oreceptad vara).")
    return {"per_unit": uc["cost"], "kg": kg, "kg_source": "fortnox" if kg else None, "parts": None, "source": uc["source"], "label": uc["label"],
            "missing": [], "notes": notes, "work_per_kg": 0}


# ------------------------------------------------------------------ underlag: pris och normal volym
def ordinary_price(c, art, price_list):
    if price_list:
        r = c.execute("SELECT price FROM fx_prices WHERE price_list=? AND article_number=? AND price IS NOT NULL ORDER BY from_qty LIMIT 1",
                      (price_list, art)).fetchone()
        if r:
            return r[0], f"prislista {price_list}"
    r = c.execute("SELECT sales_price FROM fx_articles WHERE article_number=?", (art,)).fetchone()
    if r and r[0]:
        return r[0], "artikelns försäljningspris i Fortnox"
    return None, None


def normal_volume(c, art, price_list, before, weeks=REF_WEEKS, today=None):
    """Fakturerad volym per vecka de `weeks` hela veckorna före `before` (måndag), kunder på prislistan (alla om ingen).
    Pågående vecka räknas aldrig (den är inte färdigfakturerad)."""
    import salesq
    today = today or date.today()
    end = min(before - timedelta(days=before.weekday()), today - timedelta(days=today.weekday()))
    start = end - timedelta(weeks=weeks)
    F, T = start.isoformat(), (end - timedelta(days=1)).isoformat()
    chain = {r[0] for r in c.execute("SELECT customer_number FROM fx_customers WHERE price_list=?", (price_list,))} if price_list else None
    q = kr = 0.0
    for d, cn, a, qn, v, doc in salesq.lines(c, "fakturerat"):
        if a != art or not d or not (F <= d[:10] <= T) or (chain is not None and cn not in chain):
            continue
        q += qn
        kr += v
    return {"per_week": q / weeks, "kr_per_week": kr / weeks, "from": F, "to": T, "weeks": weeks,
            "basis": f"fakturerat {F}–{T}" + (f", kunder på prislistan {price_list}" if price_list else ", alla kunder")}


# ------------------------------------------------------------------ kalkyl
def calc(c, a, today=None, costs_ok=True):
    """a: artikel, prislista, kampanj (id), ordinarie_pris, kampanjpris | rabatt_pct, veckor, normal_volym (antal för hela perioden),
    volymer (lista med antal för hela perioden), kundersattning_per_enhet, kundersattning_kr, demo_kr, ovriga_kr,
    arbete_per_kg, ravarupris ('recept'|'lager'). Utan costs_ok redovisas bara pris och volym."""
    today = today or date.today()
    notes, warn = [], []
    camp = None
    art = str(a.get("artikel") or "").strip()
    pl = str(a.get("prislista") or a.get("kedja") or "").strip()
    disc = _f(a.get("rabatt_pct"), "rabatt_pct", 0, 100)
    if a.get("kampanj") not in (None, ""):
        kv = str(a["kampanj"]).strip()
        r = c.execute("SELECT * FROM camp WHERE id=?", (int(kv),)).fetchone() if kv.isdigit() else None
        if not r:
            raise ValueError("Kampanjen finns inte – ange kampanjens id")
        camp = dict(r)
        pl = pl or camp["price_list"]
        rows = c.execute("SELECT article_number, discount_pct FROM camp_rows WHERE camp_id=? ORDER BY sort, id", (camp["id"],)).fetchall()
        if not art:
            if len(rows) != 1:
                raise ValueError("Kampanjen har " + (f"{len(rows)} artiklar" if rows else "inga artiklar") + " – ange artikel (" + ", ".join(x[0] for x in rows[:12]) + ")")
            art = rows[0][0]
        hit = [x for x in rows if x[0] == art]
        if not hit:
            raise ValueError(f"Artikeln {art} ingår inte i kampanjen")
        if disc is None and a.get("kampanjpris") in (None, ""):
            disc = hit[0][1] or 0
    if not art:
        raise ValueError("Ange artikel (artikelnummer i Fortnox)")
    ar = c.execute("SELECT article_number, description, unit FROM fx_articles WHERE article_number=?", (art,)).fetchone()
    if not ar:
        raise ValueError(f"Artikeln {art} finns inte i Fortnox-registret")
    unit = (ar["unit"] or "st").lower()

    # period
    if camp:
        f0, t0 = date.fromisoformat(camp["date_from"][:10]), date.fromisoformat(camp["date_to"][:10])
        weeks_def = max(1, round(((t0 - f0).days + 1) / 7))
    else:
        f0, weeks_def = today + timedelta(days=7 - today.weekday()), 1
    weeks = _f(a.get("veckor"), "veckor", 0.2, 52, weeks_def)

    # priser
    p0 = _f(a.get("ordinarie_pris"), "ordinarie_pris", 0)
    p0_src = "angivet"
    if p0 is None:
        p0, p0_src = ordinary_price(c, art, pl)
        if p0 is None:
            raise ValueError("Ordinarie pris saknas – ange ordinarie_pris")
    p1 = _f(a.get("kampanjpris"), "kampanjpris", 0)
    if p1 is None:
        if disc is None:
            raise ValueError("Ange kampanjpris eller rabatt_pct")
        p1 = round(p0 * (1 - disc / 100), 2)
        p1_src = f"ordinarie pris − {_sv(disc, 1 if disc % 1 else 0)} %" + (" (kampanjregistret)" if camp else "")
    else:
        p1_src = "angivet"
    disc_pct = (1 - p1 / p0) * 100 if p0 else None

    # normal volym för perioden
    nv = _f(a.get("normal_volym"), "normal_volym", 0)
    ref = None
    if nv is None:
        ref = normal_volume(c, art, pl, f0, today=today)
        nv = ref["per_week"] * weeks
        nv_src = f"snitt {_sv(ref['per_week'], 1)} {unit}/vecka × {_sv(weeks, 1 if weeks % 1 else 0)} {'vecka' if weeks == 1 else 'veckor'} ({ref['basis']})"
        if nv <= 0:
            warn.append("Ingen försäljning av artikeln de senaste åtta veckorna i urvalet – ange normal_volym för att jämföra.")
    else:
        nv_src = "angiven"
    vols = a.get("volymer")
    if isinstance(vols, str):
        vols = [x for x in re.split(r"[;\s]+|,(?!\d)", vols) if x.strip()]
    vols = [_f(v, "volymer", 0) for v in (vols or [])] or [round(nv * m, 1) for m in DEFAULT_MULT if nv > 0]
    vols = sorted(set(v for v in vols if v is not None))[:8]

    comp_unit = _f(a.get("kundersattning_per_enhet"), "kundersattning_per_enhet", 0, default=0.0)
    comp_kr = _f(a.get("kundersattning_kr"), "kundersattning_kr", 0, default=0.0)
    demo = _f(a.get("demo_kr"), "demo_kr", 0, default=0.0)
    other = _f(a.get("ovriga_kr"), "ovriga_kr", 0, default=0.0)
    fixed = comp_kr + demo + other

    out = {"artikel": art, "benamning": ar["description"] or "", "enhet": unit, "prislista": pl or None,
           "kampanj": {"id": camp["id"], "namn": camp["name"], "prislista": camp["price_list"], "fran": camp["date_from"], "till": camp["date_to"], "status": camp["status"]} if camp else None,
           "period_veckor": weeks, "ordinarie_pris": _r(p0), "ordinarie_pris_kalla": p0_src, "kampanjpris": _r(p1), "kampanjpris_kalla": p1_src,
           "rabatt_pct": _r(disc_pct, 1), "normal_volym": _r(nv, 1), "normal_volym_kalla": nv_src,
           "kampanjkostnader": {"kundersattning_per_enhet": comp_unit, "kundersattning_kr": comp_kr, "demo_kr": demo, "ovriga_kr": other, "fasta_totalt": _r(fixed)}}
    if p1 >= p0:
        warn.append("Kampanjpriset är inte lägre än ordinarie pris.")
    import prodbesked   # produktionens besked för kampanjveckan (etapp 4)
    pwk = prodbesked.monday(f0)
    pb = prodbesked.describe(prodbesked.commits(c, [pwk]).get((pwk.isoformat(), art)), unit)
    pb["vecka"], pb["vecka_fran"] = pwk.isocalendar()[1], pwk.isoformat()
    pb["galler"] = "All försäljning av artikeln med leveransdag den veckan, inte bara kampanjen."
    out["produktionsbesked"] = pb

    if not costs_ok:
        out["kostnad_dold"] = True
        out["scenarier"] = [{"volym": v, "intakt": _r(v * p1, 0), "ordinarie_intakt_normalvolym": _r(nv * p0, 0)} for v in vols]
        out["varningar"] = warn
        out["forutsattningar"] = ["Kostnad, bruttovinst och bidrag visas bara för användare med behörighet till Lönsamhet i Portalen."]
        return out

    source = str(a.get("ravarupris") or "recept").lower()
    if source not in SOURCES:
        raise ValueError("ravarupris ska vara recept eller lager")
    work = _f(a.get("arbete_per_kg"), "arbete_per_kg", 0, 500, WORK_PER_KG)
    man = _f(a.get("produktkostnad_per_enhet"), "produktkostnad_per_enhet", 0)
    if man is not None:
        import kpi
        kgm = _f(a.get("kg_per_enhet"), "kg_per_enhet", 0.001, 100) or kpi._weights(c).get(art)
        pc = {"per_unit": man, "kg": kgm, "kg_source": "angiven" if a.get("kg_per_enhet") else ("fortnox" if kgm else None), "parts": None,
              "source": "angiven", "label": "Angiven i kalkylen (inte ur recept eller lager)", "notes": ["Produktkostnaden är inskriven för hand och inte kontrollerad mot recept eller lager."],
              "work_per_kg": None}
    else:
        rid = a.get("recept_id")
        pc = product_cost(c, art, source, work, int(rid) if str(rid or "").strip().isdigit() else None)
    out["produktkostnad"] = {k: pc.get(k) for k in ("label", "source", "parts", "notes", "kg_source", "work_per_kg", "recipe_id")}
    out["produktkostnad"]["ravarupris"] = SOURCES[source] if pc.get("source") == "recept" else None
    if pc.get("error"):
        warn.append(pc["error"] + ". Välj ett recept eller skriv in produktkostnad per enhet.")
        out.update({"varningar": warn, "scenarier": [], "forutsattningar": []})
        return out
    C, kg = pc["per_unit"], pc.get("kg")
    out["produktkostnad"]["per_enhet"] = _r(C)
    out["produktkostnad"]["per_kg"] = _r(C / kg) if kg else None
    out["kg_per_enhet"] = _r(kg, 4) if kg else None
    if pc["source"] in ("fortnox", "stock", "angiven"):
        warn.append("Produktkostnaden är " + ("inskriven för hand" if pc["source"] == "angiven" else "en uppskattning (" + pc["label"].lower() + ")") + " – kontrollera den innan beslut.")
    if not kg:
        warn.append("Vikt per enhet saknas – kg-beräkningarna kan inte göras.")
    m0, m1 = p0 - C, p1 - C - comp_unit
    base = nv * m0
    out["normalfall"] = {"volym": _r(nv, 1), "kg": _r(nv * kg, 1) if kg else None, "intakt": _r(nv * p0, 0), "produktkostnad": _r(nv * C, 0),
                         "bruttovinst": _r(base, 0), "bruttovinst_per_kg": _r(m0 / kg) if kg else None,
                         "marginal_pct": _r(m0 / p0 * 100, 1) if p0 else None, "per_enhet": _r(m0)}
    out["kampanj_per_enhet"] = {"pris": _r(p1), "kostnad": _r(C), "kundersattning": _r(comp_unit), "bidrag": _r(m1),
                                "bidrag_per_kg": _r(m1 / kg) if kg else None, "marginal_pct": _r((p1 - C) / p1 * 100, 1) if p1 else None}
    if m0 <= 0:
        warn.append("Artikeln ger ingen bruttovinst ens till ordinarie pris med den här produktkostnaden.")
    if m1 <= 0:
        warn.append("Varje enhet som säljs till kampanjpris ger förlust efter produktkostnad och kundersättning – ingen volym gör kampanjen lönsam.")
    sc = []
    for v in vols:
        gp = v * (p1 - C)
        contrib = v * m1 - fixed
        extra = v - nv
        diff = contrib - base
        per_x = diff / (extra * kg) if kg and extra > 0 else None
        row = {"volym": v, "faktor": _r(v / nv, 2) if nv else None, "kg": _r(v * kg, 1) if kg else None, "extra_kg": _r(extra * kg, 1) if kg else None,
               "intakt": _r(v * p1, 0), "produktkostnad": _r(v * C, 0), "bruttovinst": _r(gp, 0), "bruttovinst_per_kg": _r((p1 - C) / kg) if kg else None,
               "kampanjkostnader": _r(v * comp_unit + fixed, 0), "bidrag": _r(contrib, 0), "skillnad_mot_normal": _r(diff, 0),
               "bidrag_per_extra_kg": _r(per_x)}
        if per_x is not None and per_x <= 0:
            row["varning"] = "Bidraget per extra kg är noll eller negativt – den extra volymen tjänar inte in kampanjen."
        elif extra <= 0 and diff < 0:
            row["varning"] = "Ingen extra volym: kampanjen kostar rabatten och kampanjkostnaderna."
        sc.append(row)
    out["scenarier"] = sc
    if pb["finns"]:
        for row in sc:
            if row["volym"] > pb["antal"]:
                row["over_besked"] = True
    if m1 > 0:
        be = (base + fixed) / m1
        out["nollpunkt"] = {"volym": _r(be, 1), "faktor": _r(be / nv, 2) if nv else None, "kg": _r(be * kg, 1) if kg else None,
                            "extra_volym": _r(be - nv, 1), "extra_kg": _r((be - nv) * kg, 1) if kg else None,
                            "text": f"Kampanjen måste sälja {_sv(be)} {unit}" + (f" ({_sv(be * kg)} kg)" if kg and unit != "kg" else "")
                                    + (f", {_sv(be / nv, 1)} gånger normal volym ({_sv(be - nv)} {unit} extra)" if nv else "") + ", för att ge samma bidrag som utan kampanj."}
    else:
        out["nollpunkt"] = None
    if pb["finns"] and out["nollpunkt"] and pb["antal"] < out["nollpunkt"]["volym"]:
        warn.append(f"Produktionens besked för vecka {pb['vecka']} ({_sv(pb['antal'])} {unit}, {pb['status_sv'].lower()}) räcker inte till nollpunkten "
                    f"({_sv(out['nollpunkt']['volym'])} {unit}) – och beskedet ska räcka till all försäljning den veckan.")
    elif not pb["finns"]:
        warn.append(f"Produktionen har inte lämnat besked för vecka {pb['vecka']} – kontrollera att volymen kan tillverkas.")
    out["varningar"] = warn
    out["forutsattningar"] = [
        "Hela volymen under kampanjperioden räknas till kampanjpris, även det kunderna annars hade köpt till ordinarie pris.",
        "Produktkostnaden är en kalkyl (recept eller lagerpris), inte den redovisade kostnaden i bokföringen. "
        + (f"Arbete och indirekta kostnader är ett antagande: {_sv(work, 2)} kr/kg." if pc.get("source") == "recept" else ""),
        "Bidrag = bruttovinst minus kundersättning, demo och övriga kampanjkostnader. Bidrag per extra kg = skillnaden mot normalfallet delad med de extra kilona.",
        "Priser och belopp är exkl. moms och utan emballage och frakt.",
        "Lagersaldot används inte. Kontrollera tillgång och produktionens besked före orderbekräftelse.",
        "Kalkylen sparas inte och ändrar ingenting i Portalen eller Fortnox."]
    return out


# ------------------------------------------------------------------ webb
def api_meta(h, u):
    with srv.db_lock:
        c = srv.db()
        today = date.today().isoformat()
        camps = [{"id": r["id"], "name": r["name"], "price_list": r["price_list"], "date_from": r["date_from"], "date_to": r["date_to"], "status": r["status"],
                  "articles": [x[0] for x in c.execute("SELECT article_number FROM camp_rows WHERE camp_id=? ORDER BY sort, id", (r["id"],))]}
                 for r in c.execute("SELECT * FROM camp WHERE date_to>=? ORDER BY date_from, price_list LIMIT 60",
                                    ((date.today() - timedelta(days=120)).isoformat(),))]
        lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_prices WHERE price_list<>''")})
        recs = [{"id": r[0], "name": r[1]} for r in c.execute("SELECT id, name FROM r_recipes WHERE active=1 AND archived=0 ORDER BY name COLLATE NOCASE")]
        linked = {r[0] for r in c.execute("SELECT f.article_number FROM r_recipe_fx f JOIN r_recipes r ON r.id=f.recipe_id AND r.active=1 AND r.archived=0")}
        arts = [{"nr": r[0], "name": r[1] or "", "unit": r[2] or "", "recipe": r[0] in linked} for r in
                c.execute("SELECT article_number, description, unit FROM fx_articles WHERE active=1 ORDER BY article_number")]
    h.send_json({"campaigns": camps, "price_lists": lists, "articles": arts, "recipes": recs, "work_per_kg": WORK_PER_KG, "sources": SOURCES, "today": today})


def api_calc(h, u):
    b = h.body() or {}
    try:
        with srv.db_lock:
            res = calc(srv.db(), b)
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    h.send_json(res)


ROUTES = [("GET", r"/api/kampanjkalkyl", api_meta, PERM),
          ("POST", r"/api/kampanjkalkyl", api_calc, PERM)]
