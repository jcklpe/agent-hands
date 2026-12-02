---
attention: historical
status: closed
reviewed: 2026-12-02
---
# Google Groups capabilities
Historical record. Closed 2026-12-02. Stable slug: `google-groups-capabilities`. Current procedures live in [use-google-groups](../../use-google-groups/SKILL.md).

Use the Cloud Identity Groups API for current memberships and roles. Use the Google Groups organizer interface for pending invitations and join requests, which have no documented Cloud Identity membership endpoints. The [Google Groups skill](../../use-google-groups/SKILL.md) owns the current procedure. [Verification and remaining questions](google-groups-capabilities.todo.md).

An OAuth grant and the acting account’s Workspace privileges are separate. An existing desktop client worked with a Workspace account assigned Groups Editor. Before that account had roster access, read-only OAuth could resolve the group and read metadata, but listing members returned 403.

Verify the Workspace, group, recipient, and role before writes. Distinguish a direct membership from a pending invitation. Keep other memberships and their roles outside an ordinary add or remove operation.
