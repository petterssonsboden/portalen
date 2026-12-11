#!/bin/bash
# Installera Portalen på GleSYS-servern som TESTKOPIA (planens steg 3). Körs på servern med:
#     sudo bash installera_test.sh
# Programmet hämtas från GitHub (petterssonsboden/portalen) med serverns egen nyckel som BARA kan läsa (deploy key).
# Första körningen skapar nyckeln och stannar: lägg in den i GitHub och kör skriptet igen.
# Databasen: lager.db i hemmappen (kopia av en nattlig säkerhetskopia), används bara när den finns.
#
# Testkopian är spärrad från omvärlden:
#  * PS_ENV=utveckling: ingen e-post. Fortnox: bara mot övningsföretaget (PS_FORTNOX_TEST=1) – skrivning till
#    Petterssons Charkuteri i Boden AB stoppas alltid. Fortnox-nycklarna töms, så kopplingen görs på nytt mot övningsföretaget.
#  * MCP-tjänsten och OpenAI-tunneln startar inte.
#  * Nycklar och lösenord till integrationerna töms i databaskopian; alla inloggningar avslutas.
#  * Portalen lyssnar bara på 127.0.0.1 – nås bara via SSH-tunnel, inga portar öppnas.
set -euo pipefail

USER_HOME=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
DB="$USER_HOME/lager.db"
APP=/opt/portalen/lagerapp
REPO=git@github.com:petterssonsboden/portalen.git
KEY=/opt/portalen/.ssh/deploy_ed25519

[ "$(id -u)" = 0 ] || { echo "Kör med sudo: sudo bash installera_test.sh"; exit 1; }

echo "== 1/6 Paket"
apt-get update -qq
apt-get install -y -qq python3 git >/dev/null
python3 --version

echo "== 2/6 Tjänstens användare"
id portalen >/dev/null 2>&1 || useradd --system --home /opt/portalen --shell /usr/sbin/nologin portalen
mkdir -p /opt/portalen

echo "== 3/6 Programmet från GitHub"
mkdir -p /opt/portalen/.ssh
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "portalen-server-las" -f "$KEY"
  chown -R portalen:portalen /opt/portalen; chmod 700 /opt/portalen/.ssh
  echo
  echo "Ny läsnyckel skapad. Lägg in raden nedan i GitHub:"
  echo "  github.com/petterssonsboden/portalen/settings/keys → Add deploy key"
  echo "  Title: GleSYS-servern   –   kryssa INTE i 'Allow write access'"
  echo
  cat "$KEY.pub"
  echo
  echo "Kör sedan:  sudo bash installera_test.sh  igen."
  exit 0
fi
# GitHubs publicerade värdnyckel (docs.github.com: "GitHub's SSH key fingerprints")
echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > /opt/portalen/.ssh/known_hosts
chown -R portalen:portalen /opt/portalen
chmod 700 /opt/portalen/.ssh
GITSSH="ssh -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=/opt/portalen/.ssh/known_hosts -o StrictHostKeyChecking=yes"
if [ -d "$APP/.git" ]; then
  systemctl stop portalen 2>/dev/null || true
  sudo -u portalen env GIT_SSH_COMMAND="$GITSSH" git -C "$APP" fetch --quiet origin main
  sudo -u portalen git -C "$APP" reset --quiet --hard origin/main
else
  if [ -d "$APP" ]; then
    systemctl stop portalen 2>/dev/null || true
    mv "$APP" "/opt/portalen/lagerapp.forra-$(date +%Y%m%d-%H%M%S)"
  fi
  sudo -u portalen env GIT_SSH_COMMAND="$GITSSH" git clone --quiet --branch main "$REPO" "$APP"
fi
[ -f "$APP/server.py" ] || { echo "Hämtningen saknar server.py – avbryter."; exit 1; }
echo "Version: $(sudo -u portalen git -C "$APP" log -1 --format='%h %s' | cut -c1-90)"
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
# Fortnox: kopplas till övningsföretaget, aldrig Petterssons riktiga (kontrolleras före varje skrivning, env.py)
Environment=PS_FORTNOX_TEST=1
# Knappen "Hämta ny version nu" lämnar bara den här filen; servern (portalen-uppdatera.path) gör resten
Environment=LAGER_UPDATE_TRIGGER=/opt/portalen/uppdatera-nu
# Svart rand överst på alla sidor medan servern är testkopia
Environment="LAGER_BANNER=TESTKOPIA PÅ SERVERN (GleSYS) – inte den riktiga Portalen. Ändringar här påverkar inte kontoret."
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
# Testkopian hämtar nya versioner från GitHub själv var tionde minut (bara testkopian – den riktiga Portalen
# uppdateras först när någon trycker på knappen). Ingen ny version: ingenting händer.
cat > /usr/local/sbin/portalen-uppdatera <<'UPD'
#!/bin/bash
set -euo pipefail
APP=/opt/portalen/lagerapp
KEY=/opt/portalen/.ssh/deploy_ed25519
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=/opt/portalen/.ssh/known_hosts -o StrictHostKeyChecking=yes"
rm -f /opt/portalen/uppdatera-nu
cd "$APP"
sudo -u portalen --preserve-env=GIT_SSH_COMMAND git fetch --quiet origin main
OLD=$(sudo -u portalen git rev-parse HEAD)
NEW=$(sudo -u portalen git rev-parse origin/main)
[ "$OLD" = "$NEW" ] && exit 0
sudo -u portalen git reset --quiet --hard origin/main
python3 -m py_compile server.py || { sudo -u portalen git reset --quiet --hard "$OLD"; echo "Ny version gick inte att läsa – behöll $OLD"; exit 1; }
systemctl restart portalen
echo "Testkopian uppdaterad: $(sudo -u portalen git log -1 --format='%h %s' | cut -c1-90)"
UPD
chmod 755 /usr/local/sbin/portalen-uppdatera
cat > /etc/systemd/system/portalen-uppdatera.service <<'UNIT'
[Unit]
Description=Hämta ny version av Portalen (testkopia) från GitHub
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/portalen-uppdatera
UNIT
cat > /etc/systemd/system/portalen-uppdatera.timer <<'UNIT'
[Unit]
Description=Hämta ny version av Portalen (testkopia) var tionde minut
[Timer]
OnBootSec=2min
OnUnitActiveSec=10min
[Install]
WantedBy=timers.target
UNIT
cat > /etc/systemd/system/portalen-uppdatera.path <<'UNIT'
[Unit]
Description=Knappen Hämta ny version i Portalen (testkopia)
[Path]
PathExists=/opt/portalen/uppdatera-nu
Unit=portalen-uppdatera.service
[Install]
WantedBy=paths.target
UNIT
systemctl daemon-reload
systemctl enable --now portalen
systemctl enable --now portalen-uppdatera.timer
systemctl enable --now portalen-uppdatera.path
echo "Automatisk uppdatering från GitHub: på (var tionde minut). Logg: journalctl -u portalen-uppdatera"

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
