---
name: setup-psono
description: "Set up the trusted Psono broker, its read-only pilot share, and dedicated local socket."
---

# Setup Psono
1. Use a dedicated Psono reader that has access to one synthetic share. Accept the share into the root of that account's password datastore. Use a session-capable key with Read enabled and leave Secret Restriction, insecure access, and elevated options off. Inventory accepts a key with Write enabled. The default broker only sends reads regardless of whether the key can write.
2. Store `PSONO_KEY` through [Agent Hands credentials](../setup-credentials/SKILL.md). The value is JSON with `id`, `private_key`, and `secret_key`. The broker resolves that one name through Infisical with the portable `keyring` backup. Keep key material out of chat, shell arguments, and the checkout.
3. Set up `~/.agent-hands/psono/config/psono.json` with `username` and `server_verify_key` from the trusted Psono account's API key display. The broker connects to `https://www.psono.pw/server` and checks against that verification key. Run the broker with `--discover` from your own terminal to find the exact `datastore_id` and `share_id` to add to the config. Optionally add `approved_labels` as a map of exact vault titles to the labels the agent may see. An empty map hides all titles.
4. Set `pilot_socket` to an absolute path in a private, user-owned directory, such as a short directory created with `mktemp -d /tmp/ah-psono.XXXXXXXX`. Start the broker as your logged-in user.

```sh
uv run --project use-psono --locked python use-psono/scripts/psono_broker.py --socket "$pilot_socket"
```

The standard route uses no macOS administrator privileges. The broker keeps keys and raw vault data out of its responses and logs. An agent that can execute arbitrary commands as the same user may also have access to that user's credential stores. For a stronger boundary, the broker can run under a separate account with an independent credential store and socket access limited to the intended client group.

For owner-controlled launches, `--key-stdin` accepts one credential through a private pipe and bypasses credential lookup. The optional `--config` flag selects an alternate private JSON file. Discovery prints folder names and IDs only in an interactive terminal. Ctrl-C stops the broker and removes its socket.

Use the socket with [Psono](../use-psono/SKILL.md) to verify inventory and perform supported operations.
