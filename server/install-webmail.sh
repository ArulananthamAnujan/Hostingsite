#!/usr/bin/env bash
# Hostral Mail: webmail at webmail.hostral.com.au for the mailboxes we sell.
#
# Roundcube (open source, GPL) in its official container, behind nginx, talking
# to the mail platform our mailboxes live on. Customers sign in with their full
# email address and mailbox password; neither is stored here. Safe to run again.
set -euo pipefail

HOST="${WEBMAIL_HOST:-webmail.hostral.com.au}"
MAIL="${WEBMAIL_MAIL_SERVER:-ax.email}"
# Reading mail goes through the local relay when it is installed (install-mailproxy.sh),
# and straight to the mail platform when it is not.
if [ -n "$(docker ps -q -f name=^hostral-mailrelay$ 2>/dev/null)" ] && [ "${WEBMAIL_DIRECT:-0}" != 1 ]; then
  IMAP_HOST="hostral-mailrelay"; IMAP_PORT=1144; NET="--network hostral-mail"
  IMAP_AUTH="\$config['imap_auth_type'] = 'LOGIN';
\$config['hostral_relay'] = 'hostral-mailrelay';"
else
  IMAP_HOST="ssl://$MAIL"; IMAP_PORT=993; IMAP_AUTH=""; NET=""
fi
DIR=/opt/hostral-webmail
mkdir -p "$DIR/config" "$DIR/db"

# Mailboxes that come with a website live on that website's server. Hostral's
# service writes down which domain is where; this add-on reads it at sign-in.
LIST=/var/lib/hostral/webmail
install -d -o hostral -g hostral -m 755 "$LIST"
rm -rf "$DIR/hostral_home" && cp -r "$(dirname "$0")/webmail/hostral_home" "$DIR/hostral_home" && chmod -R a+rX "$DIR/hostral_home"

# Browsers keep Hostral's look for a month under this name, so it changes when the look does.
LOOK="$(cat "$(dirname "$0")"/../vendor/webmail.css "$(dirname "$0")"/../vendor/webmail.js | sha256sum | cut -c1-10)"

# The logo the sign-in page and the header show.
install -m 644 "$(dirname "$0")/drive-logo.svg" /var/www/hostral/vendor/hostral-mail-logo.svg

cat > "$DIR/config/hostral.inc.php" <<'PHP'
<?php
$config['product_name'] = 'Hostral Mail';
$config['skin_logo'] = 'https://hostral.com.au/vendor/hostral-mail-logo-dark.svg';
$config['display_product_info'] = 0;
$config['support_url'] = 'mailto:support@hostral.com.au';
$config['username_domain'] = '';
$config['login_username_filter'] = 'email';
$config['session_lifetime'] = 60;
$config['ip_check'] = false;
$config['login_rate_limit'] = 5;
$config['draft_autosave'] = 60;
$config['mime_param_folding'] = 0;
$config['identities_level'] = 3;
$config['useragent'] = 'Hostral Mail';
// Newest first by arrival: this mail platform cannot sort by date itself, so asking for that is slow.
$config['message_sort_col'] = '';
$config['message_sort_order'] = 'DESC';
$config['archive_mbox'] = 'Archive';
$config['create_default_folders'] = true;
// The server remembers message lists between clicks instead of asking the mail platform every time.
// (Folder details are not remembered: with that on, the Sent folder dropped out of the "save a copy" choice.)
$config['messages_cache'] = 'db';
$config['messages_cache_ttl'] = '10d';
// Bold, lists and links when writing, as people expect.
$config['htmleditor'] = 1;
// One light look. A computer set to dark mode would otherwise get half of each.
$config['dark_mode_support'] = false;
// Replies start above the quoted message, and dates read like dates.
$config['reply_mode'] = 1;
$config['default_font'] = 'Arial';
$config['default_font_size'] = '11pt';
$config['date_long'] = 'D j M Y, g:i a';
$config['password_minimum_length'] = 10;
$config['password_confirm_current'] = true;
$config['password_driver'] = 'httpapi';
$config['password_httpapi_method'] = 'POST';
$config['password_httpapi_var_user'] = 'user';
$config['password_httpapi_var_curpass'] = 'curpass';
$config['password_httpapi_var_newpass'] = 'newpass';
$config['password_httpapi_expect'] = '/^ok$/';
PHP

# Changing a password inside the webmail goes through Hostral's own service.
# The two share a key that is made here, kept in root-only files and never shown.
if ! grep -q '^HOSTRAL_WEBMAIL_KEY=' /etc/hostral.env; then
  echo "HOSTRAL_WEBMAIL_KEY=$(openssl rand -hex 24)" >> /etc/hostral.env
  systemctl restart hostral
fi
( umask 077
  printf "<?php\n\$config['password_httpapi_url'] = 'https://api.hostral.com.au/webmail/password/%s';\n" \
    "$(grep '^HOSTRAL_WEBMAIL_KEY=' /etc/hostral.env | tail -1 | cut -d= -f2)" > "$DIR/config/hostral-password.inc.php" )
printf "<?php\n%s\n" "$IMAP_AUTH" > "$DIR/config/hostral-imap.inc.php"
chown 33:33 "$DIR/config/hostral-password.inc.php"   # the web server user inside the container

docker rm -f hostral-webmail >/dev/null 2>&1 || true
docker run -d --name hostral-webmail --restart unless-stopped $NET \
  -p 127.0.0.1:8090:80 \
  -e ROUNDCUBEMAIL_DEFAULT_HOST="$IMAP_HOST" \
  -e ROUNDCUBEMAIL_DEFAULT_PORT="$IMAP_PORT" \
  -e ROUNDCUBEMAIL_SMTP_SERVER="ssl://$MAIL" \
  -e ROUNDCUBEMAIL_SMTP_PORT=465 \
  -e ROUNDCUBEMAIL_DB_TYPE=sqlite \
  -e ROUNDCUBEMAIL_SKIN=elastic \
  -e ROUNDCUBEMAIL_PLUGINS=archive,markasjunk,password,hostral_home \
  -e ROUNDCUBEMAIL_UPLOAD_MAX_FILESIZE=20M \
  -v "$DIR/config:/var/roundcube/config" \
  -v "$DIR/db:/var/roundcube/db" \
  -v "$DIR/hostral_home:/var/www/html/plugins/hostral_home:ro" \
  -v "$LIST:/var/roundcube/home:ro" \
  roundcube/roundcubemail:1.7.7-apache >/dev/null

cat > /etc/nginx/sites-available/hostral-webmail <<NGINX
server {
    listen 80;
    server_name $HOST;
    client_max_body_size 25m;
    # Send text compressed, and let browsers keep the program's own files so
    # they are not downloaded again on every visit (their addresses change
    # when the files do).
    gzip on;
    gzip_proxied any;
    gzip_comp_level 5;
    gzip_min_length 512;
    gzip_types text/css application/javascript application/json image/svg+xml text/plain;
    location ~* ^/static\\.php/(program|skins|plugins)/.+\.(js|css|png|gif|svg|ico|woff2?|ttf)\$ {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host \$host;
        expires 30d;
        add_header Cache-Control "public";
    }
    location = /forgot {
        default_type text/html;
        alias /var/www/hostral/vendor/mail-forgot.html;
    }
    location / {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
        # Hostral's look, wording, and the mailbox layout (ribbon, tabs, search in the bar).
        proxy_set_header Accept-Encoding "";
        sub_filter_once off;
        sub_filter '</head>' '<link rel="stylesheet" href="https://hostral.com.au/vendor/webmail.css?v=$LOOK"><script src="https://hostral.com.au/vendor/webmail.js?v=$LOOK" defer></script></head>';
        sub_filter '>Username<' '>Email address<';
        sub_filter '>Login<' '>Sign in<';
    }
}
NGINX
ln -sf /etc/nginx/sites-available/hostral-webmail /etc/nginx/sites-enabled/hostral-webmail
nginx -t && systemctl reload nginx
certbot --nginx -d "$HOST" --non-interactive --redirect >/dev/null 2>&1 || echo "certificate not issued yet; run: certbot --nginx -d $HOST"
echo "Hostral Mail is at https://$HOST"
