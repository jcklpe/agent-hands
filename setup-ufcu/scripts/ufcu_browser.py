"""Own the dedicated UFCU Chrome session and interactive login."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, expect, sync_playwright


PORTAL = "https://myaccounts.ufcu.org"
ACCOUNT_LIST = f"{PORTAL}/en/my-accounts/list"


class ExportError(Exception):
    pass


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


@contextmanager
def browser(alias, interactive=False, downloads_path=None):
    with locked_profile(alias) as profile, sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                profile, channel="chrome", headless=not interactive, chromium_sandbox=True,
                accept_downloads=downloads_path is not None, downloads_path=downloads_path,
                ignore_default_args=["--use-mock-keychain", "--password-store=basic"],
            )
        except BrowserError:
            raise ExportError("Could not start the dedicated Chrome profile. Check that Chrome is installed and the profile is closed.") from None
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15_000)
            yield page
        finally:
            context.close()


def open_signed_in(page, interactive):
    page.goto(ACCOUNT_LIST, wait_until="domcontentloaded", timeout=30_000)
    try:
        page.get_by_role("navigation", name="Navigation bar").get_by_role("button", name="Accounts", exact=True).wait_for(
            timeout=300_000 if interactive else 15_000,
        )
    except BrowserTimeout:
        raise ExportError("No active UFCU session was detected. Run UFCU setup or use --interactive to sign in.") from None
    if page.url != ACCOUNT_LIST:
        page.goto(ACCOUNT_LIST, wait_until="domcontentloaded", timeout=30_000)
    expect(page).to_have_url(ACCOUNT_LIST, timeout=15_000)
