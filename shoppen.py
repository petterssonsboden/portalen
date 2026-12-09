"""Shoppen – hela sortimentet som en webbshop (Mattias 2026-12-09: "Hela sortimentet", "en slags mer försäljning ska läggas till
som när man handlar i en vanlig webshop"). Egen knapp bredvid Beställ kampanjer, Orderhistorik, Direktorder och Överskott.

  * Sortimentet = aktiva artiklar med pris för kunden (prislistan, annars artikelkortet), grupperat på produktgrupp och undergrupp
    ur CATEGORY på artikelkortet. Märkningsrader (KORDER, OORDER) och emballage visas inte.
  * Favoriter (hjärtat) sparas per kund i Portalen. Kundvagnen ligger i webbläsaren tills den skickas.
  * Kassan är direktordern: raderna förs över dit, och ordern följer direktorderns regler (leveransdagar, emballage, referenser,
    mejl till orderkontoret). Inget skrivs till Fortnox.
  * Merförsäljning räknas ur Portalens kopia av Fortnox-ordrarna – ingen AI gissar:
      "Andra köper också" = varor som oftast ligger på samma order som det som finns i kundvagnen (senaste halvåret),
      "Ni brukar köpa"   = varor kunden har beställt minst två gånger senaste halvåret men inte har i kundvagnen,
      och aktiva överskott kunden får se.
  * Lagersaldot används inte (opålitligt).
"""
from datetime import date, timedelta

srv = None
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_fav (customer_number TEXT NOT NULL, article_number TEXT NOT NULL, created_at TEXT, created_by TEXT,
  PRIMARY KEY(customer_number, article_number));
"""
MARKS = {"KORDER", "OORDER"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    import kampanjorder as ko   # kundinloggningen når sortimentet, sina favoriter och förslagen – inget annat härifrån
    ko.CUSTOMER_OK = tuple(f for f in ko.CUSTOMER_OK if f not in (assortment, favorite, tips)) + (assortment, favorite, tips)
    ko.STATIC_OK = tuple(dict.fromkeys(ko.STATIC_OK + ("/shoppen", "/shoppen.html")))


def _ko():
    import kampanjorder
    return kampanjorder


def _cust(h, u, c):
    own = _ko().is_customer(u)
    nr = own or str(h.query.get("kund") or "").strip()
    return _ko()._customer(c, nr), bool(own)


def _helpers(c, cust):
    import direktorder, salesq, insikter, signage
    for m in (salesq, insikter, signage):
        if getattr(m, "srv", None) is None:
            m.srv = srv
    pr = direktorder.Pricer(c, cust["price_list"])
    try:
        exc = insikter.excluder()
    except Exception:
        exc = lambda a: False
    try:
        pk, _src = _ko().packaging_article(c, cust)
    except Exception:
        pk = None
    try:
        import artkind
        kinds = artkind.kinds(c)
    except Exception:
        kinds = {}
    return pr, exc, (pk["article_number"] if pk else None), salesq.categories(c), kinds   # pk är en databasrad (inte dict)


def _bought(c, nr, days=180):
    lo = (date.today() - timedelta(days=days)).isoformat()
    out = {}
    try:
        for a, n in c.execute("SELECT r.article_number, COUNT(DISTINCT o.doc) FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.customer_number=? AND o.cancelled=0 "
                              "AND COALESCE(NULLIF(o.delivery_date,''), o.order_date)>=? AND COALESCE(r.ordered,0)>0 GROUP BY r.article_number", (nr, lo)):
            out[a] = n
    except Exception:
        pass
    return out


def _item(pr, a, cats, kinds, favs, bought, offers):
    info = pr.info(a)
    g, s = cats.get(a["article_number"], ("", ""))
    k = kinds.get(a["article_number"])
    return {**info, "group": g or "ÖVRIGT", "sub": s, "fav": a["article_number"] in favs, "bought": bought.get(a["article_number"], 0),
            "vip": bool((pr.flags.get(a["article_number"]) or {}).get("vip")), "bulk": bool(k and k[0] == "lv"), "offer": offers.get(a["article_number"])}


def assortment(h, u):
    """GET /api/shoppen/sortiment?kund=NR – hela sortimentet med kundens priser, grupperat."""
    with srv.db_lock:
        c = srv.db()
        cust, own = _cust(h, u, c)
        pr, exc, pk, cats, kinds = _helpers(c, cust)
        favs = {r[0] for r in c.execute("SELECT article_number FROM shop_fav WHERE customer_number=?", (cust["customer_number"],))}
        bought = _bought(c, cust["customer_number"])
        try:
            import overskott
            offers = {o["article"]: {"offer": o["offer"], "left": o["left"], "price": o["price"]} for o in overskott.for_customer(c, cust, pr, own=own)}
        except Exception:
            offers = {}
        items = []
        for a in c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles WHERE active=1"):
            nr = a["article_number"]
            if nr in pr.marks or nr.upper() in MARKS or nr == pk or exc(nr):
                continue
            it = _item(pr, a, cats, kinds, favs, bought, offers)
            if it["price"] is None:
                continue   # pris saknas för kunden – går inte att beställa
            items.append(it)
    items.sort(key=lambda x: (x["group"] == "ÖVRIGT", x["group"], x["sub"], (x["name"] or "").casefold()))
    h.send_json({"customer": cust, "customer_mode": own, "items": items, "groups": sorted({x["group"] for x in items}, key=lambda g: (g == "ÖVRIGT", g)),
                 "favorites": len(favs)})


def favorite(h, u):
    """POST /api/shoppen/favorit {customer, article, on} – hjärtat."""
    d = h.body() or {}
    own = _ko().is_customer(u)
    nr = own or str(d.get("customer") or "").strip()
    art = str(d.get("article") or "").strip()
    with srv.db_lock:
        c = srv.db()
        _ko()._customer(c, nr)
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=? AND active=1", (art,)).fetchone():
            raise srv.ApiError(400, "Artikeln finns inte")
        if d.get("on"):
            c.execute("INSERT OR IGNORE INTO shop_fav(customer_number, article_number, created_at, created_by) VALUES(?,?,?,?)", (nr, art, srv.now(), u["display_name"] or u["username"]))
        else:
            c.execute("DELETE FROM shop_fav WHERE customer_number=? AND article_number=?", (nr, art))
        c.commit()
    h.send_json({"ok": True, "on": bool(d.get("on"))})


def tips(h, u):
    """GET /api/shoppen/forslag?kund=NR&vagn=1012,1044 – merförsäljning som i en webbshop."""
    cart = [a.strip() for a in str(h.query.get("vagn") or "").split(",") if a.strip()][:60]
    lo = (date.today() - timedelta(days=180)).isoformat()
    with srv.db_lock:
        c = srv.db()
        cust, own = _cust(h, u, c)
        pr, exc, pk, cats, kinds = _helpers(c, cust)
        ok = lambda nr: nr not in cart and nr not in pr.marks and nr.upper() not in MARKS and nr != pk and not exc(nr)
        also = {}
        if cart:
            try:
                q = ("SELECT r2.article_number, COUNT(DISTINCT r2.doc) FROM fx_order_rows r1 JOIN fx_orders o ON o.doc=r1.doc JOIN fx_order_rows r2 ON r2.doc=r1.doc "
                     "WHERE r1.article_number IN (%s) AND o.cancelled=0 AND COALESCE(NULLIF(o.delivery_date,''), o.order_date)>=? AND COALESCE(r2.ordered,0)>0 "
                     "GROUP BY r2.article_number ORDER BY 2 DESC LIMIT 80") % ",".join("?" * len(cart))
                for a, n in c.execute(q, cart + [lo]):
                    if ok(a):
                        also[a] = n
            except Exception:
                also = {}
        bought = _bought(c, cust["customer_number"])
        usual = {a: n for a, n in bought.items() if n >= 2 and ok(a)}
        favs = {r[0] for r in c.execute("SELECT article_number FROM shop_fav WHERE customer_number=?", (cust["customer_number"],))}
        try:
            import overskott
            offers = [o for o in overskott.for_customer(c, cust, pr, own=own) if o["article"] not in cart]
        except Exception:
            offers = []
        offmap = {o["article"]: {"offer": o["offer"], "left": o["left"], "price": o["price"]} for o in offers}

        def items(nrs, why):
            out = []
            for nr, n in nrs:
                a = pr.article(nr)
                if not a or not a["active"]:
                    continue
                it = _item(pr, a, cats, kinds, favs, bought, offmap)
                if it["price"] is None:
                    continue
                it["why"] = why(n)
                out.append(it)
                if len(out) >= 4:
                    break
            return out
        also_l = items(sorted(also.items(), key=lambda x: -x[1]), lambda n: f"Ligger på samma order {n} gång{'er' if n != 1 else ''} det senaste halvåret")
        seen = {x["article"] for x in also_l}
        usual_l = items([x for x in sorted(usual.items(), key=lambda x: -x[1]) if x[0] not in seen], lambda n: f"Ni har beställt den {n} gånger det senaste halvåret")
    h.send_json({"also": also_l, "usual": usual_l, "offers": offers[:4]})


ROUTES = [("GET", r"/api/shoppen/sortiment", assortment, PERMS),
          ("POST", r"/api/shoppen/favorit", favorite, PERMS),
          ("GET", r"/api/shoppen/forslag", tips, PERMS)]
