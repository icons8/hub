#!/bin/sh
# The certificate of this server's own name from Let's Encrypt (TLS-ALPN-01 through the entrance), renewed twice a day when it
# is due. The files go to /site/live by a rename: Envoy takes them with no restart. $HOST, $EMAIL; $ACME_SERVER — another
# authority (a stand's); $EVERY — seconds between looks.
set -u
have=/site/lego/certificates/$HOST.crt
sleep "${FIRST:-20}"      # the entrance is up and Traefik has its route: an earlier check would be a failure counted
while :; do
  # lego 5: `run` gets the first one and renews one that is due (a third of its life left), nothing otherwise
  /lego run --path /site/lego --accept-tos --email "$EMAIL" ${ACME_SERVER:+--server "$ACME_SERVER"} \
    --tls --tls.address :8445 --no-random-sleep --domains "$HOST"
  if [ -f "$have" ] && ! cmp -s "$have" /site/live/tls.crt; then
    (umask 077; cp "/site/lego/certificates/$HOST.key" /site/live/tls.key.new) && cp "$have" /site/live/tls.crt.new &&
      mv /site/live/tls.key.new /site/live/tls.key && mv /site/live/tls.crt.new /site/live/tls.crt && echo "certificate: new"
  fi
  # the first one not given yet: three tries an hour — Let's Encrypt stops a name after five failures in an hour
  if [ -f "$have" ]; then sleep "${EVERY:-43200}"; else sleep "${RETRY:-1200}"; fi
done
