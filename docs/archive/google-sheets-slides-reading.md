---
attention: historical
status: closed
reviewed: 2026-11-25
---
# Google Sheets and Slides reading
Historical record. Closed 2026-11-25 under D15. Stable slug: `google-sheets-slides-reading`. Current operation belongs to [use-google-sheets](../../use-google-sheets/SKILL.md) and [use-google-slides](../../use-google-slides/SKILL.md). Task states and instructions below are as they stood at closure. No successor spike is open; a new one opens if a formula, chart, table or title placeholder reads wrongly.

[Tasks](google-sheets-slides-reading.todo.md). Slug: `google-sheets-slides-reading`. Promoted on 2026-11-25 from two captured notes when the user asked to tackle both: richer Sheets extraction, because the reader returned values without formulas, styles, charts or workbook metadata, and richer Slides reading, because Drive offered only metadata and PDF export.

## What is built
- [Use Google Sheets](../../use-google-sheets/SKILL.md) gains `inspect` for structure and `cells` for formulas, formats, notes and other cell detail. `read` is unchanged.
- [Use Google Slides](../../use-google-slides/SKILL.md) is a new read-only capability with `outline` and `read`.
- The Google provider gains the Slides read scope, for accounts without a Drive grant, and a shared file download that keeps the token out of process arguments, bounds the response and names only Google's status and reason when refused.

## Choices
- **Ask for named fields only.** Requests leave out protected-range editors and, for structure, all cell data. Slides returns temporary image addresses inside its elements; they reach only the private temporary file and are never shown.
- **Report position, not intent.** Slides has no declared reading order, so elements follow their place on the slide and the output says so. An untitled slide shows its first text without calling it a title.
- **Bound the output, and say so.** Cell listings stop at a limit and state how many remain.
- **Name what is not read.** Animations, comments, drawn appearance and applied conditional colors are stated as limits rather than guessed.

Writing to Sheets or Slides, comments, revision history, thumbnails and chart images are outside this work.
