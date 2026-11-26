---
attention: historical
status: closed
reviewed: 2026-11-26
---
# PowerPoint editing beyond text
Historical record. Closed 2026-11-26 under D17. Stable slug: `powerpoint-cli-expansion`. Current operation belongs to [use-powerpoint-presentations](../../use-powerpoint-presentations/SKILL.md) and its [change file reference](../../use-powerpoint-presentations/references/changes.md). Task states and instructions below are as they stood at closure. No successor spike is open; layout changes remain untested on a deck PowerPoint created.

[Tasks](powerpoint-cli-expansion.todo.md). Slug: `powerpoint-cli-expansion`. Captured 2026-11-18 when the editing at hand moved to another platform, and promoted on 2026-11-25 when the user asked to build it if it was possible. It follows [PowerPoint live editing](../archive/powerpoint-live-editing.md), which delivered single text replacements.

## Requested scope
Extend the CLI so an agent and a human can work on the same open presentation, including speaker notes, graphics and images, formatting and layout, slide order, and animation or embedded video. Changes should appear in the human's open editor without replacing the whole file or losing concurrent edits, review comments, or existing media.

## What PowerPoint allows
Checked against Microsoft's API reference on 2026-11-25. PowerPointApi 1.10, supported in PowerPoint on the web, covers text, formatting, position, rotation, alt text, shapes, tables, layouts, slide creation, deletion and order, picture fills, and rendering a slide. Inserting a picture object is still a preview call. There is no call for speaker notes, animations, transitions, video or comments.

A slide can be exported as its own presentation and inserted again. That is the only route found for notes and animations, and it replaces the slide rather than editing it.

## What is built
- `inspect` and `render` read the open deck: layouts, shapes, positions, alt text, tables, notes and a picture of a slide.
- `preview --changes` takes a reviewed list of operations. [Change files](../../use-powerpoint-presentations/references/changes.md) documents them.
- `notes` and `animate` use a checked slide copy.

## Choices
- **One list, one dispatch.** A whole change file is bound to one hash and sent once, so a person approves everything together. The first failure stops it and is reported with its number.
- **Bind to the exact state.** A plan stores each targeted slide's shapes, text and positions and the slide order. Any difference before sending refuses the plan.
- **Check the saved file, not the session.** Every operation has its own check in a fresh download, and slides outside the plan are compared before and after.
- **Delete the original slide only after its copy matches.** The copy is exported and compared first, including notes, animations, pictures and layout, and the original must be unchanged. Otherwise the copy is removed.
- **Refuse what a copy would lose.** Slides with comments, slides that others link to, decks with custom shows, and slides with audio or video.
- **Use released calls only.** Pictures are rectangles filled with the image until picture insertion is released.

## Live findings
Tested on 2026-11-25 on a hand-built synthetic presentation uploaded for the purpose, in PowerPoint on the web on macOS.
- Every direct operation saved and passed its own check, except `layout`. Changing a layout failed because PowerPoint could not look up that deck's slide master, which has no creation ID; masters PowerPoint creates have one. Layout changes are therefore untested.
- PowerPoint on the web cannot reach a slide or shape added while the page is open through the ID it reports, and refuses to read layouts and slide shapes in one batch. The tool runs each operation in its own session, reaches new slides by position and new shapes by name, and reads layouts separately.
- The saved file has slide numbers but not the creation part of slide identities, and a deleted slide's number goes to the next new slide. Verification allows that, and plans that add or delete slides are never reported as unchanged.
- Notes and animations through a checked copy worked: the copy kept its layout, shapes, formatting, picture and position, and the deck kept its four layouts.
- Embedded video is not possible this way. An inserted copy came back with the video file dropped and its link turned into a broken external path. The check caught it four times and kept the original each time. The video operation was removed, and copies of slides that hold media are refused.
- With the presentation open in the user's own editor on 2026-11-26, an applied change appeared there without a reload, and the user's later edit to another slide was kept. Verifying the plan afterwards named that slide as changed outside the plan.

## Limits
A local or synchronized PPTX file is not a target: writing its bytes does not update an open editor, and only the cloud route is built. Charts, SmartArt, shapes inside groups, masters, themes, comments, transitions, video and other animation effects are outside this work. Changes to the same slide by someone else at the moment of sending can still race.
