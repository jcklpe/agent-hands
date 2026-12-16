---
attention: live
---
# Psono inventory and move previews
Build a portable Agent Hands capability for arranging entries in a Psono pilot folder without putting vault contents or keys into the agent's context. Psono session API access uses client-side decryption and grants access to the connected account's datastore. Use a dedicated Psono account. The current-user broker retrieves its key via the standard Agent Hands Infisical and keyring lookup. Decrypted structures stay inside the broker and only projected metadata reaches the CLI. A separate OS account is an optional stronger credential boundary. The [vendor protocol](https://doc.psono.com/api/protocol.html) and [datastore structure](https://doc.psono.com/admin/development/datastore-structure.html) explain why the raw folder tree needs filtering.

The agent gets a projected inventory over a Unix socket and can preview an entry move within the pinned share. The default broker is read-only. An opt-in test mode applies an explicitly approved entry move with a revision check, a single encrypted share update, and readback. Psono validates the revision separately from the save, so dummy writes require an exclusive editing window. Nested shares are outside the pilot because crossing a share boundary can change who has access. The first live check uses synthetic entries, a dedicated read-only key, and owner-approved labels. A live dummy apply and token replay rejection passed under the logged-in macOS account. Stale-preview rejection is covered by synthetic tests. Moves in real credential shares are outside this pilot.

[Use and owner setup](../../use-psono/SKILL.md) · [Tasks and validation](psono-inventory.todo.md)
