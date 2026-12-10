# Flytt till GleSYS – mallar (del 116)

Inget här används förrän Mattias har godkänt flytten. Inga DNS-ändringar och inga öppna portar görs utan hans uttryckliga godkännande.

* `Caddyfile` – webbservern framför Portalen: HTTPS med automatiskt certifikat, skickar vidare till 127.0.0.1:8080.
* `portalen.service` – startar Portalen som en egen användare, bara på 127.0.0.1, med `LAGER_TRUSTED_PROXY=127.0.0.1`.

Brandvägg på servern: bara 80 och 443 in (Caddy) och SSH från fast adress. Port 8080 och databasen nås aldrig utifrån.

På flyttdagen, i den här ordningen:
1. Alla administratörer och ledning ställer in tvåstegsinloggning (Systemadministration → Säkerhet) medan Portalen fortfarande bara finns på kontoret.
2. Kopiera programmet och databasen, starta tjänsten, kontrollera att sidan Säkerhet visar "HTTPS via webbservern" och er riktiga adress.
3. Slå på **Publikt läge** på sidan Säkerhet.
