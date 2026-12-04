---
attention: live
status: selected
implementation: in-progress
decision_date: 2026-12-03
reviewed: 2026-12-03
---
# Service credentials across machines — decision tasks and coding handoff
[Decision and design](service-credentials.md). **The user selected the design on 2026-12-03:** a credential lookup layer with Infisical as the primary store and each machine's OS credential store (through `keyring`) as the backup. Implementation is in progress.

## Current state
The design is settled. The first slice of [setup-credentials](../../setup-credentials/SKILL.md) is built: lookup, `keyring` backup, read-only Infisical store, hidden prompt, `run` wrapper, settings and login, with 29 offline tests. On the user's Mac, the Keychain round-trip and the hidden dialog passed with synthetic values, the user's free Infisical account and project are configured, this machine is signed in, and a live read of an absent name returned not-found. Canvas reads tokens from the store when its `.env` and the environment lack them and renews them in place. The user's first Canvas token moved to Infisical on 2026-12-03 through the macOS dialog, and `whoami` confirmed it. Other providers still read plain files under `~/.agent-hands/<provider>/config/`.

## Open questions before coding
None.

## Coding handoff — when implementation is requested
- [x] Define the lookup contract: credentials named by the environment-variable names providers already read (such as `CANVAS_UT_TOKEN`), non-secret settings kept in local config, and structured errors for missing, denied, cancelled and unavailable cases. Provider scripts do not know which backend answered.
- [x] Implement the Infisical store around the official CLI, with a fake CLI in tests. Reads are done (2026-12-03, `secrets get --output json`, following the CLI source and checked live). Writes are done (2026-12-03, `secrets set NAME=@file` through an owner-only temporary file, read back before success), and a live write, read-back and cleanup with a synthetic value passed with the user's approval. Deleting by hand needs `--type shared`. Keys go only to the provider's own process; nothing secret appears in arguments, logs or tool results.
- [x] Implement the `keyring` backup with the four cases in [How the backup works](service-credentials.md#how-the-backup-works), tested with synthetic values on macOS first. Linux and Windows follow once a machine is available for each.
- [x] Add `sync` to copy every Infisical key into this machine's `keyring` backup. Done 2026-12-03 and run live; the user chose `keyring`, not `.env`, as the local backup.
- [x] Store Google refresh tokens in Infisical and keep access tokens local, per [Google OAuth](service-credentials.md#google-oauth). Built 2026-12-03: token files keep `refresh_token_name`, new sign-ins and rotated tokens save to Infisical, and the OAuth client is stored as `GOOGLE_OAUTH_CLIENT_JSON`. Microsoft's Graph PowerShell route already keeps its cache in the OS store and needs no change.
- [x] Build the hidden key prompt per [Hidden key prompt](service-credentials.md#hidden-key-prompt) and check on each OS that the typed value never reaches agent-visible output. Built and tested with fakes on 2026-12-03, and the macOS dialog tried by the user the same day; Windows and Linux are untried.
- [x] Add guided setup per provider: browser login where the provider supports it, otherwise a hidden prompt that writes straight to the configured backend. Done 2026-12-03: each `setup-{tool}` skill owns its key step through `prompt`, setup-credentials owns the once-per-machine store setup, and setup-agent-hands coordinates the selected tools and is safe to re-run on an existing machine.
- [x] Add a migration command that moves one provider's existing `.env` values into the configured backend after a preview, verifies a read, and only then removes the moved lines. Done 2026-12-03 as `migrate`, tested with synthetic files.
- [x] Update each provider's setup and use skills to name the lookup layer instead of `.env` files, keeping the current files working until a provider is migrated. Canvas done 2026-12-03: `.env` and environment first, then the store, and token renewal saves the successor wherever the current token is kept. Slack, Trello, Odoo, Eventbrite and Penpot wired the same day (direct lookup for Slack, re-run through `credentials.py run` for the Bash providers, Eventbrite and Penpot's backend commands). Google keeps refresh tokens there and rebuilds a missing token file from the store; Microsoft, GitHub and Workday sign-ins stay per machine. Setup skills and examples now name the store.

## Acceptance checks
| Check | Pass condition |
| --- | --- |
| No human terminal | Setup, login, key entry, cancel and recovery happen through native dialogs or the browser. |
| Backup works | With Infisical unconfigured or unreachable, providers work from `keyring` and the unreachable case is reported. A key deleted in Infisical is removed from `keyring` at the next successful lookup. |
| Secrets stay out of model context | Synthetic marker values never appear in tool results, errors, logs, command arguments or previews. |
| Same behavior from either store | A provider call gives identical results whether its key came from Infisical or `keyring`. |
| Honest failure | A missing or denied key fails before the provider call, with a clear status. Using the backup is reported, never silent, and there is no fallback to old `.env` files after a provider is migrated. |
| Open source | Every required dependency is under an OSI-approved license; anything under Infisical's `ee/` license is not used. |

## Live setup — exact scope required
- [x] 2026-12-03: with the user's approval, installed the official CLI through Homebrew, configured the user's project and signed in this Mac.
- [x] 2026-12-03: with the user's approval, wrote, read back and deleted a synthetic key in Infisical, then moved the first Canvas token: the user typed it into the dialog, a value comparison with `.env` matched, its `.env` line was removed, and `check` and `whoami` passed.
- [x] 2026-12-03: with the user's approval, moved the Trello, Odoo, Slack and Eventbrite keys with `migrate`. Each read back from Infisical, its `.env` lines were removed, and one read-only call per service passed (Trello boards, Odoo projects, Slack and Eventbrite identity). `sync` then confirmed every key is in this Mac's backup.
- [x] 2026-12-03: with the user's approval, moved all six Google refresh tokens (five accounts and the separate Groups grant) and saved the OAuth client as `GOOGLE_OAUTH_CLIENT_JSON`, keeping the local client file. Each token file now holds only its access token, expiry and `refresh_token_name`; a forced refresh from Infisical and a Google token-info check passed for all six.
- [x] 2026-12-03: with the user's approval, moved Penpot's MCP server URL and access token with `migrate`. Both read back, their `.env` lines were removed, and `check`, a backend token read and `penpot-mcp --list-tools` passed from the store. A throwaway token file also confirmed that Google rebuilds a missing token file from the stored refresh token.
- [x] 2026-12-03: with the user's approval, named this Mac `morris` and stored the shared settings for Canvas, GitHub, Google, Microsoft, Odoo, Slack, Trello and Workday with `settings push all`. Each read back, `settings status` showed all eight `current`, and a pull into an empty folder produced identical files. Transcription and the credentials settings stay local.
- [x] 2026-12-03: outage check on this Mac with `AGENT_HANDS_INFISICAL_BIN` pointed at a CLI that always fails. `check` reported every key from `keyring-backup`; one read each for Canvas, Trello, Odoo, Slack, Eventbrite and Penpot, and a Google refresh into a throwaway token file, all succeeded with the backup notice on stderr. `settings status` failed as `infisical_unavailable`, as designed. This passes the "Backup works" acceptance check for macOS.
- [ ] Before migrating another real key or logging in another machine, confirm the exact scope with the user. Design agreement is not setup authorization.

## Done
- [x] 2026-10-31: selected Bitwarden Secrets Manager Free with `bws` for runtime service credentials, with native setup and no human terminal use.
- [x] 2026-12-03: replaced that selection. `bws` and the Secrets Manager server are not open source, which the user set as a firm requirement, and the real need is setup across macOS, Linux and Windows plus easy setup for other people. Compared Bitwarden Password Manager `bw`, 1Password, SOPS with age, and Infisical; the user selected Infisical as the primary store with `keyring` as the backup, and Google refresh tokens synced through Infisical with access tokens kept on each machine. Website logins during browser automation stay with the agent's own browser profile and human handoff.
- [x] 2026-12-03: each machine reaches Infisical by the user's own `infisical login` in the browser, one account for all machines. No machine identities.
- [x] 2026-12-03: the hidden prompt saves to Infisical when it is configured, otherwise to `keyring`; adding a key on Infisical's own page also works. It began as keyring-only with keys pasted on Infisical's page, and the user asked for the dialog once Infisical writes existed. The prompt is a native dialog on macOS and Windows and a prompt in a separate window of the user's own terminal app on Linux. Agent Hands targets desktop machines, so Linux without a Secret Service is unsupported for the backup.
