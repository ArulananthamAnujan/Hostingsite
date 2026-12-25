#!/usr/bin/env bash
# Keeps signed-in connections to the mail platform open between clicks.
#
# Without this, every click in Hostral Mail opens a new secure connection to
# the mail platform and signs in again, which from this server takes well over
# a second before any mail is fetched. With it, the webmail talks to a small
# local relay that holds each person's connection open for a few minutes and
# reuses it. Passwords are checked by the mail platform as before; the relay
# keeps only a scrambled fingerprint in memory to recognise a returning person.
#
# The relay listens only on this server's private container network address,
# never on the internet. Safe to run again.
set -euo pipefail
MAIL="${WEBMAIL_MAIL_SERVER:-ax.email}"
BRIDGE="$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')"
DEBIAN_FRONTEND=noninteractive apt-get install -y -q imapproxy stunnel4 >/dev/null

cat > /etc/stunnel/hostral-imap.conf <<CONF
; secure link from this server to the mail platform, certificate checked
pid = /run/stunnel-hostral-imap.pid
[hostral-imap]
client = yes
accept = 127.0.0.1:1143
connect = $MAIL:993
verifyChain = yes
CApath = /etc/ssl/certs
checkHost = $MAIL
CONF
sed -i 's/^ENABLED=0/ENABLED=1/' /etc/default/stunnel4 2>/dev/null || true
systemctl enable -q stunnel4 2>/dev/null || true
systemctl restart stunnel4

cat > /etc/imapproxy.conf <<CONF
server_hostname 127.0.0.1
server_port 1143
listen_port 1144
listen_address $BRIDGE
connect_retries 3
connect_delay 2
cache_size 3072
cache_expiration_time 300
proc_username nobody
proc_groupname nogroup
stat_filename /var/run/pimpstats
protocol_log_filename /var/log/imapproxy_protocol.log
syslog_facility LOG_MAIL
send_tcp_keepalives yes
enable_select_cache no
foreground_mode no
force_tls no
chroot_directory /var/lib/imapproxy/chroot
enable_admin_commands no
CONF
systemctl enable -q imapproxy 2>/dev/null || true
systemctl restart imapproxy
sleep 2
echo "relay is on $BRIDGE:1144"
