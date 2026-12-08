"""AI-gateway – en gemensam väg för alla utgående AI-anrop (Mattias uppdrag 2026-12-08, etapp 1 och 5a).

Alla AI-funktioner i Portalen anropar `insikter._ai_call`, som går hit. Här väljs leverantör (Anthropic, xAI eller OpenAI),
varje anrop loggas (tid, leverantör, modell, funktion, tokens, svarstid, fel – aldrig frågan, svaret eller nyckeln), och
anropen kan stängas av eller begränsas per dygn. Nycklarna läses ur inställningarna på servern och lämnar aldrig servern
på annat sätt än i anropet till respektive leverantör. Inga beräkningar görs av AI – underlaget räknas i Python/SQL.

Inställningar: ai_provider (anthropic|xai|openai), ai_key/ai_model, ai_xkey/ai_xmodel, ai_okey/ai_omodel,
ai_enabled (1/0), ai_daily_max_calls (standard 500; tomt eller 0 = ingen gräns), ai_base/ai_xbase/ai_obase (bara för tester).
"""
import json
import sys
import time
import urllib.error
import urllib.request

srv = None
PROVIDERS = {"anthropic": "Claude (Anthropic)", "xai": "Grok (xAI)", "openai": "OpenAI"}
DAILY_MAX_DEFAULT = 500
SCHEMA = """CREATE TABLE IF NOT EXISTS ai_calls (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', function TEXT NOT NULL DEFAULT '',
  ms INTEGER, ok INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', in_tokens INTEGER, out_tokens INTEGER
);
CREATE INDEX IF NOT EXISTS ai_calls_ts ON ai_calls(ts);"""


def _srv():
    global srv
    if srv is None:
        import insikter
        srv = insikter.srv
    return srv


def _get(k, d=""):
    return _srv().get_setting("ai_" + k, d)


def provider():
    p = _get("provider")
    return p if p in ("xai", "openai") else "anthropic"


def has_key(p=None):
    p = p or provider()
    return bool(_get({"xai": "xkey", "openai": "okey"}.get(p, "key")))


def _table(c):
    c.executescript(SCHEMA)


def _log(prov, model, function, ms, ok, error, usage):
    """Loggar anropet. Loggen får aldrig stoppa ett AI-svar."""
    s = _srv()
    try:
        with s.db_lock:
            c = s.db()
            _table(c)
            c.execute("INSERT INTO ai_calls(ts, provider, model, function, ms, ok, error, in_tokens, out_tokens) VALUES(?,?,?,?,?,?,?,?,?)",
                      (s.now(), prov, model or "", function or "", int(ms), 1 if ok else 0, (error or "")[:300], usage[0], usage[1]))
            c.commit()
    except Exception:
        pass


def usage_today():
    """{calls, failed, in_tokens, out_tokens, limit, enabled} för dagens anrop."""
    s = _srv()
    out = {"calls": 0, "failed": 0, "in_tokens": 0, "out_tokens": 0, "limit": _limit(), "enabled": _get("enabled", "1") != "0"}
    try:
        with s.db_lock:
            c = s.db()
            _table(c)
            r = c.execute("SELECT COUNT(*), SUM(ok=0), COALESCE(SUM(in_tokens),0), COALESCE(SUM(out_tokens),0) FROM ai_calls WHERE ts>=?", (s.now()[:10],)).fetchone()
        out.update(calls=r[0] or 0, failed=r[1] or 0, in_tokens=r[2] or 0, out_tokens=r[3] or 0)
    except Exception:
        pass
    return out


def log_rows(limit=200):
    s = _srv()
    with s.db_lock:
        c = s.db()
        _table(c)
        return [dict(r) for r in c.execute("SELECT ts, provider, model, function, ms, ok, error, in_tokens, out_tokens FROM ai_calls ORDER BY id DESC LIMIT ?", (int(limit),))]


def _limit():
    v = str(_get("daily_max_calls", DAILY_MAX_DEFAULT)).strip()
    try:
        return max(0, int(float(v))) if v else 0
    except ValueError:
        return DAILY_MAX_DEFAULT


def _post(url, headers, body, timeout, name):
    s = _srv()
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={**headers, "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            er = json.loads(e.read())
            msg = er.get("error") if isinstance(er.get("error"), str) else (er.get("error") or {}).get("message", "")
        except Exception:
            msg = ""
        raise s.ApiError(502, f"{name} svarade {e.code}{': ' + str(msg)[:300] if msg else ''}")
    except Exception as e:
        raise s.ApiError(502, f"Kunde inte nå {name}: {e.__class__.__name__}")


def _anthropic(prompt, max_tokens, system):
    s = _srv()
    key, model = _get("key"), _get("model") or "claude-sonnet-5-5"
    d = _post((s.get_setting("ai_base", "") or "https://api.anthropic.com").rstrip("/") + "/v1/messages",
              {"x-api-key": key, "anthropic-version": "2023-06-01"},
              {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]}, 90, "AI-tjänsten")
    u = d.get("usage") or {}
    return "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text").strip(), model, (u.get("input_tokens"), u.get("output_tokens"))


def _xai(prompt, max_tokens, system):
    """Grok via xAI:s API (OpenAI-kompatibelt: POST /v1/chat/completions, Authorization: Bearer)."""
    s = _srv()
    key, model = _get("xkey"), _get("xmodel")
    d = _post((s.get_setting("ai_xbase", "") or "https://api.x.ai").rstrip("/") + "/v1/chat/completions", {"Authorization": "Bearer " + key},
              {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}, 180, "Grok (xAI)")
    u = d.get("usage") or {}
    try:
        return (d["choices"][0]["message"]["content"] or "").strip(), model, (u.get("prompt_tokens"), u.get("completion_tokens"))
    except (KeyError, IndexError, TypeError):
        raise s.ApiError(502, "Grok (xAI) svarade i ett oväntat format")


def _openai(prompt, max_tokens, system):
    """OpenAI via Responses API (POST /v1/responses, Authorization: Bearer; instructions = systemtext, input = frågan).
    max_output_tokens omfattar även modellens resonemang, därför ges lite marginal. Modellnamnet gissas aldrig."""
    s = _srv()
    key, model = _get("okey"), _get("omodel")
    d = _post((s.get_setting("ai_obase", "") or "https://api.openai.com").rstrip("/") + "/v1/responses", {"Authorization": "Bearer " + key},
              {"model": model, "instructions": system, "input": prompt, "max_output_tokens": max(16, int(max_tokens) * 2)}, 180, "OpenAI")
    u = d.get("usage") or {}
    try:
        text = "".join(p.get("text", "") for item in d.get("output") or [] if item.get("type") == "message"
                       for p in item.get("content") or [] if p.get("type") == "output_text").strip()
    except (AttributeError, TypeError):
        text = ""
    if not text:
        why = ((d.get("incomplete_details") or {}).get("reason") or "") if isinstance(d, dict) else ""
        raise s.ApiError(502, "OpenAI svarade utan text" + (f" ({why})" if why else ""))
    return text, model, (u.get("input_tokens"), u.get("output_tokens"))


_IMPL = {"anthropic": _anthropic, "xai": _xai, "openai": _openai}


def _need(prov):
    """Nyckel och modell måste vara inlagda innan något skickas. Modellnamn gissas aldrig för Grok och OpenAI."""
    s = _srv()
    if prov == "xai":
        if not _get("xkey"):
            raise s.ApiError(400, "Ingen xAI-nyckel inlagd – lägg in en API-nyckel för Grok under AI-inställningarna")
        if not _get("xmodel"):
            raise s.ApiError(400, "Ange vilken Grok-modell som ska användas under AI-inställningarna (namnet står i xAI:s konsol)")
    elif prov == "openai":
        if not _get("okey"):
            raise s.ApiError(400, "Ingen OpenAI-nyckel inlagd – lägg in en API-nyckel för OpenAI under AI-inställningarna")
        if not _get("omodel"):
            raise s.ApiError(400, "Ange vilken OpenAI-modell som ska användas under AI-inställningarna (namnet står på platform.openai.com)")
    elif not _get("key"):
        raise s.ApiError(400, "Ingen AI-nyckel inlagd – lägg in en Anthropic API-nyckel under Inställningar")


def _caller():
    """Vilken funktion i Portalen som ber om AI-svaret (modul.funktion) – till loggen."""
    try:
        f = sys._getframe(2)
        for _ in range(6):
            mod = f.f_globals.get("__name__", "")
            if mod not in ("aigw", "insikter") or f.f_code.co_name not in ("call", "_ai_call"):
                return f"{mod}.{f.f_code.co_name}"
            f = f.f_back
    except Exception:
        pass
    return ""


def call(prompt, max_tokens=1400, system=None, function=None, provider_name=None):
    """Skickar frågan till vald leverantör och returnerar svarstexten. Fel blir ApiError med begriplig text."""
    s = _srv()
    function = function or _caller()
    prov = provider_name if provider_name in _IMPL else provider()
    if _get("enabled", "1") == "0":
        raise s.ApiError(503, "AI-funktionerna är avstängda under AI-inställningarna")
    lim = _limit()
    if lim and usage_today()["calls"] >= lim:
        raise s.ApiError(429, f"Dagens gräns för AI-anrop är nådd ({lim} anrop). Gränsen ändras under AI-inställningarna.")
    _need(prov)
    t0 = time.time()
    try:
        text, model, usage = _IMPL[prov](prompt, max_tokens, system)
    except Exception as e:
        _log(prov, "", function, (time.time() - t0) * 1000, False, str(e), (None, None))
        raise
    _log(prov, model, function, (time.time() - t0) * 1000, True, "", usage)
    return text
