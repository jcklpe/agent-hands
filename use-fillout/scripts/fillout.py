#!/usr/bin/env python3
"""Read Fillout form definitions and verify submission counts."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-credentials" / "scripts"))
from credentials_core import CredentialError, Store

API = "https://api.fillout.com/v1/api"
MAX_BYTES = 4 * 1024 * 1024


class FilloutError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", value):
        raise argparse.ArgumentTypeError("Expected a Fillout form ID or an account alias")
    return value


def fetch(path, key):
    request = Request(f"{API}{path}", headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            data = response.read(MAX_BYTES + 1)
    except HTTPError as error:
        raise FilloutError(f"Fillout returned HTTP {error.code}") from None
    except (URLError, OSError, ValueError):
        raise FilloutError("Could not read Fillout over HTTPS") from None
    if len(data) > MAX_BYTES:
        raise FilloutError("Fillout returned more than 4 MB")
    try:
        return json.loads(data)
    except (ValueError, UnicodeError):
        raise FilloutError("Fillout did not return valid JSON") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alias", type=identifier)
    cmds = parser.add_subparsers(dest="command", required=True)
    cmds.add_parser("forms")
    for cmd in ("metadata", "check-submissions"):
        cmds.add_parser(cmd).add_argument("form_id", type=identifier)
    args = parser.parse_args()
    try:
        name = f"FILLOUT_{args.alias.upper().replace('-', '_')}_API_KEY"
        key = Store().lookup(name)
        if not key.value:
            raise FilloutError(f"{name} is missing from the shared credential store")
        if key.source == "keyring-backup":
            print("Infisical is unavailable. Using the local credential backup.", file=sys.stderr)
        endpoint = "/forms"
        if args.command == "forms":
            data = fetch(endpoint, key.value)
        elif args.command == "metadata":
            data = fetch(f"{endpoint}/{args.form_id}", key.value)
        else:
            result = fetch(f"{endpoint}/{args.form_id}/submissions?limit=1", key.value)
            if not isinstance(result, dict) or not isinstance(result.get("responses"), list):
                raise FilloutError("Unexpected Fillout submissions response")
            data = {"sample_count": len(result["responses"]), "total": result.get("totalResponses")}
        print(json.dumps(data, indent=2))
    except (FilloutError, CredentialError) as error:
        parser.exit(1, f"Fillout: {error}\n")


if __name__ == "__main__":
    main()
