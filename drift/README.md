# Drift – Petterssons 4.0

| Fil | Vad den gör |
|---|---|
| `kor_server.bat` | Startar appen och startar om den automatiskt om den stannar. Allt loggas i `logs\app.log`. |
| `installera_autostart.bat` | Skapar en Windows-aktivitet som kör `kor_server.bat` när du loggar in. Du kör den själv. `avinstallera_autostart.bat` tar bort den. |
| `ta_sakerhetskopia.bat` | Tar en säkerhetskopia direkt. Appen gör också det varje natt (02:30) och kontrollerar varje kopia. |
| `aterstall_sakerhetskopia.bat` | Återställer från en kopia. Stäng appen först. Nuvarande databas sparas som `pre_restore_…`. |
| `skapa_utvecklingskopia.bat` | Kopierar produktionsdatabasen till `lager_dev.db`. Produktionen påverkas inte. |
| `starta_utveckling.bat` | Startar utvecklingsmiljön: egen databas, port 8090. Skrivning till Fortnox och e-post till kunder är spärrade. |

**Miljöer.** Befintlig installation är *produktion*. Utvecklingsmiljön styrs av `PS_ENV=utveckling` eller filen `miljo.txt` med texten `utveckling`. Där gäller följande:
- Inga Fortnox-anrop alls, om inte `PS_FORTNOX_READ=1` är satt. Även då är bara läsning tillåten.
- E-post skickas inte. Med `PS_DEV_MAIL=adress` går all e-post till den adressen i stället.

**Säkerhetskopior.** Kopiorna sparas i `backup\`, eller i mappen `LAGER_BACKUP_DIR` om den är satt. Appen behåller 14 dagliga, 8 veckovisa och 12 månadsvisa kopior. Status, manuell kopia och kontroll av en kopia finns under Utvecklingscentret → Drift.

**Observera:** databasen ligger i en OneDrive-mapp. OneDrive kan synka en öppen SQLite-databas mitt i en skrivning. Se beslutet i Min arbetsyta.
