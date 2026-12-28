#!/usr/bin/env python3
"""Before the entrance starts: its configuration with this server's name, and a certificate to start with (spec d4690251 §10).

  setup.py <host> <shard> [<folder>]     /site by default: envoy.yaml, sds.yaml, certificate.sh, live/tls.crt, live/tls.key

The files come from the image: a panel that deploys a compose file from a repository (Coolify) mounts no file beside it.

Envoy does not start without a certificate file, and Let's Encrypt checks the name through Envoy: the first start takes a
self-signed one for a day, and the certificate container replaces it (Envoy watches the folder live/). One that is there is
never touched.
"""
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SDS = """resources:
- "@type": type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.Secret
  name: site
  tls_certificate:
    certificate_chain: {{ filename: {live}/tls.crt }}
    private_key: {{ filename: {live}/tls.key }}
    watched_directory: {{ path: {live} }}
"""


def write(path, data, mode=0o644):
    tmp = path + ".new"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def self_signed(host):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host[:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
           .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
           .not_valid_after(now + datetime.timedelta(days=1))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False).sign(k, hashes.SHA256()))
    return (crt.public_bytes(ser.Encoding.PEM),
            k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))


def main(argv):
    if (len(argv) not in (3, 4) or not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", argv[1])
            or not re.fullmatch(r"[a-z][a-z0-9]{0,15}", argv[2])):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    host, folder = argv[1], argv[3] if len(argv) == 4 else "/site"
    live = os.path.join(folder, "live")
    os.makedirs(live, mode=0o700, exist_ok=True)
    for name in ("envoy.yaml", "certificate.sh"):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            write(os.path.join(folder, name), f.read().replace("@HOST@", host).replace("@SHARD@", argv[2]).encode())
    write(os.path.join(folder, "sds.yaml"), SDS.format(live=live).encode())
    if not all(os.path.exists(os.path.join(live, n)) for n in ("tls.crt", "tls.key")):
        crt, key = self_signed(host)
        write(os.path.join(live, "tls.key"), key, 0o600)
        write(os.path.join(live, "tls.crt"), crt)
    print(f"ready: {host}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
