---
attention: historical
status: closed
reviewed: 2026-11-26
---
# PowerPoint editing beyond text tasks
Historical record. Closed 2026-11-26 under D17. Stable slug: `powerpoint-cli-expansion`. Current operation belongs to [use-powerpoint-presentations](../../use-powerpoint-presentations/SKILL.md) and its [change file reference](../../use-powerpoint-presentations/references/changes.md). Task states and instructions below are as they stood at closure. No successor spike is open; layout changes remain untested on a deck PowerPoint created.

[Scope and choices](powerpoint-cli-expansion.md). Opened 2026-11-25. Slug: `powerpoint-cli-expansion`.

## To Do

## Done
- [x] Live: with the presentation open in a second editor, see that changes appear there and that an edit to another slide survives.
  - 2026-11-26: with the user's own editor open, a find-and-replace on slide 2's note box saved, passed its check in the download and appeared in their editor without a reload. The user then typed a new paragraph on slide 3. The next read showed both edits with the saved file matching the open deck, and verifying the plan again still passed while naming slide 3 as changed outside it.
- [x] Live: inspect and render a disposable presentation. Needs the user to choose or approve one.
  - 2026-11-25: the approved earlier test deck no longer existed. With the user's approval, a hand-built synthetic deck was uploaded to the top of their OneDrive and prepared. The first read failed until layouts were read in their own batch.
- [x] Live: apply direct changes of every kind to it and check the download.
  - 2026-11-25: all operations except `layout` saved and verified, and renders looked right. Added slides and shapes cannot be looked up by reported ID in the open page; fixed by separate sessions per operation, positions for new slides and names for new shapes. Stray test slides from the failed attempts were deleted by later plans. `layout` failed on this deck's master, which lacks a creation ID, and remains untested.
- [x] Live: set notes and animations. Find whether PowerPoint on the web keeps the notes, animations, layout and pictures of an inserted copy, and which insert formatting keeps the layout.
  - 2026-11-25: `UseDestinationTheme` kept the layout and added no layouts; notes and the two-step animation verified in the download, and the render matched the original.
- [x] Decide on embedded video after the copy check: build it if inserted copies keep media, otherwise record it as not possible.
  - 2026-11-25: built and tried. PowerPoint on the web dropped the video file from the inserted copy and left a broken external link, and the check kept the original each of four times. Recorded as not possible; the operation was removed, and copies of slides with media are refused.
- [x] Report why a copy was rejected, by field name only, and include Office's error location in refusals. Added while diagnosing the live failures.
- [x] Fix the reused-slide-number check. A plan that deleted a slide and added one reported "original content observed" because both had number 259.
- [x] Recheck current Office.js and native APIs before choosing an approach. The released web API covers everything asked except notes, animation and video; native macOS automation was not needed.
- [x] Build `inspect`, `render` and change files with previews, stale-state refusal, single dispatch and saved checks.
- [x] Build notes and animations through a checked slide copy.
- [x] Test offline: 23 PowerPoint tests pass, nine of them new, running the real add-in against a simulated host. The saved-deck reader read 20 local presentations with 244 slides. The copy editor set notes and an animation in memory on 106 slides from 17 real presentations and left every other checked part equal. No presentation was changed.
- [x] Keep the tool in the background. Everything runs in the owned headless profile; rendering and copies need no focus or playback.
