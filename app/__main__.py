"""Single launch command for the integrated Psyche app."""

import argparse
from ipaddress import ip_address
import ssl

from . import create_app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8421)
    parser.add_argument("--cert", help="PEM server certificate and optional chain")
    parser.add_argument("--key", help="PEM private key")
    args = parser.parse_args(argv)
    if bool(args.cert) != bool(args.key):
        parser.error("--cert and --key must be supplied together")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    try:
        loopback = ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if not loopback and not args.cert:
        parser.error("non-loopback listeners require HTTPS/WSS (--cert and --key)")

    tls = None
    if args.cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            tls.load_cert_chain(args.cert, args.key)
        except (OSError, ssl.SSLError) as error:
            parser.error(f"cannot load TLS certificate: {error}")
    app = create_app({"SESSION_COOKIE_SECURE": tls is not None})
    app.run(host=args.host, port=args.port, ssl_context=tls)


if __name__ == "__main__":
    main()
