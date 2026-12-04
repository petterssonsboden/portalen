"""Ledningsdashboard (Petterssons 4.0, Version 1).

GET /api/ledning – allt räknas i Python från lokal data (kpi.py, insikter.py, crm.py). Inga AI-anrop.
Värden för försäljningsmöjligheter och tillväxtpotential är **uppskattningar** och märks så i svaret.
"""
import statistics
from collections import defaultdict
from datetime import date, timedelta

srv = None


def init(server_module, conn):
    global srv
    srv = server_module


def _annual(x, today):
    """Årstakt för en kund×produktfamilj (ca-post från insikter): värde / historikens längd × 365."""
    ds = x["dates"]
    span = max(30, (max(ds) - min(ds)).days + 30)
    return x["value"] / span * 365


def build(c, today=None):
    import kpi
    import insikter
    today = today or date.today()
    o = kpi.overview(c, today)
    sellers = kpi.seller_overview(c, today)
    a = insikter.analyse(c)
    try:
        import crm
        own = crm.owners(c)
    except Exception:
        own = {}
    anames = a["anames"]
    fam = insikter.family_fn(insikter.get_rules(), set(anames))
    cust_name = a["cust_name"]
    cv = a["cust_val"]
    year_ago = today - timedelta(days=365)

    # aktiva kund×produktfamilj senaste året
    active = {k: x for k, x in a["ca"].items() if x["last"] and x["last"] >= year_ago}
    per_buyer = defaultdict(list)          # familj -> årstakt per köpande kund
    arts_per_cust = defaultdict(int)
    monthly = []
    for (cn, f), x in active.items():
        v = _annual(x, today)
        per_buyer[f].append(v)
        arts_per_cust[cn] += 1
        monthly.append(v / 12)
    avg_buyer = {f: statistics.mean(v) for f, v in per_buyer.items() if v}

    # --- topp 20 försäljningsmöjligheter (uppskattat årsvärde)
    opps = []
    for s in a["stopped"]:
        opps.append({"type": "Vinn tillbaka", "customer_number": s["customer_number"], "customer": s["customer"], "article": s["article"],
                     "name": s["name"], "value_year": round(s["value_month"] * 12),
                     "why": f"köpte var {s['interval']}:e dag, senast {s['last']}"})
    for s in a["seasonal"]:
        opps.append({"type": "Säsong", "customer_number": s["customer_number"], "customer": s["customer"], "article": s["article"],
                     "name": s["name"], "value_year": round(s["ly_value"]), "why": "köpte samma period förra året"})
    for cn, sug in a["cross"].items():
        for s in sug[:3]:
            v = avg_buyer.get(fam(s["article"]), 0)
            if v:
                opps.append({"type": "Merförsäljning", "customer_number": cn, "customer": cust_name.get(cn, cn), "article": s["article"],
                             "name": s["name"], "value_year": round(v * 0.5),
                             "why": f"köps av {s['buyers']} liknande kunder (halva snittet per köpare)"})
    opps.sort(key=lambda x: -x["value_year"])
    for x in opps:
        x["seller"] = own.get(x["customer_number"], "")

    # --- 20 kunder att kontakta
    contact = {}
    for s in a["lost"]:
        contact[s["customer_number"]] = {"customer_number": s["customer_number"], "customer": s["customer"], "reason": "Har slutat beställa",
                                         "detail": f"senast {s['last']}, brukade var {s['interval']}:e dag", "value": s["year_value"], "prio": s["year_value"] * 1.5}
    for s in a["trends"]["q"]["down"]:
        if s["customer_number"] not in contact:
            contact[s["customer_number"]] = {"customer_number": s["customer_number"], "customer": s["customer"], "reason": "Minskar",
                                             "detail": f"{s['prev']} → {s['recent']} kr (90 d)", "value": -s["diff"], "prio": -s["diff"] * 4}
    for s in a["due"]:
        if s["customer_number"] not in contact:
            contact[s["customer_number"]] = {"customer_number": s["customer_number"], "customer": s["customer"], "reason": "Dags att beställa",
                                             "detail": f"{s['days']} dagar sedan, brukar var {s['interval']}:e dag", "value": s["year_value"],
                                             "prio": s["year_value"] * 0.5}
    contact_l = sorted(contact.values(), key=lambda x: -x["prio"])[:20]
    for x in contact_l:
        x["seller"] = own.get(x["customer_number"], "")
        x.pop("prio")

    # --- 20 kunder där vi tappar mest (90 d mot 90 d innan)
    losing = [{"customer_number": s["customer_number"], "customer": s["customer"], "recent": s["recent"], "prev": s["prev"],
               "diff": s["diff"], "change_pct": s["change_pct"], "seller": own.get(s["customer_number"], "")} for s in a["trends"]["q"]["down"][:20]]

    # --- 20 artiklar med störst tillväxtpotential
    pot = defaultdict(lambda: {"customers": 0, "value": 0.0})
    for cn, sug in a["cross"].items():
        for s in sug:
            f = fam(s["article"])
            v = avg_buyer.get(f, 0)
            if v:
                pot[f]["customers"] += 1
                pot[f]["value"] += v
    growth_arts = sorted(({"article": f, "name": anames.get(f, f), "customers": p["customers"], "buyers": len(per_buyer.get(f, [])),
                           "avg_buyer_year": round(avg_buyer.get(f, 0)), "potential_year": round(p["value"])}
                          for f, p in pot.items()), key=lambda x: -x["potential_year"])[:20]

    # --- kunder utan ansvarig säljare (med försäljning senaste året)
    unassigned = sorted(({"customer_number": cn, "customer": cust_name.get(cn, cn), "year": round(v["year"])}
                         for cn, v in cv.items() if v["year"] > 0 and cn not in own), key=lambda x: -x["year"])

    # --- indata till merförsäljningskalkylatorn (verklig data)
    act_cust = [cn for cn, v in cv.items() if v["year"] > 0]
    calc = {"customers": len(act_cust),
            "median_articles_per_customer": round(statistics.median(arts_per_cust.values()), 1) if arts_per_cust else 0,
            "median_month_per_article": round(statistics.median(monthly)) if monthly else 0,
            "sellers": len([s for s in sellers if s["seller"] != "(saknar säljare)"]) or 1,
            "r12": o["k"]["r12"]["value"], "long_goal": o["long_goal"]}

    try:  # fakturerad försäljning redovisas separat från orderingången – summeras aldrig ihop
        import sales
        inv = sales.summary(c, today)
        if inv.get("available"):
            inv = {k: inv[k] for k in ("available", "history_from", "invoices", "estimated", "periods", "years")} | {"months": inv["months"][-13:]}
    except Exception as e:
        inv = {"available": False, "error": str(e)}

    return {"invoiced": inv, "today": o["today"], "history_from": o["history_from"], "k": o["k"], "goals": o["goals"], "forecast": o["forecast"],
            "customers": o["customers"], "placements": o["placements"], "months24": o["months24"], "budget_year": o["budget_year"],
            "long_goal": o["long_goal"], "sellers": sellers, "opportunities": opps[:20], "opportunities_total": round(sum(x["value_year"] for x in opps)),
            "contact": contact_l, "losing": losing, "growth_articles": growth_arts,
            "unassigned": unassigned[:50], "unassigned_count": len(unassigned), "unassigned_value": sum(x["year"] for x in unassigned),
            "calc": calc,
            "notes": {"basis": "Siffrorna i korten och listorna är orderingång (orderrader exkl. moms)" + ("; fakturerad försäljning visas separat" if inv.get("available") else " – fakturor är inte hämtade än"),
                      "estimates": "Möjligheter och potential är uppskattningar: vinn tillbaka = tidigare månadstakt × 12, säsong = förra årets köp, "
                                   "merförsäljning = halva snittet per köpare av artikeln. Summan dubbelräknar inte enskilda förslag men kan överlappa mellan typer."}}


def api(h, u):
    with srv.db_lock:
        h.send_json(build(srv.db()))


ROUTES = [
    ("GET", r"/api/ledning", api, "mgmt_view"),
]
