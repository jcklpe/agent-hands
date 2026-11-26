---
attention: historical
status: closed
reviewed: 2026-11-25
---
# Google Sheets and Slides reading tasks
Historical record. Closed 2026-11-25 under D15. Stable slug: `google-sheets-slides-reading`. Current operation belongs to [use-google-sheets](../../use-google-sheets/SKILL.md) and [use-google-slides](../../use-google-slides/SKILL.md). Task states and instructions below are as they stood at closure. No successor spike is open; a new one opens if a formula, chart, table or title placeholder reads wrongly.

[Scope and choices](google-sheets-slides-reading.md). Opened 2026-11-25. Slug: `google-sheets-slides-reading`.

## Done
- [x] Read a live spreadsheet that has formulas and a chart, chosen by the user, and compare the result with what they see.
  - 2026-11-25: dropped. The user chose to close without it; a new spike opens if one reads wrongly.
- [x] Read a live presentation that has a table and title placeholders.
  - 2026-11-25: dropped for the same reason.
- [x] Check the Sheets and Slides API references for field names, scopes and temporary addresses.
- [x] Check that the Slides API answers. It answered through an existing Drive read grant, and an account without access to the file was refused. No grant or configuration changed.
- [x] Build `inspect` and `cells` with eight synthetic tests and routing checks.
- [x] Build the Slides reader with six synthetic tests and routing checks.
- [x] Read live: two spreadsheets and one 28-slide presentation, all the user's own, printing counts only. Slides without title placeholders gave a useless outline, so it now shows each slide's first text.
