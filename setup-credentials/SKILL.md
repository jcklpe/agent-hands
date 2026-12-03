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
| `run --name NAME [--name NAME...] -- COMMAND...` | Runs the command with those credentials in its environment. A missing credential fails before the command starts. Backup use is reported on stderr. |
| `configure --project-id ID [--environment ENV] [--path PATH] [--domain URL]` | Previews the Infisical settings; add `--execute` to save. `--keyring-only` removes them. `--terminal PREFIX...` sets the Linux terminal app, for example `--terminal tabby run`. |
| `login` | Signs this machine in to Infisical with the user's own account through the browser. |
| `prompt NAME` | Asks the human for the key in a hidden prompt and saves it to Infisical when configured, otherwise on this machine. Returns `saved` or `cancelled`. |
| `sync` | Copies every Infisical key into this machine's backup, so an outage does not strand keys this machine has never used. Run it after `login` and after adding keys elsewhere. Reports names only. |
| `sync` | Copies every Infisical key into this machine's backup, so an outage does not strand keys this machine has never used. Run it after `login` and after adding keys elsewhere. Reports names only. |
| `forget NAME` | Removes only this machine's saved copy. |

Names are upper-case environment-variable names such as `CANVAS_UT_TOKEN`, matching what each provider already reads.

## How lookup behaves
- **No Infisical settings:** reads and writes the OS credential store only.
- **Infisical answers with a value:** returns it and refreshes the saved copy.
- **Infisical unreachable or the CLI missing:** returns the saved copy as `keyring-backup` with a notice that it may be out of date. With no saved copy it fails as `infisical_unavailable`.
- **Infisical needs a login:** fails as `infisical_login_required` unless a saved copy exists; run `login`.
- **Infisical answers that the key does not exist:** deletes the saved copy and reports `missing`.

The backup is the OS credential store through the `keyring` library (Keychain on macOS), never a plain-text file. A machine has a backup copy of a key once it has looked it up or run `sync`. If the Infisical account itself were lost, each machine's backup copies remain, and most providers can issue a new key.

The backup is the OS credential store through the `keyring` library (Keychain on macOS), never a plain-text file. A machine has a backup copy of a key once it has looked it up or run `sync`. If the Infisical account itself were lost, each machine's backup copies remain, and most providers can issue a new key.

Provider code that produces a new value itself, such as a renewed token, saves it with `Store.save`. With Infisical, the value is passed to the CLI as `NAME=@file` through an owner-only temporary file that is removed afterwards, the CLI's output is discarded, the value is read back before it counts as saved, and the backup copy is refreshed. Without Infisical it goes to the OS credential store. A write that times out is reported as `infisical_write_uncertain`.

Settings live at `~/.agent-hands/credentials/config/settings.json`, overridden by `AGENT_HANDS_CREDENTIALS_CONFIG`. They hold only non-secret values: the Infisical project ID, environment, folder path, domain and the Linux terminal prefix. Infisical's own login session is kept by its CLI.

## Adding a key
Run `prompt NAME`. On macOS and Windows a dialog appears; on Linux a new terminal window opens with a hidden prompt that saves the key itself. The key goes to Infisical when it is configured, otherwise to this machine's OS credential store. Only the outcome comes back to the agent. The human can also add the key on Infisical's website. Then `check` the name.

## Limits
Canvas reads an account's token from this store when the environment and its `.env` lack it; other providers still use their own `.env` files until each is migrated. Reads, login, not-found handling, a write with read-back, and removal of the backup copy after a key is deleted in Infisical have been checked against a real account with CLI 0.45.17, using a synthetic value; the other cases are tested against a fake CLI. Keys are written as shared secrets; the CLI's `secrets delete` defaults to personal secrets, so deleting one by hand needs `--type shared`. An agent that can run commands as the user could still run a provider with these keys; this keeps keys out of agent-visible output in normal use, not out of reach of a misbehaving agent.
