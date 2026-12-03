"""Hidden key entry outside the agent's view. Each path reports only saved, cancelled or a failure kind."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from credentials_core import CredentialError, Store, check_name

PROMPT_TIMEOUT = 600
CANCELLED = "cancelled"
SAVED = "saved"


def _dialog_text(name: str, where: str = "on this computer") -> str:
    return f"Paste the value for {name}. It is saved {where} for Agent Hands and is not shown to the agent."


def _destination(store: Store | None) -> str:
    return "to your Infisical project" if store is not None and store.infisical else "on this computer"


def ask_macos(name: str, runner=subprocess.run, where: str = "on this computer") -> str | None:
    script = [
        "-e", f'display dialog "{_dialog_text(name, where)}" default answer "" with hidden answer with title "Agent Hands" buttons {{"Cancel", "Save"}} default button "Save"',
        "-e", "text returned of result",
    ]
    try:
        done = runner(["osascript", *script], capture_output=True, text=True, timeout=PROMPT_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise CredentialError("prompt_timeout", "The key dialog was left open too long") from None
    if done.returncode != 0:
        if "-128" in (done.stderr or ""):
            return None
        raise CredentialError("prompt_failed", f"The key dialog failed with exit status {done.returncode}")
    return done.stdout.rstrip("\r\n")


def ask_windows(name: str, runner=subprocess.run, where: str = "on this computer") -> str | None:
    command = (
        f"$c = Get-Credential -UserName '{name}' -Message '{_dialog_text(name, where)}'; "
        "if ($c) { [Console]::Out.Write($c.GetNetworkCredential().Password) } else { exit 3 }"
    )
    try:
        done = runner(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True, timeout=PROMPT_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise CredentialError("prompt_timeout", "The key dialog was left open too long") from None
    except OSError:
        raise CredentialError("prompt_failed", "Windows PowerShell could not be started") from None
    if done.returncode == 3:
        return None
    if done.returncode != 0:
        raise CredentialError("prompt_failed", f"The key dialog failed with exit status {done.returncode}")
    return done.stdout


def terminal_command(config: dict, which=shutil.which) -> list[str]:
    """The prefix that opens a new terminal window running the arguments that follow it."""
    chosen = config.get("terminal")
    if chosen is not None:
        if not isinstance(chosen, list) or not chosen or not all(isinstance(part, str) and part for part in chosen):
            raise CredentialError("config_invalid", "terminal must be a list of strings, such as [\"tabby\", \"run\"]")
        return list(chosen)
    for prefix in (["xdg-terminal-exec"], ["gnome-terminal", "--"], ["x-terminal-emulator", "-e"]):
        if which(prefix[0]):
            return prefix
    raise CredentialError("terminal_missing", "No terminal app was found; set terminal in the credentials settings")


def ask_in_terminal(name: str, config: dict, runner=subprocess.Popen, which=shutil.which, sleep=time.sleep, clock=time.monotonic) -> str:
    """Open a separate terminal window whose prompt saves the key itself; only the outcome comes back."""
    prefix = terminal_command(config, which)
    directory = Path(tempfile.mkdtemp(prefix="agent-hands-prompt-"))
    os.chmod(directory, 0o700)
    status_file = directory / "status"
    script = Path(__file__).resolve().with_name("credentials.py")
    try:
        try:
            runner([*prefix, sys.executable, str(script), "_terminal-prompt", name, "--status-file", str(status_file)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            raise CredentialError("terminal_missing", f"The terminal app {prefix[0]} could not be started") from None
        deadline = clock() + PROMPT_TIMEOUT
        while clock() < deadline:
            if status_file.is_file():
                outcome = status_file.read_text(encoding="utf-8").strip()
                if outcome in (SAVED, CANCELLED):
                    return outcome
                raise CredentialError(outcome or "prompt_failed", "The key prompt could not save the key")
            sleep(0.5)
        raise CredentialError("prompt_timeout", "The key prompt was left open too long")
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def terminal_prompt_child(name: str, status_file: Path, store: Store | None = None, read=None) -> int:
    """Runs inside the separate terminal window. The typed value goes straight to the store."""
    import getpass  # noqa: PLC0415

    read = read or (lambda: getpass.getpass(f"Paste the value for {name} (hidden), then press Enter. Leave it empty to cancel: "))
    store = store or Store()
    outcome = SAVED
    try:
        check_name(name)
        value = read()
        if not value:
            outcome = CANCELLED
        else:
            store.save(name, value)
    except (KeyboardInterrupt, EOFError):
        outcome = CANCELLED
    except CredentialError as error:
        outcome = error.kind
    status_file.write_text(outcome, encoding="utf-8")
    return 0 if outcome in (SAVED, CANCELLED) else 1


def prompt_and_save(name: str, store: Store, platform: str = sys.platform, **hooks) -> str:
    """Ask for a key and save it to the primary store: Infisical when configured, otherwise this machine's OS store."""
    check_name(name)
    if platform == "darwin":
        value = ask_macos(name, where=_destination(store), **hooks)
    elif platform == "win32":
        value = ask_windows(name, where=_destination(store), **hooks)
    else:
        return ask_in_terminal(name, store.config, **hooks)
    if not value:
        return CANCELLED
    store.save(name, value)
    return SAVED
