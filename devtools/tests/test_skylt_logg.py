"""Temperaturskylten: fel från Celsiview skrivs i loggen (en gång per nytt fel) med Celsiviews egen förklaring, utan nycklar.
Ingen nätverkstrafik – urlopen ersätts i testet."""
import io, os, sys, urllib.error, urllib.request
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import skylt   # noqa: E402

KEYS = {"sk_app_key": "APPKEY123", "sk_client_key": "", "sk_demo": "", "sk_interval": "60", "sk_base": ""}
class S:
    get_setting = staticmethod(lambda k, d="": KEYS.get(k, d))
skylt.srv = S
chk, seen = {}, []
def boom(code, body):
    def f(req, timeout=0):
        seen.append(dict(req.header_items()))
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body.encode()))
    return f
err = io.StringIO(); old = sys.stderr; sys.stderr = err
try:
    urllib.request.urlopen = boom(401, '{"status":"error","message":"Invalid application key APPKEY123"}')
    skylt.fetch(force=True); skylt.fetch(force=True)
    e1 = skylt._cache["error"]
    urllib.request.urlopen = boom(403, "IP not allowed")
    skylt.fetch(force=True)
    e2 = skylt._cache["error"]
    class R:
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return b'{"locations":[{"zid":"a","name":"Kyl 1","last_value":"3.1"}]}'
    urllib.request.urlopen = lambda req, timeout=0: R()
    skylt.fetch(force=True)
finally:
    sys.stderr = old
log = err.getvalue()
chk["401 visar Celsiviews förklaring i dialogen, utan nyckeln"] = "(401)" in e1 and "Invalid application key" in e1 and "APPKEY123" not in e1
chk["felet skrivs i loggen en gång (inte vid varje hämtning) och säger om Client Key skickades"] = log.count("(401)") == 1 and "Client Key inte skickad" in log and "APPKEY123" not in log
chk["nytt fel (403) loggas också"] = "(403)" in e2 and "IP not allowed" in log
chk["när Celsiview svarar igen loggas det"] = "svarar igen – 1 mätplatser" in log and skylt._cache["error"] == ""
chk["utan Client Key skickas bara X-Application-Key"] = all("X-request-key" not in {k.capitalize() for k in h} and "X-request-nonce" not in {k.capitalize() for k in h} for h in seen)
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(log)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
