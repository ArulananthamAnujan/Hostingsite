#!/usr/bin/env bash
#
# Sets up Hostral Drive: a Nextcloud instance whose storage lives in your
# Backblaze B2 bucket, so every Drive customer gets a real sign-in rather
# than an API key.
#
#     sudo bash install-drive.sh drive.hostral.com.au
#
# Run it on the same box as install.sh, after that script. Point an A record
# for the hostname here first.
#
# What you end up with: customers sign in at https://drive.hostral.com.au
# with their email address, see a normal file manager, and can install the
# desktop and phone apps. Their quota is whatever they bought. The files sit
# in B2 at about a cent a gigabyte a month.

set -euo pipefail

HOST="${1:-}"
DIR=/opt/hostral-drive
ENVFILE=/etc/hostral.env

say()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\n\033[1;33m!!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

# Ask for a secret without showing it, and keep asking until something
# arrives: pastes into a web console sometimes land empty. Only the length
# is echoed back, so you can tell the paste worked without it being on screen.
ask_secret() {  # ask_secret VAR "label" MINLEN
  local __v=""
  while :; do
    read -rsp "  $2: " __v; echo
    if [ "${#__v}" -ge "$3" ]; then echo "    got ${#__v} characters"; break; fi
    echo "    that was ${#__v} characters, expected at least $3 - try again"
  done
  printf -v "$1" '%s' "$__v"
}
ask() {  # ask VAR "label"  (visible, must not be empty)
  local __v=""
  while [ -z "$__v" ]; do read -rp "  $2: " __v; done
  printf -v "$1" '%s' "$__v"
}

[ "$(id -u)" -eq 0 ] || die "run this with sudo"
[ -n "$HOST" ] || die "give the hostname: sudo bash install-drive.sh drive.hostral.com.au"

say "Checking that $HOST points here"
MINE=$(curl -fsS --max-time 10 https://api.ipify.org || echo "")
THEIRS=$(getent hosts "$HOST" | awk '{print $1}' | head -1 || echo "")
if [ -n "$MINE" ] && [ -n "$THEIRS" ] && [ "$MINE" != "$THEIRS" ]; then
  warn "$HOST resolves to $THEIRS, not $MINE — the certificate step will fail."
  read -rp "Carry on anyway? [y/N] " go
  [ "${go,,}" = "y" ] || exit 1
fi

say "Installing Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
apt-get install -y -qq nginx certbot python3-certbot-nginx apache2-utils

# ------------------------------------------------------------------ bucket
#
# One bucket holds every customer's files. Nextcloud keeps them apart and
# enforces each quota, so there is nothing per-customer to create here.

say "Your Backblaze bucket for Drive"
echo "   Make a PRIVATE bucket in Backblaze first, then an application key"
echo "   scoped to it. Object Lock OFF: Nextcloud rewrites objects and"
echo "   cannot work against a locked bucket."
echo

if [ -f "$DIR/.env" ]; then
  say "$DIR/.env already exists — leaving your settings alone"
else
  ask B2_BUCKET   "B2 bucket name        "
  ask B2_ENDPOINT "B2 endpoint host      "
  echo      "    (from the bucket page, e.g. s3.us-west-004.backblazeb2.com)"
  ask B2_REGION   "B2 region             "
  ask B2_KEY_ID   "B2 key ID             "
  ask_secret B2_APP_KEY "B2 application key    " 20
  echo
  echo "   Outgoing mail: new customers are emailed a link to set their"
  echo "   password, so the drive must be able to send. Any mailbox works,"
  echo "   including one from your own Synergy email hosting."
  ask SMTP_HOST   "SMTP host             "
  ask SMTP_PORT   "SMTP port (465 or 587)"
  ask SMTP_USER   "SMTP username         "
  ask_secret SMTP_PASS "SMTP password         " 6
  ask MAIL_FROM   "From address          "
  ask NC_ADMIN    "Drive admin username  "
  ask_secret NC_PASS "Drive admin password  " 12

  [ -n "$NC_PASS" ] || die "the admin password cannot be empty"

  mkdir -p "$DIR"
  umask 077
  cat > "$DIR/.env" <<DENVEOF
NEXTCLOUD_ADMIN_USER=$NC_ADMIN
NEXTCLOUD_ADMIN_PASSWORD=$NC_PASS
NEXTCLOUD_TRUSTED_DOMAINS=$HOST
OVERWRITEPROTOCOL=https
OVERWRITECLIURL=https://$HOST
OBJECTSTORE_S3_BUCKET=$B2_BUCKET
OBJECTSTORE_S3_HOST=$B2_ENDPOINT
OBJECTSTORE_S3_REGION=$B2_REGION
OBJECTSTORE_S3_KEY=$B2_KEY_ID
OBJECTSTORE_S3_SECRET=$B2_APP_KEY
OBJECTSTORE_S3_PORT=443
OBJECTSTORE_S3_SSL=true
OBJECTSTORE_S3_USEPATH_STYLE=true
OBJECTSTORE_S3_AUTOCREATE=false
SMTP_HOST=$SMTP_HOST
SMTP_PORT=$SMTP_PORT
SMTP_SECURE=$([ "$SMTP_PORT" = "465" ] && echo ssl || echo tls)
SMTP_NAME=$SMTP_USER
SMTP_PASSWORD=$SMTP_PASS
MAIL_FROM_ADDRESS=${MAIL_FROM%@*}
MAIL_DOMAIN=${MAIL_FROM#*@}
POSTGRES_DB=nextcloud
POSTGRES_USER=nextcloud
POSTGRES_PASSWORD=$(openssl rand -hex 24)
DENVEOF
  chmod 600 "$DIR/.env"

  # The provisioning service needs to reach the drive as admin.
  if [ -f "$ENVFILE" ] && ! grep -q '^DRIVE_URL=' "$ENVFILE"; then
    {
      echo "DRIVE_URL=https://$HOST"
      echo "DRIVE_ADMIN_USER=$NC_ADMIN"
      echo "DRIVE_ADMIN_PASS=$NC_PASS"
    } >> "$ENVFILE"
    say "Added the drive's details to $ENVFILE"
  fi
  unset B2_APP_KEY NC_PASS SMTP_PASS
fi

say "Writing the stack"
cat > "$DIR/docker-compose.yml" <<'COMPOSEEOF'
services:
  db:
    image: postgres:16-alpine
    restart: unless-stopped
    env_file: .env
    volumes:
      - db:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
    restart: unless-stopped

  app:
    image: nextcloud:30-apache
    restart: unless-stopped
    depends_on: [db, redis]
    env_file: .env
    environment:
      POSTGRES_HOST: db
      REDIS_HOST: redis
    ports:
      - "127.0.0.1:8081:80"
    volumes:
      # Config and apps are local; the files themselves live in B2.
      - nextcloud:/var/www/html

volumes:
  db:
  nextcloud:
COMPOSEEOF

say "Starting it (the first run takes a few minutes)"
cd "$DIR"
docker compose up -d
sleep 45

say "Switching on team folders (one shared space per customer team)"
for attempt in 1 2 3 4 5 6; do
  if docker compose exec -T -u www-data app php occ status 2>/dev/null | grep -q "installed: true"; then
    docker compose exec -T -u www-data app php occ app:install groupfolders 2>/dev/null \
      || docker compose exec -T -u www-data app php occ app:enable groupfolders \
      || warn "Team folders did not switch on. Run by hand: docker compose exec -u www-data app php occ app:install groupfolders"
    break
  fi
  sleep 20
done

say "Configuring nginx for $HOST"
cat > /etc/nginx/sites-available/hostral-drive <<NGINXEOF
server {
    listen 80;
    server_name $HOST;

    # Customers sync whole folders; the default 1m body would break uploads.
    client_max_body_size 10G;
    client_body_timeout 300s;

    location / {
        proxy_pass http://127.0.0.1:8081;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_read_timeout 300s;
    }

    # The desktop and phone clients look for these.
    location /.well-known/carddav { return 301 \$scheme://\$host/remote.php/dav; }
    location /.well-known/caldav  { return 301 \$scheme://\$host/remote.php/dav; }
}
NGINXEOF
ln -sf /etc/nginx/sites-available/hostral-drive /etc/nginx/sites-enabled/hostral-drive
nginx -t && systemctl reload nginx

say "Getting a TLS certificate"
certbot --nginx -d "$HOST" --non-interactive --agree-tos \
  --register-unsafely-without-email --redirect \
  || warn "Certificate failed — fix the A record then run: certbot --nginx -d $HOST"

say "Restarting the order server so it picks up the drive"
systemctl restart hostral 2>/dev/null || warn "could not restart hostral - do it by hand"

cat <<DONEEOF

  Hostral Drive is at https://$HOST

  Sign in as the admin you just set and check Settings -> Administration
  -> Overview for warnings before you sell anything.

  A Drive order now creates a customer sign-in automatically. To test it
  without a customer:

    cd /opt/hostral && venv/bin/python -c \\
      "from drive import Drive; print(Drive.from_env().create_customer('test@example.com', 100))"

  Two things worth knowing:

  * Object Lock must be OFF on this bucket. Nextcloud rewrites objects and
    a locked bucket breaks it. The backup product in b2.py is where Object
    Lock belongs.

  * Everything is in one bucket. Deleting that bucket deletes every
    customer's files at once, so treat it accordingly.

DONEEOF
