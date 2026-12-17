"""Use the official Plaid CLI with credentials from the shared store."""

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-credentials" / "scripts"))
from credentials_core import CredentialError, Store, check_name


class PlaidError(Exception):
    pass


def add_credentials(parser):
    parser.add_argument("--plaid-environment", choices=("production", "sandbox"), default="production")
    parser.add_argument("--plaid-client-id-key", default="PLAID_CLIENT_ID")
    parser.add_argument("--plaid-secret-key", default="PLAID_SECRET")


def plaid_reader(args, store=None):
    binary = shutil.which("plaid")
    if binary is None:
        raise PlaidError("Install the official Plaid CLI using Setup Plaid.")
    store = Store() if store is None else store
    credentials = {}
    for variable, key in (("PLAID_CLIENT_ID", args.plaid_client_id_key), ("PLAID_SECRET", args.plaid_secret_key)):
        check_name(key)
        result = store.lookup(key)
        if not result.value or not result.value.strip():
            raise PlaidError(f"The credential store has no value for {key}.")
        if result.source == "keyring-backup":
            print(f"Using the saved local copy of {key}.", file=sys.stderr)
        credentials[variable] = result.value.strip()
    # Only the selected Plaid settings should reach the CLI. An inherited token could replace the requested Item.
    env = {key: value for key, value in os.environ.items() if not key.startswith("PLAID_")}
    env.update(credentials, PLAID_ENV=args.plaid_environment, PLAID_CLI_NO_TELEMETRY="1")

    def read(*command):
        try:
            result = subprocess.run([binary, "--json", *command], env=env, cwd=Path.home(), stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=45, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise PlaidError("Could not complete the Plaid CLI read.") from None
        if result.returncode:
            codes = re.findall(rb"\b(?:ITEM|INSTITUTION|PRODUCT|INVALID|RATE)_[A-Z_]+\b", result.stderr)
            detail = ", ".join(code.decode() for code in sorted(set(codes)))
            raise PlaidError(f"Plaid CLI read failed{' (' + detail + ')' if detail else ''}.")
        try:
            response = json.loads(result.stdout, parse_float=Decimal)
        except (ValueError, UnicodeError):
            raise PlaidError("The Plaid CLI returned invalid JSON.") from None
        if not isinstance(response, dict):
            raise PlaidError("The Plaid CLI did not return an object.")
        return response

    return read
