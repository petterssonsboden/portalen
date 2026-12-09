"""MCP-anslutningar – administration i Portalen (Mattias 2026-12-08, AI-planens etapp 3, steg 1).

Själva MCP-tjänsten är en egen process (`mcpserver.py`) som bara lyssnar på 127.0.0.1 och bara har läsverktyg.
Här i Portalen administreras anslutningarna: en per AI-tjänst (ChatGPT, Grok, Claude …) med egen nyckel, egna tillåtna
verktyg och kunskapsområden, egen logg och egen avstängning. Nyckeln visas EN gång när den skapas och sparas bara som
hash (sha256). Skrivbehörighet finns inte – det finns inga skrivande verktyg.

Inställningar: mcp_port (standard 8765), mcp_autostart (1 = starta tjänsten när Portalen startar; standard av).
Tjänsten binder alltid 127.0.0.1 – adressen går inte att ändra härifrån.

Start och stopp från Portalen (Mattias 2026-12-08): knapparna Starta/Stoppa på sidan MCP-anslutningar startar `mcpserver.py`
som en egen, fristående process (samma Python som Portalen, fast kommando – inget från användaren skickas med). Processen
lever vidare om Portalen startas om; Stoppa avslutar den process som svarar som Portalens MCP-tjänst på porten.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

srv = None
ADMIN = ("manage_users",)
DEFAULT_PORT = 8765
PROVIDERS = {"chatgpt": "ChatGPT (OpenAI)", "grok": "Grok (xAI)", "claude": "Claude (chatt)", "claude_code": "Claude Code", "other": "Annan AI-tjänst"}
AREAS = {"system": "Systemstatus och moduler", "dokumentation": "Systemdokumentation (utan hemligheter)",
         "forsaljning": "Försäljning – sammanställd, utan kontaktuppgifter", "kampanjer": "Kampanjer – sammanställd",
         "produktion": "Produktion – besked, bokat och prognos (inga priser)"}
# Verktygen finns i mcpserver.TOOLS; här står bara namn → område, så att Portalen kan visa och spara behörigheter utan att läsa in tjänsten.
TOOL_AREAS = {"portalen_status": "system", "driftstatus": "system", "utvecklingsuppgifter": "system", "dokument_lista": "dokumentation", "dokument_las": "dokumentation",
              "forsaljning_per_period": "forsaljning", "forsaljning_per_kedja": "forsaljning", "toppartiklar": "forsaljning",
              "kampanjvecka": "kampanjer", "saljplan_for_datum": "forsaljning", "forsaljningsanalys": "forsaljning", "saljuppfoljning": "forsaljning", "kampanjutfall": "kampanjer", "kampanjlista": "kampanjer", "kampanjkalkyl": "kampanjer", "produktionsbesked": "produktion", "listningar": "forsaljning", "arenden": "forsaljning", "marknadsplan": "kampanjer"}
DEFAULT_AREAS = ["system", "dokumentation"]   # affärsdata måste kryssas i aktivt per anslutning
SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_connections (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, provider TEXT NOT NULL, token_hash TEXT NOT NULL DEFAULT '', token_hint TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1, areas TEXT NOT NULL DEFAULT '[]', tools TEXT NOT NULL DEFAULT '[]',
  created_at TEXT, created_by INTEGER, updated_at TEXT, revoked_at TEXT,
  last_used TEXT, calls INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '', last_error_at TEXT,
  test_hash TEXT NOT NULL DEFAULT '', test_expires TEXT
);
CREATE TABLE IF NOT EXISTS mcp_log (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, conn_id INTEGER, method TEXT NOT NULL DEFAULT '', tool TEXT NOT NULL DEFAULT '',
  ok INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', ms INTEGER
);
CREATE INDEX IF NOT EXISTS mcp_log_conn ON mcp_log(conn_id, id);
CREATE TABLE IF NOT EXISTS mcp_entra_subjects (
  email TEXT PRIMARY KEY, oid TEXT NOT NULL, first_seen TEXT
);
"""
SCOPE = "mcp.read"   # behörigheten (scope) som Portalens MCP-app i Entra exponerar


def migrate(c):
    """Additiva kolumner (2026-12-08, inloggning via Entra ID): inloggningssätt och Entra-klient per anslutning, användare i loggen."""
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(mcp_connections)")}
    if "auth_mode" not in cols:
        c.execute("ALTER TABLE mcp_connections ADD COLUMN auth_mode TEXT NOT NULL DEFAULT 'key'")
    if "oauth_client_id" not in cols:
        c.execute("ALTER TABLE mcp_connections ADD COLUMN oauth_client_id TEXT NOT NULL DEFAULT ''")
    if "subject" not in {r[1] for r in c.execute("PRAGMA table_info(mcp_log)")}:
        c.execute("ALTER TABLE mcp_log ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
    c.commit()


def entra_settings(get):
    """Entra-inställningarna ur valfri inställningsläsare get(key, default)."""
    users = [u.strip().lower() for u in str(get("mcp_entra_users", "") or "").replace(";", ",").split(",") if u.strip()]
    app = str(get("mcp_entra_app_id", "") or "").strip().lower()
    return {"tenant": str(get("mcp_entra_tenant", "") or "").strip().lower(), "app_id": app, "users": users,
            "audiences": [app, f"api://{app}"] if app else [], "scope": SCOPE, "client_scope": f"api://{app}/{SCOPE} offline_access" if app else "",
            "configured": bool(app and str(get("mcp_entra_tenant", "") or "").strip())}


def init(server_module, c):
    global srv
    srv = server_module
    migrate(c)
    try:
        auto = c.execute("SELECT value FROM settings WHERE key='mcp_autostart'").fetchone()
    except Exception:
        auto = None
    if auto and auto[0] == "1" and not os.environ.get("PS_NO_MCP_AUTOSTART"):
        threading.Thread(target=_autostart, daemon=True).start()


def _autostart():
    """Startar MCP-tjänsten (eller startar om den om den kör en äldre version) några sekunder efter att Portalen startat, om inställningen mcp_autostart är på och den inte redan kör.
    Är även OpenAI-tunneln inställd på automatisk start startas den efteråt."""
    time.sleep(4)
    try:
        st = service_status()
        if not st["running"]:
            start_service()
        elif st.get("outdated"):
            restart_service()   # efter en installation: tjänsten (och tunneln) får den nya koden
    except Exception:
        pass
    try:
        if srv.get_setting("mcp_tunnel_autostart", "0") == "1" and not tunnel_status()["running"]:
            tunnel_start()
    except Exception:
        pass


# ---------------------------------------------------------------------------- OpenAI:s Secure MCP Tunnel (tunnel-client)
# Programmet hämtas av Mattias från OpenAI (Platform → Settings → Tunnels) och läggs i tools\ i Portalens mapp. Portalen startar
# BARA den filen – sökvägen går inte att ändra härifrån. Programmet kopplar upp sig UTÅT mot OpenAI (ingen inkommande port,
# ingen DNS) och skickar vidare anrop till MCP-tjänsten på 127.0.0.1. Nyckeln (CONTROL_PLANE_API_KEY, begränsad: Tunnels Read +
# Use) skrivs in i Portalen och visas aldrig igen; den skickas till programmet som miljövariabel, aldrig på kommandoraden.
TUNNEL_HEALTH_PORT = 8769   # tunnelprogrammets statusport (standard 8080 krockar med Portalen)


def _expiry():
    try:
        import notify
        return notify.key_expiry()
    except Exception:
        return []


def tunnel_exe():
    return os.path.join(srv.BASE, "tools", "tunnel-client.exe" if os.name == "nt" else "tunnel-client")


def _tget(path, timeout=1.5):
    with urllib.request.urlopen(f"http://127.0.0.1:{TUNNEL_HEALTH_PORT}{path}", timeout=timeout) as r:
        raw = r.read()
        try:
            return r.status, json.loads(raw or b"null")
        except ValueError:
            return r.status, raw.decode("utf-8", "replace")[:300]


def tunnel_status():
    """Tunnelprogrammets verkliga status ur dess egna statusadresser (/healthz, /readyz, /health?details=true)."""
    out = {"installed": os.path.isfile(tunnel_exe()), "tunnel_id": srv.get_setting("mcp_tunnel_id", ""), "has_key": bool(srv.get_setting("mcp_tunnel_key", "")),
           "autostart": srv.get_setting("mcp_tunnel_autostart", "0") == "1", "key_expires": srv.get_setting("mcp_tunnel_key_expires", ""),
           "key_expiry": next((x for x in _expiry() if x["key"] == "mcp_tunnel_key"), None), "running": False, "ready": False, "health_port": TUNNEL_HEALTH_PORT}
    try:
        st, _ = _tget("/healthz")
        out["running"] = st == 200
    except urllib.error.HTTPError as e:
        out["running"] = True
        out["error"] = f"healthz {e.code}"
    except Exception:
        return out
    try:
        st, _ = _tget("/readyz")
        out["ready"] = st == 200
    except urllib.error.HTTPError as e:
        out["ready"] = False
        out["not_ready"] = f"readyz {e.code}"
    except Exception:
        pass
    try:
        st, d = _tget("/health?details=true", timeout=2)
        out["details"] = _scrub(d)
    except Exception:
        pass
    return out


def _scrub(d):
    """Statusdetaljer utan nycklar eller tokens."""
    s = json.dumps(d, ensure_ascii=False, default=str) if not isinstance(d, str) else d
    s = re.sub(r"(sk-[A-Za-z0-9_\-]{6})[A-Za-z0-9_\-]+", r"\1…", s)
    s = re.sub(r'(?i)("(?:authorization|api[_-]?key|token|secret)[^"]*"\s*:\s*")[^"]*"', r'\1(dold)"', s)
    try:
        return json.loads(s)
    except ValueError:
        return s[:2000]


_tproc = {"p": None}


def tunnel_start():
    exe = tunnel_exe()
    if not os.path.isfile(exe):
        raise srv.ApiError(400, "Tunnelprogrammet saknas: lägg tunnel-client.exe i mappen tools i Portalens mapp")
    tid, key = srv.get_setting("mcp_tunnel_id", ""), srv.get_setting("mcp_tunnel_key", "")
    if not tid or not key:
        raise srv.ApiError(400, "Ange tunnel-id och tunnelns API-nyckel först")
    if tunnel_status()["running"]:
        return {"already": True}
    if not service_status()["running"]:
        start_service()   # tunneln behöver MCP-tjänsten
    logdir = os.path.join(srv.BASE, "logs")
    out = open(os.path.join(logdir, "tunnel.log"), "ab") if os.path.isdir(logdir) else subprocess.DEVNULL
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CONTROL_PLANE", "OPENAI"))}
    env.update({"CONTROL_PLANE_API_KEY": key, "CONTROL_PLANE_TUNNEL_ID": tid, "MCP_SERVER_URL": url(), "HEALTH_LISTEN_ADDR": f"127.0.0.1:{TUNNEL_HEALTH_PORT}"})
    kw = {"cwd": os.path.dirname(exe), "stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT, "env": env, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000
    else:
        kw["start_new_session"] = True
    # Tunnelprogrammet måste få hämta inloggningsserverns metadata från Microsoft (Entra) och skicka OAuth-upptäckten vidare till
    # MCP-tjänsten på 127.0.0.1 över vanlig http (lokalt, samma dator). Utan de två flaggorna blir tunneln aldrig redo (logg 2026-12-08).
    args = [exe, "run", "--log.level=info", "--log.format=struct-text", "--harpoon.allow-plaintext-http"]
    if entra_settings(srv.get_setting)["configured"]:
        args.append("--mcp.oauth-trusted-origin=https:" + "//login.microsoftonline.com")
    p = subprocess.Popen(args, **kw)
    _tproc["p"] = p
    if out is not subprocess.DEVNULL:
        out.close()
    with srv.db_lock:
        srv.db().execute("INSERT INTO settings(key,value) VALUES('mcp_tunnel_pid',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(p.pid),))
        srv.db().commit()
    for _ in range(60):
        time.sleep(0.25)
        if tunnel_status()["running"]:
            return {"started": True}
        if p.poll() is not None:
            raise srv.ApiError(500, "Tunnelprogrammet avslutades direkt – se logs/tunnel.log")
    raise srv.ApiError(500, "Tunnelprogrammet svarade inte efter start – se logs/tunnel.log")


def tunnel_stop():
    if not tunnel_status()["running"]:
        return {"already": True}
    p = _tproc.get("p")
    try:
        if p is not None and p.poll() is None:
            p.terminate()
        else:
            pid = int(srv.get_setting("mcp_tunnel_pid", "0") or 0)
            if not pid:
                raise srv.ApiError(400, "Tunnelprogrammet startades utanför Portalen – stoppa det där det startades")
            import signal
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError) as e:
        raise srv.ApiError(500, f"Kunde inte stoppa tunnelprogrammet: {e.__class__.__name__}")
    for _ in range(40):
        time.sleep(0.25)
        if not tunnel_status()["running"]:
            return {"stopped": True}
    raise srv.ApiError(500, "Tunnelprogrammet stoppades inte")


def tunnel_api(h, u):
    """PUT /api/mcp/tunnel {tunnel_id?, api_key?, clear_key?, autostart?} och POST /api/mcp/tunnel {action: start|stop|status}."""
    d = h.body() if h.command in ("PUT", "POST") else {}
    if h.command == "PUT":
        with srv.db_lock:
            c = srv.db()
            if "tunnel_id" in d:
                tid = str(d.get("tunnel_id") or "").strip()
                if tid and not re.fullmatch(r"tunnel_[A-Za-z0-9]{8,64}", tid):
                    raise srv.ApiError(400, "Tunnel-id ska se ut som tunnel_… (från OpenAI Platform → Tunnels)")
                c.execute("INSERT INTO settings(key,value) VALUES('mcp_tunnel_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (tid,))
            if d.get("api_key"):
                k = str(d["api_key"]).strip()
                if not re.fullmatch(r"sk-[A-Za-z0-9_\-]{20,300}", k):
                    raise srv.ApiError(400, "Det ser inte ut som en OpenAI API-nyckel (börjar med sk-)")
                c.execute("INSERT INTO settings(key,value) VALUES('mcp_tunnel_key',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k,))
            if d.get("clear_key"):
                c.execute("INSERT INTO settings(key,value) VALUES('mcp_tunnel_key','') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
            if "key_expires" in d:
                import notify
                notify.set_expiry(c, "mcp_tunnel_key", d.get("key_expires"))
            if "autostart" in d:
                c.execute("INSERT INTO settings(key,value) VALUES('mcp_tunnel_autostart',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if d.get("autostart") else "0",))
                if d.get("autostart"):   # tunneln kräver att även MCP-tjänsten startar automatiskt
                    c.execute("INSERT INTO settings(key,value) VALUES('mcp_autostart','1') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
            c.commit()
        return h.send_json({"tunnel": tunnel_status()})
    act, res = d.get("action"), {}
    if act == "start":
        res = tunnel_start()
    elif act == "stop":
        res = tunnel_stop()
    elif act not in (None, "", "status"):
        raise srv.ApiError(400, "Okänd åtgärd")
    h.send_json({**res, "tunnel": tunnel_status()})


def discovery_check(h, u):
    """GET /api/mcp/upptackt – kontrollerar OAuth-upptäckten i den lokala MCP-tjänsten (samma adresser som tunneln läser)."""
    out = {}
    for name, path in (("protected_resource", "/.well-known/oauth-protected-resource"), ("authorization_server", "/.well-known/oauth-authorization-server")):
        try:
            st, d = _local(path)
            out[name] = {"ok": st == 200, "data": d}
        except urllib.error.HTTPError as e:
            out[name] = {"ok": False, "error": f"{e.code}" + (" – Entra är inte inställt" if e.code == 404 else "")}
        except Exception as e:
            out[name] = {"ok": False, "error": "MCP-tjänsten kör inte" if isinstance(e, urllib.error.URLError) else e.__class__.__name__}
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port()}/mcp", data=b"{}", method="POST", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
        out["challenge"] = {"ok": False, "error": "MCP-tjänsten svarade utan inloggning"}
    except urllib.error.HTTPError as e:
        wa = e.headers.get("WWW-Authenticate") or ""
        out["challenge"] = {"ok": e.code == 401 and "resource_metadata=" in wa, "www_authenticate": wa}
    except Exception:
        out["challenge"] = {"ok": False, "error": "MCP-tjänsten kör inte"}
    out["ok"] = all(v.get("ok") for v in out.values() if isinstance(v, dict))
    h.send_json(out)


_proc = {"p": None}


def start_service():
    """Startar mcpserver.py som fristående process. Fast kommando; porten är ett validerat heltal."""
    if service_status()["running"]:
        return {"already": True}
    script = os.path.join(srv.BASE, "mcpserver.py")
    if not os.path.isfile(script):
        raise srv.ApiError(500, "mcpserver.py saknas i Portalens mapp")
    logdir = os.path.join(srv.BASE, "logs")
    out = open(os.path.join(logdir, "mcp.log"), "ab") if os.path.isdir(logdir) else subprocess.DEVNULL
    env = {**os.environ, "LAGER_DB": srv.DB_PATH}
    kw = {"cwd": srv.BASE, "stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT, "env": env, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    _proc["p"] = subprocess.Popen([sys.executable, script, "--port", str(port())], **kw)
    if out is not subprocess.DEVNULL:
        out.close()
    for _ in range(40):
        time.sleep(0.25)
        if service_status()["running"]:
            return {"started": True}
        if _proc["p"].poll() is not None:
            raise srv.ApiError(500, "MCP-tjänsten startade inte (se logs/mcp.log)" + (" – porten kan vara upptagen" if _proc["p"].returncode else ""))
    raise srv.ApiError(500, "MCP-tjänsten svarade inte efter start (se logs/mcp.log)")


def restart_service():
    """Stoppar och startar MCP-tjänsten (t.ex. efter en installation). Kör tunneln startas även den om, så att den läser om metadatan."""
    tun = tunnel_status()["running"]
    if tun:
        tunnel_stop()
    stop_service()
    res = start_service()
    if tun:
        tunnel_start()
    return {**res, "restarted": True}


def stop_service():
    st = service_status()
    if not st["running"]:
        return {"already": True}
    pid = st.get("pid")
    if not pid:
        raise srv.ApiError(400, "Tjänsten startades på ett äldre sätt – stoppa den i fönstret där den körs")
    p = _proc.get("p")
    try:
        if p is not None and p.pid == pid and p.poll() is None:
            p.terminate()
        else:
            import signal
            os.kill(int(pid), signal.SIGTERM)
    except (OSError, ValueError) as e:
        raise srv.ApiError(500, f"Kunde inte stoppa MCP-tjänsten: {e.__class__.__name__}")
    for _ in range(40):
        time.sleep(0.25)
        if not service_status()["running"]:
            return {"stopped": True}
    raise srv.ApiError(500, "MCP-tjänsten stoppades inte")


def token_hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def new_token():
    return "psmcp_" + secrets.token_urlsafe(32)


def port():
    try:
        p = int(str(srv.get_setting("mcp_port", DEFAULT_PORT)).strip() or DEFAULT_PORT)
        return p if 1024 <= p <= 65535 else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT


def url():
    return f"http://127.0.0.1:{port()}/mcp"


def _local(path, body=None, token=None, timeout=3):
    """Anrop till den lokala MCP-tjänsten (bara 127.0.0.1)."""
    req = urllib.request.Request(f"http://127.0.0.1:{port()}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                          **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read() or b"null")


def service_status():
    t0 = time.time()
    try:
        st, d = _local("/health", timeout=1.5)
        out = {"running": st == 200 and bool((d or {}).get("ok")) and (d or {}).get("name") == "Portalen MCP", "version": (d or {}).get("version", ""),
               "pid": (d or {}).get("pid"), "ms": int((time.time() - t0) * 1000)}
        # Kör tjänsten en äldre version än de installerade filerna? (den startas inte om med Portalen)
        try:
            h = hashlib.sha256()
            for f in ("mcpserver.py", "entra.py", "mcp.py"):
                p = os.path.join(srv.BASE, f)
                if os.path.isfile(p):
                    h.update(open(p, "rb").read())
            out["outdated"] = out["running"] and (d or {}).get("code") != h.hexdigest()[:16]
        except Exception:
            out["outdated"] = False
        return out
    except Exception as e:
        return {"running": False, "error": e.__class__.__name__}


def _row(r):
    d = dict(r)
    for k in ("areas", "tools"):
        try:
            d[k] = json.loads(d[k] or "[]")
        except ValueError:
            d[k] = []
    for k in ("token_hash", "test_hash", "test_expires"):
        d.pop(k, None)
    d["provider_name"] = PROVIDERS.get(d["provider"], d["provider"])
    d["write"] = False
    d["auth"] = "Microsoft Entra ID (OAuth)" if d.get("auth_mode") == "entra" else "Nyckel i HTTP-header (Authorization: Bearer)"
    d["revoked"] = bool(d.get("revoked_at"))
    return d


def _get_conn(c, cid):
    r = c.execute("SELECT * FROM mcp_connections WHERE id=?", (int(cid),)).fetchone()
    if not r:
        raise srv.ApiError(404, "Anslutningen finns inte")
    return r


def _clean_lists(d, cur_areas=None, cur_tools=None):
    areas = [a for a in (d.get("areas") if "areas" in d else cur_areas or DEFAULT_AREAS) if a in AREAS]
    if "tools" in d:
        tools = [t for t in d.get("tools") or [] if t in TOOL_AREAS]
    else:
        tools = [t for t, a in TOOL_AREAS.items() if a in areas] if cur_tools is None else [t for t in cur_tools if t in TOOL_AREAS]
    tools = [t for t in tools if TOOL_AREAS[t] in areas]   # ett verktyg kräver alltid att dess område är tillåtet
    return areas, tools


def overview(h, u):
    """GET /api/mcp – anslutningar (utan nycklar), verktyg, områden och tjänstens status."""
    with srv.db_lock:
        c = srv.db()
        rows = [_row(r) for r in c.execute("SELECT * FROM mcp_connections ORDER BY revoked_at IS NOT NULL, id")]
    import entra
    es = entra_settings(srv.get_setting)
    ent = {**es, **(entra.endpoints(es["tenant"]) if es["tenant"] else {}), "user_map": user_map(srv.get_setting)}
    with srv.db_lock:   # personalkonton (inte kundinloggningar) som ett Microsoft-konto kan kopplas till – styr vad säljplanen visar
        ent["portal_users"] = [{"id": r[0], "name": r[1] or r[2]} for r in srv.db().execute(
            "SELECT id, display_name, username FROM users WHERE active=1 AND COALESCE(deleted,0)=0 AND COALESCE(customer_number,'')='' ORDER BY COALESCE(display_name, username) COLLATE NOCASE")]
    h.send_json({"tunnel": tunnel_status(), "entra": ent, "connections": rows, "url": url(), "port": port(), "service": service_status(), "autostart": srv.get_setting("mcp_autostart", "0") == "1", "providers": PROVIDERS, "areas": AREAS,
                 "tools": [{"name": t, "area": a} for t, a in TOOL_AREAS.items()], "write_tools": [], "default_areas": DEFAULT_AREAS})


def create(h, u):
    """POST /api/mcp {name, provider, areas?, tools?} – ny anslutning. Nyckeln returneras EN gång."""
    d = h.body()
    name = srv.txt(d, "name", 60)
    prov = str(d.get("provider") or "")
    mode, cli = _auth_fields(d, "key", "")
    if not name:
        raise srv.ApiError(400, "Ge anslutningen ett namn")
    if prov not in PROVIDERS:
        raise srv.ApiError(400, "Okänd AI-tjänst")
    areas, tools = _clean_lists(d)
    tok = new_token()
    with srv.db_lock:
        c = srv.db()
        if mode == "entra" and c.execute("SELECT 1 FROM mcp_connections WHERE oauth_client_id=? AND revoked_at IS NULL", (cli,)).fetchone():
            raise srv.ApiError(400, "Klient-id:t används redan av en annan anslutning")   # granskning 2026-12-08: ett klient-id = en anslutning
        cid = c.execute("INSERT INTO mcp_connections(name, provider, token_hash, token_hint, enabled, areas, tools, created_at, created_by, updated_at, auth_mode, oauth_client_id) VALUES(?,?,?,?,1,?,?,?,?,?,?,?)",
                        (name, prov, token_hash(tok) if mode == "key" else "", tok[-4:] if mode == "key" else "", json.dumps(areas), json.dumps(tools), srv.now(), u["id"], srv.now(), mode, cli)).lastrowid
        c.commit()
        row = _row(_get_conn(c, cid))
    h.send_json({"connection": row, "token": tok if mode == "key" else None, "url": url()}, 201)


def _auth_fields(d, cur_mode, cur_client):
    """Inloggningssätt per anslutning: 'key' (nyckel i header) eller 'entra' (OAuth via Microsoft Entra ID, kräver klient-id)."""
    import entra
    mode = str(d.get("auth_mode") or cur_mode)
    if mode not in ("key", "entra"):
        raise srv.ApiError(400, "Okänt inloggningssätt")
    cli = str(d.get("oauth_client_id", cur_client) or "").strip().lower()
    if mode == "entra" and not entra.GUID.match(cli):
        raise srv.ApiError(400, "Ange appens klient-id (Application (client) ID) från Entra – ett GUID")
    return mode, (cli if mode == "entra" else "")


def update(h, u, cid):
    """PUT /api/mcp/<id> {enabled?, areas?, tools?, name?}"""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        r = _get_conn(c, cid)
        if r["revoked_at"]:
            raise srv.ApiError(400, "Anslutningen är återkallad – skapa en ny")
        cur = _row(r)
        areas, tools = _clean_lists(d, cur["areas"], cur["tools"])
        en = (1 if d.get("enabled") else 0) if "enabled" in d else r["enabled"]
        mode, cli = _auth_fields(d, r["auth_mode"], r["oauth_client_id"])
        if mode == "entra" and cli and c.execute("SELECT 1 FROM mcp_connections WHERE oauth_client_id=? AND id<>? AND revoked_at IS NULL", (cli, r["id"])).fetchone():
            raise srv.ApiError(400, "Klient-id:t används redan av en annan anslutning")
        name = srv.txt(d, "name", 60) if "name" in d else r["name"]
        if not name:
            raise srv.ApiError(400, "Ge anslutningen ett namn")
        c.execute("UPDATE mcp_connections SET name=?, enabled=?, areas=?, tools=?, updated_at=?, auth_mode=?, oauth_client_id=?, token_hash=CASE WHEN ?='entra' THEN '' ELSE token_hash END WHERE id=?",
                  (name, en, json.dumps(areas), json.dumps(tools), srv.now(), mode, cli, mode, r["id"]))
        c.commit()
        h.send_json({"connection": _row(_get_conn(c, cid))})


def rotate(h, u, cid):
    """POST /api/mcp/<id>/nyckel – ny nyckel; den gamla slutar gälla direkt."""
    tok = new_token()
    with srv.db_lock:
        c = srv.db()
        r = _get_conn(c, cid)
        if r["revoked_at"]:
            raise srv.ApiError(400, "Anslutningen är återkallad – skapa en ny")
        if r["auth_mode"] == "entra":
            raise srv.ApiError(400, "Anslutningen loggar in via Microsoft Entra ID – ingen nyckel behövs")
        c.execute("UPDATE mcp_connections SET token_hash=?, token_hint=?, updated_at=? WHERE id=?", (token_hash(tok), tok[-4:], srv.now(), r["id"]))
        c.commit()
        row = _row(_get_conn(c, cid))
    h.send_json({"connection": row, "token": tok, "url": url()})


def revoke(h, u, cid):
    """DELETE /api/mcp/<id> – återkallar anslutningen för gott (nyckeln raderas, loggen sparas)."""
    with srv.db_lock:
        c = srv.db()
        r = _get_conn(c, cid)
        c.execute("UPDATE mcp_connections SET token_hash='', test_hash='', enabled=0, revoked_at=?, updated_at=? WHERE id=?", (srv.now(), srv.now(), r["id"]))
        c.commit()
    h.send_json({"ok": True})


def test(h, u, cid):
    """POST /api/mcp/<id>/test – riktigt anrop till den lokala tjänsten med anslutningens behörigheter (en tillfällig
    testnyckel som gäller i 60 sekunder): initialize + tools/list. Visar vilka verktyg AI-tjänsten skulle se."""
    tok = new_token()
    with srv.db_lock:
        c = srv.db()
        r = _get_conn(c, cid)
        if r["revoked_at"]:
            raise srv.ApiError(400, "Anslutningen är återkallad")
        exp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 60))
        c.execute("UPDATE mcp_connections SET test_hash=?, test_expires=? WHERE id=?", (token_hash(tok), exp, r["id"]))
        c.commit()
    out = {"service": service_status(), "enabled": bool(r["enabled"])}
    try:
        if not out["service"]["running"]:
            out["error"] = "MCP-tjänsten kör inte på den här datorn"
        else:
            t0 = time.time()
            st, ini = _local("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "Portalen-test", "version": "1"}}}, tok)
            st2, tl = _local("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, tok)
            out.update(ok=True, ms=int((time.time() - t0) * 1000), protocol=((ini or {}).get("result") or {}).get("protocolVersion"),
                       tools=[t["name"] for t in ((tl or {}).get("result") or {}).get("tools", [])])
    except urllib.error.HTTPError as e:
        out["error"] = {401: "Nyckeln godtogs inte", 403: "Anslutningen är avstängd eller saknar behörighet"}.get(e.code, f"MCP-tjänsten svarade {e.code}")
    except Exception as e:
        out["error"] = f"Kunde inte nå MCP-tjänsten: {e.__class__.__name__}"
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE mcp_connections SET test_hash='', test_expires=NULL WHERE id=?", (int(cid),))
        c.commit()
    out["ok"] = bool(out.get("ok"))
    h.send_json(out)


def user_map(get):
    """{Microsoft-konto: Portal-användarens id} – vem säljplanen och andra personliga verktyg ska gälla för."""
    try:
        m = json.loads(get("mcp_entra_user_map", "") or "{}")
        return {str(k).lower(): int(v) for k, v in m.items() if str(v).isdigit()}
    except (ValueError, AttributeError):
        return {}


def entra_put(h, u):
    """PUT /api/mcp/entra {tenant, app_id, users} – Entra-katalog, Portalens MCP-app och vilka konton som får ansluta.
    Inga hemligheter sparas här: klienthemligheten skrivs bara in i AI-tjänsten (t.ex. ChatGPT)."""
    import entra
    d = h.body()
    t, a = str(d.get("tenant") or "").strip().lower(), str(d.get("app_id") or "").strip().lower()
    if t and not entra.GUID.match(t):
        raise srv.ApiError(400, "Katalog-id (Directory (tenant) ID) ska vara ett GUID")
    if a and not entra.GUID.match(a):
        raise srv.ApiError(400, "App-id (Application (client) ID) ska vara ett GUID")
    users = [x.strip().lower() for x in str(d.get("users") or "").replace(";", ",").replace("\n", ",").split(",") if x.strip()]
    if any(not re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[a-z]{2,}", x) for x in users) or len(users) > 50:
        raise srv.ApiError(400, "Tillåtna konton ska vara e-postadresser (Microsoft-konton), åtskilda med komma")
    with srv.db_lock:
        c = srv.db()
        old = entra_settings(srv.get_setting)
        um = user_map(srv.get_setting)
        if isinstance(d.get("user_map"), dict):
            ok_ids = {r[0] for r in c.execute("SELECT id FROM users WHERE active=1 AND COALESCE(deleted,0)=0 AND COALESCE(customer_number,'')=''")}
            um = {}
            for k, v in d["user_map"].items():
                k = str(k).strip().lower()
                if k in users and str(v).isdigit() and int(v) in ok_ids:
                    um[k] = int(v)
        um = {k: v for k, v in um.items() if k in users}   # kopplingen följer de tillåtna kontona
        for k, v in (("mcp_entra_tenant", t), ("mcp_entra_app_id", a), ("mcp_entra_users", ", ".join(users)), ("mcp_entra_user_map", json.dumps(um))):
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        # kontots låsta identitet (oid) glöms när kontot tas bort ur listan eller katalogen byts – läggs det till igen låses det på nytt
        if old["tenant"] != t:
            c.execute("DELETE FROM mcp_entra_subjects")
        elif users:
            c.execute("DELETE FROM mcp_entra_subjects WHERE email NOT IN (%s)" % ",".join("?" * len(users)), users)
        else:
            c.execute("DELETE FROM mcp_entra_subjects")
        c.commit()
    h.send_json({"entra": entra_settings(srv.get_setting)})


def service(h, u):
    """POST /api/mcp/tjanst {action: start|stop, autostart?: bool} – starta eller stoppa MCP-tjänsten från Portalen."""
    d = h.body()
    if "autostart" in d:
        with srv.db_lock:
            srv.db().execute("INSERT INTO settings(key,value) VALUES('mcp_autostart',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if d.get("autostart") else "0",))
            srv.db().commit()
    act = d.get("action")
    res = {}
    if act == "start":
        res = start_service()
    elif act == "stop":
        res = stop_service()
    elif act == "restart":
        res = restart_service()
    elif act not in (None, ""):
        raise srv.ApiError(400, "Okänd åtgärd")
    h.send_json({**res, "service": service_status(), "autostart": srv.get_setting("mcp_autostart", "0") == "1"})


def log(h, u):
    """GET /api/mcp/logg?id=<anslutning> – senaste anropen (aldrig frågor, svar eller nycklar)."""
    cid = h.query.get("id")
    with srv.db_lock:
        c = srv.db()
        q, a = "SELECT l.*, c.name conn_name FROM mcp_log l LEFT JOIN mcp_connections c ON c.id=l.conn_id", []
        if cid:
            q += " WHERE l.conn_id=?"
            a.append(int(cid))
        elif h.query.get("nekade"):   # anrop som inte kunde knytas till en anslutning: fel nyckel/token, fel konto, fel klient-id, fel adress
            q += " WHERE l.conn_id IS NULL"
        rows = [dict(r) for r in c.execute(q + " ORDER BY l.id DESC LIMIT 300", a)]
    h.send_json({"rows": rows})


ROUTES = [("GET", r"/api/mcp", overview, ADMIN),
          ("POST", r"/api/mcp", create, ADMIN),
          ("GET", r"/api/mcp/logg", log, ADMIN),
          ("POST", r"/api/mcp/tjanst", service, ADMIN),
          ("PUT", r"/api/mcp/entra", entra_put, ADMIN),
          ("PUT", r"/api/mcp/tunnel", tunnel_api, ADMIN),
          ("POST", r"/api/mcp/tunnel", tunnel_api, ADMIN),
          ("GET", r"/api/mcp/upptackt", discovery_check, ADMIN),
          ("PUT", r"/api/mcp/(\d+)", update, ADMIN),
          ("DELETE", r"/api/mcp/(\d+)", revoke, ADMIN),
          ("POST", r"/api/mcp/(\d+)/nyckel", rotate, ADMIN),
          ("POST", r"/api/mcp/(\d+)/test", test, ADMIN)]
