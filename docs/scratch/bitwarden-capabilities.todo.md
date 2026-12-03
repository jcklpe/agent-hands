---
attention: live
status: selected
implementation: not-started
decision_date: 2026-12-03
reviewed: 2026-12-03
---
# Service credentials across machines — decision tasks and coding handoff
[Decision and design](bitwarden-capabilities.md). **The user selected the design on 2026-12-03:** a credential lookup layer with each machine's OS credential store (through `keyring`) as the default and Infisical as the optional sync backend. Implementation has not started.

## Current state
The design is settled. Before coding, the open questions below need answers. Provider credentials still live in plain files under `~/.agent-hands/<provider>/config/`. No Infisical account, project or machine login exists yet for this work, and none should be created without the user's scoped go-ahead.

## Open questions before coding
- [ ] OAuth token files (Google today) are rewritten whenever a token refreshes. Decide whether refresh tokens sync through Infisical, which needs atomic write-back and handling for two machines refreshing at once, or whether only the OAuth client secret syncs and each machine signs in once.
- [ ] Choose the fallback for a Linux machine with no Secret Service running: an encrypted file, Infisical only, or a clear refusal.
- [ ] Decide how a machine reaches Infisical: a user login through `infisical login` in the browser, or a machine identity per computer. Machine identities count against the 5-identity Free limit and need their own bootstrap secret stored in `keyring`.
- [ ] Decide which native prompt each OS uses for hidden key entry, and confirm that each one keeps the typed value out of agent-visible output.

## Coding handoff — when implementation is requested
- [ ] Define the lookup contract: credentials named by provider and field, non-secret settings kept in local config, and structured errors for missing, denied, cancelled and unavailable cases. Provider scripts do not know which backend answered.
- [ ] Implement the `keyring` backend and test it with synthetic values on macOS first. Linux and Windows follow once a machine is available for each.
- [ ] Implement the Infisical backend around the official CLI, with a fake CLI in tests. Keys go only to the provider's own process; nothing secret appears in arguments, logs or tool results.
- [ ] Add guided setup per provider: browser login where the provider supports it, otherwise a hidden prompt that writes straight to the configured backend. Setup opens the provider's key page when it knows it.
- [ ] Add a migration command that moves one provider's existing `.env` values into the configured backend after a preview, verifies a read, and only then offers to remove the old file. One provider at a time, starting with a synthetic one.
- [ ] Update each provider's setup and use skills to name the lookup layer instead of `.env` files, keeping the current files working until a provider is migrated.

## Acceptance checks
| Check | Pass condition |
| --- | --- |
| No human terminal | Setup, login, key entry, cancel and recovery happen through native dialogs or the browser. |
| No account required | With no Infisical configuration, every provider works from the `keyring` backend alone. |
| Secrets stay out of model context | Synthetic marker values never appear in tool results, errors, logs, command arguments or previews. |
| Same behavior on every backend | A provider call gives identical results whether its key came from `keyring` or Infisical. |
| Honest failure | A missing or denied key fails before the provider call, with a clear status and no silent fallback to an old file. |
| Open source | Every required dependency is under an OSI-approved license; anything under Infisical's `ee/` license is not used. |

## Live setup — exact scope required
- [ ] Before creating an Infisical account or project, logging in a machine or migrating a real key, confirm the exact scope with the user. Design agreement is not setup authorization.

## Done
- [x] 2026-10-31: selected Bitwarden Secrets Manager Free with `bws` for runtime service credentials, with native setup and no human terminal use.
- [x] 2026-12-03: replaced that selection. `bws` and the Secrets Manager server are not open source, which the user set as a firm requirement, and the real need is setup across macOS, Linux and Windows plus easy setup for other people. Compared Bitwarden Password Manager `bw`, 1Password, SOPS with age, and Infisical; the user selected `keyring` by default with Infisical for sync. Website logins during browser automation stay with the agent's own browser profile and human handoff.
