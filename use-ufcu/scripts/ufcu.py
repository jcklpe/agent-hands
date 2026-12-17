# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.1"]
# ///
"""Download a date-bounded UFCU Spreadsheet CSV through the bank's export UI."""

import argparse
from contextlib import contextmanager
import csv
from datetime import date, datetime
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, expect, sync_playwright


PORTAL = "https://myaccounts.ufcu.org"
ACCOUNT_LIST = f"{PORTAL}/en/my-accounts/list"
TRANSACTIONS = re.compile(rf"^{re.escape(PORTAL)}/en/my-accounts/details/[^/?#]+/transactions(?:[?#].*)?$")
FILTER_LABEL = re.compile(r"^(?:Filter|Filters Applied \(\d+\))$")
REQUIRED_COLUMNS = {"Account number(BBAN)", "Account name", "Book date", "Currency", "Amount",
                    "Credit/debit indicator", "Transaction reference", "Description"}
MAX_CSV_BYTES = 20 * 1024 * 1024


class ExportError(Exception):
    pass


def iso_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.")


def outside_checkout(directory):
    if any((parent / ".git").exists() for parent in (directory, *directory.parents)):
        raise ExportError("Choose a location outside Git checkouts for bank exports and browser state.")


def private_directory(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ExportError("UFCU browser state needs an owner-only directory and may not be a symlink.")


@contextmanager
def locked_profile(alias):
    root = Path(os.environ.get("AGENT_HANDS_STATE_DIR", Path.home() / ".agent-hands")).expanduser().resolve()
    outside_checkout(root)
    provider = root / "ufcu"
    account = provider / alias
    profile = account / "chrome"
    for directory in (provider, account, profile):
        private_directory(directory)
    lock_path = account / "profile.lock"
    with os.fdopen(os.open(lock_path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK, 0o600), "r+") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ExportError("The UFCU profile lock must be an owner-only regular file.")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ExportError("This UFCU browser profile is already in use.") from None
        yield profile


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
    page.goto(ACCOUNT_LIST, wait_until="domcontentloaded", timeout=30_000)
    try:
        page.get_by_role("navigation", name="Navigation bar").get_by_role("button", name="Accounts", exact=True).wait_for(
            timeout=300_000 if args.interactive else 15_000,
        )
    except BrowserTimeout:
        raise ExportError("No active UFCU session was detected. Rerun with --interactive and sign in through UFCU.") from None
    if page.url != ACCOUNT_LIST:
        page.goto(ACCOUNT_LIST, wait_until="domcontentloaded", timeout=30_000)
    expect(page).to_have_url(ACCOUNT_LIST, timeout=15_000)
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
    with locked_profile(args.profile) as profile, tempfile.TemporaryDirectory(prefix=".ufcu-", dir=parent) as temporary:
        staged = Path(temporary) / "transactions.csv"
        with sync_playwright() as playwright:
            try:
                context = playwright.chromium.launch_persistent_context(
                    profile, channel="chrome", headless=not args.interactive, chromium_sandbox=True, accept_downloads=True,
                    ignore_default_args=["--use-mock-keychain", "--password-store=basic"], downloads_path=temporary,
                )
            except BrowserError:
                raise ExportError("Could not start the dedicated Chrome profile. Check that Chrome is installed and the profile is closed.") from None
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.set_default_timeout(15_000)
                download_csv(page, args, staged)
            finally:
                context.close()
        staged.chmod(0o600)
        count = verify_csv(staged, args)
        os.link(staged, destination)
    return {"csv": str(destination), "start": args.start.isoformat(), "end": args.end.isoformat(), "rows": count}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", help="Name of this private UFCU browser profile")
    parser.add_argument("--account-name", required=True, help="Exact account label in UFCU Online Banking")
    parser.add_argument("--account-last-four", required=True, help="Last four digits of the account in the Spreadsheet CSV")
    parser.add_argument("--start", required=True, type=iso_date)
    parser.add_argument("--end", required=True, type=iso_date)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--interactive", action="store_true", help="Open Chrome and wait for you to sign in if needed")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", args.profile):
        parser.error("Use a lowercase profile name with letters, digits, or hyphens.")
    args.account_name = args.account_name.strip()
    if not args.account_name or not re.fullmatch(r"[0-9]{4}", args.account_last_four):
        parser.error("Supply the exact account label and four account digits.")
    if not 0 <= (args.end - args.start).days <= 365:
        parser.error("Use an ordered date range of at most 366 days.")
    try:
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
