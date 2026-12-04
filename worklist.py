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
"""
URGENCY = {"lost": 1.0, "due": .85, "declining": .7, "stopped": .6, "seasonal": .55, "cross": .3}
LABEL = {"lost": "Har slutat beställa", "due": "Borde ha beställt", "declining": "Köper mindre", "stopped": "Slutat köpa artiklar",
         "seasonal": "Köpte förra året vid den här tiden", "cross": "Merförsäljning"}
DEFAULT_W = {"value": 45, "urgency": 35, "certainty": 20}


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    conn.commit()


def _weights():
    try:
        w = json.loads(srv.get_setting("wl_weights", "") or "null")
        if isinstance(w, dict) and all(k in w for k in DEFAULT_W):
            return w
    except ValueError:
        pass
    return DEFAULT_W


def build(c, seller=None, today=None):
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
        if not cn_ok(cn) or cn in hidden:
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


ROUTES = [
    ("GET", r"/api/arbetslista", get, "sale"),
    ("POST", r"/api/arbetslista/markera", mark, "sale"),
]
