"""Automatisk säkerhetskopiering, kontroll och återställning av databasen.

- Varje natt (standard 02:30, inställning bk_time) tas en kopia med SQLites backup-API (säkert medan appen kör).
- Varje kopia kontrolleras (PRAGMA integrity_check + att tabellerna finns) innan den räknas som lyckad.
- Sparas i backup/ (eller LAGER_BACKUP_DIR): 14 dagliga, 8 veckovisa (söndagar), 12 månadsvisa (den 1:a).
- Misslyckad kopia → notis till admin. Status visas i Utvecklingscentret → Drift.
- Återställning görs bara från kommandoraden med appen avstängd:  python server.py --restore backup\\<fil>.db
  (nuvarande databas sparas först som pre_restore-kopia, inget raderas).
"""
import os
import shutil
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

srv = None
_lock = threading.Lock()


def init(server_module, c):
    global srv
    srv = server_module


def folder():
    d = os.environ.get("LAGER_BACKUP_DIR") or os.path.join(os.path.dirname(os.path.abspath(srv.DB_PATH)), "backup")
    os.makedirs(d, exist_ok=True)
    return d


def _set(c, **kv):
    for k, v in kv.items():
        c.execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("bk_" + k, str(v)))


def verify(path):
    """Öppnar en kopia skrivskyddat och kontrollerar den. Returnerar (ok, text)."""
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        r = c.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0] if "users" in tables else 0
        c.close()
    except sqlite3.Error as e:
        return False, f"Kan inte läsas: {e}"
    if r != "ok":
        return False, f"Integritetskontrollen misslyckades: {r}"
    if "users" not in tables or users == 0:
        return False, "Kopian saknar användare – ser inte ut som en fullständig databas"
    return True, f"OK – {len(tables)} tabeller, {users} användare"


def run(reason="schemalagd"):
    """Tar en säkerhetskopia nu. Returnerar dict med resultat."""
    with _lock:
        now = datetime.now()
        dst = os.path.join(folder(), f"lager_{now:%Y-%m-%d_%H%M}.db")
        tmp = dst + ".tmp"
        try:
            src = sqlite3.connect(srv.DB_PATH)
            out = sqlite3.connect(tmp)
            src.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")  # kopian ska vara en enda fil
            out.close()
            src.close()
            for ext in ("-wal", "-shm"):
                if os.path.exists(tmp + ext):
                    os.remove(tmp + ext)
            ok, msg = verify(tmp)
            if not ok:
                os.remove(tmp)
                raise RuntimeError(msg)
            os.replace(tmp, dst)
            size = os.path.getsize(dst)
            removed = prune()
            with srv.db_lock:
                c = srv.db()
                _set(c, last_ok=now.isoformat(sep=" ", timespec="minutes"), last_file=os.path.basename(dst), last_size=size, last_error="", last_check=msg)
                c.commit()
                _notify(c, None)
            print(f"Säkerhetskopia klar ({reason}): {dst} ({size // 1024} kB) – {msg}" + (f", {removed} gamla borttagna" if removed else ""))
            return {"ok": True, "file": os.path.basename(dst), "size": size, "check": msg, "removed": removed}
        except Exception as e:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            with srv.db_lock:
                c = srv.db()
                _set(c, last_error=f"{now:%Y-%m-%d %H:%M} {e}"[:500])
                c.commit()
                _notify(c, str(e))
            print("Säkerhetskopiering misslyckades:", e)
            return {"ok": False, "error": str(e)}


def _notify(c, err):
    try:
        import notify
        if err:
            notify.notify("sales", "Säkerhetskopieringen misslyckades", err[:300], "critical", "manage_users",
                          action="Kontrollera diskutrymme och behörighet till backup-mappen. Ta en manuell kopia under Utvecklingscentret → Drift.",
                          link="/admin/development#drift", dedup_key="backup:error", c=c)
        else:
            notify.resolve("backup:error", "ny kopia lyckades", c=c)
        c.commit()
    except Exception as e:
        print("Notis om säkerhetskopia kunde inte skapas:", e)


def listing():
    d = folder()
    out = []
    for n in sorted(os.listdir(d), reverse=True):
        if n.startswith("lager_") and n.endswith(".db"):
            p = os.path.join(d, n)
            out.append({"file": n, "size": os.path.getsize(p), "time": datetime.fromtimestamp(os.path.getmtime(p)).isoformat(sep=" ", timespec="minutes")})
    return out


def prune(today=None):
    """Behåll 14 dagliga, 8 veckovisa (söndag) och 12 månadsvisa (den 1:a). Bara appens egna lager_*.db-kopior rörs."""
    today = today or date.today()
    files = listing()
    keep = set()
    by_day = {}
    for f in files:
        try:
            dd = date.fromisoformat(f["file"][6:16])
        except ValueError:
            keep.add(f["file"])
            continue
        by_day.setdefault(dd, f["file"])  # senaste kopian per dag (listan är sorterad nyast först)
    days = sorted(by_day, reverse=True)
    keep |= {by_day[d] for d in days[:14]}
    keep |= {by_day[d] for d in [d for d in days if d.weekday() == 6][:8]}
    keep |= {by_day[d] for d in [d for d in days if d.day == 1][:12]}
    removed = 0
    for f in files:
        if f["file"] not in keep:
            try:
                os.remove(os.path.join(folder(), f["file"]))
                removed += 1
            except OSError:
                pass
    return removed


def _due(now):
    t = srv.get_setting("bk_time", "02:30") or "02:30"
    try:
        hh, mm = (int(x) for x in t.split(":"))
    except ValueError:
        hh, mm = 2, 30
    last = srv.get_setting("bk_last_ok", "")
    if last[:10] == now.date().isoformat():
        return False
    if now.hour * 60 + now.minute >= hh * 60 + mm:
        return True
    # missad kopia (datorn var avstängd): ta en om senaste är äldre än 26 timmar
    try:
        return datetime.fromisoformat(last) < now - timedelta(hours=26)
    except ValueError:
        return True


def _loop():
    time.sleep(120)
    while True:
        try:
            if srv.get_setting("bk_auto", "1") == "1" and _due(datetime.now()):
                run()
        except Exception as e:
            print("Säkerhetskopiering: fel i schemaläggaren:", e)
        time.sleep(600)


def start():
    threading.Thread(target=_loop, daemon=True).start()


def restore(path, yes=False):
    """Återställning från kommandoraden (appen ska vara avstängd)."""
    if not os.path.exists(path):
        path2 = os.path.join(folder(), path)
        if not os.path.exists(path2):
            print("Hittar inte filen:", path)
            return 1
        path = path2
    ok, msg = verify(path)
    print("Kontroll av kopian:", msg)
    if not ok:
        print("Återställningen avbröts – kopian är inte godkänd.")
        return 1
    if not yes:
        a = input(f"Ersätta nuvarande databas med {os.path.basename(path)}? Nuvarande sparas först. Skriv JA: ")
        if a.strip().upper() != "JA":
            print("Avbrutet.")
            return 1
    keep = os.path.join(folder(), f"pre_restore_{datetime.now():%Y-%m-%d_%H%M}.db")
    if os.path.exists(srv.DB_PATH):
        src = sqlite3.connect(srv.DB_PATH)
        out = sqlite3.connect(keep)
        src.backup(out)
        out.close()
        src.close()
        print("Nuvarande databas sparad som", keep)
    for ext in ("-wal", "-shm"):
        if os.path.exists(srv.DB_PATH + ext):
            os.remove(srv.DB_PATH + ext)
    shutil.copyfile(path, srv.DB_PATH)
    print("Återställd från", path, "– starta appen igen.")
    return 0


# ------------------------------------------------------------------ API (Utvecklingscentret → Drift)
def status(h, u):
    import env
    db = srv.DB_PATH
    logf = os.path.join(srv.BASE, "logs", "app.log")
    gs = lambda k, d="": srv.get_setting("bk_" + k, d)
    try:
        free = shutil.disk_usage(folder()).free
    except OSError:
        free = None
    h.send_json({"env": env.info(), "db": {"path": db, "size": sum(os.path.getsize(db + x) for x in ("", "-wal") if os.path.exists(db + x)),
                                           "onedrive": "onedrive" in os.path.abspath(db).lower()},
                 "backup": {"folder": folder(), "time": gs("time", "02:30"), "auto": gs("auto", "1") == "1", "last_ok": gs("last_ok"), "last_file": gs("last_file"),
                            "last_size": gs("last_size"), "last_error": gs("last_error"), "last_check": gs("last_check"), "files": listing()[:40], "disk_free": free},
                 "log": {"path": logf, "size": os.path.getsize(logf) if os.path.exists(logf) else 0}})


def backup_now(h, u):
    h.send_json(run("manuell"))


def verify_api(h, u):
    n = os.path.basename(h.body().get("file") or "")
    p = os.path.join(folder(), n)
    if not n.startswith("lager_") or not os.path.exists(p):
        raise srv.ApiError(404, "Kopian finns inte")
    ok, msg = verify(p)
    h.send_json({"ok": ok, "message": msg})


def settings(h, u):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        t = str(d.get("time") or "").strip()
        if t:
            try:
                hh, mm = (int(x) for x in t.split(":"))
                assert 0 <= hh < 24 and 0 <= mm < 60
            except Exception:
                raise srv.ApiError(400, "Ogiltig tid")
            _set(c, time=f"{hh:02d}:{mm:02d}")
        if "auto" in d:
            _set(c, auto="1" if d["auto"] else "0")
        c.commit()
    h.send_json({"ok": True})


def log_tail(h, u):
    p = os.path.join(srv.BASE, "logs", "app.log")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-300:]
    except OSError:
        lines = []
    h.send_json({"lines": [x.rstrip("\n") for x in lines]})


ROUTES = [
    ("GET", r"/api/drift", status, "manage_users"),
    ("POST", r"/api/drift/backup", backup_now, "manage_users"),
    ("POST", r"/api/drift/kontrollera", verify_api, "manage_users"),
    ("PUT", r"/api/drift/installningar", settings, "manage_users"),
    ("GET", r"/api/drift/logg", log_tail, "manage_users"),
]
