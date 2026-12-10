"""Direktorder – personalen skriver in en vanlig order på en kund, ungefär som orderbilden i Fortnox (Mattias 2026-12-08).

Än så länge finns ordern BARA i Portalen ("Än så länge är det bara i portalen, sen ska vi göra en riktig order när vi är i drift"):
den sparas här och mejlas till orderkontoret, som lägger in den i Fortnox. Inget skrivs till Fortnox härifrån.

  * Pris räknas alltid på servern: kundens prislista i Fortnox (prissteget för antalet), annars artikelkortets försäljningspris –
    då märks raden "pris ur artikelkortet". Saknas pris helt går raden inte att lägga. Säljaren kan ge radrabatt upp till
    do_max_discount procent (förvalt 15); rabatterade rader märks i listan och i mejlet. À-priset går inte att skriva över.
  * Allt är exkl. moms. Moms visas bara när momssatsen är känd för alla rader (ur Fortnox, se kampanjorder.vat_map) – den gissas inte.
  * Ordern raderas aldrig av sig själv: den makuleras. I testläge (kampanjorder.test_mode) kan administratören ta bort testorder.
En inloggad kund kan lägga direktorder på sin egen butik (Mattias 2026-12-08): alltid egen kund, ingen rabatt, Vår referens B2B, och
bara kundens leveransdagar går att välja. Kunden når underlag, artikelsök, spara, lista och makulera – inget annat.
Personalen väljer Vår referens bland säljarna i säljarregistret och ser kundens leveransdagar markerade, men får välja valfri dag.
"""
import json
import re
from datetime import date, timedelta

srv = None
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
ADMIN = ("calls_admin", "mgmt_view", "manage_users")
SCHEMA = """
CREATE TABLE IF NOT EXISTS do_orders (
  id INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, customer_number TEXT NOT NULL, customer_name TEXT NOT NULL DEFAULT '', price_list TEXT NOT NULL DEFAULT '',
  order_date TEXT NOT NULL, delivery_date TEXT NOT NULL, our_ref TEXT NOT NULL DEFAULT '', your_ref TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'sparad', total REAL NOT NULL DEFAULT 0, mail_at TEXT, mail_error TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, cancelled_at TEXT, cancelled_by INTEGER
);
CREATE TABLE IF NOT EXISTS do_rows (
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES do_orders(id), article_number TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '', qty REAL NOT NULL, list_price REAL NOT NULL, price_source TEXT NOT NULL DEFAULT '', discount_pct REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL, vat_pct REAL
);
CREATE INDEX IF NOT EXISTS do_orders_cust ON do_orders(customer_number, delivery_date);
CREATE TABLE IF NOT EXISTS do_orders_removed (id INTEGER PRIMARY KEY, removed_at TEXT NOT NULL, removed_by TEXT NOT NULL DEFAULT '', order_id INTEGER, customer_number TEXT, data TEXT NOT NULL);
"""
STATUS = {"sparad": "Sparad i Portalen", "makulerad": "Makulerad"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    if "is_packaging" not in {r[1] for r in c.execute("PRAGMA table_info(do_rows)")}:   # emballageraden märks (additivt)
        c.execute("ALTER TABLE do_rows ADD COLUMN is_packaging INTEGER NOT NULL DEFAULT 0")
    if "offer_id" not in {r[1] for r in c.execute("PRAGMA table_info(do_rows)")}:   # överskottsrad (overskott.py), additivt
        c.execute("ALTER TABLE do_rows ADD COLUMN offer_id INTEGER")
    c.commit()
    ko = _ko()   # det här är allt en kundinloggning når av direktordern (servern släpper bara fram funktionerna i CUSTOMER_OK)
    ko.CUSTOMER_OK = tuple(f for f in ko.CUSTOMER_OK if f not in (basis, articles, create, listing, cancel)) + (basis, articles, create, listing, cancel)
    ko.STATIC_OK = tuple(dict.fromkeys(ko.STATIC_OK + ("/direktorder", "/direktorder.html")))


def _own(u):
    return _ko().is_customer(u)


def _me_ref(c, u):
    """Den inloggades namn som Vår referens: säljarregistrets namn om användaren är kopplad till en säljare, annars visningsnamnet."""
    try:
        r = c.execute("SELECT name FROM crm_sellers WHERE user_id=? AND COALESCE(active,1)=1 ORDER BY id LIMIT 1", (u["id"],)).fetchone()
        if r and r[0]:
            return r[0]
    except Exception:
        pass
    return u["display_name"] or u["username"]


def _your_ref(c, nr):
    """Er referens ur kundkortet i Fortnox (YourReference), om det står något där."""
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(fx_customers)")}
        r = c.execute("SELECT raw%s FROM fx_customers WHERE customer_number=?" % (", detail" if "detail" in cols else ", NULL"), (nr,)).fetchone()
        for src in (r[1], r[0]) if r else ():
            try:
                d = json.loads(src or "{}")
            except ValueError:
                continue
            d = d.get("Customer", d) if isinstance(d, dict) else {}
            v = str(d.get("YourReference") or "").strip()
            if v:
                return v[:50]
    except Exception:
        pass
    return ""


def _refs(c, u):
    """Vår referens att välja bland: den inloggade själv (förvald) och säljarna i säljarregistret (aktiva)."""
    me = _me_ref(c, u)
    try:
        names = [r[0] for r in c.execute("SELECT name FROM crm_sellers WHERE COALESCE(active,1)=1 ORDER BY lower(name)")]
    except Exception:
        names = []
    return list(dict.fromkeys([me] + names))


def _next_days(cust, today, n=10):
    """Kundens närmaste leveransdagar (från i morgon)."""
    out, d = [], today
    for _ in range(60):
        d += timedelta(days=1)
        if d.weekday() in cust["delivery_days"]:
            out.append(d.isoformat())
            if len(out) >= n:
                break
    return out


def _ko():
    import kampanjorder
    return kampanjorder


def max_discount():
    try:
        return max(0.0, min(100.0, float(str(srv.get_setting("do_max_discount", "15")).replace(",", "."))))
    except ValueError:
        return 15.0


def _n(v, dec=2):
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def _q(v):
    return (f"{v:.3f}".rstrip("0").rstrip(".")).replace(".", ",")


class Pricer:
    """Pris, enhet, moms och back för artiklar på en kunds prislista. Läser bara Portalens kopia av Fortnox."""

    def __init__(self, c, price_list):
        import signage
        self.c, self.pl = c, price_list
        self.vat = _ko().vat_map(c)
        self.flags = signage.article_flags(c)
        try:
            import insikter
            self.marks = insikter._mark_articles(c, "korder", "korder")
        except Exception:
            self.marks = set()
        self.marks = set(self.marks) | {"OORDER"}   # märkningsraden för överskott läggs av servern, inte av säljaren

    def article(self, nr):
        return self.c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles WHERE article_number=?", (nr,)).fetchone()

    def price(self, nr, qty, sales_price=None):
        """(pris, källa) – prislistans steg för antalet, annars artikelkortets pris, annars (None, '')."""
        if self.pl:
            tiers = self.c.execute("SELECT from_qty, price FROM fx_prices WHERE price_list=? AND article_number=? AND price IS NOT NULL ORDER BY from_qty", (self.pl, nr)).fetchall()
            if tiers:
                p = tiers[0][1]
                for fq, pr in tiers:
                    if (fq or 0) <= (qty or 0):
                        p = pr
                if p and p > 0:
                    return round(p, 2), "prislista"
        if sales_price and sales_price > 0:
            return round(sales_price, 2), "artikelkort"
        return None, ""

    def info(self, a, qty=1):
        p, src = self.price(a["article_number"], qty, a["sales_price"])
        return {"article": a["article_number"], "name": a["description"] or "", "unit": a["unit"] or "st", "price": p, "price_source": src,
                "vat": self.vat.get(a["article_number"]), "pack": (self.flags.get(a["article_number"]) or {}).get("pack")}


def _order_dict(c, o):
    d = {k: o[k] for k in ("id", "customer_number", "customer_name", "price_list", "order_date", "delivery_date", "our_ref", "your_ref", "message", "status", "total", "mail_at", "mail_error", "created_at")}
    d["status_sv"] = STATUS.get(o["status"], o["status"])
    d["rows"] = [dict(r) for r in c.execute("SELECT article_number, description, unit, qty, list_price, price_source, discount_pct, price, vat_pct, COALESCE(is_packaging,0) is_packaging, offer_id FROM do_rows WHERE order_id=? ORDER BY is_packaging DESC, id", (o["id"],))]
    goods = [r for r in d["rows"] if not r["is_packaging"]]   # ordervärdet (total) är alltid utan emballage
    d["packaging_sum"] = round(sum(r["qty"] * r["price"] for r in d["rows"] if r["is_packaging"]), 2)
    d["vat"] = round(sum(r["qty"] * r["price"] * r["vat_pct"] / 100 for r in goods), 2) if goods and all(r["vat_pct"] is not None for r in goods) else None
    d["discounted"] = any(r["discount_pct"] and not r["offer_id"] for r in d["rows"])
    d["surplus"] = any(r["offer_id"] for r in d["rows"])
    return d


def basis(h, u):
    """GET /api/direktorder/underlag?kund=NR – kunden, förvalda uppgifter och kundens senaste direktorder."""
    own = _own(u)
    nr = own or str(h.query.get("kund") or "").strip()   # en kund ser alltid bara sin egen kund
    with srv.db_lock:
        c = srv.db()
        cust = _ko()._customer(c, nr)
        orders = [_order_dict(c, o) for o in c.execute("SELECT * FROM do_orders WHERE customer_number=? ORDER BY id DESC LIMIT 15", (nr,))]
        refs = [] if own else _refs(c, u)
        yref = "" if own else _your_ref(c, nr)
        pk, pk_src = _ko().packaging_article(c, cust)   # kundens emballage, förvalt först på ordern
        pack = {**Pricer(c, cust["price_list"]).info(pk), "source": pk_src} if pk else None
        try:
            import overskott
            offers = overskott.for_customer(c, cust, Pricer(c, cust["price_list"]), own=bool(own))
        except Exception:
            offers = []
    if own:
        for o in orders:
            o["mail_error"] = ""
    h.send_json({"customer": cust, "today": date.today().isoformat(), "our_ref": "B2B" if own else refs[0], "refs": refs, "your_ref": yref,
                 "max_discount": 0 if own else max_discount(), "packaging": pack, "next_days": _next_days(cust, date.today()), "customer_mode": bool(own),
                 "offers": offers, "me": u["display_name"] or u["username"], "mail_to": "" if own else srv.get_setting("ko_order_email", _ko().DEFAULT_MAIL), "orders": orders,
                 "can_remove": bool(not own and srv.can(u, "manage_users") and _ko().test_mode())})


def articles(h, u):
    """GET /api/direktorder/artiklar?kund=NR&q=falu – aktiva artiklar som matchar (nummer eller namn), med kundens pris."""
    nr = _own(u) or str(h.query.get("kund") or "").strip()
    words = str(h.query.get("q") or "")[:60].casefold().split()
    with srv.db_lock:
        c = srv.db()
        cust = _ko()._customer(c, nr)
        pr = Pricer(c, cust["price_list"])
        hits = []
        for a in c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles WHERE active=1 ORDER BY description COLLATE NOCASE"):
            if a["article_number"] in pr.marks:
                continue
            txt = f"{a['article_number']} {a['description'] or ''}".casefold()
            if all(w in txt for w in words):
                hits.append(a)
        q = " ".join(words)
        hits.sort(key=lambda a: (a["article_number"].casefold() != q, not a["article_number"].casefold().startswith(q)))   # exakt nummer först, sedan nummer som börjar så
        out = [pr.info(a) for a in hits[:12]]
    h.send_json({"articles": out, "more": max(0, len(hits) - 12)})


def _mail_text(od, who, cancelled=False):
    lines = [f"{'MAKULERAD ' if cancelled else ''}Direktorder D{od['id']} från Portalen" + (" – innehåller ÖVERSKOTT (märkningsrad OORDER)" if od.get("surplus") else ""), "",
             f"Kund: {od['customer_number']} {od['customer_name']}" + (f" (prislista {od['price_list']})" if od["price_list"] else ""),
             f"Orderdatum: {od['order_date']}", f"Leveransdatum: {od['delivery_date']}", f"Vår referens: {od['our_ref']}", f"Er referens: {od['your_ref'] or '-'}"]
    if od["message"]:
        lines.append(f"Meddelande: {od['message']}")
    lines += ["", "Art.nr · Benämning · Antal · À-pris · Summa"]
    for r in od["rows"]:
        note = (" (emballage)" if r.get("is_packaging") else "") + (f" (ÖVERSKOTT Ö{r['offer_id']}, ord. {_n(r['list_price'])})" if r.get("offer_id") else f" (rabatt {_q(r['discount_pct'])} %, ord. {_n(r['list_price'])})" if r["discount_pct"] else "") + (" (pris ur artikelkortet – saknas i prislistan)" if r["price_source"] == "artikelkort" else "")
        lines.append(f"{r['article_number']} · {r['description']} · {_q(r['qty'])} {r['unit']} · {_n(r['price'])} · {_n(r['qty'] * r['price'])}{note}")
    lines += ["", f"Summa varor exkl. moms (utan emballage): {_n(od['total'])} kr", "", "Ordern finns bara i Portalen. Lägg in den i Fortnox." if not cancelled else f"Makulerad av {who}. Är den redan inlagd i Fortnox ska den makuleras där också."]
    return "\n".join(lines)


def _send(od, who, cancelled=False):
    """Mejlet skickas utan databaslåset (en långsam e-postserver får inte frysa Portalen, granskningen F9)."""
    to = srv.get_setting("ko_order_email", _ko().DEFAULT_MAIL)
    try:
        import salj
        err = salj.send_mail([("Order", to)], f"{'MAKULERAD direktorder' if cancelled else 'Direktorder'} D{od['id']} – {od['customer_name']}, leverans {od['delivery_date']}", _mail_text(od, who, cancelled))
    except Exception as e:
        err = f"Kunde inte skicka: {e.__class__.__name__}"
    if not cancelled:
        with srv.db_lock:
            c = srv.db()
            c.execute("UPDATE do_orders SET mail_at=?, mail_error=? WHERE id=?", (None if err else srv.now(), err or "", od["id"]))
            c.commit()
        od["mail_at"], od["mail_error"] = (None if err else srv.now()), err or ""
    return err


def create(h, u):
    """POST /api/direktorder {customer, delivery_date, your_ref, message, token, rows: [{article, qty, discount_pct}]}"""
    d = h.body()
    if not isinstance(d, dict) or not isinstance(d.get("rows"), list):
        raise srv.ApiError(400, "Ogiltig order")
    token = re.sub(r"[^A-Za-z0-9\-]", "", str(d.get("token") or ""))[:40]
    if len(token) < 8:
        raise srv.ApiError(400, "Ordern saknar kontrollnyckel – ladda om sidan")
    today = date.today()
    try:
        dd = date.fromisoformat(str(d.get("delivery_date") or "")[:10])
    except ValueError:
        raise srv.ApiError(400, "Ange leveransdatum")
    if dd < today:
        raise srv.ApiError(400, "Leveransdatum kan inte vara bakåt i tiden")
    your_ref, message = srv.txt(d, "your_ref", 50) or "", srv.txt(d, "message", 500) or ""
    own = _own(u)
    who, mx = u["display_name"] or u["username"], (0.0 if own else max_discount())
    with srv.db_lock:
        c = srv.db()
        done = c.execute("SELECT * FROM do_orders WHERE token=?", (token,)).fetchone()
        if done and (not own or done["customer_number"] == own):   # samma order skickad två gånger (dubbelklick, dålig uppkoppling)
            h.send_json({"order": _order_dict(c, done), "duplicate": True})
            return
        if done:
            raise srv.ApiError(400, "Ordern saknar kontrollnyckel – ladda om sidan")
        cust = _ko()._customer(c, own or str(d.get("customer") or "").strip())
        if not cust["active"]:
            raise srv.ApiError(400, "Kunden är inte aktiv i Fortnox")
        if own:   # kunden: bara egna leveransdagar, från i morgon; Vår referens B2B; er referens = personens namn om inget annat skrivs
            if dd <= today or dd.weekday() not in cust["delivery_days"]:
                raise srv.ApiError(400, "Välj en av era leveransdagar")
            ref, your_ref = "B2B", your_ref or who
        else:
            ref = (srv.txt(d, "our_ref", 60) or "").strip()
            ref = ref if ref in _refs(c, u) else _me_ref(c, u)
        pr = Pricer(c, cust["price_list"])
        pk, _src = _ko().packaging_article(c, cust)
        try:
            import insikter
            exc = insikter.excluder()
        except Exception:
            exc = lambda a: False
        lines, per_offer = [], {}
        import overskott
        for i, r in enumerate(d["rows"][:200], 1):
            if not isinstance(r, dict) or not str(r.get("article") or "").strip():
                continue
            art = pr.article(str(r["article"]).strip())
            if not art or not art["active"] or art["article_number"] in pr.marks:
                raise srv.ApiError(400, f"Rad {i}: artikeln {r.get('article')} finns inte eller är inte aktiv")
            try:
                qty = float(str(r.get("qty")).replace(",", ".").replace(" ", ""))
                disc = float(str(r.get("discount_pct") or 0).replace(",", ".").replace(" ", ""))
            except ValueError:
                raise srv.ApiError(400, f"Rad {i}: antal och rabatt måste vara siffror")
            if qty != qty or qty <= 0 or qty > 100000:
                raise srv.ApiError(400, f"Rad {i} ({art['description']}): antal måste vara större än 0")
            emb = bool((pk and art["article_number"] == pk["article_number"]) or exc(art["article_number"]))   # emballage: ingen rabatt, räknas inte i ordervärdet
            if emb:
                disc = 0.0
            if disc != disc or disc < 0 or disc > mx:
                raise srv.ApiError(400, f"Rad {i} ({art['description']}): rabatten får vara högst {_q(mx)} %")
            lp, src = pr.price(art["article_number"], qty, art["sales_price"])
            if lp is None:
                raise srv.ApiError(400, f"Rad {i} ({art['description']}): pris saknas både i kundens prislista och på artikelkortet")
            oid_ = r.get("offer")
            if oid_ not in (None, "", 0):   # överskottsrad: priset styrs av överskottets gräns, inte av radrabatten
                try:
                    oid_ = int(oid_)
                except (TypeError, ValueError):
                    raise srv.ApiError(400, f"Rad {i}: ogiltigt överskott")
                try:
                    o_, p_ = overskott.check_row(c, oid_, cust, lp, r.get("price"), bool(own), today)
                except srv.ApiError as e:
                    raise srv.ApiError(400, f"Rad {i} ({art['description']}): {e.msg}")
                if o_["article_number"] != art["article_number"]:
                    raise srv.ApiError(400, f"Rad {i}: artikeln hör inte till överskottet")
                per_offer[oid_] = per_offer.get(oid_, 0) + qty
                if per_offer[oid_] > overskott.left(c, o_) + 1e-9:
                    raise srv.ApiError(400, f"Rad {i} ({art['description']}): bara {overskott.left(c, o_):g} {art['unit'] or 'st'} kvar av överskottet")
                lines.append((art["article_number"], art["description"] or "", art["unit"] or "st", qty, lp, src, round((1 - p_ / lp) * 100, 2) if lp else 0, p_, pr.vat.get(art["article_number"]), 0, oid_))
                continue
            lines.append((art["article_number"], art["description"] or "", art["unit"] or "st", qty, lp, src, disc, round(lp * (1 - disc / 100), 2), pr.vat.get(art["article_number"]), 1 if emb else 0, None))
        if not any(not l[9] for l in lines):
            raise srv.ApiError(400, "Ordern har inga rader")
        if per_offer:   # märkningsraden för överskottsorder (som KORDER för kampanjer), pris 0 – påverkar inte ordervärdet
            ma = pr.article(overskott.MARK)
            lines.append((overskott.MARK, (ma["description"] if ma else "") or overskott.MARK_NAME, (ma["unit"] if ma else "") or "info", 1, 0, "märkning", 0, 0, None, 0, None))
        total = round(sum(l[3] * l[7] for l in lines if not l[9]), 2)
        oid = c.execute("INSERT INTO do_orders(token, customer_number, customer_name, price_list, order_date, delivery_date, our_ref, your_ref, message, status, total, created_at, created_by) "
                        "VALUES(?,?,?,?,?,?,?,?,?,'sparad',?,?,?)", (token, cust["customer_number"], cust["name"], cust["price_list"], today.isoformat(), dd.isoformat(), ref, your_ref, message, total, srv.now(), u["id"])).lastrowid
        c.executemany("INSERT INTO do_rows(order_id, article_number, description, unit, qty, list_price, price_source, discount_pct, price, vat_pct, is_packaging, offer_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [(oid, *l) for l in lines])
        c.commit()
        od = _order_dict(c, c.execute("SELECT * FROM do_orders WHERE id=?", (oid,)).fetchone())
    err = _send(od, who)
    if own:
        od["mail_error"] = ""
    h.send_json({"order": od, "mail_error": "" if own else (err or ""), "mail_to": "" if own else srv.get_setting("ko_order_email", _ko().DEFAULT_MAIL)}, 201)


def listing(h, u):
    """GET /api/direktorder?kund=&q=&sida= – direktorder, nyast först. q söker på kund, ordernummer (D12), artikel och referens."""
    own = _own(u)
    nr = own or str(h.query.get("kund") or "").strip()
    words = str(h.query.get("q") or "")[:60].casefold().split()
    try:
        page = max(1, int(h.query.get("sida") or 1))
    except ValueError:
        page = 1
    per = 25
    with srv.db_lock:
        c = srv.db()
        rows = c.execute("SELECT * FROM do_orders" + (" WHERE customer_number=?" if nr else "") + " ORDER BY id DESC", (nr,) if nr else ()).fetchall()
        out = []
        for o in rows:
            od = _order_dict(c, o)
            txt = " ".join([f"d{o['id']}", o["customer_number"], o["customer_name"], o["our_ref"], o["your_ref"]] + [f"{r['article_number']} {r['description']}" for r in od["rows"]]).casefold()
            if all(w in txt for w in words):
                if own:
                    od["mail_error"] = ""
                out.append(od)
    h.send_json({"orders": out[(page - 1) * per:page * per], "total": len(out), "page": page, "pages": max(1, -(-len(out) // per)),
                 "can_remove": bool(not own and srv.can(u, "manage_users") and _ko().test_mode())})


def _get(c, oid):
    o = c.execute("SELECT * FROM do_orders WHERE id=?", (int(oid),)).fetchone()
    if not o:
        raise srv.ApiError(404, "Ordern finns inte")
    return o


def cancel(h, u, oid):
    """DELETE /api/direktorder/<id> – makulerar (raderas inte). Den som lade ordern eller en säljledare. Orderkontoret får ett mejl."""
    who = u["display_name"] or u["username"]
    with srv.db_lock:
        c = srv.db()
        o = _get(c, oid)
        own = _own(u)
        if own and o["customer_number"] != own:
            raise srv.ApiError(404, "Ordern finns inte")
        if not own and o["created_by"] != u["id"] and not any(srv.can(u, p) for p in ADMIN):
            raise srv.ApiError(403, "Bara den som lade ordern eller en säljledare kan makulera den")
        if o["status"] == "makulerad":
            raise srv.ApiError(409, "Ordern är redan makulerad")
        c.execute("UPDATE do_orders SET status='makulerad', cancelled_at=?, cancelled_by=? WHERE id=?", (srv.now(), u["id"], o["id"]))
        c.commit()
        od = _order_dict(c, _get(c, oid))
    err = _send(od, who, cancelled=True)
    h.send_json({"order": od, "mail_error": "" if own else (err or "")})


def resend(h, u, oid):
    who = u["display_name"] or u["username"]
    with srv.db_lock:
        c = srv.db()
        o = _get(c, oid)
        if o["status"] != "sparad":
            raise srv.ApiError(409, "Ordern är makulerad")
        od = _order_dict(c, o)
    err = _send(od, who)
    h.send_json({"order": od, "mail_error": err or ""})


def archive_delete(c, o, who):
    od = _order_dict(c, o)
    c.execute("INSERT INTO do_orders_removed(removed_at, removed_by, order_id, customer_number, data) VALUES(?,?,?,?,?)", (srv.now(), who, o["id"], o["customer_number"], json.dumps({**od, "token": o["token"]}, ensure_ascii=False)))
    c.execute("DELETE FROM do_rows WHERE order_id=?", (o["id"],))
    c.execute("DELETE FROM do_orders WHERE id=?", (o["id"],))


def remove(h, u, oid):
    """POST /api/direktorder/<id>/tabort – ta bort en testorder helt (bara administratör, bara i testläge). Sparas i arkivet."""
    if not _ko().test_mode():
        raise srv.ApiError(403, "Testläget är avstängt – order kan inte tas bort, bara makuleras")
    with srv.db_lock:
        c = srv.db()
        archive_delete(c, _get(c, oid), u["display_name"] or u["username"])
        c.commit()
    h.send_json({"removed": int(oid)})


ROUTES = [("GET", r"/api/direktorder/underlag", basis, PERMS),
          ("GET", r"/api/direktorder/artiklar", articles, PERMS),
          ("GET", r"/api/direktorder", listing, PERMS),
          ("POST", r"/api/direktorder", create, PERMS),
          ("DELETE", r"/api/direktorder/(\d+)", cancel, PERMS),
          ("POST", r"/api/direktorder/(\d+)/mejl", resend, PERMS),
          ("POST", r"/api/direktorder/(\d+)/tabort", remove, ("manage_users",))]
