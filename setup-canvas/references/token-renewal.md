# Canvas token renewal
Use only for an explicitly authorized personal-token development connection where institution rules permit it. This is not OAuth or general-user onboarding. Canvas documents [token creation and regeneration](https://developerdocs.instructure.com/services/canvas/resources/access_tokens); a documented endpoint does not prove the current account can use it. [Authentication guidance](https://developerdocs.instructure.com/services/canvas/oauth2/file.oauth) requires OAuth for applications used by others.

## Inspect and enable
From the collection root, after confirming and recording the user's identity:
```sh
uv run --project setup-canvas python setup-canvas/scripts/canvas_auth.py token-status example
uv run --project setup-canvas python setup-canvas/scripts/canvas_auth.py token-renew example --enable-auto --lifetime-days 90 --before-days 14
```
`token-status` identifies the configured credential by its visible hint and prints only that token's ID, state, creation/expiry timestamps and reported manual-regeneration flag. Hints, credential values and other tokens' metadata are omitted. Ambiguous matches refuse. A manual-regeneration flag does not establish successor-creation permission.

`token-renew` previews a successor for the confirmed user with identical scopes, its requested expiry, the old token's unchanged expiry and the optional automatic policy. The fingerprint also binds the private configuration. Present these concrete effects; never expose credentials. After approval covering this operation, repeat with `--execute --expect HASH`. Existing explicit authorization within scope counts. Changed inputs refuse before creation. Select an institution-permitted lifetime of 2–90 days; no unlimited expiry is requested. Canvas can deny creation or impose a shorter lifetime.

Execution creates a successor through `POST /api/v1/users/self/tokens`, saves its secret to a private pending file, verifies its user, state, scopes and expiry, then saves it where the current token is kept and updates that alias's expiry. A token in the env file has its assignment replaced atomically, preserving other assignments. A token held only in the [credentials store](../../setup-credentials/SKILL.md) is saved there and read back; with Infisical configured that updates every machine. When this machine shares its Canvas settings through setup-credentials' `settings`, renewal then stores the updated accounts file too, so other machines can pull the new expiry; the result's `settings_shared` says whether that happened, and a refusal there never undoes the renewal. Other accounts are preserved. The old token is not regenerated, revoked or extended; it retains its expiry. Temporary overlap is expected. Password-manager copies retain the original token and its expiry; they are not updated. The env file or the credentials store, whichever held the token, holds the current operational credential.

Renewal requires regular owner-only configuration files, a token variable used by exactly one account, and either exactly one selected token assignment in the env file or no assignment and the token in the credentials store. With Infisical configured, renewal refuses when only this machine's backup copy answers. Exported overrides, symlinks, additional hard links and changed contents refuse. Private state uses ignored `.env.canvas-renew-ALIAS.*` files in the selected configuration directory. `pending.json` can contain a replacement secret: never load it into chat. `last.json` contains outcome metadata only. POSIX advisory locking serializes renewal; native Windows renewal is unverified and refused.

## Automatic operation
Successful execution with `--enable-auto` records this private per-account policy:
```json
"token_renewal": {"enabled": true, "lifetime_days": 90, "before_days": 14}
```
Absence disables renewal. Normal `use-canvas` remote commands verify identity, then check expiry in Python. When the recorded expiry falls within the renewal window, they first read the current token's expiry from Canvas: a later date, as after another machine renewed, corrects the recorded date and skips renewal. Within the window they run the same successor procedure before continuing with the new credential. No model, background job or scheduler is involved. A course-write preview can renew credentials only under this separately authorized policy; it still changes no course content. Local checks, history queries and `token-status` never renew credentials.

An idle connection can expire; an expired or revoked credential cannot renew itself. Reconnect manually in that case. To disable renewal, set `token_renewal.enabled` to `false`; this changes neither credential nor expiry.

## Failure and recovery
Creation is sent once and never retried. A durable pending record precedes transmission. An explicit nontransient client refusal leaves configuration unchanged. Timeouts, transient responses, malformed success, verification failure and interrupted saves leave uncertainty and block further renewal. The old token is never revoked. With auto renewal enabled, unresolved pending work also stops normal remote commands.

If the pending record contains a saved replacement, resume under existing authorization:
```sh
uv run --project setup-canvas python setup-canvas/scripts/canvas_auth.py token-renew example --recover --execute
```
Recovery verifies that credential and completes the local switch without another creation. It accepts only original or already-written fingerprints of the token holder and the account file, covering interruption between saving the token and replacing the account file while refusing unrelated edits or a token that moved between the env file and the store. If no response was saved, inspect the recorded purpose in Canvas settings; an unused successor may exist until expiry. The user must reconcile that uncertainty and authorize removal of the pending marker before another attempt. Do not blindly delete it or retry creation.

Synthetic tests cover preview gating, scope preservation, stale files, due/not-due operation, refusal, lost responses and interrupted saves. Live successor creation, expiry, identity/scope checks, local persistence and subsequent normal use passed for one authorized account. Other institutions/roles, shorter server expiry clamping and a later time-triggered renewal remain unverified. OAuth refresh is a distinct workflow requiring a developer key and is not implemented here.
