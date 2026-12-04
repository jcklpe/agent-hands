---
name: setup-credentials
description: "Store and look up service credentials for Agent Hands providers: Infisical as the primary store shared by all of a user's machines, each machine's OS credential store as the backup, a hidden key prompt outside the agent's view, and a run wrapper that hands keys only to the provider's own process."
---
# Setup Credentials
One lookup for the API keys and tokens that Agent Hands providers need, so that keys do not live in `.env` text files and a second machine does not need them copied by hand. Infisical is the primary store when it is configured. Each machine's OS credential store, through the Python `keyring` library, keeps a backup copy and is the only store for someone without an Infisical account. Design and decisions: [service credentials](../docs/active-spikes/service-credentials.md).

No command prints a credential value. Agents work with names, sources and statuses only. Do not ask the human to paste a key into chat or a command argument.

## Requirements
Python 3.11+ and uv. The environment's only direct dependency is `keyring` (MIT). Infisical sync additionally needs the official `infisical` CLI on the PATH and a free Infisical account or self-hosted server.

| Platform | OS credential store | Hidden key prompt | Status |
| --- | --- | --- | --- |
| macOS | Keychain | Built-in dialog | Keychain round-trip, the dialog and Infisical reads checked with synthetic names and values |
| Windows | Credential Manager | Windows PowerShell credential box | Untested |
| Linux desktop | GNOME Keyring or KWallet | A new window of the user's terminal app | Untested. A machine with no Secret Service running is unsupported for the backup |

Run commands as `uv run --project setup-credentials --locked python setup-credentials/scripts/credentials.py <command>` from the repository root. Output is JSON.

## Commands
| Command | What it does |
| --- | --- |
| `status` | Shows the mode (`infisical` or `keyring`), the settings file, whether the `infisical` CLI is installed, and the backup's backend. |
| `check NAME...` | Reports for each name whether it was found and where: `infisical`, `keyring`, `keyring-backup` or `missing`. Exit 1 when any is missing. |
| `run --name NAME [--name NAME...] [--allow-missing] -- COMMAND...` | Runs the command with those credentials in its environment. A missing credential fails before the command starts unless `--allow-missing` is given. Failures and backup use are reported on stderr, so the command's own output stays clean. |
| `migrate --env-file PATH --name NAME... [--execute [--remove]]` | Moves named keys from a provider `.env` into the store. Without `--execute` it previews, per name, whether the file assigns it and whether the store already has the same value. `--execute` saves and reads each back; `--execute --remove` then deletes only those assignment lines, keeping the file's other lines and permissions. Refuses a name assigned twice, and keeps the file when any key does not read back. Names only in output. |
| `configure --project-id ID [--environment ENV] [--path PATH] [--domain URL]` | Previews the Infisical settings; add `--execute` to save. `--keyring-only` removes them. `--terminal PREFIX...` sets the Linux terminal app, for example `--terminal tabby run`. `--machine NAME` names this machine for per-machine settings. |
| `login` | Signs this machine in to Infisical with the user's own account through the browser. |
| `prompt NAME` | Asks the human for the key in a hidden prompt and saves it to Infisical when configured, otherwise on this machine. Returns `saved` or `cancelled`. |
| `sync` | Copies every Infisical key into this machine's backup, so an outage does not strand keys this machine has never used. Run it after `login` and after adding keys elsewhere. Reports names only. |
| `forget NAME` | Removes only this machine's saved copy. |
| `settings status` / `settings push TOOL\|all [--this-machine]` / `settings pull TOOL\|all` | Shares tools' non-secret settings files between machines; see [Settings between machines](#settings-between-machines). Push and pull preview unless given `--execute`. |

Names are upper-case environment-variable names such as `CANVAS_TOKEN_UT`, matching what each provider already reads.

## Provider wiring
A provider's environment and `.env` still win, so a key keeps working where it is until it is migrated.
- **Python providers with their own environment** (Canvas, Slack, Google's OAuth helper) import `credentials_core` from the sibling folder and call `provider_value(NAME)`. Their environments include `keyring` for the backup.
- **Bash providers** (Trello, Odoo, Penpot's MCP launcher and check) source `scripts/credentials.sh` and call `agent_hands_credentials_reexec NAME... -- COMMAND...` after loading their `.env`. When a name is missing it re-runs the command once through `run --allow-missing`, marked with `AGENT_HANDS_CREDENTIALS_FILLED=1` so it never loops.
- **Python providers on the system interpreter** (Eventbrite, Penpot's backend commands) call `reexec_with([NAME])`, the same re-run in Python.

Provider tests set `AGENT_HANDS_CREDENTIALS_FILLED=1` or replace the lookup, so they never reach the real store.

## How lookup behaves
- **No Infisical settings:** reads and writes the OS credential store only.
- **Infisical answers with a value:** returns it and refreshes the saved copy.
- **Infisical unreachable or the CLI missing:** returns the saved copy as `keyring-backup` with a notice that it may be out of date. With no saved copy it fails as `infisical_unavailable`.
- **Infisical needs a login:** fails as `infisical_login_required` unless a saved copy exists; run `login`.
- **Infisical answers that the key does not exist:** deletes the saved copy and reports `missing`.

The backup is the OS credential store through the `keyring` library (Keychain on macOS), never a plain-text file. A machine has a backup copy of a key once it has looked it up or run `sync`. If the Infisical account itself were lost, each machine's backup copies remain, and most providers can issue a new key.

Provider code that produces a new value itself, such as a renewed token, saves it with `Store.save`. With Infisical, the value is passed to the CLI as `NAME=@file` through an owner-only temporary file that is removed afterwards, the CLI's output is discarded, the value is read back before it counts as saved, and the backup copy is refreshed. Without Infisical it goes to the OS credential store. A write that times out is reported as `infisical_write_uncertain`.

Settings live at `~/.agent-hands/credentials/config/settings.json`, overridden by `AGENT_HANDS_CREDENTIALS_CONFIG`. They hold only non-secret values: the Infisical project ID, environment, folder path, domain and the Linux terminal prefix. Infisical's own login session is kept by its CLI.

## Set up a machine
[setup-agent-hands](../setup-agent-hands/SKILL.md) runs this once per machine before any provider setup; it is safe to repeat, so the same steps reconcile a machine that is already set up. Check each step's state and act only on what is missing.
1. Confirm uv, then run `status`. It shows the mode, whether the `infisical` CLI is installed and the backup's backend.
2. Ask whether the user has an Infisical account with a project for Agent Hands, or wants one; a new user creates both on Infisical's website. Without one, keyring-only mode needs nothing more; mention that each machine then holds its own keys.
3. With an account: when the CLI is missing, install it from [Infisical's CLI install guide](https://infisical.com/docs/cli/overview) for the actual platform, within the user's setup authorization. When `status` shows no settings, ask the user for the project ID from the project's settings page and run `configure --project-id ID`, previewing before `--execute`. The project ID is not secret, but it stays in the private settings file, never in a repository. On Linux, ask which terminal app to open for prompts and set `--terminal`.
4. Run `login` when a lookup or `check` reports `infisical_login_required`; the user signs in through the browser.
5. Run `sync` so the backup holds every key, then `check` the names the selected providers need. Missing names are added in each provider's own setup.
6. With Infisical, name the machine with `configure --machine NAME`, then run `settings status`. On a new machine, `settings pull` the selected tools after previewing; on an existing one, settle any tool that is not `current` with the user.

A key that still sits in a provider's `.env` keeps working. Offer `migrate` for it: preview, then `--execute --remove` once the user agrees.

## Settings between machines
Non-secret settings, such as account lists, aliases, selected boards and courses and rate settings, are files under `~/.agent-hands/` on each machine. With Infisical configured, `settings` keeps a copy of each tool's files there so a new machine can start from them. Tools and files: Canvas (`.env`, accounts), GitHub (`.env`, repositories), Google (`.env`, accounts), Microsoft (`.env`, accounts), Odoo (`.env`, accounts), Slack (`.env`, accounts), Trello (`.env`) and Workday (account binding). Tokens, OAuth client files, locks, journals, transcription settings and this skill's own settings never travel.

Each tool's files are stored together as `AGENT_HANDS_SETTINGS_<TOOL>`, the shared copy. A machine that needs different settings stores its own variant with `push TOOL --this-machine`, saved as `AGENT_HANDS_SETTINGS_<TOOL>__<MACHINE>`; that machine then uses its variant and every other machine keeps the shared copy. A variant replaces whole files, not single fields. Name each machine once with `configure --machine NAME --execute`.

`status` compares each tool's local files with the copy this machine uses: `current`, `local_changed` (push is safe), `stored_changed` (pull is safe), `both_changed` or `differs` (compare with the user before choosing a side), `not_stored`, `not_local` or `absent`. Push and pull record what they synced and refuse to overwrite a side that changed since; `--replace` overrides that after the user has compared. Push refuses a file that assigns a non-empty value to a name that looks like a key, so keys stay separate and named. Pulled files are written owner-only. `sync` leaves settings entries out of the OS credential store, since they are already local files and can exceed Windows Credential Manager's size limit.

## Adding a key
Provider setup skills own which keys they need and how the user gets them; they hand off here to store each one. Run `prompt NAME`. On macOS and Windows a dialog appears; on Linux a new terminal window opens with a hidden prompt that saves the key itself. The key goes to Infisical when it is configured, otherwise to this machine's OS credential store. Only the outcome comes back to the agent. The human can also add the key on Infisical's website. Then `check` the name.

## Limits
Canvas, Slack, Trello, Odoo, Eventbrite and Penpot fall back to this store when a key is missing from the environment and their `.env`. Google keeps its refresh tokens and OAuth client here when Infisical is configured. Microsoft's Graph PowerShell sign-in already lives in the OS credential store, one sign-in per machine. Reads, login, not-found handling, a write with read-back, and removal of the backup copy after a key is deleted in Infisical have been checked against a real account with CLI 0.45.17, using a synthetic value; the other cases are tested against a fake CLI. Keys are written as shared secrets; the CLI's `secrets delete` defaults to personal secrets, so deleting one by hand needs `--type shared`. An agent that can run commands as the user could still run a provider with these keys; this keeps keys out of agent-visible output in normal use, not out of reach of a misbehaving agent.
