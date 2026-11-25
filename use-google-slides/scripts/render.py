#!/usr/bin/env python3
"""Render a presentation's slides, notes and other readable content from one Slides response."""
import argparse
import json
import sys

EMU_PER_POINT = 12700
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def points(dimension):
    if not dimension:
        return 0.0
    return dimension.get("magnitude", 0) / (EMU_PER_POINT if dimension.get("unit") == "EMU" else 1)


def transform(value):
    if not value:
        return IDENTITY
    scale = EMU_PER_POINT if value.get("unit", "EMU") == "EMU" else 1
    return (value.get("scaleX", 0.0), value.get("shearX", 0.0), value.get("shearY", 0.0), value.get("scaleY", 0.0), value.get("translateX", 0.0) / scale, value.get("translateY", 0.0) / scale)


def combine(outer, inner):
    a, b, c, d, e, f = outer
    g, h, i, j, k, m = inner
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, a * k + b * m + e, c * k + d * m + f)


def box(matrix, size):
    """The element's bounding box on the slide, in points."""
    width, height = points(size.get("width")), points(size.get("height"))
    a, b, c, d, e, f = matrix
    xs = [a * x + b * y + e for x in (0, width) for y in (0, height)]
    ys = [c * x + d * y + f for x in (0, width) for y in (0, height)]
    return {"x": round(min(xs), 1), "y": round(min(ys), 1), "width": round(max(xs) - min(xs), 1), "height": round(max(ys) - min(ys), 1)}


def link_target(link, numbers):
    if not link:
        return None
    if link.get("url"):
        return link["url"]
    if link.get("pageObjectId"):
        return f"slide {numbers[link['pageObjectId']]}" if link["pageObjectId"] in numbers else "another slide"
    if "slideIndex" in link:
        return f"slide {link['slideIndex'] + 1}"
    return {"NEXT_SLIDE": "next slide", "PREVIOUS_SLIDE": "previous slide", "FIRST_SLIDE": "first slide", "LAST_SLIDE": "last slide"}.get(link.get("relativeLink"), "another slide")


def paragraphs(text, numbers):
    """Paragraphs with their list level and the runs whose style or link is set."""
    result, current = [], None
    for element in (text or {}).get("textElements", []):
        if "paragraphMarker" in element:
            bullet = element["paragraphMarker"].get("bullet")
            current = {"text": "", "level": bullet.get("nestingLevel", 0) if bullet is not None else None, "glyph": (bullet or {}).get("glyph"), "runs": []}
            result.append(current)
            continue
        part = element.get("textRun") or element.get("autoText")
        if part is None or current is None:
            continue
        content, style = part.get("content", "").replace("\x0b", "\n"), part.get("style", {})
        if content.endswith("\n"):
            content = content[:-1]
        flags = [name for name in ("bold", "italic", "underline", "strikethrough") if style.get(name)]
        flags += [style["baselineOffset"].lower()] if style.get("baselineOffset") in {"SUPERSCRIPT", "SUBSCRIPT"} else []
        target = link_target(style.get("link"), numbers)
        if content and (flags or target):
            current["runs"].append({"start": len(current["text"]), "text": content, "style": flags, "link": target})
        current["text"] += content
    for paragraph in result:
        if paragraph["level"] is None:
            del paragraph["level"], paragraph["glyph"]
        if not paragraph["runs"]:
            del paragraph["runs"]
    while result and not result[-1]["text"].strip():
        result.pop()
    return result


def element(raw, numbers, outer=IDENTITY, order=0):
    matrix = combine(outer, transform(raw.get("transform")))
    item = {"id": raw.get("objectId"), "order": order}
    for key, field in (("alt_title", "title"), ("alt_text", "description")):
        if raw.get(field):
            item[key] = raw[field]
    if "elementGroup" in raw:
        item["kind"] = "group"
        item["elements"] = [element(child, numbers, matrix, i) for i, child in enumerate(raw["elementGroup"].get("children", []))]
        boxes = [c["position"] for c in item["elements"] if "position" in c]
        if boxes:
            left, top = min(b["x"] for b in boxes), min(b["y"] for b in boxes)
            item["position"] = {"x": left, "y": top, "width": round(max(b["x"] + b["width"] for b in boxes) - left, 1), "height": round(max(b["y"] + b["height"] for b in boxes) - top, 1)}
        return item
    item["position"] = box(matrix, raw.get("size", {}))
    if "shape" in raw:
        shape = raw["shape"]
        item["kind"], item["shape"] = "shape", shape.get("shapeType")
        if shape.get("placeholder", {}).get("type"):
            item["placeholder"] = shape["placeholder"]["type"]
        link = link_target(shape.get("shapeProperties", {}).get("link"), numbers)
        if link:
            item["link"] = link
        item["paragraphs"] = paragraphs(shape.get("text"), numbers)
    elif "table" in raw:
        table = raw["table"]
        item["kind"] = "table"
        item["rows"] = [[{"paragraphs": paragraphs(cell.get("text"), numbers), **({"row_span": cell["rowSpan"]} if cell.get("rowSpan", 1) > 1 else {}), **({"column_span": cell["columnSpan"]} if cell.get("columnSpan", 1) > 1 else {}), "row": cell.get("location", {}).get("rowIndex", 0), "column": cell.get("location", {}).get("columnIndex", 0)} for cell in row.get("tableCells", [])] for row in table.get("tableRows", [])]
        item["columns"] = table.get("columns")
    elif "image" in raw:
        item["kind"] = "image"
        link = link_target(raw["image"].get("imageProperties", {}).get("link"), numbers)
        if link:
            item["link"] = link
    elif "video" in raw:
        video = raw["video"]
        item.update(kind="video", source=video.get("source"), url=f"https://www.youtube.com/watch?v={video['id']}" if video.get("source") == "YOUTUBE" and video.get("id") else f"https://drive.google.com/file/d/{video['id']}" if video.get("source") == "DRIVE" and video.get("id") else None)
    elif "sheetsChart" in raw:
        item.update(kind="chart", spreadsheet_id=raw["sheetsChart"].get("spreadsheetId"), chart_id=raw["sheetsChart"].get("chartId"))
    elif "wordArt" in raw:
        item.update(kind="word_art", text=raw["wordArt"].get("renderedText", ""))
    elif "line" in raw:
        item.update(kind="line", line=raw["line"].get("lineType") or raw["line"].get("lineCategory"))
        link = link_target(raw["line"].get("lineProperties", {}).get("link"), numbers)
        if link:
            item["link"] = link
    elif "speakerSpotlight" in raw:
        item["kind"] = "speaker_spotlight"
    else:
        item["kind"] = "unrecognized"
    return item


def is_title(item):
    return item.get("placeholder") in {"TITLE", "CENTERED_TITLE"}


def plain(found):
    return " ".join(" ".join(p["text"].split()) for p in found if p["text"].strip())


def first_text(item):
    if item["kind"] == "group":
        return next((text for text in map(first_text, item["elements"]) if text), None)
    return plain(item.get("paragraphs", [])) or None


def presentation(data, chosen=None):
    layouts = {row["objectId"]: row.get("layoutProperties", {}).get("displayName") for row in data.get("layouts", [])}
    slides = data.get("slides", [])
    numbers = {slide["objectId"]: i for i, slide in enumerate(slides, 1)}
    result = []
    for i, slide in enumerate(slides, 1):
        if chosen and i not in chosen:
            continue
        properties = slide.get("slideProperties", {})
        items = [element(raw, numbers, order=order) for order, raw in enumerate(slide.get("pageElements", []))]
        items.sort(key=lambda e: (not is_title(e), e.get("position", {}).get("y", 0.0), e.get("position", {}).get("x", 0.0), e["order"]))
        notes_page = properties.get("notesPage", {})
        speaker = notes_page.get("notesProperties", {}).get("speakerNotesObjectId")
        notes = next((paragraphs(e.get("shape", {}).get("text"), numbers) for e in notes_page.get("pageElements", []) if e.get("objectId") == speaker), [])
        result.append({"number": i, "id": slide["objectId"], "title": next((plain(e["paragraphs"]) for e in items if is_title(e) and plain(e["paragraphs"])), None), "starts_with": next((text for text in map(first_text, items) if text), None), "layout": layouts.get(properties.get("layoutObjectId")), "skipped": bool(properties.get("isSkipped")), "elements": items, "notes": notes})
    size = data.get("pageSize", {})
    return {"title": data.get("title"), "locale": data.get("locale"), "page_size_points": {"width": round(points(size.get("width")), 1), "height": round(points(size.get("height")), 1)}, "slide_count": len(slides), "slides": result, "limits": ["Elements run from top to bottom and left to right, with a title first; that is their position, not a declared reading order.", "Images, charts and drawings are named, not seen; export the presentation as PDF to look at it.", "Animations, transitions, comments, and text or artwork on the layout and master are not included."]}


def paragraph_text(paragraph):
    """One paragraph with its links as Markdown."""
    text, shift = paragraph["text"], 0
    for run in paragraph.get("runs", []):
        if not run["link"] or run["link"] == run["text"].strip():
            continue
        shown = run["text"].strip() or run["text"]
        replacement = run["text"].replace(shown, f"[{shown}]({run['link']})" if run["link"].startswith(("http:", "https:", "mailto:")) else f"{shown} (to {run['link']})", 1)
        start = run["start"] + shift
        text = text[:start] + replacement + text[start + len(run["text"]):]
        shift += len(replacement) - len(run["text"])
    return text


def paragraph_lines(found, indent=""):
    lines = []
    for paragraph in found:
        text = paragraph_text(paragraph)
        if not text.strip():
            continue
        level = paragraph.get("level")
        lead = indent + ("  " * level + "- " if level is not None else "")
        rest = indent + "  " * ((level or 0) + (level is not None))
        lines += [(lead if n == 0 else rest) + part.strip() for n, part in enumerate(text.split("\n")) if part.strip() or n == 0]
    return lines


def alt(item):
    text = " — ".join(part for part in (item.get("alt_title"), item.get("alt_text")) if part)
    return " ".join(text.split())


def table_lines(item):
    width = item.get("columns") or max((len(row) for row in item["rows"]), default=0)
    grid = [[""] * width for _ in item["rows"]]
    merged = []
    for row in item["rows"]:
        for cell in row:
            if cell["row"] < len(grid) and cell["column"] < width:
                grid[cell["row"]][cell["column"]] = " / ".join(" ".join(paragraph_text(p).split()) for p in cell["paragraphs"] if p["text"].strip()).replace("|", "\\|")
                if "row_span" in cell or "column_span" in cell:
                    merged.append(f"row {cell['row'] + 1} column {cell['column'] + 1} spans {cell.get('row_span', 1)} × {cell.get('column_span', 1)}")
    if not grid or not width:
        return ["(empty table)"]
    lines = ["| " + " | ".join(row) + " |" for row in grid]
    return [lines[0], "|" + " --- |" * width, *lines[1:], *(["Merged cells: " + "; ".join(merged)] if merged else [])]


def element_lines(item):
    described = alt(item)
    kind = item["kind"]
    if kind == "group":
        inner = [line for child in sorted(item["elements"], key=lambda e: (e.get("position", {}).get("y", 0.0), e.get("position", {}).get("x", 0.0), e["order"])) for line in element_lines(child)]
        return ([f"[group: {described}]"] if described else []) + inner
    if kind == "shape":
        lines = paragraph_lines(item["paragraphs"])
        if item.get("link"):
            lines.append(f"[shape links to {item['link']}]")
        return lines + ([f"[shape alt text: {described}]"] if described else [])
    if kind == "table":
        return table_lines(item) + ([f"[table alt text: {described}]"] if described else [])
    if kind == "line":
        return [f"[line: {described}]"] if described else []
    detail = {"image": "image", "video": f"video {item.get('url') or ''}".strip(), "chart": f"chart {item.get('chart_id')} from spreadsheet {item.get('spreadsheet_id')}", "word_art": f"word art: {item.get('text', '')}", "speaker_spotlight": "speaker spotlight", "unrecognized": "content this reader does not recognize"}[kind]
    return ["[" + detail + (f" links to {item['link']}" if item.get("link") else "") + (f": {described}" if described else " without alt text" if kind == "image" else "") + "]"]


def drawn(items):
    """Shapes and lines with nothing to read, so the count says what the text leaves out."""
    return sum(drawn(i["elements"]) if i["kind"] == "group" else i["kind"] in {"shape", "line"} and not element_lines(i) and not i.get("placeholder") for i in items)


def render(value, alias, file_id, view):
    lines = [f"# Google Slides - {value['title'] or file_id}", "", f"Account alias: `{alias}`", f"File ID: `{file_id}`", f"{value['slide_count']} slides, {value['page_size_points']['width']:g} × {value['page_size_points']['height']:g} pt"]
    for slide in value["slides"]:
        about = [part for part in (slide["layout"], "skipped when presenting" if slide["skipped"] else None) if part]
        starts = slide["starts_with"] and (slide["starts_with"] if len(slide["starts_with"]) <= 80 else slide["starts_with"][:80] + "…")
        heading = f"{slide['number']}. " + (slide["title"] or ("(no title" + (f"; starts “{starts}”" if starts else "") + ")")) + (f" ({'; '.join(about)})" if about else "")
        if view == "outline":
            notes = plain(slide["notes"])
            lines += ([""] if slide is value["slides"][0] else []) + [f"- {heading}" + (f" — notes: {len(notes.split())} words" if notes else "")]
            continue
        lines += ["", f"## Slide {heading}"]
        for item in slide["elements"]:
            if not (is_title(item) and plain(item["paragraphs"]) == slide["title"]):
                found = element_lines(item)
                lines += ["", *found] if found else []
        hidden = drawn(slide["elements"])
        if hidden:
            lines += ["", f"[{hidden} shapes or lines without text]"]
        if plain(slide["notes"]):
            lines += ["", "Speaker notes:", *paragraph_lines(slide["notes"], "> ")]
    return "\n".join([*lines, "", *["- " + limit for limit in value["limits"]]]) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="slides")
    parser.add_argument("view", choices=("outline", "read"))
    parser.add_argument("alias")
    parser.add_argument("file_id")
    parser.add_argument("--slide", type=int, action="append", default=[])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--data", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.view == "outline" and args.slide or any(n < 1 for n in args.slide):
        parser.error("--slide takes a slide number with read")
    if args.check:
        return 0
    with open(args.data, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not data.get("presentationId") or not isinstance(data.get("slides", []), list):
        print("ERROR: Unexpected Slides response", file=sys.stderr)
        return 1
    if any(n > len(data.get("slides", [])) for n in args.slide):
        print(f"ERROR: The presentation has {len(data.get('slides', []))} slides", file=sys.stderr)
        return 1
    value = presentation(data, set(args.slide))
    if args.json:
        if args.view == "outline":
            value["slides"] = [{k: s[k] for k in ("number", "id", "title", "starts_with", "layout", "skipped")} | {"notes_words": len(plain(s["notes"]).split())} for s in value["slides"]]
        print(json.dumps({"account": args.alias, "file_id": args.file_id, **value}, ensure_ascii=False, indent=2))
    else:
        print(render(value, args.alias, args.file_id, args.view), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
