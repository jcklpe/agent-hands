"""Compare a UFCU transaction export with one Zoho Books bank register."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from zoho_books_api import ZohoError, numeric_id
from zoho_books_writes import ROW_LIMIT, import_statement, iso_date


FIELDS = {
    "Account number(BBAN)", "Account name", "Book date", "Amount", "Currency",
    "Credit/debit indicator", "Transaction reference", "Description",
}
MAX_ROWS = 5_000


@dataclass(frozen=True)
class Transaction:
    identifier: str | int
    day: date
    amount: Decimal
    reference: str
    payee: str = ""
    description: str = ""
    excluded: bool = False

    @property
    def key(self):
        return self.day, self.amount

    def report(self):
        return {"id": self.identifier, "date": self.day.isoformat(), "amount": str(self.amount),
                "reference": self.reference or None}


def register_ufcu(commands):
    compare = commands.add_parser("reconcile-ufcu", help="Compare a UFCU CSV to Zoho and preview candidate imports")
    compare.add_argument("account_id", type=numeric_id)
    compare.add_argument("--csv", required=True, type=Path)
    compare.add_argument("--account-last-four", required=True)
    compare.add_argument("--start", required=True, type=lambda value: date.fromisoformat(iso_date(value)))
    compare.add_argument("--end", required=True, type=lambda value: date.fromisoformat(iso_date(value)))
    compare.add_argument("--opening-balance")
    compare.add_argument("--closing-balance")


def money(value):
    try:
        result = Decimal(str(value))
        if result.is_finite() and abs(result) <= 10**12 and result == result.quantize(Decimal("0.01")):
            return result.quantize(Decimal("0.01"))
    except InvalidOperation:
        pass
    raise ValueError("Expected a finite amount in dollars and cents")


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


def ledger_rows(args, read):
    rows = []
    identifiers = set()
    for page in range(1, MAX_ROWS // 100 + 1):
        result = read("/banktransactions", account_id=args.account_id, page=page, per_page=100,
                      date_start=args.start.isoformat(), date_end=args.end.isoformat())
        records = result.get("banktransactions")
        more = (result.get("page_context") or {}).get("has_more_page")
        if not isinstance(records, list) or type(more) is not bool:
            raise ZohoError("Zoho did not confirm a complete register page")
        for row in records:
            try:
                identifier = str(row["transaction_id"] or row["imported_transaction_id"])
                day = date.fromisoformat(row["date"])
                amount = money(row["amount"])
                direction = row["debit_or_credit"]
                if (str(row["account_id"]) != args.account_id or row["currency_code"] != "USD"
                        or not args.start <= day <= args.end or direction not in {"debit", "credit"}
                        or not identifier.isdecimal() or identifier in identifiers or amount < 0):
                    raise ValueError("Unexpected register data")
            except (KeyError, TypeError, ValueError):
                raise ZohoError("Zoho returned an invalid, repeated, or out-of-scope register row") from None
            identifiers.add(identifier)
            excluded = row.get("status") == "excluded" or row.get("is_excluded_by_system") is True
            # A debit increases a bank asset in the Zoho register. A credit increases it in UFCU's export.
            rows.append(Transaction(identifier, day, amount if direction == "debit" else -amount,
                                    str(row.get("reference_number") or "").strip(), excluded=excluded))
        if not more:
            return rows
        if not records:
            raise ZohoError("Zoho returned an empty register page with more pages pending")
    raise ZohoError("The register exceeds 50 pages. Compare a shorter period.")


def match_rows(bank, book):
    bank_keys = Counter(row.key for row in bank)
    bank_refs = Counter(row.reference for row in bank if row.reference)
    books_by_key = defaultdict(list)
    for row in book:
        books_by_key[row.key].append(row)

    matched = {}
    for row in bank:
        candidates = books_by_key[row.key]
        if bank_keys[row.key] == len(candidates) == 1 and bank_refs[row.reference] <= 1:
            candidate = candidates[0]
            if not candidate.excluded and (not row.reference or not candidate.reference or row.reference == candidate.reference):
                matched[row.identifier] = candidate

    matched_ids = {row.identifier for row in matched.values()}
    unresolved = [row for row in book if row.identifier not in matched_ids]
    by_amount = defaultdict(list)
    by_reference = defaultdict(list)
    for row in unresolved:
        by_amount[row.amount].append(row)
        if row.reference:
            by_reference[row.reference].append(row)

    review, missing = [], []
    for row in bank:
        if row.identifier in matched:
            continue
        candidates = {entry.identifier: entry for entry in by_reference.get(row.reference, [])}
        for entry in by_amount[row.amount]:
            if abs((entry.day - row.day).days) <= 3:
                candidates[entry.identifier] = entry
        repeat = bank_keys[row.key] > 1 or bank_refs[row.reference] > 1
        if repeat or candidates:
            review.append({"bank": row.report(), "possible_duplicate_in_export": repeat,
                           "zoho_candidates": [entry.report() for entry in candidates.values()]})
        else:
            missing.append(row)
    return matched, unresolved, review, missing


def import_row(row, account_id):
    identity = [account_id, row.day.isoformat(), str(row.amount), row.reference]
    if not row.reference:
        identity.extend([row.payee, row.description])
    fingerprint = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    transaction = {"transaction_id": f"ufcu-{fingerprint}", "date": row.day.isoformat(),
                   "amount": float(abs(row.amount)), "debit_or_credit": "debit" if row.amount > 0 else "credit"}
    for key, value in (("reference_number", row.reference), ("payee", row.payee), ("description", row.description)):
        if value:
            transaction[key] = value
    return transaction


def reconcile_ufcu(args, read):
    if not 0 <= (args.end - args.start).days <= 365:
        raise ZohoError("Use an ordered statement period of at most 366 days")
    if not re.fullmatch(r"[0-9]{4}", args.account_last_four):
        raise ZohoError("Supply exactly four digits for the expected UFCU account suffix")
    if (args.opening_balance is None) != (args.closing_balance is None):
        raise ZohoError("Supply both statement balances or omit both")
    try:
        opening, closing = (money(args.opening_balance), money(args.closing_balance)) if args.opening_balance is not None else (None, None)
    except ValueError as exc:
        raise ZohoError(str(exc)) from None

    bank = bank_rows(args)
    account = read(f"/bankaccounts/{args.account_id}").get("bankaccount") or {}
    if (str(account.get("account_id")) != args.account_id or account.get("currency_code") != "USD"
            or account.get("account_type") != "bank" or account.get("is_active") is False):
        raise ZohoError("Zoho did not confirm an active USD bank account at the selected ID")
    suffix = re.sub(r"[^0-9]", "", str(account.get("bank_account_number") or account.get("account_number") or ""))
    if len(suffix) >= 4 and not suffix.endswith(args.account_last_four):
        raise ZohoError("Zoho's account number does not match the expected UFCU suffix")

    book = ledger_rows(args, read)
    matched, unresolved, review, missing = match_rows(bank, book)
    bank_net = sum((row.amount for row in bank), Decimal("0.00"))
    book_net = sum((row.amount for row in book if not row.excluded), Decimal("0.00"))
    balance_delta = opening + bank_net - closing if opening is not None else None
    start, end = args.start.isoformat(), args.end.isoformat()
    preview = None
    if missing and not review and len(missing) <= ROW_LIMIT and balance_delta in (None, 0):
        preview = {"start_date": start, "end_date": end,
                   "transactions": [import_row(row, args.account_id) for row in missing]}
        import_statement(preview, args.account_id)
    return {"start_date": start, "end_date": end, "zoho_account_id": args.account_id,
            "zoho_account_name": account.get("account_name"), "account_suffix_verified_in_zoho": len(suffix) >= 4,
            "bank_rows": len(bank), "zoho_rows": len(book), "bank_net": str(bank_net), "zoho_net": str(book_net),
            "bank_minus_zoho": str(bank_net - book_net),
            "statement_balance_difference": str(balance_delta) if balance_delta is not None else None,
            "likely_matches": [{"bank": row.report(), "zoho": matched[row.identifier].report()}
                               for row in bank if row.identifier in matched],
            "bank_only": [row.report() for row in missing], "zoho_without_match": [row.report() for row in unresolved],
            "needs_review": review, "import_preview": preview}
