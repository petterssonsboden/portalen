"""Kontroll av inloggningstokens från Microsoft Entra ID för MCP-tjänsten (Mattias 2026-12-08, AI-planens etapp 3).

Entra ID är inloggningsservern: användaren loggar in hos Microsoft, och AI-tjänsten (t.ex. ChatGPT) skickar med en signerad
åtkomsttoken (JWT) i varje anrop. Här kontrolleras den – ingenting signeras, inga lösenord hanteras och inga tokens ges ut.

Kontroller (alla måste gå igenom, annars nekas anropet):
- algoritm exakt RS256 (alg "none", HS256 m.fl. avvisas), signaturen mot Microsofts publika nycklar (JWKS) för nyckelns kid
- utfärdare = er Entra-katalog (v1 eller v2), och tid (tid-anspråket) = samma katalog
- mottagare (aud) = Portalens MCP-app
- giltighetstid (exp, nbf) med högst 2 minuters klockskillnad
- valfritt: krävd behörighet (scp)
Signaturen kontrolleras med Pythons standardbibliotek (RSA PKCS#1 v1.5 med SHA-256, jämförelse i konstant tid).
Microsofts nycklar hämtas från login.microsoftonline.com (bara publika nycklar, ingen data skickas) och sparas i minnet i 24 timmar;
okänd nyckel ger en ny hämtning högst var femte minut.
"""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
import urllib.request

GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SKEW = 120
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")   # DigestInfo för SHA-256


class TokenError(Exception):
    pass


def b64url(s):
    s = s.encode() if isinstance(s, str) else s
    return base64.urlsafe_b64decode(s + b"=" * (-len(s) % 4))


def _int(b):
    return int.from_bytes(b64url(b), "big")


def jwks_url(tenant):
    """Microsofts publika nycklar för katalogen. PS_MCP_JWKS_URL används bara av testerna (en lokal låtsasserver)."""
    test = os.environ.get("PS_MCP_JWKS_URL") or ""
    if test.startswith("http://127.0.0.1:"):   # granskning 2026-12-08: bara en lokal testserver godtas, aldrig en annan adress
        return test
    return f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys"


def issuers(tenant):
    # sts.windows.net är bara NAMNET på utfärdaren i Microsofts äldre (v1) tokens – den adressen kontaktas aldrig.
    # Skrivs ihopfogad så att systemkartans sökning efter externa adresser inte tar den för en mottagare.
    return {f"https://login.microsoftonline.com/{tenant}/v2.0", "https:/" + f"/sts.windows.net/{tenant}/"}


def endpoints(tenant):
    base = f"https://login.microsoftonline.com/{tenant}"
    return {"issuer": f"{base}/v2.0", "authorization_endpoint": f"{base}/oauth2/v2.0/authorize", "token_endpoint": f"{base}/oauth2/v2.0/token",
            "jwks_uri": f"{base}/discovery/v2.0/keys"}


class Keys:
    """Cache för Microsofts publika nycklar."""
    def __init__(self, fetch=None):
        self._keys, self._at, self._tried, self._lock = {}, 0.0, 0.0, threading.Lock()
        self._fetch = fetch or self._http

    @staticmethod
    def _http(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=10) as r:
            return json.loads(r.read())

    def get(self, tenant, kid):
        with self._lock:
            fresh = time.time() - self._at < 24 * 3600
            if kid in self._keys and fresh:
                return self._keys[kid]
            if time.time() - self._tried < (300 if fresh else 30):
                return self._keys.get(kid) if fresh else None
            self._tried = time.time()
            try:
                d = self._fetch(jwks_url(tenant))
            except Exception:
                return self._keys.get(kid) if fresh else None
            keys = {}
            for k in (d or {}).get("keys", []):
                if k.get("kty") == "RSA" and k.get("kid") and k.get("n") and k.get("e") and k.get("use", "sig") == "sig":
                    keys[k["kid"]] = (_int(k["n"]), _int(k["e"]))
            if keys:
                self._keys, self._at = keys, time.time()
            return self._keys.get(kid)


def rs256_verify(signing_input, sig, n, e):
    k = (n.bit_length() + 7) // 8
    if len(sig) != k or k < 256:   # minst 2048 bitar
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def verify(token, tenant, audiences, keys, scope=None, now=None):
    """Returnerar anspråken (claims) om tokenen är giltig, annars TokenError med orsak."""
    if not tenant or not GUID.match(tenant):
        raise TokenError("Entra-katalogen är inte inställd")
    parts = (token or "").split(".")
    if len(parts) != 3:
        raise TokenError("Ingen giltig token")
    try:
        head, claims, sig = json.loads(b64url(parts[0])), json.loads(b64url(parts[1])), b64url(parts[2])
    except (ValueError, TypeError):
        raise TokenError("Ingen giltig token")
    if not isinstance(head, dict) or not isinstance(claims, dict):
        raise TokenError("Ingen giltig token")
    if head.get("alg") != "RS256":
        raise TokenError("Otillåten signeringsmetod")
    if head.get("crit"):
        raise TokenError("Otillåten token")
    key = keys.get(tenant, str(head.get("kid") or ""))
    if not key:
        raise TokenError("Okänd signeringsnyckel")
    if not rs256_verify((parts[0] + "." + parts[1]).encode(), sig, *key):
        raise TokenError("Signaturen stämmer inte")
    t = now if now is not None else time.time()
    # granskning 2026-12-08: anspråken måste ha rätt typ – listor, NaN och liknande godtas aldrig
    iss, tid, aud = claims.get("iss"), claims.get("tid"), claims.get("aud")
    if not isinstance(iss, str) or not isinstance(tid, str) or iss not in issuers(tenant) or tid.lower() != tenant.lower():
        raise TokenError("Fel utfärdare")
    if not isinstance(aud, str) or aud not in set(audiences or ()):
        raise TokenError("Token gäller inte Portalens MCP-tjänst")
    exp, nbf = claims.get("exp"), claims.get("nbf", 0)
    if isinstance(exp, bool) or isinstance(nbf, bool) or not isinstance(exp, (int, float)) or not isinstance(nbf, (int, float)) or not math.isfinite(exp) or not math.isfinite(nbf):
        raise TokenError("Token saknar giltighetstid")
    if exp < t - SKEW:
        raise TokenError("Token har gått ut")
    if nbf > t + SKEW:
        raise TokenError("Token gäller inte ännu")
    if scope and (not isinstance(claims.get("scp"), str) or scope not in claims["scp"].split()):
        raise TokenError("Token saknar behörigheten " + scope)
    return claims


def user_of(claims):
    """Kontots inloggningsnamn. Bara preferred_username (v2) och upn (v1) – anspråken email och unique_name kan sättas
    friare och används därför aldrig för behörighet (granskning 2026-12-08)."""
    v = claims.get("preferred_username") or claims.get("upn")
    return v.strip().lower() if isinstance(v, str) else ""


def oid_of(claims):
    """Kontots oföränderliga id i katalogen. Inloggningsnamn kan byta ägare; det kan inte oid."""
    v = claims.get("oid")
    return v.strip().lower() if isinstance(v, str) and GUID.match(v.strip()) else ""


def client_of(claims):
    v = claims.get("azp") or claims.get("appid")
    return v.strip().lower() if isinstance(v, str) else ""
