---
attention: live
status: selected
implementation: in-progress
decision_date: 2026-12-03
reviewed: 2026-12-03
---
# Service credentials across machines
[Decision tasks and coding handoff](service-credentials.todo.md). **Decision selected on 2026-12-03:** Agent Hands reads service credentials through one small lookup layer. Infisical is the primary store. Each machine's operating-system credential store, through the Python `keyring` library, is the backup. Implementation is in progress in [setup-credentials](../../setup-credentials/SKILL.md). Creating an Infisical account, logging in a machine or migrating a real key each still needs the user's scoped go-ahead.

## Goal and requirements
- **Several machines.** The user runs Agent Hands on macOS, Linux and Windows. Setting up another machine should not mean copying keys by hand.
- **Easy setup for other people.** Someone who pulls down Agent Hands should be able to set up their tools without opening provider pages, copying keys and pasting them into text files. Where a provider offers a browser login, setup uses it. Where a key has to be copied once from a provider's page, setup takes it in a hidden prompt and stores it directly.
- **Open source is a firm requirement.** Every required component must be under an OSI-approved license. Source-available licenses do not qualify.
- **Agents run the commands, not the human.** Setup prompts and logins happen in the browser, a native dialog, or a separate prompt window whose input the agent cannot read. The human never types into the agent's own terminal. No key is pasted into chat, passed as a tool argument or written to tracked config.
- **A free account is acceptable.** Users are expected to create a free Infisical account or run their own server. Someone who does not can still use the `keyring` backup on its own.

Today each provider keeps its credentials in plain files under `~/.agent-hands/<provider>/config/`: `.env` files with API keys, and for Google, OAuth client and token JSON files. This work replaces that storage; it does not change provider behavior.

## Selected design
| Layer | Selected | Notes |
| --- | --- | --- |
| Lookup | One small Agent Hands function that provider scripts call by name, such as `canvas` / `api_token`, in place of reading `.env` files | Non-secret settings (account aliases, base URLs, defaults) stay in local config. |
| Primary store | Infisical | Each machine logs in once through the browser with the user's own account (`infisical login`); there are no per-machine identities. Keys are read from one shared project that the user can edit on the web. |
| Backup store | Python `keyring` (MIT) | macOS Keychain, Windows Credential Manager, and GNOME Keyring on Linux. Agent Hands targets desktop machines; a Linux machine with no Secret Service running is unsupported for the backup, and the lookup says so rather than falling back to a file. |
| Setup | One guided setup command per provider | Browser login where the provider supports it. Otherwise setup opens the provider's key page and asks for the key in a hidden prompt, which saves it to Infisical when configured and to `keyring` otherwise. Adding the key on Infisical's own page also works. |

## How the backup works
- **No Infisical configured:** the lookup reads and writes `keyring` only.
- **Infisical configured and reachable:** the lookup reads from Infisical and saves a copy in `keyring`.
- **Infisical unreachable:** the lookup uses the saved `keyring` copy and reports that it did, so a stale key is visible rather than silent.
- **Infisical answers that a key no longer exists:** the lookup deletes the saved copy and fails. A key removed in Infisical stops working on every machine at its next successful lookup.
- **Filling the backup ahead of time:** `sync` copies every Infisical key into `keyring`, so a machine is covered during an outage even for keys it has not used yet. Run it after `login`.

The backup is `keyring`, not a `.env` file: a plain-text file is readable by any process running as the user, including an agent's shell, while the OS store is encrypted and locked with the user's login. Losing the Infisical account is unlikely; if it happened, each machine's `keyring` copies remain and most providers can issue a new key.

## Hidden key prompt
Saves the typed key to Infisical when it is configured, otherwise to `keyring`. The agent gets back only `saved` or `cancelled`, never the value.
- **macOS:** a built-in dialog with hidden input.
- **Windows:** the PowerShell credential box.
- **Linux:** a small text prompt in a new window of the user's own terminal app (set in the credentials settings; `xdg-terminal-exec` or GNOME Terminal otherwise), which setup opens. The agent did not start that terminal session and cannot read what is typed into it. The prompt saves the key itself and reports only the outcome. Desktop dialog tools such as `zenity` vary too much between installs to rely on.

Provider scripts never learn which store answered. A later MCP interface can use the same lookup without returning secrets to the model.

## Why Infisical
- **License.** The Infisical server, the `infisical` CLI and Agent Vault are MIT except for directories named `ee/`, which hold paid enterprise features. Secret storage, machine identities and the CLI fall outside `ee/`, and the server can be self-hosted. Checked against each repository's LICENSE file on 2026-12-03.
- **Cost.** The Free plan is $0 for up to 5 identities. People and machine identities both count, so one person with three machines fits. The official pricing page listed unlimited projects on the Free plan on 2026-12-03, after an August 2026 change from 3. Limits have changed before; check [pricing](https://infisical.com/pricing) before relying on them.
- **Cross-platform.** The CLI runs on macOS, Linux and Windows. `infisical run -- <command>` passes keys to that one child process.
- **Separation.** Agent keys live in a project of their own, apart from the user's personal password vault.

Accepted costs: each user needs a free Infisical account or their own server, and fresh keys depend on the hosted service being up. The user judged both acceptable; the `keyring` copy covers outages.

## Google OAuth
Google sign-ins have a long-lived refresh token and short-lived access tokens. The refresh token is stored in Infisical, so every machine shares each sign-in. Each machine makes and keeps its own access tokens locally; they never sync, so machines cannot overwrite each other. Infisical is written only when the user signs in again for an account, and every machine then picks up the new refresh token. The user's Google OAuth app is in production publishing status, so refresh tokens do not expire after 7 days as they do for apps in Testing.

## Alternatives considered
| Option | Outcome |
| --- | --- |
| Bitwarden Secrets Manager with `bws` | Rejected. `bws` is under the Bitwarden SDK License and the Secrets Manager server code is under the Bitwarden License. Neither is open source. |
| Bitwarden Password Manager through `bw` (GPLv3) as the key store | Not selected. An unlocked session opens the whole personal vault, not just agent keys. Vault cleanup is a separate scope; see [vault inspection](../scratch/bitwarden-vault-inspection.md). |
| 1Password with `op` | Rejected: not open source. |
| SOPS with age (MPL-2.0 / BSD-3-Clause) | Not selected, but a possible later backend for anyone who wants no hosted service. Keys stay in one encrypted file that each machine decrypts with its own age key. Adding a machine means re-encrypting the file to its key. |
| `gh` | Not a store. It keeps only its own GitHub login, and GitHub repository secrets cannot be read back outside Actions. It illustrates the per-tool login pattern this design follows. |

## Boundaries
- An agent that runs commands as the user can, in principle, run the same lookup and print a key. The design keeps keys out of model context in normal use; it does not claim to defeat a misbehaving agent.
- Website logins during browser automation are out of scope. The agent uses its own browser profile with saved sessions and hands logins and two-factor prompts to the human. Bitwarden's Agent Access (`aac`) preview may be revisited when it matures.
- Infisical's Agent Vault adds keys to an agent's outgoing HTTP requests so the agent never holds them. That does not fit OAuth refresh flows or browser automation; it is a possible later step, not part of this design.
- No real keys, account identities or private configuration belong in this public repository. Tests use synthetic values.
