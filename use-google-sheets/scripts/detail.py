#!/usr/bin/env python3
"""Render a spreadsheet's structure, or its cells' formulas, formats and notes, from one bounded Sheets response."""
import argparse
import json
import re
import sys


def column(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def a1(grid, titles, sheet=None):
    """A GridRange as A1 text, naming its tab unless it is the given one."""
    start, end = grid.get("startRowIndex"), grid.get("endRowIndex")
    left, right = grid.get("startColumnIndex"), grid.get("endColumnIndex")
    first = (column(left or 0) if left is not None or right is not None else "") + (str((start or 0) + 1) if start is not None or end is not None else "")
    last = (column(right - 1) if right is not None else "") + (str(end) if end is not None else "")
    text = first if first == last else f"{first}:{last}" if first or last else ""
    sheet_id = grid.get("sheetId", 0)
    if sheet_id == sheet and text:
        return text
    name = "'" + titles.get(sheet_id, f"tab {sheet_id}").replace("'", "''") + "'"
    return f"{name}!{text}" if text else name


def color(style):
    if not style:
        return None
    if style.get("themeColor"):
        return style["themeColor"].lower()
    rgb = style.get("rgbColor", {})
    return "#" + "".join(f"{round(rgb.get(part, 0) * 255):02x}" for part in ("red", "green", "blue"))


def condition(value):
    if not value:
        return None
    return value.get("type", "condition") + ("(" + ", ".join(str(v.get("userEnteredValue") or v.get("relativeDate")) for v in value["values"]) + ")" if value.get("values") else "")


def chart_sources(spec, titles):
    """Each data role in a chart's specification with the ranges it reads."""
    found = []

    def walk(value, role):
        if isinstance(value, list):
            for item in value:
                walk(item, role)
        elif isinstance(value, dict):
            if "sourceRange" in value:
                found.append({"role": role, "ranges": [a1(r, titles) for r in value["sourceRange"].get("sources", [])]})
            for key, item in value.items():
                if key != "sourceRange":
                    walk(item, key)

    walk(spec, "data")
    return found


def structure(data):
    titles = {s["properties"].get("sheetId", 0): s["properties"].get("title", "") for s in data.get("sheets", [])}
    tabs = []
    for sheet in data.get("sheets", []):
        p, grid = sheet["properties"], sheet["properties"].get("gridProperties", {})
        sid = p.get("sheetId", 0)
        local = lambda r: a1(r, titles, sid)
        tab = {"title": p.get("title"), "sheet_id": sid, "type": p.get("sheetType", "GRID"), "hidden": bool(p.get("hidden")), "rows": grid.get("rowCount"), "columns": grid.get("columnCount"), "frozen_rows": grid.get("frozenRowCount", 0), "frozen_columns": grid.get("frozenColumnCount", 0)}
        tab["merged"] = [local(r) for r in sheet.get("merges", [])]
        tab["tables"] = [{"name": t.get("name"), "range": local(t.get("range", {})), "columns": [{"name": c.get("columnName"), "type": c.get("columnType")} for c in t.get("columnProperties", [])]} for t in sheet.get("tables", [])]
        tab["filter"] = local(sheet["basicFilter"]["range"]) if sheet.get("basicFilter", {}).get("range") else None
        tab["filter_views"] = [{"title": f.get("title"), "range": local(f.get("range", {}))} for f in sheet.get("filterViews", [])]
        tab["slicers"] = [{"title": s.get("spec", {}).get("title"), "range": a1(s.get("spec", {}).get("dataRange", {}), titles, sid)} for s in sheet.get("slicers", [])]
        tab["protected"] = [{"range": local(r.get("range", {})), "description": r.get("description"), "warning_only": bool(r.get("warningOnly"))} for r in sheet.get("protectedRanges", [])]
        tab["banded"] = [local(b["range"]) for b in sheet.get("bandedRanges", []) if b.get("range")]
        tab["conditional_formats"] = [{"ranges": [local(r) for r in rule.get("ranges", [])], "rule": condition(rule.get("booleanRule", {}).get("condition")) or "color scale"} for rule in sheet.get("conditionalFormats", [])]
        tab["grouped_rows"] = [f"{g['range'].get('startIndex', 0) + 1}:{g['range'].get('endIndex')}" for g in sheet.get("rowGroups", []) if g.get("range")]
        tab["grouped_columns"] = [f"{column(g['range'].get('startIndex', 0))}:{column(g['range']['endIndex'] - 1)}" for g in sheet.get("columnGroups", []) if g.get("range", {}).get("endIndex")]
        tab["charts"] = []
        for chart in sheet.get("charts", []):
            spec = chart.get("spec", {})
            kind = next((k for k in spec if k.endswith("Chart")), "chart")
            anchor = chart.get("position", {}).get("overlayPosition", {}).get("anchorCell")
            tab["charts"].append({"chart_id": chart.get("chartId"), "title": spec.get("title"), "subtitle": spec.get("subtitle"), "alt_text": spec.get("altText"), "kind": kind, "type": spec.get(kind, {}).get("chartType"), "axes": [{"position": a.get("position"), "title": a.get("title")} for a in spec.get(kind, {}).get("axis", [])], "at": f"{column(anchor.get('columnIndex', 0))}{anchor.get('rowIndex', 0) + 1}" if anchor is not None else None, "sources": chart_sources(spec, titles)})
        tabs.append(tab)
    top = data.get("properties", {})
    return {"title": top.get("title"), "locale": top.get("locale"), "time_zone": top.get("timeZone"), "named_ranges": [{"name": n.get("name"), "range": a1(n.get("range", {}), titles)} for n in data.get("namedRanges", [])], "data_sources": len(data.get("dataSources", [])), "tabs": tabs, "limits": ["Structure only; cell contents, pivot tables and cell formats are in `cells`.", "People allowed to edit protected ranges, comments and edit history are not requested."]}


def value(entry):
    if not entry:
        return None
    if "errorValue" in entry:
        return "error " + entry["errorValue"].get("type", "UNKNOWN")
    return next((entry[k] for k in ("formulaValue", "stringValue", "numberValue", "boolValue") if k in entry), None)


def text_style(style):
    flags = [name for name in ("bold", "italic", "underline", "strikethrough") if style.get(name)]
    shade = color(style.get("foregroundColorStyle"))
    return flags + ([f"text {shade}"] if shade else [])


def runs(cell):
    """Parts of a cell's text whose own style or link differs, with the API's UTF-16 positions."""
    text = cell.get("userEnteredValue", {}).get("stringValue")
    found = cell.get("textFormatRuns")
    if not found or text is None:
        return []
    units = text.encode("utf-16-le")
    result = []
    for run, following in zip(found, [*found[1:], None]):
        start, end = run.get("startIndex", 0), following.get("startIndex", 0) if following else len(units) // 2
        part = units[start * 2:end * 2].decode("utf-16-le", "replace")
        style = run.get("format", {})
        if part and (text_style(style) or style.get("link")):
            result.append({"text": part, "style": text_style(style), "link": style.get("link", {}).get("uri")})
    return result


def cell_detail(cell):
    entered, shown = value(cell.get("userEnteredValue")), cell.get("formattedValue")
    fmt = cell.get("userEnteredFormat", {})
    detail = {}
    if isinstance(entered, str) and "formulaValue" in cell.get("userEnteredValue", {}):
        detail["formula"] = entered
    if shown is not None:
        detail["shown"] = shown
    result = value(cell.get("effectiveValue"))
    if isinstance(result, str) and result.startswith("error ") and "errorValue" in cell["effectiveValue"]:
        detail["error"] = {"type": cell["effectiveValue"]["errorValue"].get("type"), "message": cell["effectiveValue"]["errorValue"].get("message")}
    elif isinstance(result, (int, float)) and str(result) != shown:
        detail["value"] = result
    number = fmt.get("numberFormat")
    if number:
        detail["number_format"] = number.get("pattern") or number.get("type")
    style = text_style(fmt.get("textFormat", {}))
    style += [f"font {v}" for v in (fmt.get("textFormat", {}).get("fontFamily"), fmt.get("textFormat", {}).get("fontSize")) if v]
    shade = color(fmt.get("backgroundColorStyle"))
    style += [f"fill {shade}"] if shade else []
    style += [fmt["horizontalAlignment"].lower()] if fmt.get("horizontalAlignment") else []
    style += [fmt["wrapStrategy"].lower()] if fmt.get("wrapStrategy") and fmt["wrapStrategy"] != "OVERFLOW_CELL" else []
    if style:
        detail["style"] = style
    for key, field in (("link", "hyperlink"), ("note", "note")):
        if cell.get(field):
            detail[key] = cell[field]
    if runs(cell):
        detail["text_runs"] = runs(cell)
    chips = [chip.get("richLinkProperties", {}).get("uri") or chip.get("personProperties", {}).get("email") for chip in (r.get("chip", {}) for r in cell.get("chipRuns", [])) if chip]
    if any(chips):
        detail["chips"] = [c for c in chips if c]
    rule = cell.get("dataValidation")
    if rule:
        detail["validation"] = {"rule": condition(rule.get("condition")), "strict": bool(rule.get("strict")), "message": rule.get("inputMessage")}
    return detail


def spans(indexes, name):
    result = []
    for i in indexes:
        if result and i == result[-1][1] + 1:
            result[-1][1] = i
        else:
            result.append([i, i])
    return [name(a) if a == b else f"{name(a)}:{name(b)}" for a, b in result]


def cells(data, limit):
    titles = {s["properties"].get("sheetId", 0): s["properties"].get("title", "") for s in data.get("sheets", [])}
    shown, total, tabs = 0, 0, []
    for sheet in data.get("sheets", []):
        sid = sheet["properties"].get("sheetId", 0)
        tab = {"title": titles[sid], "merged": [], "hidden_rows": [], "hidden_columns": [], "cells": [], "returned": []}
        areas = []
        for block in sheet.get("data", []):
            row0, col0, rows = block.get("startRow", 0), block.get("startColumn", 0), block.get("rowData", [])
            height, width = max(len(rows), len(block.get("rowMetadata", []))), max([len(r.get("values", [])) for r in rows] + [len(block.get("columnMetadata", []))])
            if height and width:
                areas.append((row0, row0 + height, col0, col0 + width))
                tab["returned"].append(f"{column(col0)}{row0 + 1}:{column(col0 + width - 1)}{row0 + height}")
            tab["hidden_rows"] += spans([row0 + i for i, m in enumerate(block.get("rowMetadata", [])) if m.get("hiddenByUser") or m.get("hiddenByFilter")], lambda i: str(i + 1))
            tab["hidden_columns"] += spans([col0 + i for i, m in enumerate(block.get("columnMetadata", [])) if m.get("hiddenByUser")], column)
            for r, row in enumerate(rows):
                for c, cell in enumerate(row.get("values", [])):
                    detail = cell_detail(cell)
                    pivot = cell.get("pivotTable")
                    if pivot:
                        detail["pivot_table"] = {"source": a1(pivot["source"], titles) if pivot.get("source") else None, "rows": len(pivot.get("rows", [])), "columns": len(pivot.get("columns", [])), "values": [v.get("name") or v.get("formula") or f"{v.get('summarizeFunction')} of source column {v.get('sourceColumnOffset', 0) + 1}" for v in pivot.get("values", [])]}
                    if not set(detail) - {"style", "number_format"}:
                        continue
                    total += 1
                    if shown < limit:
                        shown += 1
                        tab["cells"].append({"cell": f"{column(col0 + c)}{row0 + r + 1}", **detail})
        tab["merged"] = [a1(m, titles, sid) for m in sheet.get("merges", []) if any(m.get("startRowIndex", 0) < bottom and m.get("endRowIndex", bottom) > top and m.get("startColumnIndex", 0) < right and m.get("endColumnIndex", right) > left for top, bottom, left, right in areas)]
        tabs.append(tab)
    return {"title": data.get("properties", {}).get("title"), "tabs": tabs, "cells_with_content": total, "cells_shown": shown, "limits": ["Only the returned cells; empty cells, and cells with formatting alone, are not listed.", "Formats are the ones set on the cell. Colors from conditional formatting, banding or a table's style are not applied, and comments are not included."]}


def one_line(text):
    return re.sub(r"\s+", " ", str(text)).strip()


def structure_text(v, alias, file_id):
    lines = [f"# Google Sheet structure - {one_line(v['title'] or file_id)}", "", f"Account alias: `{alias}`", f"File ID: `{file_id}`", f"Locale {v['locale']}, time zone {v['time_zone']}; {len(v['tabs'])} tabs"]
    if v["data_sources"]:
        lines.append(f"Connected data sources: {v['data_sources']}")
    if v["named_ranges"]:
        lines += ["", "## Named ranges", *[f"- {n['name']}: {n['range']}" for n in v["named_ranges"]]]
    for tab in v["tabs"]:
        size = f"{tab['rows']} rows × {tab['columns']} columns" if tab["rows"] else tab["type"].lower()
        extra = ["hidden"] * tab["hidden"] + [f"{tab[k]} frozen {name}" for k, name in (("frozen_rows", "rows"), ("frozen_columns", "columns")) if tab[k]]
        lines += ["", f"## {one_line(tab['title'])}", "- " + ", ".join([size, *extra])]
        for key, name in (("merged", "Merged"), ("banded", "Banded"), ("grouped_rows", "Grouped rows"), ("grouped_columns", "Grouped columns")):
            if tab[key]:
                lines.append(f"- {name}: {', '.join(tab[key])}")
        lines += [f"- Table {t['name']} {t['range']}: " + ", ".join(f"{c['name']} ({c['type']})" if c["type"] else str(c["name"]) for c in t["columns"]) for t in tab["tables"]]
        lines += [f"- Filter: {tab['filter']}"] if tab["filter"] else []
        lines += [f"- Filter view {one_line(f['title'])}: {f['range']}" for f in tab["filter_views"]]
        lines += [f"- Slicer {one_line(s['title'] or '')}: {s['range']}" for s in tab["slicers"]]
        lines += [f"- Protected: {p['range']}" + (" (warning only)" if p["warning_only"] else "") + (f" — {one_line(p['description'])}" if p["description"] else "") for p in tab["protected"]]
        lines += [f"- Conditional format {', '.join(c['ranges'])}: {one_line(c['rule'])}" for c in tab["conditional_formats"]]
        for c in tab["charts"]:
            about = " ".join(part for part in (c["type"], c["kind"]) if part)
            lines.append(f"- Chart {c['chart_id']} “{one_line(c['title'] or '')}” ({about})" + (f" at {c['at']}" if c["at"] else "") + "".join(f"; {s['role']}: {', '.join(s['ranges'])}" for s in c["sources"]) + (f"; alt text: {one_line(c['alt_text'])}" if c["alt_text"] else ""))
    return "\n".join([*lines, "", *["- " + limit for limit in v["limits"]]]) + "\n"


def cells_text(v, alias, file_id, requested):
    lines = [f"# Google Sheet cells - {one_line(v['title'] or file_id)}", "", f"Account alias: `{alias}`", f"File ID: `{file_id}`", f"Range: `{requested}`", f"{v['cells_shown']} of {v['cells_with_content']} cells with content shown" + ("" if v["cells_shown"] == v["cells_with_content"] else "; narrow the range or raise --limit for the rest")]
    for tab in v["tabs"]:
        lines += ["", f"## {one_line(tab['title'])} {', '.join(tab['returned'])}".rstrip()]
        for key, name in (("merged", "Merged"), ("hidden_rows", "Hidden rows"), ("hidden_columns", "Hidden columns")):
            if tab[key]:
                lines.append(f"- {name}: {', '.join(tab[key])}")
        for c in tab["cells"]:
            parts = [f"`{c['formula']}` →"] if "formula" in c else []
            parts.append(json.dumps(c["shown"], ensure_ascii=False) if "shown" in c else "(nothing shown)")
            parts += [f"value {c['value']}"] if "value" in c else []
            parts += [f"error {c['error']['type']}: {one_line(c['error']['message'] or '')}"] if "error" in c else []
            parts += [f"[{'; '.join(c['style'])}]"] if "style" in c else []
            parts += [f"format {json.dumps(c['number_format'])}"] if "number_format" in c else []
            parts += [f"link {c['link']}"] if "link" in c else []
            parts += [f"part {json.dumps(r['text'], ensure_ascii=False)} ({'; '.join([*r['style'], *([r['link']] if r['link'] else [])])})" for r in c.get("text_runs", [])]
            parts += [f"chip {chip}" for chip in c.get("chips", [])]
            parts += [f"validation {c['validation']['rule']}" + (" strict" if c["validation"]["strict"] else "")] if "validation" in c else []
            parts += [f"pivot table from {c['pivot_table']['source']}: {c['pivot_table']['rows']} row groups, {c['pivot_table']['columns']} column groups, values {', '.join(c['pivot_table']['values'])}"] if "pivot_table" in c else []
            parts += [f"note {json.dumps(c['note'], ensure_ascii=False)}"] if "note" in c else []
            lines.append(f"- {c['cell']}: " + " ".join(parts))
    return "\n".join([*lines, "", *["- " + limit for limit in v["limits"]]]) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("view", choices=("inspect", "cells"))
    parser.add_argument("alias")
    parser.add_argument("file_id")
    parser.add_argument("data")
    parser.add_argument("--range", default="")
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    with open(args.data, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("sheets"), list) or not data["sheets"]:
        print("ERROR: Unexpected Sheets response", file=sys.stderr)
        return 1
    result = structure(data) if args.view == "inspect" else cells(data, args.limit)
    if args.json:
        print(json.dumps({"account": args.alias, "file_id": args.file_id, **({"range": args.range} if args.view == "cells" else {}), **result}, ensure_ascii=False, indent=2))
    elif args.view == "inspect":
        print(structure_text(result, args.alias, args.file_id), end="")
    else:
        print(cells_text(result, args.alias, args.file_id, args.range), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
