"""Min arbetsyta (/admin/my-workspace) – Mattias digitala utvecklingskontor.

Återanvänder utvecklingscentrets register (features.json), projektstatusen (project-status.json) och återkopplingen
(dev_feedback). Nytt här:
- beslutskö: frågorna skrivs av Claude i devtools/decisions.json, svaren sparas i databasen (dev_decision_answers)
- testlista: funktioner med status "ready" och ett "test"-block i features.json
- beställningar: önskemål, fel, förändringar och nya testomgångar i prioriterad ordning (dev_requests), med AI-förslag
- Sedan sist: aktivitetsloggen devtools/activity.json sedan senaste genomgång (dev_visits)
- utvecklingsstatus: verklig aktivitet. devtools/heartbeat.json skrivs av en Claude-session som arbetar i appens
  mapp; saknas färska livstecken visas "Inte aktiv" med tidpunkt för senaste aktivitet.
- inkorg till Claude: claude-inbox.md/.json skrivs i appens mapp vid varje ändring. En Claude-session med mappen
  ansluten läser dem – ingen nätverksexponering, inga nycklar och ingen terminal via webben.
Statusar som "Åtgärdad" sätts bara när Claude faktiskt har gjort ändringen (devtools/handled.json).
"""
import datetime
import json
import os

srv = None
STAGES = {"received": "Mottagen", "planned": "Planerad", "in_progress": "Under åtgärd", "fixed": "Åtgärdad",
          "retest": "Redo för nytt test", "approved": "Godkänd", "rejected": "Avböjd"}
RKINDS = {"feature": "Ny funktion", "change": "Förändring", "bug": "Fel", "retest": "Ny testomgång", "question": "Fråga till Claude"}
TEST_RESULTS = {"approved": "Godkänd", "bug": "Fungerar inte", "improve": "Behöver förbättras", "design": "Designändring önskas", "later": "Testa senare"}
DSTATUS = {"approved": "Godkänt", "rejected": "Avslaget", "chosen": "Alternativ valt", "comment": "Kommentar", "later": "Senare"}
DEV_STATES = {"working": "Arbetar", "testing": "Testar", "waiting": "Väntar på beslut", "paused": "Pausad",
              "limit": "Användningsgräns uppnådd", "inactive": "Inte aktiv"}
PRIO = {"critical": 0, "high": 1, "normal": 2, "low": 3}
MAX_IMG = 2_800_000  # data-URL, ca 2 MB bild

SCHEMA = """
CREATE TABLE IF NOT EXISTS dev_decision_answers (decision_id TEXT PRIMARY KEY, status TEXT NOT NULL, choice TEXT, comment TEXT, user_id INTEGER, at TEXT);
CREATE TABLE IF NOT EXISTS dev_requests (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, text TEXT, feature_id TEXT, image TEXT,
  priority TEXT NOT NULL DEFAULT 'normal', rank REAL NOT NULL, stage TEXT NOT NULL DEFAULT 'received',
  ai_spec TEXT, ai_at TEXT, user_id INTEGER, at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS dev_visits (user_id INTEGER PRIMARY KEY, seen_at TEXT, seen_pct INTEGER, start_page TEXT);
"""


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    import devcenter
    c.executescript(devcenter.SCHEMA)  # återkopplingstabellen måste finnas innan kolumner läggs till (ny databas)
    cols = {r[1] for r in c.execute("PRAGMA table_info(dev_feedback)")}
    for col, typ in (("image", "TEXT"), ("stage", "TEXT")):  # tillägg utan att röra befintliga rader
        if col not in cols:
            c.execute(f"ALTER TABLE dev_feedback ADD COLUMN {col} {typ}")
    c.commit()


def _read(rel, default=None):
    try:
        with open(os.path.join(srv.BASE, rel), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def _ts(s):
    try:
        return datetime.datetime.fromisoformat(str(s).replace("T", " ")[:19])
    except Exception:
        return None


def _n(s):
    """Jämförbar tidsstämpel oavsett om den skrivits med T eller mellanslag."""
    return str(s or "").replace("T", " ")


def _img(d):
    v = d.get("image") or None
    if v and (not isinstance(v, str) or not v.startswith("data:image/") or len(v) > MAX_IMG):
        raise srv.ApiError(400, "Bilden måste vara en skärmbild (png/jpg) under ca 2 MB")
    return v


# ------------------------------------------------------------------ utvecklingsstatus (bara verklig aktivitet)
def dev_status():
    hb = _read("devtools/heartbeat.json")
    act = _read("devtools/activity.json").get("entries", [])
    last_act = max([_n(e.get("at")) for e in act] + [""])
    at = _ts(hb.get("at"))
    now = datetime.datetime.now()
    if at and (now - at).total_seconds() < 20 * 60 and hb.get("state") in DEV_STATES:
        st, note = hb["state"], hb.get("note", "")
    elif hb.get("state") == "limit" and at and (now - at).total_seconds() < 12 * 3600:
        st, note = "limit", hb.get("note", "")
    elif hb.get("state") == "paused":
        st, note = "paused", hb.get("note", "")
    else:
        st, note = "inactive", "Ingen Claude-session arbetar i appens mapp just nu."
    last = max(_n(hb.get("at")), last_act)
    return {"state": st, "label": DEV_STATES[st], "note": note, "last_active": last[:16].replace("T", " "),
            "task": hb.get("task") if st in ("working", "testing") else None}


# ------------------------------------------------------------------ hjälp
def _handled():
    return _read("devtools/handled.json")


def _stage(kind, row):
    """Steg för en återkoppling/beställning: Claudes uppdatering (handled.json) gäller om den är nyare än raden."""
    h = _handled().get(kind, {}).get(str(row["id"]))
    if h and (_n(h.get("at")) >= _n(row.get("at"))):
        return h.get("stage", "received"), h.get("note", "")
    return row.get("stage") or "received", ""


def _decisions(c):
    qs = _read("devtools/decisions.json").get("decisions", [])
    ans = {r["decision_id"]: dict(r) for r in c.execute("SELECT a.*, u.username FROM dev_decision_answers a LEFT JOIN users u ON u.id=a.user_id")}
    out = []
    for q in qs:
        a = ans.get(q["id"])
        x = dict(q)
        if not isinstance(x.get("blocks"), list):  # tål en felskriven beslutsfil
            x["blocks"] = [x["blocks"]] if x.get("blocks") else []
        x["answer"] = a
        x["waiting"] = not q.get("closed") and (not a or a["status"] == "later")
        out.append(x)
    out.sort(key=lambda x: (not x["waiting"], PRIO.get(x.get("priority"), 2), x.get("created", "")))
    return out


def _tests(c, feats):
    fb = {}
    for r in c.execute("SELECT * FROM dev_feedback ORDER BY id DESC"):
        fb.setdefault(r["feature_id"], []).append(dict(r))
    out = []
    for f in feats:
        if f.get("status") != "ready" or not f.get("test"):
            continue
        since = f.get("test", {}).get("changed_at") or ""
        res = [x for x in fb.get(f["id"], []) if _n(x["at"]) >= _n(since) and x["kind"] in TEST_RESULTS]
        last = res[0] if res else None
        x = {k: f.get(k) for k in ("id", "name", "url", "description", "known_issues", "data", "category")}
        x.update(f["test"])
        x["result"] = {"kind": last["kind"], "label": TEST_RESULTS[last["kind"]], "comment": last["comment"], "at": last["at"]} if last else None
        x["waiting"] = not last or last["kind"] == "later"
        out.append(x)
    out.sort(key=lambda x: (not x["waiting"], PRIO.get(x.get("priority"), 2), x.get("minutes", 5)))
    return out


def _requests(c, full=False):
    rows = [dict(r) for r in c.execute("SELECT r.*, u.username FROM dev_requests r LEFT JOIN users u ON u.id=r.user_id ORDER BY r.rank, r.id")]
    for r in rows:
        r["stage"], r["stage_note"] = _stage("requests", r)
        r["stage_sv"], r["kind_sv"] = STAGES.get(r["stage"], r["stage"]), RKINDS.get(r["kind"], r["kind"])
        r["ai_spec"] = json.loads(r["ai_spec"]) if r.get("ai_spec") else None
        r["has_image"] = bool(r.get("image"))
        if not full:
            r.pop("image", None)
    return rows


def _feedback(c):
    rows = [dict(r) for r in c.execute("SELECT f.id, f.feature_id, f.kind, f.priority, f.comment, f.status, f.at, f.stage, f.image IS NOT NULL AS has_image, u.username "
                                       "FROM dev_feedback f LEFT JOIN users u ON u.id=f.user_id ORDER BY f.id DESC LIMIT 200")]
    for r in rows:
        r["stage"], r["stage_note"] = ("approved", "") if r["kind"] == "approved" else _stage("feedback", r)
        r["stage_sv"] = STAGES.get(r["stage"], r["stage"])
    return rows


# ------------------------------------------------------------------ inkorg till Claude (fil i appens mapp)
def write_inbox(c=None):
    c = c or srv.db()
    reg = {f["id"]: f["name"] for f in _read("features.json").get("features", [])}
    reqs = [r for r in _requests(c) if r["stage"] not in ("approved", "rejected")]
    fb = [r for r in _feedback(c) if r["stage"] not in ("approved", "rejected") and r["kind"] != "approved"]
    dec = [d for d in _decisions(c) if d["answer"]]
    data = {"generated": srv.now(), "requests": reqs, "feedback": fb,
            "decisions": [{"id": d["id"], "question": d["question"], "answer": d["answer"]} for d in dec],
            "approved_features": [r["feature_id"] for r in _feedback(c) if r["kind"] == "approved"]}
    L = [f"# Inkorg till Claude – Petterssons 4.0 ({srv.now()[:16]})", "",
         "Läs detta vid start av varje utvecklingsmoment. Uppdatera devtools/handled.json när något faktiskt är åtgärdat.", "",
         "## Beställningar (i Mattias prioritetsordning)"]
    L += [f"{i}. [{r['id']}] **{r['kind_sv']}** – {r['title']} (prioritet {r['priority']}, status {r['stage_sv']}{', bild bifogad' if r['has_image'] else ''})"
          + (f"\n   {r['text']}" if r.get("text") else "") + (f"\n   Funktion: {reg.get(r['feature_id'], r['feature_id'])}" if r.get("feature_id") else "")
          for i, r in enumerate(reqs, 1)] or ["- inga"]
    L += ["", "## Återkoppling på funktioner"]
    L += [f"- [{r['id']}] {reg.get(r['feature_id'], r['feature_id'])}: {TEST_RESULTS.get(r['kind'], r['kind'])} ({r['priority']}, {r['stage_sv']}) – {r['comment'] or ''}" for r in fb] or ["- ingen"]
    L += ["", "## Beslut från Mattias"]
    L += [f"- {d['id']}: {d['question']} → **{DSTATUS.get(d['answer']['status'], d['answer']['status'])}**"
          + (f" (val: {d['answer']['choice']})" if d['answer'].get("choice") else "") + (f" – {d['answer']['comment']}" if d['answer'].get("comment") else "") for d in dec] or ["- inga"]
    try:
        with open(os.path.join(srv.BASE, "claude-inbox.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        with open(os.path.join(srv.BASE, "claude-inbox.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    except OSError as e:
        print("Kunde inte skriva inkorgen:", e)
    return "\n".join(L)


# ------------------------------------------------------------------ API
def workspace(h, u):
    reg = _read("features.json")
    feats = reg.get("features", [])
    st = _read("project-status.json")
    act = _read("devtools/activity.json").get("entries", [])
    sess = _read("devtools/session.json")
    with srv.db_lock:
        c = srv.db()
        v = c.execute("SELECT * FROM dev_visits WHERE user_id=?", (u["id"],)).fetchone()
        since = v["seen_at"] if v else ""
        dec, tests, reqs, fb = _decisions(c), _tests(c, feats), _requests(c), _feedback(c)
    new_act = [e for e in act if _n(e.get("at")) > _n(since)]
    by_mod_fb = {}
    for r in fb:
        by_mod_fb.setdefault(r["feature_id"], []).append(r)
    task_mod = {t["id"]: m["id"] for m in st.get("modules", []) for t in m["tasks"]}
    approved_feats = {r["feature_id"] for r in fb if r["kind"] == "approved"}
    mods = []
    for m in st.get("modules", []):
        fs = [f for f in feats if any(task_mod.get(t) == m["id"] for t in f.get("tasks", []))]
        mods.append({"id": m["id"], "name": m["name"], "implemented_pct": m["implemented_pct"], "tested_pct": m["tested_pct"],
                     "approved": sum(1 for f in fs if f["id"] in approved_feats), "features_n": len(fs),
                     "tasks": [{"id": t["id"], "title": t["title"], "status": t["status"], "note": t.get("note", ""), "version": t.get("version")} for t in m["tasks"]],
                     "features": [{"id": f["id"], "name": f["name"], "url": f.get("url"), "status": f["status"], "approved": f["id"] in approved_feats} for f in fs],
                     "comments": [x for f in fs for x in by_mod_fb.get(f["id"], [])][:10]})
    blocked = [{"title": t["title"], "why": t.get("note") or ("Väntar på ditt beslut" if t["status"] == "needs_approval" else "Blockerad"), "status": t["status"]}
               for m in st.get("modules", []) for t in m["tasks"] if t["status"] in ("blocked", "needs_approval")]
    dw = [d for d in dec if d["waiting"]]
    tw = [t for t in tests if t["waiting"]]
    crit = [r for r in reqs if r["kind"] == "bug" and r["priority"] in ("critical", "high") and r["stage"] not in ("approved", "rejected", "fixed")]
    crit += [{"title": i, "kind_sv": "Känt problem"} for i in sess.get("critical", [])]
    minutes = sum(t.get("minutes", 5) for t in tw) + 3 * len(dw) + 3
    tot_feats = len([f for f in feats if f.get("url")]) or 1
    h.send_json({
        "me": u["username"], "since": since, "status": dev_status(),
        "kpi": {"tests": len(tw), "decisions": len(dw), "new": sum(1 for e in new_act if e.get("kind") in ("new", "improved")),
                "fixed": sum(1 for e in new_act if e.get("kind") == "fixed"), "critical": len(crit), "minutes": minutes,
                "implemented_pct": st.get("implemented_pct"), "tested_pct": st.get("tested_pct"),
                "approved_pct": round(len(approved_feats & {f["id"] for f in feats}) / tot_feats * 100), "production_pct": st.get("production_ready_pct", 0),
                "remaining_days": st.get("remaining_days"), "pct_change": (st.get("implemented_pct", 0) - v["seen_pct"]) if v and v["seen_pct"] is not None else None},
        "since_items": new_act[-60:], "tests": tests, "decisions": dec, "requests": reqs, "feedback": fb[:60], "critical": crit,
        "modules": mods, "versions": st.get("versions", []), "blocked": blocked,
        "timeline": act[-60:][::-1], "current": sess.get("current"), "next": sess.get("next", []), "queue": sess.get("queue", []),
        "issues": sess.get("issues", []), "git": st.get("git_last_commit"), "estimates": sess.get("estimates", {}),
        "stages": STAGES, "rkinds": RKINDS, "results": TEST_RESULTS, "dstatus": DSTATUS,
        "start_page": (v["start_page"] if v and v["start_page"] else "workspace"),
        "cost_note": "API-förbrukning och utvecklingskostnad går inte att mäta härifrån. AI-anrop från appen (analyser, förslag) använder er Anthropic-nyckel och syns i Anthropic Console."})


def seen(h, u):
    st = _read("project-status.json")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dev_visits(user_id, seen_at, seen_pct) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET seen_at=excluded.seen_at, seen_pct=excluded.seen_pct",
                  (u["id"], srv.now(), st.get("implemented_pct")))
        c.commit()
    h.send_json({"ok": True})


def start_page(h, u):
    d = h.body()
    p = d.get("page") if d.get("page") in ("workspace", "app") else "workspace"
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dev_visits(user_id, start_page) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET start_page=excluded.start_page", (u["id"], p))
        c.commit()
    h.send_json({"ok": True, "page": p})


def start_page_get(h, u):
    if "manage_users" not in srv.perms_of(u):
        return h.send_json({"page": "app"})
    with srv.db_lock:
        r = srv.db().execute("SELECT start_page FROM dev_visits WHERE user_id=?", (u["id"],)).fetchone()
    h.send_json({"page": (r[0] if r and r[0] else "workspace")})


def decide(h, u, did):
    d = h.body()
    if not any(q["id"] == did for q in _read("devtools/decisions.json").get("decisions", [])):
        raise srv.ApiError(404, "Beslutet finns inte")
    stt = d.get("status") if d.get("status") in DSTATUS else "comment"
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dev_decision_answers(decision_id, status, choice, comment, user_id, at) VALUES(?,?,?,?,?,?) "
                  "ON CONFLICT(decision_id) DO UPDATE SET status=excluded.status, choice=excluded.choice, comment=excluded.comment, user_id=excluded.user_id, at=excluded.at",
                  (did, stt, srv.txt(d, "choice", 200), srv.txt(d, "comment", 4000), u["id"], srv.now()))
        c.commit()
        write_inbox(c)
    h.send_json({"ok": True})


def test_result(h, u, fid):
    d = h.body()
    k = d.get("result")
    if k not in TEST_RESULTS:
        raise srv.ApiError(400, "Välj ett testresultat")
    pr = d.get("priority") if d.get("priority") in PRIO else ("high" if k == "bug" else "normal")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dev_feedback(feature_id, kind, priority, comment, user_id, at, image, stage) VALUES(?,?,?,?,?,?,?,?)",
                  (fid, k, pr, srv.txt(d, "comment", 4000), u["id"], srv.now(), _img(d), "approved" if k == "approved" else "received"))
        c.commit()
        write_inbox(c)
    h.send_json({"ok": True})


def request_add(h, u):
    d = h.body()
    kind = d.get("kind") if d.get("kind") in RKINDS else "feature"
    title = srv.txt(d, "title", 200)
    if not title:
        raise srv.ApiError(400, "Skriv en kort rubrik")
    pr = d.get("priority") if d.get("priority") in PRIO else ("high" if kind == "bug" else "normal")
    with srv.db_lock:
        c = srv.db()
        mn = c.execute("SELECT MIN(rank) FROM dev_requests").fetchone()[0]
        mx = c.execute("SELECT MAX(rank) FROM dev_requests").fetchone()[0]
        rank = ((mn or 1) - 1) if pr in ("critical", "high") else ((mx or 0) + 1)
        cur = c.execute("INSERT INTO dev_requests(kind, title, text, feature_id, image, priority, rank, user_id, at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (kind, title, srv.txt(d, "text", 8000), srv.txt(d, "feature_id", 80) or None, _img(d), pr, rank, u["id"], srv.now(), srv.now()))
        c.commit()
        write_inbox(c)
    h.send_json({"ok": True, "id": cur.lastrowid})


def request_update(h, u, rid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM dev_requests WHERE id=?", (rid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Finns inte")
        mv = d.get("move")
        if mv in ("up", "down", "top", "bottom"):
            rows = [dict(x) for x in c.execute("SELECT id, rank FROM dev_requests ORDER BY rank, id")]
            ids = [x["id"] for x in rows]
            i = ids.index(rid)
            j = {"up": max(0, i - 1), "down": min(len(ids) - 1, i + 1), "top": 0, "bottom": len(ids) - 1}[mv]
            ids.insert(j, ids.pop(i))
            for n, x in enumerate(ids):
                c.execute("UPDATE dev_requests SET rank=? WHERE id=?", (n, x))
        if d.get("priority") in PRIO:
            c.execute("UPDATE dev_requests SET priority=?, updated_at=? WHERE id=?", (d["priority"], srv.now(), rid))
        if d.get("stage") in ("approved", "rejected", "received"):  # Mattias godkänner, avböjer eller öppnar igen
            c.execute("UPDATE dev_requests SET stage=?, at=?, updated_at=? WHERE id=?", (d["stage"], srv.now(), srv.now(), rid))
        if "text" in d or "title" in d:
            c.execute("UPDATE dev_requests SET title=COALESCE(?, title), text=COALESCE(?, text), updated_at=? WHERE id=?",
                      (srv.txt(d, "title", 200) or None, srv.txt(d, "text", 8000) if "text" in d else None, srv.now(), rid))
        c.commit()
        write_inbox(c)
    h.send_json({"ok": True})


def request_image(h, u, rid):
    with srv.db_lock:
        r = srv.db().execute("SELECT image FROM dev_requests WHERE id=?", (rid,)).fetchone()
    h.send_json({"image": r[0] if r else None})


def feedback_image(h, u, fid):
    with srv.db_lock:
        r = srv.db().execute("SELECT image FROM dev_feedback WHERE id=?", (fid,)).fetchone()
    h.send_json({"image": r[0] if r else None})


AI_SYSTEM = ("Du är kravanalytiker och systemarkitekt för Petterssons 4.0, ett internt affärssystem för en svensk charkuterifabrik "
             "(Python/SQLite/vanilla JS, Fortnox-integration, moduler för försäljning, skärmar, budget, recept, lager). "
             "Gör om ett önskemål till en kort kravspecifikation på svenska. Hitta inte på befintliga funktioner som inte nämns i underlaget. "
             "Svara ENDAST med JSON: {\"sammanfattning\": str, \"krav\": [str], \"acceptanskriterier\": [str], \"prioritet\": \"critical|high|normal|low\", "
             "\"prioritet_motivering\": str, \"insats_dagar\": number, \"beroenden\": [str], \"risker\": [str], \"fragor\": [str], \"kraver_godkannande\": [str]}. "
             "Insats i utvecklardagar för en människa. Under kraver_godkannande: allt som rör verkliga Fortnox-ordrar, priser, kunder, extern publicering, recept eller livsmedelssäkerhet.")


def request_ai(h, u, rid):
    import insikter
    import modules
    with srv.db_lock:
        r = srv.db().execute("SELECT * FROM dev_requests WHERE id=?", (rid,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Finns inte")
    feats = [f"{f['name']} ({f['status']}): {f['description']}" for f in _read("features.json").get("features", [])]
    mods = [f"{m['name']} – {m['short']} ({m['status']})" for m in modules.MODULES]
    prompt = (f"Önskemål ({RKINDS.get(r['kind'])}): {r['title']}\n\n{r['text'] or ''}\n\n"
              f"Befintliga funktioner:\n- " + "\n- ".join(feats) + "\n\nModuler:\n- " + "\n- ".join(mods))
    txt = insikter._ai_call(prompt, 1500, AI_SYSTEM)  # inga personuppgifter skickas – bara önskemålet och funktionslistan
    try:
        spec = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except Exception:
        spec = {"sammanfattning": txt[:2000]}
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE dev_requests SET ai_spec=?, ai_at=? WHERE id=?", (json.dumps(spec, ensure_ascii=False), srv.now(), rid))
        c.commit()
        write_inbox(c)
    h.send_json({"ok": True, "spec": spec})


def inbox(h, u):
    with srv.db_lock:
        md = write_inbox()
    h.send_bytes(md.encode("utf-8"), "text/markdown; charset=utf-8", "claude-inbox.md")


ROUTES = [
    ("GET", r"/api/dev/workspace", workspace, "manage_users"),
    ("POST", r"/api/dev/workspace/seen", seen, "manage_users"),
    ("GET", r"/api/dev/startsida", start_page_get, "any"),
    ("PUT", r"/api/dev/startsida", start_page, "manage_users"),
    ("PUT", r"/api/dev/beslut/([a-z0-9\-_]+)", decide, "manage_users"),
    ("POST", r"/api/dev/test/([a-z0-9\-_]+)", test_result, "manage_users"),
    ("POST", r"/api/dev/bestallningar", request_add, "manage_users"),
    ("PUT", r"/api/dev/bestallningar/(\d+)", request_update, "manage_users"),
    ("GET", r"/api/dev/bestallningar/(\d+)/bild", request_image, "manage_users"),
    ("POST", r"/api/dev/bestallningar/(\d+)/ai", request_ai, "manage_users"),
    ("GET", r"/api/dev/feedback/(\d+)/bild", feedback_image, "manage_users"),
    ("GET", r"/api/dev/inkorg", inbox, "manage_users"),
]
