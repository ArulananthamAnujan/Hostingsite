#!/bin/sh
# One pair of programs for the mail platform, and one more for each server that
# holds websites' mailboxes. The first of each pair speaks the secure connection
# to that server and checks its certificate; the second keeps signed-in
# connections open. New servers are picked up from the list within seconds.
set -e
LIST=/home-list/servers.txt
PIDS=""

pair() {   # server, port offered to the webmail
  inside=$(($2 + 2000))
  cat > "/etc/stunnel/$2.conf" <<CONF
foreground = yes
pid = /run/stunnel-$2.pid
[imap]
client = yes
accept = 127.0.0.1:$inside
connect = $1:993
sni = $1
verifyChain = yes
CApath = /etc/ssl/certs
checkHost = $1
CONF
  cat > "/etc/imapproxy-$2.conf" <<CONF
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
  stunnel "/etc/stunnel/$2.conf" >/dev/null 2>&1 &
  PIDS="$PIDS $!"
  sleep 1
  imapproxyd -f "/etc/imapproxy-$2.conf" &
  PIDS="$PIDS $!"
}

pair "${MAIL_SERVER:-ax.email}" 1144
KNOWN=" "
while :; do
  if [ -r "$LIST" ]; then
    while read -r port server; do
      case "$port$server" in ""|*[!a-z0-9.-]*) continue ;; esac
      case "$port" in ""|*[!0-9]*) continue ;; esac
      [ "$port" -ge 1201 ] && [ "$port" -le 2999 ] || continue
      case "$KNOWN" in *" $server "*) continue ;; esac
      KNOWN="$KNOWN$server "
      pair "$server" "$port"
    done < "$LIST"
  fi
  # If any part stops, stop altogether: Docker starts the whole relay again.
  for p in $PIDS; do kill -0 "$p" 2>/dev/null || exit 1; done
  sleep 3
done
