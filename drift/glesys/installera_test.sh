#!/bin/bash
# Installera Portalen på GleSYS-servern som TESTKOPIA (planens steg 3). Körs på servern med:
#     sudo bash installera_test.sh
# Kräver i hemmappen: portalen-kod.tgz (programmet) och lager.db (kopia av en nattlig säkerhetskopia).
#
# Testkopian är spärrad från omvärlden:
#  * PS_ENV=utveckling: inga anrop alls till Fortnox (krockar annars med kontorets koppling) och ingen e-post.
#  * MCP-tjänsten och OpenAI-tunneln startar inte.
#  * Nycklar och lösenord till integrationerna töms i databaskopian; alla inloggningar avslutas.
#  * Portalen lyssnar bara på 127.0.0.1 – nås bara via SSH-tunnel, inga portar öppnas.
set -euo pipefail

USER_HOME=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
KOD="$USER_HOME/portalen-kod.tgz"
DB="$USER_HOME/lager.db"
APP=/opt/portalen/lagerapp

[ "$(id -u)" = 0 ] || { echo "Kör med sudo: sudo bash installera_test.sh"; exit 1; }
[ -f "$KOD" ] || { echo "Saknar $KOD – kopiera upp programmet först."; exit 1; }

echo "== 1/6 Paket"
apt-get update -qq
apt-get install -y -qq python3 >/dev/null
python3 --version

echo "== 2/6 Tjänstens användare"
id portalen >/dev/null 2>&1 || useradd --system --home /opt/portalen --shell /usr/sbin/nologin portalen
mkdir -p /opt/portalen

echo "== 3/6 Programmet"
TMP=$(mktemp -d)
tar -xzf "$KOD" -C "$TMP"
[ -f "$TMP/lagerapp/server.py" ] || { echo "Paketet saknar lagerapp/server.py – avbryter."; exit 1; }
for f in lager.db miljo.txt; do
  [ ! -e "$TMP/lagerapp/$f" ] || { echo "Paketet innehåller $f – det ska inte följa med. Avbryter."; exit 1; }
done
for d in backup logs fortnox_filer kod-backup .git; do
  [ ! -e "$TMP/lagerapp/$d" ] || { echo "Paketet innehåller $d/ – det ska inte följa med. Avbryter."; exit 1; }
done
if [ -d "$APP" ]; then
  systemctl stop portalen 2>/dev/null || true
  # behåll databasen och loggarna från förra installationen
  for keep in lager.db logs backup fortnox_filer; do
    [ -e "$APP/$keep" ] && mv "$APP/$keep" "$TMP/lagerapp/"
  done
  mv "$APP" "/opt/portalen/lagerapp.forra-$(date +%Y%m%d-%H%M%S)"
fi
mv "$TMP/lagerapp" "$APP"
rm -rf "$TMP"
echo "utveckling" > "$APP/miljo.txt"

echo "== 4/6 Databasen"
if [ -f "$DB" ]; then
  [ ! -e "$APP/lager.db" ] || mv "$APP/lager.db" "$APP/lager.db.forra-$(date +%Y%m%d-%H%M%S)"
  rm -f "$APP"/lager.db-wal "$APP"/lager.db-shm
  cp "$DB" "$APP/lager.db"
  python3 - "$APP/lager.db" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
ok = c.execute("PRAGMA integrity_check").fetchone()[0]
if ok != "ok":
    sys.exit("Databaskopian är skadad: " + ok)
c.execute("DELETE FROM sessions")
# Testkopian får inga nycklar till Fortnox, e-post, AI, Celsiview m.m.
n = c.execute("""UPDATE settings SET value='' WHERE value<>'' AND (
    key LIKE '%token%' OR key LIKE '%secret%' OR key LIKE '%password%' OR key LIKE '%passwd%'
    OR key LIKE '%_key' OR key LIKE '%apikey%' OR key LIKE '%api_key%' OR key LIKE 'ai_%key' OR key LIKE 'fx_%')""").rowcount
for k in ("mcp_autostart", "mcp_tunnel_autostart", "public_mode"):
    c.execute("INSERT INTO settings(key,value) VALUES(?, '') ON CONFLICT(key) DO UPDATE SET value=''", (k,))
c.commit()
print(f"Databasen är hel. {n} nycklar tömda, alla inloggningar avslutade.")
PY
  rm -f "$DB"
  echo "Kopian i hemmappen är borttagen."
elif [ ! -f "$APP/lager.db" ]; then
  echo "Ingen databas: Portalen startar med en tom databas och skriver adminlösenordet i journalen."
fi

echo "== 5/6 Tjänsten"
chown -R portalen:portalen /opt/portalen
chmod 700 /opt/portalen
cat > /etc/systemd/system/portalen.service <<'UNIT'
[Unit]
Description=Petterssons Portalen (testkopia)
After=network-online.target
Wants=network-online.target

[Service]
User=portalen
Group=portalen
WorkingDirectory=/opt/portalen/lagerapp
Environment=PS_ENV=utveckling
Environment=PS_NO_MCP_AUTOSTART=1
Environment=LAGER_TRUSTED_PROXY=127.0.0.1
Environment=PYTHONUNBUFFERED=1
UMask=0077
ExecStart=/usr/bin/python3 server.py --host 127.0.0.1 --port 8080
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/portalen
ProtectKernelTunables=true
ProtectControlGroups=true
RestrictSUIDSGID=true

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now portalen

echo "== 6/6 Kontroll"
for i in $(seq 1 30); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8080/', timeout=3)" 2>/dev/null; then
    echo "Portalen svarar på servern."
    break
  fi
  sleep 2
done
systemctl --no-pager --lines=0 status portalen | head -5
journalctl -u portalen --no-pager -n 8 | grep -v -i "lösenord" || true
echo
echo "Brandväggen (ska bara släppa in 22/tcp):"
ufw status | sed -n 1,8p
echo
echo "KLART. Öppna Portalen från kontorsdatorn via en SSH-tunnel – se instruktionen i chatten."
