---
attention: live
status: implemented
reviewed: 2026-11-25
---
# PowerPoint editing beyond text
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
- **Refuse what a copy would lose.** Slides with comments, slides that others link to, decks with custom shows, and animation edits on slides with audio or video.
- **Use released calls only.** Pictures are rectangles filled with the image until picture insertion is released.

## Limits
Nothing beyond text replacement has run in a live presentation yet. A local or synchronized PPTX file is not a target: writing its bytes does not update an open editor, and only the cloud route is built. Charts, SmartArt, shapes inside groups, masters, themes, comments, transitions and other animation effects are outside this work. Embedded video needs the slide copy to keep media, so it waits for the live check. Changes to the same slide by someone else at the moment of sending can still race.
