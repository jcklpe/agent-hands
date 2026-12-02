---
name: use-google-groups
description: Read Google Workspace group rosters and roles, add or remove ordinary members through Cloud Identity, and inspect pending invitations and join requests in Google Groups.
---

# Use Google Groups
Use the [Google Groups authorization setup](../setup-google-services/references/account-access.md#google-groups) to select the intended Google account and its separate Groups token. Use the direct Cloud Identity HTTPS API for current membership and the signed-in Google Groups interface for pending membership.

## Read members and roles
1. Resolve the exact group address with `GET /v1/groups:lookup` and the query parameter `groupKey.id`. Fetch `GET /v1/groups/{group_id}` and match its group key and Workspace to the requested target.
2. List `GET /v1/groups/{group_id}/memberships?view=FULL&pageSize=100`. Follow each `nextPageToken` as `pageToken` until exhausted. Check for repeated membership IDs or pages and report partial results if pagination fails.
3. Count distinct membership resource names. Google can return `MEMBER` alongside `MANAGER` or `OWNER` on the same record. For mutually exclusive counts, classify by highest role: Owner, Manager, then Member. Keep rosters and credentials in the approved private context.

Use the bearer token only with `https://cloudidentity.googleapis.com`. The shared OAuth helper returns an access token on stdout, so capture it privately without echoing it, hardcoding it, or passing it as a visible command argument. A successful group lookup can coexist with a denied membership list. On 403, check the OAuth scope and the acting account's permission to view that group's roster.

## Add or remove a member
1. Verify the account, exact group, exact member address, existing membership and role. Preview the proposed change, including access granted or lost. Confirm the requested change where approval is required. For a routine add use `MEMBER`. Treat changes to managers and owners as distinct requests.
2. To add, send `POST /v1/groups/{group_id}/memberships` with `{"preferredMemberKey":{"id":"person@example.org"},"roles":[{"name":"MEMBER"}]}`. This adds a member directly. To remove, resolve the exact membership resource and send `DELETE /v1/{membership_resource_name}` after confirming it belongs to the verified group and person.
3. Wait for the returned operation to complete and check its error field. Then read the membership or list the roster again to verify the result. After an uncertain response, reconcile current state before retrying. For a disposable test, verify the test address and group ID, use an approved test account, and verify fixture deletion after cleanup.

## Pending invitations and join requests
Use the requested signed-in profile and open the group's **People → Pending members** page. Verify the account and exact group. Read the invitation and request sections on the detailed page and follow any pagination. A sidebar badge can lag the page. The public membership API lists existing memberships. Pending invitations and join requests have no documented endpoints in the public membership API.

[Cloud Identity membership reference](https://docs.cloud.google.com/identity/docs/reference/rest/v1/groups.memberships) · [Google Groups pending-member workflow](https://support.google.com/groups/answer/2465464)
