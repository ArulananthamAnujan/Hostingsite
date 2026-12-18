#!/usr/bin/env bash
#
# Sets up the SynapVex provisioning service on a fresh Ubuntu 22.04 or 24.04
# server. Run it once, as root, on the server itself:
#
#     sudo bash install.sh api.synapvex.com.au
#
# It installs the service, asks for your keys, turns on TLS and starts
# everything. Safe to run again: it skips what is already done.
#
# Point an A record for the hostname at this server BEFORE running, or the
# certificate step will fail and you will have to run it again.

set -euo pipefail

HOST="${1:-}"
APP=/opt/synapvex
DATA=/var/lib/synapvex
ENVFILE=/etc/synapvex.env
USER=synapvex

say()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\n\033[1;33m!!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run this with sudo"
[ -n "$HOST" ] || die "give the hostname: sudo bash install.sh api.synapvex.com.au"
[ -f "$(dirname "$0")/app.py" ] || die "run this from the folder holding app.py"

SRC="$(cd "$(dirname "$0")" && pwd)"

say "Checking that $HOST points here"
MINE=$(curl -fsS --max-time 10 https://api.ipify.org || echo "")
THEIRS=$(getent hosts "$HOST" | awk '{print $1}' | head -1 || echo "")
if [ -n "$MINE" ] && [ -n "$THEIRS" ] && [ "$MINE" != "$THEIRS" ]; then
  warn "$HOST resolves to $THEIRS but this server is $MINE."
  warn "The certificate step will fail. Fix the A record, then run this again."
  read -rp "Carry on anyway? [y/N] " go
  [ "${go,,}" = "y" ] || exit 1
fi
[ -n "$MINE" ] && say "This server's public IP is $MINE — whitelist it in Synergy"

say "Installing packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip nginx certbot python3-certbot-nginx curl ufw

say "Creating the service account and folders"
id -u "$USER" >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin "$USER"
mkdir -p "$APP" "$DATA"
cp -f "$SRC"/*.py "$APP"/
cp -f "$SRC"/README.md "$APP"/ 2>/dev/null || true
chown -R "$USER:$USER" "$APP" "$DATA"
chmod 750 "$DATA"

say "Installing Python dependencies"
[ -d "$APP/venv" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q flask requests gunicorn
chown -R "$USER:$USER" "$APP/venv"

# ---------------------------------------------------------------- secrets
#
# Typed here, straight into a root-only file. They are never echoed, never
# written to shell history, and never leave this machine.

if [ -f "$ENVFILE" ]; then
  say "$ENVFILE already exists — leaving your keys alone"
else
  say "Your keys. Nothing you type here is shown on screen."
  echo "   Synergy: Account Functions -> API Information"
  echo "   Stripe:  Developers -> API keys (the secret key, starts sk_)"
  echo

  read -rp  "  Synergy reseller ID : " SW_ID
  read -rsp "  Synergy API key     : " SW_KEY; echo
  read -rsp "  Stripe secret key   : " STRIPE_KEY; echo
  read -rp  "  Backblaze key ID    : " B2_ID
  read -rsp "  Backblaze app key   : " B2_KEY; echo

  case "$STRIPE_KEY" in
    pk_*) die "that is the publishable key; the secret key starts with sk_" ;;
    sk_live_*) warn "that is a LIVE Stripe key: real cards will be charged" ;;
  esac

  umask 077
  cat > "$ENVFILE" <<ENVEOF
SYNERGY_RESELLER_ID=$SW_ID
SYNERGY_API_KEY=$SW_KEY
STRIPE_SECRET_KEY=$STRIPE_KEY
STRIPE_WEBHOOK_SECRET=
B2_KEY_ID=$B2_ID
B2_APPLICATION_KEY=$B2_KEY
PROVISION_SECRET=$(openssl rand -hex 32)
PROVISION_DB=$DATA/provision.db
SYNAPVEX_SITE_URL=https://synapvex.com.au
SYNAPVEX_NAMESERVERS=ns1.synergywholesale.com,ns2.synergywholesale.com
ENVEOF
  chmod 600 "$ENVFILE"; chown root:root "$ENVFILE"
  unset SW_KEY STRIPE_KEY B2_KEY
  say "Saved to $ENVFILE, readable by root only"
fi

say "Writing the service"
cat > /etc/systemd/system/synapvex.service <<UNITEOF
[Unit]
Description=SynapVex provisioning
After=network-online.target

[Service]
User=$USER
EnvironmentFile=$ENVFILE
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/gunicorn -w 2 -b 127.0.0.1:8080 --access-logfile - app:app
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DATA

[Install]
WantedBy=multi-user.target
UNITEOF

say "Writing the nightly storage meter"
cat > /etc/systemd/system/synapvex-meter.service <<METEREOF
[Unit]
Description=SynapVex storage meter

[Service]
Type=oneshot
User=$USER
EnvironmentFile=$ENVFILE
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/python meter_all.py
METEREOF
cat > /etc/systemd/system/synapvex-meter.timer <<TIMEREOF
[Unit]
Description=Meter storage nightly

[Timer]
OnCalendar=*-*-* 03:17:00
Persistent=true

[Install]
WantedBy=timers.target
TIMEREOF

systemctl daemon-reload
systemctl enable --now synapvex.service synapvex-meter.timer

say "Configuring nginx for $HOST"
cat > /etc/nginx/sites-available/synapvex <<NGINXEOF
server {
    listen 80;
    server_name $HOST;

    # The order page is the only route a customer's browser touches.
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # Stripe must reach the webhook. The body has to arrive byte for byte or
    # the signature will not verify, so nothing may rewrite it.
    location /webhooks/stripe {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host \$host;
        proxy_request_buffering off;
    }

    client_max_body_size 1m;
}
NGINXEOF
ln -sf /etc/nginx/sites-available/synapvex /etc/nginx/sites-enabled/synapvex
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

say "Opening the firewall"
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 'Nginx Full' >/dev/null 2>&1 || true
ufw --force enable >/dev/null 2>&1 || true

say "Getting a TLS certificate"
if certbot --nginx -d "$HOST" --non-interactive --agree-tos \
     --register-unsafely-without-email --redirect; then
  say "TLS is on and renews itself"
else
  warn "The certificate failed — almost always a DNS record that is not live yet."
  warn "Fix the A record for $HOST, then run:  certbot --nginx -d $HOST"
fi

say "Checking it answers"
sleep 2
if curl -fsS --max-time 10 "http://127.0.0.1:8080/health" >/dev/null; then
  say "The service is up."
else
  warn "It is not answering. Look at:  journalctl -u synapvex -n 50"
fi

cat <<DONEEOF

  Done. Three things left, all outside this script:

  1. Whitelist ${MINE:-this server's IP} in Synergy
     Account Functions -> API Information

  2. Add the Stripe webhook
     https://$HOST/webhooks/stripe  for checkout.session.completed
     Then put its signing secret into $ENVFILE as STRIPE_WEBHOOK_SECRET
     and run:  systemctl restart synapvex

  3. Paste https://$HOST into your site
     Admin -> Infrastructure -> Order server

  Useful afterwards:
     journalctl -u synapvex -f        watch it work
     systemctl restart synapvex       after changing $ENVFILE
     curl https://$HOST/health        check from outside

DONEEOF
