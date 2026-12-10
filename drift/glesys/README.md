# Flytt till GleSYS – mallar (del 116)

Inget här används förrän Mattias har godkänt flytten. Inga DNS-ändringar och inga öppna portar görs utan hans uttryckliga godkännande.

* `Caddyfile` – webbservern framför Portalen: HTTPS med automatiskt certifikat, skickar vidare till 127.0.0.1:8080.
* `portalen.service` – startar Portalen som en egen användare, bara på 127.0.0.1, med `LAGER_TRUSTED_PROXY=127.0.0.1`.

Brandvägg på servern: bara 80 och 443 in (Caddy) och SSH från fast adress. Port 8080 och databasen nås aldrig utifrån.

Att göra när servern sätts upp (från säkerhetsgranskningen 2026-12-10):
* Programfilerna ägs av root och är skrivskyddade för tjänsten; bara databasen, säkerhetskopiorna och loggarna ligger i en skrivbar
  datamapp (`LAGER_DB`, `LAGER_BACKUP_DIR`). Annars blir ett framtida fel som skriver filer till ett sätt att köra kod.
* Kontrollera på sidan Säkerhet att den visar "HTTPS via webbservern" – Publikt läge går inte att slå på annars.
* Slå av testläget för kampanjorder (Systemadministration → Testläge och testorder) före driftstart.

På flyttdagen, i den här ordningen:
1. Alla administratörer och ledning ställer in tvåstegsinloggning (Publikt läge vägrar slå på annars) (Systemadministration → Säkerhet) medan Portalen fortfarande bara finns på kontoret.
2. Kopiera programmet och databasen, starta tjänsten, kontrollera att sidan Säkerhet visar "HTTPS via webbservern" och er riktiga adress.
3. Slå på **Publikt läge** på sidan Säkerhet.
