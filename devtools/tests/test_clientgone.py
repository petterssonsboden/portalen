"""Loggbrus: när webbläsaren stänger anslutningen innan svaret skickats (WinError 10053 på Windows)
ska app.log få EN rad – inga tracebacks och inget falskt "500". Riktiga fel ska fortfarande ge traceback och 500.
Kör: python devtools/tests/test_clientgone.py  (egen kopia av appen och egen databas – rör aldrig produktionen)."""
import io, os, shutil, socket, struct, subprocess, sys, tempfile, time, urllib.request

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHK = {}


def check(name, v, extra=""):
    CHK[name] = bool(v)
    print(("  ✓ " if v else "  ✗ ") + name + (f" – {extra}" if extra and not v else ""))


# ---------------------------------------------------------------- 1. deterministiskt: falsk anslutning
UNIT = r'''
import io, os, sys, json
sys.path.insert(0, os.getcwd())
os.environ["LAGER_DB"] = os.path.join(os.getcwd(), "lager.db")
import server
server.init_db()

class Sock:
    """Falsk anslutning: läser en färdig förfrågan, skrivning kastar valt fel efter `ok` lyckade skrivningar."""
    def __init__(self, req, exc, ok=0):
        self.req, self.exc, self.ok, self.sent = req, exc, ok, b""
    def makefile(self, mode, *a, **k):
        return io.BytesIO(self.req)
    def sendall(self, b):
        if self.exc and self.ok <= 0:
            raise self.exc
        self.ok -= 1
        self.sent += bytes(b)
    def settimeout(self, t): pass
    def setsockopt(self, *a): pass
    def shutdown(self, *a): pass
    def close(self): pass

class Srv: pass

def run(path, exc, ok=0, method="GET"):
    req = f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode()
    s = Sock(req, exc, ok)
    err = io.StringIO(); old = sys.stderr; sys.stderr = err
    raised = None
    try:
        server.Handler(s, ("127.0.0.1", 50000), Srv())
    except BaseException as e:
        raised = repr(e)
    finally:
        sys.stderr = old
    return {"log": err.getvalue(), "raised": raised, "sent": s.sent.decode("latin-1")}

out = {}
out["abort_api"] = run("/api/display/dold", ConnectionAbortedError(10053, "En etablerad anslutning avbröts"))
out["abort_api_body"] = run("/api/display/dold", ConnectionAbortedError(10053, "avbröts"), ok=1)
out["reset_static"] = run("/index.html", ConnectionResetError(104, "reset"), ok=1)
out["pipe_404"] = run("/api/finns-inte", BrokenPipeError(32, "pipe"))
out["ok_api"] = run("/api/display/dold", None)
# riktigt fel i en rutt ska fortfarande synas
orig = server.ROUTES[:]
def boom(h, u): raise ValueError("testfel")
server.ROUTES.insert(0, ("GET", r"/api/testfel", boom, None))
out["real_error"] = run("/api/testfel", None)
# riktigt fel och sedan avbruten anslutning när 500-svaret skickas
out["real_error_gone"] = run("/api/testfel", ConnectionAbortedError(10053, "avbröts"))
server.ROUTES[:] = orig
print("JSON:" + json.dumps(out))
'''


def unit(tmp):
    print("1. Falsk anslutning (deterministiskt)")
    d = os.path.join(tmp, "unit")
    shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "logs", "backup"))
    r = subprocess.run([sys.executable, "-c", UNIT], cwd=d, capture_output=True, text=True, timeout=300,
                       env=dict(os.environ, PS_ENV="utveckling"))
    line = [l for l in r.stdout.splitlines() if l.startswith("JSON:")]
    if not line:
        check("enhetstestet körde", False, (r.stdout + r.stderr)[-800:])
        return
    import json
    o = json.loads(line[0][5:])
    gone = "webbläsaren stängde anslutningen"
    for k, label in (("abort_api", "avbrott innan rubrikerna skickats (WinError 10053)"),
                     ("abort_api_body", "avbrott mitt i svaret (/api/display/dold som i loggen 17:23)"),
                     ("reset_static", "avbrott när en sida (index.html) skickas"),
                     ("pipe_404", "avbrott när ett felsvar (404) skickas")):
        x = o[k]
        check(f"{label}: en rad i loggen, ingen traceback, inget 500",
              x["raised"] is None and "Traceback" not in x["log"] and '" 500 ' not in x["log"]
              and x["log"].count(gone) == 1, x)
    check("raden säger vilken adress det gällde", "GET /api/display/dold" in o["abort_api"]["log"])
    check("vanligt anrop fungerar som förut (200, JSON, ingen avbrottsrad)",
          o["ok_api"]["sent"].startswith("HTTP/1.0 200") or o["ok_api"]["sent"].startswith("HTTP/1.1 200"))
    check("…och ger ingen avbrottsrad", gone not in o["ok_api"]["log"])
    re_ = o["real_error"]
    check("riktigt fel i appen ger fortfarande traceback och 500",
          "Traceback" in re_["log"] and "ValueError: testfel" in re_["log"] and " 500 " in re_["sent"].split("\r\n")[0] + " ")
    rg = o["real_error_gone"]
    check("riktigt fel + avbruten anslutning: traceback för felet, en avbrottsrad, ingen andra traceback",
          rg["raised"] is None and rg["log"].count("Traceback") == 1 and "ValueError: testfel" in rg["log"] and rg["log"].count(gone) == 1, rg)


# ---------------------------------------------------------------- 2. riktig server, klienten slår igen anslutningen
def live(tmp):
    print("2. Riktig server – klienten stänger anslutningen direkt (RST)")
    d = os.path.join(tmp, "live")
    shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "logs", "backup"))
    # en stor sida så att svaret inte ryms i sändbufferten och skrivningen faktiskt misslyckas
    with open(os.path.join(d, "static", "stor-testsida.html"), "w") as f:
        f.write("<p>" + "x" * 30_000_000 + "</p>")
    port = 8131
    logp = os.path.join(d, "server.log")
    p = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=d, stdout=open(logp, "w"),
                         stderr=subprocess.STDOUT, env=dict(os.environ, PS_ENV="utveckling"))
    try:
        for _ in range(60):
            time.sleep(.5)
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2); break
            except Exception:
                if p.poll() is not None: break
        for path in ("/stor-testsida.html", "/stor-testsida.html", "/api/display/dold"):
            s = socket.create_connection(("127.0.0.1", port))
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
            time.sleep(.3)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # RST som när fliken stängs
            s.close()
            time.sleep(.5)
        time.sleep(1)
        check("servern svarar fortfarande efter avbrotten", urllib.request.urlopen(f"http://127.0.0.1:{port}/api/display/dold", timeout=5).status == 200)
    finally:
        p.terminate(); p.wait(10)
    log = open(logp, encoding="utf-8", errors="replace").read()
    check("loggen har ingen traceback för avbrutna anslutningar", "Traceback" not in log and "Exception occurred during processing" not in log, log[-1500:])
    check("loggen har inget '500' för avbrutna anslutningar", '" 500 ' not in log)
    check("avbrottet syns som en rad", "webbläsaren stängde anslutningen" in log, log[-800:])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ps-gone-") as tmp:
        unit(tmp)
        live(tmp)
    bad = [k for k, v in CHK.items() if not v]
    print(f"{len(CHK) - len(bad)}/{len(CHK)} OK")
    print("RESULTAT:", "OK" if not bad else "FEL")
    raise SystemExit(1 if bad else 0)
