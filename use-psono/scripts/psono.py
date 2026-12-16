"""Inspect a Psono pilot folder and prepare or apply controlled moves."""

import argparse
import json
import socket
import sys


def call(socket_path, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(60)
        client.connect(socket_path)
        client.sendall(json.dumps(request).encode() + b"\n")
        with client.makefile("rb") as stream:
            raw = stream.readline(2 * 1024 * 1024 + 2)
    if not raw.endswith(b"\n"):
        raise ValueError("Incomplete broker response")
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, help="Socket of the trusted local broker.")
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("inventory", help="Refresh the projected inventory.")
    move = commands.add_parser("preview-move", help="Show an entry move within the current share.")
    move.add_argument("item")
    move.add_argument("destination")
    apply = commands.add_parser("apply-move", help="Apply the reviewed preview on a disposable share.")
    apply.add_argument("--expect", required=True, help="One-time approval token printed by preview-move.")
    args = parser.parse_args()
    request = {"operation": args.operation}
    if args.operation == "preview-move":
        request.update(item=args.item, destination=args.destination)
    elif args.operation == "apply-move":
        request["expect"] = args.expect
    try:
        response = call(args.socket, request)
    except (OSError, ValueError):
        print("Could not read a response from the trusted Psono broker.", file=sys.stderr)
        return 1
    print(json.dumps(response, indent=2))
    return int("error" in response)


if __name__ == "__main__":
    sys.exit(main())
