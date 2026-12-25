#!/usr/bin/env bash
# Keeps signed-in connections to the mail platform open between clicks.
#
# Without this, every click in Hostral Mail opens a new secure connection to
# the mail platform and signs in again, which from this server takes over a
# second before any mail is fetched. With it, the webmail talks to a small
# relay that holds each person's connection open for five minutes and reuses
# it. Passwords are still checked by the mail platform; the relay keeps only a
# scrambled fingerprint in memory to recognise the same person coming back.
#
# The relay runs in its own container on a private network shared only with
# the webmail. It has no port on the internet or on this server. Run this,
# then install-webmail.sh. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/mailrelay"
docker network inspect hostral-mail >/dev/null 2>&1 || docker network create hostral-mail >/dev/null
docker build -q -t hostral-mailrelay . >/dev/null
docker rm -f hostral-mailrelay >/dev/null 2>&1 || true
docker run -d --name hostral-mailrelay --restart unless-stopped --network hostral-mail \
  -e MAIL_SERVER="${WEBMAIL_MAIL_SERVER:-ax.email}" hostral-mailrelay >/dev/null
sleep 3
docker ps --format '{{.Names}} {{.Status}}' | grep hostral-mailrelay
