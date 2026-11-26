# Change files
A change file lists the edits for one presentation. `preview --changes` checks it against the open and saved deck and shows every change; `apply` sends the whole list once; `verify` compares the saved deck with it. Measurements are points from the slide's top-left corner; a standard wide slide is 960 by 540.
```json
{"version": 1, "operations": [
  {"op": "text", "slide": "256#100", "shape": "3", "find": "old phrase", "replace": "new phrase"},
  {"op": "add-slide", "name": "Results", "layout": "Title Only", "after": "256#100"},
  {"op": "add-image", "slide": "new:Results", "name": "Chart", "file": "chart.png", "altText": "Sales by month, rising.", "left": 80, "top": 120, "width": 480},
  {"op": "notes", "slide": "256#100", "text": "Say this first.\nThen this."}
]}
```
Copy slide, shape and layout IDs from `inspect`. A slide or shape added earlier in the file is `new:NAME`. The placeholders of a new slide have no IDs until it exists, so fill them in a second change file; notes and animations on a new slide also need a second file. PowerPoint on the web cannot look up a slide or shape added while it is open by its reported ID, so the tool reaches them by position and name and checks the whole slide order before each step.

| Operation | Fields |
| --- | --- |
| `text` | `slide`, `shape`, and either `text` for all of it, or `find` and `replace` for one passage that occurs once. Replacing all of it can drop mixed formatting, and is refused where it would remove a link or field. |
| `cell` | `slide`, `shape`, `row`, `column` (from 1), `text`. |
| `format` | `slide`, `shape`, then any of `font`, `size`, `bold`, `italic`, `underline`, `color`, `align` (`Left`, `Center`, `Right`, `Justify`), `bullets`, `fill`, `line` (`#RRGGBB` or `none`), `lineWeight`. With `find`, only font properties, for that passage. |
| `place` | `slide`, `shape`, then any of `left`, `top`, `width`, `height`, `rotation`, `layer` (`front` or `back`). |
| `alt-text` | `slide`, `shape`, `text`. |
| `add-text` | `slide`, `name`, `text`, `left`, `top`, `width`, `height`. |
| `add-shape` | The same, with `geometry` (`Rectangle`, `RoundRectangle`, `Ellipse`, `Triangle`, `Diamond`, `Chevron`, the four arrows, `Line`) and optional `text`. |
| `add-image` | `slide`, `name`, `file` (PNG or JPEG, at most 4 MB), `altText`, `left`, `top`, and `width`, `height` or both. One of them keeps the proportions. |
| `add-table` | `slide`, `name`, `values` as rows of text, `left`, `top`, `width`, `height`. |
| `delete-shape` | `slide`, `shape`. |
| `add-slide` | `name`, `layout`, `after` (a slide, or `start`). |
| `delete-slide` | `slide`. |
| `move-slide` | `slide`, `to` (its new position, from 1). |
| `layout` | `slide`, `layout`. |
| `notes` | `slide`, `text` for all of the speaker notes. |
| `animate` | `slide`, `sequence` of `{"shape", "effect": "appear" or "fade", "trigger": "click", "with" or "after"}`. An empty list removes animations. `replaceExisting` is needed on a slide that has any. |

A file holds 1–50 operations. Each shape takes at most one `place` and one `alt-text`. A new shape's name must be free on its slide, because that is how the saved one is found.

## Notes and animations
Office.js cannot write either, so these replace the slide with a checked copy: PowerPoint exports the slide, the tool changes only its notes or animation part, and PowerPoint inserts the copy after the original. The copy's layout, shapes, positions, text, formatting, pictures, notes and animation order are compared with what was expected. The original is deleted only if they match and nobody changed it meanwhile; otherwise the copy is deleted and the original stays. The slide keeps its position but gets a new identity.

A copied slide loses things that refer to the old one, so the preview refuses slides with comments, slides that another slide links to, and decks with custom shows. It also refuses slides with audio or video: PowerPoint on the web drops embedded media from an inserted slide and leaves a broken link. For the same reason video cannot be added this way. If a copy does not match, the report lists which fields differed, by name only. Version history is the recovery route for a wrong result.

## Images
Pictures are added as a rectangle filled with the image, because inserting a picture object is still a preview API. They look and read the same, with their alt text; cropping and Change Picture behave differently.

## What is checked
Each operation is checked in a fresh download: text, cells, positions within a point, explicit formatting, alt text, layouts, slide order, notes and animation order. Formatting PowerPoint leaves out because it is already inherited passes an "off" check. Saved files record slide numbers but not the identities PowerPoint reports, and a deleted slide's number is given to the next new one; so a plan that adds or deletes slides is never reported as unchanged. Other slides are compared before and after, and any that changed are listed as `otherSlidesChanged`; another person may have edited them. Appearance is not checked: use `render` on the slides that changed.
