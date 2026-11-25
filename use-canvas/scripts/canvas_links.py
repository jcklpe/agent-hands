"""Offline inventory of the links in a published export: what is a Canvas file, and what is only a reference elsewhere."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from markdown_it import MarkdownIt

from canvas_auth import CanvasError, id_string, normalize_origin
from canvas_export import validate_export
from canvas_html import public_link

FAMILIES = ("pages", "assignments", "announcements", "discussions", "calendar_events")
INTERNAL = {"pages": "canvas_page", "assignments": "canvas_assignment", "discussion_topics": "canvas_discussion", "modules": "canvas_module", "quizzes": "canvas_quiz", "external_tools": "external_tool"}
MODULE_ITEMS = {"File": "canvas_file", "Page": "canvas_page", "Assignment": "canvas_assignment", "Discussion": "canvas_discussion", "Quiz": "canvas_quiz", "ExternalUrl": "external", "ExternalTool": "external_tool"}
ELSEWHERE = {"external", "external_tool"}
TEXT_LIMIT = 300
NOTES = {
    "canvas_file": "Native Canvas file; the export holds its metadata. Use download-file for its contents.",
    "external": "Outside Canvas. Only the link was retrieved; nothing at the address was requested.",
    "external_tool": "Opens an external tool. Only the link was retrieved.",
}


def classify(url, origin):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        return ("other", None)
    if parts.scheme != "https" or parts.netloc.lower() != urlsplit(origin).netloc:
        return ("external", None)
    found = re.match(r"^/(?:(?:courses|groups)/\d+/)?files/(\d+)(?:/|$)", parts.path)
    if found:
        return ("canvas_file", found[1])
    found = re.match(r"^/(?:courses|groups)/\d+/([a-z_]+)(?:/|$)", parts.path)
    return (INTERNAL.get(found[1], "canvas_other") if found else "canvas_other", None)


def plain(text):
    """Collapsed text without the bold marks the converter sometimes leaves behind."""
    return " ".join(text.replace("**", "").split())


def words(text):
    """Text near a link without the punctuation that joins it to the link, or nothing when it holds no letter or digit."""
    text = plain(text).lstrip(" :;,.)|–—-").rstrip(" :;,(|–—-")
    return text if any(c.isalnum() for c in text) else ""


def address_like(title):
    return not title or bool(re.match(r"(?i)(?:https?://|www\.)", title))


def typed_addresses(text):
    """Web addresses typed as plain text, with the text around each; embedded content the export names is not one."""
    parts, end = [], 0
    for found in re.finditer(r'https?://[^\s<>"“”]+', text):
        address = found[0].rstrip(".,;:!?'’*_")
        while address[-1] in ")]" and address.count(address[-1]) > address.count("(["[")]".index(address[-1])]):
            address = address[:-1].rstrip(".,;:!?'’*_")
        parts += [text[end:found.start()], (address,)]
        end = found.start() + len(address)
    return [*parts, text[end:]]


def lines_of(inline):
    """An inline token's lines, each a list of text strings and (title, address, typed) links."""
    lines, line, text, label = [], [], "", None

    def flush():
        nonlocal text
        for part in typed_addresses(re.sub(r"\[External content: [^\]]*\]", " ", text)):
            line.append(part if isinstance(part, str) else (None, part[0], True))
        text = ""

    for token in inline.children or []:
        if token.type == "link_open":
            flush()
            label, address = [], token.attrGet("href")
        elif token.type == "link_close" and label is not None:
            line.append((plain("".join(label)) or None, address, False))
            label = None
        elif label is not None:
            label.append(token.content if token.type in {"text", "code_inline", "image"} else " " if token.type in {"softbreak", "hardbreak"} else "")
        elif token.type == "hardbreak":
            flush()
            lines, line = [*lines, line], []
        else:
            text += token.content if token.type == "text" else " " if token.type in {"softbreak", "code_inline", "image"} else ""
    flush()
    return [*lines, line]


def body_links(markdown):
    """Each link in reading order with its headings and the text beside it, read with the converter's own Markdown parser."""
    tokens = MarkdownIt("commonmark").enable("table").parse(markdown)
    found, headings, previous, outer = [], [], "", []
    for index, block in enumerate(tokens):
        # Text before a list belongs to its items, but one item's text does not belong to the next; a table row or rule starts again.
        if block.type == "list_item_open":
            outer.append(previous)
        elif block.type == "list_item_close":
            previous = outer.pop()
        elif block.type in {"tr_open", "hr"}:
            previous = ""
        if block.type != "inline":
            continue
        heading = tokens[index - 1] if tokens[index - 1].type == "heading_open" else None
        lines = lines_of(block)
        if heading:
            title = plain("".join(part if isinstance(part, str) else part[0] or "" for line in lines for part in line))
            headings = [h for h in headings if h[0] < int(heading.tag[1])] + ([(int(heading.tag[1]), title)] if title else [])
            previous = ""
        for line in lines:
            places = [i for i, part in enumerate(line) if not isinstance(part, str)]
            for nth, i in enumerate(places):
                title, address, typed = line[i]
                before = words("".join(line[(places[nth - 1] + 1) if nth else 0:i]))
                after = words("".join(line[i + 1:])) if nth == len(places) - 1 else ""
                beside = "" if heading else ("…" + before[-TEXT_LIMIT:] if len(before) > TEXT_LIMIT else before) or after[:TEXT_LIMIT]
                above = previous if address_like(title) and not beside else ""
                found.append({"title": title, "address": address, "typed": typed, "headings": [h[1] for h in headings], "beside": beside or None, "above": above or None})
            # Text that shares a line with a titled link belongs to that link, not to the next one.
            if any(not address_like(line[i][0]) for i in places):
                previous = ""
            elif not heading:
                previous = words(" ".join(part for part in line if isinstance(part, str)))[:TEXT_LIMIT] or previous
    return found


def course_links(data, origin):
    files = {row["id"]: row for row in data.get("files", [])}
    modules = {row["id"]: row["name"] for row in data.get("modules", [])}
    placed = {}
    for item in data.get("module_items", []):
        if item.get("resource_identity"):
            placed.setdefault(item["resource_identity"], set()).add(modules.get(item["module_id"]) or item["module_id"])
    links = []

    def add(title, url, category, file_id, source, **context):
        row = {"title": title, "url": url, "category": category, "source": source, "typed": False, "headings": [], "beside": None, "above": None, **context}
        if category == "canvas_file":
            found = files.get(file_id)
            row["file"] = {"id": file_id, "in_export": found is not None, **({k: found.get(k) for k in ("display_name", "size", "content-type")} if found else {})}
        links.append(row)

    syllabus = [("syllabus", data["course"])] if data.get("course") else []
    for family, record in syllabus + [(family, row) for family in FAMILIES for row in data.get(family, [])]:
        if not record.get("body"):
            continue
        source = {"kind": "syllabus" if family == "syllabus" else family.rstrip("s"), "identity": record["identity"], "title": record.get("title") or record.get("name"), "url": record["html_url"], "modules": sorted(placed.get(record["identity"], ()))}
        for found in body_links(record["body"]["markdown"]):
            title, url = found.pop("title"), found.pop("address")
            if found["typed"]:
                # The export cleans the addresses of links, not addresses in running text.
                try:
                    url = public_link(url, origin)
                except ValueError:
                    continue
            # The export makes every address absolute, so a jump within a page points at the instance's root.
            if url and not url.startswith(("#", origin + "#", origin + "/#")):
                category, file_id = classify(url, origin)
                add(title, url, category, file_id, source, **found)
    for item in data.get("module_items", []):
        category = MODULE_ITEMS.get(item["type"])
        if category:
            source = {"kind": "module_item", "identity": item["identity"], "title": item["title"], "url": item["html_url"], "modules": [modules.get(item["module_id"]) or item["module_id"]]}
            file_id = item.get("content_id") if category == "canvas_file" else None
            # A module's web link can point back into Canvas.
            if item["type"] == "ExternalUrl" and item.get("external_url"):
                category, file_id = classify(item["external_url"], origin)
            add(item["title"], item.get("external_url") or item["html_url"], category, file_id, source)
    return links


def links(path, courses=None, elsewhere=False):
    path = Path(path).expanduser().absolute()
    if not path.is_dir():
        raise CanvasError("input_invalid", "--export must name a published use-canvas export")
    validate_export(path)
    index = json.loads((path / "index.json").read_text(encoding="utf-8"))
    origin, held = normalize_origin(index["origin"]), [id_string(c) for c in index["course_ids"]]
    chosen = courses or held
    if set(chosen) - set(held):
        raise CanvasError("input_invalid", "A requested course is not in this export")
    result = []
    for cid in chosen:
        data = json.loads((path / "courses" / f"course-{cid}" / "course.json").read_text(encoding="utf-8"))
        rows = []
        for part in (data, *data.get("groups", [])):
            rows += [{**row, "group_id": part.get("group_id")} for row in course_links(part, origin)]
        shown = [r for r in rows if r["category"] in ELSEWHERE] if elsewhere else rows
        counts = {}
        for row in rows:
            counts[row["category"]] = counts.get(row["category"], 0) + 1
        families = ("pages", "assignments", "announcements", "discussions", "modules", "files")
        result.append({"course_id": cid, "name": (data.get("course") or {}).get("name"), "links": shown, "counts": counts, "coverage": {family: data["coverage"][family]["status"] for family in families if family in data.get("coverage", {})}})
    return {"export": str(path), "filter": "elsewhere" if elsewhere else "all", "courses": result, "notes": NOTES, "limits": ["Read from the export only; no address was opened and no file was downloaded.", "Links follow the export's own order: each body from top to bottom, then modules. Text beside or above a link is what the page shows near it, not a checked title. A reading mentioned without an address is not listed.", "A link is not the reading it points to. Coverage shows which course areas the export holds.", "Quiz contents, embedded media and links inside files are not included."]}


def label(row):
    near = row["beside"] or row["above"]
    shown = [] if address_like(row["title"]) else [row["title"]]
    if near and (not shown or row["beside"] and len(row["title"].split()) <= 2):
        shown.append(near if row["beside"] else f"(under “{near}”)")
    return " — ".join(shown)


def render(value):
    lines = []
    for course in value["courses"]:
        lines += [f"# Links: {course['name'] or course['course_id']}", "Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(course["counts"].items())), "Coverage: " + ", ".join(f"{k} {v}" for k, v in sorted(course["coverage"].items()))]
        place = headings = None
        for row in course["links"]:
            source = row["source"]
            here = ("Modules", ", ".join(source["modules"])) if source["kind"] == "module_item" else (source["identity"],)
            if here != place:
                title = here if source["kind"] == "module_item" else (f"{source['kind']} “{source['title'] or source['identity']}”", "in " + ", ".join(source["modules"]) if source["modules"] else "")
                lines += ["", "## " + " — ".join(part for part in title if part)]
                place, headings = here, []
            if row["headings"] != headings:
                headings = row["headings"]
                lines.append("### " + (" › ".join(headings) or "(no heading)"))
            lines.append(f"- [{row['category']}] " + " — ".join(part for part in (label(row), row["url"]) if part) + (" (typed as text)" if row["typed"] else ""))
        lines.append("")
    return "\n".join([*lines, *["- " + limit for limit in value["limits"]]]) + "\n"
