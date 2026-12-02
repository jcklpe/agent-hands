---
attention: historical
status: closed
reviewed: 2026-12-02
---
# Google Groups verification
Historical record. Closed 2026-12-02. Stable slug: `google-groups-capabilities`. Current procedures live in [use-google-groups](../../use-google-groups/SKILL.md).

[Design](google-groups-capabilities.md). Slug `google-groups-capabilities`.

## Verified live
- [x] Used an existing desktop OAuth client for the Cloud Identity Groups API and saved a renewable read/write grant separately from other Google credentials.
- [x] Resolved a known Workspace group and paginated through its roster. Counted unique memberships by highest role so that elevated roles did not inflate the total.
- [x] Created an empty disposable group, added the acting user as an ordinary member, and verified the role on readback. Removed that membership, verified the empty roster, deleted the fixture, and checked that its address no longer resolved.
- [x] Read an outstanding invitation in Google Groups through a signed-in browser. The detailed Pending members page showed an entry while the sidebar showed zero.

## Coverage limits
A nonempty join-request queue and invitation or approval writes have no live acceptance evidence. Changes to manager or owner roles and other Workspace configurations remain untested. Return to these operations when a concrete organizer task requires them.
