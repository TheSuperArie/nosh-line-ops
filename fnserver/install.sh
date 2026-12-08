#!/bin/bash
# התקנת שרת הפונקציות של נווה שלום על maxi-server (פעם אחת):
#   curl -fsSL https://raw.githubusercontent.com/TheSuperArie/nosh-line-ops/main/fnserver/install.sh | sudo bash
# מה זה עושה: מתקין Deno, מוריד את הקוד ל-/opt/nosh-ops, שואל את מפתח Gemini (לא נשמר בגיטהאב),
# מפעיל שירות nosh-fn שעולה לבד, עדכון אוטומטי מגיטהאב כל 5 דקות, ופותח כתובת HTTPS דרך Tailscale Funnel.
set -e
RUN_USER=${SUDO_USER:-ubuntu}
echo "== 1/6 חבילות"
apt-get install -y -qq git unzip curl >/dev/null

echo "== 2/6 Deno"
if [ ! -x /usr/local/bin/deno ]; then
  case "$(uname -m)" in aarch64|arm64) A=aarch64-unknown-linux-gnu ;; *) A=x86_64-unknown-linux-gnu ;; esac
  curl -fsSL -o /tmp/deno.zip "https://github.com/denoland/deno/releases/latest/download/deno-$A.zip"
  unzip -o -q /tmp/deno.zip -d /usr/local/bin && rm -f /tmp/deno.zip && chmod +x /usr/local/bin/deno
fi
/usr/local/bin/deno --version | head -1

echo "== 3/6 קוד"
if [ -d /opt/nosh-ops/.git ]; then git -C /opt/nosh-ops pull -q; else git clone -q --depth 1 https://github.com/TheSuperArie/nosh-line-ops /opt/nosh-ops; fi
chown -R "$RUN_USER" /opt/nosh-ops

echo "== 4/6 סודות"
if ! grep -q '^GEMINI_API_KEY=.' /etc/nosh-fn.env 2>/dev/null; then
  read -rsp "הדבק את מפתח ה-Gemini (לא יוצג) ולחץ Enter: " K < /dev/tty; echo
  printf 'GEMINI_API_KEY=%s\nBASE44_APP_ID=69519597f53c7bd92a68be0f\n' "$K" > /etc/nosh-fn.env
fi
chmod 600 /etc/nosh-fn.env

echo "== 5/6 שירות + עדכון אוטומטי"
cat > /etc/systemd/system/nosh-fn.service <<EOF
[Unit]
Description=Neve Shalom functions server
After=network-online.target
[Service]
User=$RUN_USER
EnvironmentFile=/etc/nosh-fn.env
Environment=DENO_DIR=/home/$RUN_USER/.cache/deno
ExecStart=/usr/local/bin/deno run --allow-net --allow-env --allow-read /opt/nosh-ops/fnserver/server.ts
Restart=always
RestartSec=3
MemoryMax=400M
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/nosh-fn-update.service <<EOF
[Unit]
Description=Pull nosh-fn code from GitHub
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/nosh-ops/fnserver/update.sh
EOF
cat > /etc/systemd/system/nosh-fn-update.timer <<EOF
[Unit]
Description=Pull nosh-fn code every 5 minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now nosh-fn nosh-fn-update.timer
sleep 4
curl -s http://127.0.0.1:8787/health; echo

echo "== 6/6 כתובת HTTPS (Tailscale Funnel)"
tailscale funnel --bg 8787 || echo "!! אם הופיע קישור לאישור Funnel - פתח אותו, אשר, והרץ שוב: sudo tailscale funnel --bg 8787"
tailscale funnel status
echo "== סיום. שלח ל-Claude את הכתובת https://....ts.net שמופיעה למעלה"
