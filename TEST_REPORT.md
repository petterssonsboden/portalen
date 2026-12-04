# TEST_REPORT – Petterssons 4.0

Alla tester körs mot en tom testdatabas med syntetiska data (inga riktiga Fortnox-anrop, inga riktiga ordrar).

| Datum | Test | Resultat |
|---|---|---|
| 2026-12-04 | `apitest.py` – regression av hela API:t (inloggning, behörigheter, lager, recept, Fortnox-mock, sälj) | ✅ ALLT OK |
| 2026-12-04 | CRM: skapa säljare från Vår referens, alias, tilldela 2 kunder (förhandsgranskning + spara), flytta (historik stängs/öppnas), CSV-import (kundnr ✓, orgnr ✓, osäker namnmatchning → kandidat, ingen träff), export CSV, klassificering 7 kundtyper + län | ✅ |
| 2026-12-04 | CRM UI: portföljkort, filter, markera flera, förhandsgranska, spara, kundkort med historik, importdialog | ✅ (fel hittat: vit text i markeringsraden – rättat) |
| 2026-12-04 | Trend per säljare: ansvarig säljare vs Vår referens ger olika fördelning som förväntat | ✅ |
| 2026-12-04 | KPI: orderingång idag/vecka/månad/R12, mot förra året, veckomål från månadsbudget (arbetsdagar), rekord, kg-täckning 85 % | ✅ 0,12 s på ~8 000 ordrar |
| 2026-12-04 | Skärmar säkerhet: data utan koppling → 401; fel kod → nekas; kod går inte att återanvända; kiosk når inte /api/display/admin eller /api/insikter (401); efter återkallning → 401 | ✅ |
| 2026-12-04 | Skärmar layout: 1366×768, 1920×1080, 3840×2160 – ingen scroll, inget klipps (efter rättning av radhöjder/radbrytning) | ✅ |
| 2026-12-04 | Milstolpe "Veckans försäljningsmål är uppnått!" sparas en gång och firas en gång per skärm | ✅ |
| 2026-12-04 | Fortnox (fake API): hela ordern + Vår referens sparas, kundkort med prislista, prislistor A/B med kvantitetspris, continue_orders kör tills inget återstår | ✅ |

| 2026-12-04 | Arbetslista: säljare kopplad till användare ser sin lista (8 kunder), prio 92→52 sorterad, "Kontaktad" döljer kunden, Idag är startvy i Sälj | ✅ |
| 2026-12-04 | Skärmar & mål UI: ny skärm visar kod, profiler sparas, budget fördelas och sparas (12 månader) | ✅ (fel hittat: säsongsfördelning gav 0 kr för månader utan historik – rättat, fördelar då på arbetsdagar) |
| 2026-12-04 | Ledning: /api/ledning 401 utan inloggning, 0,11 s, alla sektioner, kalkylator med verklig data (devtools/tests/test_mgmt.py) | ✅ |
| 2026-12-04 | apitest regression efter V1-tillägg | ✅ ALLT OK |
| 2026-12-04 | Kundansvar: fritt val av säljare per kund, "+ Ny säljare", Excel export → import (rundtur) | ✅ |
| 2026-12-04 | Utvecklingscenter: länkkontroll 18/18, förhandsgranskning skärm, återkoppling + export, utloggad nekas | ✅ |
| 2026-12-04 | Budget (devtools/tests/test_budget.py): engångsfaktura flaggas, 3 scenarier skiljer sig, mål 50 Mkr 2028 exakt, månader summerar, fördelningar summerar, utkast kan ej aktiveras, bekräftelse krävs, kpi.budget = None utan aktiv version | ✅ 43/43 |
| 2026-12-04 | Ledning (test_mgmt.py) efter budgetintegration | ✅ |
| 2026-12-04 | Moduler: kärnmodul kan ej stängas av, planerad kan ej slås på, avstängd Live → /api/display/data och /display 403, logg skrivs, påslagen igen fungerar | ✅ (fel hittat: 500 vid av/på – rättat) |
| 2026-12-04 | Notiser: beslut/tester som väntar skapar en notis var, uppdateras utan dubbletter | ✅ |
| 2026-12-04 | Min arbetsyta (test_workspace.py): nyckeltal, beställningar med bild, flytta upp/ner, AI utan nyckel ger tydligt fel, beslut (okänt id 404), testresultat, inkorgsfil skrivs, Sedan sist markeras, startsida → arbetsytan, mobil 390 px, utloggad 401, inga JS-fel | ✅ (fel hittat: tidsjämförelse T/mellanslag – rättat) |
| 2026-12-04 | Starttest: ny databas + databas där 34 nyare tabeller saknas → startar (rättning av startfel hos Mattias) | ✅ |
| 2026-12-04 | Ringlista – import av riktiga Aktuell Ringlista.xlsx: 236 rader, 10 terminaler ur teckenförklaringen, 233 profiler, 3 hoppas över (dubblett/tomma), 7 interna rader, 46 att kontrollera, 10 säljmöjligheter → uppgifter; andra genomförandet nekas | ✅ |
| 2026-12-04 | Leverans: stopptider sparas, ogiltig tid nekas, nästa leverans/orderstopp/ring-senast beräknas, kalenderavvikelse visar påverkade kunder | ✅ |
| 2026-12-04 | Ringlista – dagens lista, reservation, återuppringning (varning efter orderstopp), inget svar, order + uppföljning till säljare, ta nästa, statistik, förslag, massändring + historik, utloggad 401, UI alla 9 flikar utan JS-fel, kortkommando I | ✅ |
| 2026-12-04 | Skärm defektering: 1366×768, 1920×1080, 3840×2160 utan scroll; ingen kunduppgift i data; utloggad 401 | ✅ (fel hittat: ihoptryckt layout – förenklad) |
| 2026-12-04 | run_tests.py: start ny/äldre databas, utvecklingsmiljöns Fortnox-/e-postspärrar, produktion som standard, säkerhetskopia + kontroll + gallring + återställning (som separat kommando), budget, ledning, arbetsyta, ringlista | ✅ 15/15 (fel hittade: kvarlämnade -wal/-shm-filer vid kopiering; ringlistetestet klickade dold knapp – rättade) |
| 2026-12-04 | Drift-vyn i utvecklingsmiljö: miljö, kopia nu, logg, inga JS-fel | ✅ |

## Ej testat än
- Autostart-skripten och utvecklingsmiljön på er Windows-dator (skripten är skrivna för Windows men körs hos er).
- Ringlistan mot era riktiga Fortnox-kunder och verkliga stopptider (görs hos er).
- Mot riktig Fortnox (kräver dina inloggningsuppgifter/behörigheter) och riktig Anthropic-nyckel (AI-kravförslag i arbetsytan).
- Långtidsdrift av skärm (> 24 h), nätverksavbrott på riktig kiosk-PC.
- Diagrammens x-axeletiketter är något hoptryckta i vissa upplösningar (kosmetiskt, känt).
