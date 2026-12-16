---
attention: live
---
# Psono inventory and move previews tasks
See [scope and architecture](psono-inventory.md) and the [use skill](../../use-psono/SKILL.md).

## Done
- Implemented read-only session login and reads for one pinned share, with a separate Unix socket broker and agent-facing CLI.
- Verified the CLI, socket behavior, encrypted mock flow, and output boundary with synthetic tests on macOS.
- Verified a live read-only sign-in and projected inventory on an empty hosted dummy share. Both the server identity check and key permission checks passed. Repeated the live read under the separate, unprivileged macOS runner and saved the pin in its private configuration. The folder was empty.
- Verified a live same-share move preview through the agent-facing CLI and macOS runner socket. A fresh inventory confirmed that the dummy entry remained in its original folder.
- Implemented the dummy-share apply command. Synthetic checks cover the encrypted update, revision and token guards, and independent readback.
- Switched the normal broker startup to the logged-in account using Agent Hands Infisical and keyring lookup. A live check confirmed write-capable API authentication and a user-owned socket without sudo. Effective share access was Read only, so the guarded apply stopped before writing.
- With explicitly granted dummy-share Write access, applied one live move under the logged-in macOS account without sudo. Verified the service readback, checked that a fresh inventory showed the same entry exactly once in the destination, and confirmed that the consumed token was refused.

## Ready for Human QA
- Confirm approved aliases with a populated synthetic share. Independently verify credential isolation if the Infisical reader changes. The macOS runner uses the existing Infisical login for this one-shot read, so that login can still retrieve the pilot key.

## To Do
- Continue to use the read-only mode for real-folder inventory. Any real-share write workflow is separate from this test.
