#!/bin/sh
# One pair of programs for the mail platform, and one more for each server that
# holds websites' mailboxes. The first of each pair speaks the secure connection
# to that server and checks its certificate; the second keeps signed-in
# connections open. New servers are picked up from the list within seconds.
# A website server that cannot be reached is tried again once a minute and
# never disturbs the others.
LIST="${RELAY_LIST:-/home-list/servers.txt}"
ETC="${RELAY_ETC:-/etc}"
RUN="${RELAY_RUN:-/run}"
MAIN=1144

pair() {   # server, port offered to the webmail
  inside=$(($2 + 2000))
  cat > "$ETC/stunnel/$2.conf" <<CONF
foreground = yes
pid =
[imap]
client = yes
accept = 127.0.0.1:$inside
connect = $1:993
sni = $1
verifyChain = yes
CApath = /etc/ssl/certs
checkHost = $1
CONF
  cat > "$ETC/imapproxy-$2.conf" <<CONF
server_hostname 127.0.0.1
server_port $inside
listen_port $2
listen_address 0.0.0.0
connect_retries 3
connect_delay 2
cache_size 3072
cache_expiration_time 300
proc_username nobody
proc_groupname nogroup
stat_filename /var/run/pimpstats-$2
protocol_log_filename /var/log/imapproxy_protocol-$2.log
syslog_facility LOG_MAIL
send_tcp_keepalives yes
enable_select_cache no
foreground_mode yes
force_tls no
chroot_directory /var/lib/imapproxy/chroot
enable_admin_commands no
CONF
  stunnel "$ETC/stunnel/$2.conf" >/dev/null 2>&1 &
  one=$!
  sleep 1
  imapproxyd -f "$ETC/imapproxy-$2.conf" &
  echo "$one $!" > "$RUN/pair-$2"
}

running() {   # are both programs of this pair alive?
  [ -s "$RUN/pair-$1" ] || return 1
  for p in $(cat "$RUN/pair-$1"); do kill -0 "$p" 2>/dev/null || return 1; done
}

stop() {
  for p in $(cat "$RUN/pair-$1" 2>/dev/null); do kill "$p" 2>/dev/null; done
  rm -f "$RUN/pair-$1"
}

rm -f "$RUN"/pair-* "$RUN"/tried-*
pair "${MAIL_SERVER:-ax.email}" $MAIN
while :; do
  sleep 3
  # The mail platform's own pair is the one that matters to everybody: if it
  # stops, stop altogether, and Docker starts the whole relay again.
  running $MAIN || { stop $MAIN; exit 1; }
  [ -r "$LIST" ] || continue
  while read -r port server; do
    case "$port" in ""|*[!0-9]*) continue ;; esac
    case "$server" in ""|*[!a-z0-9.-]*) continue ;; esac
    [ "$port" -ge 1201 ] && [ "$port" -le 2999 ] || continue
    running "$port" && continue
    now=$(date +%s); last=$(cat "$RUN/tried-$port" 2>/dev/null || echo 0)
    [ $((now - last)) -ge 60 ] || continue
    echo "$now" > "$RUN/tried-$port"
    stop "$port"
    pair "$server" "$port"
  done < "$LIST"
done
