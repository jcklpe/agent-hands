"""Read one Plaid Item and its date-bounded, posted transactions."""

import argparse
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-plaid" / "scripts"))
from plaid_runtime import CredentialError, PlaidError, add_credentials, plaid_reader


PAGE_SIZE = 100
MAX_ROWS = 5000


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,199}", value):
        raise argparse.ArgumentTypeError("Supply a Plaid ID from the account or Item listing.")
    return value


def iso_day(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (TypeError, ValueError):
        pass
    raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.")


def items(read):
    listing = read("item", "list").get("items")
    if not isinstance(listing, list) or any(not isinstance(row, dict) for row in listing):
        raise PlaidError("Plaid did not return an Item list.")
    return [{key: row.get(key) for key in ("item_id", "institution_id")} for row in listing]


def item_accounts(read, item_id):
    result = read("item", "get", "--item", item_id)
    item = result.get("item")
    accounts = result.get("accounts")
    if (not isinstance(item, dict) or item.get("item_id") != item_id or not isinstance(accounts, list)
            or any(not isinstance(account, dict) for account in accounts)):
        raise PlaidError("Plaid did not confirm the selected Item and its accounts.")
    return accounts


def posted_transactions(read, item_id, account_id, last_four, start, end):
    if not re.fullmatch(r"[0-9]{4}", last_four) or not 0 <= (end - start).days <= 365:
        raise PlaidError("Supply four account digits and an ordered period of at most 366 days.")
    accounts = item_accounts(read, item_id)
    matches = [account for account in accounts if account.get("account_id") == account_id]
    if len(matches) != 1 or matches[0].get("mask") != last_four:
        raise PlaidError("Plaid did not confirm the selected account and mask.")
    account = matches[0]
    rows = []
    pending = 0
    seen_ids = set()
    expected_total = None
    for offset in range(0, MAX_ROWS, PAGE_SIZE):
        response = read("transactions", "list", "--item", item_id, "--start-date", start.isoformat(),
                        "--end-date", end.isoformat(), "--count", str(PAGE_SIZE), "--offset", str(offset))
        page = response.get("transactions")
        total = response.get("total_transactions")
        result_item = response.get("item")
        if (not isinstance(result_item, dict) or result_item.get("item_id") != item_id
                or not isinstance(page, list) or type(total) is not int or not 0 <= total <= MAX_ROWS
                or (expected_total is not None and expected_total != total)
                or len(page) != min(PAGE_SIZE, total - offset)):
            raise PlaidError("Plaid returned incomplete or changing transaction pages. Retry or use a shorter period.")
        expected_total = total
        for raw in page:
            try:
                transaction_id = identifier(raw["transaction_id"])
                if transaction_id in seen_ids:
                    raise ValueError("Repeated transaction ID")
                seen_ids.add(transaction_id)
                if raw["account_id"] != account_id:
                    continue
                if raw["pending"] is True:
                    pending += 1
                    continue
                day = iso_day(raw["date"])
                amount = Decimal(str(raw["amount"]))
                if (raw["pending"] is not False or not start <= day <= end
                        or not amount.is_finite()):
                    raise ValueError("Invalid posted transaction")
                rows.append({"id": transaction_id, "date": day.isoformat(), "currency": raw.get("iso_currency_code"),
                             "amount": str(amount.copy_negate()), "description": str(raw.get("name") or "")})
            except (KeyError, TypeError, ValueError, InvalidOperation, argparse.ArgumentTypeError):
                raise PlaidError("Plaid returned a repeated, invalid, or out-of-period transaction.") from None
        if offset + len(page) == total:
            return {"item_id": item_id, "account_id": account_id, "account_name": account.get("name"),
                    "account_type": account.get("type"), "currency": (account.get("balances") or {}).get("iso_currency_code"),
                    "start_date": start.isoformat(), "end_date": end.isoformat(), "pending_skipped": pending,
                    "transactions": rows}
    raise PlaidError("Plaid transaction pagination did not finish.")


def add_selection(parser):
    parser.add_argument("--plaid-item", type=identifier, required=True)
    parser.add_argument("--plaid-account", type=identifier, required=True)
    parser.add_argument("--account-last-four", required=True)
    parser.add_argument("--start", type=iso_day, required=True)
    parser.add_argument("--end", type=iso_day, required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_credentials(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("items", help="List linked Item IDs without their access tokens")
    accounts = commands.add_parser("accounts", help="List account IDs, types and masks for an Item")
    accounts.add_argument("--plaid-item", type=identifier, required=True)
    add_selection(commands.add_parser("transactions", help="Read posted transactions for one selected account"))
    args = parser.parse_args()
    try:
        read = plaid_reader(args)
        if args.command == "items":
            result = {"items": items(read)}
        elif args.command == "accounts":
            fields = ("account_id", "name", "mask", "type", "subtype")
            result = {"accounts": [{key: account.get(key) for key in fields}
                                   for account in item_accounts(read, args.plaid_item)]}
        else:
            result = posted_transactions(read, args.plaid_item, args.plaid_account, args.account_last_four, args.start, args.end)
        print(json.dumps(result, indent=2))
    except (PlaidError, CredentialError) as error:
        parser.exit(1, f"Plaid: {error}\n")


if __name__ == "__main__":
    main()
