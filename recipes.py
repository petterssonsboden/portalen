"""
Receptdelen: ingredienser (med näringsvärden och pris), receptgrupper, recept med rader och versionshistorik.
Funktionerna här anropas av servern som route-hanterare: fn(handler, user, *id).
Beräkningarna (näring, kostnad, sats, kötthalt) görs i static/recipecalc.js.
"""
import json
import math
import os
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS r_ingredient_groups (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  raw INTEGER NOT NULL DEFAULT 0,       -- 1 = räknas som "råvara" i satsningslistan (kött, spädning, lake)
  species TEXT NOT NULL DEFAULT '',     -- pig / mammal / poultry för kötthaltsberäkning
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS r_ingredients (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  group_id INTEGER NOT NULL REFERENCES r_ingredient_groups(id),
  is_meat INTEGER NOT NULL DEFAULT 0,
  protein REAL NOT NULL DEFAULT 0, collagen REAL NOT NULL DEFAULT 0, fat REAL NOT NULL DEFAULT 0,
  fat_sat REAL NOT NULL DEFAULT 0, carbs REAL NOT NULL DEFAULT 0, sugar REAL NOT NULL DEFAULT 0,
  water REAL NOT NULL DEFAULT 0, salt REAL NOT NULL DEFAULT 0, sodium REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  item_id INTEGER REFERENCES items(id),  -- koppling till lagerartikel (pris hämtas därifrån)
  item_factor REAL NOT NULL DEFAULT 1,   -- kg per lagerenhet (t.ex. 2,04 om lagret räknar i påsar à 2,04 kg)
  active INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT, updated_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS r_groups (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS r_recipes (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  customer TEXT NOT NULL DEFAULT '',
  date TEXT NOT NULL DEFAULT '',
  signature TEXT NOT NULL DEFAULT '',
  batch_weight REAL NOT NULL DEFAULT 0,
  reduction REAL NOT NULL DEFAULT 0,
  work_cost REAL NOT NULL DEFAULT 0, pack_cost REAL NOT NULL DEFAULT 0,
  casing_cost REAL NOT NULL DEFAULT 0, margin REAL NOT NULL DEFAULT 0,
  info TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT, updated_at TEXT, updated_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS r_recipe_groups (
  recipe_id INTEGER NOT NULL REFERENCES r_recipes(id),
  group_id INTEGER NOT NULL REFERENCES r_groups(id),
  PRIMARY KEY (recipe_id, group_id)
);
CREATE TABLE IF NOT EXISTS r_lines (
  id INTEGER PRIMARY KEY,
  recipe_id INTEGER NOT NULL REFERENCES r_recipes(id),
  ingredient_id INTEGER NOT NULL REFERENCES r_ingredients(id),
  weight REAL NOT NULL DEFAULT 0,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_r_lines_recipe ON r_lines(recipe_id);
CREATE INDEX IF NOT EXISTS idx_r_lines_ingr ON r_lines(ingredient_id);
CREATE TABLE IF NOT EXISTS r_versions (
  id INTEGER PRIMARY KEY,
  recipe_id INTEGER NOT NULL REFERENCES r_recipes(id),
  ts TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id),
  data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r_versions ON r_versions(recipe_id);
-- receptets produkter i Fortnox (t.ex. 10012 till ICA/Coop och 310012 till Willys) och vikt per såld enhet
-- övrigt material per såld Fortnox-artikel (förpackningsfilm, etikett, tråg …), kopplat till en lagerartikel
CREATE TABLE IF NOT EXISTS r_fx_materials (
  article_number TEXT NOT NULL,
  item_id INTEGER NOT NULL,
  qty REAL NOT NULL DEFAULT 1,      -- i lagerartikelns enhet per såld enhet
  deduct INTEGER NOT NULL DEFAULT 0, -- 1 = dras från lagret när ordern är klar
  PRIMARY KEY (article_number, item_id)
);
-- övrigt material per kg färdig vara på receptet (följer vikten), kopplat till en lagerartikel
CREATE TABLE IF NOT EXISTS r_recipe_materials (
  recipe_id INTEGER NOT NULL,
  item_id INTEGER NOT NULL,
  qty REAL NOT NULL DEFAULT 0,       -- i lagerartikelns enhet per kg färdig vara
  deduct INTEGER NOT NULL DEFAULT 0, -- 1 = dras från lagret för sålda kg (via receptets Fortnox-produkter)
  PRIMARY KEY (recipe_id, item_id)
);
-- rökprogram som kan väljas på recepten och skrivs ut på satsningslistan
CREATE TABLE IF NOT EXISTS r_smoke (
  id INTEGER PRIMARY KEY,
  number TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  steps TEXT NOT NULL DEFAULT '[]',  -- JSON: [{temp, core, rh, type, until ("Tid"/"Kärna"), time}, ...]
  note TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS r_recipe_fx (
  recipe_id INTEGER NOT NULL,
  article_number TEXT NOT NULL,
  kg REAL NOT NULL DEFAULT 1,
  PRIMARY KEY (recipe_id, article_number)
);
-- originalrecept: varje recept kan alltid återställas hit
CREATE TABLE IF NOT EXISTS r_originals (
  recipe_id INTEGER PRIMARY KEY,
  data TEXT NOT NULL,
  ts TEXT NOT NULL,
  user_id INTEGER
);
"""

NUTRIENTS = ("protein", "collagen", "fat", "fat_sat", "carbs", "sugar", "water", "salt", "sodium")
ALLERGENS = ("gluten", "kraftdjur", "agg", "fisk", "jordnot", "soja", "mjolk", "notter", "selleri", "senap", "sesam", "sulfit", "lupin", "blotdjur")
HEAD_FIELDS = ("name", "customer", "date", "signature", "info")
INFO_FIELDS = ("name", "customer", "date", "signature")  # uppgifter om receptet, inte innehållet – påverkar inte "ändrad"
COST_FIELDS = ("work_cost", "pack_cost", "casing_cost", "margin")

# Sätts av server.py vid start
srv = None



def _jobj(v):
    """JSON-objekt (tarmkalkyl, ingrediensordning) – tål tomt, felaktigt och dubbelkodat (sträng i sträng)."""
    for _ in range(3):
        if isinstance(v, dict):
            return v
        if not isinstance(v, str) or not v.strip():
            return None
        try:
            v = json.loads(v)
        except ValueError:
            return None
    return v if isinstance(v, dict) else None


def _jdump(v, limit=None):
    o = _jobj(v)
    if not o:
        return ""
    t = json.dumps(o, ensure_ascii=False)
    return t[:limit] if limit else t

def init(server_module, conn, seed_path):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM r_recipes").fetchone()[0] == 0 and os.path.exists(seed_path):
        d = json.load(open(seed_path, encoding="utf-8"))
        ts = srv.now()
        for i, g in enumerate(d["ingredient_groups"]):
            conn.execute("INSERT INTO r_ingredient_groups(id,name,raw,species,sort) VALUES(?,?,?,?,?)",
                         (g["id"], g["name"], int(g["raw"]), g["species"], i))
        for it in d["ingredients"]:
            conn.execute(f"INSERT INTO r_ingredients(id,name,group_id,is_meat,{','.join(NUTRIENTS)},price,updated_at) "
                         f"VALUES(?,?,?,?,{','.join('?' * len(NUTRIENTS))},?,?)",
                         (it["id"], it["name"], it["group_id"], int(it["is_meat"]),
                          *[it[n] for n in NUTRIENTS], it["price"], ts))
        for g in d["recipe_groups"]:
            conn.execute("INSERT INTO r_groups(id,name,sort) VALUES(?,?,?)", (g["id"], g["name"], g["sort"]))
        for r in d["recipes"]:
            conn.execute("INSERT INTO r_recipes(id,name,customer,date,signature,batch_weight,reduction,work_cost,"
                         "pack_cost,casing_cost,margin,info,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (r["id"], r["name"], r["customer"], r["date"], r["signature"], r["batch_weight"],
                          r["reduction"], r["work_cost"], r["pack_cost"], r["casing_cost"], r["margin"], r["info"],
                          ts, ts))
            for g in r["groups"]:
                conn.execute("INSERT OR IGNORE INTO r_recipe_groups VALUES(?,?)", (r["id"], g))
            for i, ln in enumerate(r["lines"]):
                conn.execute("INSERT INTO r_lines(recipe_id,ingredient_id,weight,sort) VALUES(?,?,?,?)",
                             (r["id"], ln["ingredient_id"], ln["weight"], i))
        print(f"Läste in {len(d['recipes'])} recept och {len(d['ingredients'])} ingredienser.")
    icols = {r[1] for r in conn.execute("PRAGMA table_info(r_ingredients)")}
    if "decl_name" not in icols:
        # ingrediensförteckning: vad insatsvaran heter i deklarationen, och tillsatser som alltid hamnar sist
        conn.execute("ALTER TABLE r_ingredients ADD COLUMN decl_name TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE r_ingredients ADD COLUMN decl_last TEXT NOT NULL DEFAULT ''")
    if "kg_per_unit" not in {r[1] for r in conn.execute("PRAGMA table_info(items)")}:
        # förpackningsvikt på lagerartikeln; hämtas från ingredienskopplingarnas "kg per lagerenhet"
        conn.execute("ALTER TABLE items ADD COLUMN kg_per_unit REAL")
        for r in conn.execute("SELECT g.item_id, g.item_factor, COUNT(l.id) AS n FROM r_ingredients g LEFT JOIN r_lines l ON l.ingredient_id=g.id "
                              "WHERE g.item_id IS NOT NULL AND g.item_factor<>1 GROUP BY g.id ORDER BY n").fetchall():
            conn.execute("UPDATE items SET kg_per_unit=? WHERE id=?", (r["item_factor"], r["item_id"]))  # mest använda vinner
    icols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    if "price_auto" not in icols:
        # färdigvaror: lagerpriset räknas från receptets självkostnad med lagerpriser (1 = på när artikeln går att koppla)
        conn.execute("ALTER TABLE items ADD COLUMN price_auto INTEGER NOT NULL DEFAULT 1")
        conn.execute("ALTER TABLE items ADD COLUMN price_recipe_id INTEGER")
        conn.execute("ALTER TABLE items ADD COLUMN price_calc TEXT NOT NULL DEFAULT ''")
    if "source" not in {r[1] for r in conn.execute("PRAGMA table_info(price_history)")}:
        conn.execute("ALTER TABLE price_history ADD COLUMN source TEXT NOT NULL DEFAULT ''")  # t.ex. "Recept: Parisare"
    if "allergens" not in {r[1] for r in conn.execute("PRAGMA table_info(r_ingredients)")}:
        conn.execute("ALTER TABLE r_ingredients ADD COLUMN allergens TEXT NOT NULL DEFAULT ''")  # t.ex. "senap,selleri"
    if "casing_calc" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        conn.execute("ALTER TABLE r_recipes ADD COLUMN casing_calc TEXT NOT NULL DEFAULT ''")  # tarmkalkyl (pris, diameter …)
    if "kg_set" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipe_fx)")}:
        # 1 = vikten är inskriven för hand, 0 = hämtas från Fortnox (vikt) eller benämningen (t.ex. "400g")
        conn.execute("ALTER TABLE r_recipe_fx ADD COLUMN kg_set INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE r_recipe_fx SET kg_set=1 WHERE kg<>1")  # redan inskrivna vikter behålls
    if "decl_order" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        conn.execute("ALTER TABLE r_recipes ADD COLUMN decl_order TEXT NOT NULL DEFAULT ''")  # egen ordning i ingrediensförteckningen
    if "smoke_id" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        conn.execute("ALTER TABLE r_recipes ADD COLUMN smoke_id INTEGER")  # valt rökprogram (r_smoke)
    if conn.execute("SELECT value FROM settings WHERE key='smoke_seed_v1'").fetchone() is None:
        # rökprogrammen från rökklistan läggs in en gång (kan sedan ändras i appen)
        f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rokprogram.json")
        if os.path.exists(f) and not conn.execute("SELECT 1 FROM r_smoke").fetchone():
            for p in json.load(open(f, encoding="utf-8")):
                steps = [dict(zip(("temp", "core", "rh", "type", "until", "time"), st)) for st in p.get("steps") or []]
                conn.execute("INSERT INTO r_smoke(number,name,steps,note) VALUES(?,?,?,?)",
                             (p["number"], p["name"], json.dumps(steps, ensure_ascii=False), p.get("note") or ""))
        conn.execute("INSERT INTO settings(key,value) VALUES('smoke_seed_v1','1')")
    if "hidden" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        conn.execute("ALTER TABLE r_recipes ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")  # dolt: bara admin ser receptet
    if "archived" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        # gamla original: sparas som säkerhetskopia när ett nytt original sätts, syns bara under "Gamla original"
        conn.execute("ALTER TABLE r_recipes ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE r_recipes SET archived=1, hidden=1 WHERE hidden=1 AND name LIKE '% (gamla%)'")
    if "modified" not in {r[1] for r in conn.execute("PRAGMA table_info(r_recipes)")}:
        conn.execute("ALTER TABLE r_recipes ADD COLUMN modified INTEGER NOT NULL DEFAULT 0")
    if conn.execute("SELECT value FROM settings WHERE key='rec_mod_v3'").fetchone() is None:
        for (rid,) in conn.execute("SELECT recipe_id FROM r_originals").fetchall():
            _refresh_modified(conn, rid)
        conn.execute("INSERT INTO settings(key,value) VALUES('rec_mod_v3','1')")
    # rätta tarmkalkyl/ingrediensordning som sparats dubbelkodade eller trasiga
    for rid, cc, do in conn.execute("SELECT id, casing_calc, decl_order FROM r_recipes WHERE casing_calc<>'' OR decl_order<>''").fetchall():
        ncc, ndo = _jdump(cc), _jdump(do)
        if ncc != (cc or "") or ndo != (do or ""):
            conn.execute("UPDATE r_recipes SET casing_calc=?, decl_order=? WHERE id=?", (ncc, ndo, rid))
    # recept som saknar original får sitt nuvarande innehåll som original
    missing = [r[0] for r in conn.execute("SELECT id FROM r_recipes WHERE id NOT IN (SELECT recipe_id FROM r_originals)")]
    if missing:
        ts = srv.now()
        for rid in missing:
            conn.execute("INSERT INTO r_originals(recipe_id,data,ts,user_id) VALUES(?,?,?,NULL)",
                         (rid, json.dumps(_snapshot(conn, rid), ensure_ascii=False), ts))
            conn.execute("UPDATE r_recipes SET modified=0 WHERE id=?", (rid,))
        print(f"Sparade original för {len(missing)} recept.")


# ---------------------------------------------------------------------------- hjälpare
def _costs(u):
    """Priser, kostnadskalkyl och marginaler i recepten visas bara för admin."""
    return srv.can(u, "manage_users")


def _ingredient_rows(c, ids=None):
    sql = ("SELECT r.*, i.name AS item_name, i.unit AS item_unit, i.kg_per_unit AS item_kg, i.price AS item_price, i.recipe_price AS item_recipe_price, i.active AS item_active, "
           "i.needs_price AS item_needs_price, fa.description AS fx_description, fa.unit AS fx_unit, "
           "fa.purchase_price AS fx_price, fa.active AS fx_active, "
           "(SELECT COUNT(DISTINCT l.recipe_id) FROM r_lines l JOIN r_recipes rr ON rr.id=l.recipe_id "
           " WHERE l.ingredient_id=r.id AND rr.active=1) AS used "
           "FROM r_ingredients r LEFT JOIN items i ON i.id=r.item_id "
           "LEFT JOIN fx_articles fa ON fa.article_number=r.fx_article")
    if ids is not None:
        sql += f" WHERE r.id IN ({','.join('?' * len(ids))})"
        return c.execute(sql, list(ids)).fetchall()
    return c.execute(sql + " ORDER BY r.name COLLATE NOCASE").fetchall()


_last_inv = {"map": {}, "at": 0}


def _last_invoice_price(nr):
    import time as _t
    if _t.time() - _last_inv["at"] > 30:
        with srv.db_lock:
            _last_inv["map"] = srv.fortnox.last_invoice_prices(srv.db())
        _last_inv["at"] = _t.time()
    return (_last_inv["map"].get(nr) or {}).get("price")


def _ingredient_dict(r, admin):
    d = {"id": r["id"], "name": r["name"], "group_id": r["group_id"], "is_meat": bool(r["is_meat"]),
         "active": bool(r["active"]), "used": r["used"],
         "decl_name": r["decl_name"] if "decl_name" in r.keys() else "", "decl_last": r["decl_last"] if "decl_last" in r.keys() else "",
         "allergens": r["allergens"] if "allergens" in r.keys() else ""}
    for n in NUTRIENTS:
        d[n] = r["nutrient_" + n] if ("nutrient_" + n) in r.keys() else r[n]
    if admin:
        linked = r["item_id"] is not None and r["item_active"]
        fx = r["fx_article"] if "fx_article" in r.keys() else None
        own = r["price"]
        # kg per lagerenhet: förpackningsvikten på lagerartikeln gäller (ändras den i lagret ändras kg-priset i recepten)
        factor = (r["item_kg"] if linked and "item_kg" in r.keys() and r["item_kg"] else r["item_factor"]) or 1
        source = "egen"
        if linked:
            rp = r["item_recipe_price"] if "item_recipe_price" in r.keys() else None
            if rp is not None:  # receptpriset på lagerartikeln går före lagerpriset
                price, missing = rp / factor, not rp
            else:
                price = (r["item_price"] or 0) / factor
                missing = bool(r["item_needs_price"]) or not r["item_price"]
            source = "lager"
        elif fx:
            base = r["fx_price"] or _last_invoice_price(fx) or 0  # artikelregistrets inköpspris, annars senaste faktura
            price, missing, source = base / factor, not base, "fortnox"
        else:
            price, missing = own, not own
        d.update({"price": round(price, 4), "own_price": own, "price_missing": missing,
                  "item_id": r["item_id"] if linked else None, "item_name": r["item_name"] if linked else None,
                  "item_unit": r["item_unit"] if linked else None, "item_price": r["item_price"] if linked else None,
                  "item_recipe_price": (r["item_recipe_price"] if "item_recipe_price" in r.keys() else None) if linked else None,
                  "item_factor": factor, "item_kg_set": bool(linked and "item_kg" in r.keys() and r["item_kg"]), "price_source": source, "fx_article": fx,
                  "fx_description": r["fx_description"] if fx else None, "fx_unit": r["fx_unit"] if fx else None,
                  "fx_price": r["fx_price"] if fx else None})
    return d


def _recipe_groups(c, rid):
    return [r[0] for r in c.execute("SELECT group_id FROM r_recipe_groups WHERE recipe_id=?", (rid,))]


def _see_hidden(u):
    return srv.can(u, "manage_users")


def _check_visible(c, rid, u):
    r = c.execute("SELECT hidden FROM r_recipes WHERE id=?", (rid,)).fetchone()
    if not r or (r["hidden"] and not _see_hidden(u)):
        raise srv.ApiError(404, "Receptet finns inte")


def _num_sv(v):
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def casing_cost_from(cc, price, reduction):
    """Tarmkostnad per kg (samma formel som i webbläsaren): pris per meter / kg korv per meter."""
    diam, dens = _num_sv(cc.get("diam")), _num_sv(cc.get("density")) or 1.05
    waste = _num_sv(cc.get("waste")) or 0
    unit = cc.get("unit") or "m"
    if price is None or not diam or diam <= 0:
        return None
    if unit == "hank":
        hm = _num_sv(cc.get("hank_m"))
        if not hm:
            return None
        per_m = price / hm
    elif unit == "st":
        cm = _num_sv(cc.get("piece_cm"))
        if not cm:
            return None
        per_m = price / (cm / 100)
    else:
        per_m = price
    kg_per_m = math.pi * (diam / 2000) ** 2 * 1000 * dens
    raw = per_m * (1 + waste / 100) / kg_per_m
    fin = raw / (1 - reduction / 100) if cc.get("finished", True) is not False and reduction < 100 else raw
    return round(fin, 2)


def _linked_casing(c, rid):
    """Om tarmkalkylen är kopplad till en lagerartikel: räkna om tarmkostnaden med artikelns aktuella pris."""
    r = c.execute("SELECT casing_calc, casing_cost, reduction FROM r_recipes WHERE id=?", (rid,)).fetchone()
    if not r or not r["casing_calc"]:
        return
    cc = _jobj(r["casing_calc"])
    if not cc or not cc.get("item_id"):
        return
    it = c.execute("SELECT price, recipe_price, needs_price, active FROM items WHERE id=?", (int(cc["item_id"]),)).fetchone()
    if not it or not it["active"]:
        return
    price = it["recipe_price"] if it["recipe_price"] is not None else (None if it["needs_price"] else it["price"])
    v = casing_cost_from(cc, price, r["reduction"] or 0)
    if v is not None and abs(v - (r["casing_cost"] or 0)) > 1e-9:
        c.execute("UPDATE r_recipes SET casing_cost=? WHERE id=?", (v, rid))
        c.commit()


def _recipe_full(c, rid, admin):
    _linked_casing(c, rid)
    r = c.execute("SELECT rr.*, COALESCE(NULLIF(u.display_name,''), u.username) AS updated_by_name "
                  "FROM r_recipes rr LEFT JOIN users u ON u.id=rr.updated_by WHERE rr.id=?", (rid,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Receptet finns inte")
    d = {k: r[k] for k in ("id", "name", "customer", "date", "signature", "batch_weight", "reduction", "info",
                           "updated_at")}
    d["active"] = bool(r["active"])
    d["updated_by"] = r["updated_by_name"]
    if admin:
        d.update({k: r[k] for k in COST_FIELDS})
        d["versions"] = c.execute("SELECT COUNT(*) FROM r_versions WHERE recipe_id=?", (rid,)).fetchone()[0]
    d["modified"] = bool(r["modified"]) if "modified" in r.keys() else False
    d["hidden"] = bool(r["hidden"]) if "hidden" in r.keys() else False
    d["archived"] = bool(r["archived"]) if "archived" in r.keys() else False
    try:
        d["decl_order"] = _jobj(r["decl_order"]) if "decl_order" in r.keys() else None
    except ValueError:
        d["decl_order"] = None
    if admin:
        try:
            d["casing_calc"] = _jobj(r["casing_calc"]) if "casing_calc" in r.keys() else None
        except ValueError:
            d["casing_calc"] = None
    sm = c.execute("SELECT * FROM r_smoke WHERE id=? AND active=1", (r["smoke_id"],)).fetchone() if "smoke_id" in r.keys() and r["smoke_id"] else None
    d["smoke_id"] = sm["id"] if sm else None
    d["smoke"] = _smoke_dict(sm) if sm else None
    o = c.execute("SELECT ts FROM r_originals WHERE recipe_id=?", (rid,)).fetchone()
    d["original_ts"] = o["ts"] if o else None
    try:
        d["fx"] = [dict(x) for x in c.execute(
            "SELECT l.article_number, l.kg, l.kg_set, a.description, a.unit, a.sales_price, a.active, a.raw FROM r_recipe_fx l "
            "LEFT JOIN fx_articles a ON a.article_number=l.article_number WHERE l.recipe_id=? ORDER BY l.article_number", (rid,))]
    except Exception:  # vid första start finns inte Fortnox-tabellen ännu
        d["fx"] = []
    for x in d["fx"]:
        x["kg_eff"], x["kg_src"] = _unit_kg(x)
        x.pop("raw", None)
        x["materials"] = _materials(c, x["article_number"], admin)
        if admin:  # lagerartiklar (färdigvaror) vars lagerpris räknas från det här receptet
            x["stock"] = [dict(r) for r in c.execute(
                "SELECT id, name, unit, price, price_auto, price_recipe_id FROM items WHERE active=1 AND fx_article=?", (x["article_number"],))]
    if not admin:
        for x in d["fx"]:
            x.pop("sales_price", None)
    d["materials"] = _recipe_materials(c, rid, admin)
    d["groups"] = _recipe_groups(c, rid)
    d["lines"] = [{"ingredient_id": ln["ingredient_id"], "weight": ln["weight"]} for ln in
                  c.execute("SELECT * FROM r_lines WHERE recipe_id=? ORDER BY sort, id", (rid,))]
    return d


def _materials(c, art, admin):
    out = []
    for m in c.execute("SELECT m.item_id, m.qty, m.deduct, i.name, i.unit, i.price, i.recipe_price, i.active FROM r_fx_materials m "
                       "JOIN items i ON i.id=m.item_id WHERE m.article_number=? ORDER BY i.name", (art,)):
        x = {"item_id": m["item_id"], "qty": m["qty"], "deduct": bool(m["deduct"]), "name": m["name"], "unit": m["unit"] or "",
             "active": bool(m["active"])}
        if admin:  # receptpriset om det finns, annars lagerpriset (som för ingredienserna)
            x["price"] = m["recipe_price"] if m["recipe_price"] is not None else (m["price"] or 0)
            x["cost"] = round(x["price"] * m["qty"], 4)
        out.append(x)
    return out


def _recipe_materials(c, rid, admin):
    out = []
    for m in c.execute("SELECT m.item_id, m.qty, m.deduct, i.name, i.unit, i.price, i.recipe_price, i.active FROM r_recipe_materials m "
                       "JOIN items i ON i.id=m.item_id WHERE m.recipe_id=? ORDER BY i.name", (rid,)):
        x = {"item_id": m["item_id"], "qty": m["qty"], "deduct": bool(m["deduct"]), "name": m["name"], "unit": m["unit"] or "", "active": bool(m["active"])}
        if admin:
            x["price"] = m["recipe_price"] if m["recipe_price"] is not None else (m["price"] or 0)
            x["cost"] = round(x["price"] * m["qty"], 4)  # kr per kg färdig vara
        out.append(x)
    return out


def set_recipe_materials(h, u, rid):
    """Övrigt material per kg färdig vara. Body: {"materials": [{"item_id": 12, "qty": 0.02, "deduct": false}, ...]}"""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        rows = {}
        for m in d.get("materials") or []:
            iid = int(m.get("item_id") or 0)
            if not c.execute("SELECT 1 FROM items WHERE id=? AND active=1", (iid,)).fetchone():
                raise srv.ApiError(400, "Lagerartikeln finns inte")
            q = srv.num(m.get("qty"), "Mängd")
            if q <= 0:
                raise srv.ApiError(400, "Mängden måste vara större än 0")
            rows[iid] = (q, 1 if m.get("deduct") else 0)
        c.execute("DELETE FROM r_recipe_materials WHERE recipe_id=?", (rid,))
        for iid, (q, de) in rows.items():
            c.execute("INSERT INTO r_recipe_materials(recipe_id,item_id,qty,deduct) VALUES(?,?,?,?)", (rid, iid, q, de))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def sale_materials_per_kg(c):
    """Fortnox-artikel -> [(item_id, mängd per såld enhet)] för receptmaterial (per kg) som ska dras från lagret."""
    out = {}
    rows = c.execute("SELECT f.article_number, f.kg, f.kg_set, a.unit, a.description, a.raw, m.item_id, m.qty FROM r_recipe_materials m "
                     "JOIN r_recipes r ON r.id=m.recipe_id AND r.active=1 JOIN items i ON i.id=m.item_id AND i.active=1 "
                     "JOIN r_recipe_fx f ON f.recipe_id=m.recipe_id LEFT JOIN fx_articles a ON a.article_number=f.article_number "
                     "WHERE m.deduct=1").fetchall()
    for r in rows:
        kg, _ = _unit_kg(dict(r))
        if kg:
            out.setdefault(r["article_number"], []).append((r["item_id"], r["qty"] * kg))
    return out


def set_materials(h, u, rid, art):
    """Övrigt material för en Fortnox-artikel som receptet är kopplat till.
    Body: {"materials": [{"item_id": 12, "qty": 0.35, "deduct": true}, ...]}"""
    d = h.body()
    art = str(art)
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        if not c.execute("SELECT 1 FROM r_recipe_fx WHERE recipe_id=? AND article_number=?", (rid, art)).fetchone():
            raise srv.ApiError(404, "Artikeln är inte kopplad till receptet")
        rows = {}
        for m in d.get("materials") or []:
            iid = int(m.get("item_id") or 0)
            if not c.execute("SELECT 1 FROM items WHERE id=? AND active=1", (iid,)).fetchone():
                raise srv.ApiError(400, "Lagerartikeln finns inte")
            q = srv.num(m.get("qty"), "Mängd")
            if q <= 0:
                raise srv.ApiError(400, "Mängden måste vara större än 0")
            rows[iid] = (q, 1 if m.get("deduct") else 0)
        c.execute("DELETE FROM r_fx_materials WHERE article_number=?", (art,))
        for iid, (q, de) in rows.items():
            c.execute("INSERT INTO r_fx_materials(article_number,item_id,qty,deduct) VALUES(?,?,?,?)", (art, iid, q, de))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


# ------------------------------------------------------------------ lagerpris på färdigvaror från receptet
def stock_cost_per_kg(c, rid):
    """Självkostnad per kg färdig vara räknad med LAGERPRISER (inte receptpriser): råvaror + tarm + arbete +
    förpackning + övrigt material per kg. Samma formel som kalkylen i webbläsaren."""
    r = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
    if not r:
        return None
    total = raw = 0.0
    missing = []
    for l in c.execute("SELECT l.weight, g.name AS gname, g.item_id, g.item_factor, g.price, g.fx_article, i.price AS ip, i.needs_price AS inp, "
                       "i.kg_per_unit AS ikg, i.active AS iact, fa.purchase_price AS fxp FROM r_lines l JOIN r_ingredients g ON g.id=l.ingredient_id "
                       "LEFT JOIN items i ON i.id=g.item_id LEFT JOIN fx_articles fa ON fa.article_number=g.fx_article WHERE l.recipe_id=?", (rid,)):
        w = l["weight"] or 0
        total += w
        if l["item_id"] and l["iact"]:
            p = (0 if l["inp"] else (l["ip"] or 0)) / ((l["ikg"] or l["item_factor"]) or 1)
        elif l["fx_article"]:
            p = (l["fxp"] or _last_invoice_price(l["fx_article"]) or 0) / (l["item_factor"] or 1)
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
    cc = _jobj(r["casing_calc"])
    if cc and cc.get("item_id"):
        it = c.execute("SELECT price, needs_price, active FROM items WHERE id=?", (int(cc["item_id"]),)).fetchone()
        if it and it["active"] and not it["needs_price"]:
            v = casing_cost_from(cc, it["price"], red)
            if v is not None:
                casing = v
    other = sum((m["qty"] or 0) * (m["price"] or 0) for m in c.execute(
        "SELECT m.qty, i.price FROM r_recipe_materials m JOIN items i ON i.id=m.item_id WHERE m.recipe_id=? AND i.active=1", (rid,)))
    parts = {"raw": raw / final, "casing": casing, "work": r["work_cost"] or 0, "pack": r["pack_cost"] or 0, "other": other}
    return {"cost_per_kg": sum(parts.values()), "missing": missing, **{k: round(v, 4) for k, v in parts.items()}}


def refresh_finished_prices():
    """Färdigvaror i lagret som är kopplade till en Fortnox-artikel som ett recept tillverkar får lagerpriset
    = självkostnad med lagerpriser × vikt per såld enhet + förpackningsmaterial, delat med antal lagerenheter per såld enhet.
    Körs efter varje ändring. Returnerar antal ändrade priser."""
    changed = 0
    with srv.db_lock:
        c = srv.db()
        try:
            rows = c.execute(
                "SELECT i.id, i.price, i.needs_price, i.unit, i.fx_factor, i.price_recipe_id, i.price_calc, f.recipe_id, r.name AS rname, "
                "f.article_number, f.kg, f.kg_set, a.unit AS aunit, a.description, a.raw FROM items i "
                "JOIN r_recipe_fx f ON f.article_number=i.fx_article JOIN r_recipes r ON r.id=f.recipe_id AND r.active=1 AND r.archived=0 "
                "LEFT JOIN fx_articles a ON a.article_number=f.article_number "
                "WHERE i.active=1 AND i.price_auto=1 AND i.fx_article IS NOT NULL AND i.fx_article<>'' ORDER BY i.id, r.updated_at DESC").fetchall()
        except Exception:
            return 0
        done, cache, linked = set(), {}, set()
        ts = srv.now()
        for x in rows:
            if x["id"] in done:
                continue  # flera recept på samma artikel: det senast ändrade gäller
            done.add(x["id"])
            linked.add(x["id"])
            kg, _ = _unit_kg({"unit": x["aunit"], "kg": x["kg"], "kg_set": x["kg_set"], "raw": x["raw"], "description": x["description"]})
            if x["recipe_id"] not in cache:
                cache[x["recipe_id"]] = stock_cost_per_kg(c, x["recipe_id"])
            sc = cache[x["recipe_id"]]
            calc = {"recipe": x["rname"], "recipe_id": x["recipe_id"], "article": x["article_number"], "kg": kg}
            if not sc or not kg or sc.get("missing"):
                # räkna inte fram ett för lågt lagervärde: pris saknas på någon ingrediens -> lagerpriset lämnas orört
                calc["error"] = ("Receptet saknar vikt" if not sc else
                                 f"Lagerpris saknas för {', '.join(sc['missing'][:5])}{' m.fl.' if len(sc['missing']) > 5 else ''}" if sc.get("missing") else
                                 "Vikten per såld enhet saknas")
                c.execute("UPDATE items SET price_recipe_id=?, price_calc=? WHERE id=?", (x["recipe_id"], json.dumps(calc, ensure_ascii=False), x["id"]))
                continue
            pack = sum((m["qty"] or 0) * (m["price"] or 0) for m in c.execute(
                "SELECT m.qty, i.price FROM r_fx_materials m JOIN items i ON i.id=m.item_id WHERE m.article_number=? AND i.active=1", (x["article_number"],)))
            per_sold = sc["cost_per_kg"] * kg + pack
            if re.fullmatch(r"\s*(kg|kilo)\s*", x["unit"] or "", re.I):
                price, per = per_sold / kg, "kg"
            else:
                price, per = per_sold / (x["fx_factor"] or 1), "enhet"
            price = round(price, 2)
            calc.update({k: sc[k] for k in ("raw", "casing", "work", "pack", "other")}, cost_per_kg=round(sc["cost_per_kg"], 4),
                        pack_materials=round(pack, 4), per_sold=round(per_sold, 4), factor=x["fx_factor"] or 1, per=per, price=price)
            cj = json.dumps(calc, ensure_ascii=False)
            if abs((x["price"] or 0) - price) > 0.004 or x["needs_price"]:
                c.execute("UPDATE items SET price=?, needs_price=0, price_recipe_id=?, price_calc=? WHERE id=?", (price, x["recipe_id"], cj, x["id"]))
                c.execute("INSERT INTO price_history(item_id,ts,price,user_id,source) VALUES(?,?,?,?,?)", (x["id"], ts, price, None, "Recept: " + x["rname"]))
                changed += 1
            elif x["price_recipe_id"] != x["recipe_id"] or x["price_calc"] != cj:
                c.execute("UPDATE items SET price_recipe_id=?, price_calc=? WHERE id=?", (x["recipe_id"], cj, x["id"]))
        # artiklar som inte längre är kopplade till något recept
        for (iid,) in c.execute("SELECT id FROM items WHERE price_recipe_id IS NOT NULL").fetchall():
            if iid not in linked:
                c.execute("UPDATE items SET price_recipe_id=NULL, price_calc='' WHERE id=?", (iid,))
        c.commit()
    return changed


# ------------------------------------------------------------------ rökprogram
SMOKE_KEYS = ("temp", "core", "rh", "type", "until", "time")


def _smoke_dict(r):
    d = {k: r[k] for k in ("id", "number", "name", "note")}
    try:
        d["steps"] = json.loads(r["steps"] or "[]")
    except ValueError:
        d["steps"] = []
    return d


def list_smoke(h, u):
    with srv.db_lock:
        c = srv.db()
        rows = c.execute("SELECT s.*, (SELECT COUNT(*) FROM r_recipes r WHERE r.smoke_id=s.id AND r.active=1) AS used "
                         "FROM r_smoke s WHERE s.active=1").fetchall()
    out = [{**_smoke_dict(r), "used": r["used"]} for r in rows]
    out.sort(key=lambda x: (int(x["number"]) if x["number"].isdigit() else 10 ** 6, x["name"].lower()))
    h.send_json(out)


def _smoke_vals(d):
    v = {"number": srv.txt(d, "number", 20), "name": srv.txt(d, "name", 100), "note": srv.txt(d, "note", 1000)}
    if not v["name"]:
        raise srv.ApiError(400, "Rökprogrammet måste ha ett namn")
    steps = []
    for st in (d.get("steps") or [])[:20]:
        x = {k: str(st.get(k) if st.get(k) is not None else "").strip()[:40] for k in SMOKE_KEYS}
        if any(x[k] for k in ("temp", "core", "rh", "type", "time")):
            steps.append(x)
    v["steps"] = json.dumps(steps, ensure_ascii=False)
    return v


def _smoke_dupe(c, v, sid=None):
    if v["number"] and c.execute("SELECT 1 FROM r_smoke WHERE active=1 AND number=? AND id<>?", (v["number"], sid or 0)).fetchone():
        raise srv.ApiError(400, f"Det finns redan ett rökprogram med nummer {v['number']}")


def create_smoke(h, u):
    v = _smoke_vals(h.body())
    with srv.db_lock:
        c = srv.db()
        _smoke_dupe(c, v)
        sid = c.execute("INSERT INTO r_smoke(number,name,steps,note) VALUES(?,?,?,?)", (v["number"], v["name"], v["steps"], v["note"])).lastrowid
        c.commit()
        h.send_json(_smoke_dict(c.execute("SELECT * FROM r_smoke WHERE id=?", (sid,)).fetchone()), 201)


def update_smoke(h, u, sid):
    v = _smoke_vals(h.body())
    with srv.db_lock:
        c = srv.db()
        _smoke_dupe(c, v, sid)
        if not c.execute("UPDATE r_smoke SET number=?, name=?, steps=?, note=? WHERE id=? AND active=1",
                         (v["number"], v["name"], v["steps"], v["note"], sid)).rowcount:
            raise srv.ApiError(404, "Rökprogrammet finns inte")
        c.commit()
        h.send_json(_smoke_dict(c.execute("SELECT * FROM r_smoke WHERE id=?", (sid,)).fetchone()))


def delete_smoke(h, u, sid):
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE r_smoke SET active=0 WHERE id=?", (sid,))
        c.execute("UPDATE r_recipes SET smoke_id=NULL WHERE smoke_id=?", (sid,))
        c.commit()
    h.send_json({"ok": True})


# ------------------------------------------------------------------ vad en lagerartikel används till
def item_usage(h, u, iid):
    see_hid = _see_hidden(u)
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM items WHERE id=?", (iid,)).fetchone():
            raise srv.ApiError(404, "Artikeln finns inte")
        vis = (" AND r.archived=0" if see_hid else " AND r.hidden=0")  # gamla original räknas inte
        out = {"ingredients": [], "casing": [], "fortnox": [], "materials": []}
        for ing in c.execute("SELECT id, name FROM r_ingredients WHERE item_id=? AND active=1 ORDER BY name", (iid,)).fetchall():
            recs = c.execute("SELECT r.id, r.name, r.batch_weight, r.hidden, SUM(l.weight) AS weight FROM r_lines l JOIN r_recipes r ON r.id=l.recipe_id "
                             f"WHERE l.ingredient_id=? AND r.active=1{vis} GROUP BY r.id ORDER BY r.name COLLATE NOCASE", (ing["id"],)).fetchall()
            out["ingredients"].append({"id": ing["id"], "name": ing["name"], "recipes": [dict(r) for r in recs]})
        for r in c.execute(f"SELECT r.id, r.name, r.hidden, r.casing_calc FROM r_recipes r WHERE r.active=1 AND r.casing_calc<>''{vis} ORDER BY r.name COLLATE NOCASE"):
            cc = _jobj(r["casing_calc"]) or {}
            if str(cc.get("item_id") or "") == str(iid):
                out["casing"].append({"id": r["id"], "name": r["name"], "hidden": r["hidden"], "diam": cc.get("diam")})
        try:
            it = c.execute("SELECT i.fx_article, i.fx_factor, a.description FROM items i LEFT JOIN fx_articles a ON a.article_number=i.fx_article "
                           "WHERE i.id=? AND i.fx_article IS NOT NULL AND i.fx_article<>''", (iid,)).fetchone()
            if it:
                out["fortnox"].append({"article_number": it["fx_article"], "description": it["description"] or "", "factor": it["fx_factor"] or 1, "main": True})
            for r in c.execute("SELECT l.article_number, l.factor, a.description FROM fx_sale_links l LEFT JOIN fx_articles a ON a.article_number=l.article_number "
                               "WHERE l.item_id=? ORDER BY l.article_number", (iid,)):
                if not any(x["article_number"] == r["article_number"] for x in out["fortnox"]):
                    out["fortnox"].append({"article_number": r["article_number"], "description": r["description"] or "", "factor": r["factor"] or 1, "main": False})
            desc = lambda a: (c.execute("SELECT description FROM fx_articles WHERE article_number=?", (a,)).fetchone() or [""])[0]
        except Exception:  # Fortnox-tabellerna finns inte ännu
            desc = lambda a: ""
        out["recipe_materials"] = [dict(r) for r in c.execute(
            f"SELECT r.id, r.name, r.hidden, m.qty, m.deduct FROM r_recipe_materials m JOIN r_recipes r ON r.id=m.recipe_id WHERE m.item_id=? AND r.active=1{vis} "
            "ORDER BY r.name COLLATE NOCASE", (iid,))]
        for m in c.execute("SELECT article_number, qty, deduct FROM r_fx_materials WHERE item_id=? ORDER BY article_number", (iid,)).fetchall():
            recs = c.execute(f"SELECT r.id, r.name, r.hidden FROM r_recipe_fx f JOIN r_recipes r ON r.id=f.recipe_id WHERE f.article_number=? AND r.active=1{vis} "
                             "ORDER BY r.name COLLATE NOCASE", (m["article_number"],)).fetchall()
            out["materials"].append({"article_number": m["article_number"], "description": desc(m["article_number"]) or "", "qty": m["qty"],
                                     "deduct": bool(m["deduct"]), "recipes": [dict(r) for r in recs]})
    h.send_json(out)


def _snapshot(c, rid):
    d = _recipe_full(c, rid, True)
    d.pop("versions", None)
    # spara även ingrediensnamnen så att historiken går att läsa även om en ingrediens byter namn
    names = {r["id"]: r["name"] for r in c.execute(
        f"SELECT id,name FROM r_ingredients WHERE id IN ({','.join('?' * len(d['lines'])) or 'NULL'})",
        [ln["ingredient_id"] for ln in d["lines"]])}
    for ln in d["lines"]:
        ln["name"] = names.get(ln["ingredient_id"], "")
    return d


def _core(d):
    """Det som avgör om ett recept skiljer sig från originalet."""
    return json.dumps({"head": {k: d.get(k) or "" for k in HEAD_FIELDS if k not in INFO_FIELDS},
                       "num": {k: round(float(d.get(k) or 0), 6) for k in ("batch_weight", "reduction")},
                       "groups": sorted(d.get("groups") or []),
                       "lines": [[ln["ingredient_id"], round(float(ln["weight"] or 0), 6)] for ln in d.get("lines") or []]},
                      sort_keys=True)


def _refresh_modified(c, rid):
    o = c.execute("SELECT data FROM r_originals WHERE recipe_id=?", (rid,)).fetchone()
    mod = 0 if not o else int(_core(json.loads(o["data"])) != _core(_recipe_full(c, rid, True)))
    c.execute("UPDATE r_recipes SET modified=? WHERE id=?", (mod, rid))
    return mod


def _reset_one(c, rid, u):
    o = c.execute("SELECT data FROM r_originals WHERE recipe_id=?", (rid,)).fetchone()
    if not o:
        raise srv.ApiError(404, "Receptet har inget original")
    d = json.loads(o["data"])
    known = {r[0] for r in c.execute("SELECT id FROM r_ingredients")}
    lines = [(ln["ingredient_id"], ln["weight"]) for ln in d.get("lines") or [] if ln["ingredient_id"] in known]
    groups = [g for g in d.get("groups") or [] if c.execute("SELECT 1 FROM r_groups WHERE id=?", (g,)).fetchone()]
    c.execute("INSERT INTO r_versions(recipe_id,ts,user_id,data) VALUES(?,?,?,?)",
              (rid, srv.now(), u["id"], json.dumps(_snapshot(c, rid), ensure_ascii=False)))
    cur = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
    vals = {k: (cur[k] if k in INFO_FIELDS else d.get(k) or "") for k in HEAD_FIELDS}  # namn, kund m.m. behålls
    vals.update({k: d.get(k) or 0 for k in ("batch_weight", "reduction")})  # kostnader (tarm, arbete …) behålls
    c.execute(f"UPDATE r_recipes SET {', '.join(k + '=?' for k in vals)}, updated_at=?, updated_by=? WHERE id=?",
              (*vals.values(), srv.now(), u["id"], rid))
    _write_recipe(c, rid, vals, groups, lines, u)
    _refresh_modified(c, rid)


def _payload(c, d):
    out = {k: srv.txt(d, k, 4000 if k == "info" else 200) for k in HEAD_FIELDS}
    if not out["name"]:
        raise srv.ApiError(400, "Receptet måste ha ett namn")
    out["batch_weight"] = srv.num(d.get("batch_weight") or 0, "Satsvikt")
    out["reduction"] = srv.num(d.get("reduction") or 0, "Tillverkningslättnad")
    if not 0 <= out["reduction"] < 100:
        raise srv.ApiError(400, "Tillverkningslättnaden måste vara mellan 0 och 99 %")
    for k in COST_FIELDS:
        out[k] = srv.num(d.get(k) or 0, k)
    groups = [int(g) for g in d.get("groups") or []]
    for g in groups:
        if not c.execute("SELECT 1 FROM r_groups WHERE id=?", (g,)).fetchone():
            raise srv.ApiError(400, "Ogiltig receptgrupp")
    lines, seen = [], set()
    for ln in d.get("lines") or []:
        iid = int(ln.get("ingredient_id") or 0)
        w = srv.num(ln.get("weight") or 0, "Vikt")
        if w < 0:
            raise srv.ApiError(400, "Vikter kan inte vara negativa")
        row = c.execute("SELECT name FROM r_ingredients WHERE id=?", (iid,)).fetchone()
        if not row:
            raise srv.ApiError(400, "Okänd ingrediens i receptet")
        if iid in seen:
            raise srv.ApiError(400, f"{row['name']} finns två gånger i receptet. Slå ihop raderna.")
        seen.add(iid)
        lines.append((iid, w))
    return out, groups, lines


def _write_recipe(c, rid, out, groups, lines, u):
    c.execute("DELETE FROM r_recipe_groups WHERE recipe_id=?", (rid,))
    for g in groups:
        c.execute("INSERT INTO r_recipe_groups VALUES(?,?)", (rid, g))
    c.execute("DELETE FROM r_lines WHERE recipe_id=?", (rid,))
    for i, (iid, w) in enumerate(lines):
        c.execute("INSERT INTO r_lines(recipe_id,ingredient_id,weight,sort) VALUES(?,?,?,?)", (rid, iid, w, i))


# ---------------------------------------------------------------------------- API
def meta(h, u):
    admin = _costs(u) or srv.can(u, "rec_ingredients")  # ingredienspriser behövs under Ingredienser
    with srv.db_lock:
        c = srv.db()
        hid = " AND r.hidden=0"  # dolda räknas bara under "Dolda"
        groups = [dict(r) for r in c.execute(
            "SELECT g.id, g.name, g.sort, (SELECT COUNT(*) FROM r_recipe_groups rg JOIN r_recipes r ON r.id=rg.recipe_id "
            f"WHERE rg.group_id=g.id AND r.active=1{hid}) AS count FROM r_groups g ORDER BY g.sort, g.name")]
        igroups = [dict(r) for r in c.execute("SELECT * FROM r_ingredient_groups ORDER BY name COLLATE NOCASE")]
        ings = [_ingredient_dict(r, admin) for r in _ingredient_rows(c)]
        total = c.execute(f"SELECT COUNT(*) FROM r_recipes r WHERE active=1{hid}").fetchone()[0]
        hidden = c.execute("SELECT COUNT(*) FROM r_recipes WHERE active=1 AND hidden=1 AND archived=0").fetchone()[0] if _see_hidden(u) else 0
        archived = c.execute("SELECT COUNT(*) FROM r_recipes WHERE active=1 AND archived=1").fetchone()[0] if _see_hidden(u) else 0
        deleted = c.execute("SELECT COUNT(*) FROM r_recipes WHERE active=0").fetchone()[0]
        modified = c.execute(f"SELECT COUNT(*) FROM r_recipes r WHERE active=1 AND modified=1{hid}").fetchone()[0]
    h.send_json({"groups": groups, "ingredient_groups": igroups, "ingredients": ings,
                 "total": total, "deleted": deleted if srv.can(u, "rec_edit") else 0, "modified": modified, "hidden": hidden, "archived": archived})


def list_recipes(h, u):
    q = h.query
    sql = ("SELECT r.id, r.name, r.customer, r.date, r.signature, r.updated_at, r.modified, r.hidden, "
           "(SELECT GROUP_CONCAT(group_id) FROM r_recipe_groups WHERE recipe_id=r.id) AS groups, "
           "(SELECT COUNT(*) FROM r_lines WHERE recipe_id=r.id) AS lines FROM r_recipes r WHERE ")
    args = []
    if q.get("deleted") and srv.can(u, "rec_edit"):
        sql += "r.active=0"
    else:
        sql += "r.active=1"
    if q.get("modified"):
        sql += " AND r.modified=1"
    if q.get("archived") and _see_hidden(u):
        sql += " AND r.archived=1"  # gamla original – bara här, aldrig i andra listor eller sökningar
    elif q.get("hidden") and _see_hidden(u):
        sql += " AND r.hidden=1 AND r.archived=0"
    elif q.get("all_hidden") and _see_hidden(u):
        sql += " AND r.archived=0"  # admin: sök även bland dolda
    else:
        sql += " AND r.hidden=0"  # dolda recept visas bara under "Dolda" (och bara för admin)
    if q.get("group"):
        sql += " AND EXISTS (SELECT 1 FROM r_recipe_groups WHERE recipe_id=r.id AND group_id=?)"
        args.append(int(q["group"]))
    sql += " ORDER BY r.name COLLATE NOCASE"
    with srv.db_lock:
        rows = srv.db().execute(sql, args).fetchall()
    term = (q.get("q") or "").strip().lower().split()
    out = []
    for r in rows:
        if term and not all(t in f"{r['name']} {r['customer']} {r['signature']}".lower() for t in term):
            continue
        d = dict(r)
        d["groups"] = [int(x) for x in (r["groups"] or "").split(",") if x]
        out.append(d)
    h.send_json(out)


def cost_export(h, u):
    """Recepturkostnad för alla recept (Mattias 2026-12-07) – underlag till utskriftssidan /recipe-costs.html som sparas som PDF.
    Bara för den som får se priser och kalkyler i recepten. Dolda recept och gamla original är inte med; ?grupp= begränsar."""
    if not _costs(u):
        raise srv.ApiError(403, "Recepturkostnaden visas bara för administratörer")
    g = h.query.get("grupp") or ""
    with srv.db_lock:
        c = srv.db()
        sql, args = "SELECT r.id FROM r_recipes r WHERE r.active=1 AND r.hidden=0 AND COALESCE(r.archived,0)=0", []
        if g.isdigit():
            sql += " AND EXISTS (SELECT 1 FROM r_recipe_groups WHERE recipe_id=r.id AND group_id=?)"
            args.append(int(g))
        ids = [r[0] for r in c.execute(sql + " ORDER BY r.name COLLATE NOCASE", args)]
        h.send_json({"recipes": [_recipe_full(c, rid, True) for rid in ids], "at": srv.now()})


def get_recipe(h, u, rid):
    with srv.db_lock:
        _check_visible(srv.db(), rid, u)
        h.send_json(_recipe_full(srv.db(), rid, _costs(u)))


_W = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilo|g|gr|gram)\b", re.I)


def _unit_kg(x):
    """Vikt i kg per såld enhet: kg-artikel = 1, inskriven vikt, Fortnox vikt (gram), eller vikten i benämningen."""
    if re.fullmatch(r"\s*(kg|kilo)\s*", x.get("unit") or "", re.I):
        return 1.0, "kg"
    if x.get("kg_set"):
        return x["kg"], "manuell"
    try:
        w = (json.loads(x.get("raw") or "{}") or {}).get("Weight")
        if w and float(w) > 0:
            return float(w) / 1000, "fortnox"
    except (ValueError, TypeError):
        pass
    m = _W.search(x.get("description") or "")
    if m:
        v = float(m.group(1).replace(",", "."))
        return (v if m.group(2).lower() in ("kg", "kilo") else v / 1000), "namn"
    return None, None


def set_fx(h, u, rid):
    """Koppla receptet till Fortnox-artiklar. Body: {"links": [{"article": "10012", "kg": 0.4}, ...]}"""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        links = []
        for ln in d.get("links") or []:
            art = str(ln.get("article") or "").strip()
            if not art:
                continue
            if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
                raise srv.ApiError(400, f"Fortnox-artikel {art} finns inte – hämta artiklar först")
            kg_set = 1 if ln.get("kg") not in (None, "") else 0
            kg = srv.num(ln.get("kg"), "Kg per enhet") if kg_set else 1
            if kg <= 0:
                raise srv.ApiError(400, "Kg per enhet måste vara större än 0")
            links.append((art, kg, kg_set))
        c.execute("DELETE FROM r_recipe_fx WHERE recipe_id=?", (rid,))
        for art, kg, ks in links:
            c.execute("INSERT OR REPLACE INTO r_recipe_fx(recipe_id,article_number,kg,kg_set) VALUES(?,?,?,?)", (rid, art, kg, ks))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def set_decl_order(h, u, rid):
    """Egen ordning i ingrediensförteckningen. Body: {"order": {"main": [...], "last": [...]}} eller {"order": null} = beräknad."""
    d = h.body()
    o = d.get("order")
    if o:
        o = {"main": [str(x).lower()[:200] for x in (o.get("main") or [])][:200],
             "last": [str(x).lower()[:200] for x in (o.get("last") or [])][:100],
             "all": [str(x).lower()[:200] for x in (o.get("all") or [])][:300]}
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        c.execute("UPDATE r_recipes SET decl_order=? WHERE id=?", (json.dumps(o, ensure_ascii=False) if o else "", rid))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def set_hidden(h, u, rid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM r_recipes WHERE id=?", (rid,)).fetchone():
            raise srv.ApiError(404, "Receptet finns inte")
        c.execute("UPDATE r_recipes SET hidden=? WHERE id=?", (1 if d.get("hidden") else 0, rid))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def create_recipe(h, u):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        out, groups, lines = _payload(c, d)
        ts = srv.now()
        rid = c.execute(f"INSERT INTO r_recipes({','.join(out)},created_at,updated_at,updated_by) "
                        f"VALUES({','.join('?' * len(out))},?,?,?)", (*out.values(), ts, ts, u["id"])).lastrowid
        _write_recipe(c, rid, out, groups, lines, u)
        c.execute("INSERT OR REPLACE INTO r_originals(recipe_id,data,ts,user_id) VALUES(?,?,?,?)",
                  (rid, json.dumps(_snapshot(c, rid), ensure_ascii=False), ts, u["id"]))
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)), 201)


def update_recipe(h, u, rid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        cur = c.execute("SELECT updated_at FROM r_recipes WHERE id=?", (rid,)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Receptet finns inte")
        if d.get("base_updated_at") and d["base_updated_at"] != cur["updated_at"]:
            raise srv.ApiError(409, "Receptet har ändrats av någon annan sedan du öppnade det. "
                                    "Ladda om receptet och gör ändringen igen.")
        if not _costs(u):
            old = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
            for k in COST_FIELDS:
                d[k] = old[k]
        out, groups, lines = _payload(c, d)
        # spara gamla versionen innan den skrivs över
        c.execute("INSERT INTO r_versions(recipe_id,ts,user_id,data) VALUES(?,?,?,?)",
                  (rid, srv.now(), u["id"], json.dumps(_snapshot(c, rid), ensure_ascii=False)))
        sets = ", ".join(f"{k}=?" for k in out)
        c.execute(f"UPDATE r_recipes SET {sets}, updated_at=?, updated_by=? WHERE id=?",
                  (*out.values(), srv.now(), u["id"], rid))
        _write_recipe(c, rid, out, groups, lines, u)
        if "casing_calc" in d and _costs(u):
            c.execute("UPDATE r_recipes SET casing_calc=? WHERE id=?",
                      (_jdump(d["casing_calc"], 2000), rid))
        _refresh_modified(c, rid)
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def delete_recipe(h, u, rid):
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        c.execute("UPDATE r_recipes SET active=0, updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], rid))
        c.commit()
    h.send_json({"ok": True})


def restore_recipe(h, u, rid):
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        c.execute("UPDATE r_recipes SET active=1, updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], rid))
        c.commit()
    h.send_json({"ok": True})


def reset_recipe(h, u, rid):
    """Återställ receptet till originalet (nuvarande innehåll sparas i historiken)."""
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        _reset_one(c, rid, u)
        c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def update_info(h, u, rid):
    """Ändra namn, kund, datum och signatur utan att röra receptets innehåll."""
    d = h.body()
    vals = {k: srv.txt(d, k, 200) for k in INFO_FIELDS if k in d}
    for k in COST_FIELDS:  # tarm, arbete, förpackning, marginal – kr per kg färdig vara
        if k in d:
            if not _costs(u):
                raise srv.ApiError(403, "Du har inte behörighet att ändra kostnader")
            vals[k] = srv.num(d.get(k) or 0, k)
            if vals[k] < 0:
                raise srv.ApiError(400, "Kostnaden kan inte vara negativ")
    if "smoke_id" in d:
        vals["smoke_id"] = int(d["smoke_id"]) if d["smoke_id"] else None
    if "casing_calc" in d:
        if not _costs(u):
            raise srv.ApiError(403, "Du har inte behörighet att ändra kostnader")
        vals["casing_calc"] = _jdump(d["casing_calc"], 2000)
    with srv.db_lock:
        _check_visible(srv.db(), rid, u)
    if "name" in vals and not vals["name"]:
        raise srv.ApiError(400, "Receptet måste ha ett namn")
    if "date" in vals and vals["date"] and not srv.re.fullmatch(r"\d{4}-\d{2}-\d{2}", vals["date"]):
        raise srv.ApiError(400, "Ogiltigt datum")
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM r_recipes WHERE id=?", (rid,)).fetchone():
            raise srv.ApiError(404, "Receptet finns inte")
        if vals.get("smoke_id") and not c.execute("SELECT 1 FROM r_smoke WHERE id=? AND active=1", (vals["smoke_id"],)).fetchone():
            raise srv.ApiError(400, "Rökprogrammet finns inte")
        if vals:
            c.execute("INSERT INTO r_versions(recipe_id,ts,user_id,data) VALUES(?,?,?,?)",
                      (rid, srv.now(), u["id"], json.dumps(_snapshot(c, rid), ensure_ascii=False)))
            c.execute(f"UPDATE r_recipes SET {', '.join(k + '=?' for k in vals)}, updated_at=?, updated_by=? WHERE id=?",
                      (*vals.values(), srv.now(), u["id"], rid))
            o = c.execute("SELECT data FROM r_originals WHERE recipe_id=?", (rid,)).fetchone()
            if o:  # originalet följer med, så att en återställning inte byter tillbaka namnet
                od = json.loads(o["data"]); od.update(vals)
                c.execute("UPDATE r_originals SET data=? WHERE recipe_id=?", (json.dumps(od, ensure_ascii=False), rid))
            c.commit()
        h.send_json(_recipe_full(c, rid, _costs(u)))


def copy_recipe(h, u, rid):
    """Kopiera ett recept (allt innehåll, även kostnader) till ett nytt, sparat recept med nya uppgifter."""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        _check_visible(c, rid, u)
        src = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
        if not src:
            raise srv.ApiError(404, "Receptet finns inte")
        vals = {k: src[k] for k in HEAD_FIELDS + ("batch_weight", "reduction", "smoke_id") + COST_FIELDS}
        vals.update({k: srv.txt(d, k, 200) for k in INFO_FIELDS if k in d})
        if not vals["name"]:
            raise srv.ApiError(400, "Receptet måste ha ett namn")
        if vals["date"] and not srv.re.fullmatch(r"\d{4}-\d{2}-\d{2}", vals["date"]):
            raise srv.ApiError(400, "Ogiltigt datum")
        groups = [int(g) for g in d["groups"]] if isinstance(d.get("groups"), list) else _recipe_groups(c, rid)
        lines = [(r["ingredient_id"], r["weight"]) for r in c.execute("SELECT * FROM r_lines WHERE recipe_id=? ORDER BY sort, id", (rid,))]
        ts = srv.now()
        nid = c.execute(f"INSERT INTO r_recipes({','.join(vals)},created_at,updated_at,updated_by) VALUES({','.join('?' * len(vals))},?,?,?)",
                        (*vals.values(), ts, ts, u["id"])).lastrowid
        _write_recipe(c, nid, vals, groups, lines, u)
        c.execute("INSERT INTO r_recipe_materials(recipe_id,item_id,qty,deduct) SELECT ?,item_id,qty,deduct FROM r_recipe_materials WHERE recipe_id=?", (nid, rid))
        c.execute("INSERT INTO r_originals(recipe_id,data,ts,user_id) VALUES(?,?,?,?)",
                  (nid, json.dumps(_snapshot(c, nid), ensure_ascii=False), ts, u["id"]))
        c.commit()
        h.send_json(_recipe_full(c, nid, _costs(u)), 201)


def reset_all(h, u):
    with srv.db_lock:
        c = srv.db()
        ids = [r[0] for r in c.execute("SELECT id FROM r_recipes WHERE modified=1 AND active=1")]
        for rid in ids:
            _reset_one(c, rid, u)
        c.commit()
    h.send_json({"ok": True, "count": len(ids)})


def set_original(h, u, rid):
    """Gör receptet som det ser ut nu till nytt original. Det gamla originalet sparas som ett eget, dolt recept
    med "(gamla)" i namnet, så att det alltid går att gå tillbaka till."""
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM r_recipes WHERE id=?", (rid,)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Receptet finns inte")
        o = c.execute("SELECT data, ts FROM r_originals WHERE recipe_id=?", (rid,)).fetchone()
        old = None
        if o:
            d = json.loads(o["data"])
            known = {r[0] for r in c.execute("SELECT id FROM r_ingredients")}
            lines = [(ln["ingredient_id"], ln["weight"]) for ln in d.get("lines") or [] if ln["ingredient_id"] in known]
            groups = [g for g in d.get("groups") or [] if c.execute("SELECT 1 FROM r_groups WHERE id=?", (g,)).fetchone()]
            base = f"{cur['name']} (gamla)"
            name = base
            if c.execute("SELECT 1 FROM r_recipes WHERE name=? AND active=1", (name,)).fetchone():
                name = f"{cur['name']} (gamla {(o['ts'] or srv.now())[:10]})"
                n = 2
                while c.execute("SELECT 1 FROM r_recipes WHERE name=? AND active=1", (name,)).fetchone():
                    name = f"{base[:-1]} {n})"; n += 1
            vals = {k: (d.get(k) if d.get(k) is not None else cur[k]) or "" for k in HEAD_FIELDS}
            vals["name"] = name
            vals.update({k: d.get(k) if d.get(k) is not None else cur[k] for k in ("batch_weight", "reduction") + COST_FIELDS})
            vals["smoke_id"] = d["smoke_id"] if "smoke_id" in d else cur["smoke_id"]
            vals["casing_calc"] = _jdump(d["casing_calc"]) if "casing_calc" in d else _jdump(cur["casing_calc"])
            vals["decl_order"] = _jdump(d["decl_order"]) if "decl_order" in d else _jdump(cur["decl_order"])
            vals["hidden"] = 1
            vals["archived"] = 1
            ts = srv.now()
            nid = c.execute(f"INSERT INTO r_recipes({','.join(vals)},created_at,updated_at,updated_by) VALUES({','.join('?' * len(vals))},?,?,?)",
                            (*vals.values(), ts, ts, u["id"])).lastrowid
            _write_recipe(c, nid, vals, groups, lines, u)
            c.execute("INSERT INTO r_originals(recipe_id,data,ts,user_id) VALUES(?,?,?,?)",
                      (nid, json.dumps(_snapshot(c, nid), ensure_ascii=False), o["ts"] or ts, u["id"]))
            old = {"id": nid, "name": name}
        c.execute("INSERT OR REPLACE INTO r_originals(recipe_id,data,ts,user_id) VALUES(?,?,?,?)",
                  (rid, json.dumps(_snapshot(c, rid), ensure_ascii=False), srv.now(), u["id"]))
        c.execute("UPDATE r_recipes SET modified=0 WHERE id=?", (rid,))
        c.commit()
        out = _recipe_full(c, rid, _costs(u))
        out["old_original"] = old
        h.send_json(out)


def get_original(h, u, rid):
    with srv.db_lock:
        _check_visible(srv.db(), rid, u)
        o = srv.db().execute("SELECT o.data, o.ts, COALESCE(NULLIF(us.display_name,''), us.username, 'Import') AS who "
                             "FROM r_originals o LEFT JOIN users us ON us.id=o.user_id WHERE o.recipe_id=?", (rid,)).fetchone()
    if not o:
        raise srv.ApiError(404, "Receptet har inget original")
    h.send_json({"ts": o["ts"], "who": o["who"], "data": json.loads(o["data"])})


def versions(h, u, rid):
    with srv.db_lock:
        _check_visible(srv.db(), rid, u)
        rows = srv.db().execute(
            "SELECT v.id, v.ts, v.data, COALESCE(NULLIF(us.display_name,''), us.username, 'Import') AS who "
            "FROM r_versions v LEFT JOIN users us ON us.id=v.user_id WHERE v.recipe_id=? ORDER BY v.id DESC LIMIT 50",
            (rid,)).fetchall()
    h.send_json([{"id": r["id"], "ts": r["ts"], "who": r["who"], "data": json.loads(r["data"])} for r in rows])


# ---- ingredienser (admin)
def _ingr_payload(c, d, partial=False):
    out = {}
    if "name" in d or not partial:
        out["name"] = srv.txt(d, "name", 200)
        if not out["name"]:
            raise srv.ApiError(400, "Ingrediensen måste ha ett namn")
    if "group_id" in d or not partial:
        gid = int(d.get("group_id") or 0)
        if not c.execute("SELECT 1 FROM r_ingredient_groups WHERE id=?", (gid,)).fetchone():
            raise srv.ApiError(400, "Välj en ingrediensgrupp")
        out["group_id"] = gid
    if "is_meat" in d or not partial:
        out["is_meat"] = int(bool(d.get("is_meat")))
    for k in ("decl_name", "decl_last"):
        if k in d or not partial:
            out[k] = srv.txt(d, k, 500)
    if "allergens" in d:
        a = d.get("allergens") or []
        a = a.split(",") if isinstance(a, str) else a
        out["allergens"] = ",".join(x for x in ALLERGENS if x in {str(y).strip() for y in a})
    for n in NUTRIENTS:
        if n in d or not partial:
            v = srv.num(d.get(n) or 0, n)
            if not 0 <= v <= 100:
                raise srv.ApiError(400, "Näringsvärden anges i gram per 100 g (0–100)")
            out[n] = v
    if "price" in d or not partial:
        out["price"] = srv.num(d.get("price") or 0, "Pris")
    if "item_id" in d or not partial:
        iid = d.get("item_id")
        if iid in (None, "", 0, "0"):
            out["item_id"] = None
        else:
            if not c.execute("SELECT 1 FROM items WHERE id=? AND active=1", (int(iid),)).fetchone():
                raise srv.ApiError(400, "Lagerartikeln finns inte")
            out["item_id"] = int(iid)
    if "fx_article" in d or not partial:
        fx = str(d.get("fx_article") or "").strip()
        if fx and not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (fx,)).fetchone():
            raise srv.ApiError(400, "Fortnox-artikeln finns inte – hämta artiklar från Fortnox först")
        out["fx_article"] = fx or None
    if "item_factor" in d or not partial:
        f = srv.num(d.get("item_factor") or 1, "Kg per lagerenhet")
        if f <= 0:
            raise srv.ApiError(400, "Kg per lagerenhet måste vara större än 0")
        out["item_factor"] = f
    return out


def create_ingredient(h, u):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        p = _ingr_payload(c, d)
        iid = c.execute(f"INSERT INTO r_ingredients({','.join(p)},updated_at,updated_by) "
                        f"VALUES({','.join('?' * len(p))},?,?)", (*p.values(), srv.now(), u["id"])).lastrowid
        _sync_item_kg(c, iid, p)
        c.commit()
        h.send_json(_ingredient_dict(_ingredient_rows(c, [iid])[0], True), 201)


def update_ingredient(h, u, iid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM r_ingredients WHERE id=?", (iid,)).fetchone():
            raise srv.ApiError(404, "Ingrediensen finns inte")
        p = _ingr_payload(c, d, partial=True)
        if "active" in d:
            p["active"] = int(bool(d["active"]))
        if p:
            c.execute(f"UPDATE r_ingredients SET {', '.join(k + '=?' for k in p)}, updated_at=?, updated_by=? WHERE id=?",
                      (*p.values(), srv.now(), u["id"], iid))
            _sync_item_kg(c, iid, p)
            c.commit()
        h.send_json(_ingredient_dict(_ingredient_rows(c, [iid])[0], True))


def _sync_item_kg(c, iid, p):
    """Kg per lagerenhet sparas även på lagerartikeln (förpackningsvikten), så att alla recept och ingredienser
    som använder artikeln räknar med samma vikt."""
    if "item_factor" not in p:
        return
    r = c.execute("SELECT i.id, i.unit, i.kg_per_unit FROM r_ingredients g JOIN items i ON i.id=g.item_id WHERE g.id=?", (iid,)).fetchone()
    if not r or re.fullmatch(r"\s*(kg|kilo)\s*", r["unit"] or "", re.I):
        return
    if r["kg_per_unit"] != p["item_factor"]:
        c.execute("UPDATE items SET kg_per_unit=? WHERE id=?", (p["item_factor"], r["id"]))


def delete_ingredient(h, u, iid):
    with srv.db_lock:
        c = srv.db()
        n = c.execute("SELECT COUNT(DISTINCT recipe_id) FROM r_lines WHERE ingredient_id=?", (iid,)).fetchone()[0]
        if n:
            raise srv.ApiError(400, f"Ingrediensen används i {n} recept (även borttagna/äldre). "
                                    "Markera den som inaktiv i stället.")
        c.execute("DELETE FROM r_ingredients WHERE id=?", (iid,))
        c.commit()
    h.send_json({"ok": True})


# ---- receptgrupper (admin)
def create_group(h, u):
    d = h.body()
    name = srv.txt(d, "name", 100)
    if not name:
        raise srv.ApiError(400, "Namn måste anges")
    with srv.db_lock:
        c = srv.db()
        try:
            s = c.execute("SELECT COALESCE(MAX(sort),0)+1 FROM r_groups WHERE sort<99").fetchone()[0]
            gid = c.execute("INSERT INTO r_groups(name,sort) VALUES(?,?)", (name, s)).lastrowid
            c.commit()
        except Exception:
            raise srv.ApiError(400, "Det finns redan en grupp med det namnet")
    h.send_json({"id": gid, "name": name}, 201)


def update_group(h, u, gid):
    d = h.body()
    name = srv.txt(d, "name", 100)
    if not name:
        raise srv.ApiError(400, "Namn måste anges")
    with srv.db_lock:
        try:
            srv.db().execute("UPDATE r_groups SET name=? WHERE id=?", (name, gid))
            srv.db().commit()
        except Exception:
            raise srv.ApiError(400, "Det finns redan en grupp med det namnet")
    h.send_json({"ok": True})


def delete_group(h, u, gid):
    with srv.db_lock:
        c = srv.db()
        if c.execute("SELECT 1 FROM r_recipe_groups WHERE group_id=?", (gid,)).fetchone():
            raise srv.ApiError(400, "Gruppen innehåller recept. Flytta dem först.")
        c.execute("DELETE FROM r_groups WHERE id=?", (gid,))
        c.commit()
    h.send_json({"ok": True})


VIEW = ("rec_view", "rec_edit", "rec_ingredients")
ROUTES = [
    ("GET", r"/api/rec/meta", meta, VIEW),
    ("GET", r"/api/rec/recipes", list_recipes, VIEW),
    ("GET", r"/api/rec/kostnader", cost_export, VIEW),
    ("GET", r"/api/rec/recipes/(\d+)", get_recipe, VIEW),
    ("POST", r"/api/rec/recipes", create_recipe, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)", update_recipe, "rec_edit"),
    ("DELETE", r"/api/rec/recipes/(\d+)", delete_recipe, "rec_edit"),
    ("POST", r"/api/rec/recipes/(\d+)/restore", restore_recipe, "rec_edit"),
    ("GET", r"/api/rec/recipes/(\d+)/versions", versions, "rec_edit"),
    ("GET", r"/api/rec/recipes/(\d+)/original", get_original, VIEW),
    ("POST", r"/api/rec/recipes/(\d+)/reset", reset_recipe, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)/info", update_info, "rec_edit"),
    ("POST", r"/api/rec/recipes/(\d+)/copy", copy_recipe, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)/hidden", set_hidden, "manage_users"),
    ("PUT", r"/api/rec/recipes/(\d+)/fx", set_fx, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)/decl", set_decl_order, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)/fx/([^/]+)/materials", set_materials, "rec_edit"),
    ("PUT", r"/api/rec/recipes/(\d+)/materials", set_recipe_materials, "rec_edit"),
    ("GET", r"/api/rec/smoke", list_smoke, VIEW),
    ("POST", r"/api/rec/smoke", create_smoke, "rec_edit"),
    ("PUT", r"/api/rec/smoke/(\d+)", update_smoke, "rec_edit"),
    ("DELETE", r"/api/rec/smoke/(\d+)", delete_smoke, "rec_edit"),
    ("GET", r"/api/items/(\d+)/usage", item_usage, ("stock_view", "manage_stock", "rec_view", "rec_edit", "rec_ingredients")),
    ("POST", r"/api/rec/recipes/(\d+)/set-original", set_original, "manage_users"),
    ("POST", r"/api/rec/reset-all", reset_all, "manage_users"),
    ("POST", r"/api/rec/ingredients", create_ingredient, "rec_ingredients"),
    ("PUT", r"/api/rec/ingredients/(\d+)", update_ingredient, "rec_ingredients"),
    ("DELETE", r"/api/rec/ingredients/(\d+)", delete_ingredient, "rec_ingredients"),
    ("POST", r"/api/rec/groups", create_group, "rec_edit"),
    ("PUT", r"/api/rec/groups/(\d+)", update_group, "rec_edit"),
    ("DELETE", r"/api/rec/groups/(\d+)", delete_group, "rec_edit"),
]
