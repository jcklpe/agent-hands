"""Share each tool's non-secret settings files between machines through Infisical, with optional per-machine variants.

A tool's files travel as one bundle: a single-line JSON object mapping each file's path, relative to the tool's state folder, to its text. The shared bundle is stored as AGENT_HANDS_SETTINGS_<TOOL>; a machine's own variant as AGENT_HANDS_SETTINGS_<TOOL>__<MACHINE>, which that machine uses instead. A local record of the last synced bundle's digest lets push and pull refuse to overwrite a side that changed since. Output names tools and files, never contents.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
from pathlib import Path

from credentials_core import SETTINGS_PREFIX as PREFIX, CredentialError, Infisical

BUNDLE_VERSION = 1
MACHINE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
# Files are relative to ~/.agent-hands/<folder>/. Runtime state, locks, journals, tokens and OAuth client files are never listed.
TOOLS = {
    "canvas": ("canvas", ["config/.env", "config/canvas-accounts.json"]),
    "github": ("github-settings", ["config/.env", "config/github-repos.json"]),
    "google": ("google", ["config/.env", "config/google-accounts.json"]),
    "microsoft": ("microsoft", ["config/.env", "config/m365-accounts.json"]),
    "odoo": ("odoo", ["config/.env", "config/odoo-accounts.json"]),
    "slack": ("slack", ["config/.env", "config/slack-accounts.json"]),
    "trello": ("trello", ["config/.env"]),
    "workday": ("workday", ["config/account.json"]),
}
# A settings file must not carry a key: a non-empty assignment whose name looks like one is refused before anything is stored.
SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|ACCESS_KEY)", re.IGNORECASE)
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def state_root() -> Path:
    selected = os.environ.get("AGENT_HANDS_STATE_DIR")
    return Path(selected).expanduser() if selected else Path.home() / ".agent-hands"


def record_path() -> Path:
    return state_root() / "credentials" / "state" / "settings-sync.json"


def check_machine(name: str) -> str:
    if not MACHINE_PATTERN.fullmatch(name or ""):
        raise CredentialError("invalid_machine", "Machine names are lower-case letters, digits and hyphens, like morris or lovelace-homelab")
    return name


def check_tool(tool: str) -> str:
    if tool not in TOOLS:
        raise CredentialError("unknown_tool", f"Unknown settings tool; choose from {', '.join(sorted(TOOLS))}")
    return tool


def entry_name(tool: str, machine: str | None = None) -> str:
    name = PREFIX + tool.upper().replace("-", "_")
    return name + "__" + machine.upper().replace("-", "_") if machine else name


def is_settings_name(name: str) -> bool:
    return name.startswith(PREFIX)


def tool_folder(tool: str) -> Path:
    return state_root() / TOOLS[tool][0]


def secret_lines(text: str) -> list[str]:
    names = []
    for line in text.splitlines():
        match = ASSIGNMENT.match(line)
        if match and SECRET_NAME.search(match.group(1)) and match.group(2).strip().strip("'\""):
            names.append(match.group(1))
    return names


def local_bundle(tool: str) -> dict[str, str]:
    """The tool's settings files present on this machine, as relative path to text."""
    folder = tool_folder(tool)
    files = {}
    for relative in TOOLS[tool][1]:
        path = folder / relative
        if path.is_symlink():
            raise CredentialError("unsafe_file", f"{tool}: {relative} is a symbolic link; settings sync reads only regular files")
        if path.is_file():
            files[relative] = path.read_text(encoding="utf-8")
    return files


def encode(files: dict[str, str]) -> str:
    return json.dumps({"version": BUNDLE_VERSION, "files": dict(sorted(files.items()))}, separators=(",", ":"), ensure_ascii=False)


def decode(tool: str, value: str) -> dict[str, str]:
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        raise CredentialError("settings_invalid", f"{tool}: the stored settings are not a settings bundle") from None
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(data, dict) or data.get("version") != BUNDLE_VERSION or not isinstance(files, dict):
        raise CredentialError("settings_invalid", f"{tool}: the stored settings are not a version {BUNDLE_VERSION} settings bundle")
    allowed = set(TOOLS[tool][1])
    for relative, text in files.items():
        if relative not in allowed or not isinstance(text, str):
            raise CredentialError("settings_invalid", f"{tool}: the stored settings name a file this tool does not sync")
    return files


def digest(files: dict[str, str]) -> str:
    return hashlib.sha256(encode(files).encode("utf-8")).hexdigest()


def load_record() -> dict:
    path = record_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise CredentialError("record_invalid", "The settings sync record is not readable JSON") from None
    return data if isinstance(data, dict) else {}


def save_record(record: dict) -> None:
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(path, json.dumps(record, indent=2, sort_keys=True) + "\n")


def write_private(path: Path, text: str) -> None:
    """Write through an owner-only temporary file and rename, keeping an existing file's permission bits."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    mode = (path.stat().st_mode & 0o777) if path.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(prefix=".settings-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


class Settings:
    def __init__(self, config: dict, infisical: Infisical | None = None):
        settings = config.get("infisical")
        if not settings:
            raise CredentialError("not_configured", "Settings sync needs Infisical; it is not configured on this machine")
        self.infisical = infisical or Infisical(settings)
        machine = config.get("machine")
        self.machine = check_machine(machine) if machine else None

    def remote(self, tool: str) -> tuple[str | None, dict[str, str] | None]:
        """The entry this machine uses (its own variant when one exists, otherwise the shared one) and its files."""
        if self.machine:
            value = self.infisical.get(entry_name(tool, self.machine))
            if value is not None:
                return entry_name(tool, self.machine), decode(tool, value)
        value = self.infisical.get(entry_name(tool))
        return (entry_name(tool), decode(tool, value)) if value is not None else (None, None)

    def state(self, tool: str, record: dict) -> dict:
        local = local_bundle(tool)
        source, remote = self.remote(tool)
        base = (record.get(tool) or {}).get("digest")
        local_digest = digest(local) if local else None
        remote_digest = digest(remote) if remote is not None else None
        if not local and remote is None:
            status = "absent"
        elif remote is None:
            status = "not_stored"
        elif not local:
            status = "not_local"
        elif local_digest == remote_digest:
            status = "current"
        elif base is None:
            status = "differs"
        elif local_digest == base:
            status = "stored_changed"
        elif remote_digest == base:
            status = "local_changed"
        else:
            status = "both_changed"
        return {"tool": tool, "status": status, "entry": source, "local_files": sorted(local), "stored_files": sorted(remote or {}),
                "_local": local, "_remote": remote, "_base": base}

    def status(self) -> list[dict]:
        record = load_record()
        return [public(self.state(tool, record)) for tool in sorted(TOOLS)]

    def push(self, tool: str, this_machine: bool = False, execute: bool = False, replace: bool = False) -> dict:
        check_tool(tool)
        if this_machine and not self.machine:
            raise CredentialError("no_machine", "This machine has no name yet; set one with configure --machine NAME")
        record = load_record()
        state = self.state(tool, record)
        local = state["_local"]
        if not local:
            raise CredentialError("nothing_to_push", f"{tool}: no settings files exist on this machine")
        for relative, text in local.items():
            found = secret_lines(text)
            if found:
                raise CredentialError("secret_in_settings", f"{tool}: {relative} assigns {', '.join(found)}; move keys with migrate before sharing settings")
        target = entry_name(tool, self.machine if this_machine else None)
        # Overwriting is safe when the target matches what this machine last synced, or is new, or already equals the local files.
        target_value = self.infisical.get(target)
        target_files = decode(tool, target_value) if target_value is not None else None
        safe = target_files is None or digest(target_files) == state["_base"] or digest(target_files) == digest(local)
        report = {"tool": tool, "entry": target, "files": sorted(local), "status_before": state["status"]}
        if not safe and not replace:
            raise CredentialError("stored_changed", f"{tool}: {target} changed since this machine last synced it; pull or compare first, or repeat with --replace to overwrite it")
        if not execute:
            return report | {"status": "preview", "next": "Repeat with --execute to store these files"}
        value = encode(local)
        self.infisical.set(target, value)
        if not hmac.compare_digest(self.infisical.get(target) or "", value):
            raise CredentialError("save_unverified", f"{tool}: Infisical did not return the stored settings")
        record[tool] = {"digest": digest(local), "entry": target}
        save_record(record)
        return report | {"status": "stored"}

    def pull(self, tool: str, execute: bool = False, replace: bool = False) -> dict:
        check_tool(tool)
        record = load_record()
        state = self.state(tool, record)
        remote = state["_remote"]
        if remote is None:
            raise CredentialError("not_stored", f"{tool}: no stored settings to pull")
        report = {"tool": tool, "entry": state["entry"], "files": sorted(remote), "status_before": state["status"]}
        local = state["_local"]
        safe = not local or digest(local) == state["_base"] or digest(local) == digest(remote)
        if not safe and not replace:
            raise CredentialError("local_changed", f"{tool}: this machine's settings changed since they were last synced; push or compare first, or repeat with --replace to overwrite them")
        if not execute:
            return report | {"status": "preview", "next": "Repeat with --execute to write these files"}
        folder = tool_folder(tool)
        for relative, text in remote.items():
            path = folder / relative
            if path.is_symlink():
                raise CredentialError("unsafe_file", f"{tool}: {relative} is a symbolic link; it was not replaced")
            write_private(path, text)
        record[tool] = {"digest": digest(remote), "entry": state["entry"]}
        save_record(record)
        return report | {"status": "written"}


def public(state: dict) -> dict:
    return {key: value for key, value in state.items() if not key.startswith("_")}
