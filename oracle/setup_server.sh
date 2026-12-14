#!/usr/bin/env bash
# 레몽 챗봇 - 오라클 클라우드(Ubuntu 22.04/24.04, ARM 또는 x86) 처음 한 번 설치.
# 배포.cmd --setup 이 서버에 올린 뒤 이 파일을 실행한다. 여러 번 실행해도 괜찮다.
#   bash setup_server.sh [도메인]      도메인을 안 주면 공인 IP 로 <IP>.sslip.io 주소를 만든다(HTTPS 자동 인증서 가능)
set -euo pipefail
APP=/opt/lemong
DOMAIN="${1:-}"
if [ -z "$DOMAIN" ]; then
  IP=$(curl -s --max-time 10 https://ifconfig.me || curl -s --max-time 10 https://api.ipify.org)
  DOMAIN="$(echo "$IP" | tr . -).sslip.io"
fi
echo "== 주소: https://$DOMAIN"

echo "== 1/5 기본 패키지"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip curl gnupg debian-keyring debian-archive-keyring apt-transport-https iptables-persistent

echo "== 2/5 HTTPS 웹 서버(Caddy: 인증서를 자동으로 받아 붙여 준다)"
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -y && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y caddy
fi
sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
$DOMAIN {
    encode gzip
    reverse_proxy 127.0.0.1:8000
}
EOF

echo "== 3/5 방화벽(오라클 Ubuntu 이미지는 서버 안 방화벽이 80·443을 막아 둔다)"
for p in 80 443; do
  sudo iptables -C INPUT -p tcp --dport $p -m state --state NEW -j ACCEPT 2>/dev/null || \
    sudo iptables -I INPUT 6 -p tcp --dport $p -m state --state NEW -j ACCEPT
done
sudo netfilter-persistent save

echo "== 4/5 파이썬 가상환경"
sudo mkdir -p "$APP" && sudo chown "$USER:$USER" "$APP"
[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements_server.txt"

echo "== 5/5 자동 실행 서비스(서버가 다시 켜져도, 챗봇이 멈춰도 자동으로 다시 켠다)"
[ -f /etc/lemong.env ] || echo 'LEMONG_ARGS=--no-llm --no-vision' | sudo tee /etc/lemong.env >/dev/null
sudo tee /etc/systemd/system/lemong.service >/dev/null <<EOF
[Unit]
Description=Lemong chatbot
After=network.target

[Service]
User=$USER
WorkingDirectory=$APP
EnvironmentFile=-/etc/lemong.env
Environment=PYTHONIOENCODING=utf-8
ExecStart=$APP/.venv/bin/python app.py --port 8000 \$LEMONG_ARGS
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now lemong
sudo systemctl restart lemong caddy
sleep 3
systemctl is-active lemong && echo "== 완료: https://$DOMAIN  (처음 인증서 받는 데 1분쯤 걸릴 수 있음)"
echo "$DOMAIN" > "$APP/.domain"
