"""Serve the site to other devices on the same Wi-Fi (a phone, a friend's laptop): python run_lan.py

Prints a link such as http://192.168.1.20:5050 that you can open on the phone. The computer and the phone must be on
the same network. Not hosting: the link works only while this window stays open.

Safety, on purpose:
- the Werkzeug debugger is OFF (it would let anyone on the network run code on this computer);
- the signing key is the random one kept in instance/secret_key, never the public development key;
- it refuses to run with FLASK_CONFIG=production, and --port must be a normal port.
Use your own home Wi-Fi or phone hotspot, not a public or university network: everyone on that network can reach the
site, and the demo accounts share a public password.

Phone GPS: browsers allow the location only on https:// or localhost, so "Ride now" cannot read the phone's position
over a plain http:// link. Everything else works. For https from a phone use share.ps1 (Cloudflare quick tunnel).
"""

import argparse
import os
import socket
import sys

from dotenv import load_dotenv

load_dotenv()

DEFAULT_PORT = 5050


def lan_ip() -> str:
    """This computer's address on the local network. A UDP "connect" sends nothing; it only picks the interface."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def check_environment(config_name: str, port: int) -> str | None:
    """A reason not to start, or None."""
    if config_name == "production":
        return "Refusing to run: FLASK_CONFIG is 'production'. run_lan.py is for demos on your own network only."
    if not 1024 <= port <= 65535:
        return "Choose a port between 1024 and 65535."
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Serve Wnesny on your local network.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", DEFAULT_PORT)))
    args = parser.parse_args(argv)
    config_name = os.environ.get("FLASK_CONFIG", "development")
    problem = check_environment(config_name, args.port)
    if problem:
        print(problem, file=sys.stderr)
        return 1

    from app import create_app

    app = create_app(config_name)
    ip = lan_ip()
    print("\n  Wnesny on your network")
    print("  ----------------------")
    print(f"  On this computer : http://127.0.0.1:{args.port}")
    if ip.startswith("127."):
        print("  No network address found. Connect to Wi-Fi (or a phone hotspot) and run this again.")
    else:
        print(f"  On your phone    : http://{ip}:{args.port}   <- open this (same Wi-Fi)")
    print("  Windows may ask to allow Python through the firewall: allow it on PRIVATE networks only.")
    print("  Stop with Ctrl+C. Location (GPS) needs https; see run_lan.py for details.\n", flush=True)
    app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
