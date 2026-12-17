"""Read a UFCU Spreadsheet CSV and compare it with Zoho Books."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from bank_reconciliation import MAX_ROWS, Transaction, comparison_balances, money, reconcile_bank
from zoho_books_api import ZohoError, numeric_id
from zoho_books_writes import iso_date


FIELDS = {
    "Account number(BBAN)", "Account name", "Book date", "Amount", "Currency",
    "Credit/debit indicator", "Transaction reference", "Description",
}


def register_ufcu(commands):
    compare = commands.add_parser("reconcile-ufcu", help="Compare a UFCU CSV to Zoho and preview candidate imports")
    compare.add_argument("account_id", type=numeric_id)
    compare.add_argument("--csv", required=True, type=Path)
    compare.add_argument("--account-last-four", required=True)
    compare.add_argument("--start", required=True, type=lambda value: date.fromisoformat(iso_date(value)))
    compare.add_argument("--end", required=True, type=lambda value: date.fromisoformat(iso_date(value)))
    compare.add_argument("--opening-balance")
    compare.add_argument("--closing-balance")


def bank_rows(args):
    rows = []
    accounts = set()
    try:
        with args.csv.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if not reader.fieldnames or not FIELDS.issubset(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ZohoError("Use the original UFCU Spreadsheet CSV export")
            for row in reader:
                line = reader.line_num
                if len(rows) >= MAX_ROWS:
                    raise ZohoError("Use a smaller export of at most 5,000 rows")
                if None in row or None in row.values():
                    raise ZohoError(f"CSV row {line} does not match the export headers")
                account = row["Account number(BBAN)"].strip()
                if not account.endswith(args.account_last_four) or not row["Account name"].strip():
                    raise ZohoError(f"CSV row {line} does not identify the expected UFCU account")
                accounts.add(account)
                if len(accounts) != 1:
                    raise ZohoError("The CSV contains more than one account")
                try:
                    day = datetime.strptime(row["Book date"].strip(), "%m/%d/%Y").date()
                    amount = money(row["Amount"].strip())
                    direction = row["Credit/debit indicator"].strip().casefold()
                    if direction not in {"credit", "debit"} or amount == 0 or (direction == "credit" and amount < 0):
                        raise ValueError("Invalid direction or amount")
                except ValueError:
                    raise ZohoError(f"CSV row {line} has an invalid posting date, amount, or direction") from None
                if row["Currency"].strip().upper() != "USD" or not args.start <= day <= args.end:
                    raise ZohoError(f"CSV row {line} is outside the requested USD statement period")
                rows.append(Transaction(line, day, abs(amount) if direction == "credit" else -abs(amount),
                                        row["Transaction reference"].strip(), row.get("Counter party name", "").strip(),
                                        row["Description"].strip()))
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ZohoError(f"Could not read the UFCU CSV ({type(exc).__name__})") from None
    return rows


def reconcile_ufcu(args, read):
    balances = comparison_balances(args)
    return reconcile_bank(args, read, bank_rows(args), balances, source="ufcu")
