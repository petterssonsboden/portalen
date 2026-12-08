"""Kontroll av Entra-tokens (entra.py) – enhetstest utan nätverk. Egen RSA-nyckel (ren Python) i stället för Microsofts."""
import base64, hashlib, json, os, random, sys, time
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import entra

_R = random.SystemRandom()


def _prime(bits):
    while True:
        n = _R.getrandbits(bits) | (1 << (bits - 1)) | 1
        if all(n % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47)) and _mr(n):
            return n


def _mr(n, k=24):
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2; s += 1
    for _ in range(k):
        x = pow(_R.randrange(2, n - 2), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def rsa_key(bits=2048):
    e = 65537
    while True:
        p, q = _prime(bits // 2), _prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e and (p * q).bit_length() == bits:
            return p * q, e, pow(e, -1, phi)


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwk(n, e, kid):
    ib = lambda x: x.to_bytes((x.bit_length() + 7) // 8, "big")
    return {"kty": "RSA", "use": "sig", "kid": kid, "n": b64(ib(n)), "e": b64(ib(e))}


def sign(claims, n, d, kid, alg="RS256"):
    h = b64(json.dumps({"alg": alg, "typ": "JWT", "kid": kid}).encode()); p = b64(json.dumps(claims).encode())
    si = (h + "." + p).encode(); k = (n.bit_length() + 7) // 8
    t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(si).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return h + "." + p + "." + b64(pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big"))


if __name__ == "__main__":
    TEN, APP = "11111111-2222-3333-4444-555555555555", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    n, e, d = rsa_key(); n2, e2, d2 = rsa_key()
    calls = []
    keys = entra.Keys(fetch=lambda url: (calls.append(url), {"keys": [jwk(n, e, "k1")]})[1])
    now = time.time()
    base = {"iss": f"https://login.microsoftonline.com/{TEN}/v2.0", "tid": TEN, "aud": APP, "exp": now + 3600, "nbf": now - 10, "scp": "mcp.read",
            "preferred_username": "Mattias@Exempel.se", "oid": "0a0a0a0a-1111-2222-3333-444444444444", "azp": "cccccccc-0000-0000-0000-000000000001"}
    V = lambda tok, **kw: entra.verify(tok, TEN, [APP, f"api://{APP}"], keys, scope=kw.get("scope", "mcp.read"))
    def bad(tok, why):
        try:
            V(tok); return False
        except entra.TokenError as x:
            return why in str(x)
    chk = {}
    c = V(sign(base, n, d, "k1"))
    chk["giltig token från katalogen godtas; användare och klient läses ut"] = entra.user_of(c) == "mattias@exempel.se" and entra.client_of(c) == "cccccccc-0000-0000-0000-000000000001"
    chk["Microsofts nycklar hämtas från login.microsoftonline.com för katalogen"] = calls and calls[0] == f"https://login.microsoftonline.com/{TEN}/discovery/v2.0/keys"
    chk["v1-token (sts.windows.net) och mottagare api://… godtas också"] = bool(V(sign({**base, "iss": f"https://sts.windows.net/{TEN}/", "aud": f"api://{APP}"}, n, d, "k1")))
    chk["fel nyckel: signaturen stämmer inte"] = bad(sign(base, n2, d2, "k1"), "Signaturen")
    tok = sign(base, n, d, "k1"); h, p, s = tok.split(".")
    chk["ändrat innehåll med originalsignaturen nekas"] = bad(h + "." + b64(json.dumps({**base, "preferred_username": "annan@exempel.se"}).encode()) + "." + s, "Signaturen")
    chk["alg none nekas"] = bad(b64(json.dumps({"alg": "none", "kid": "k1"}).encode()) + "." + p + ".", "signeringsmetod")
    chk["HS256 (signerat med den publika nyckeln som hemlighet) nekas"] = bad(sign(base, n, d, "k1", alg="HS256"), "signeringsmetod")
    chk["okänd nyckel nekas (ny hämtning högst var 5:e minut)"] = bad(sign(base, n, d, "okand"), "Okänd signeringsnyckel") and len(calls) == 1
    chk["annan katalog (utfärdare) nekas"] = bad(sign({**base, "iss": "https://login.microsoftonline.com/99999999-2222-3333-4444-555555555555/v2.0"}, n, d, "k1"), "utfärdare")
    chk["rätt utfärdare men annan tid nekas"] = bad(sign({**base, "tid": "99999999-2222-3333-4444-555555555555"}, n, d, "k1"), "utfärdare")
    chk["token för en annan app (mottagare) nekas"] = bad(sign({**base, "aud": "00000003-0000-0000-c000-000000000000"}, n, d, "k1"), "gäller inte Portalens")
    chk["utgången token nekas"] = bad(sign({**base, "exp": now - 600}, n, d, "k1"), "gått ut")
    chk["token som inte gäller ännu nekas"] = bad(sign({**base, "nbf": now + 600}, n, d, "k1"), "inte ännu")
    chk["token utan giltighetstid nekas"] = bad(sign({k: v for k, v in base.items() if k != "exp"}, n, d, "k1"), "giltighetstid")
    chk["token utan behörigheten mcp.read nekas"] = bad(sign({**base, "scp": "User.Read"}, n, d, "k1"), "behörigheten")
    chk["skräp och fel antal delar nekas"] = bad("abc", "Ingen giltig") and bad("a.b.c", "Ingen giltig") and bad("", "Ingen giltig")
    try:
        entra.verify(sign(base, n, d, "k1"), "", [APP], keys); chk["utan inställd katalog nekas allt"] = False
    except entra.TokenError:
        chk["utan inställd katalog nekas allt"] = True
    small_n, small_e, small_d = rsa_key(1024)
    k2 = entra.Keys(fetch=lambda url: {"keys": [jwk(small_n, small_e, "s1")]})
    try:
        entra.verify(sign(base, small_n, small_d, "s1"), TEN, [APP], k2); chk["nycklar kortare än 2048 bitar godtas inte"] = False
    except entra.TokenError:
        chk["nycklar kortare än 2048 bitar godtas inte"] = True
    # granskningen 2026-12-08
    chk["granskning: mottagare eller utfärdare som lista nekas utan krasch"] = bad(sign({**base, "aud": [APP]}, n, d, "k1"), "gäller inte Portalens") and bad(sign({**base, "iss": [base["iss"]]}, n, d, "k1"), "utfärdare")
    nan_tok = sign(base, n, d, "k1")
    hh, pp, _ = nan_tok.split("."); pj = json.dumps(base).replace(str(base["exp"]), "NaN")
    def raw_sign(payload_json):
        h_ = b64(json.dumps({"alg": "RS256", "kid": "k1"}).encode()); p_ = b64(payload_json.encode()); si = (h_ + "." + p_).encode(); k_ = (n.bit_length() + 7) // 8
        t_ = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(si).digest(); em = b"\x00\x01" + b"\xff" * (k_ - len(t_) - 3) + b"\x00" + t_
        return h_ + "." + p_ + "." + b64(pow(int.from_bytes(em, "big"), d, n).to_bytes(k_, "big"))
    chk["granskning: giltighetstid NaN, sträng eller true nekas"] = "NaN" in pj and bad(raw_sign(pj), "giltighetstid") and bad(sign({**base, "exp": "9999999999"}, n, d, "k1"), "giltighetstid") and bad(sign({**base, "exp": True}, n, d, "k1"), "giltighetstid")
    chk["granskning: behörighet som lista nekas"] = bad(sign({**base, "scp": ["mcp.read"]}, n, d, "k1"), "behörigheten")
    chk["granskning: ID-token (utan scp) för samma app nekas"] = bad(sign({k: v for k, v in base.items() if k != "scp"}, n, d, "k1"), "behörigheten")
    chk["granskning: kontot läses bara ur preferred_username/upn – aldrig ur email eller unique_name"] = entra.user_of({"email": "a@b.se", "unique_name": "a@b.se"}) == "" and entra.user_of({"upn": "A@B.se"}) == "a@b.se" and entra.user_of({"preferred_username": ["a@b.se"]}) == ""
    chk["granskning: konto-id (oid) måste vara ett GUID"] = entra.oid_of(base) == "0a0a0a0a-1111-2222-3333-444444444444" and entra.oid_of({"oid": "x"}) == "" and entra.oid_of({}) == ""
    os.environ["PS_MCP_JWKS_URL"] = "https://ond.example/keys"
    chk["granskning: nyckeladressen går bara att styra om till en lokal testserver"] = entra.jwks_url(TEN).startswith("https://login.microsoftonline.com/")
    os.environ["PS_MCP_JWKS_URL"] = "http://127.0.0.1:1/keys"; chk["…lokal testadress godtas"] = entra.jwks_url(TEN) == "http://127.0.0.1:1/keys"; del os.environ["PS_MCP_JWKS_URL"]
    src = open(os.path.join(SRC, "entra.py"), encoding="utf-8").read()
    chk["signaturen jämförs i konstant tid och inget signeras i Portalen"] = "hmac.compare_digest" in src and "def sign" not in src
    bad_ = [k for k, v in chk.items() if not v]
    for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
    print("RESULTAT:", "OK" if not bad_ else "FEL")
    raise SystemExit(1 if bad_ else 0)
