"""Preview and apply one bounded Zoho Books bookkeeping change."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from zoho_books_api import DOMAINS, ZohoError, numeric_id, read_books, request_json

RECON_COMMANDS = {"create-reconciliation", "update-reconciliation"}
TRANSACTION_COMMANDS = {"match", "categorize", "categorize-expense"}
WRITE_COMMANDS = RECON_COMMANDS | TRANSACTION_COMMANDS | {"import-statement", "create-journal"}
BANK_TYPES = {
    "deposit", "refund", "transfer_fund", "card_payment", "sales_without_invoices",
    "expense_refund", "owner_contribution", "interest_income", "other_income",
    "owner_drawings", "sales_return",
}
ROW_LIMIT = 200
FILE_LIMIT = 512 * 1024


def register_writes(commands):
    for command in sorted(WRITE_COMMANDS):
        parser = commands.add_parser(command, help="Preview or apply an exact reviewed write")
        if command != "create-journal":
            parser.add_argument("account_id", type=numeric_id)
        if command in TRANSACTION_COMMANDS:
            parser.add_argument("transaction_id", type=numeric_id)
            parser.add_argument("--statement-date", type=iso_date, required=True)
        if command == "update-reconciliation":
            parser.add_argument("reconciliation_id", type=numeric_id)
        parser.add_argument("--from-file", required=True, type=Path)
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--expect", metavar="SHA256")


def iso_date(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (ValueError, TypeError):
        pass
    raise argparse.ArgumentTypeError("Expected a date in YYYY-MM-DD format")


def fields(data, required, optional=()):
    if not isinstance(data, dict):
        raise ZohoError("Expected a JSON object")
    missing = set(required) - data.keys()
    if missing:
        raise ZohoError(f"Missing required fields: {', '.join(sorted(missing))}")
    if data.keys() - (set(required) | set(optional)):
        raise ZohoError("Input contains fields outside the supported write schema")


def text_fields(record, keys):
    if any(key in record and (not isinstance(record[key], str) or not record[key].strip()
                               or len(record[key]) > 500) for key in keys):
        raise ZohoError("Supply nonempty text fields of at most 500 characters")


def ids(record, keys):
    for key in keys:
        if key in record:
            numeric_id(record[key])


def rows(value, *, minimum=1):
    if not isinstance(value, list) or not minimum <= len(value) <= ROW_LIMIT:
        raise ZohoError(f"Supply between {minimum} and {ROW_LIMIT} rows")
    return value


def amount(value, *, positive=True):
    if type(value) not in (int, float):
        raise ZohoError("Amounts must be JSON numbers")
    result = Decimal(str(value))
    if not result.is_finite() or abs(result) > Decimal("1000000000000"):
        raise ZohoError("Supply a finite monetary amount within the supported range")
    if (positive and result <= 0) or result != result.quantize(Decimal("0.01")):
        raise ZohoError("Supply a valid amount to two decimal places")
    return result


def direction(value):
    if value not in ("debit", "credit"):
        raise ZohoError("Debit or credit must be specified explicitly")


def period(data):
    start = iso_date(data["start_date"])
    end = iso_date(data["end_date"])
    if not 0 <= (date.fromisoformat(end) - date.fromisoformat(start)).days <= 370:
        raise ZohoError("Use an ordered statement period of at most 371 days")
    return start, end


def fetch_plan_file(filename):
    try:
        with filename.open("rb") as handle:
            contents = handle.read(FILE_LIMIT + 1)
        if len(contents) > FILE_LIMIT:
            raise ZohoError("The input file exceeds 512 KB")
        return json.loads(contents)
    except (OSError, ValueError):
        raise ZohoError("The input file could not be read as JSON") from None


def import_statement(data, account):
    fields(data, ("start_date", "end_date", "transactions"))
    start, end = period(data)
    seen = set()
    for transaction in rows(data["transactions"]):
        fields(transaction, ("transaction_id", "date", "debit_or_credit", "amount"),
               ("payee", "description", "reference_number"))
        text_fields(transaction, ("transaction_id", "payee", "description", "reference_number"))
        key = transaction["transaction_id"]
        if key in seen or not start <= iso_date(transaction["date"]) <= end:
            raise ZohoError("Each bank line needs a unique source ID and a date inside the statement period")
        seen.add(key)
        direction(transaction["debit_or_credit"])
        amount(transaction["amount"])
    return "POST", "/bankstatements", {**data, "account_id": account}, {}


def transaction_write(args, data):
    base = f"/banktransactions/uncategorized/{args.transaction_id}"
    if args.command == "match":
        fields(data, ("transactions_to_be_matched",))
        seen = set()
        for target in rows(data["transactions_to_be_matched"]):
            fields(target, ("transaction_id", "transaction_type"))
            ids(target, ("transaction_id",))
            if target["transaction_type"] not in BANK_TYPES or target["transaction_id"] in seen:
                raise ZohoError("Choose unique matches with a documented bank transaction type")
            seen.add(target["transaction_id"])
        return "POST", f"{base}/match", data, {"account_id": args.account_id}

    optional = ("description", "reference_number")
    if args.command == "categorize-expense":
        fields(data, ("account_id", "date", "amount"), optional)
        ids(data, ("account_id",))
        data = {**data, "paid_through_account_id": args.account_id}
        path = f"{base}/categorize/expenses"
    else:
        fields(data, ("from_account_id", "to_account_id", "transaction_type", "date", "amount"), optional)
        ids(data, ("from_account_id", "to_account_id"))
        related = {data["from_account_id"], data["to_account_id"]}
        if data["transaction_type"] not in BANK_TYPES or args.account_id not in related or len(related) != 2:
            raise ZohoError("Use a documented category and two distinct accounts including the source bank")
        path = f"{base}/categorize"
    if iso_date(data["date"]) != args.statement_date:
        raise ZohoError("The category date must match the statement date")
    amount(data["amount"])
    text_fields(data, optional)
    return "POST", path, data, {"account_id": args.account_id}


def reconciliation(args, data):
    fields(data, ("start_date", "end_date", "closing_balance", "transactions_to_be_reconciled"))
    period(data)
    amount(data["closing_balance"], positive=False)
    seen = set()
    for txn in rows(data["transactions_to_be_reconciled"], minimum=0):
        fields(txn, ("transaction_id",))
        ids(txn, ("transaction_id",))
        if txn["transaction_id"] in seen:
            raise ZohoError("A reconciliation cannot contain the same transaction twice")
        seen.add(txn["transaction_id"])
    path = f"/bankaccounts/{args.account_id}/reconciliations"
    payload = {**data, "save_option": "reconcile"}
    if args.command == "update-reconciliation":
        return "PUT", f"{path}/{args.reconciliation_id}", payload, {}
    return "POST", path, payload, {}


def create_journal(data):
    fields(data, ("journal_date", "reference_number", "line_items"), ("notes",))
    iso_date(data["journal_date"])
    text_fields(data, ("reference_number", "notes"))
    totals = {"debit": Decimal("0"), "credit": Decimal("0")}
    for line in rows(data["line_items"], minimum=2):
        fields(line, ("account_id", "amount", "debit_or_credit"), ("description",))
        ids(line, ("account_id",))
        text_fields(line, ("description",))
        direction(line["debit_or_credit"])
        totals[line["debit_or_credit"]] += amount(line["amount"])
    if totals["debit"] != totals["credit"]:
        raise ZohoError("The journal's debits and credits must balance")
    return "POST", "/journals", data, {}


def preflight(args, body, read):
    if args.command == "create-journal":
        page = read("/journals", reference_number=body["reference_number"], per_page=100)
        entries = page.get("journals")
        if not isinstance(entries, list):
            raise ZohoError("Could not verify the journal reference")
        if any(row.get("reference_number") == body["reference_number"] for row in entries):
            raise ZohoError("A journal already uses this reference")
        if page.get("page_context", {}).get("has_more_page"):
            raise ZohoError("Zoho returned additional journal results. Check the reference before retrying.")
        return {"reference_available": True}

    account = read(f"/bankaccounts/{args.account_id}").get("bankaccount")
    if not isinstance(account, dict) or str(account.get("account_id")) != args.account_id:
        raise ZohoError("Zoho did not confirm the target bank account")
    if account.get("is_active") is False:
        raise ZohoError("The target bank account is inactive")
    before = {"account_id": args.account_id, "account_name": account.get("account_name")}
    if args.command == "import-statement":
        page = read(f"/bankaccounts/{args.account_id}/statement/lastimported")
        if "statement" not in page:
            raise ZohoError("Could not verify the most recent statement import")
        statement = page["statement"] or {}
        end = statement.get("to_date") or statement.get("end_date")
        if statement and (not end or end >= body["start_date"]):
            raise ZohoError("The import overlaps the last imported statement, or its ending date is unknown")
        before["last_import_end"] = end
    elif args.command in TRANSACTION_COMMANDS:
        p = read("/banktransactions", account_id=args.account_id, date_start=args.statement_date,
                 date_end=args.statement_date, per_page=100, filter_by="Status.Uncategorized")
        current = [row for row in p.get("banktransactions", []) if args.transaction_id in
                   {str(row.get("transaction_id")), str(row.get("imported_transaction_id"))}]
        if len(current) != 1 or current[0].get("status") != "uncategorized":
            raise ZohoError("Could not verify one uncategorized line for the specified account and date")
        txn = current[0]
        if "amount" in body and amount(txn.get("amount")) != amount(body["amount"]):
            raise ZohoError("The category amount differs from the uncategorized bank line")
        before["transaction"] = {k: txn.get(k) for k in ("date", "amount", "debit_or_credit", "status")}
    elif args.command == "create-reconciliation":
        p = read(f"/bankaccounts/{args.account_id}/reconciliations", page=1, per_page=100)
        history = p.get("reconciliations")
        if not isinstance(history, list) or p.get("page_context", {}).get("has_more_page"):
            raise ZohoError("Could not verify that the reconciliation period is available")
        if any(not (old.get("end_date", "") < body["start_date"] or
                    old.get("start_date", "") > body["end_date"]) for old in history):
            raise ZohoError("An existing reconciliation overlaps the requested period")
        before["reconciliations_checked"] = len(history)
    else:
        path = f"/bankaccounts/{args.account_id}/reconciliations/{args.reconciliation_id}"
        rec = read(path).get("reconciliation")
        if not isinstance(rec, dict) or any(rec.get(k) != body[k] for k in ("start_date", "end_date")):
            raise ZohoError("The existing reconciliation does not match the requested statement period")
        before["reconciliation"] = {k: rec.get(k) for k in
                                    ("start_date", "end_date", "closing_balance", "status", "transactions")}
    return before


def plan_write(args, profile, token):
    data = fetch_plan_file(args.from_file)
    if args.command == "import-statement":
        method, endpoint, body, query = import_statement(data, args.account_id)
    elif args.command in TRANSACTION_COMMANDS:
        method, endpoint, body, query = transaction_write(args, data)
    elif args.command in RECON_COMMANDS:
        method, endpoint, body, query = reconciliation(args, data)
    else:
        method, endpoint, body, query = create_journal(data)

    state = preflight(args, body, lambda path, **parameters: read_books(profile, token, path, **parameters))
    return {"action": args.command, "alias": args.alias, "region": profile["region"],
            "method": method, "endpoint": endpoint, "before": state,
            "query": {"organization_id": profile["organization_id"], **query}, "body": body}


def fingerprint(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def verify_write(args, body, result, read):
    if args.command == "create-journal":
        returned = result.get("journal") or {}
        if not returned.get("journal_id"):
            return False
        path = f"/journals/{numeric_id(str(returned['journal_id']))}"
        live = read(path).get("journal") or {}
        return (str(live.get("journal_id")) == str(returned["journal_id"])
                and live.get("reference_number") == body["reference_number"])
    if args.command == "import-statement":
        statement = read(f"/bankaccounts/{args.account_id}/statement/lastimported").get("statement") or {}
        return (statement.get("from_date") == body["start_date"]
                and statement.get("to_date") == body["end_date"])
    if args.command in RECON_COMMANDS:
        returned = result.get("reconciliation") or {}
        rec_id = args.reconciliation_id if args.command == "update-reconciliation" else returned.get("reconciliation_id")
        if not rec_id:
            return False
        path = f"/bankaccounts/{args.account_id}/reconciliations/{numeric_id(str(rec_id))}"
        live = read(path).get("reconciliation") or {}
        return (
            live.get("status") == "reconciled"
            and live.get("start_date") == body["start_date"]
            and live.get("end_date") == body["end_date"]
            and amount(live.get("closing_balance"), positive=False) == amount(body["closing_balance"], positive=False)
        )
    p = read("/banktransactions", account_id=args.account_id, date_start=args.statement_date,
             date_end=args.statement_date, per_page=100, filter_by="Status.All")
    matches = [row for row in p.get("banktransactions", []) if args.transaction_id in
               {str(row.get("transaction_id")), str(row.get("imported_transaction_id"))}]
    return len(matches) == 1 and matches[0].get("status") in {"categorized", "matched"}


def dispatch(args, plan, digest, profile, token):
    state = Path(os.environ.get("AGENT_HANDS_STATE_DIR", Path.home() / ".agent-hands"))
    journal = state / "zoho-books" / "writes"
    journal.mkdir(parents=True, mode=0o700, exist_ok=True)
    record = journal / f"{digest}.json"
    try:
        fd = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ZohoError("This preview already attempted a write. Check Zoho and its write receipt before retrying.") from None
    receipt = {"action": plan["action"], "fingerprint": digest, "status": "dispatched"}
    with os.fdopen(fd, "w") as handle:
        json.dump(receipt, handle)
        handle.flush()
        os.fsync(handle.fileno())
        _, api_host = DOMAINS[plan["region"]]
        url = f"https://{api_host}/books/v3{plan['endpoint']}?{urlencode(plan['query'])}"
        try:
            result = request_json(url, token=token, method=plan["method"], body=plan["body"])
        except ZohoError:
            raise ZohoError(f"Write outcome uncertain. Inspect Zoho before retrying. Receipt: {record}") from None
        code = result.get("code")
        status = "accepted" if code == 0 else "rejected" if type(code) is int else "uncertain"
        receipt.update(status=status, code=code if type(code) is int else None)
        if status == "accepted":
            try:
                verified = verify_write(args, plan["body"], result,
                                        lambda path, **params: read_books(profile, token, path, **params))
            except (ZohoError, TypeError, ValueError, argparse.ArgumentTypeError):
                verified = False
            receipt["verification"] = "verified" if verified else "requires_review"
        handle.seek(0)
        json.dump(receipt, handle)
        handle.truncate()
        handle.flush()
        os.fsync(handle.fileno())
    if receipt["status"] != "accepted":
        raise ZohoError(f"Zoho write status: {receipt['status']}. Check its receipt before retrying: {record}")
    return {**receipt, "receipt": str(record)}


def run_write(args, profile, token):
    if not profile.get("bookkeeping"):
        raise ZohoError("This command needs a Zoho Books bookkeeping grant")
    if args.execute and (not args.expect or not re.fullmatch(r"[0-9a-f]{64}", args.expect)):
        raise ZohoError("--execute requires an exact --expect SHA256 from the preview")
    if args.expect and not args.execute:
        raise ZohoError("--expect applies with --execute")
    try:
        plan = plan_write(args, profile, token)
    except (TypeError, argparse.ArgumentTypeError) as error:
        raise ZohoError("Invalid ID, date, or field type in write input") from error
    digest = fingerprint(plan)
    if not args.execute:
        return {"status": "preview", "fingerprint": digest, "plan": plan}
    if not hmac.compare_digest(args.expect, digest):
        raise ZohoError("The input or live preflight differs from the approved preview")
    try:
        return dispatch(args, plan, digest, profile, token)
    except OSError as error:
        raise ZohoError("Could not record the write safely. Check Zoho before retrying.") from error
