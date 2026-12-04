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

## Ej testat än
- Mot riktig Fortnox (kräver dina inloggningsuppgifter/behörigheter) och riktig Anthropic-nyckel.
- Långtidsdrift av skärm (> 24 h), nätverksavbrott på riktig kiosk-PC.
- Diagrammens x-axeletiketter är något hoptryckta i vissa upplösningar (kosmetiskt, känt).
