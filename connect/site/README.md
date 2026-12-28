# A hub-connect server on one machine

A server next to the main one (`HUB_CONNECT_ALSO` there names it) without a cluster: `compose.yaml` runs the server, its
entrance (Envoy) and a certificate container behind a Traefik that already holds port 443 on the machine. Traefik only
passes this server's two names through; the entrance ends TLS and `CONNECT` for hubs and hands the phones' TLS on untouched.

Traefik 3.7 or newer. If it gets its own certificates by the TLS challenge, its entrypoint needs `allowACMEByPass=true`: it
would answer Let's Encrypt's check of this server itself. With the HTTP or the DNS challenge nothing is needed.

1. DNS: `A` for `<shard>.<domain>` and `*.<shard>.<domain>` to the machine, with no proxying in front. No `AAAA`.
2. `.env` beside `compose.yaml` with the names listed at its top. The images by digest. `fcm.json` and `apns.json` — the
   main server's keys, in a folder of files, mode 0400, owner 10002; not in the environment: a panel shows that.
   Coolify refuses a variable in a volume's `source`: write the folder of `SECRETS` out in the copy pasted there.
3. `docker compose up -d`. The first certificate comes within a minute or two; until then the entrance shows a self-signed one.
4. `python probe.py --url https://<shard>.<domain> --shard <shard> --names <shard>.<domain> --key probe.key` from another
   machine: the whole way of a hub and a phone. `--files` — the way of Files. Run it every few minutes as the monitor.
5. Only then the main server gets `HUB_CONNECT_PLACE` and `HUB_CONNECT_ALSO`, and its hubs come by themselves.

Going back: take `HUB_CONNECT_ALSO` away from the main server. Its hubs drop the neighbour at their next connection and the
phones go through the main server.

A new certificate may make Envoy say `KEY_VALUES_MISMATCH` once: the key and the certificate are renamed one after the
other, and it takes the pair a moment later. A connection silent for 120 seconds is closed, as at the main server.

A restart of Traefik or of the entrance ends every connection at once; the hubs come back in 1–32 seconds, each after a
random pause.
