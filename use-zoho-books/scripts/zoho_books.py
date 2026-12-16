"""Read bounded banking and accounting data from one configured Zoho Books organization."""
from __future__ import annotations

import argparse
from datetime import date
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-zoho-books" / "scripts"))
from zoho_books_api import CredentialError, Store, ZohoError, key_for, load_profile, numeric_id, read_books, token_for


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alias", type=key_for)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--per-page", type=int, default=50, choices=range(1, 101),
                        metavar="1..100")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("accounts")
    commands.add_parser("balances")
    commands.add_parser("chart-of-accounts")
    commands.add_parser("journals")
    history = commands.add_parser("reconciliations")
    history.add_argument("account_id", type=numeric_id)
    transactions = commands.add_parser("transactions")
    transactions.add_argument("account_id", type=numeric_id)
    transactions.add_argument("--start", type=date.fromisoformat, required=True)
    transactions.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.page < 1:
        parser.error("--page must be positive")
    params = {"page": args.page, "per_page": args.per_page}
    path = "/bankaccounts"
    if args.command == "balances":
        path += "/balances"
    elif args.command == "chart-of-accounts":
        path = "/chartofaccounts"
    elif args.command == "journals":
        path = "/journals"
    elif args.command == "reconciliations":
        path += f"/{args.account_id}/reconciliations"
    elif args.command == "transactions":
        if not 0 <= (args.end - args.start).days <= 365:
            parser.error("--end must be on or after --start and within 365 days")
        path = "/banktransactions"
        params.update(account_id=args.account_id, date_start=args.start.isoformat(),
                      date_end=args.end.isoformat())
    try:
        profile, source = load_profile(Store(), args.alias)
        if args.command in {"chart-of-accounts", "journals"} and not profile.get("finance"):
            raise ZohoError("This command needs a Zoho Books Finance profile.")
        if source == "keyring-backup":
            print("Infisical is unavailable. Using the last verified local grant.", file=sys.stderr)
        token = token_for(profile)["access_token"]
        print(json.dumps(read_books(profile, token, path, **params), indent=2))
    except (CredentialError, ZohoError) as exc:
        parser.exit(1, f"Zoho Books: {exc}\n")


if __name__ == "__main__":
    main()
