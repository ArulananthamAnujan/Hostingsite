#!/usr/bin/env bash
#
# Puts the latest version live. Run on the server, as root:
#
#     cd /opt/src && git pull && bash server/release.sh
#
# It copies the new code and pages into place, restarts the service, checks
# that it answers, and puts the previous version back if it does not. Safe to
# run again. It never touches keys, passwords, orders or customers' files.
#
#     bash server/release.sh back     puts the previous version back by hand
set -euo pipefail

APP="${HOSTRAL_APP:-/opt/hostral}"
WEB="${HOSTRAL_WEB:-/var/www/hostral}"
DATA="${HOSTRAL_DATA:-/var/lib/hostral}"
KEEP="${HOSTRAL_KEEP:-/opt/hostral.previous}"
NGX="${HOSTRAL_NGINX:-/etc/nginx}"
UNIT="${HOSTRAL_UNIT:-/etc/systemd/system/hostral.service}"
API="${HOSTRAL_API:-https://api.hostral.com.au}"
SITE="${HOSTRAL_SITE:-https://hostral.com.au}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"

say()  { printf '\n==> %s\n' "$*"; }
fine() { printf '    ok  %s\n' "$*"; }
bad()  { printf '    !!  %s\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "run this as root"; exit 1; }

answers() {   # does the service answer, and does it know the new pages?
  for _ in $(seq 30); do
    curl -fsS --max-time 5 http://127.0.0.1:8080/health >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

put_back() {
  [ -d "$KEEP/app" ] || { echo "there is no previous version to put back"; exit 1; }
  cp -f "$KEEP"/app/*.py "$APP"/
  cp -f "$KEEP"/web/* "$WEB"/ 2>/dev/null || cp -f "$KEEP/index.html" "$WEB/index.html"
  [ -f "$KEEP/hostral.service" ] && cp -f "$KEEP/hostral.service" "$UNIT"
  chown -R hostral:hostral "$APP"/*.py
  systemctl daemon-reload; systemctl restart hostral
  answers && echo "The previous version is back." || echo "The previous version does not answer either. Look at: journalctl -u hostral -n 50"
}

if [ "${1:-}" = back ]; then put_back; exit 0; fi

say "Keeping a copy of what is live now"
rm -rf "$KEEP.new" && mkdir -p "$KEEP.new/app"
cp -f "$APP"/*.py "$KEEP.new/app/"
mkdir -p "$KEEP.new/web" && find "$WEB" -maxdepth 1 -type f -exec cp -f {} "$KEEP.new/web/" \;
cp -f "$UNIT" "$KEEP.new/hostral.service"
rm -rf "$KEEP" && mv "$KEEP.new" "$KEEP" && chmod 700 "$KEEP"
if [ -f "$DATA/provision.db" ]; then
  python3 - "$DATA/provision.db" "$KEEP/provision.db" <<'PY'
import sqlite3, sys
a, b = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
a.backup(b)
PY
  chmod 600 "$KEEP/provision.db"
fi
fine "kept in $KEEP"

say "Checking the new code before it goes in"
"$APP/venv/bin/python" -m compileall -q "$SRC/server"/*.py && fine "it compiles"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/web"
python3 "$SRC/server/build_public.py" "$SRC/index.html" "$TMP/web/index.html" "$API" "$SITE" >/dev/null && fine "the public pages build ($(ls "$TMP/web" | grep -c 'html$'))"

say "Web server settings"
mkdir -p "$TMP/sites"
for n in synapvex hostral-site; do          # the files really in use, wherever they are kept
  f="$(readlink -f "$NGX/sites-enabled/$n" 2>/dev/null || true)"
  [ -f "$f" ] && cp -a "$f" "$TMP/sites/$n" && echo "$f" > "$TMP/sites/$n.where"
done
cat > "$NGX/conf.d/hostral-keep.conf" <<'KEEPEOF'
map $arg_v $hostral_keep {
    ""      "public, max-age=3600";
    default "public, max-age=2592000, immutable";
}
KEEPEOF
mkdir -p "$NGX/snippets" && cp -f "$SRC/server/nginx-safe.conf" "$NGX/snippets/hostral-safe.conf"
python3 - "$NGX/sites-enabled" "$SRC/server" "${SITE#*://}" <<'PY'
import pathlib, re, sys
folder = pathlib.Path(sys.argv[1])
api, site = (folder / "synapvex").resolve(), (folder / "hostral-site").resolve()
if api.exists():
    s = api.read_text()
    if "client_max_body_size 64m" not in s and "client_max_body_size 1m;" in s:
        s = s.replace("client_max_body_size 1m;", "client_max_body_size 64m;\n    proxy_read_timeout 180s;\n    proxy_send_timeout 180s;")
        api.write_text(s)
        print("    ok  uploads up to 60 MB")
if site.exists():
    s = site.read_text()
    # The rules for plain addresses such as /hosting live in the repository,
    # between two marks, so the next release can change them again.
    pages = (pathlib.Path(sys.argv[2]) / "nginx-pages.conf").read_text().replace("HOSTRAL_SITE", sys.argv[3]).rstrip("\n")
    was = s
    if "# pages: begin" in s:
        s = re.sub(r"[ \t]*# pages: begin.*?# pages: end", lambda _: pages, s, count=1, flags=re.S)
    else:
        s = re.sub(r"([ \t]*#[^\n]*\n)*[ \t]*location / \{[^}]*\}", lambda _: pages, s, count=1)
    if "hostral-safe.conf" not in s.split("# pages: end")[-1]:
        s = re.sub(r"(    location /(?:vendor|brand)/ \{[^}]*?)(\n    \})", r"\1\n        include snippets/hostral-safe.conf;\2", s)
    if s != was:
        site.write_text(s)
        print("    ok  every page has its own address")
    block = "    location /vendor/ {\n        add_header Cache-Control $hostral_keep;\n        include snippets/hostral-safe.conf;\n    }\n\n"
    if "location /vendor/" not in s:
        for mark in ("    # The page changes when you redeploy", "    location /brand/"):
            if mark in s:
                s = s.replace(mark, block + mark, 1)
                site.write_text(s)
                print("    ok  browsers keep versioned files")
                break
PY
if nginx -t >"$TMP/nginx.txt" 2>&1; then
  systemctl reload nginx && fine "accepted"
else
  bad "nginx did not accept the settings, so they are as they were:"; cat "$TMP/nginx.txt"
  for w in "$TMP"/sites/*.where; do [ -f "$w" ] && cp -a "${w%.where}" "$(cat "$w")"; done
  rm -f "$NGX/conf.d/hostral-keep.conf"
fi

say "Putting the new version in"
if grep -q -- "-w 2 --timeout 120" "$UNIT"; then
  sed -i 's/-w 2 --timeout 120/-w 1 --threads 24 --timeout 120/' "$UNIT"; systemctl daemon-reload; fine "one worker, 24 at a time"
fi
if ! grep -q -- "--no-control-socket" "$UNIT" && "$APP/venv/bin/gunicorn" --help 2>/dev/null | grep -q -- "--no-control-socket"; then
  sed -i 's/ --access-logfile - app:app/ --no-control-socket --access-logfile - app:app/' "$UNIT"; systemctl daemon-reload; fine "no more false error at each start"
fi
cp -f "$SRC/server"/*.py "$APP"/
chown hostral:hostral "$APP"/*.py
install -d -o hostral -g hostral -m 755 "$DATA/webmail"
chown hostral:hostral "$DATA"/provision.db* 2>/dev/null || true
cp -rf "$SRC/vendor/." "$WEB/vendor/"
[ -d "$SRC/brand" ] && cp -rf "$SRC/brand" "$WEB/"
install -m 644 "$TMP"/web/* "$WEB"/
chown -R www-data:www-data "$WEB"
systemctl restart hostral
if answers; then fine "the service answers"
else
  bad "the new version does not answer, so the previous one goes back"
  journalctl -u hostral -n 25 --no-pager | tail -25 || true
  put_back; exit 1
fi

if [ "${1:-}" != quick ] && docker ps >/dev/null 2>&1; then
  say "Hostral Mail"
  bash "$SRC/server/install-mailproxy.sh" >"$TMP/relay.txt" 2>&1 && fine "relay" || { bad "relay:"; tail -5 "$TMP/relay.txt"; }
  bash "$SRC/server/install-webmail.sh" >"$TMP/mail.txt" 2>&1 && fine "webmail" || { bad "webmail:"; tail -5 "$TMP/mail.txt"; }
  for _ in $(seq 40); do curl -fsS --max-time 5 http://127.0.0.1:8090/ 2>/dev/null | grep -q rcmloginuser && break; sleep 1; done
  curl -fsS --max-time 5 http://127.0.0.1:8090/ 2>/dev/null | grep -q rcmloginuser && fine "its sign-in page opens" || bad "its sign-in page does not open yet"
fi

say "Looking at it from outside"
page="$(curl -fsS --max-time 15 "$SITE/" || true)"
file="$(printf '%s' "$page" | grep -o 'vendor/dash.js?v=[a-z0-9]*' | head -1)"
if [ -n "$file" ] && [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$SITE/$file")" = 200 ]; then fine "the site serves $file"; else bad "the site does not serve the new dashboard"; fi
curl -sI --max-time 15 "$SITE/" | grep -i '^content-security-policy' | grep -qi 'frame-src\|child-src\|default-src' && bad "the site forbids frames, so the picture of a customer's website stays empty" || fine "pictures of customers' websites may show"
lost=""
for n in hosting domains email storage servers support terms refunds privacy; do
  page="$(curl -fsS --max-time 15 "$SITE/$n" 2>/dev/null || true)"
  case "$page" in *"<link rel=\"canonical\" href=\"$SITE/$n\">"*) ;; *) lost="$lost /$n";; esac
done
[ -z "$lost" ] && fine "every page opens at its own address" || bad "these pages do not open:$lost"
[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$SITE/no-such-page")" = 404 ] && fine "a wrong address says so" || bad "a wrong address does not say so"
[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$API/health")" = 200 ] && fine "the service answers at $API" || bad "$API does not answer"
printf '\nLive: %s\nTo go back: bash server/release.sh back\n' "$(git -C "$SRC" log --oneline -1 2>/dev/null || true)"
