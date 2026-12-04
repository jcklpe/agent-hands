---
name: setup-odoo
description: "Install selected Odoo capabilities, establish or repair account access, choose existing profiles, and diagnose configuration or authentication. Owns the shared provider runtime used by the selected use skills."
---

# Setup Odoo
Read [account access and provider support](references/account-access.md) for the configuration contract. Ordinary Odoo use does not require repeating onboarding.

1. Check Bash, jq, and curl. Use the user's operating-system package manager for missing tools within the authorized setup scope; do not install unrelated providers. The launcher itself needs no Python; reading the key from the shared credentials store uses [setup-credentials](../setup-credentials/SKILL.md)'s uv environment, which [setup-agent-hands](../setup-agent-hands/SKILL.md) prepares once per machine. The current launcher requires a Unix-like Bash environment. On Windows, select an existing WSL/Bash environment deliberately; native Windows is not yet a supported route.
2. Confirm the intended Odoo instance supports JSON-2 and the account has the needed API access. Follow the [official Odoo API/key instructions](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html). Do not infer external API entitlement from a working browser session, broaden access automatically, or request secrets in chat.
3. In the selected private configuration directory from the account-access reference, preserve existing files and require ignores if an explicit override is inside a checkout. Copy `.env.example` and `odoo-accounts.example.json` only when their real destinations do not exist. Apply owner-only file permissions. Put account routing in the JSON file and preserve existing profiles. The user enters the API key in the hidden prompt from [setup-credentials](../setup-credentials/SKILL.md): `prompt NAME` with the account's `api_key_env` name, then `check NAME`. Never ask for the key in chat, a command argument or a file.
4. From this setup folder, run `bash scripts/authorize check ALIAS`. State that this verifies configuration, not service access.
5. When a service read is authorized, use `bash ../use-odoo-projects/scripts/odoo projects list ALIAS --json` from this setup folder. Stop after one relevant bounded result or a concrete access error. Do not perform a test write, rotate keys, or change permissions as an onboarding side effect.

Report which dependencies/configuration are ready, which reads succeeded, and any remaining platform or entitlement gap without revealing credential values. Repeated setup must preserve existing files and unrelated accounts.

## Account access and shared runtime
Read [account access and provider support](references/account-access.md) for configuration, account selection, initial authorization, reconnection and diagnosis. This setup skill owns the provider scripts, examples and tests that the selected use skills load. Automatic refresh, where supported, stays in that runtime; normal operations do not require rerunning setup or granting broader access. Keep credential establishment separate from permission for each service action, and preserve existing user approval within its stated scope.

## Optional global discovery
Ask whether this selected capability should be available globally and which supported local clients (Codex, Claude Code, or both) should receive it. Preserve an already stated choice; do not re-ask for granted installation scope. Read the [shared link procedure](../setup-agent-hands/references/global-skill-links.md), inspect existing destinations, and use this owner's entrypoint from the checkout root:
```sh
python3 setup-odoo/scripts/link-skills.py --client codex
```
This previews only; add `--execute` for the authorized selection. The optional linker requires Python 3.9+ without external packages and keeps provider runtimes separate. Correct links are unchanged; conflicting user files/links are preserved. An explicit previous checkout permits recoverable repair as described in the shared procedure. Verify filesystem targets and fresh client discovery separately; links do not grant account access or operation permission.

## Private settings storage
Defaults use `~/.agent-hands/odoo/config/`, with real settings untracked and synthetic examples beside this skill. Follow [private settings selection and explicit migration](../setup-agent-hands/references/private-settings.md) before moving a working installation. Existing overrides and sign-ins are preserved; unresolved records must not be expired. Storage selection requires Python 3.9+ and the collection’s dependency-free shared helper, independently of the service transport runtime.
