# hub-connect

A server through which a phone reaches its owner's hub with no port open on the hub's machine and no VPN. The hub keeps
an outgoing control connection to it; a phone connects to the hub's name under the server's domain; the server joins
the phone's connection to a stream the hub opened, byte for byte. Two files: `server.py` (control, limits, names) and
`splice.py` (the data path); pushes — `fcm.py` (Android) and `apns.py` (iPhone). The Python 3.12+ standard library,
the cryptography library (the hubs' signatures, the push providers' tokens) and h2 (APNs speaks only HTTP/2).

## What the operator sees and can do

Sees: which hubs are online (their routes — a fingerprint of the hub's key, no name), the addresses of hubs and phones,
when streams open and how many bytes they carry. Stores nothing: no database, no volume, no log of addresses (stdout —
the start and errors).

Does not see: the page, the commands, the answers, cookies, the hub's password, the text of pushes. A phone's TLS
reaches the hub itself; the server reads only the name in the ClientHello and moves bytes. The phone checks the hub's
key against the fingerprint from the QR code, so a server that wanted to be the hub would fail that check; the hub
checks the phone's certificate, which the server never holds.

Can: refuse service, see the metadata above, block a route (`HUB_CONNECT_BLOCK`). Cannot: read or change a stream,
pretend to be a hub or a phone.

## How a connection finds its hub

- The hub signs every request to the server with its Ed25519 key (`X-Hub-Key`, `X-Hub-Time`, `X-Hub-Nonce`,
  `X-Hub-Sig` over `hub-connect-v1 <method> <target> <time> <nonce> <sha256 of the body>`); its route is
  base32(SHA-256(key))[:26]. Whoever holds the key owns the route.
- Control: `GET /<shard>/v1/hub?role=page|files` as a WebSocket. The server sends `ready`, then `open` with tickets
  whenever it needs streams, and `bye` (`replaced`, `limits`, `blocked`). A new control of the same route and role
  replaces the old.
- A stream: the hub opens TLS to the entrance, `CONNECT`, then the line `HC1 <ticket>\n`; the server answers one byte
  and joins it to a waiting phone or keeps it in the route's pool (four ahead while a phone is active, each for 60 s).
- Servers in several places: `HUB_CONNECT_PLACE` and `HUB_CONNECT_ALSO` go to a hub in `ready`. The hub keeps a control
  connection to its main server and to each one named; its owner chooses which of them the phones and the pushes go
  through. The servers know nothing of each other. A server outside a cluster — `site/`.
- A phone: TLS to `<route>.<shard>.<domain>` (Files: `<route>-f.…`), port 8443 behind TLS passthrough.
- `GET /pair` — what a hub's pairing QR (`https://<this host>/pair#…`) shows when a browser opens it instead of the
  app: words only, no script, the code after `#` never reaches the server. `/.well-known/apple-app-site-association`
  and `/.well-known/assetlinks.json` tie the link to the app (`HUB_CONNECT_IOS_APPS`, `HUB_CONNECT_ANDROID_APPS`).
- `GET /v1/hello` — the version and the shard for new hubs; `GET /v1/route/<route>` — `{online, since}`, asking the
  other shards (`HUB_CONNECT_SHARDS`) for a route that is not here; `GET /healthz` — counters without addresses.

## Limits

Kept in memory. Control connections from one address 200, new routes from one address 20 a day, phone streams in the
pod 4000 and 200 MB/s (a bucket that holds open streams too), connections that have not shown their first line 500,
one route's streams 32 at once and 120 a minute, 20 GB a route a day, unsigned or failed requests from one address 30 a
minute.

## Checking the whole way

`python probe.py --url https://<host> --shard <shard> --names <shard>.<domain> --key <file>` acts as a hub and as its
phone: the control connection, the phone's entrance by its name, the hub's stream through CONNECT, bytes both ways —
exit code 0 or 1 and one line. `/v1/hello` alone sees neither the phones' entrance nor CONNECT. The key file is made at
the first run and kept: a server takes twenty new hubs a day from one address.

## Running

`python server.py serve`; settings are listed at the top of `server.py`. The image: `Dockerfile` here. Deployment,
the entrance and shards — spec d3121692 §5.5, §5.7.
