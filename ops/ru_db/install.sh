#!/bin/sh
# Установка базы Доктора Пульса на чистый сервер в России (Ubuntu 22.04/24.04 или Debian 12). Запускать от root.
# Повторный запуск обновляет программу и показывает ту же строку подключения, данные не трогает.
set -eu
[ "$(id -u)" = 0 ] || { echo "Запустите от имени root"; exit 1; }
REF="${1:?укажите версию}"; SRC="https://raw.githubusercontent.com/Cozyasia/gpt5pro-bot/$REF"
E=/etc/doctor-db; C=/opt/doctor-db; umask 077
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -y -qq python3 python3-cryptography openssl curl ca-certificates ufw unattended-upgrades >/dev/null
id doctordb >/dev/null 2>&1 || useradd --system --home /var/lib/doctor-db --shell /usr/sbin/nologin doctordb
mkdir -p "$E" "$C.new"; for f in doctor_puls/store.py doctor_puls/wire.py ops/ru_db/server.py; do curl -fsSL "$SRC/$f" -o "$C.new/$(basename $f)"; done
python3 -m py_compile "$C.new/store.py" "$C.new/wire.py" "$C.new/server.py"; rm -rf "$C.new/__pycache__" "$C"; mv "$C.new" "$C"; chmod -R a+rX "$C"
[ -s "$E/cert.pem" ] || openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 7300 -subj "/CN=doctor-db" -keyout "$E/key.pem" -out "$E/cert.pem" 2>/dev/null
[ -s "$E/env" ] || printf 'TOKEN=%s\nCERT=%s/cert.pem\nKEYFILE=%s/key.pem\nPORT=8443\n' "$(openssl rand -hex 32)" "$E" "$E" > "$E/env"
chown -R root:doctordb "$E"; chmod 750 "$E"; chmod 640 "$E"/*
cat > /etc/systemd/system/doctor-db.service <<U
[Unit]
After=network-online.target
Wants=network-online.target
[Service]
User=doctordb
EnvironmentFile=$E/env
ExecStart=/usr/bin/python3 -B $C/server.py
StateDirectory=doctor-db
StateDirectoryMode=0700
Restart=always
RestartSec=3
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
CapabilityBoundingSet=
LimitCORE=0
[Install]
WantedBy=multi-user.target
U
chmod 644 /etc/systemd/system/doctor-db.service; systemctl daemon-reload; systemctl enable doctor-db >/dev/null 2>&1; systemctl restart doctor-db
SSHP="$(ss -tlnp 2>/dev/null | sed -n 's/.*[:]\([0-9]*\) .*sshd.*/\1/p' | sort -u)"; for p in ${SSHP:-22}; do ufw allow "$p/tcp" >/dev/null; done; ufw allow 8443/tcp >/dev/null; ufw --force enable >/dev/null
sleep 2; systemctl is-active --quiet doctor-db || { journalctl -u doctor-db -n 20 --no-pager; echo "Не запустилось"; exit 1; }
IP="$(curl -4 -fsS --max-time 10 https://api.ipify.org || hostname -I | cut -d' ' -f1)"; T="$(sed -n 's/^TOKEN=//p' "$E/env")"; P="$(openssl x509 -in "$E/cert.pem" -outform DER | openssl dgst -sha256 -r | cut -d' ' -f1)"
echo; echo "Готово. Скопируйте строку ниже целиком в doctor.env на Render. Никому её не показывайте и не присылайте в чат:"; echo
echo "DOCTOR_DB_REMOTE=doctordb://$T@$IP:8443/$P"; echo
