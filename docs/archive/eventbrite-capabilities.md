---
attention: historical
status: closed
reviewed: 2026-12-01
---
# Eventbrite capabilities
Historical record. Closed 2026-12-01. Stable slug: `eventbrite-capabilities`. Current procedures live in [setup-eventbrite](../../setup-eventbrite/SKILL.md) and [use-eventbrite](../../use-eventbrite/SKILL.md).
Build toward running an organizer’s day-to-day Eventbrite work from Agent Hands. Use Eventbrite directly with credentials held locally. Prefer reusable libraries where they help without adding a hosted credential intermediary.

## Event operations
Cover finding events by organization and status, creating a draft or copying a previous event, updating dates and times with their timezone, venue, capacity, listing text and ticket classes, then publishing and verifying the saved listing. Support changes to live events, unpublishing, cancellation and deletion within Eventbrite’s documented lifecycle rules. Include read-only orders and attendee counts so an organizer can see what a proposed change affects.

A first end-to-end check should copy or create a draft, edit its date, description and tickets, and read it back by ID. Show settings inherited by a copy, including refund policy, payout and tax settings. Later lifecycle checks should distinguish a single occurrence from its series and pending orders from completed ones. Deleting a series parent deletes its occurrences. After an interrupted creation or publication, reconcile the event state before retrying. [Eventbrite API reference](https://www.eventbrite.com/platform/new/api)

## Team access
Identify the account and organization and list current members and roles. The desired workflow also covers role permissions, pending invitations, duplicate detection, inviting a recipient to the intended role and event scope, and distinguishing an invitation from accepted membership. Eventbrite documents team invitations in its organizer UI. Public API coverage for pending invitations, invitation writes, role assignment changes and a distinct join-request approval queue remains unverified. Evaluate supported access for each operation. Eventbrite’s site terms restrict automated website data extraction. [Team management](https://www.eventbrite.com/help/da/articles/509534/how-to-manage-roles-and-permissions/) · [Terms of Service, §13](https://support.eventbrite.com/hc/en-us/articles/34852909920018-Eventbrite-Terms-of-Service)

Use previews for proposed changes and identify their target, audience and effects. Verify the result against Eventbrite after execution. Check API support, permissions and behavior on a suitable authorized event before claiming an operation works live.

## First delivery
The selected first delivery is a local direct-API tool for creating or copying an unpublished draft, editing its details and ticket classes, and independently reading back each change. The remaining organizer operations above are later scope. [Progress and acceptance](eventbrite-capabilities.todo.md).
