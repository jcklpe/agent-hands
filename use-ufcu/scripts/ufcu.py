# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.1"]
# ///
"""Download a date-bounded UFCU Spreadsheet CSV through the bank's export UI."""

import argparse
import csv
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from playwright.sync_api import Error as BrowserError, expect


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-ufcu" / "scripts"))
from ufcu_browser import ACCOUNT_LIST, PORTAL, ExportError, browser, open_signed_in, outside_checkout


TRANSACTIONS = re.compile(rf"^{re.escape(PORTAL)}/en/my-accounts/details/[^/?#]+/transactions(?:[?#].*)?$")
FILTER_LABEL = re.compile(r"^(?:Filter|Filters Applied \(\d+\))$")
REQUIRED_COLUMNS = {"Account number(BBAN)", "Account name", "Book date", "Currency", "Amount",
                    "Credit/debit indicator", "Transaction reference", "Description"}
MAX_CSV_BYTES = 20 * 1024 * 1024


def iso_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.")


def verify_csv(filename, args):
    if filename.stat().st_size > MAX_CSV_BYTES:
        raise ExportError("The UFCU export exceeds 20 MB. Use a shorter date range.")
    account_number = None
    count = 0
    try:
        with filename.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            headers = reader.fieldnames or []
            if not REQUIRED_COLUMNS.issubset(headers) or len(headers) != len(set(headers)):
                raise ExportError("The download did not have the UFCU Spreadsheet CSV headers.")
            for row in reader:
                if None in row or None in row.values():
                    raise ExportError("The UFCU download has a row with missing or extra columns.")
                number = row["Account number(BBAN)"].strip()
                if (not number.endswith(args.account_last_four)
                        or row["Account name"].strip().casefold() != args.account_name.casefold()
                        or (account_number is not None and number != account_number)):
                    raise ExportError("The CSV did not confirm the selected UFCU account.")
                account_number = number
                day = datetime.strptime(row["Book date"].strip(), "%m/%d/%Y").date()
                if not args.start <= day <= args.end:
                    raise ExportError("The CSV includes transactions outside the requested date range.")
                count += 1
    except (ValueError, csv.Error) as error:
        raise ExportError("The UFCU download has malformed CSV or a bad posting date.") from error
    if not count:
        raise ExportError("The download has no transaction rows to verify against the account.")
    return count


def open_account(page, args):
    open_signed_in(page, args.interactive)
    main = page.get_by_role("main")
    main.get_by_text(args.account_name, exact=True).click()
    expect(page).to_have_url(TRANSACTIONS, timeout=15_000)
    return main


def download_csv(page, args, staged):
    main = open_account(page, args)
    filters = main.get_by_role("button", name=FILTER_LABEL)
    start = main.get_by_role("textbox", name="Start Date", exact=True)
    end = main.get_by_role("textbox", name="End Date", exact=True)
    filters.wait_for()
    if not start.is_visible():
        filters.click()
    clear = main.get_by_role("button", name="Clear Filters", exact=True)
    if clear.is_visible():
        clear.click()
        if not start.is_visible():
            main.get_by_role("button", name="Filter", exact=True).click()
    expect(main.get_by_role("button", name=re.compile(r"^Filters Applied"))).not_to_be_visible()

    first_day = args.start.strftime("%m/%d/%Y")
    last_day = args.end.strftime("%m/%d/%Y")
    start.fill(first_day)
    end.fill(last_day)
    expect(start).to_have_value(first_day)
    expect(end).to_have_value(last_day)
    main.get_by_role("button", name="Apply", exact=True).click()
    expect(main.get_by_role("button", name="Filters Applied (2)", exact=True)).to_be_visible()
    expect(page).to_have_url(TRANSACTIONS)
    main.get_by_role("button", name="available export types", exact=True).click()
    with page.expect_download(timeout=30_000) as download:
        main.get_by_role("button", name="SPREADSHEET", exact=True).click()
    download.value.save_as(staged)


def export(args):
    destination = args.out.expanduser().absolute()
    parent = destination.parent.resolve(strict=True)
    outside_checkout(parent)
    destination = parent / destination.name
    if destination.suffix.lower() != ".csv" or os.path.lexists(destination):
        raise ExportError("Choose a new .csv output file in an existing directory.")
    if args.interactive:
        print("Complete sign-in and MFA in the UFCU browser if prompted.", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(prefix=".ufcu-", dir=parent) as temporary:
        staged = Path(temporary) / "transactions.csv"
        with browser(args.profile, interactive=args.interactive, downloads_path=temporary) as page:
            download_csv(page, args, staged)
        staged.chmod(0o600)
        count = verify_csv(staged, args)
        os.link(staged, destination)
    return {"csv": str(destination), "start": args.start.isoformat(), "end": args.end.isoformat(), "rows": count}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", help="Name of this private UFCU browser profile")
    parser.add_argument("--account-name", help="Exact account label in UFCU Online Banking")
    parser.add_argument("--account-last-four", help="Last four digits of the account in the Spreadsheet CSV")
    parser.add_argument("--start", type=iso_date)
    parser.add_argument("--end", type=iso_date)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--interactive", action="store_true", help="Open Chrome and wait for you to sign in if needed")
    parser.add_argument("--sign-in", action="store_true", help="Sign in to the dedicated UFCU profile without exporting")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", args.profile):
        parser.error("Use a lowercase profile name with letters, digits, or hyphens.")
    try:
        if args.sign_in:
            if any((args.account_name, args.account_last_four, args.start, args.end, args.out)):
                parser.error("--sign-in takes only the profile name.")
            print("Complete sign-in and MFA in the UFCU browser if prompted.", file=sys.stderr, flush=True)
            with browser(args.profile, interactive=True) as page:
                open_signed_in(page, True)
            print(json.dumps({"signed_in": True}))
        else:
            if not all((args.account_name, args.account_last_four, args.start, args.end, args.out)):
                parser.error("Export needs --account-name, --account-last-four, --start, --end and --out.")
            args.account_name = args.account_name.strip()
            if not args.account_name or not re.fullmatch(r"[0-9]{4}", args.account_last_four):
                parser.error("Supply the exact account label and four account digits.")
            if not 0 <= (args.end - args.start).days <= 365:
                parser.error("Use an ordered date range of at most 366 days.")
            print(json.dumps(export(args)))
    except ExportError as error:
        parser.exit(1, f"UFCU: {error}\n")
    except (BrowserError, AssertionError):
        parser.exit(1, "UFCU: Could not complete the download in Chrome. Check the account label, session, and filters.\n")
    except FileExistsError:
        parser.exit(1, "UFCU: The output already exists. Choose a new file.\n")
    except OSError:
        parser.exit(1, "UFCU: Could not open the profile or save the CSV. Check storage and permissions.\n")


if __name__ == "__main__":
    main()
