# Hostral Mail's connection-keeping relay: holds each signed-in connection to
# the mail platform open for a few minutes so the webmail does not have to
# connect and sign in again on every click.
FROM debian:12-slim
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends imapproxy stunnel4 ca-certificates \
 && rm -rf /var/lib/apt/lists/* && mkdir -p /var/lib/imapproxy/chroot
COPY start.sh /start.sh
RUN chmod 755 /start.sh
CMD ["/start.sh"]
