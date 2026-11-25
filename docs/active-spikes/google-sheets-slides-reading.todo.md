---
attention: live
reviewed: 2026-11-25
---
# Google Sheets and Slides reading tasks
[Scope and choices](google-sheets-slides-reading.md). Opened 2026-11-25. Slug: `google-sheets-slides-reading`.

## To Do
- [ ] Read a live spreadsheet that has formulas and a chart, chosen by the user, and compare the result with what they see.
- [ ] Read a live presentation that has a table and title placeholders.

## Done
- [x] Check the Sheets and Slides API references for field names, scopes and temporary addresses.
- [x] Check that the Slides API answers. It answered through an existing Drive read grant, and an account without access to the file was refused. No grant or configuration changed.
- [x] Build `inspect` and `cells` with eight synthetic tests and routing checks.
- [x] Build the Slides reader with six synthetic tests and routing checks.
- [x] Read live: two spreadsheets and one 28-slide presentation, all the user's own, printing counts only. Slides without title placeholders gave a useless outline, so it now shows each slide's first text.
