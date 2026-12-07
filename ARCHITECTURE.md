# ARCHITECTURE – Petterssons 4.0

## Nuläge (verifierat i kodbasen 2026-12-04)
- **Server:** Python 3 standardbibliotek (`server.py`, `ThreadingHTTPServer`), inga externa paket. Kör lokalt på VD:ns arbetsdator.
- **Databas:** SQLite `lager.db` (WAL), en process, global `RLock`. Migreringar körs vid start och är additiva (nya tabeller/kolumner, aldrig DROP).
- **Klient:** vanilla JS SPA (`static/index.html` + modulfiler), inga byggsteg.
- **Moduler:** `fortnox.py` (integration), `recipes.py`, `skylt.py` (Celsiview), `salj.py` (e-posterbjudanden), `insikter.py` (säljanalys, AI), `crm.py` (kundfördelning/klassificering), `kpi.py` (gemensam nyckeltalsmotor + budget), `display.py` (informationsskärmar).
- **Behörigheter:** grupper → behörighetsnycklar, kontroll per route på servern. Admin-gruppen har alla.
- **Bakgrundsjobb:** trådar i serverprocessen: Fortnox-schemaläggare (var 10:e min ordrar, dagligen allt, hämtning vid start, automatisk fortsättning), Celsiview-poller, e-postkö.

## Beslut
| # | Beslut | Varför |
|---|---|---|
| A1 | Fortnox är enda sanningen för kunder, artiklar, prislistor, ordrar, fakturor | Inga dubbla register; B2B-ordrar syns automatiskt |
| A2 | B2B-portalen behålls som kundportal tills ny portal är testad och godkänd (alternativ D → B) | Ingen risk för pågående orderflöde; källkod saknas |
| A3 | All räkning i Python/SQL (`kpi.py`, `insikter.py`), AI bara för resonemang/text | Verifierbara siffror, låga AI-kostnader |
| A4 | Kundansvar i egen tabell med historik; Vår referens = registrerare | Affärsregel §8 |
| A5 | Skärmar läser bara lokal data, kopplas med engångskod → HttpOnly-cookie (SHA-256 i DB) | Ingen hemlighet i URL, återkallbart, minsta åtkomst |
| A6 | Stanna på stdlib + SQLite tills extern publicering | Enkel drift på en PC/VM; SQLite klarar hundratals användare med låg skrivlast |
| A7 | Inför extern portal: separat process/port för kund-API bakom reverse proxy, egen behörighetsmodell, feature flags på servern | Interna funktioner ska aldrig nås från internet |
| A8 | Modulär monolit: modulregister i `modules.py`, av/på spärras i `server.dispatch` (API + sidor). Kärnmoduler kan inte stängas av, planerade kan inte slås på | Nya moduler billiga att lägga till; inga mikrotjänster (se VISION.md) |
| A9 | Ett gemensamt notifieringscenter (`notify.py`) med dedup-nyckel och självstängande kontroller | Inga dubbla notiser eller egna notissystem per modul |
| A10 | Budget: versioner utkast → godkänd → aktiv; bara aktiv version används av skärmar/kpi; aktivering kräver bekräftelse | Budget aktiveras aldrig utan Mattias godkännande |
| A11 | Min arbetsyta = vy på utvecklingscentrets data. Frågor från Claude i `devtools/decisions.json` (repo), svar/beställningar/testresultat i databasen, inkorgsfil `claude-inbox.md` i appens mapp | Koppling till Claude utan nätverksexponering, nycklar eller terminal via webben |
| A12 | Utvecklingsstatus endast från livstecken (`devtools/heartbeat.json`, < 20 min) – annars "Inte aktiv" | Status får inte påstå aktivitet som inte finns |
| A13 | Behörigheter: smala nycklar per funktion (`PERM_DEFS`) + `PERM_IMPLIES` (bred nyckel ger de smala, t.ex. `calls_admin` → `calls_profiles/calls_delivery/calls_import`). 403 byggs av `perm_denied()` och namnger behörigheten. Det som bara Admin får listas i `ADMIN_ONLY` | Mattias sätter allt i Behörighetsöversikten utan kodändring; befintliga grupper fungerar som förut |
| A14 | Omstart efter installation (`restart.py`): appen jämför sina .py-filer med läget vid start, provstartar nya filer i en separat process (kompilering + `import server`) och avslutar sig med kod 3 först när det gått bra – `drift\kor_server.bat` (sätter `PS_SUPERVISED=1`) startar den igen. Ingen omstart utan PS_SUPERVISED, under säkerhetskopiering eller mitt i en skrivning (db_lock hålls till processen avslutas). Läge `rs_mode`: natt (00–05, standard) / tyst (ingen skrivning på 10 min) / av. Ändringen i kor_server.bat är byte-neutral före python-raden så att filen kan bytas medan den körs | Installationer gäller utan Ctrl+C; en trasig installation stoppar aldrig appen |

## Målarkitektur (förslag, kräver godkännande innan drift)
```
Internet ──HTTPS──► reverse proxy (Caddy/nginx, Let's Encrypt)
                     ├── b2b.*  → kundportal-API (bara kundfunktioner, feature flags)   [senare]
                     └── (ingen intern trafik från internet)
Företagsnät/VPN ──► salj.* / admin.* / display.*  → intern app (denna)
                     └── SQLite på serverns disk (aldrig exponerad) + nattlig backup
```
- Fjärråtkomst för säljare: VPN (t.ex. WireGuard/Tailscale) till interna adresser – inte publik exponering.
- Docker: möjligt (en container + volym för databasen) men inte nödvändigt; utvärderas i drift-fasen.
- Byte till PostgreSQL först om skrivlasten från extern portal kräver det.

## B2B-systemet (b2b.petterssonscharkuteri.se) – verifierat utifrån 2026-12-03
Next.js. Kundorder med favoriter/kundvagn/leveransdatum, veckokampanjer, plock/pack, transportörer, artikelregister med prislistor (A, ICA, Coop central, Bodens kommun förskola), kundregister (IFS-nr, Coop-butiksnr, leveransdagar), rapporter (produktionsplan, restorder), skärmar (veckans försäljning, orderdjup, viktiga varor, försäljning per säljare), Fortnox-synk, IMPEX, Slack. **Ej verifierat:** kod, databas, API, hur ordrar märks i Fortnox.
