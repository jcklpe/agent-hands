---
name: setup-penpot
description: "Set up or diagnose the Penpot capability: enable Penpot's MCP server, store its server URL and key in the shared credentials store, check it without exposing the key, register the use-penpot connector with an MCP client, and verify tool discovery. Use for first-time Penpot setup, a missing or rejected key, or a client that cannot see Penpot tools."
---

# Setup Penpot
## Scope and dependencies
Own the Penpot configuration contract and onboarding. [use-penpot](../use-penpot/SKILL.md) owns the MCP connector and design work. Runtime for this skill: Bash 3.2+, sed and ordinary Unix file utilities. Verification and the connector also need use-penpot's Python environment through uv, and the keys come from [setup-credentials](../setup-credentials/SKILL.md). No other provider, workspace skill, or global client installation is required.

## Configuration contract
`PENPOT_MCP_SERVER_URL` is copied from Penpot's **Your account → Integrations → MCP Server**. Penpot embeds the MCP key in that URL as `userToken`, so the URL itself is the credential. It lives in the shared credentials store under that name, as does the optional `PENPOT_ACCESS_TOKEN` for use-penpot's backend-API commands. A name missing from the environment and the optional `.env` is read from the store: the command re-runs once through it.

The default configuration directory is this skill's folder. Its optional `.env` (start from [.env.example](.env.example)) can still assign either value for a machine without the store; an assignment there wins over the store.

An exported `PENPOT_CONFIG_DIR` selects another configuration directory, and `PENPOT_ENV_FILE` selects an explicit env file, resolved against the configuration directory when relative. A missing explicitly selected file fails. An exported `PENPOT_MCP_SERVER_URL` takes precedence over the file. Single or double outer quotes are stripped; no variable, tilde, escape or command expansion occurs. The file accepts only `PENPOT_*` keys and cannot redirect its own location or the Python runtime.

HTTPS URLs must carry a non-empty `userToken`. Plain HTTP is accepted only for a loopback server such as a self-run local Penpot MCP server, which needs no key.

A real `.env` is ignored by this folder's [.gitignore](.gitignore); check ignores before creating one and keep it owner-only (`chmod 600`). Never print the URL or key, paste it into chat, put it in client configuration, or write it to logs, commit bodies or shell history. The user enters the value in a hidden prompt; do not ask for it.

## Onboarding
1. Check Bash and uv. Install uv with the user's package manager only within the authorized setup scope; do not install unrelated providers.
2. In Penpot, the user enables MCP under **Your account → Integrations → MCP Server** and creates an MCP key if none exists. Penpot shows the key once and allows one per user; generating a new one replaces the old. Follow [Penpot's MCP guide](https://help.penpot.app/mcp/) for current interface details.
3. The user enters the copied server URL in the hidden prompt from [setup-credentials](../setup-credentials/SKILL.md): `prompt PENPOT_MCP_SERVER_URL`. Preserve an existing `.env`; offer `migrate` to move its values into the store.
4. Run `bash scripts/check`. It verifies presence, URL form and, when a `.env` exists, its permissions, without a network request. It does not prove the key works.
5. When a service read is authorized, run `bash ../use-penpot/scripts/penpot-mcp --list-tools` from this folder. The first run builds use-penpot's pinned environment. It initializes an MCP session, prints tool names and closes the session; no design file needs to be open. Penpot's hosted server lists tools without checking the key, so this proves the connector and network path, not the key. The key is proven by the first read-only tool call against a file the user has connected.
6. Register the connector with the user's chosen MCP client using use-penpot's [client registration](../use-penpot/SKILL.md#client-registration). Registration stores only the connector's command path. Do not change client configuration without the user's agreement for that client.
7. Most clients load MCP servers when a session starts, so confirm discovery in a new session. Then the user opens a design file and chooses **MCP → Connect** in Penpot before any design work.

Report which pieces are installed, configured, discovered and verified as separate levels, without revealing the URL or key. Repeated setup must preserve existing configuration.

## Offline design-token export
The [use-penpot export guide](../use-penpot/references/token-export.md) documents a separate archive-to-JSON command. It needs Python 3.9+ on macOS or Linux, a local `.penpot` export and a project-owned manifest; it does not require MCP setup, an account key, uv or provider configuration. Do not create credentials merely to export from an archive.

## Operation boundary
Setup owns initial connection, account/key establishment and repair. [use-penpot](../use-penpot/SKILL.md) owns normal file operations and their permission/verification checks. Arbitrary `execute_code` can write immediately; there is no generic dry-run or `--execute` flag. Credential access does not authorize a design change.

## Diagnose narrowly
`bash scripts/check` explains missing, malformed or overly permissive configuration. If tool calls keep reporting no connected session while the user's file shows MCP connected, suspect the key: the user regenerates it in Penpot's Integrations page and stores the new URL with `prompt PENPOT_MCP_SERVER_URL`. How Penpot reports an invalid key has not been verified. When the client shows no Penpot tools, check its registration and start a new session before changing configuration. When tools appear but calls report no connected session, the Penpot tab is disconnected or asleep; see use-penpot.

Do not broaden account access, change Penpot sharing or team permissions, or route around a denied key through browser automation.

## Optional global discovery
Ask whether this selected capability should be available globally and which supported local clients (Codex, Claude Code, or both) should receive it. Preserve an already stated choice; do not re-ask for granted installation scope. Read the [shared link procedure](../setup-agent-hands/references/global-skill-links.md), inspect existing destinations, and use this owner's entrypoint from the checkout root:
```sh
python3 setup-penpot/scripts/link-skills.py --client codex
```
This previews only; add `--execute` for the authorized selection. The optional linker requires Python 3.9+ without external packages and keeps provider runtimes separate. Correct links are unchanged; conflicting user files/links are preserved. An explicit previous checkout permits recoverable repair as described in the shared procedure. Verify filesystem targets and fresh client discovery separately; links do not grant account access or operation permission.
