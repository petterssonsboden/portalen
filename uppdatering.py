"""Knappen "Hämta ny version nu" (Mattias 2026-12-11: "Vi kan inte lägga in nån push knapp?").

Finns bara där miljövariabeln LAGER_UPDATE_TRIGGER är satt (testkopian på GleSYS-servern). Portalen har inga rättigheter att
hämta kod eller starta om sig själv: knappen skapar bara signalfilen. Servern (systemd, portalen-uppdatera.path) ser filen,
hämtar senaste versionen från GitHub med sin läsnyckel och startar om Portalen om något är nytt.
På kontorsdatorn finns ingen signalfil, och sidan säger att knappen inte är tillgänglig där.
"""
import os
import subprocess
import time

srv = None
TRIGGER = os.environ.get("LAGER_UPDATE_TRIGGER", "").strip()


def init(server_module, c):
    global srv
    srv = server_module


def _version():
    try:
        out = subprocess.run(["git", "-C", srv.BASE, "log", "-1", "--format=%h|%ci|%s"], capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            h, when, subj = (out.stdout.strip().split("|", 2) + ["", ""])[:3]
            return {"hash": h, "when": when[:16], "subject": subj[:120]}
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def api_status(h, u):
    pending = bool(TRIGGER) and os.path.exists(TRIGGER)
    h.send_json({"available": bool(TRIGGER), "version": _version(), "pending": pending,
                 "started": srv.START_TIME if hasattr(srv, "START_TIME") else None})


def api_request(h, u):
    if not TRIGGER:
        raise srv.ApiError(400, "Knappen finns bara på servern. Här installeras uppdateringar som vanligt.")
    try:
        with open(TRIGGER, "w") as f:
            f.write(f"{srv.now()} {u['username']}\n")
    except OSError as e:
        raise srv.ApiError(500, f"Kunde inte lämna signalen till servern ({e.__class__.__name__})")
    try:
        import sakerhet
        with srv.db_lock:
            sakerhet._log(srv.db(), u["username"], "bad om ny version från GitHub")
            srv.db().commit()
    except Exception:
        pass
    h.send_json({"ok": True, "message": "Servern hämtar senaste versionen. Finns en ny startar Portalen om inom en halv minut."})


ROUTES = [("GET", r"/api/uppdatering", api_status, "manage_users"),
          ("POST", r"/api/uppdatering", api_request, "manage_users")]
