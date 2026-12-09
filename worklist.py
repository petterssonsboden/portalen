"""Säljarnas prioriterade arbetslista – "Det här bör du göra idag" (Petterssons 4.0, V1).

En rad per kund i säljarens kundstock med: varför kunden ska kontaktas, vilka produkter som ska erbjudas,
säljargument, uppskattat värde per månad och ett förklarbart prioriteringsvärde 0–100.
Allt räknas från säljinsikterna (insikter.analyse) – inga AI-anrop, inget hittas på.

Prioritet = 45 % värde (relativt största möjligheten i listan) + 35 % brådska (typ av signal) + 20 % säkerhet
(hur stabilt kunden har köpt tidigare). Vikterna kan ändras i inställningen wl_weights (JSON).
"""
import json
import math
from collections import defaultdict
from datetime import date, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS wl_done (
  id INTEGER PRIMARY KEY,
  customer_number TEXT NOT NULL,
  seller TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,            -- done / snooze
  until TEXT,                      -- dölj till och med
  note TEXT,
  user_id INTEGER,
  at TEXT
);
CREATE INDEX IF NOT EXISTS idx_wl_done_c ON wl_done(customer_number);
CREATE TABLE IF NOT EXISTS crm_activity (
  id INTEGER PRIMARY KEY,
  customer_number TEXT NOT NULL,
  customer_name TEXT,
  kind TEXT NOT NULL,              -- samtal / besok / mejl / annat
  outcome TEXT NOT NULL,           -- se OUTCOMES
  note TEXT,
  signals TEXT,                    -- varningarna som fanns när kontakten registrerades (kommaseparerade, se LABEL)
  follow_up TEXT,                  -- "hör av dig igen" (datum) – kunden döljs i arbetslistan till dess
  seller TEXT,                     -- säljarnamnet kopplat till användaren (crm_sellers), annars tomt
  source TEXT,                     -- arbetslista / ringlista / kund
  user_id INTEGER,
  user_name TEXT,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_activity_c ON crm_activity(customer_number, at);
"""
# Säljkontakter (crm-activities, Mattias 2026-12-08): säljaren registrerar kontakten med en fast lista över utfall + anteckning.
# Om kunden sedan beställde räknas fram ur ordrarna (ingen behöver fylla i det). Alla med sälj-/ringbehörighet ser alla kontakter.
KINDS = {"samtal": "Samtal", "besok": "Besök", "mejl": "Mejl/sms", "annat": "Annat"}
OUTCOMES = {"bestaller": "Beställer igen", "order": "Lade order direkt", "uppehall": "Tillfälligt uppehåll", "behov": "Inget behov just nu",
            "bytt": "Bytt leverantör", "pris": "Priset", "kvalitet": "Kvalitet/sortiment", "ej_svar": "Inget svar", "annat": "Annat"}
ACT_PERMS = ("calls", "calls_admin", "sale")
# Etapp 1 (Mattias 2026-12-08): vad som erbjöds, varför kunden tackade nej eller sköt upp, nästa steg och vem som äger uppföljningen.
REASONS = {"pris": "Pris", "platsbrist": "Platsbrist", "central_listning": "Central listning", "leveransvillkor": "Leveransvillkor",
           "fel_tidpunkt": "Fel tidpunkt", "annat": "Annat"}
NEGATIVE = ("uppehall", "behov", "bytt", "pris", "kvalitet", "annat")   # utfall där en orsak är relevant
NEW_COLS = (("offered", "TEXT"), ("reason", "TEXT"), ("next_step", "TEXT"), ("owner", "TEXT"))
URGENCY = {"lost": 1.0, "due": .85, "declining": .7, "stopped": .6, "seasonal": .55, "cross": .3}
LABEL = {"lost": "Har slutat beställa", "due": "Borde ha beställt", "declining": "Köper mindre", "stopped": "Slutat köpa artiklar",
         "seasonal": "Köpte förra året vid den här tiden", "cross": "Merförsäljning"}
DEFAULT_W = {"value": 45, "urgency": 35, "certainty": 20}


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(crm_activity)")}
    for col, typ in NEW_COLS:   # bara tillägg – befintliga kontakter behåller allt
        if col not in have:
            conn.execute(f"ALTER TABLE crm_activity ADD COLUMN {col} {typ}")
    conn.commit()


def sellers(c):
    """Aktiva säljare som kan äga en uppföljning – aldrig B2B eller Mattias (crm.system_refs)."""
    try:
        import crm
        sysr = crm.system_refs()
        return [r[0] for r in c.execute("SELECT name FROM crm_sellers WHERE active=1 ORDER BY name COLLATE NOCASE") if not crm.is_system_ref(r[0], sysr)]
    except Exception:
        return []


def _weights():
    try:
        w = json.loads(srv.get_setting("wl_weights", "") or "null")
        if isinstance(w, dict) and all(k in w for k in DEFAULT_W):
            return w
    except ValueError:
        pass
    return DEFAULT_W


def build(c, seller=None, today=None, keep_hidden=False):
    import insikter
    a = insikter.analyse(c)
    today = today or date.fromisoformat(a["stats"]["today"])
    own = insikter._owners(c, today)
    cn_ok = (lambda cn: own.get(cn) == seller) if seller else (lambda cn: True)
    hidden = {}
    for r in c.execute("SELECT customer_number, MAX(until) FROM wl_done WHERE until >= ? GROUP BY customer_number", (today.isoformat(),)):
        hidden[r[0]] = r[1]
    # snittvärde per månad för en artikel hos dem som köper den (för merförsäljningens uppskattning)
    art_month = defaultdict(list)
    for (cn, fam), x in a["ca"].items():
        if (today - x["last"]).days <= 365:
            months = max(1.0, (max(x["dates"]) - min(x["dates"])).days / 30.4)
            art_month[fam].append(x["value"] / months)
    med = {k: sorted(v)[len(v) // 2] for k, v in art_month.items() if v}
    cust = defaultdict(lambda: {"signals": [], "offer": [], "value": 0.0, "certainty": 0.0})

    def add(cn, kind, value, why, offer=None, certainty=.5):
        if not cn_ok(cn) or (cn in hidden and not keep_hidden):
            return
        x = cust[cn]
        x["signals"].append({"kind": kind, "label": LABEL[kind], "why": why, "value": round(value)})
        x["value"] += max(0, value)
        x["certainty"] = max(x["certainty"], certainty)
        for o in offer or []:
            if o["article"] not in {y["article"] for y in x["offer"]}:
                x["offer"].append(o)

    for s in a["lost"]:
        add(s["customer_number"], "lost", s["year_value"] / 12,
            f"Brukade beställa var {s['interval']}:e dag, senast {s['last']} ({s['days']} dagar sedan). {round(s['year_value']):,} kr senaste året.".replace(",", " "),
            certainty=.6)
    for s in a["due"]:
        add(s["customer_number"], "due", s.get("year_value", 0) / 12 * .25,
            f"Beställer normalt var {s['interval']}:e dag – senast {s['last']} ({s['days']} dagar sedan).", certainty=.8)
    for s in a["trends"]["q"]["down"]:
        add(s["customer_number"], "declining", abs(s["diff"]) / 3,
            f"Senaste 90 dagarna {round(s['recent']):,} kr mot {round(s['prev']):,} kr dagarna innan ({s['change_pct'] if s['change_pct'] is not None else '–'} %).".replace(",", " "),
            certainty=.5)
    by_c = defaultdict(list)
    for s in a["stopped"]:
        by_c[s["customer_number"]].append(s)
    for cn, lst in by_c.items():
        add(cn, "stopped", sum(s["value_month"] for s in lst),
            "Slutat köpa: " + ", ".join(f"{s['name']} (köpte var {s['interval']}:e dag, senast {s['last']})" for s in lst[:3]) + (f" +{len(lst) - 3} till" if len(lst) > 3 else ""),
            [{"article": s["article"], "name": s["name"], "type": "↩", "arg": f"Köpte {s['times']} gånger, senast {s['last']} – vinn tillbaka"} for s in lst],
            certainty=min(1, .4 + sum(s["times"] for s in lst) / 40))
    by_s = defaultdict(list)
    for s in a["seasonal"]:
        by_s[s["customer_number"]].append(s)
    for cn, lst in by_s.items():
        add(cn, "seasonal", sum(s["ly_value"] for s in lst) / 2,
            "Förra året vid den här tiden: " + ", ".join(f"{s['name']} ({s['ly_qty']:g} st)" for s in lst[:3]),
            [{"article": s["article"], "name": s["name"], "type": "🗓", "arg": f"Köpte {s['ly_qty']:g} st förra året ({', '.join(s['ly_dates'][:2])})"} for s in lst],
            certainty=.7)
    for cn, sug in a["cross"].items():
        top = sug[:3]
        val = sum(med.get(s["article"], 0) for s in top) * .3
        add(cn, "cross", val, "Liknande kunder köper: " + ", ".join(s["name"] for s in top),
            [{"article": s["article"], "name": s["name"], "type": "＋",
              "arg": f"Köps av {s['buyers']} kunder" + (f", ofta ihop med {', '.join(s['because'])}" if s["because"] else "")} for s in top],
            certainty=.3)
    w = _weights()
    tw = sum(w.values()) or 1
    vmax = max((x["value"] for x in cust.values()), default=1) or 1
    out = []
    for cn, x in cust.items():
        urg = max(URGENCY[s["kind"]] for s in x["signals"])
        vpart = math.log1p(x["value"]) / math.log1p(vmax)
        score = round((w["value"] * vpart + w["urgency"] * urg + w["certainty"] * x["certainty"]) / tw * 100)
        main = max(x["signals"], key=lambda s: URGENCY[s["kind"]])
        out.append({"customer_number": cn, "customer": a["cust_name"].get(cn, cn), "seller": own.get(cn, ""),
                    "score": score, "score_parts": {"värde": round(vpart * 100), "brådska": round(urg * 100), "säkerhet": round(x["certainty"] * 100)},
                    "value_month": round(x["value"]), "main": main["label"], "signals": x["signals"], "offer": x["offer"][:6],
                    "last": a["cust_last"][cn].isoformat() if cn in a["cust_last"] else None,
                    "follow_up": (today + timedelta(days=7 if main["kind"] in ("lost", "declining") else 14)).isoformat()})
    out.sort(key=lambda x: -x["score"])
    last = _last_acts(c, [x["customer_number"] for x in out])
    for x in out:
        x["last_act"] = last.get(x["customer_number"])
    return {"items": out, "weights": w, "hidden": len(hidden), "today": today.isoformat(),
            "sellers": sorted({v for v in own.values() if v})}


def my_seller(c, u):
    r = c.execute("SELECT name FROM crm_sellers WHERE user_id=? AND active=1", (u["id"],)).fetchone()
    return r[0] if r else None


def get(h, u):
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        c = srv.db()
        mine = my_seller(c, u)
        seller = qs.get("saljare")
        if seller is None:
            seller = mine or ""
        d = build(c, seller or None)
    d.update(seller=seller, mine=mine)
    h.send_json(d)


def mark(h, u):
    d = h.body()
    cn = str(d.get("customer_number") or "")
    act = d.get("action") if d.get("action") in ("done", "snooze") else "done"
    days = max(1, min(90, int(d.get("days") or (7 if act == "done" else 3))))
    if not cn:
        raise srv.ApiError(400, "Kund saknas")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO wl_done(customer_number,seller,action,until,note,user_id,at) VALUES(?,?,?,?,?,?,?)",
                  (cn, str(d.get("seller") or "")[:80], act, (date.today() + timedelta(days=days)).isoformat(), srv.txt(d, "note", 500), u["id"], srv.now()))
        c.commit()
    h.send_json({"ok": True})


# ---------------------------------------------------------------------------- säljkontakter (crm-activities)
def _followup_days():
    try:
        return max(1, min(60, int(srv.get_setting("act_followup_days", "14") or 14)))
    except (TypeError, ValueError):
        return 14


def _act_row(r, days, today):
    """En kontakt + vad som hände sedan: första ordern (inte makulerad) från kontaktdagen och 'days' dagar framåt."""
    return {"id": r["id"], "customer_number": r["customer_number"], "customer": r["customer_name"] or r["customer_number"],
            "kind": r["kind"], "kind_sv": KINDS.get(r["kind"], r["kind"]), "outcome": r["outcome"], "outcome_sv": OUTCOMES.get(r["outcome"], r["outcome"]),
            "note": r["note"] or "", "signals": [{"kind": k, "label": LABEL[k]} for k in (r["signals"] or "").split(",") if k in LABEL],
            "follow_up": r["follow_up"], "seller": r["seller"] or "", "user_name": r["user_name"] or "", "user_id": r["user_id"], "at": r["at"],
            "offered": (r["offered"] if "offered" in r.keys() else "") or "", "reason": (r["reason"] if "reason" in r.keys() else "") or "",
            "reason_sv": REASONS.get((r["reason"] if "reason" in r.keys() else "") or "", ""),
            "next_step": (r["next_step"] if "next_step" in r.keys() else "") or "", "owner": (r["owner"] if "owner" in r.keys() else "") or ""}


def _results(c, acts, days, today):
    """Fyller i 'result' på varje kontakt: beställde kunden inom 'days' dagar efter kontakten? Räknas på registreringsdagen."""
    cns = sorted({a["customer_number"] for a in acts})
    orders = defaultdict(list)
    for i in range(0, len(cns), 500):
        part = cns[i:i + 500]
        for r in c.execute(f"SELECT customer_number, doc, order_date FROM fx_orders WHERE cancelled=0 AND customer_number IN ({','.join('?' * len(part))}) ORDER BY order_date", part):
            if r["order_date"]:
                orders[r["customer_number"]].append((r["order_date"][:10], r["doc"]))
    for a in acts:
        d0 = date.fromisoformat(a["at"][:10])
        end = d0 + timedelta(days=days)
        hit = next(((d, doc) for d, doc in orders.get(a["customer_number"], ()) if d0.isoformat() <= d <= end.isoformat()), None)
        if hit:
            a["result"] = {"state": "order", "date": hit[0], "doc": hit[1], "text": f"Beställde {hit[0]}"}
        elif today > end:
            a["result"] = {"state": "none", "text": f"Ingen order inom {days} dagar"}
        else:
            a["result"] = {"state": "pending", "text": f"Följs upp till {end.isoformat()}"}
    return acts


def _last_acts(c, cns):
    if not cns:
        return {}
    out = {}
    try:
        for i in range(0, len(cns), 500):
            part = cns[i:i + 500]
            for r in c.execute(f"SELECT customer_number, kind, outcome, user_name, at FROM crm_activity WHERE id IN "
                               f"(SELECT MAX(id) FROM crm_activity WHERE customer_number IN ({','.join('?' * len(part))}) GROUP BY customer_number)", part):
                out[r["customer_number"]] = {"at": r["at"], "kind_sv": KINDS.get(r["kind"], r["kind"]), "outcome_sv": OUTCOMES.get(r["outcome"], r["outcome"]), "user_name": r["user_name"] or ""}
    except Exception:
        pass
    return out


def act_customer(h, u, cn):
    """Säljkontakter för en kund: varningarna just nu (samma som arbetslistan) och alla registrerade kontakter med vad som hände sedan."""
    cn = str(cn)[:40]
    with srv.db_lock:
        c = srv.db()
        today = date.today()
        try:
            item = next((x for x in build(c, keep_hidden=True)["items"] if x["customer_number"] == cn), None)
        except Exception:
            item = None
        nm = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (cn,)).fetchone()
        days = _followup_days()
        acts = _results(c, [_act_row(r, days, today) for r in c.execute("SELECT * FROM crm_activity WHERE customer_number=? ORDER BY at DESC, id DESC LIMIT 100", (cn,))], days, today)
        hid = c.execute("SELECT MAX(until) FROM wl_done WHERE customer_number=? AND until>=?", (cn, today.isoformat())).fetchone()[0]
        sel, mine = sellers(c), my_seller(c, u)
        try:   # kundens listningar (etapp 5) – visas i dialogen
            import listning
            lst = [{"article_number": x["article_number"], "article": x["article"], "status_sv": x["status_sv"], "listed_on": x["listed_on"],
                    "state_sv": x["state_sv"], "last_order": x["last_order"]} for x in listning.build(c, today, cn=cn)["rows"]]
        except Exception:
            lst = []
        try:   # öppna reklamationer och avvikelser (etapp 6)
            import arenden
            cases = [{"id": x["id"], "kind_sv": x["kind_sv"], "reason_sv": x["reason_sv"], "waiting_sv": x["waiting_sv"], "owner": x["owner"],
                      "follow_up": x["follow_up"], "overdue": x["overdue"], "status_sv": x["status_sv"], "food_safety": x["food_safety"]}
                     for x in arenden.build(c, today, cn=cn, status="oppna")]
        except Exception:
            cases = []
    h.send_json({"cases": cases, "listings": lst, "customer_number": cn, "customer": (item or {}).get("customer") or (nm[0] if nm else cn),
                 "signals": (item or {}).get("signals", []), "offer": (item or {}).get("offer", []), "seller": (item or {}).get("seller", ""),
                 "activities": acts, "hidden_until": hid, "followup_days": days, "kinds": KINDS, "outcomes": OUTCOMES, "me": u["id"],
                 "reasons": REASONS, "negative": list(NEGATIVE), "sellers": sel, "my_seller": mine or "",
                 "admin": srv.can(u, "manage_users")})


def act_add(h, u):
    """Registrera en säljkontakt (samtal, besök, mejl) med utfall och anteckning. Kunden döljs i arbetslistan till uppföljningsdagen."""
    d = h.body()
    cn = str(d.get("customer_number") or "").strip()[:40]
    kind, outcome = d.get("kind"), d.get("outcome")
    if not cn:
        raise srv.ApiError(400, "Kund saknas")
    if kind not in KINDS:
        raise srv.ApiError(400, "Välj typ av kontakt")
    if outcome not in OUTCOMES:
        raise srv.ApiError(400, "Välj vad kontakten ledde till")
    today = date.today()
    fu = str(d.get("follow_up") or "").strip()
    if fu:
        try:
            fd = date.fromisoformat(fu)
        except ValueError:
            raise srv.ApiError(400, "Ogiltigt datum för uppföljning")
        if not today <= fd <= today + timedelta(days=366):
            raise srv.ApiError(400, "Uppföljningen ska vara inom ett år från idag")
        fu = fd.isoformat()
    sig = ",".join(k for k in (d.get("signals") or []) if isinstance(k, str) and k in LABEL)
    reason = str(d.get("reason") or "").strip()
    if reason and reason not in REASONS:
        raise srv.ApiError(400, "Okänd orsak")
    owner = srv.txt(d, "owner", 80)
    src = d.get("source") if d.get("source") in ("arbetslista", "ringlista", "kund") else "kund"
    with srv.db_lock:
        c = srv.db()
        nm = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (cn,)).fetchone()
        name = (nm[0] if nm else None) or srv.txt(d, "customer", 120) or cn
        un = c.execute("SELECT COALESCE(NULLIF(display_name,''), username) FROM users WHERE id=?", (u["id"],)).fetchone()
        if owner and owner not in sellers(c):
            raise srv.ApiError(400, "Ansvarig ska vara en av säljarna")
        if d.get("listed"):   # kontrolleras innan något sparas
            import listning
            l_art = str(d.get("listed_article") or "").strip() or listning.article_in(c, d.get("offered"))
            if not l_art:
                raise srv.ApiError(400, "Skriv artikelnumret först i Erbjöd du något, så registreras listningen av den artikeln")
            if not c.execute("SELECT 1 FROM fx_customers WHERE customer_number=?", (cn,)).fetchone():
                raise srv.ApiError(400, "Kunden finns inte")
        cur = c.execute("INSERT INTO crm_activity(customer_number,customer_name,kind,outcome,note,signals,follow_up,seller,source,user_id,user_name,at,offered,reason,next_step,owner) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cn, name, kind, outcome, srv.txt(d, "note", 1000), sig, fu or None, my_seller(c, u) or "", src, u["id"], un[0] if un else "", srv.now(),
                         srv.txt(d, "offered", 200) or None, reason or None, srv.txt(d, "next_step", 300) or None, owner or None))
        if d.get("listed"):   # bock "Kunden har listat artikeln" (etapp 5): bekräftad listning av den erbjudna artikeln
            listning.upsert(c, u, cn, l_art, "listad", activity_id=cur.lastrowid)
        # arbetslistan: kunden visas igen på uppföljningsdagen (annars om 7 dagar, inget svar = imorgon)
        until = fu or (today + timedelta(days=1 if outcome == "ej_svar" else 7)).isoformat()
        c.execute("INSERT INTO wl_done(customer_number,seller,action,until,note,user_id,at) VALUES(?,?,?,?,?,?,?)",
                  (cn, my_seller(c, u) or "", "done", until, "Säljkontakt: " + OUTCOMES[outcome], u["id"], srv.now()))
        c.commit()
    h.send_json({"ok": True, "id": cur.lastrowid, "hidden_until": until})


def act_delete(h, u, aid):
    """Ta bort en felregistrerad säljkontakt: egen kontakt samma dag, eller administratör."""
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT user_id, at FROM crm_activity WHERE id=?", (int(aid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Kontakten finns inte")
        if not srv.can(u, "manage_users") and not (r["user_id"] == u["id"] and (r["at"] or "")[:10] == date.today().isoformat()):
            raise srv.ApiError(403, "Du kan bara ta bort dina egna kontakter samma dag")
        c.execute("DELETE FROM crm_activity WHERE id=?", (int(aid),))
        c.commit()
    h.send_json({"ok": True})


def act_list(h, u):
    """Översikt över säljkontakterna de senaste N dagarna: per säljare antal, utfall och hur ofta kunden beställde efteråt."""
    qs = getattr(h, "query", {}) or {}
    try:
        n = max(1, min(365, int(qs.get("dagar") or 30)))
    except (TypeError, ValueError):
        raise srv.ApiError(400, "Ogiltigt antal dagar")
    who = (qs.get("vem") or "").strip()
    today = date.today()
    with srv.db_lock:
        c = srv.db()
        days = _followup_days()
        rows = [_act_row(r, days, today) for r in c.execute("SELECT * FROM crm_activity WHERE at >= ? ORDER BY at DESC, id DESC", ((today - timedelta(days=n - 1)).isoformat(),))]
        acts = _results(c, rows, days, today)
    people = defaultdict(lambda: {"count": 0, "ordered": 0, "decided": 0, "by_outcome": defaultdict(int)})
    for a in acts:
        p = people[a["user_name"] or "–"]
        p["count"] += 1
        p["by_outcome"][a["outcome"]] += 1
        if a["result"]["state"] != "pending":
            p["decided"] += 1
            p["ordered"] += a["result"]["state"] == "order"
    summary = sorted(({"user_name": k, "count": v["count"], "ordered": v["ordered"], "decided": v["decided"],
                       "ordered_pct": round(100 * v["ordered"] / v["decided"]) if v["decided"] else None,
                       "by_outcome": dict(v["by_outcome"])} for k, v in people.items()), key=lambda x: -x["count"])
    lst = [a for a in acts if not who or a["user_name"] == who]
    h.send_json({"days": n, "followup_days": days, "summary": summary, "activities": lst[:300], "total": len(lst), "outcomes": OUTCOMES, "kinds": KINDS,
                 "me": u["id"], "admin": srv.can(u, "manage_users")})


ROUTES = [
    ("GET", r"/api/arbetslista", get, "sale"),
    ("POST", r"/api/arbetslista/markera", mark, "sale"),
    ("GET", r"/api/aktiviteter", act_list, ACT_PERMS),
    ("POST", r"/api/aktiviteter", act_add, ACT_PERMS),
    ("GET", r"/api/aktiviteter/kund/([^/]+)", act_customer, ACT_PERMS),
    ("DELETE", r"/api/aktiviteter/(\d+)", act_delete, ACT_PERMS),
]
