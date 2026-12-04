"""Credential lookup with Infisical as the primary store and the OS keyring as the backup.

Values never leave this module except as return values to trusted provider code or as environment entries for a child process. Nothing here prints a value.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

KEYRING_SERVICE = "agent-hands"
NOT_FOUND = "*not found*"
NAME_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,127}")
INFISICAL_TIMEOUT = 30
SETTINGS_PREFIX = "AGENT_HANDS_SETTINGS_"


class CredentialError(Exception):
    """A failure with a stable kind for structured output; the message never contains a value."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class Result:
    name: str
    value: str | None
    source: str  # infisical | keyring | keyring-backup | missing
    notices: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {"name": self.name, "found": self.value is not None, "source": self.source, "notices": self.notices}


def check_name(name: str) -> str:
    if not NAME_PATTERN.fullmatch(name or ""):
        raise CredentialError("invalid_name", "Credential names are upper-case letters, digits and underscores, starting with a letter, like CANVAS_UT_TOKEN")
    return name


def config_path() -> Path:
    selected = os.environ.get("AGENT_HANDS_CREDENTIALS_CONFIG")
    if selected:
        return Path(selected).expanduser()
    return Path.home() / ".agent-hands" / "credentials" / "config" / "settings.json"


def load_config(path: Path | None = None) -> dict:
    path = path or config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise CredentialError("config_invalid", "The credentials settings file is not readable JSON") from None
    if not isinstance(data, dict):
        raise CredentialError("config_invalid", "The credentials settings file must hold a JSON object")
    infisical = data.get("infisical")
    if infisical is not None:
        if not isinstance(infisical, dict) or not isinstance(infisical.get("project_id"), str) or not infisical["project_id"].strip():
            raise CredentialError("config_invalid", "infisical.project_id must be a non-empty string")
        for key, default in (("environment", "dev"), ("path", "/")):
            value = infisical.setdefault(key, default)
            if not isinstance(value, str) or not value:
                raise CredentialError("config_invalid", f"infisical.{key} must be a non-empty string")
    return data


class Infisical:
    """Reads through the official CLI. The user's own `infisical login` session authorizes it."""

    def __init__(self, settings: dict, executable: str | None = None, runner=subprocess.run):
        self.settings = settings
        self.executable = executable or os.environ.get("AGENT_HANDS_INFISICAL_BIN") or shutil.which("infisical")
        self.runner = runner

    def get(self, name: str) -> str | None:
        """Return the value, None when Infisical says the key does not exist, or raise unavailable."""
        if not self.executable:
            raise CredentialError("infisical_unavailable", "The infisical CLI is not installed")
        command = [self.executable, "secrets", "get", name, "--output", "json", "--silent",
                   "--projectId", self.settings["project_id"], "--env", self.settings["environment"], "--path", self.settings["path"]]
        env = dict(os.environ, INFISICAL_DISABLE_UPDATE_CHECK="true")
        try:
            done = self.runner(command, capture_output=True, text=True, timeout=INFISICAL_TIMEOUT, env=env, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise CredentialError("infisical_unavailable", "Infisical did not answer in time") from None
        except OSError:
            raise CredentialError("infisical_unavailable", "The infisical CLI could not be started") from None
        if done.returncode != 0:
            text = (done.stderr or "").lower()
            if "login" in text or "unauthor" in text or "authenticat" in text:
                raise CredentialError("infisical_login_required", "Infisical needs a login on this machine (run the login command)")
            raise CredentialError("infisical_unavailable", f"The infisical CLI failed with exit status {done.returncode}")
        try:
            rows = json.loads(done.stdout or "null")
        except json.JSONDecodeError:
            raise CredentialError("infisical_unavailable", "The infisical CLI returned output that is not JSON") from None
        if not rows:
            return None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise CredentialError("infisical_unavailable", "The infisical CLI returned an unexpected shape")
        for row in rows:
            if row.get("secretKey") == name:
                value = row.get("secretValue")
                if value == NOT_FOUND or value is None:
                    return None
                if not isinstance(value, str):
                    raise CredentialError("infisical_unavailable", "The infisical CLI returned a non-text value")
                return value
        return None

    def list(self) -> dict[str, str]:
        """Every shared secret in the configured folder, as name to value. Values stay in memory."""
        if not self.executable:
            raise CredentialError("infisical_unavailable", "The infisical CLI is not installed")
        command = [self.executable, "secrets", "--output", "json", "--silent",
                   "--projectId", self.settings["project_id"], "--env", self.settings["environment"], "--path", self.settings["path"]]
        env = dict(os.environ, INFISICAL_DISABLE_UPDATE_CHECK="true")
        try:
            done = self.runner(command, capture_output=True, text=True, timeout=INFISICAL_TIMEOUT, env=env, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise CredentialError("infisical_unavailable", "Infisical did not answer in time") from None
        except OSError:
            raise CredentialError("infisical_unavailable", "The infisical CLI could not be started") from None
        if done.returncode != 0:
            text = (done.stderr or "").lower()
            if "login" in text or "unauthor" in text or "authenticat" in text:
                raise CredentialError("infisical_login_required", "Infisical needs a login on this machine (run the login command)")
            raise CredentialError("infisical_unavailable", f"The infisical CLI failed with exit status {done.returncode}")
        try:
            rows = json.loads(done.stdout or "[]")
        except json.JSONDecodeError:
            raise CredentialError("infisical_unavailable", "The infisical CLI returned output that is not JSON") from None
        if rows is None:
            return {}
        if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("secretKey"), str) and isinstance(row.get("secretValue"), str) for row in rows):
            raise CredentialError("infisical_unavailable", "The infisical CLI returned an unexpected shape")
        return {row["secretKey"]: row["secretValue"] for row in rows}

    def set(self, name: str, value: str) -> None:
        """Create or replace a shared secret. The value reaches the CLI through a private file, never an argument, and the CLI's output is discarded."""
        if not self.executable:
            raise CredentialError("infisical_unavailable", "The infisical CLI is not installed")
        directory = tempfile.mkdtemp(prefix="agent-hands-credential-")
        holder = os.path.join(directory, "value")
        try:
            os.chmod(directory, 0o700)
            descriptor = os.open(holder, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(value)
            command = [self.executable, "secrets", "set", f"{name}=@{holder}", "--silent", "--type", "shared",
                       "--projectId", self.settings["project_id"], "--env", self.settings["environment"], "--path", self.settings["path"]]
            env = dict(os.environ, INFISICAL_DISABLE_UPDATE_CHECK="true")
            try:
                done = self.runner(command, capture_output=True, text=True, timeout=INFISICAL_TIMEOUT, env=env, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                raise CredentialError("infisical_write_uncertain", "Infisical did not answer in time; the key may or may not have been saved") from None
            except OSError:
                raise CredentialError("infisical_unavailable", "The infisical CLI could not be started") from None
        finally:
            try:
                os.unlink(holder)
            except FileNotFoundError:
                pass
            os.rmdir(directory)
        if done.returncode != 0:
            text = (done.stderr or "").lower()
            if "login" in text or "unauthor" in text or "authenticat" in text:
                raise CredentialError("infisical_login_required", "Infisical needs a login on this machine (run the login command)")
            raise CredentialError("infisical_write_failed", f"The infisical CLI could not save the key (exit status {done.returncode})")


class Keyring:
    """The OS credential store through the keyring library, imported only when used."""

    def __init__(self, backend=None, service: str = KEYRING_SERVICE):
        self._backend = backend
        self.service = service

    def _module(self):
        if self._backend is None:
            try:
                import keyring  # noqa: PLC0415
            except ImportError:
                raise CredentialError("keyring_unavailable", "The keyring package is not installed in this environment") from None
            self._backend = keyring
        return self._backend

    def _call(self, method: str, *args):
        module = self._module()
        try:
            return getattr(module, method)(self.service, *args)
        except CredentialError:
            raise
        except Exception as error:  # keyring backends raise many types; none carry the value
            kind = type(error).__name__
            if kind == "PasswordDeleteError":
                return None
            raise CredentialError("keyring_unavailable", f"The OS credential store refused the request ({kind})") from None

    def get(self, name: str) -> str | None:
        return self._call("get_password", name)

    def set(self, name: str, value: str) -> None:
        self._call("set_password", name, value)

    def delete(self, name: str) -> None:
        self._call("delete_password", name)

    def describe(self) -> str:
        module = self._module()
        try:
            return type(module.get_keyring()).__name__
        except Exception:
            return "unknown"


class Store:
    def __init__(self, config: dict | None = None, infisical: Infisical | None = None, keyring_store: Keyring | None = None):
        self.config = load_config() if config is None else config
        settings = self.config.get("infisical")
        self.infisical = infisical if infisical is not None else (Infisical(settings) if settings else None)
        self.keyring = keyring_store or Keyring(service=self.config.get("keyring_service", KEYRING_SERVICE))

    @property
    def mode(self) -> str:
        return "infisical" if self.infisical else "keyring"

    def lookup(self, name: str) -> Result:
        check_name(name)
        if not self.infisical:
            value = self.keyring.get(name)
            return Result(name, value, "keyring" if value is not None else "missing")
        try:
            value = self.infisical.get(name)
        except CredentialError as error:
            return self._backup(name, error)
        notices = []
        if value is None:
            try:
                self.keyring.delete(name)
            except CredentialError as error:
                notices.append(f"Could not remove the saved copy: {error}")
            return Result(name, None, "missing", notices)
        try:
            if self.keyring.get(name) != value:
                self.keyring.set(name, value)
        except CredentialError as error:
            notices.append(f"No backup copy saved: {error}")
        return Result(name, value, "infisical", notices)

    def _backup(self, name: str, reason: CredentialError) -> Result:
        try:
            value = self.keyring.get(name)
        except CredentialError as error:
            raise CredentialError(reason.kind, f"{reason}; the backup is also unavailable: {error}") from None
        if value is None:
            raise CredentialError(reason.kind, f"{reason}, and no saved copy exists on this machine")
        return Result(name, value, "keyring-backup", [f"{reason}; used the saved copy on this machine, which may be out of date"])

    def save(self, name: str, value: str) -> list[str]:
        """Save a value to the primary store (Infisical when configured, otherwise the OS store) and read it back."""
        check_name(name)
        if not value:
            raise CredentialError("empty_value", "An empty value was not saved")
        if not self.infisical:
            self.keyring.set(name, value)
            if not hmac.compare_digest(self.keyring.get(name) or "", value):
                raise CredentialError("save_unverified", "The OS credential store did not return the saved value")
            return []
        self.infisical.set(name, value)
        if not hmac.compare_digest(self.infisical.get(name) or "", value):
            raise CredentialError("save_unverified", "Infisical did not return the saved value")
        try:
            self.keyring.set(name, value)
        except CredentialError as error:
            return [f"No backup copy saved: {error}"]
        return []

    def sync(self) -> dict:
        """Copy every Infisical key with a valid name into this machine's backup, so an outage does not strand keys this machine has never used."""
        if not self.infisical:
            raise CredentialError("not_configured", "Infisical is not configured, so there is nothing to copy")
        values = self.infisical.list()
        report = {"copied": [], "already_current": [], "skipped_names": [], "settings_entries": []}
        for name in sorted(values):
            value = values[name]
            if not NAME_PATTERN.fullmatch(name) or not value:
                report["skipped_names"].append(name)
                continue
            if name.startswith(SETTINGS_PREFIX):
                # Settings bundles are not keys, already exist as local files, and can exceed Windows Credential Manager's size limit.
                report["settings_entries"].append(name)
                continue
            if self.keyring.get(name) == value:
                report["already_current"].append(name)
            else:
                self.keyring.set(name, value)
                report["copied"].append(name)
        return report

    def forget_local(self, name: str) -> None:
        self.keyring.delete(check_name(name))


def child_environment(store: Store, names: list[str], base: dict | None = None, allow_missing: bool = False) -> tuple[dict, list[dict]]:
    """Build a child environment holding the named credentials; fail before launch when any is missing, unless missing ones are allowed."""
    env = dict(os.environ if base is None else base)
    reports = []
    missing = []
    for name in names:
        result = store.lookup(name)
        reports.append(result.public())
        if result.value is None:
            missing.append(name)
        else:
            env[name] = result.value
    if missing and not allow_missing:
        raise CredentialError("credential_missing", "Missing credentials: " + ", ".join(missing))
    return env, reports


def provider_value(name: str, store: Store | None = None, warn=None) -> str | None:
    """For provider code that imports this module: the value, or None when the store holds nothing or is unusable because neither Infisical nor an OS store is available. Other failures raise CredentialError. Notices go to warn, never the value."""
    try:
        store = store or Store()
        result = store.lookup(name)
    except CredentialError as error:
        if error.kind == "keyring_unavailable" and (store is None or not store.infisical):
            return None
        raise
    for notice in result.notices:
        (warn or (lambda text: print(f"WARNING: credentials store: {text}", file=sys.stderr)))(notice)
    return result.value


FILLED_MARKER = "AGENT_HANDS_CREDENTIALS_FILLED"


def reexec_with(names: list[str], argv: list[str] | None = None) -> None:
    """Re-run this Python program under `credentials.py run` so the named keys arrive in its environment. Returns, changing nothing, when re-running already happened or uv is missing."""
    if os.environ.get(FILLED_MARKER) or not names:
        return
    uv = shutil.which("uv")
    if not uv:
        return
    project = Path(__file__).resolve().parents[1]
    command = [uv, "run", "--quiet", "--project", str(project), "--locked", "python", str(project / "scripts" / "credentials.py"), "run", "--allow-missing"]
    for name in names:
        command += ["--name", check_name(name)]
    command += ["--", sys.executable, *(sys.argv if argv is None else argv)]
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve(uv, command, dict(os.environ, **{FILLED_MARKER: "1"}))


ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def env_file_values(path: Path) -> dict[str, list[str]]:
    """Literal assignments in a provider .env file, parsed as data the way providers read them: trimmed, outer matching quotes removed. Each name maps to every value assigned to it."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        raise CredentialError("env_file_unreadable", "The env file could not be read as UTF-8 text") from None
    values: dict[str, list[str]] = {}
    for line in lines:
        match = ASSIGNMENT.match(line)
        if not match or line.strip().startswith("#"):
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
            value = value[1:-1]
        values.setdefault(match.group(1), []).append(value)
    return values


def remove_env_assignments(path: Path, names: set[str]) -> int:
    """Remove the named assignment lines in place, keeping every other line and the file's permissions. Returns the number removed."""
    raw = path.read_bytes()
    kept, removed = [], 0
    for line in raw.decode("utf-8").splitlines(keepends=True):
        match = ASSIGNMENT.match(line.rstrip("\r\n"))
        if match and match.group(1) in names and not line.strip().startswith("#"):
            removed += 1
            continue
        kept.append(line)
    mode = path.stat().st_mode & 0o777
    descriptor, pending = tempfile.mkstemp(prefix=".env.credentials-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            os.chmod(pending, mode)
            stream.write("".join(kept))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    return removed
