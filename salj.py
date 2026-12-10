"""
Sälj: erbjudanden till kunder, t.ex. ett överskott av en produkt med bäst före-datum.

Flöde: admin skapar ett erbjudande (Fortnox-artikel, antal, bäst före, ev. pris) -> väljer kunder (från Fortnox,
med förslag på dem som köpt artikeln) -> varje kund får ett e-postmeddelande med en Beställ-knapp och en personlig
länk -> kunden beställer på en enkel sida (/bestall.html?t=…) -> antalet räknas ned, admin får ett mejl med ordern
och kunden en bekräftelse -> admin skapar ordern i Fortnox med en knapp (eller automatiskt, om det är påslaget).

Saknas publik adress används en mailto-knapp i stället: kunden skickar ett färdigskrivet beställningsmejl.
E-post skickas via SMTP (t.ex. Microsoft 365 eller Gmail). Lösenordet sparas bara på servern.
"""
import html
import json
import re
import secrets
import smtplib
import ssl
import threading
import time
import urllib.parse
from email.message import EmailMessage
from email import policy as _policy
from email.utils import formataddr, make_msgid

srv = None
_rate = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS s_offers (
  id INTEGER PRIMARY KEY,
  article_number TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  unit TEXT NOT NULL DEFAULT 'st',
  qty_total REAL NOT NULL DEFAULT 0,
  qty_left REAL NOT NULL DEFAULT 0,
  best_before TEXT NOT NULL DEFAULT '',
  price REAL,                       -- erbjudandepris per enhet (tomt = kundens vanliga pris i Fortnox)
  show_price INTEGER NOT NULL DEFAULT 1,
  min_qty REAL NOT NULL DEFAULT 1,
  valid_until TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',   -- open / closed
  created_at TEXT, created_by INTEGER
);
CREATE TABLE IF NOT EXISTS s_recipients (
  id INTEGER PRIMARY KEY,
  offer_id INTEGER NOT NULL,
  customer_number TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL,
  token TEXT NOT NULL UNIQUE,
  sent_at TEXT, send_error TEXT NOT NULL DEFAULT '', opened_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_s_rec_offer ON s_recipients(offer_id);
CREATE TABLE IF NOT EXISTS s_optout (
  email TEXT PRIMARY KEY,           -- gemener
  customer_number TEXT NOT NULL DEFAULT '',
  at TEXT, source TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS s_orders (
  id INTEGER PRIMARY KEY,
  offer_id INTEGER NOT NULL,
  recipient_id INTEGER,
  customer_number TEXT NOT NULL DEFAULT '',
  customer_name TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  qty REAL NOT NULL,
  reference TEXT NOT NULL DEFAULT '',
  comment TEXT NOT NULL DEFAULT '',
  delivery_date TEXT NOT NULL DEFAULT '',
  created_at TEXT,
  status TEXT NOT NULL DEFAULT 'ny',     -- ny / fortnox / hanterad / avböjd
  fortnox_doc TEXT NOT NULL DEFAULT '', fortnox_error TEXT NOT NULL DEFAULT '',
  handled_by INTEGER, handled_at TEXT
);
"""


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)


def _get(k, d=""):
    return srv.get_setting("sl_" + k, d)


def _set(**kv):
    with srv.db_lock:
        for k, v in kv.items():
            srv.db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             ("sl_" + k, "" if v is None else str(v)))
        srv.db().commit()


def _num(v, name, allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except ValueError:
        raise srv.ApiError(400, f"Ogiltigt värde: {name}")


def _fmt(v, dec=None):
    if v is None:
        return ""
    if dec is None:
        dec = 0 if abs(v - round(v)) < 1e-9 else 2
    s = f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def _date_sv(d):
    return d or ""


EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}$")


# ---------------------------------------------------------------------------- e-post
def smtp_ready():
    return bool(_get("smtp_host") and _get("from_email"))


def send_mail(to_list, subject, text, html_body=None, reply_to=None, conn=None, headers=None, attachments=None):
    """Skickar ett mejl. to_list: lista av (namn, adress). attachments: lista av (filnamn, bytes, mimetyp). Returnerar None eller felmeddelande."""
    host, port = _get("smtp_host"), int(_get("smtp_port", "587") or 587)
    sec, user, pw = _get("smtp_security", "starttls"), _get("smtp_user"), _get("smtp_password")
    if not host or not _get("from_email"):
        return "E-postinställningar saknas (Sälj → E-postinställningar)"
    import env
    if env.is_dev():  # utvecklingsmiljön: aldrig e-post till verkliga mottagare
        if not env.dev_mail_to():
            print(f"Utvecklingsmiljö: e-post till {len(to_list)} mottagare skickades inte ({subject[:60]})")
            return "Utvecklingsmiljö: e-post skickas inte (sätt PS_DEV_MAIL för att skicka till en testadress)"
        subject = "[TEST] " + subject
        to_list = [("Test", env.dev_mail_to())]
    msg = EmailMessage(policy=_policy.SMTP.clone(max_line_length=998))  # långa List-Unsubscribe-rader får inte kodas om
    msg["Subject"] = subject
    msg["From"] = formataddr((_get("from_name") or "Petterssons Charkuteri", _get("from_email")))
    msg["To"] = ", ".join(formataddr(t) for t in to_list)
    rt = reply_to or _get("reply_to")
    if rt:
        msg["Reply-To"] = rt
    msg["Message-ID"] = make_msgid(domain=(_get("from_email").split("@")[-1] or None))
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    for fn, data, ctype in attachments or []:   # bilagor (t.ex. prislistan som PDF/Excel)
        mt, _, st = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=mt, subtype=st or "octet-stream", filename=fn)
    try:
        s = conn
        if s is None:
            s = _smtp_connect(host, port, sec, user, pw)
        s.send_message(msg)
        if conn is None:
            s.quit()
        return None
    except (smtplib.SMTPException, OSError, ssl.SSLError) as e:
        return f"Kunde inte skicka: {e.__class__.__name__}: {str(e)[:200]}"


def _smtp_connect(host, port, sec, user, pw):
    ctx = ssl.create_default_context()
    if sec == "ssl":
        s = smtplib.SMTP_SSL(host, port, timeout=30, context=ctx)
    else:
        s = smtplib.SMTP(host, port, timeout=30)
        if sec == "starttls":
            s.starttls(context=ctx)
    if user:
        s.login(user, pw)
    return s


# ---------------------------------------------------------------------------- mejlets innehåll
def _order_link(token):
    base = (_get("public_url") or "").rstrip("/")
    return f"{base}/bestall.html?t={token}" if base else None


def _mailto(offer, rec):
    to = _get("reply_to") or _get("from_email")
    subj = f"Beställning: {offer['name']} ({offer['article_number']})"
    body = (f"Hej!\n\nVi vill beställa från ert erbjudande:\n\n{offer['name']} (art.nr {offer['article_number']})\n"
            f"Antal ({offer['unit']}): \nLeveransdag: \nReferens: \n\n"
            f"Kund: {rec['name']} {('(kundnr ' + rec['customer_number'] + ')') if rec['customer_number'] else ''}\nErbjudande #{offer['id']}\n")
    return "mailto:" + urllib.parse.quote(to) + "?" + urllib.parse.urlencode({"subject": subj, "body": body}, quote_via=urllib.parse.quote)


def _unsub(rec):
    """(länk för avregistrering i mejlet, List-Unsubscribe-huvuden)"""
    to = _get("reply_to") or _get("from_email")
    mailto = "mailto:" + urllib.parse.quote(to) + "?" + urllib.parse.urlencode({"subject": "Avregistrera erbjudanden"}, quote_via=urllib.parse.quote)
    base = (_get("public_url") or "").rstrip("/")
    if base:
        page = f"{base}/bestall.html?t={rec['token']}&avreg=1"
        hdr = {"List-Unsubscribe": f"<{base}/api/bestall/{rec['token']}/avregistrera>, <{mailto}>"}
        if base.startswith("https://"):
            hdr["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        return page, hdr
    return mailto, {"List-Unsubscribe": f"<{mailto}>"}


def offer_mail(offer, rec):
    """(ämne, text, html) för ett erbjudande till en mottagare."""
    e = html.escape
    link = _order_link(rec["token"]) or _mailto(offer, rec)
    price = f"{_fmt(offer['price'], 2)} kr/{offer['unit']}" if offer["price"] is not None and offer["show_price"] else ""
    rows = [("Artikel", f"{offer['name']} (art.nr {offer['article_number']})" if offer["article_number"] else offer["name"]),
            ("Antal", f"{_fmt(offer['qty_left'])} {offer['unit']}"), ("Bäst före", offer["best_before"]), ("Pris", price),
            ("Minsta beställning", f"{_fmt(offer['min_qty'])} {offer['unit']}" if offer["min_qty"] and offer["min_qty"] > 1 else ""),
            ("Beställ senast", offer["valid_until"])]
    rows = [r for r in rows if r[1]]
    company = _get("from_name") or "Petterssons Charkuteri"
    subject = f"Erbjudande: {offer['name']}" + (f" – bäst före {offer['best_before']}" if offer["best_before"] else "")
    greet = f"Hej {rec['name']}!" if rec["name"] else "Hej!"
    msg = offer["message"] or "Vi har ett överskott av produkten nedan och erbjuder den till er i första hand. Först till kvarn gäller."
    unsub, _ = _unsub(rec)
    text = (f"{greet}\n\n{msg}\n\n" + "\n".join(f"{a}: {b}" for a, b in rows) +
            f"\n\nBeställ här: {link}\n\nMed vänliga hälsningar\n{company}\n\n"
            f"Vill ni inte få fler erbjudanden från oss? Avregistrera er här: {unsub}\n")
    tr = "".join(f'<tr><td style="padding:6px 12px 6px 0;color:#6b716c;white-space:nowrap">{e(a)}</td><td style="padding:6px 0;font-weight:600">{e(b)}</td></tr>' for a, b in rows)
    body = f"""<!DOCTYPE html><html><body style="margin:0;background:#f3f1ec;font-family:Arial,Helvetica,sans-serif;color:#1d1d1b">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f1ec;padding:24px 0"><tr><td align="center">
<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="max-width:560px;background:#fff;border-radius:10px;overflow:hidden">
<tr><td style="background:#e41021;color:#fff;padding:16px 24px;font-size:18px;font-weight:bold">{e(company)}</td></tr>
<tr><td style="padding:24px">
<p style="margin:0 0 12px;font-size:16px">{e(greet)}</p>
<p style="margin:0 0 18px;font-size:15px;line-height:1.5">{e(msg).replace(chr(10), '<br>')}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="font-size:15px;margin-bottom:22px">{tr}</table>
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="background:#e41021;border-radius:8px">
<a href="{e(link)}" style="display:inline-block;padding:14px 28px;color:#fff;text-decoration:none;font-weight:bold;font-size:16px">Beställ</a></td></tr></table>
<p style="margin:18px 0 0;font-size:12px;color:#6b716c">{'Länken är personlig för er.' if _order_link(rec['token']) else 'Knappen öppnar ett färdigskrivet beställningsmejl – fyll i antal och skicka.'} Frågor? Svara på det här mejlet.</p>
<p style="margin:10px 0 0;font-size:11px;color:#8a8f8b">Ni får det här för att ni är kund hos {e(company)}. <a href="{e(unsub)}" style="color:#8a8f8b">Vill ni inte få fler erbjudanden? Avregistrera er här.</a></p>
</td></tr></table></td></tr></table></body></html>"""
    return subject, text, body


# ---------------------------------------------------------------------------- hjälp
def _offer(c, oid):
    r = c.execute("SELECT * FROM s_offers WHERE id=?", (oid,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Erbjudandet finns inte")
    return dict(r)


def _offer_full(c, oid):
    o = _offer(c, oid)
    o["recipients"] = [dict(r) for r in c.execute("SELECT id, customer_number, name, email, sent_at, send_error, opened_at FROM s_recipients "
                                                  "WHERE offer_id=? ORDER BY name COLLATE NOCASE", (oid,))]
    o["orders"] = [dict(r) for r in c.execute("SELECT * FROM s_orders WHERE offer_id=? ORDER BY id DESC", (oid,))]
    o["sending"] = _sending.get(oid)
    import fortnox
    o["fortnox_write"] = fortnox.order_write_enabled()
    return o


def _offer_payload(d):
    name = str(d.get("name") or "").strip()[:200]
    if not name:
        raise srv.ApiError(400, "Ange produktens namn")
    qty = _num(d.get("qty_total"), "Antal")
    if qty <= 0:
        raise srv.ApiError(400, "Antalet måste vara större än 0")
    out = {"article_number": str(d.get("article_number") or "").strip()[:40], "name": name,
           "unit": str(d.get("unit") or "st").strip()[:20] or "st", "qty_total": qty,
           "best_before": str(d.get("best_before") or "")[:10], "valid_until": str(d.get("valid_until") or "")[:10],
           "price": _num(d.get("price"), "Pris", True), "show_price": 1 if d.get("show_price", True) else 0,
           "min_qty": max(0, _num(d.get("min_qty") or 1, "Minsta beställning")), "message": str(d.get("message") or "")[:3000]}
    for k in ("best_before", "valid_until"):
        if out[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", out[k]):
            raise srv.ApiError(400, "Ogiltigt datum")
    if out["price"] is not None and out["price"] < 0:
        raise srv.ApiError(400, "Priset kan inte vara negativt")
    return out


# ---------------------------------------------------------------------------- API: admin
def list_offers(h, u):
    with srv.db_lock:
        rows = srv.db().execute(
            "SELECT o.*, (SELECT COUNT(*) FROM s_recipients r WHERE r.offer_id=o.id AND r.sent_at IS NOT NULL) AS sent, "
            "(SELECT COUNT(*) FROM s_recipients r WHERE r.offer_id=o.id AND r.opened_at IS NOT NULL) AS opened, "
            "(SELECT COUNT(*) FROM s_orders s WHERE s.offer_id=o.id AND s.status<>'avböjd') AS orders, "
            "(SELECT COUNT(*) FROM s_orders s WHERE s.offer_id=o.id AND s.status='ny') AS new_orders "
            "FROM s_offers o ORDER BY o.status='closed', o.id DESC").fetchall()
    h.send_json({"offers": [dict(r) for r in rows], "smtp": smtp_ready(), "public": bool(_get("public_url"))})


def get_offer(h, u, oid):
    with srv.db_lock:
        h.send_json(_offer_full(srv.db(), oid))


def create_offer(h, u):
    p = _offer_payload(h.body())
    with srv.db_lock:
        c = srv.db()
        oid = c.execute("INSERT INTO s_offers(article_number,name,unit,qty_total,qty_left,best_before,price,show_price,min_qty,valid_until,message,created_at,created_by) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (p["article_number"], p["name"], p["unit"], p["qty_total"], p["qty_total"], p["best_before"], p["price"], p["show_price"],
                         p["min_qty"], p["valid_until"], p["message"], srv.now(), u["id"])).lastrowid
        c.commit()
        h.send_json(_offer_full(c, oid), 201)


def update_offer(h, u, oid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        o = _offer(c, oid)
        if "status" in d:
            c.execute("UPDATE s_offers SET status=? WHERE id=?", ("closed" if d["status"] == "closed" else "open", oid))
        if "name" in d:
            p = _offer_payload(d)
            sold = o["qty_total"] - o["qty_left"]
            if p["qty_total"] < sold:
                raise srv.ApiError(400, f"Det är redan beställt {_fmt(sold)} {o['unit']}")
            p["qty_left"] = p["qty_total"] - sold
            c.execute(f"UPDATE s_offers SET {', '.join(k + '=?' for k in p)} WHERE id=?", (*p.values(), oid))
        c.commit()
        h.send_json(_offer_full(c, oid))


def delete_offer(h, u, oid):
    with srv.db_lock:
        c = srv.db()
        if c.execute("SELECT 1 FROM s_orders WHERE offer_id=?", (oid,)).fetchone():
            raise srv.ApiError(400, "Erbjudandet har beställningar – avsluta det i stället")
        c.execute("DELETE FROM s_recipients WHERE offer_id=?", (oid,))
        c.execute("DELETE FROM s_offers WHERE id=?", (oid,))
        c.commit()
    h.send_json({"ok": True})


def customers(h, u):
    """Fortnox-kunder med e-post, med när de senast köpte artikeln (om ?article=)."""
    art = (h.query.get("article") or "").strip()
    with srv.db_lock:
        c = srv.db()
        try:
            rows = c.execute("SELECT customer_number, name, email, city, active FROM fx_customers ORDER BY name COLLATE NOCASE").fetchall()
        except Exception:
            rows = []
        opted = {r[0] for r in c.execute("SELECT email FROM s_optout")}
        bought = {}
        if art:
            try:
                for r in c.execute("SELECT o.customer_number, MAX(COALESCE(NULLIF(o.delivery_date,''), o.order_date)) AS last, SUM(COALESCE(r.delivered, r.ordered, 0)) AS qty "
                                   "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE r.article_number=? AND o.cancelled=0 GROUP BY o.customer_number", (art,)):
                    bought[r["customer_number"]] = {"last": r["last"], "qty": r["qty"]}
            except Exception:
                pass
    import insikter
    rules = insikter.get_rules()
    out = []
    for r in rows:
        emails = [x.strip() for x in re.split(r"[;,\s]+", r["email"] or "") if EMAIL_RE.match(x.strip())]
        out.append({"customer_number": r["customer_number"], "name": r["name"], "email": emails[0] if emails else "",
                    "city": r["city"], "active": bool(r["active"]), "bought": bought.get(r["customer_number"]),
                    "optout": bool(emails and emails[0].lower() in opted),
                    "blocked": bool(art) and not insikter.allowed(rules, r["customer_number"], r["name"], art)})
    h.send_json(out)


def preview(h, u, oid):
    with srv.db_lock:
        o = _offer(srv.db(), oid)
    s, t, b = offer_mail(o, {"name": "Exempelkund AB", "customer_number": "1001", "token": "FORHANDSVISNING"})
    h.send_json({"subject": s, "html": b, "text": t})


def send_offer(h, u, oid):
    """Body: {"customers": ["1001", ...], "emails": ["a@b.se", ...]} – skickar till var och en (ingen ser de andra)."""
    d = h.body()
    if not smtp_ready():
        raise srv.ApiError(400, "Fyll i e-postinställningarna först (Sälj → E-postinställningar)")
    with srv.db_lock:
        c = srv.db()
        o = _offer(c, oid)
        if o["status"] != "open" or o["qty_left"] <= 0:
            raise srv.ApiError(400, "Erbjudandet är avslutat eller slutsålt")
        targets = []
        import insikter
        rules = insikter.get_rules()
        for nr in d.get("customers") or []:
            r = c.execute("SELECT customer_number, name, email FROM fx_customers WHERE customer_number=?", (str(nr),)).fetchone()
            if r and o["article_number"] and not insikter.allowed(rules, r["customer_number"], r["name"], o["article_number"]):
                continue  # kunden får inte köpa artikeln enligt sortimentsreglerna
            if r:
                em = next((x.strip() for x in re.split(r"[;,\s]+", r["email"] or "") if EMAIL_RE.match(x.strip())), "")
                if em:
                    targets.append((r["customer_number"], r["name"], em))
        for em in d.get("emails") or []:
            em = str(em).strip()
            if EMAIL_RE.match(em):
                targets.append(("", "", em))
        opted = {r[0] for r in c.execute("SELECT email FROM s_optout")}
        skipped = [t for t in targets if t[2].lower() in opted]
        targets = [t for t in targets if t[2].lower() not in opted]
        if not targets:
            raise srv.ApiError(400, "Inga mottagare med giltig e-postadress" + (" (de valda har avregistrerat sig)" if skipped else ""))
        if len(targets) > 300:
            raise srv.ApiError(400, "För många mottagare på en gång (max 300)")
        recs = []
        for nr, name, em in targets:
            ex = c.execute("SELECT * FROM s_recipients WHERE offer_id=? AND lower(email)=lower(?) AND customer_number=?", (oid, em, nr)).fetchone()
            if ex:
                recs.append(dict(ex))
            else:
                rid = c.execute("INSERT INTO s_recipients(offer_id,customer_number,name,email,token) VALUES(?,?,?,?,?)",
                                (oid, nr, name, em, secrets.token_urlsafe(16))).lastrowid
                recs.append(dict(c.execute("SELECT * FROM s_recipients WHERE id=?", (rid,)).fetchone()))
        c.commit()
    # Skickas i bakgrunden: Microsoft 365 tillåter högst 30 mejl per minut via SMTP, så ett mejl var 2,1 sekund.
    threading.Thread(target=_send_batch, args=(oid, [r["id"] for r in recs]), daemon=True).start()
    with srv.db_lock:
        out = _offer_full(srv.db(), oid)
    out["result"] = {"queued": len(recs), "skipped": len(skipped), "minutes": round(len(recs) * 2.1 / 60, 1)}
    h.send_json(out)


_sending = {}


def _send_batch(oid, rec_ids):
    _sending[oid] = {"total": len(rec_ids), "done": 0}
    conn = None
    try:
        conn = _smtp_connect(_get("smtp_host"), int(_get("smtp_port", "587") or 587), _get("smtp_security", "starttls"), _get("smtp_user"), _get("smtp_password"))
    except (smtplib.SMTPException, OSError, ssl.SSLError) as e:
        err = f"Kunde inte ansluta till e-postservern: {e.__class__.__name__}: {str(e)[:200]}"
        with srv.db_lock:
            for rid in rec_ids:
                srv.db().execute("UPDATE s_recipients SET send_error=? WHERE id=?", (err, rid))
            srv.db().commit()
        _sending.pop(oid, None)
        return
    try:
        for i, rid in enumerate(rec_ids):
            with srv.db_lock:
                c = srv.db()
                o = _offer(c, oid)
                r = dict(c.execute("SELECT * FROM s_recipients WHERE id=?", (rid,)).fetchone())
            s, t, b = offer_mail(o, r)
            err = send_mail([(r["name"], r["email"])], s, t, b, conn=conn, headers=_unsub(r)[1])
            if err and i and "SMTPServerDisconnected" in err:  # återanslut en gång om servern stängt
                try:
                    conn = _smtp_connect(_get("smtp_host"), int(_get("smtp_port", "587") or 587), _get("smtp_security", "starttls"), _get("smtp_user"), _get("smtp_password"))
                    err = send_mail([(r["name"], r["email"])], s, t, b, conn=conn, headers=_unsub(r)[1])
                except Exception:
                    pass
            with srv.db_lock:
                if err:
                    srv.db().execute("UPDATE s_recipients SET send_error=? WHERE id=?", (err[:300], rid))
                else:
                    srv.db().execute("UPDATE s_recipients SET sent_at=?, send_error='' WHERE id=?", (srv.now(), rid))
                srv.db().commit()
            _sending[oid]["done"] = i + 1
            if i < len(rec_ids) - 1:
                time.sleep(float(_get("send_gap", "2.1") or 2.1))
    finally:
        try:
            conn.quit()
        except Exception:
            pass
        _sending.pop(oid, None)


def update_order(h, u, sid):
    d = h.body()
    st = d.get("status")
    if st not in ("ny", "hanterad", "avböjd"):
        raise srv.ApiError(400, "Okänd status")
    with srv.db_lock:
        c = srv.db()
        o = c.execute("SELECT * FROM s_orders WHERE id=?", (sid,)).fetchone()
        if not o:
            raise srv.ApiError(404, "Beställningen finns inte")
        if o["status"] == "fortnox" and st != "hanterad":
            raise srv.ApiError(400, "Ordern är redan skapad i Fortnox")
        # avböjd: antalet går tillbaka till erbjudandet; tillbaka från avböjd: dras igen
        if st == "avböjd" and o["status"] != "avböjd":
            c.execute("UPDATE s_offers SET qty_left=qty_left+? WHERE id=?", (o["qty"], o["offer_id"]))
        elif o["status"] == "avböjd" and st != "avböjd":
            left = c.execute("SELECT qty_left FROM s_offers WHERE id=?", (o["offer_id"],)).fetchone()[0]
            if left < o["qty"]:
                raise srv.ApiError(400, "Det finns inte tillräckligt kvar i erbjudandet")
            c.execute("UPDATE s_offers SET qty_left=qty_left-? WHERE id=?", (o["qty"], o["offer_id"]))
        c.execute("UPDATE s_orders SET status=?, handled_by=?, handled_at=? WHERE id=?", (st, u["id"], srv.now(), sid))
        c.commit()
        h.send_json(_offer_full(c, o["offer_id"]))


def to_fortnox(h, u, sid):
    with srv.db_lock:
        oid = srv.db().execute("SELECT offer_id FROM s_orders WHERE id=?", (sid,)).fetchone()
    if not oid:
        raise srv.ApiError(404, "Beställningen finns inte")
    import fortnox
    if not fortnox.order_write_enabled():
        raise srv.ApiError(403, fortnox.WRITE_OFF_MSG)
    err = _create_fortnox_order(sid)
    if err:
        raise srv.ApiError(502, err)
    with srv.db_lock:
        h.send_json(_offer_full(srv.db(), oid[0]))


def _create_fortnox_order(sid):
    import fortnox
    with srv.db_lock:
        c = srv.db()
        o = dict(c.execute("SELECT * FROM s_orders WHERE id=?", (sid,)).fetchone())
        of = _offer(c, o["offer_id"])
    if o["status"] == "fortnox":
        return None
    if not o["customer_number"]:
        return "Beställningen saknar kundnummer i Fortnox – lägg in ordern för hand"
    if not of["article_number"]:
        return "Erbjudandet saknar artikelnummer"
    row = {"ArticleNumber": of["article_number"], "OrderedQuantity": o["qty"], "DeliveredQuantity": o["qty"]}
    if of["price"] is not None:
        row["Price"] = of["price"]
    order = {"CustomerNumber": o["customer_number"], "OrderRows": [row],
             "Remarks": (f"Överskottserbjudande #{of['id']}" + (f", bäst före {of['best_before']}" if of["best_before"] else "")
                         + (f". {o['comment']}" if o["comment"] else ""))[:1000]}
    if o["reference"]:
        order["YourReference"] = o["reference"][:50]
    if o["delivery_date"]:
        order["DeliveryDate"] = o["delivery_date"]
    try:
        d = fortnox.api_post("/orders", {"Order": order})
        doc = str((d.get("Order") or {}).get("DocumentNumber") or "")
        with srv.db_lock:
            srv.db().execute("UPDATE s_orders SET status='fortnox', fortnox_doc=?, fortnox_error='', handled_at=? WHERE id=?", (doc, srv.now(), sid))
            srv.db().commit()
        return None
    except Exception as e:
        msg = str(e)[:300]
        with srv.db_lock:
            srv.db().execute("UPDATE s_orders SET fortnox_error=? WHERE id=?", (msg, sid))
            srv.db().commit()
        return msg


def settings_get(h, u):
    h.send_json({k: _get(k, dflt) for k, dflt in (("smtp_host", ""), ("smtp_port", "587"), ("smtp_security", "starttls"), ("smtp_user", ""),
                                                  ("from_email", ""), ("from_name", "Petterssons Charkuteri"), ("reply_to", ""),
                                                  ("notify_email", ""), ("public_url", ""), ("auto_fortnox", ""))}
                | {"has_password": bool(_get("smtp_password")), "fortnox_write": __import__("fortnox").order_write_enabled()})


def settings_put(h, u):
    d = h.body()
    kv = {}
    for k, n in (("smtp_host", 200), ("smtp_user", 200), ("from_name", 100)):
        if k in d:
            kv[k] = str(d.get(k) or "").strip()[:n]
    for k in ("from_email", "reply_to", "notify_email"):
        if k in d:
            v = str(d.get(k) or "").strip()
            if v and not all(EMAIL_RE.match(x.strip()) for x in v.split(",")):
                raise srv.ApiError(400, f"Ogiltig e-postadress: {v}")
            kv[k] = v[:300]
    if "smtp_port" in d:
        p = int(_num(d.get("smtp_port") or 587, "Port"))
        if not 1 <= p <= 65535:
            raise srv.ApiError(400, "Ogiltig port")
        kv["smtp_port"] = p
    if "smtp_security" in d:
        kv["smtp_security"] = d["smtp_security"] if d["smtp_security"] in ("starttls", "ssl", "none") else "starttls"
    if d.get("smtp_password"):
        kv["smtp_password"] = str(d["smtp_password"])[:300]
    if d.get("clear_password"):
        kv["smtp_password"] = ""
    if "public_url" in d:
        v = str(d.get("public_url") or "").strip().rstrip("/")
        if v and not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d+)?(/[A-Za-z0-9._\-/]*)?", v):
            raise srv.ApiError(400, "Ogiltig adress – t.ex. https://bestall.petterssonscharkuteri.se")
        kv["public_url"] = v
    if "auto_fortnox" in d:
        kv["auto_fortnox"] = "1" if d.get("auto_fortnox") else ""
    if kv:
        _set(**kv)
    return settings_get(h, u)


def test_mail(h, u):
    to = str(h.body().get("to") or "").strip()
    if not EMAIL_RE.match(to):
        raise srv.ApiError(400, "Ange en giltig e-postadress")
    err = send_mail([("", to)], "Testmejl från Portalen", "Det här är ett testmejl. E-postinställningarna fungerar.",
                    "<p>Det här är ett testmejl. <b>E-postinställningarna fungerar.</b></p>")
    if err:
        raise srv.ApiError(502, err)
    h.send_json({"ok": True})


# ---------------------------------------------------------------------------- API: kundens beställningssida (ingen inloggning)
def _rec_by_token(c, token):
    r = c.execute("SELECT * FROM s_recipients WHERE token=?", (str(token),)).fetchone()
    if not r:
        raise srv.ApiError(404, "Länken är ogiltig")
    return dict(r)


def _public_offer(o, rec):
    closed = o["status"] != "open" or o["qty_left"] <= 0 or (o["valid_until"] and o["valid_until"] < time.strftime("%Y-%m-%d"))
    return {"name": o["name"], "article_number": o["article_number"], "unit": o["unit"], "qty_left": o["qty_left"],
            "best_before": o["best_before"], "valid_until": o["valid_until"], "min_qty": o["min_qty"],
            "price": o["price"] if o["show_price"] else None, "message": o["message"], "closed": bool(closed),
            "customer": rec["name"], "company": _get("from_name") or "Petterssons Charkuteri"}


def public_get(h, u, token):
    with srv.db_lock:
        c = srv.db()
        rec = _rec_by_token(c, token)
        if not rec["opened_at"]:
            c.execute("UPDATE s_recipients SET opened_at=? WHERE id=?", (srv.now(), rec["id"]))
            c.commit()
        o = _offer(c, rec["offer_id"])
        mine = [dict(r) for r in c.execute("SELECT qty, created_at, status FROM s_orders WHERE recipient_id=? AND status<>'avböjd' ORDER BY id", (rec["id"],))]
    h.send_json({**_public_offer(o, rec), "my_orders": mine})


def public_order(h, u, token):
    ip = srv.sakerhet.client_ip(h)
    now = time.time()
    hits = [t for t in _rate.get(ip, []) if now - t < 600]
    if len(hits) >= 20:
        raise srv.ApiError(429, "För många försök – vänta en stund")
    _rate[ip] = hits + [now]
    if len(_rate) > 2000:   # rensa gamla adresser så räknaren inte växer utan gräns (granskningen F11)
        for k in [k for k, v in list(_rate.items()) if not v or now - v[-1] > 600]:
            _rate.pop(k, None)
    d = h.body()
    qty = _num(d.get("qty"), "Antal")
    ref = str(d.get("reference") or "").strip()[:50]
    comment = str(d.get("comment") or "").strip()[:500]
    dd = str(d.get("delivery_date") or "")[:10]
    if dd and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dd):
        raise srv.ApiError(400, "Ogiltigt leveransdatum")
    with srv.db_lock:
        c = srv.db()
        rec = _rec_by_token(c, token)
        o = _offer(c, rec["offer_id"])
        po = _public_offer(o, rec)
        if po["closed"]:
            raise srv.ApiError(400, "Erbjudandet är tyvärr slut eller avslutat")
        if qty <= 0 or qty < (o["min_qty"] or 0):
            raise srv.ApiError(400, f"Minsta beställning är {_fmt(o['min_qty'])} {o['unit']}")
        if qty > o["qty_left"] + 1e-9:
            raise srv.ApiError(400, f"Det finns bara {_fmt(o['qty_left'])} {o['unit']} kvar")
        c.execute("UPDATE s_offers SET qty_left=qty_left-? WHERE id=?", (qty, o["id"]))
        sid = c.execute("INSERT INTO s_orders(offer_id,recipient_id,customer_number,customer_name,email,qty,reference,comment,delivery_date,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)", (o["id"], rec["id"], rec["customer_number"], rec["name"], rec["email"], qty, ref, comment, dd, srv.now())).lastrowid
        c.commit()
        o = _offer(c, o["id"])
    threading.Thread(target=_after_order, args=(sid,), daemon=True).start()
    h.send_json({"ok": True, "qty": qty, "unit": o["unit"], "name": o["name"]})


def _after_order(sid):
    """Mejl till admin och bekräftelse till kunden; Fortnox-order om automatiskt är påslaget."""
    with srv.db_lock:
        c = srv.db()
        s = dict(c.execute("SELECT * FROM s_orders WHERE id=?", (sid,)).fetchone())
        o = _offer(c, s["offer_id"])
    fx = ""
    import fortnox
    if _get("auto_fortnox") == "1" and fortnox.order_write_enabled():
        err = _create_fortnox_order(sid)
        with srv.db_lock:
            doc = srv.db().execute("SELECT fortnox_doc FROM s_orders WHERE id=?", (sid,)).fetchone()[0]
        fx = f"\nFortnox: {'order ' + doc + ' skapad' if not err else 'kunde inte skapa ordern – ' + err}"
    lines = [f"Kund: {s['customer_name'] or s['email']}" + (f" (kundnr {s['customer_number']})" if s["customer_number"] else ""),
             f"E-post: {s['email']}", f"Artikel: {o['name']} ({o['article_number']})", f"Antal: {_fmt(s['qty'])} {o['unit']}",
             f"Bäst före: {o['best_before']}", f"Önskad leveransdag: {s['delivery_date'] or '–'}", f"Referens: {s['reference'] or '–'}",
             f"Kommentar: {s['comment'] or '–'}", f"Kvar i erbjudandet: {_fmt(o['qty_left'])} {o['unit']}"]
    notify = _get("notify_email") or _get("reply_to") or _get("from_email")
    if notify:
        send_mail([("", x.strip()) for x in notify.split(",")], f"Ny beställning: {_fmt(s['qty'])} {o['unit']} {o['name']} – {s['customer_name'] or s['email']}",
                  "\n".join(lines) + fx + "\n\nHantera i Portalen under Sälj → Erbjudanden.", reply_to=s["email"])
    send_mail([(s["customer_name"], s["email"])], f"Orderbekräftelse: {o['name']}",
              f"Hej!\n\nTack för er beställning. Vi har tagit emot:\n\n{_fmt(s['qty'])} {o['unit']} {o['name']} (art.nr {o['article_number']})"
              f"{', bäst före ' + o['best_before'] if o['best_before'] else ''}\n"
              f"{'Önskad leveransdag: ' + s['delivery_date'] + chr(10) if s['delivery_date'] else ''}"
              f"\nVi återkommer om leveransen.\n\nMed vänliga hälsningar\n{_get('from_name') or 'Petterssons Charkuteri'}\n")


def public_unsubscribe(h, u, token):
    """Kunden avregistrerar sig (från sidan eller med e-postprogrammets avregistrera-knapp)."""
    with srv.db_lock:
        c = srv.db()
        rec = _rec_by_token(c, token)
        c.execute("INSERT INTO s_optout(email,customer_number,at,source) VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",
                  (rec["email"].lower(), rec["customer_number"], srv.now(), "kund"))
        c.commit()
    h.send_json({"ok": True})


def set_optout(h, u):
    """Admin: {"email": "...", "on": true/false} – t.ex. när någon svarat "avregistrera" på mejlet."""
    d = h.body()
    em = str(d.get("email") or "").strip().lower()
    if not EMAIL_RE.match(em):
        raise srv.ApiError(400, "Ogiltig e-postadress")
    with srv.db_lock:
        c = srv.db()
        if d.get("on"):
            c.execute("INSERT INTO s_optout(email,customer_number,at,source) VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",
                      (em, str(d.get("customer_number") or ""), srv.now(), "admin"))
        else:
            c.execute("DELETE FROM s_optout WHERE email=?", (em,))
        c.commit()
    h.send_json({"ok": True})


def public_guard(h, path):
    """Om appen nås via den publika adressen visas bara beställningssidan – inget annat i appen."""
    pub = _get("public_url")
    if not pub:
        return
    host = urllib.parse.urlparse(pub).hostname or ""
    req_host = (h.headers.get("Host") or "").split(":")[0].lower()
    if host and req_host == host.lower():
        if not (path in ("/bestall.html", "/favicon.ico") or path.startswith("/brand/") or path.startswith("/api/bestall/")):
            raise srv.ApiError(404, "Hittades inte")


ADMIN = "manage_users"
SALE = "sale"
ROUTES = [
    ("GET", r"/api/salj/offers", list_offers, SALE),
    ("POST", r"/api/salj/offers", create_offer, SALE),
    ("GET", r"/api/salj/offers/(\d+)", get_offer, SALE),
    ("PUT", r"/api/salj/offers/(\d+)", update_offer, SALE),
    ("DELETE", r"/api/salj/offers/(\d+)", delete_offer, SALE),
    ("GET", r"/api/salj/offers/(\d+)/preview", preview, SALE),
    ("POST", r"/api/salj/offers/(\d+)/send", send_offer, SALE),
    ("GET", r"/api/salj/customers", customers, SALE),
    ("PUT", r"/api/salj/orders/(\d+)", update_order, SALE),
    ("POST", r"/api/salj/orders/(\d+)/fortnox", to_fortnox, SALE),
    ("GET", r"/api/salj/settings", settings_get, ADMIN),
    ("PUT", r"/api/salj/settings", settings_put, ADMIN),
    ("POST", r"/api/salj/test-mail", test_mail, ADMIN),
    ("GET", r"/api/bestall/([A-Za-z0-9_\-]{10,60})", public_get, None),
    ("POST", r"/api/bestall/([A-Za-z0-9_\-]{10,60})", public_order, None),
    ("POST", r"/api/bestall/([A-Za-z0-9_\-]{10,60})/avregistrera", public_unsubscribe, None),
    ("PUT", r"/api/salj/optout", set_optout, SALE),
]
