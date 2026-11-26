---
attention: live
status: active
---
# Eventbrite draft workflow
[Scope and design](eventbrite-capabilities.md). Slug: `eventbrite-capabilities`.

## Implementation and verification
- [x] Implement private .env lookup, direct HTTPS, account identity and paginated organization discovery. Live identity and access remain to check.
- [x] Preview, create and copy drafts through the direct API.
- [x] Edit draft details and ticket classes, guard targets and verify persisted fields by fresh reads.
- [x] Exercise normal entrypoints offline, including failures and retry handling.
- [ ] Verify against an authorized Eventbrite organization and record what remains untested.

## Current evidence
The [setup skill](../../setup-eventbrite/SKILL.md) and [draft commands](../../use-eventbrite/SKILL.md) are in the checkout. On macOS with Python 3.9, `python3 -m unittest discover -s use-eventbrite/tests -v` passed 16 offline checks. The full workflow exercised production command parsing, HTTPS request construction and SQLite receipts with a synthetic provider transport. It created a draft, added free and paid tickets, copied it, edited the copy and its tickets and description, and checked the independent reads. Other checks cover stale previews, account and organization changes, repeated or concurrent apply, altered ticket classes, lost responses, failed readback and unsupported rich descriptions. Global client linking was previewed. A direct unauthenticated GET to Eventbrite’s identity endpoint returned HTTP 401. Authenticated behavior, including provider normalization, copy inheritance and real draft state, awaits the live check.

## Morning decisions and live acceptance
- The organizer has selected the live test organization privately. Connect its own Eventbrite private token through a private .env file using the setup skill and provide only the local alias and organization ID. The default profile was unavailable during development.
- Suggested live fixture: one clearly named unpublished test event with a future date, timezone and free ticket. Copy that test event, change the copy’s time, summary, description and ticket quantity, and read both objects back to verify the source stayed intact. The organizer approved this two-draft scope.
- Report IDs and independently verified fields. Keep the test drafts for organizer review. Any later cleanup should identify the exact items.
- Publication, cancellation, deletion, recurring events and team access remain in the broader organizer scope.

## Security and privacy review
Draft previews retain only comparison hashes for available inherited financial settings. The HTTPS client uses certificate and hostname verification and ignores environment-based TLS key logging. Regression checks cover those behaviors and refusal of Git checkout, symlinked and nonprivate receipt storage. Ordinary event fields and IDs remain visible in command output and owner-only local receipts. Local provider credentials now follow the .env convention; the receipt store and private permissions currently require POSIX.

Organizer follow-up: evaluate cover/banner images and inline photos. Draft creation and ordinary text modules are implemented; uploading or attaching images remains open.
