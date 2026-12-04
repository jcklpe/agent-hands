"""Agent-facing credentials command. Output is JSON and never contains a credential value."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hmac  # noqa: E402

from credentials_core import CredentialError, Store, check_name, child_environment, config_path, env_file_values, load_config, remove_env_assignments  # noqa: E402
from credentials_prompt import prompt_and_save, terminal_prompt_child  # noqa: E402
from settings_sync import Settings, TOOLS, check_machine  # noqa: E402

DEFAULT_DOMAIN = "https://app.infisical.com"


def emit(payload: dict, code: int = 0) -> int:
    print(json.dumps(payload, indent=2))
    return code


def fail(error: CredentialError) -> int:
    return emit({"status": error.kind, "message": str(error)}, 2)


def cmd_status(_args) -> int:
    store = Store()
    infisical = store.config.get("infisical")
    report = {"status": "ok", "mode": store.mode, "settings": str(config_path()), "infisical_cli": shutil.which("infisical") is not None}
    if infisical:
        report["infisical"] = {key: infisical[key] for key in ("project_id", "environment", "path")}
    try:
        report["keyring_backend"] = store.keyring.describe()
    except CredentialError as error:
        report["keyring_backend"] = None
        report["keyring_problem"] = str(error)
    return emit(report)


def cmd_check(args) -> int:
    store = Store()
    results = []
    worst = 0
    for name in args.names:
        try:
            result = store.lookup(name).public()
        except CredentialError as error:
            result = {"name": name, "found": False, "source": None, "status": error.kind, "message": str(error)}
        if not result["found"]:
            worst = 1
        results.append(result)
    return emit({"status": "ok" if worst == 0 else "incomplete", "credentials": results}, worst)


def cmd_run(args) -> int:
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        return fail(CredentialError("usage", "Give the command to run after --"))
    try:
        env, reports = child_environment(Store(), args.name, allow_missing=args.allow_missing)
    except CredentialError as error:
        print(json.dumps({"status": error.kind, "message": str(error)}), file=sys.stderr)
        return 2
    notices = [notice for report in reports for notice in report["notices"]]
    if notices:
        print(json.dumps({"credentials_notices": notices}), file=sys.stderr)
    return subprocess.run(command, env=env).returncode


def cmd_prompt(args) -> int:
    outcome = prompt_and_save(args.name, Store())
    return emit({"status": outcome, "name": args.name}, 0 if outcome == "saved" else 1)


def cmd_sync(_args) -> int:
    report = Store().sync()
    return emit({"status": "synced", **report, "note": "Names only. Keys deleted in Infisical leave this machine's backup at their next lookup."})


def cmd_migrate(args) -> int:
    """Move named keys from a provider .env file into the store: preview, then save and verify, then optionally remove the moved lines."""
    path = Path(args.env_file).expanduser()
    if not path.is_file():
        return fail(CredentialError("env_file_missing", "The env file does not exist"))
    in_file = env_file_values(path)
    store = Store()
    rows, problems = [], []
    for name in args.name:
        assigned = in_file.get(name, [])
        row = {"name": name, "assignments_in_file": len(assigned)}
        if len(assigned) > 1:
            problems.append(f"{name} is assigned more than once in the file")
        try:
            current = store.lookup(name)
            row["store_source"] = current.source
            row["store"] = "absent" if current.value is None else ("same" if assigned and hmac.compare_digest(current.value, assigned[0]) else "different")
        except CredentialError as error:
            row["store"] = error.kind
            problems.append(f"{name}: {error}")
        rows.append(row)
    if problems:
        return emit({"status": "refused", "store_mode": store.mode, "credentials": rows, "problems": problems}, 2)
    if not args.execute:
        return emit({"status": "preview", "store_mode": store.mode, "env_file": str(path), "credentials": rows,
                     "next": "Repeat with --execute to save keys present in the file; add --remove to then delete their lines from the file"})
    notices = []
    for row in rows:
        assigned = in_file.get(row["name"], [])
        if not assigned:
            continue
        if not assigned[0]:
            return emit({"status": "refused", "credentials": rows, "problems": [f"{row['name']} is empty in the file"]}, 2)
        if row["store"] != "same":
            notices += store.save(row["name"], assigned[0])
        check = store.lookup(row["name"])
        row["store"] = "same" if check.value is not None and hmac.compare_digest(check.value, assigned[0]) else "different"
        row["store_source"] = check.source
    unverified = [row["name"] for row in rows if row["assignments_in_file"] and row["store"] != "same"]
    if unverified:
        return emit({"status": "unverified", "credentials": rows, "problems": [f"{name} did not read back from the store" for name in unverified]}, 2)
    removed = 0
    if args.remove:
        removed = remove_env_assignments(path, {row["name"] for row in rows if row["assignments_in_file"]})
        for row in rows:
            row["assignments_in_file"] = 0
    return emit({"status": "moved" if args.remove else "saved", "store_mode": store.mode, "env_file": str(path), "credentials": rows, "lines_removed": removed, "notices": notices,
                 "next": None if args.remove else "Repeat with --execute --remove to delete the moved lines from the file"})


def cmd_forget(args) -> int:
    Store().forget_local(args.name)
    return emit({"status": "forgotten", "name": args.name, "note": "Only this machine's saved copy was removed"})


def cmd_configure(args) -> int:
    path = config_path()
    current = load_config(path)
    proposed = dict(current)
    if args.keyring_only:
        proposed.pop("infisical", None)
    elif args.project_id or args.environment or args.path or args.domain or not (args.terminal or args.machine):
        infisical = dict(current.get("infisical") or {})
        for key, value in (("project_id", args.project_id), ("environment", args.environment), ("path", args.path), ("domain", args.domain)):
            if value:
                infisical[key] = value
        if not infisical.get("project_id"):
            return fail(CredentialError("usage", "Give --project-id, or --keyring-only"))
        infisical.setdefault("environment", "dev")
        infisical.setdefault("path", "/")
        infisical.setdefault("domain", DEFAULT_DOMAIN)
        proposed["infisical"] = infisical
    if args.terminal:
        proposed["terminal"] = args.terminal
    if args.machine:
        proposed["machine"] = check_machine(args.machine)
    changed = proposed != current
    if not args.execute:
        return emit({"status": "preview" if changed else "unchanged", "settings": str(path), "proposed": proposed, "next": "Repeat with --execute to save" if changed else None})
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        pending = path.with_name(path.name + ".pending")
        pending.write_text(json.dumps(proposed, indent=2) + "\n", encoding="utf-8")
        os.chmod(pending, 0o600)
        os.replace(pending, path)
    return emit({"status": "saved" if changed else "unchanged", "settings": str(path), "settings_now": proposed})


def cmd_login(_args) -> int:
    store = Store()
    settings = store.config.get("infisical")
    if not settings:
        return fail(CredentialError("not_configured", "Infisical is not configured; run configure first"))
    executable = shutil.which("infisical")
    if not executable:
        return fail(CredentialError("infisical_unavailable", "The infisical CLI is not installed"))
    done = subprocess.run([executable, "login", "--domain", settings.get("domain", DEFAULT_DOMAIN), "--silent"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        return emit({"status": "login_failed", "exit_status": done.returncode, "next": "The browser sign-in did not finish; try again"}, 2)
    return emit({"status": "logged_in", "domain": settings.get("domain", DEFAULT_DOMAIN), "next": "Run sync to copy every key into this machine's backup"})


def cmd_settings(args) -> int:
    settings = Settings(load_config())
    if args.action == "status":
        return emit({"status": "ok", "machine": settings.machine, "tools": settings.status(),
                     "note": "Names only. current: matches the stored copy; stored_changed: pull is safe; local_changed: push is safe; differs or both_changed: compare before choosing a side."})
    tools = sorted(TOOLS) if args.tool == "all" else [args.tool]
    results, worst = [], 0
    for tool in tools:
        try:
            if args.action == "push":
                results.append(settings.push(tool, this_machine=args.this_machine, execute=args.execute, replace=args.replace))
            else:
                results.append(settings.pull(tool, execute=args.execute, replace=args.replace))
        except CredentialError as error:
            if args.tool != "all" or error.kind not in ("nothing_to_push", "not_stored"):
                worst = 2
            results.append({"tool": tool, "status": error.kind, "message": str(error)})
    return emit({"status": "preview" if not args.execute else ("done" if worst == 0 else "incomplete"), "machine": settings.machine, "tools": results}, worst)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="credentials", description=__doc__)
    sub = parser.add_subparsers(dest="command_name", required=True)
    sub.add_parser("status", help="Show the configured store and backup, without values")
    check = sub.add_parser("check", help="Report whether named credentials are available, without values")
    check.add_argument("names", nargs="+", type=check_name_arg)
    run = sub.add_parser("run", help="Run a command with named credentials in its environment")
    run.add_argument("--name", action="append", required=True, type=check_name_arg)
    run.add_argument("--allow-missing", action="store_true", help="Start the command even when some names are not in the store")
    run.add_argument("command", nargs=argparse.REMAINDER)
    prompt = sub.add_parser("prompt", help="Ask the human for a key in a hidden prompt and save it on this machine")
    prompt.add_argument("name", type=check_name_arg)
    sub.add_parser("sync", help="Copy every Infisical key into this machine's backup")
    migrate = sub.add_parser("migrate", help="Move named keys from a provider .env file into the store")
    migrate.add_argument("--env-file", required=True)
    migrate.add_argument("--name", action="append", required=True, type=check_name_arg)
    migrate.add_argument("--execute", action="store_true")
    migrate.add_argument("--remove", action="store_true", help="With --execute, delete the moved lines once each key reads back from the store")
    forget = sub.add_parser("forget", help="Remove this machine's saved copy of a credential")
    forget.add_argument("name", type=check_name_arg)
    configure = sub.add_parser("configure", help="Preview or save the credentials settings")
    configure.add_argument("--project-id")
    configure.add_argument("--environment")
    configure.add_argument("--path")
    configure.add_argument("--domain")
    configure.add_argument("--keyring-only", action="store_true")
    configure.add_argument("--terminal", nargs="+", help="Linux terminal prefix that runs the following command in a new window")
    configure.add_argument("--machine", help="This machine's name for per-machine settings, like laptop")
    configure.add_argument("--execute", action="store_true")
    settings = sub.add_parser("settings", help="Share non-secret settings files between machines through Infisical")
    settings_sub = settings.add_subparsers(dest="action", required=True)
    settings_sub.add_parser("status", help="Compare each tool's local settings with the stored copy")
    for action, text in (("push", "Store this machine's settings files"), ("pull", "Write the stored settings files on this machine")):
        parser_action = settings_sub.add_parser(action, help=text)
        parser_action.add_argument("tool", choices=sorted(TOOLS) + ["all"])
        if action == "push":
            parser_action.add_argument("--this-machine", action="store_true", help="Store them as this machine's own variant instead of the shared copy")
        parser_action.add_argument("--execute", action="store_true")
        parser_action.add_argument("--replace", action="store_true", help="Overwrite a side that changed since the last sync, after comparing")
    sub.add_parser("login", help="Sign this machine in to Infisical through the browser")
    child = sub.add_parser("_terminal-prompt", help=argparse.SUPPRESS)
    child.add_argument("name")
    child.add_argument("--status-file", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command_name == "_terminal-prompt":
        return terminal_prompt_child(args.name, args.status_file)
    handlers = {"status": cmd_status, "check": cmd_check, "run": cmd_run, "prompt": cmd_prompt, "sync": cmd_sync, "migrate": cmd_migrate, "forget": cmd_forget, "configure": cmd_configure, "login": cmd_login, "settings": cmd_settings}
    try:
        return handlers[args.command_name](args)
    except CredentialError as error:
        return fail(error)


def check_name_arg(value: str) -> str:
    try:
        return check_name(value)
    except CredentialError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


if __name__ == "__main__":
    sys.exit(main())
