---
name: render-markdown-pdf
description: "Render an explicit Markdown file to PDF with a bundled or supplied CSS theme. Use for headless document export, including academic papers, general reports and resumes, when the source, output destination, and theme are known."
---

# Render Markdown PDF
Convert Markdown with Pandoc and render it with WeasyPrint. This skill owns rendering and public themes, not document content, résumé conventions, source selection, or publication. It requires no other skill, provider account, credentials, or private workspace.

## Setup
Use this skill's `pyproject.toml` and `uv.lock`, not a shared provider environment. It requires Python 3.11+, uv, Pandoc with `--sandbox` support, native Pango libraries, and installed fonts. uv can supply Python; it does not install Pandoc or Pango. Follow [uv installation](https://docs.astral.sh/uv/getting-started/installation/), [Pandoc installation](https://pandoc.org/installing.html), and [WeasyPrint 69 prerequisites](https://doc.courtbouillon.org/weasyprint/v69.0/first_steps.html#installation) for the actual platform. Preserve existing toolchains. On macOS with Homebrew, missing native prerequisites can be installed with `brew install pandoc pango` within the user's setup scope; the script discovers Homebrew's library directory for uv-managed Python.

From this skill directory:

```sh
uv sync --locked --python 3.12
uv run --locked python scripts/render.py --help
uv run --locked python scripts/render.py /path/to/report.md --theme plain --output /path/to/report.pdf
```

When called elsewhere, use `uv run --project /path/to/render-markdown-pdf --locked python /path/to/render-markdown-pdf/scripts/render.py ...`. macOS with Pandoc 3.7.0.2 and the locked WeasyPrint 69.0 is locally verified. Fresh Linux/WSL/native Windows setup remains unverified; consult the platform prerequisites rather than claiming that uv alone supplies native libraries.

## APA student papers
Use the standalone `apa` theme for APA 7 student papers. It is purpose-built, with no shared academic layer or imported stylesheet. Use [apa.md](tests/fixtures/apa.md) as the markup example and [apa.css](assets/themes/apa.css) as the stylesheet.

```sh
uv run --locked python scripts/render.py /path/to/paper.md --theme apa --output /path/to/paper.pdf
```

This theme provides US Letter, one-inch margins, 12-point Times New Roman, double spacing without extra paragraph spacing, half-inch first-line indents, page numbers including the title page, a student title page, all five heading levels, block quotations, figures, tables, hanging-indent references, endnotes and appendices. Instructor requirements take precedence. Confirm Times New Roman is installed; the serif fallback is not a promise of identical typography.

Assign semantic classes explicitly. The title page uses `.title-page`, `.title-page-title` and named author/course fields. Repeat the title with `.document-title` at the start of the text. Use `.heading-level-1` through `.heading-level-3` on block headings. Levels 4 and 5 are spans inside a normal paragraph, ending with a period, followed by the paragraph text on the same line. Use `.references` for the reference section and `.reference-entry` for each entry. Mark each in-text title of a work that APA italicizes, such as a book, report, standalone web page or artwork, with `<cite class="work-title">`; the theme italicizes it and sets it upright inside an already italic figure or table title or italic heading. Titles of articles and chapters stay in quotation marks without this class. Decide which text is a title from the source evidence, such as the reference list or the author's markup; italics alone cannot distinguish a title from emphasis. The fixture illustrates the remaining roles. Never infer these roles from italics, bold, wording or position.

Use `.figure-page` or `.table-page` when a figure/table needs its own page. For embedded figures, inspect pagination and place them at a page top or bottom after their first callout; ordinary document flow alone does not guarantee that placement. Preserve title, image and note together and resize only the rendering copy if needed. Bibliographic content, citation style, capitalization (including Title Case for APA headings), required metadata and callouts must already be correct in the source; CSS does not rewrite or manufacture them. Abstracts are optional for student papers unless required. Professional-paper running heads and author notes require a separately requested format; do not silently repurpose this student-paper stylesheet.

## Inputs and themes
Choose `--theme plain`, `--theme resume`, `--theme compact`, `--theme apa`, `--theme academic`, or an explicit CSS path. The destination directory must already exist. The [theme source record](assets/themes/SOURCE.md) identifies provenance and limits. The plain theme supports headings, prose, tables, lists, code, and pagination; the résumé theme preserves the existing Typora-shaped `#write` container, including inline `<span class="date">` markup. Compact retains the existing 0.6-inch-margin variant. The résumé themes prefer Merriweather headings and Arial body text, with fallbacks. Do not promise identical pagination across font installations. The legacy `academic` theme remains available to reproduce earlier layout previews; use `apa` for APA student papers. Select an established theme before writing a custom stylesheet.

Leading YAML frontmatter is omitted entirely; an unclosed block is an error. It does not become PDF title/author metadata. GFM and inline HTML are supported; this is not a browser, LaTeX, or Quarto execution engine. Code blocks display code without executing it.

Relative images resolve from the Markdown directory; CSS resources resolve from their stylesheet. Grant a dedicated asset directory explicitly with repeatable `--asset-dir /path/to/images`. Only regular CSS/image/font files beneath those resolved roots are eligible; symlink escapes and files larger than 32 MiB are refused. Bundled themes can also import resources within their own theme directory. Do not grant a workspace or home directory containing private material. Data URLs are supported. HTTP and other network resource fetches are refused; ordinary web/mail links remain clickable. PDF attachments and local-file hyperlinks are omitted. No `.env` is loaded.

Use reviewed Markdown/CSS and asset directories. These resource restrictions are not an OS sandbox or a memory/CPU limit for hostile documents. See [WeasyPrint's security guidance](https://doc.courtbouillon.org/weasyprint/v69.0/first_steps.html#security) before processing untrusted HTML/CSS/SVG.

## Semantic styling
Use explicit, meaningful CSS classes for document roles and their layout rules: for example `.figure`, `.figure-number`, `.figure-title`, `.figure-note`, `.reference-entry`, and `.document-byline`. Assign these roles in the authored markup or an explicit rendering transformation; do not guess them from incidental formatting or position. Classes describe what content is, making both markup and styles readable and reviewable.

Element selectors such as `body`, `p`, and `h1` through `h6` are for intentional document-wide baseline styles only. Scope exceptions with semantic classes. Never identify captions, notes, references, bylines, or other special roles by the presence of italics/bold, `:first-child`, `:has(em)`, a neighboring heading, or similar structural shortcuts. An italic book title in a body paragraph must not change that paragraph's size, spacing, or pagination. CSS `:first-child` counts element siblings, not preceding text nodes.

For example, use explicit markup and a class selector:

```html
<p class="figure-note"><em>Note.</em> Source and credit.</p>
```

```css
p { font-size: 12pt; line-height: 1.5; }
.figure-note { font-size: 10pt; line-height: 1.25; }
```

Keep prose unchanged when adding rendering markup. If the Markdown has no explicit role markers, add those markers in a rendering-only transformation tied to identified blocks; do not use a global formatting heuristic. Inspect the generated HTML to confirm that each class applies only to its intended content.

## Export and verify
When asked to render an existing document, open the named source and use its full contents unless the user requested an excerpt or revision. Preserve its provenance and qualifications in the output. If the named source is unavailable, report that before substituting a different source or producing a summary.

Existing output is refused unless `--force` is explicit. Successful rendering publishes a complete PDF atomically; conversion, resource, and rendering errors leave the previous destination untouched. Temporary output is private and removed on failure. Files publish with owner-only permissions. Output may not replace the input/theme or follow a destination symlink. CSS warnings can be nonfatal; actual renderer errors fail the export.

Inspect the resulting PDF, not just the exit code. Check extracted text and metadata with `pdftotext`/`pdfinfo`, render every page with `pdftoppm -png`, and inspect every page at a readable scale for typography, clipping, missing glyphs, awkward breaks, and table/code overflow. Contact sheets help navigation but do not establish readable-size inspection. Confirm that ordinary body paragraphs retain the baseline font size and spacing even when they contain italic titles, bold text, or links. Check captions and their figures together.

Compare the complete rendered text against the source, accounting for pagination and footnote placement; checking a few headings or ending markers is insufficient. Reconcile failed diagnostics before reporting completion. For a new or modified theme, include ordinary prose with an italic title mid-paragraph alongside an explicitly classed figure note in a synthetic check: only the note should receive the special styling. State exactly which checks passed and any unresolved differences. A successful export is not authorization to publish or upload the document.

Run `uv run --locked python tests/test_render.py` for output-preservation and resource-boundary checks. `tests/fixtures/report.md` and `tests/fixtures/resume.md` are synthetic visual-review inputs; pass the report's `images/` directory as its asset grant. Write review PDFs outside the source collection or to its ignored `exports/` directory.

## Optional global discovery
Ask whether this selected capability should be available globally and which supported local clients (Codex, Claude Code, or both) should receive it. Preserve an already stated choice; do not re-ask for granted installation scope. Read the [shared link procedure](../setup-agent-hands/references/global-skill-links.md), inspect existing destinations, and use this owner's entrypoint from the checkout root:
```sh
python3 render-markdown-pdf/scripts/link-skills.py --client codex
```
This previews only; add `--execute` for the authorized selection. The optional linker requires Python 3.9+ without external packages and keeps provider runtimes separate. Correct links are unchanged; conflicting user files/links are preserved. An explicit previous checkout permits recoverable repair as described in the shared procedure. Verify filesystem targets and fresh client discovery separately; links do not grant account access or operation permission.
