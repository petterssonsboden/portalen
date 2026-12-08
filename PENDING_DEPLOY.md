# Installationer i produktionen

**Kontrollerad driftsättning gäller från 2026-12-08** (Mattias beslut, se CLAUDE.md "Kontrollerad driftsättning"). Färdigtestade ändringar
installeras inte längre direkt: de står under "Väntar på installation" tills Mattias har godkänt dem. Varje post ska ha vad, varför, berörda
moduler, testresultat, risk, databaspåverkan och återställning. Gamla versioner sparas i `kod-backup\<datum_tid>\` vid installation.
(2026-12-04 till 2026-12-08 installerades färdigtestade ändringar direkt.)
Python-ändringar gäller efter omstart av appen; sidor direkt.

## Väntar på installation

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
