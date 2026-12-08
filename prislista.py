"""Prislista för personalen (Mattias 2026-12-08): aktuella priser på artiklarna vi säljer, per prislista i Fortnox (ICA, Coop, Willys …).

  * Personalen väljer en prislista, eller söker upp en kund och får kundens prislista. På listan står bara prislistans namn – aldrig
    kundens namn. Veckans kampanjer är inte med; det är ordinarie pris.
  * Priset är prislistans pris i Fortnox (lägsta från-antal). Fler prissteg i Fortnox visas som "från n: pris". Exkl. moms.
    Bara aktiva artiklar som har ett pris i prislistan visas. Emballage, frakt och andra undantagna artiklar (samma regler som i
    resten av systemet) och kampanjmärket KORDER visas aldrig.
  * Säljledning/admin kan dölja artiklar som inte ska visas (gäller alla prislistor) och ge en prislista ett eget visningsnamn.
  * Utdata: sidan, PDF (egen PDF-skrivare, minipdf.py), Excel och mejl till kund med PDF och/eller Excel som bilaga.
Allt läses ur Portalens kopia av Fortnox – inget anrop till Fortnox och ingenting skrivs dit. En kundinloggning når inte detta.
"""
import os
import re
from datetime import date

srv = None
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
ADMIN = ("calls_admin", "mgmt_view", "manage_users")
SCHEMA = """
CREATE TABLE IF NOT EXISTS pl_hidden (article_number TEXT PRIMARY KEY, at TEXT NOT NULL, by_user TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS pl_mail (id INTEGER PRIMARY KEY, at TEXT NOT NULL, by_user TEXT NOT NULL DEFAULT '', price_list TEXT NOT NULL,
  to_email TEXT NOT NULL, attachments TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '');
"""
OTHER = "Övrigt"


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _n(v, dec=2):
    s = f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def _q(v):
    return _n(v, 0) if float(v).is_integer() else _n(v, 2).rstrip("0").rstrip(",")


def _label(c, code):
    own = srv.get_setting("pl_label_" + code, "")
    if own:
        return own
    r = c.execute("SELECT description FROM fx_pricelists WHERE code=?", (code,)).fetchone()
    return (r[0] if r and r[0] else code).strip() or code


def _lists(c):
    """Prislistor som har priser, med visningsnamn, antal artiklar med pris och antal aktiva kunder."""
    n_art = {r[0]: r[1] for r in c.execute("SELECT price_list, COUNT(DISTINCT article_number) FROM fx_prices WHERE price IS NOT NULL GROUP BY price_list")}
    try:
        n_cust = {r[0]: r[1] for r in c.execute("SELECT price_list, COUNT(*) FROM fx_customers WHERE active=1 AND COALESCE(price_list,'')<>'' GROUP BY price_list")}
    except Exception:
        n_cust = {}
    out = [{"code": k, "label": _label(c, k), "articles": v, "customers": n_cust.get(k, 0)} for k, v in n_art.items()]
    return sorted(out, key=lambda x: (-x["customers"], x["label"].lower()))


def build(c, code, include_hidden=False):
    """Prislistans rader, grupperade på produktgrupp (CATEGORY på artikelkortet)."""
    import signage
    hidden = {r[0] for r in c.execute("SELECT article_number FROM pl_hidden")}
    try:
        import insikter
        exc = insikter.excluder()
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        exc, marks = (lambda a: False), set()
    groups, _ = signage.product_groups(c)
    flags = signage.article_flags(c)
    cols = {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
    arts = {r["article_number"]: r for r in c.execute("SELECT article_number, description, unit, %s ean FROM fx_articles WHERE active=1" % ("COALESCE(ean,'')" if "ean" in cols else "''"))}
    tiers = {}
    for r in c.execute("SELECT article_number a, from_qty q, price p FROM fx_prices WHERE price_list=? AND price IS NOT NULL ORDER BY article_number, from_qty", (code,)):
        tiers.setdefault(r["a"], []).append((r["q"] or 0, r["p"]))
    rows, n_hidden = [], 0
    for a, tl in tiers.items():
        art = arts.get(a)
        if not art or a in marks or exc(a) or not tl[0][1] or tl[0][1] <= 0:
            continue
        hid = a in hidden
        n_hidden += 1 if hid else 0
        if hid and not include_hidden:
            continue
        g = groups.get(a)
        rows.append({"article": a, "name": art["description"] or "", "unit": art["unit"] or "st", "ean": art["ean"] or "", "price": round(tl[0][1], 2),
                     "tiers": [{"from": q, "price": round(p, 2)} for q, p in tl[1:] if p and p != tl[0][1]],
                     "group": g.capitalize() if g else OTHER, "pack": (flags.get(a) or {}).get("pack"), "hidden": hid})
    rows.sort(key=lambda r: (r["group"] == OTHER, r["group"].lower(), r["name"].lower(), r["article"]))
    return {"list": {"code": code, "label": _label(c, code)}, "rows": rows, "hidden": n_hidden, "date": date.today().isoformat(),
            "groups": [g for i, g in enumerate([r["group"] for r in rows]) if g not in [r["group"] for r in rows[:i]]] if len(rows) < 3000 else []}


def _code(c, q):
    """Vald prislista: ?lista=KOD, eller ?kund=NR -> kundens prislista. Returnerar (kod, kundens e-post eller '')."""
    nr = str(q.get("kund") or "").strip()
    mail = ""
    if nr:
        r = c.execute("SELECT COALESCE(price_list,''), COALESCE(email,''), active FROM fx_customers WHERE customer_number=?", (nr,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Kunden finns inte")
        if not r[0]:
            raise srv.ApiError(400, "Kunden har ingen prislista i Fortnox")
        code, mail = r[0], r[1]
    else:
        code = str(q.get("lista") or "").strip()
    if not code or not c.execute("SELECT 1 FROM fx_prices WHERE price_list=? LIMIT 1", (code,)).fetchone():
        raise srv.ApiError(404, "Prislistan finns inte eller saknar priser")
    return code, mail


def lists(h, u):
    with srv.db_lock:
        out = _lists(srv.db())
    h.send_json({"lists": out, "can_admin": any(srv.can(u, p) for p in ADMIN)})


def view(h, u):
    """GET /api/prislista?lista=KOD | ?kund=NR [&alla=1] – raderna. alla=1 (bara säljledning/admin) tar med dolda artiklar."""
    adm = any(srv.can(u, p) for p in ADMIN)
    with srv.db_lock:
        c = srv.db()
        code, mail = _code(c, h.query)
        d = build(c, code, include_hidden=adm and str(h.query.get("alla") or "") == "1")
    d.update({"can_admin": adm, "customer_email": mail})
    h.send_json(d)


def hide(h, u):
    """PUT /api/prislista/dolj {article, hidden} – dölj eller visa en artikel i alla prislistor."""
    d = h.body()
    a = str(d.get("article") or "").strip()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (a,)).fetchone():
            raise srv.ApiError(404, "Artikeln finns inte")
        if d.get("hidden"):
            c.execute("INSERT OR REPLACE INTO pl_hidden(article_number, at, by_user) VALUES(?,?,?)", (a, srv.now(), u["display_name"] or u["username"]))
        else:
            c.execute("DELETE FROM pl_hidden WHERE article_number=?", (a,))
        c.commit()
        n = c.execute("SELECT COUNT(*) FROM pl_hidden").fetchone()[0]
    h.send_json({"article": a, "hidden": bool(d.get("hidden")), "hidden_total": n})


def rename(h, u):
    """PUT /api/prislista/namn {code, label} – eget visningsnamn på en prislista (tomt = namnet i Fortnox)."""
    d = h.body()
    code, label = str(d.get("code") or "").strip(), (srv.txt(d, "label", 40) or "").strip()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM fx_prices WHERE price_list=? LIMIT 1", (code,)).fetchone():
            raise srv.ApiError(404, "Prislistan finns inte")
        c.execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("pl_label_" + code, label))
        c.commit()
        out = _label(c, code)
    h.send_json({"code": code, "label": out})


def _supplier():
    try:
        import kampanjorder
        return {k: srv.get_setting("slip_" + k, v) for k, v in kampanjorder.SLIP_DEFAULTS.items()}
    except Exception:
        return {"name": "Petterssons Charkuteri i Boden AB", "org": "", "phone": "", "order_email": "", "cert": ""}


def pdf_bytes(d, sup):
    """Prislistan som PDF: A4, tonersnål (bara text och tunna linjer), logga, sidfot med sidnummer på varje sida."""
    import minipdf as mp
    L, R, BOTTOM, RH = 14.0, 196.0, 272.0, 5.6
    X = {"art": L, "name": L + 20, "ean": 118.0, "pack": 146.0, "unit": 166.0, "price": R}
    has_ean = any(r["ean"] for r in d["rows"])
    name_w = (X["ean"] if has_ean else X["pack"]) - X["name"] - 3
    # 1) fördela rader på sidor (grupprubrik får aldrig stå sist på en sida)
    items, g = [], None
    for r in d["rows"]:
        if r["group"] != g:
            g = r["group"]
            items.append(("g", g))
        items.append(("r", r))
        for t in r["tiers"]:
            items.append(("t", t, r))
    pages, cur, y = [], [], 58.0
    for i, it in enumerate(items):
        need = 9.0 if it[0] == "g" else RH if it[0] == "r" else 4.4
        extra = RH if it[0] == "g" else 0
        if y + need + extra > BOTTOM and cur:
            pages.append(cur)
            cur, y = [], 30.0
        cur.append(it)
        y += need
    pages.append(cur)
    try:
        logo = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "brand", "petterssons.png"), "rb").read()
    except OSError:
        logo = None
    doc = mp.Doc(f"Prislista {d['list']['label']} {d['date']}", sup.get("name") or "")
    for pi, items in enumerate(pages):
        doc.page()
        if pi == 0:
            if not (logo and doc.image(logo, L, 12, 24, 24, "logo")):
                doc.text(L, 26, sup.get("name") or "", 14, True)
            doc.text(R, 18, "PRISLISTA", 9, False, "r", 0.35)
            doc.text(R, 28, mp.fit(d["list"]["label"], 120, 24, True), 24, True, "r")
            doc.text(R, 34.5, f"Priser per {d['date']} · kronor exkl. moms", 9, False, "r", 0.35)
            doc.line(L, 40, R, 40, 0.35)
            y = 49.0
        else:
            doc.text(L, 17, f"Prislista {d['list']['label']}", 11, True)
            doc.text(R, 17, f"Priser per {d['date']} · kronor exkl. moms", 9, False, "r", 0.35)
            doc.line(L, 20, R, 20, 0.35)
            y = 28.0
        for k, t in (("art", "ART.NR"), ("name", "BENÄMNING"), ("pack", "FÖRPACKNING"), ("unit", "ENHET")) + ((("ean", "EAN"),) if has_ean else ()):
            doc.text(X[k], y, t, 7, False, "l", 0.35)
        doc.text(X["price"], y, "PRIS", 7, False, "r", 0.35)
        doc.line(L, y + 1.6, R, y + 1.6, 0.3)
        y += 1.6
        for it in items:
            if it[0] == "g":
                y += 9.0
                doc.text(L, y - 2.2, it[1].upper(), 10.5, True)
                doc.line(L, y - 0.6, R, y - 0.6, 0.3)
            elif it[0] == "r":
                r = it[1]
                y += RH
                doc.text(X["art"], y - 1.7, mp.fit(r["article"], 18, 9), 9, False, "l", 0.3)
                doc.text(X["name"], y - 1.7, mp.fit(r["name"], name_w, 9.5), 9.5)
                if has_ean and r["ean"]:
                    doc.text(X["ean"], y - 1.7, mp.fit(r["ean"], 26, 8.5), 8.5, False, "l", 0.3)
                if r["pack"]:
                    doc.text(X["pack"], y - 1.7, f"{_q(r['pack'])} per back", 8.5, False, "l", 0.3)
                doc.text(X["unit"], y - 1.7, mp.fit(r["unit"], 12, 9), 9, False, "l", 0.3)
                doc.text(X["price"], y - 1.7, _n(r["price"]), 10, True, "r")
                doc.line(L, y, R, y, 0.1, 0.72)
            else:
                t = it[1]
                y += 4.4
                doc.text(X["price"], y - 1.5, f"från {_q(t['from'])} {it[2]['unit']}: {_n(t['price'])}", 8, False, "r", 0.3)
        if pi == len(pages) - 1 and not d["rows"]:
            doc.text(L, y + 10, "Prislistan har inga artiklar att visa.", 10)
        doc.line(L, 281, R, 281, 0.2, 0.6)
        doc.text(L, 285.2, " · ".join(x for x in (sup.get("name"), "Org.nr " + sup["org"] if sup.get("org") else "", sup.get("cert")) if x), 8, False, "l", 0.35)
        doc.text(L, 289.2, " · ".join(x for x in ("Tel " + sup["phone"] if sup.get("phone") else "", sup.get("order_email")) if x), 8, False, "l", 0.35)
        doc.text(R, 289.2, f"Sida {pi + 1} av {len(pages)}", 8, True, "r")
    return doc.render()


def xlsx_bytes(d):
    import xlsxio
    head = ["Produktgrupp", "Art.nr", "Benämning", "EAN", "Förpackning (per back)", "Enhet", "Pris exkl. moms", "Prissteg"]
    rows = [[f"Prislista {d['list']['label']}", "", "", "", "", "", "", ""], [f"Priser per {d['date']}, kronor exkl. moms", "", "", "", "", "", "", ""], [""] * 8, head]
    for r in d["rows"]:
        rows.append([r["group"], r["article"], r["name"], r["ean"], r["pack"] if r["pack"] else "", r["unit"], r["price"],
                     "; ".join(f"från {_q(t['from'])}: {_n(t['price'])}" for t in r["tiers"])])
    return xlsxio.write_xlsx([("Prislista", rows)])


def _fname(d, ext):
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", d["list"]["label"].replace("å", "a").replace("ä", "a").replace("ö", "o").replace("Å", "A").replace("Ä", "A").replace("Ö", "O")).strip("_") or "lista"
    return f"Prislista_{safe}_{d['date']}.{ext}"


def pdf(h, u):
    with srv.db_lock:
        c = srv.db()
        code, _ = _code(c, h.query)
        d = build(c, code)
    h.send_bytes(pdf_bytes(d, _supplier()), "application/pdf", _fname(d, "pdf"))


def excel(h, u):
    with srv.db_lock:
        c = srv.db()
        code, _ = _code(c, h.query)
        d = build(c, code)
    h.send_bytes(xlsx_bytes(d), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _fname(d, "xlsx"))


def mail(h, u):
    """POST /api/prislista/mejl {lista | kund, to, message, pdf, excel} – mejlar prislistan som bilaga. Loggas i pl_mail."""
    import html
    import salj
    d = h.body()
    to = (srv.txt(d, "to", 120) or "").strip()
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}", to):
        raise srv.ApiError(400, "E-postadressen ser inte rätt ut")
    msg = (srv.txt(d, "message", 1500) or "").strip()
    want_pdf, want_x = d.get("pdf", True) is not False, bool(d.get("excel"))
    if not (want_pdf or want_x):
        raise srv.ApiError(400, "Välj PDF eller Excel som bilaga")
    with srv.db_lock:
        c = srv.db()
        code, _ = _code(c, d)
        pl = build(c, code)
    if not pl["rows"]:
        raise srv.ApiError(400, "Prislistan har inga artiklar att skicka")
    sup = _supplier()
    att = ([(_fname(pl, "pdf"), pdf_bytes(pl, sup), "application/pdf")] if want_pdf else []) + \
          ([(_fname(pl, "xlsx"), xlsx_bytes(pl), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")] if want_x else [])
    sender = u["display_name"] or u["username"]
    text = (msg + "\n\n" if msg else "Hej!\n\n") + f"Här kommer vår prislista ({pl['list']['label']}), priser per {pl['date']} i kronor exkl. moms.\n\nVänliga hälsningar\n{sender}\n{sup.get('name', '')}\n" \
        + (f"Tel {sup['phone']} · " if sup.get("phone") else "") + (sup.get("order_email") or "")
    body = "<div style=\"font-family:Arial,sans-serif;font-size:14px;line-height:1.5\">" + "<br>".join(html.escape(x) for x in text.split("\n")) + "</div>"
    err = salj.send_mail([("", to)], f"Prislista {sup.get('name', 'Petterssons Charkuteri')} – {pl['list']['label']}", text, body, attachments=att)
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO pl_mail(at, by_user, price_list, to_email, attachments, error) VALUES(?,?,?,?,?,?)", (srv.now(), sender, code, to, ", ".join(a[0] for a in att), err or ""))
        c.commit()
    if err:
        raise srv.ApiError(502, err)
    h.send_json({"sent": True, "to": to, "attachments": [a[0] for a in att]})


ROUTES = [("GET", r"/api/prislista/listor", lists, PERMS),
          ("GET", r"/api/prislista/pdf", pdf, PERMS),
          ("GET", r"/api/prislista/excel", excel, PERMS),
          ("POST", r"/api/prislista/mejl", mail, PERMS),
          ("PUT", r"/api/prislista/dolj", hide, ADMIN),
          ("PUT", r"/api/prislista/namn", rename, ADMIN),
          ("GET", r"/api/prislista", view, PERMS)]
