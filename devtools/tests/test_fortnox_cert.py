"""Fortnox: certifikatfel (CERTIFICATE_VERIFY_FAILED) ger ett begripligt felmeddelande och ett andra försök mot
certifikatlistan i PS_CA_FILE/certifi – men certifikatkontrollen stängs aldrig av.
En låtsas-HTTPS-server på 127.0.0.1 med ett egengjort testcertifikat – inget går ut på internet, ingen Fortnox."""
import json, os, ssl, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SRC)
os.environ["PS_ENV"] = "utveckling"; os.environ["PS_FORTNOX_READ"] = "1"  # utveckling: bara läsning, aldrig skrivning
import fortnox  # noqa: E402

tmp = tempfile.mkdtemp(prefix="fxcert-")
P = lambda n: os.path.join(tmp, n)


def sh(*a):
    subprocess.run(a, check=True, capture_output=True)


for ca in ("ca", "fel"):  # två egna "rotcertifikat": det rätta och ett som inte har signerat servern
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN=Test-CA {ca}",
       "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
       "-keyout", P(ca + ".key"), "-out", P(ca + ".pem"))
open(P("ext.cnf"), "w").write("subjectAltName=DNS:localhost,IP:127.0.0.1\n")
sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", P("srv.key"), "-out", P("srv.csr"))
sh("openssl", "x509", "-req", "-in", P("srv.csr"), "-CA", P("ca.pem"), "-CAkey", P("ca.key"), "-CAcreateserial",
   "-days", "2", "-extfile", P("ext.cnf"), "-out", P("srv.pem"))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        code = 404 if "saknas" in self.path else 200
        raw = json.dumps({"ok": code == 200, "path": self.path}).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


srv = HTTPServer(("127.0.0.1", 0), H)
sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); sctx.load_cert_chain(P("srv.pem"), P("srv.key"))
srv.socket = sctx.wrap_socket(srv.socket, server_side=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"https://localhost:{srv.server_address[1]}"


def call(path="/3/customers"):
    try:
        return fortnox._http("GET", URL + path)
    except fortnox.FortnoxError as e:
        return str(e)


def reset(cafile=None):
    fortnox._ca_ctx[0] = None
    os.environ.pop("PS_CA_FILE", None)
    if cafile:
        os.environ["PS_CA_FILE"] = cafile


chk = {}
reset()
r = call()
chk["okänt certifikat stoppas (ingen data)"] = isinstance(r, str)
chk["felet säger vad man gör: Edge, datum/tid, antivirus"] = isinstance(r, str) and "certifikat kunde inte kontrolleras" in r \
    and "api.fortnox.se" in r and "datum och tid" in r and "antivirus" in r
chk["felet visar Python- och OpenSSL-version för felsökning"] = isinstance(r, str) and "[Python " in r and "OpenSSL" in r
chk["inget andra försök sparas när det misslyckas"] = fortnox._ca_ctx[0] is None

reset(P("fel.pem"))
r = call()
chk["fel certifikatlista i PS_CA_FILE: fortfarande stopp (kontrollen stängs aldrig av)"] = isinstance(r, str) and "certifikat kunde inte kontrolleras" in r

reset(P("ca.pem"))
r = call()
chk["rätt certifikatlista: andra försöket lyckas"] = r == (200, {"ok": True, "path": "/3/customers"})
chk["listan används direkt i nästa anrop"] = fortnox._ca_ctx[0] is not None and call("/3/articles") == (200, {"ok": True, "path": "/3/articles"})
chk["HTTP-fel från servern returneras som vanligt (inte som certifikatfel)"] = call("/3/saknas") == (404, {"ok": False, "path": "/3/saknas"})

reset()
try:
    fortnox._http("GET", "https://127.0.0.1:1/3/customers", timeout=3); r = "OK"
except fortnox.FortnoxError as e:
    r = str(e)
chk["vanligt nätverksfel ger det vanliga meddelandet"] = "Kunde inte nå Fortnox" in r and "certifikat kunde inte" not in r

try:
    fortnox._http("POST", URL + "/3/orders", data=b"{}"); r = "OK"
except fortnox.FortnoxError as e:
    r = str(e)
chk["utvecklingsmiljön skriver fortfarande aldrig till Fortnox"] = "spärrad" in r

code = open(os.path.join(SRC, "fortnox.py"), encoding="utf-8").read()
chk["koden stänger aldrig av certifikatkontrollen"] = "CERT_NONE" not in code and "check_hostname = False" not in code \
    and "_create_unverified_context" not in code

srv.shutdown()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
sys.exit(1 if bad else 0)
