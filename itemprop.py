"""Ändringsförslag på artiklar – personalen föreslår, den som har behörigheten "Godkänna ändringsförslag" godkänner.

Den som inventerar eller tar ut/lägger in får föreslå nytt namn, artikelnummer, leverantör eller plats på en artikel.
Ingenting ändras förrän någon med behörigheten "Godkänna ändringsförslag" (item_approve) har godkänt – "Administrera lagret"
och Admin har den automatiskt. Den som bara har item_approve ser inga priser. Vid godkännande ändras artikeln och
ändringen loggas på artikeln (vem som föreslog, vem som godkände, gammalt → nytt). Avslag sparas med anledning.
Förslag raderas aldrig – de får status väntar / godkänd / avslagen / ångrad.

(Förslag om att ta bort en artikel finns sedan tidigare: items.remove_by, /api/items/<id>/remove-request.)
"""
import json

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS item_proposals (
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  user_id INTEGER REFERENCES users(id),
  ts TEXT NOT NULL,
  changes TEXT NOT NULL,          -- {"name": {"old": "...", "new": "..."}, "location": {..., "place_id": 3}}
  comment TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected | withdrawn
  decided_by INTEGER REFERENCES users(id),
  decided_at TEXT,
  decide_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_itemprop_status ON item_proposals(status);
CREATE INDEX IF NOT EXISTS idx_itemprop_item ON item_proposals(item_id);
"""
FIELDS = {"name": ("Namn", 200), "article_no": ("Art.nr", 100), "supplier": ("Leverantör", 200), "location": ("Plats", 100)}
PROPOSE_PERMS = ("stock_move", "count_day", "count_always", "item_create_day", "item_create_always", "manage_stock", "item_approve")
STATUS_SV = {"pending": "Väntar", "approved": "Godkänd", "rejected": "Avslagen", "withdrawn": "Ångrad"}
_cache = {"by": None}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _name(c, uid):
    r = c.execute("SELECT COALESCE(NULLIF(display_name,''), username) FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    return r[0] if r else None


def _row(c, r):
    return {"id": r["id"], "item_id": r["item_id"], "by": _name(c, r["user_id"]), "by_id": r["user_id"], "at": r["ts"],
            "changes": json.loads(r["changes"]), "comment": r["comment"], "status": r["status"], "status_sv": STATUS_SV.get(r["status"], r["status"]),
            "decided_by": _name(c, r["decided_by"]), "decided_at": r["decided_at"], "decide_note": r["decide_note"]}


def pending_map(c=None):
    """item_id -> väntande förslag. Cachas tills något förslag ändras (artikellistan frågar för varje artikel)."""
    if _cache["by"] is None:
        with srv.db_lock:
            c = c or srv.db()
            out = {}
            for r in c.execute("SELECT p.* FROM item_proposals p JOIN items i ON i.id=p.item_id WHERE p.status='pending' AND i.active=1 ORDER BY p.id").fetchall():
                out.setdefault(r["item_id"], []).append(_row(c, r))
            _cache["by"] = out
    return _cache["by"]


def pending_count():
    return sum(len(v) for v in pending_map().values())


def _changed(c):
    _cache["by"] = None
    try:
        import notify
        n = c.execute("SELECT COUNT(*) FROM item_proposals p JOIN items i ON i.id=p.item_id WHERE p.status='pending' AND i.active=1").fetchone()[0]
        if n:
            notify.notify("stock", f"{n} ändringsförslag på artiklar väntar på godkännande", "Personalen har föreslagit nytt namn, art.nr, leverantör eller plats.",
                          "normal", "item_approve", link="/#forslag", dedup_key="itemprop:pending", c=c)
        else:
            notify.resolve("itemprop:pending", c=c)
    except Exception as e:  # notiser får aldrig stoppa ett förslag
        print("Ändringsförslag: notis kunde inte uppdateras:", e)


def _item(c, iid):
    r = c.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
    if not r or not r["active"]:
        raise srv.ApiError(404, "Artikeln finns inte")
    return r


def _fmt(changes):
    return "; ".join(f"{FIELDS[k][0]}: {v.get('old') or '–'} → {v.get('new') or '–'}" for k, v in changes.items() if k in FIELDS)


# ------------------------------------------------------------------ API
def propose(h, u, iid):
    """Body: {"name": "...", "article_no": "...", "supplier": "...", "location": "...", "place_id": 3, "comment": "..."} – bara det som ska ändras."""
    d = h.body()
    comment = srv.txt(d, "comment", 300)
    with srv.db_lock:
        c = srv.db()
        it = _item(c, iid)
        places = c.execute("SELECT id, location FROM item_places WHERE item_id=? ORDER BY sort, id", (iid,)).fetchall()
        ch = {}
        for k, (label, mx) in FIELDS.items():
            if k not in d or d.get(k) is None:
                continue
            new = srv.txt(d, k, mx)
            old = it[k] or ""
            if k == "location" and places:
                pid = int(d.get("place_id") or 0)
                pl = next((p for p in places if p["id"] == pid), None) or (places[0] if len(places) == 1 else None)
                if not pl:
                    raise srv.ApiError(400, "Artikeln har flera lagerplatser – välj vilken plats förslaget gäller")
                old = pl["location"] or ""
                if new != old:
                    ch[k] = {"old": old, "new": new, "place_id": pl["id"]}
                continue
            if k == "name" and not new:
                raise srv.ApiError(400, "Namnet kan inte vara tomt")
            if new != old:
                ch[k] = {"old": old, "new": new}
        if not ch:
            raise srv.ApiError(400, "Ändra minst en uppgift (namn, art.nr, leverantör eller plats)")
        mine = c.execute("SELECT id FROM item_proposals WHERE item_id=? AND user_id=? AND status='pending'", (iid, u["id"])).fetchone()
        if mine:  # samma person skickar igen = ersätter sitt eget väntande förslag
            c.execute("UPDATE item_proposals SET changes=?, comment=?, ts=? WHERE id=?", (json.dumps(ch, ensure_ascii=False), comment, srv.now(), mine["id"]))
            pid = mine["id"]
        else:
            pid = c.execute("INSERT INTO item_proposals(item_id,user_id,ts,changes,comment) VALUES(?,?,?,?,?)",
                            (iid, u["id"], srv.now(), json.dumps(ch, ensure_ascii=False), comment)).lastrowid
        _changed(c)
        c.commit()
        r = _row(c, c.execute("SELECT * FROM item_proposals WHERE id=?", (pid,)).fetchone())
    h.send_json(r)


def withdraw(h, u, pid):
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM item_proposals WHERE id=?", (pid,)).fetchone()
        if not r or r["status"] != "pending":
            raise srv.ApiError(404, "Förslaget finns inte eller är redan avgjort")
        if r["user_id"] != u["id"]:
            raise srv.ApiError(403, "Bara den som skickade förslaget kan ångra det")
        c.execute("UPDATE item_proposals SET status='withdrawn', decided_by=?, decided_at=? WHERE id=?", (u["id"], srv.now(), pid))
        _changed(c)
        c.commit()
    h.send_json({"ok": True})


def decide(h, u, pid):
    """Body: {"approve": true, "fields": ["name", ...] (valfritt – annars alla), "note": "..."}. Kräver item_approve."""
    d = h.body()
    note = srv.txt(d, "note", 300)
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM item_proposals WHERE id=?", (pid,)).fetchone()
        if not r or r["status"] != "pending":
            raise srv.ApiError(409, "Förslaget är redan avgjort")
        ch = json.loads(r["changes"])
        if r["user_id"] == u["id"] and not srv.can(u, "manage_stock"):
            raise srv.ApiError(403, "Du kan inte besluta om ditt eget förslag – någon annan med behörigheten måste godkänna")
        if not d.get("approve"):
            c.execute("UPDATE item_proposals SET status='rejected', decided_by=?, decided_at=?, decide_note=? WHERE id=?", (u["id"], srv.now(), note, pid))
            _changed(c)
            c.commit()
            return h.send_json({"ok": True, "status": "rejected"})
        it = _item(c, r["item_id"])
        want = d.get("fields")
        use = {k: v for k, v in ch.items() if k in FIELDS and (not isinstance(want, list) or k in want)}
        if not use:
            raise srv.ApiError(400, "Välj minst en uppgift att godkänna, eller avslå förslaget")
        try:
            done = {}
            for k, v in use.items():
                new = str(v.get("new") or "")[:FIELDS[k][1]]
                if k == "name" and not new:
                    raise srv.ApiError(400, "Namnet kan inte vara tomt")
                if k == "location" and c.execute("SELECT 1 FROM item_places WHERE item_id=?", (it["id"],)).fetchone():
                    pl = c.execute("SELECT id, location FROM item_places WHERE id=? AND item_id=?", (v.get("place_id") or 0, it["id"])).fetchone()
                    if not pl:
                        raise srv.ApiError(409, "Lagerplatsen som förslaget gäller finns inte längre – avslå förslaget och ändra under Lagerplatser")
                    done[k] = {"old": pl["location"] or "", "new": new}
                    c.execute("UPDATE item_places SET location=? WHERE id=?", (new, pl["id"]))
                    srv.sync_places(c, it["id"])
                else:
                    done[k] = {"old": it[k] or "", "new": new}  # gammalt värde = det som faktiskt stod nu
                    c.execute(f"UPDATE items SET {k}=? WHERE id=?", (new, it["id"]))
            c.execute("UPDATE items SET updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], it["id"]))
            txt = f"{_fmt(done)} (föreslaget av {_name(c, r['user_id']) or '?'})"
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (it["id"], u["id"], srv.now(), "ändrad", it["quantity"], it["quantity"], txt[:500]))
            c.execute("UPDATE item_proposals SET status='approved', decided_by=?, decided_at=?, decide_note=?, changes=? WHERE id=?",
                      (u["id"], srv.now(), note, json.dumps({**ch, **{k: {**ch[k], **done[k], "applied": True} for k in done}}, ensure_ascii=False), pid))
            _changed(c)
            c.commit()
        except Exception:
            c.rollback()
            _cache["by"] = None
            raise
    h.send_json({"ok": True, "status": "approved", "applied": sorted(done)})


def listing(h, u):
    """Admin: alla väntande + de 50 senast avgjorda. Övriga: sina egna förslag."""
    admin = srv.can(u, "item_approve")
    with srv.db_lock:
        c = srv.db()
        sql = ("SELECT p.*, i.name AS item_name, i.active AS item_active FROM item_proposals p JOIN items i ON i.id=p.item_id "
               + ("" if admin else "WHERE p.user_id=? ") + "ORDER BY (p.status='pending') DESC, p.id DESC LIMIT 250")
        out = {"pending": [], "decided": [], "admin": admin}
        for r in c.execute(sql, () if admin else (u["id"],)).fetchall():
            x = _row(c, r)
            x["item_name"] = r["item_name"]
            x["mine"] = r["user_id"] == u["id"]
            if r["status"] == "pending" and r["item_active"]:
                out["pending"].append(x)
            elif len(out["decided"]) < 50:
                out["decided"].append(x)
    h.send_json(out)


ROUTES = [
    ("GET", r"/api/artikelforslag", listing, PROPOSE_PERMS),
    ("POST", r"/api/items/(\d+)/forslag", propose, PROPOSE_PERMS),
    ("DELETE", r"/api/artikelforslag/(\d+)", withdraw, PROPOSE_PERMS),
    ("POST", r"/api/artikelforslag/(\d+)/beslut", decide, "item_approve"),
]
