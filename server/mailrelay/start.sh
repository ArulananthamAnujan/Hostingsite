#!/bin/sh
set -e
MAIL="${MAIL_SERVER:-ax.email}"
cat > /etc/stunnel/relay.conf <<CONF
foreground = no
pid = /run/stunnel-relay.pid
[imap]
client = yes
accept = 127.0.0.1:1143
connect = $MAIL:993
verifyChain = yes
CApath = /etc/ssl/certs
checkHost = $MAIL
CONF
cat > /etc/imapproxy.conf <<CONF
server_hostname 127.0.0.1
server_port 1143
listen_port 1144
listen_address 0.0.0.0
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
foreground_mode yes
force_tls no
chroot_directory /var/lib/imapproxy/chroot
enable_admin_commands no
CONF
stunnel /etc/stunnel/relay.conf
exec imapproxyd -f /etc/imapproxy.conf
