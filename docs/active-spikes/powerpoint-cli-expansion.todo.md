---
attention: live
reviewed: 2026-11-25
---
# PowerPoint editing beyond text tasks
[Scope and choices](powerpoint-cli-expansion.md). Opened 2026-11-25. Slug: `powerpoint-cli-expansion`.

## To Do
- [ ] Live: inspect and render a disposable presentation. Needs the user to choose or approve one.
- [ ] Live: apply direct changes of every kind to it and check the download.
- [ ] Live: set notes and animations. Find whether PowerPoint on the web keeps the notes, animations, layout and pictures of an inserted copy, and which insert formatting keeps the layout.
- [ ] Live: with the presentation open in a second editor, see that changes appear there and that an edit to another slide survives.
- [ ] Decide on embedded video after the copy check: build it if inserted copies keep media, otherwise record it as not possible.

## Done
- [x] Recheck current Office.js and native APIs before choosing an approach. The released web API covers everything asked except notes, animation and video; native macOS automation was not needed.
- [x] Build `inspect`, `render` and change files with previews, stale-state refusal, single dispatch and saved checks.
- [x] Build notes and animations through a checked slide copy.
- [x] Test offline: 23 PowerPoint tests pass, nine of them new, running the real add-in against a simulated host. The saved-deck reader read 20 local presentations with 244 slides. The copy editor set notes and an animation in memory on 106 slides from 17 real presentations and left every other checked part equal. No presentation was changed.
- [x] Keep the tool in the background. Everything runs in the owned headless profile; rendering and copies need no focus or playback.
