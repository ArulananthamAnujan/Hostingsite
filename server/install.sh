#!/usr/bin/env bash
#
# Sets up the Hostral provisioning service on a fresh Ubuntu 22.04 or 24.04
# server. Run it once, as root, on the server itself:
#
#     sudo bash install.sh api.hostral.com.au hostral.com.au
#
# The first name is the order server. The second is optional: give it and the
# public website is served from this box too, so one command leaves you with a
# site that sells and a server that provisions.
#
# It installs everything, asks for your keys, turns on TLS and starts up.
# Safe to run again: it skips what is already done.
#
# Point A records for BOTH names at this server before running, or the
# certificate step fails and you have to run it again.

set -euo pipefail

HOST="${1:-}"
SITE="${2:-}"
APP=/opt/hostral
DATA=/var/lib/hostral
ENVFILE=/etc/hostral.env
USER=hostral

say()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\n\033[1;33m!!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run this with sudo"
[ -n "$HOST" ] || die "give the hostname: sudo bash install.sh api.hostral.com.au [hostral.com.au]"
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
if [ -n "$SITE" ] && [ -n "$MINE" ]; then
  SITEIP=$(getent hosts "$SITE" | awk '{print $1}' | head -1 || echo "")
  if [ -n "$SITEIP" ] && [ "$MINE" != "$SITEIP" ]; then
    warn "$SITE resolves to $SITEIP, not $MINE. Its certificate will fail too."
  fi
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
  echo
  echo "   Outgoing mail, for the welcome email each customer receives."
  echo "   Use a mailbox on your own domain, such as hello@hostral.com.au."
  read -rp  "  SMTP host           : " M_HOST
  read -rp  "  SMTP port (465/587) : " M_PORT
  read -rp  "  SMTP username       : " M_USER
  read -rsp "  SMTP password       : " M_PASS; echo
  read -rp  "  From address        : " M_FROM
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
HOSTRAL_SITE_URL=https://${SITE:-hostral.com.au}
HOSTRAL_SMTP_HOST=$M_HOST
HOSTRAL_SMTP_PORT=${M_PORT:-465}
HOSTRAL_SMTP_USER=$M_USER
HOSTRAL_SMTP_PASS=$M_PASS
HOSTRAL_MAIL_FROM=$M_FROM
HOSTRAL_NAMESERVERS=ns1.nameserver.net.au,ns2.nameserver.net.au,ns3.nameserver.net.au
ENVEOF
  chmod 600 "$ENVFILE"; chown root:root "$ENVFILE"
  unset SW_KEY STRIPE_KEY B2_KEY M_PASS
  say "Saved to $ENVFILE, readable by root only"
fi

say "Writing the service"
QUIET=""      # newer versions try to write a control file where the service may not, and log an error each time they start
"$APP/venv/bin/gunicorn" --help 2>/dev/null | grep -q -- "--no-control-socket" && QUIET="--no-control-socket "
cat > /etc/systemd/system/hostral.service <<UNITEOF
[Unit]
Description=Hostral provisioning
After=network-online.target

[Service]
User=$USER
EnvironmentFile=$ENVFILE
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/gunicorn -w 1 --threads 24 --timeout 120 -b 127.0.0.1:8080 $QUIET--access-logfile - app:app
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
cat > /etc/systemd/system/hostral-meter.service <<METEREOF
[Unit]
Description=Hostral storage meter

[Service]
Type=oneshot
User=$USER
EnvironmentFile=$ENVFILE
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/python meter_all.py
METEREOF
cat > /etc/systemd/system/hostral-meter.timer <<TIMEREOF
[Unit]
Description=Meter storage nightly

[Timer]
OnCalendar=*-*-* 03:17:00
Persistent=true

[Install]
WantedBy=timers.target
TIMEREOF

systemctl daemon-reload
systemctl enable --now hostral.service hostral-meter.timer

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

    # Website files and pictures come through here on their way to a hosting
    # account (up to 60 MB each), and a backup or an install can take a minute.
    client_max_body_size 64m;
    proxy_read_timeout 180s;
    proxy_send_timeout 180s;
}
NGINXEOF
ln -sf /etc/nginx/sites-available/synapvex /etc/nginx/sites-enabled/synapvex
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

if [ -n "$SITE" ]; then
  say "Publishing the website at $SITE"
  mkdir -p /var/www/hostral
  # The site is a set of pages plus its vendor and brand folders. Copy from the
  # repo if it sits beside this script, else leave a placeholder so nginx has
  # something to serve and the certificate can still be issued.
  if [ -f "$SRC/../index.html" ]; then
    # The public copy has supplier names and wholesale costs taken out and
    # the order server's address put in. Never serve the working file as is.
    python3 "$SRC/build_public.py" "$SRC/../index.html" /var/www/hostral/index.html "https://$HOST" "https://$SITE" \
      || die "could not build the public site"
    [ -d "$SRC/../brand" ] && cp -rf "$SRC/../brand" /var/www/hostral/
    [ -d "$SRC/../vendor" ] && cp -rf "$SRC/../vendor" /var/www/hostral/
    say "Copied the site from the repository"
  elif [ ! -f /var/www/hostral/index.html ]; then
    printf '<!DOCTYPE html><title>Hostral</title><p>Upload index.html to /var/www/hostral/\n' \
      > /var/www/hostral/index.html
    warn "No index.html found beside the script — put yours in /var/www/hostral/"
  fi
  chown -R www-data:www-data /var/www/hostral

  cat > /etc/nginx/conf.d/hostral-keep.conf <<'KEEPEOF'
map $arg_v $hostral_keep {
    ""      "public, max-age=3600";
    default "public, max-age=2592000, immutable";
}
KEEPEOF
  mkdir -p /etc/nginx/snippets
  cp -f "$SRC/nginx-safe.conf" /etc/nginx/snippets/hostral-safe.conf
  cat > /etc/nginx/sites-available/hostral-site <<SITEEOF
server {
    listen 80;
    server_name $SITE www.$SITE;
    root /var/www/hostral;
    index index.html;

$(sed "s/HOSTRAL_SITE/$SITE/g" "$SRC/nginx-pages.conf")

    # Files asked for by version (dash.js?v=...) never change under that name;
    # the rest of this folder may, so browsers check back within the hour.
    location /vendor/ {
        add_header Cache-Control \$hostral_keep;
        include snippets/hostral-safe.conf;
    }

    # The page changes when you redeploy; the brand files almost never do.
    location /brand/ {
        expires 30d;
        add_header Cache-Control "public, immutable";
        include snippets/hostral-safe.conf;
    }

    gzip on;
    gzip_types text/html text/css application/javascript image/svg+xml;
    client_max_body_size 1m;
}
SITEEOF
  ln -sf /etc/nginx/sites-available/hostral-site /etc/nginx/sites-enabled/hostral-site
  nginx -t && systemctl reload nginx
fi

say "Opening the firewall"
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 'Nginx Full' >/dev/null 2>&1 || true
ufw --force enable >/dev/null 2>&1 || true

say "Getting TLS certificates"
CERT_ARGS=(-d "$HOST")
if [ -n "$SITE" ]; then
  CERT_ARGS+=(-d "$SITE")
  # www only if it actually resolves here; certbot fails the whole run otherwise
  if [ "$(getent hosts "www.$SITE" | awk '{print $1}' | head -1)" = "${MINE:-x}" ]; then
    CERT_ARGS+=(-d "www.$SITE")
  else
    warn "www.$SITE does not point here yet, so it is left out of the certificate"
  fi
fi
if certbot --nginx "${CERT_ARGS[@]}" --non-interactive --agree-tos \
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
  warn "It is not answering. Look at:  journalctl -u hostral -n 50"
fi

cat <<DONEEOF

  Done. Three things left, all outside this script:

  1. Whitelist ${MINE:-the server IP} in Synergy
     Account Functions -> API Information

  2. Add the Stripe webhook
     https://$HOST/webhooks/stripe  for checkout.session.completed
     Then put its signing secret into $ENVFILE as STRIPE_WEBHOOK_SECRET
     and run:  systemctl restart hostral

  3. Open ${SITE:+https://$SITE} and place one test order

  To redeploy the site later, copy index.html into /var/www/hostral/ —
  no restart needed, it is a static file.

  Useful afterwards:
     journalctl -u hostral -f        watch it work
     systemctl restart hostral       after changing $ENVFILE
     curl https://$HOST/health        check from outside

DONEEOF
