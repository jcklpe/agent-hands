---
attention: historical
status: closed
reviewed: 2026-11-25
---
# Canvas linked readings tasks
Historical record. Closed 2026-11-25 under D8. Stable slug: `canvas-linked-readings`. Current operation belongs to [use-canvas](../../use-canvas/SKILL.md#links-in-an-export). Task states and instructions below are as they stood at closure. No successor spike is open.

[Scope and choices](canvas-linked-readings.md). Opened 2026-11-25. Slug: `canvas-linked-readings`.

## Done
- [x] Decide whether to add the optional local-file check.
  - 2026-11-25: dropped. Not built; a new spike opens if the user wants it.
- [x] The user checks that known readings appear with the right category, title and place.
  - 2026-11-25: reviewed one course's readings page, 71 links. Categories were right and every link was there; titles, weeks and typed addresses were not, and the user asked for all three to be fixed.
- [x] Show a title for links that are bare addresses, keep the page's order and week headings, and list addresses typed as plain text. Added at the user's request, 2026-11-25.
  - On the four exports, the one course with typed addresses gained its four outside ones and one Canvas file, and no other count changed. Of its 107 outside links, 15 have no text near them and show only under their heading. Two more synthetic tests cover order, headings, nearby text in lists, lines and tables, and typed addresses with their private query values removed; 189 Canvas tests pass.
- [x] Update the README's Canvas row, 2026-11-25.
- [x] List body and module links from an existing export with their category, source, modules and, for Canvas files, whether the export holds the file's metadata.
- [x] Keep access-bearing parts out: the export already strips them, and the inventory never opens an address.
- [x] Four synthetic tests cover categories, tables and lists, module links, missing files, in-page jumps, unchanged exports, missing accounts and refused inputs.
- [x] Try it on real exports. Listed four existing local exports offline on 2026-11-25, with totals matching an independent count of their body and module links. It found module links that point back into Canvas labelled as outside, now fixed with a test, and showed that a course whose pages are denied can list only its other areas, which the coverage line says.
