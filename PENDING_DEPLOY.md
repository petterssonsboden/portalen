# Installationer i produktionen

**Kontrollerad driftsättning gäller från 2026-12-08** (Mattias beslut, se CLAUDE.md "Kontrollerad driftsättning"). Färdigtestade ändringar
installeras inte längre direkt: de står under "Väntar på installation" tills Mattias har godkänt dem. Varje post ska ha vad, varför, berörda
moduler, testresultat, risk, databaspåverkan och återställning. Gamla versioner sparas i `kod-backup\<datum_tid>\` vid installation.
(2026-12-04 till 2026-12-08 installerades färdigtestade ändringar direkt.)
Python-ändringar gäller efter omstart av appen; sidor direkt.

## Väntar på installation

## Installerat 2026-12-08 15:20 (Mattias i chatten: "jag godkänner installationen") – starta om appen

Gamla versioner i `kod-backup\2026-12-08_1520\`. Säkerhetsgranskad (Fable) före installation; hela testsviten 46/46 grön. Inloggningen gör ingenting förrän Entra-uppgifterna fylls i.

### Inloggning via Microsoft Entra ID (OAuth) till MCP-tjänsten (chatten 2026-12-08 14:55) – GODKÄND 15:16, säkerhetsgranskad
- **Vad:** Nytt `entra.py` (kontroll av Entra-tokens), inloggningssättet Entra per MCP-anslutning, tillåtna konton, OAuth-upptäckt i MCP-tjänsten, Entra-ruta och ChatGPT-guide på sidan MCP-anslutningar.
- **Varför:** ChatGPT kräver OAuth. Mattias godkände Entra ID och den nya externa adressen för utveckling 2026-12-08 14:33.
- **Filer:** `entra.py` (ny), `mcp.py`, `mcpserver.py`, `static/mcp.html`, `sysmap.py`, `devtools/tests/test_entra.py` (ny), `devtools/tests/test_mcp.py`, `devtools/tests/test_sysmap.py`, `devtools/run_tests.py`.
- **Påverkar:** bara MCP-modulen. Nyckelinloggningen (Claude Code) fungerar som förut. Inga andra moduler, inga Fortnox-anrop.
- **Databas:** additiva kolumner (`auth_mode`, `oauth_client_id`, `subject`).
- **Extern adress:** `login.microsoftonline.com` – bara hämtning av Microsofts publika nycklar, och bara när någon försöker logga in via Entra. Kräver Mattias godkännande för produktionen.
- **Risk:** egenskriven signaturkontroll – därför oberoende granskning (Fable) innan ChatGPT ansluts. Ingen exponering: tjänsten är fortfarande bara 127.0.0.1.
- **Återställning:** återställ filerna från kod-backup; kolumnerna kan ligga kvar.
- **Test:** `test_entra.py` 19/19, `test_mcp.py` med Entra-scenarier, `run_tests.py` 46/46.

## Installerat 2026-12-08 14:05 (Mattias i chatten: "Installera i produktionen") – starta om appen

Gamla versioner i `kod-backup\2026-12-08_1405\`. Produktionens filer jämförda med utgångsläget före ändringen; hela testsviten 45/45 grön. MCP-tjänsten (`python mcpserver.py`) startas inte automatiskt.

### MCP-tjänst och MCP-anslutningar – steg 1, bara läsning (chatten 2026-12-08 13:55) – GODKÄND 14:02
- **Vad:** Ny egen process `mcpserver.py` (Portalens MCP-tjänst) som bara lyssnar på 127.0.0.1:8765, bara har läsverktyg (status, dokumentation, försäljning per period/kedja, toppartiklar, kampanjvecka) och läser databasen skrivskyddat. Ny sida Systemadministration → AI → **MCP-anslutningar** (`/admin/mcp`, `mcp.py`): en anslutning per AI-tjänst med egen nyckel (visas en gång, sparas som sha256), egna kunskapsområden och verktyg, logg, antal anrop, senaste fel, Testa anslutning, stäng av, ny nyckel, återkalla, installationsguide per AI-tjänst.
- **Varför:** Mattias godkände steg 1 (ChatGPT, leverantörsoberoende MCP-server, läsbehörighet) 2026-12-08 13:03.
- **Filer:** `mcp.py` (ny), `mcpserver.py` (ny), `static/mcp.html` (ny), `server.py` (import/init/rutter/sidadress), `devcenter.py`, `sysmap.py`, `static/ps-nav.js`, `static/systemadmin.html`, `devtools/tests/test_mcp.py` (ny), `devtools/run_tests.py`.
- **Databas:** nya tabeller `mcp_connections` och `mcp_log` (additiva). Inga Fortnox-anrop. Inga externa adresser.
- **Risk:** ny inkommande tjänst (lokal). Startas inte automatiskt – `python mcpserver.py` måste köras för hand eller läggas in i driften efter godkännande. Ingen publik exponering, ingen port öppnas, ingen DNS ändras.
- **Kvar före ChatGPT:** OAuth (ChatGPT använder OAuth; tjänsten har nu nyckel i header), OpenAI:s tunnel-client på servern (kräver godkännande), kontroll av arbetsytans plan.
- **Återställning:** ta bort de nya filerna och återställ de ändrade från `kod-backup`; tabellerna kan ligga kvar.
- **Test:** `test_mcp.py` 40 kontroller (behörighet per anslutning, nyckel, avstängning, återkallelse, DNS-rebinding, skrivskydd, inga kontaktuppgifter eller nycklar i svar, logg, Portalen opåverkad när tjänsten stoppas). `run_tests.py` 45/45 grönt.

Inget just nu.

## Installerat 2026-12-08 13:25 (Mattias i chatten: "Nu när vi inte skriver i Fortnox så kan vi driftsätta direkt") – starta om appen

Gamla versioner i `kod-backup\2026-12-08_1325\`. Avstämt mot produktionen (utvecklingskopian = produktionen + ändringen), hela testsviten 44/44 grön.

### Säljaraktiviteten framhäver kampanjordrar (chatten 2026-12-08 11:10)
- **Vad:** Fliken Säljaraktivitet i ringlistan och skärmvyn Säljaraktivitet lyfter fram kampanjordrarna (raden KORDER): grönt kort först, kampanjkolumn direkt efter säljaren, säljarna i ordning efter veckans kampanjordrar, andel av ordervärdet.
- **Varför:** Mattias i chatten: "Säljaktiviteten ska framhäva kampanjordrar".
- **Filer:** `saljaktivitet.py`, `static/ringlista.html`, `static/display.html`, `devtools/tests/test_saljaktivitet.py` (+ status: `features.json`, `CHANGELOG.md`, `devtools/activity.json`, `devtools/session.json`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Inga Fortnox-anrop.
- **Efter installation:** sidorna gäller direkt; `saljaktivitet.py` (ordningen och andelen) efter "Starta om nu".
- **Test:** `run_tests.py` 44/44 grönt med Aktuell_Ringlista.xlsx. Skärmbilder kontrollerade (fliken och skärmen 1920×1080, inget utanför).

## Installerat 2026-12-08 07:30 (Mattias i chatten: "Uppdatera") – starta om appen

Gamla versioner i `kod-backup\2026-12-08_0730\`. Produktionens filer jämfördes först med utvecklingskopian – inga ändringar gjorda direkt i produktionen hittades. Hela testsviten 42/42 grön före installation.

### Avstämning efter Fortnox-avbrott på plocklistan (nattpass 2026-12-08 06:45)
- **Vad:** Ny ruta "Avstämning efter avbrott" överst på `/plocklista`. Plocklistor som visas medan Fortnox inte nås sparas (en bild per avgångsdag och avbrott). När Fortnox svarar och ordrarna hämtats jämförs bilden med kopian: ny order, ändrad rad (före → nu), makulerad, flyttad, raderna saknades. Knapp "Markera som genomgången".
- **Varför:** Uppgift fd-reconcile i "Arbeta vidare när Fortnox är nere" – efter ett avbrott ska det synas vad som ska ses över för hand. "Skickat i kapp" kommer först med orderkön (fd-queue, kräver godkännande).
- **Filer:** `plock.py`, `static/plocklista.html`, `sysmap.py`, `devtools/tests/test_plock.py` (+ status: `features.json`, `devtools/build_status.py`, `devtools/decisions.json` (ny fråga d-label), `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ny tabell `fd_pick_snap` (additiv, skapas vid start och vid behov). Inga Fortnox-anrop.
- **Efter installation:** omstart. Bygger på två väntande poster: "Plocklista ur Portalens kopia" (plock.py, plocklista.html) och "Fortnox nås inte" (avbrottsläget i fortnox.py) – installera dem tillsammans.
- **Test:** `test_plock.py` 49/49, `run_tests.py` 42/42 grönt med Aktuell_Ringlista.xlsx (starttest med ny och äldre databas). Skärmbilder kontrollerade: väntar på Fortnox, skillnader.

### Plocklista ur Portalens kopia – fungerar när Fortnox är nere (nattpass 2026-12-08 03:40)
- **Vad:** Ny sida `/plocklista` (☰ Meny → Lager → Plocklista, knapp i Kontrollcenter). Plocklista per avgångsdag ur Portalens egen kopia av ordrarna, per leveranssätt: per order med bockrutor, eller summa per artikel (per leveranssätt och för hela dagen). KORDER plockas inte, emballage räknas inte, textrader blir meddelanden, order utan hämtade rader listas för sig, inga priser. Visar när kopian hämtades och den röda Fortnox-varningen. Länk till befintlig följesedel per order.
- **Varför:** Uppgift fd-pick i "Arbeta vidare när Fortnox är nere" (Mattias 2026-12-07). Följesedeln fanns redan ur kopian; plocklistan saknades.
- **Filer:** `plock.py` (ny), `static/plocklista.html` (ny), `server.py` (import/init/rutt/sidadress), `sysmap.py`, `static/ps-nav.js`, `static/control.html`, `devtools/tests/test_plock.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Inga Fortnox-anrop.
- **Efter installation:** omstart (server.py/plock.py/sysmap.py). Installera gärna tillsammans med "Fortnox nås inte" nedan – den röda varningen på plocklistan kommer från den ändringen (utan den visas bara tiden för senaste hämtningen).
- **Test:** `test_plock.py` 29/29, `run_tests.py` 42/42 grönt med Aktuell_Ringlista.xlsx. Skärmbilder kontrollerade: dator, mobil (390 px, ingen sidledsrullning), utskrift, Fortnox nere.

### Fortnox nås inte – varning på sidor och skärmar (nattpass 2026-12-08 01:00)
- **Vad:** Röd remsa överst på alla sidor med statusraden och på informationsskärmarna när Fortnox inte går att nå: sedan när, och hur gamla siffrorna är. Statusradens lampa 1 och 2 blir röda. Varningen kommer efter två misslyckade försök i rad eller 10 minuter och försvinner så fort Fortnox svarar. Registreras i `fortnox._http` – inga extra anrop till Fortnox.
- **Varför:** Önskat av Mattias 2026-12-07 ("Arbeta vidare när Fortnox är nere", uppgift fd-warn – "kan byggas direkt"). I produktionen 2026-12-07 12:15–13:13 gick Fortnox inte att nå (certifikatfel); statusraden visade bara gult och "Senast hämtat" såg färskt ut fast inget hämtats.
- **Filer:** `fortnox.py`, `systatus.py`, `display.py`, `static/ps-status.js`, `static/display.html`, `devtools/tests/test_fortnox_down.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (nya nycklar `fx_down_since`, `fx_down_count`, `fx_down_reason`, `fx_data_ok` i befintliga tabellen settings).
- **Efter installation:** starta om appen (Drift → Starta om nu). Sidorna gäller direkt men visar inget nytt förrän servern startats om. `static/ps-status.js` och `static/display.html` innehåller också de väntande ändringarna för utloggad flik ovan – installera dem tillsammans.
- **Test:** `run_tests.py` TESTRESULTAT med Aktuell_Ringlista.xlsx. test_fortnox_down.py 35/35: ett enstaka fel ger ingen varning, två fel i rad ger varning räknad från första felet, texten visar sedan när och siffrornas ålder (min/tim/dygn), läget finns kvar efter omstart, 503 = driftstörning, svar (även 404) tar bort varningen direkt, svar utan data ändrar inte siffrornas tid, ett 10 min gammalt fel ger varning, utvecklingsmiljöns spärr räknas inte, frånkopplad Fortnox ger ingen sådan varning; testserver: statusraden lampa 1 och 2 röda, inga feldetaljer i svaret, remsan i appen och på ringlistan, täcker inte sidhuvudet, Dölj fungerar och håller i fliken, skärmdata + röd remsa på skärmen som inte täcker loggan/klockan, mobil ryms i bredden, inga JavaScript-fel, och när Fortnox nås igen: ingen remsa och inget i skärmdata. Skärmbilder (dator, mobil, skärm) kontrollerade.
- **Obs:** nattpasset installerar inte programkod – säg till i chatten.

### Utloggad flik – visar inloggningen och slutar fråga servern (nattpass 2026-12-07 21:55)
- **Vad:** När inloggningen gått ut medan en flik står öppen visar appen inloggningen med "Inloggningen har gått ut – logga in igen." (ny funktion `sessionGone()` i `index.html`; även `api()` använder den). Fortnox-indikatorn och notiserna frågar inte servern medan man är utloggad; Fortnox-hämtningens förlopp (`fortnox.js`) slutar. Statusraden (`ps-status.js`, alla sidor) frågar var 5:e minut i stället för varje minut när svaret är 401/403, och direkt när fönstret får fokus. Skärmförhandsgranskning: `display.py` svarar 401 "Inloggningen har gått ut – logga in i Portalen igen" när ingen är inloggad (förut 403 "kräver behörigheten Skärmar"); `display.html` visar det på den gula FÖRHANDSGRANSKNING-etiketten och frågar var 5:e minut. Kioskskärmarna (utan preview) är oförändrade.
- **Varför:** `logs\app.log` i produktionen 2026-12-07: från 20:57 (12 timmar efter inloggningen kl ~08:57) frågade öppna flikar på servern-PC:n (127.0.0.1) ca 800 gånger i timmen och fick 401 (`/api/fortnox/progress` 581, `/api/notiser` 122, `/api/systemstatus` 116) och 403 (`/api/display/data?preview=1` och `?preview=8`, 41 vardera). Sidan visade inte att inloggningen gått ut, och skärmförhandsgranskningen visade gammal data.
- **Filer:** `static/index.html`, `static/ps-status.js`, `static/fortnox.js`, `static/display.html`, `display.py`, `devtools/tests/test_sessiongone.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Efter installation:** sidorna gäller direkt (ladda om fliken), `display.py` efter omstart. Obs: produktionens `static/index.html` har redan Fortnox-ändringen ovan (invalid_scope) som väntar – utvecklingsmappens `index.html` innehåller båda, så installera dem tillsammans.
- **Test:** `run_tests.py` 39/39 grönt med Aktuell_Ringlista.xlsx. test_sessiongone.py 17/17: inloggad – allt som förut; sessionen tas bort på servern → inom 17 s visas inloggningen med förklaringen; därefter inga anrop till Fortnox-indikatorn eller notiserna på 20 s; förhandsgranskningen svarar 401, säger att inloggningen gått ut och frågar inte om på 8 s; ny inloggning → meddelandet borta, indikator, notiser och förhandsgranskning fungerar igen; statusraden utan inloggning frågar inte på 2 min, frågar efter 5 min och direkt vid fokus; inga JS-fel. Baslinjen (före ändringen) gav 8/17. Skärmbilder av inloggningen (dator och mobil) och förhandsgranskningen kontrollerade.
- **Obs:** produktionens `display.html`, `display.py` och `ps-status.js` var identiska med utvecklingsmappens när passet började; `index.html` skilde sig bara med den väntande Fortnox-ändringen. Nattpasset installerar inte programkod – säg till i chatten.

### Loggbrus – avbrutna anslutningar ger en rad i loggen (nattpass 2026-12-07 18:50)
- **Vad:** `server.py`: när webbläsaren/skärmen stänger anslutningen innan svaret skickats (`ConnectionAbortedError` WinError 10053, `ConnectionResetError`, `BrokenPipeError`) loggas en rad med metod och adress. Inga tracebacks, inget försök att skicka ett 500-svar till en anslutning som redan är stängd. Gäller API, sidor och felsvar. Riktiga fel i appen ger fortfarande traceback och 500.
- **Varför:** `logs\app.log` i produktionen 2026-12-07: alla 15 "500" i dag (t.ex. /api/display/data 16:17, /api/systemstatus 16:18, 3× /api/display/dold 17:23) var avbrutna anslutningar, inte fel i appen. Varje avbrott gav 2–3 tracebacks som blandades ihop i loggen – det gör riktiga fel svåra att hitta.
- **Filer:** `server.py`, `devtools/tests/test_clientgone.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Efter installation:** gäller efter omstart (Drift → Starta om nu). Ingen sida ändrad.
- **Test:** `run_tests.py` 36/36 grönt med Aktuell_Ringlista.xlsx. test_clientgone.py 13/13: avbrott före rubrikerna, mitt i svaret, när en sida skickas och när ett 404 skickas ger exakt en rad och ingen traceback; raden visar adressen; vanliga anrop som förut; ett riktigt fel ger fortfarande traceback + 500; riktigt fel + avbrott ger en traceback och en rad; riktig server där klienten slår igen anslutningen (RST) – inga tracebacks, inget 500, servern svarar efteråt. Baslinjen (före ändringen) gav 6/13.
- **Obs:** produktionens `server.py` var identisk med utvecklingsmappens när passet började. Nattpasset installerar inte programkod – säg till i chatten.

### Fortnox – nekad koppling (invalid_scope) förklaras (nattpass 2026-12-07 15:50)
- **Vad:** När Fortnox nekar en koppling (`invalid_scope`) sparas tiden (inställningen `fx_scope_fail`) och fliken *Anslutning* öppnas med en röd ruta: vilka behörigheter som kryssats i sedan senaste lyckade kopplingen (märkta *ej godkänd av Fortnox*), att nuvarande koppling fungerar som förut, vägen via Fortnox Developer Portal och knappen *Återställ till senast godkända behörigheter*. Varningsrad överst på Fortnox-sidan. Nollställs när behörigheterna återställs/bockas ur till de godkända eller nästa koppling lyckas. `/api/fortnox/status` (bara admin) får `scopes_ok`, `scopes_new`, `scope_fail`. Efter Fortnox omdirigering (`/?fortnox=…`) hoppas startsidan Min arbetsyta över. Rättat: röd text på Anslutning använde en färg som inte fanns (`--red` → `--danger`).
- **Varför:** `logs\app.log` i produktionen 14:48–14:51: fem försök i rad att koppla om nekades med `invalid_scope` (efter att behörigheterna ändrats 14:48:26). Felet visades bara som ett kort meddelande och sidan öppnade fliken Artiklar. Hämtningen fungerar fortfarande (15:21 "data hämtad vid start") – det nekade försöket påverkar inte den befintliga kopplingen.
- **Filer:** `fortnox.py`, `static/fortnox.js`, `static/index.html` (en rad), `devtools/tests/test_fortnox_scope.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (ny nyckel i befintliga tabellen settings).
- **Efter installation:** sidorna gäller direkt; `fortnox.py` efter omstart (Drift → Starta om nu). Utan omstart fungerar sidan som förut (ingen ruta).
- **Test:** `run_tests.py` 32/32 grönt med Aktuell_Ringlista.xlsx. test_fortnox_scope.py 23/23: nekad koppling sparas, okända tidigare behörigheter → ingen gissning, Bokföring utpekad när Artikel+Kund var godkända, meddelandet säger att kopplingen fungerar bara när den finns, kopplingen finns kvar efter nekat försök, warehouse kan inte väljas, Anslutning öppnas efter omdirigeringen, rutan + märkning + varningsrad, mobil ryms i bredden, urbockning tar bort rutan direkt, ikryssning ensam ger ingen varning, Återställ ger Artikel+Kund och tar bort rutan, inga JavaScript-fel. Skärmbilder dator + mobil kontrollerade.
- **Obs:** nattpasset installerar inte programkod (passets instruktion förbjuder det) – säg till i chatten.

## Installerat 2026-12-07 13:20 (i chatten – Fortnox-hämtningen låg nere, Mattias: "Du kan jobba vidare")

### Fortnox – certifikatfel förklaras + säkert andra försök (pass 2026-12-07 12:40)
- **Vad:** När Fortnox certifikat inte kan kontrolleras (`CERTIFICATE_VERIFY_FAILED`) visar Fortnox-kortet vad som ska göras (Edge → api.fortnox.se, datum/tid, antivirus) och Python/OpenSSL-version. Andra försök mot `certifi` eller `PS_CA_FILE`; kontrollen stängs aldrig av. Felet visas en gång per hämtning.
- **Varför:** `logs\app.log` i produktionen: hämtningen vid start misslyckades 12:15:22 och 12:19:42 med certifikatfel (fungerade 10:38:55). Inget i programkoden ändrar certifikatkontrollen – orsaken sitter troligen på datorn (saknat rotcertifikat i Windows, antivirus som granskar HTTPS eller fel klocka). Mattias har fått en notis med stegen.
- **Filer:** `fortnox.py`, `devtools/tests/test_fortnox_cert.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Efter installation:** starta om appen (Drift → Starta om nu). Gäller först efter omstart.
- **Test:** `run_tests.py` 28/28 grönt med Aktuell_Ringlista.xlsx. test_fortnox_cert.py 11/11: okänt certifikat stoppas med förklaring och versionsinfo, fel lista i PS_CA_FILE stoppas fortfarande, rätt lista lyckas och återanvänds, HTTP-fel (404) och vanliga nätverksfel som förut, utvecklingsmiljön skriver aldrig till Fortnox, koden innehåller ingen avstängning av kontrollen. Ingen sida ändrad (meddelandet visas i befintliga raden på Fortnox-kortet).

### Chatten 2026-12-07 eftermiddag: Grok som AI-motor, Datapaket, HACCP-planer (plangranskning)
- Se CHANGELOG del 27–30. Tester 29/29.

## Installerat 2026-12-07 10:40 (Mattias: "ja du kan lägga in automatisk omstart")

### Drift – omstart efter installation (nattpass 2026-12-07 09:45)
- **Vad:** Rutan *Programfiler och omstart* under Utvecklingscentret → Drift: väntande programfiler, knappen *Starta om nu*, automatisk omstart efter installation (natt 00–05 som standard / när ingen sparat på 10 min / bara med knappen). Provstart av de nya filerna före varje omstart – misslyckas den görs ingen omstart och en notis skapas. Nytt API `GET/POST/PUT /api/drift/omstart` (behörighet Admin). `kor_server.bat` sätter `PS_SUPERVISED=1`.
- **Varför:** Nästa punkt i arbetskön. Installationer gäller inte förrän appen startats om – i loggen syns ingen omstart efter installationen 09:34, så Lönsamhetsförklaringen, Fakturerad försäljning och El och frakt är inte aktiva än.
- **Filer:** `restart.py` (ny), `server.py`, `static/development.html`, `drift/kor_server.bat`, `devtools/tests/test_restart.py` (ny), `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `ARCHITECTURE.md`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (inställningarna `rs_mode`/`rs_last` i befintliga tabellen settings).
- **Efter installation:** starta om appen en sista gång för hand – stäng fönstret och starta med `drift\kor_server.bat` (eller autostarten). Därefter sköts omstarter från Drift. `kor_server.bat` kan bytas medan appen kör (raderna före python-raden har exakt samma längd, kontrollerat byte för byte), men det nya gäller först vid nästa start.
- **Test:** `run_tests.py` 24/24 grönt med Aktuell_Ringlista.xlsx. test_restart.py 30/30: väntande fil syns + notis, trasig fil → 409, appen kör vidare, notis hög, Starta om nu → avslutar med kod 3, efter omstart inget väntar och notisen stängd, logg visar orsak, läge tyst startar om själv, läge av gör det inte, nattläge kl 03 ja / kl 14 nej, utan kor_server.bat nekas med förklaring, utloggad 401, ogiltigt läge 400, sidan på dator och mobil utan JavaScript-fel. Skärmbilder kontrollerade.

### Chatten 2026-12-07: El och frakt, Produktionsprognos, backkonton 3512/3598
- Se CHANGELOG del 23–26. Tester 25/25.

## Installerat 2026-12-07 09:35 (på Mattias begäran i chatten – starta om appen)

### Förklaringar: bruttomarginal, Kontrollcenter, fakturerad försäljning (nattpass 2026-12-07 07:45)
- **Vad:** Lönsamhet → Översikt: rutan *Varifrån kommer bruttomarginalen?* (formel, kostnad per källa, receptkalkylens delar, marginal utan arbetskostnad, artiklar under kalkylerad kostnad). Kontrollcenter: rutan *Vad är Kontrollcentret till för?*. Ny sida *Fakturerad försäljning* `/admin/forsaljning` (länk från Ledning) med avstämning per månad och faktura för faktura; nytt API `GET /api/forsaljning/manad?m=ÅÅÅÅ-MM` (behörighet mgmt_view).
- **Varför:** Återkoppling [11], [10] och [9].
- **Filer:** `profit.py`, `sales.py`, `server.py` (sidans adress), `static/profit.html`, `static/control.html`, `static/ledning.html`, `static/forsaljning.html` (ny), `devtools/tests/test_profit.py`, `devtools/tests/test_control.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Obs:** Python-filerna gäller efter omstart; utan omstart visar Lönsamhet ingen förklaringsruta (sidan fungerar i övrigt) och `/admin/forsaljning` visar startsidan.
- **Test:** `run_tests.py` 22/22 grönt med Aktuell_Ringlista.xlsx. test_profit.py: källorna summerar till totalen, receptdelar × sålt antal, marginal utan arbete, negativ artikel + marginal utan den, månadens fakturor = avstämningsraden (antal, belopp, krediter), fel månad 400, utloggad 401, sidan visar månader och fakturor, inga JavaScript-fel. test_control.py: förklaringen öppen första gången, ihopfälld efter omladdning. Skärmbilder (dator + mobil) kontrollerade.

## Installerat 2026-12-07 08:55 (på Mattias begäran i chatten – starta om appen)

### Leveransformer – ändra flera samtidigt (nattpass 2026-12-04 21:35)
- **Vad:** Rutan *Ändra flera samtidigt* under Ringlista → Leveransformer & orderstopp: tabell över alla aktiva former, kryssa i flera och sätt utleveransdagar, ledtid, Fortnox-matchning, en stopptid för valda dagar eller kopiera alla stopptider från en annan form. Formkorten hopfällda, frivilliga tider under *Fler tider*. Nytt API `POST /api/leverans/former/massandring` (behörighet *Ringlista: leveransformer*, loggas i dl_log med värden före).
- **Varför:** Återkoppling [5]: "Var väldigt svårt att ändra flera samtidigt och väldigt mycket man ska fylla i".
- **Filer:** `delivery.py`, `static/ringlista.html`, `devtools/tests/test_leverans_bulk.py`, `devtools/run_tests.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (befintliga tabeller dl_forms/dl_stops/dl_log).
- **Obs:** `static/ringlista.html` innehåller också Säljaraktivitet-ändringarna (se "odokumenterade ändringar" nedan) – installera dem tillsammans. `delivery.py` gäller efter omstart; utan omstart får knappen Spara i den nya rutan fel 404 (sidan i övrigt fungerar).
- **Test:** `run_tests.py` 22/22 grönt med Aktuell_Ringlista.xlsx. test_leverans_bulk.py 21/21: två former ändras på en gång, ej valda orörda, befintlig tid ersätts utan dubblering, extra stopptid (terminal) och övriga tider kvar, tom tid tar bort, kopiera från annan form, felaktiga anrop (ogiltig tid, inga dagar, okänd form) ger 400/404 utan halva ändringar, logg med värden före, UI-flödet sparar rätt, länk öppnar kortet, inga JavaScript-fel. Skärmbilder kontrollerade.

### Budget: okategoriserade kunder + länkar i appen (nattpass 2026-12-04 18:40)
- **Vad:** Knappen *Budget och prognos ↗* under Idag och Skärmar & mål; Ledning ↔ Budget-länkar. Budgetanalysen listar kunderna under *Okänt län*, *Övriga Sverige* och *Saknar kedja och butikstyp* med länk till Kunder filtrerat på dem (`/?kundfilter=…#customers`). Nya filterval i Kunder. Kundnamn som börjar med BK/PK/LK = Bodens/Piteå/Luleå kommun (kedja) och Norrbotten när postnummer saknas.
- **Varför:** Återkoppling [7] ("allt ska kommas åt via GUI") och [8] (länk, se vad som är okategoriserat, BK/PK/LK = kommuner).
- **Filer:** `crm.py`, `budget.py`, `static/budget.html`, `static/ledning.html`, `static/index.html`, `static/crm.js`, `devtools/tests/test_budget.py` (+ status: `features.json`, `devtools/build_status.py`, `devtools/decisions.json`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Klassningen räknas vid visning – befintliga kunder får kommun direkt.
- **Obs:** `static/index.html` innehåller också Drift-ändringen nedan; installera båda tillsammans. Python-ändringarna (`crm.py`, `budget.py`) gäller efter omstart.
- **Test:** `run_tests.py` 21/21 grönt med Aktuell_Ringlista.xlsx. test_budget.py 53/53: BK/PK = kommun + Norrbotten, LKAB räknas inte som Luleå kommun, Stockholmskund under Övriga Sverige, kund utan kundkort under Okänt län, länken öppnar Kunder med rätt filter, knappen syns. Skärmbilder av analysen och det filtrerade kundläget kontrollerade.

### Drift går att hitta (nattpass 2026-12-04 15:55)
- **Vad:** Knappen *Drift ↗* under Lager → Kategorier och *Drift och säkerhetskopior ↗* bredvid Utvecklingscenter. I Utvecklingscentret: raden *Hoppa till* högst upp, knappen 🛠 Drift i sidhuvudet och att `#drift` i adressen faktiskt hoppar till Drift-avsnittet (rubriken skapas efter att data hämtats, därför hoppade webbläsaren aldrig dit).
- **Varför:** Återkoppling [4] (hög): "Hittar inte funktionen".
- **Filer:** `static/development.html`, `static/index.html` (+ status: `features.json`, `CHANGELOG.md`, `devtools/activity.json`, `devtools/session.json`, `devtools/handled.json`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Bara sidor – gäller direkt efter installation, ingen omstart behövs.
- **Test:** `run_tests.py` 20/20 grönt med Aktuell_Ringlista.xlsx. Playwright: `/admin/development#drift` landar på Drift-rubriken (förut 7 200 px längre upp), klick på *Hoppa till → Drift* fungerar, knappen syns under Kategorier, inga JavaScript-fel. Skärmbilder dator + mobil kontrollerade.

## Installerat 2026-12-04 17:05 (i chatten)

### Säljaraktivitet, Ordermejl, ändringsförslag på artiklar, egen behörighet item_approve, kedjad flytt i ringlistan, genväg Behörigheter, temperaturskylten under Skärmar & mål
- Se CHANGELOG del 18–21 (chatten). Tester 21/21.

## Installerat 2026-12-04 13:05 (starta om appen för att Python-ändringarna ska gälla)

### Ringlista – lönsamhetssignal utan belopp (nattpass 2026-12-04 12:10)
- **Vad:** Förslagen i samtalet (ringlistans panel) får grön/gul/röd markering: grön = når målmarginalen, gul = under målet, röd = säljs under kalkylerad kostnad. Bara nivån skickas till webbläsaren – aldrig kostnad, marginal eller belopp. Lönsamma förslag sorteras först. Lönsamhet → Inställningar förklarar att målet styr färgen.
- **Varför:** Mattias beslut d-profit-access = "Säljare får en signal utan belopp i ringlistan".
- **Filer:** `profit.py` (ny `seller_signals`, cache 10 min, töms när målet sparas), `ringlista.py` (`offers`), `static/ringlista.html`, `static/profit.html`, `devtools/tests/test_profit.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Test:** `run_tests.py` 17/17 grönt med Aktuell_Ringlista.xlsx. test_profit.py: utan mål bara röd, mål 35 % ger grön/gul/röd rätt, inga belopp i ringlistans svar. Skärmbild av samtalspanelen kontrollerad.

### Behörighetsöversikt och smalare ringlistebehörigheter (2026-12-04, Mattias i chatten)
- **Vad:** Tabellen Behörighetsöversikt under Användare (alla behörigheter × grupper, kryssa direkt). Nya behörigheter: `calls_profiles` (ändra kundprofiler), `calls_delivery` (leveransformer, orderstopp, kalender), `calls_import` (Excel-import), `quality_admin` (Kvalitet). `calls_admin` ger automatiskt de tre ringlistebehörigheterna – befintliga grupper fungerar som förut. 403-fel säger vilken behörighet som saknas och var den sätts. Ringlistan visar låst läge och stänger av Spara när behörighet saknas.
- **Varför:** Mattias: "lägg in så allt är enkelt att sätta behörigheter på" (en säljare fick 403 fyra gånger på Spara i Kundadministration 11:47).
- **Filer:** `server.py`, `ringlista.py`, `delivery.py`, `quality.py`, `static/index.html`, `static/ringlista.html`, `devtools/run_tests.py`, `devtools/tests/test_permissions.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `ARCHITECTURE.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (behörigheterna sparas i befintliga grupper).
- **Efter installation:** ingen grupp får de nya behörigheterna automatiskt utom via *Ringlista: administratör*. Kryssa i *Ringlista: ändra kundprofiler* för Sälj om säljarna ska få ändra profiler.
- **Test:** `run_tests.py` 18/18 grönt. test_permissions.py: 403 med tydligt besked, låst läge i UI, kryss i översikten gäller direkt, administratör ger de smala, Kvalitet kan ges. Skärmbilder av översikten och låst profil kontrollerade.

## Installerat 2026-12-04 11:05 (på Mattias begäran)

### Ringlista – Excel-färgernas betydelse (arbetspass 2026-12-04)
- **Vad:** Färgerna i Excel-ringlistan tolkas: blå = annan person ringer, gul = inget svar, orange = ring imorgon, röd text = pallista (intern order). Märken på kunden, färgfilter under Kundadministration, sammanställning vid import. Röd text med telefonnummer markeras för kontroll i stället för att bli intern.
- **Varför:** Mattias svar på beslutet d-rl-colors.
- **Filer:** `ringlista.py`, `static/ringlista.html` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Färgen finns redan sparad på varje profil sedan importen – betydelsen räknas fram vid visning, så befintliga kunder får märkena direkt utan ny import.
- **Test:** `run_tests.py` 17/17 grönt med Aktuell_Ringlista.xlsx (35 blå, 19 gula, 1 orange, 8 röd text varav 7 interna).

### Testverktyg (ingen påverkan på appen)
- **Filer:** `devtools/run_tests.py`, `devtools/tests/test_workspace.py`, `devtools/tests/test_ringlista.py`.
- **Vad:** testerna går att köra i utvecklingsmappen (miljo.txt = utveckling) + nya ringlistetester för färgerna.
