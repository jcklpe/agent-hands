---
attention: historical
status: closed
reviewed: 2026-12-01
---
# Eventbrite draft workflow
Historical record. Closed 2026-12-01. Stable slug: `eventbrite-capabilities`. Current procedures live in [setup-eventbrite](../../setup-eventbrite/SKILL.md) and [use-eventbrite](../../use-eventbrite/SKILL.md).
[Scope and design](eventbrite-capabilities.md). Slug: `eventbrite-capabilities`.

## Implementation and verification
- [x] Implement private .env lookup, direct HTTPS, account identity and paginated organization discovery.
- [x] Preview, create and copy drafts through the direct API.
- [x] Edit draft details and ticket classes, guard targets and verify persisted fields by fresh reads.
- [x] Exercise normal entrypoints offline, including failures and retry handling.
- [x] Verify against an authorized Eventbrite organization and record what remains untested.

## Current evidence
The [setup skill](../../setup-eventbrite/SKILL.md) and [draft commands](../../use-eventbrite/SKILL.md) passed 19 offline checks before team discovery. Paid ticket creation was exercised offline. Authenticated tests on November 30, 2026 confirmed the acting account and organization. A standalone draft with 10 free tickets was copied, then the copy’s title, time, summary, description and ticket quantity were changed. Fresh reads confirmed both drafts remained unpublished and the original retained its settings. Financial inheritance was unverified because the provider omitted those fields.

The original description receipt reconciled read-only after accounting for a provider version increment. A JPEG uploaded for each placement appeared above the title as the cover and below the description in the expanded desktop Overview. Both media URLs served JPEGs. The organizer preview initially hides the inline photo behind **Read more**.

A separately authorized live ticket update increased a sold-out public class by 10. A fresh read confirmed availability and the corresponding increase in the automatic event capacity. The reusable edit-ticket command remains draft-only.

## Team discovery
Verified paginated member and role reads against the authorized organization. Members use `user_id` and expose a role summary. Role definitions expose permissions and scope flags. The organizer’s Users tab displayed an additional **Invitation sent** row absent from the member count. The [browser fallback](../../use-eventbrite/SKILL.md#browser-fallback-for-pending-team-invitations) passed a live read-only test in the organizer’s signed-in Chrome profile. The organization heading matched the intended target, and the complete unfiltered Users list showed the pending recipient and role together. Invitation writes and a public invitation-list endpoint remain unverified. Keep roster and invitation details out of Git.

## Deferred at closure
Live checks did not cover publishing, unpublishing, cancellation, deletion, recurring events, paid ticket changes, or editing text in a description that already contains photos. Financial inheritance remains unverified. The team workflow verified reads only. Sending, resending or revoking invitations, assigning roles and approving join requests remain untested. Revisit these when an actual organizer task calls for them.

## Security and privacy review
Draft previews retain only comparison hashes for available inherited financial settings. The HTTPS client uses certificate and hostname verification and ignores environment-based TLS key logging. Regression checks cover those behaviors and refusal of Git checkout, symlinked and nonprivate receipt storage. Ordinary event fields and IDs remain visible in command output and owner-only local receipts. Local provider credentials now follow the .env convention; the receipt store and private permissions currently require POSIX.

## Post-closure live API checks
Disposable fixtures verified publishing and unpublishing an unlisted, invite-only free event, canceling a separate free event, and deleting all fixtures. A weekly series produced two draft occurrences at the expected times. Deleting the series parent removed both occurrences. A structured-content edit changed the text while preserving the inline photo and its position.

Paid-ticket creation and a price change passed on an unpublished draft. Eventbrite rejected publishing the paid fixture because it required tax settings, so changing the price on a published event remains unverified. The copy succeeded, but neither event response exposed the financial settings needed for an inheritance comparison. Team-access changes were outside this follow-up. Eventbrite confirmed cleanup of every disposable event and its occurrences.
