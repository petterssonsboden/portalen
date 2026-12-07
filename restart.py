"""Omstart efter installation – nya programfiler börjar gälla utan att någon trycker Ctrl+C.

Python-filer läses bara när appen startar. När nya .py-filer har installerats i appens mapp:
- Utvecklingscentret → Drift visar "Nya programfiler väntar på omstart" och knappen *Starta om nu*, och en notis skapas.
- Automatisk omstart (inställning rs_mode): "natt" (standard) = mellan 00:00 och 05:00, "tyst" = när ingen har sparat
  något på 10 minuter, "av" = bara med knappen.
- Före varje omstart provstartas de nya filerna i en separat process (kompilering + import). Går det inte avbryts
  omstarten och appen fortsätter med de gamla filerna i minnet – den stannar aldrig på grund av en trasig fil.
- Appen avslutas bara om den körs via drift\\kor_server.bat (sätter PS_SUPERVISED=1), som startar den igen efter 10 s.
  Startad på annat sätt (start.bat) visas att omstart måste göras för hand.
- Ingen omstart medan en säkerhetskopia tas eller en skrivning till databasen pågår (db_lock hålls till processen avslutas).
"""
import glob
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

srv = None
httpd = None            # sätts av server.main()
requested = None        # anledning när omstart begärts (server.main avslutar med EXIT_CODE)
EXIT_CODE = 3
MODES = {"natt": "På natten (00–05)", "tyst": "När ingen sparat något på 10 min", "av": "Bara med knappen"}
STARTED = time.time()
_files0 = {}
_last_write = [time.time()]
_preflight = {"at": None, "ok": None, "msg": "", "sig": None}
_lock = threading.Lock()


def _env_num(k, d):
    try:
        return float(os.environ.get(k, d))
    except ValueError:
        return d


IDLE_S = lambda: _env_num("PS_RESTART_IDLE_S", 600)       # "tyst": ingen skrivning på så här länge
STABLE_S = lambda: _env_num("PS_RESTART_STABLE_S", 120)   # filerna ska ha legat orörda så här länge (installation klar)
CHECK_S = lambda: _env_num("PS_RESTART_CHECK_S", 60)


def _scan():
    out = {}
    for p in glob.glob(os.path.join(srv.BASE if srv else os.path.dirname(os.path.abspath(__file__)), "*.py")):
        try:
            st = os.stat(p)
            out[os.path.basename(p)] = (st.st_mtime, st.st_size)
        except OSError:
            pass
    return out


def init(server_module, c):
    global srv
    srv = server_module
    if not _files0:
        _files0.update(_scan())


def supervised():
    return os.environ.get("PS_SUPERVISED") == "1"


def mark_write():
    _last_write[0] = time.time()


def mode():
    m = srv.get_setting("rs_mode", "natt") or "natt"
    return m if m in MODES else "natt"


def pending():
    """Ändrade/nya .py-filer sedan appen startade: (lista, senaste ändring i epoch)."""
    now = _scan()
    ch = sorted(f for f, v in now.items() if _files0.get(f) != v)
    newest = max((now[f][0] for f in ch), default=None)
    return ch, newest


def preflight():
    """Provstartar de nya filerna i en separat process. Returnerar (ok, text)."""
    code = ("import sys, os, glob\n"
            "sys.path.insert(0, os.getcwd())\n"
            "for p in sorted(glob.glob('*.py')):\n"
            "    compile(open(p, encoding='utf-8').read(), p, 'exec')\n"
            "import server\n"
            "print('PREFLIGHT_OK', len(server.ROUTES))\n")
    try:
        r = subprocess.run([sys.executable, "-c", code], cwd=srv.BASE, capture_output=True, text=True, timeout=90,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except Exception as e:
        return False, f"Provstarten kunde inte köras: {e}"
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode == 0 and "PREFLIGHT_OK" in out:
        return True, "De nya filerna startar utan fel"
    last = [x for x in out.strip().splitlines() if x.strip()][-3:]
    return False, "De nya filerna startar inte: " + " | ".join(last)[:400]


def _busy():
    try:
        import backup
        if backup._lock.locked():
            return "en säkerhetskopia tas just nu"
    except Exception:
        pass
    return None


def status():
    ch, newest = pending()
    return {"started": datetime.fromtimestamp(STARTED).strftime("%Y-%m-%d %H:%M"), "supervised": supervised(), "mode": mode(),
            "modes": MODES, "pending": ch, "pending_since": datetime.fromtimestamp(newest).strftime("%Y-%m-%d %H:%M") if newest else None,
            "preflight": {k: _preflight[k] for k in ("at", "ok", "msg")}, "requested": requested,
            "idle_min": round((time.time() - _last_write[0]) / 60, 1)}


def request(reason, by="system"):
    """Kontrollerar och begär omstart. Returnerar (ok, text). Avslutar appen strax efter svaret har skickats."""
    global requested
    with _lock:
        if requested:
            return True, "Omstart pågår redan"
        if not supervised():
            return False, ("Appen är inte startad med drift\\kor_server.bat och kan därför inte starta om sig själv. "
                           "Stäng appens fönster och starta den igen (helst med kor_server.bat).")
        b = _busy()
        if b:
            return False, f"Vänta – {b}. Försök igen om en stund."
        ch, _ = pending()
        ok, msg = preflight()
        _preflight.update(at=srv.now(), ok=ok, msg=msg, sig=tuple(sorted(_scan().items())))
        if not ok:
            _notify_fail(msg)
            return False, msg + " – appen fortsätter med de gamla filerna."
        requested = f"{reason} ({by})"
    print(f"Omstart begärd: {reason} av {by}" + (f" – nya filer: {', '.join(ch)}" if ch else ""))
    try:
        with srv.db_lock:
            c = srv.db()
            c.execute("INSERT INTO settings(key, value) VALUES('rs_last', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (f"{srv.now()}|{reason}|{by}|{', '.join(ch)}",))
            c.commit()
    except Exception as e:
        print("Omstart: kunde inte spara anledningen:", e)
    threading.Thread(target=_shutdown, daemon=True).start()
    return True, "Appen startar om – sidan fungerar igen om ungefär 15 sekunder."


def _shutdown():
    time.sleep(1.0)  # låt svaret gå iväg
    srv.db_lock.acquire(timeout=60)  # vänta ut pågående skrivning; hålls tills processen avslutas
    if httpd:
        httpd.shutdown()  # serve_forever i main() returnerar → main avslutar med EXIT_CODE


def _notify_fail(msg):
    try:
        import notify
        with srv.db_lock:
            notify.notify("drift", "Nya programfiler kunde inte startas", msg + " Appen kör vidare med de gamla filerna.",
                          priority="high", perm="manage_users", action="Kontrollera installationen (PENDING_DEPLOY.md) eller be Claude rätta.",
                          link="/admin/development#drift", dedup_key="drift:restart-fail")
    except Exception as e:
        print("Omstart: kunde inte skapa notis:", e)


def _notify_pending(ch):
    try:
        import notify
        with srv.db_lock:
            notify.notify("drift", "Nya programfiler väntar på omstart",
                          f"Installerade filer: {', '.join(ch)}. De gäller först när appen startats om. "
                          f"Automatisk omstart: {MODES[mode()].lower()}." if supervised() else
                          f"Installerade filer: {', '.join(ch)}. Appen är inte startad med kor_server.bat – starta om den för hand.",
                          priority="normal", perm="manage_users", action="Utvecklingscentret → Drift → Starta om nu",
                          link="/admin/development#drift", dedup_key="drift:restart-pending")
    except Exception as e:
        print("Omstart: kunde inte skapa notis:", e)


def after_start():
    """Anropas vid start: stänger väntenotisen och berättar varför appen startades om."""
    try:
        import notify
        last = srv.get_setting("rs_last", "")
        with srv.db_lock:
            notify.resolve("drift:restart-pending", "appen har startats om")
            if last and not last.startswith("klar|"):
                at, reason, by, files = (last.split("|") + ["", "", "", ""])[:4]
                print(f"Omstart klar (begärd {at}: {reason}, {by})" + (f" – nya filer: {files}" if files else ""))
                c = srv.db()
                c.execute("UPDATE settings SET value=? WHERE key='rs_last'", ("klar|" + last,))
                c.commit()
    except Exception as e:
        print("Omstart: efterkontroll misslyckades:", e)


def _due(now=None):
    """Ska automatisk omstart göras nu? Returnerar anledning eller None."""
    ch, newest = pending()
    if not ch or not supervised() or requested:
        return None
    if time.time() - newest < STABLE_S():
        return None  # installationen kanske inte är klar
    sig = tuple(sorted(_scan().items()))
    if _preflight["sig"] == sig and _preflight["ok"] is False:
        return None  # samma trasiga filer – försök inte igen förrän något ändrats
    m = mode()
    now = now or datetime.now()
    if m == "natt" and now.hour < 5:
        return "automatisk omstart på natten efter installation"
    if m == "tyst" and time.time() - _last_write[0] >= IDLE_S():
        return "automatisk omstart efter installation (ingen hade sparat något på en stund)"
    return None


def _loop():
    notified = None
    while True:
        time.sleep(CHECK_S())
        try:
            ch, _ = pending()
            if ch and tuple(ch) != notified:
                _notify_pending(ch)
                notified = tuple(ch)
            why = _due()
            if why:
                ok, msg = request(why)
                if not ok:
                    print("Automatisk omstart avbruten:", msg)
        except Exception as e:
            print("Omstart: fel i kontrollen:", e)


def start():
    threading.Thread(target=_loop, daemon=True).start()


# ------------------------------------------------------------------ API (Utvecklingscentret → Drift)
def api_status(h, u):
    h.send_json(status())


def api_restart(h, u):
    try:
        who = u["username"]
    except (KeyError, IndexError, TypeError):
        who = "admin"
    ok, msg = request("Starta om nu", who)
    h.send_json({"ok": True, "message": msg} if ok else {"ok": False, "error": msg}, 200 if ok else 409)


def api_settings(h, u):
    m = (h.body() or {}).get("mode")
    if m not in MODES:
        raise srv.ApiError(400, "Ogiltigt val")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key, value) VALUES('rs_mode', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (m,))
        c.commit()
    h.send_json({"ok": True, "mode": m})


ROUTES = [
    ("GET", r"/api/drift/omstart", api_status, "manage_users"),
    ("POST", r"/api/drift/omstart", api_restart, "manage_users"),
    ("PUT", r"/api/drift/omstart", api_settings, "manage_users"),
]
