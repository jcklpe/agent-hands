#!/usr/bin/env python3
"""Preview and execute revision-guarded in-place writes on existing Google Slides presentations."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

SLIDES_API = "https://slides.googleapis.com/v1/presentations"
DOCS_API = "https://docs.googleapis.com/v1/documents"
DRIVE_API = "https://www.googleapis.com/drive/v3/files"
SLIDE_READ_FIELDS = (
    "presentationId,title,revisionId,"
    "slides(objectId,pageElements,"
    "slideProperties(notesPage(notesProperties(speakerNotesObjectId),pageElements(objectId,shape(text)))))"
)
MAX_IMAGE_BYTES = 20 * 1024 * 1024
BULLET_RE = re.compile(r"^([ \t]*)(?:[-*+•]|(?:\d+[.)]))\s+(.*)$")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def utf16_length(value):
    return len(value.encode("utf-16-le")) // 2


def access_token():
    token = os.environ.get("GOOGLE_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Missing Google access token from provider environment")
    return token


def presentation_id_from(args):
    value = args.presentation_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid Google Slides presentation ID")
    return value


def text_argument(inline_value, file_path, label, allow_empty=False):
    if inline_value is not None and file_path is not None:
        raise ValueError(f"Specify either inline text or file for {label}, not both")
    if file_path is not None:
        path = Path(file_path)
        if not path.is_file():
            raise ValueError(f"{label} file does not exist: {file_path}")
        value = path.read_text(encoding="utf-8")
    elif inline_value is not None:
        value = inline_value
    else:
        raise ValueError(f"{label} text is required")
    if not allow_empty and not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value


def safe_error(exc):
    return re.sub(r"https?://[^\s\"'<>]+", "[redacted URL]", str(exc))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Authenticated request redirected; credential forwarding refused")


def api_json(method, url, token, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Google API returned HTTP {exc.code}: {safe_error(detail)}") from exc


def get_presentation(presentation_id, token):
    url = f"{SLIDES_API}/{urllib.parse.quote(presentation_id)}?fields={urllib.parse.quote(SLIDE_READ_FIELDS, safe='(),')}"
    return api_json("GET", url, token)


def write_scope_hint(message):
    alias = os.environ.get("GOOGLE_SLIDES_ALIAS", "").strip() or "ALIAS"
    return (
        f"{message}\n"
        f"HINT: Slides editing needs the Google Slides write scope — run: "
        f"setup-google-services/scripts/authorize auth {alias} --slides-write"
    )


def batch_update(presentation_id, token, requests, revision_id):
    if not revision_id:
        raise ValueError("Presentation response did not include a revisionId")
    payload = {"requests": requests, "writeControl": {"requiredRevisionId": revision_id}}
    url = f"{SLIDES_API}/{urllib.parse.quote(presentation_id)}:batchUpdate"
    try:
        return api_json("POST", url, token, payload)
    except RuntimeError as exc:
        message = str(exc)
        if "HTTP 403" in message or "PERMISSION_DENIED" in message or "insufficient" in message.lower():
            raise RuntimeError(write_scope_hint(message)) from exc
        raise


def require_slide(presentation, slide_number):
    slides = presentation.get("slides", [])
    if slide_number < 1 or slide_number > len(slides):
        raise ValueError(f"Slide {slide_number} is out of range (presentation has {len(slides)} slides)")
    return slides[slide_number - 1]


def shape_text_string(shape):
    chunks = []
    for el in (shape.get("text") or {}).get("textElements", []):
        part = el.get("textRun") or el.get("autoText")
        if part:
            chunks.append(part.get("content", ""))
    return "".join(chunks)


def shape_has_text(shape):
    for el in (shape.get("text") or {}).get("textElements", []):
        text_run = el.get("textRun")
        if text_run and text_run.get("content", "").replace("\n", ""):
            return True
        if el.get("autoText"):
            return True
    return False


def indent_level(prefix):
    tabs = prefix.count("\t")
    spaces = len(prefix.replace("\t", ""))
    return tabs + (spaces // 2)


def parse_structured_lines(raw_text, allow_bullets=True):
    """Parse plain or Markdown-indented lines into (insert_text, bullet_ranges_utf16)."""
    lines = raw_text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    parsed = []
    for line in lines:
        if allow_bullets:
            match = BULLET_RE.match(line)
            if match:
                level = min(indent_level(match.group(1)), 8)
                parsed.append((level, match.group(2)))
                continue
        parsed.append((None, line))

    chunks = []
    bullet_ranges = []
    offset = 0
    for idx, (level, content) in enumerate(parsed):
        line_str = ("\t" * level + content) if level is not None else content
        if idx < len(parsed) - 1:
            line_str += "\n"
        start = offset
        end = start + utf16_length(line_str)
        if level is not None:
            bullet_ranges.append((start, end))
        chunks.append(line_str)
        offset = end

    merged_bullets = []
    for start, end in bullet_ranges:
        if merged_bullets and merged_bullets[-1][1] == start:
            merged_bullets[-1] = (merged_bullets[-1][0], end)
        else:
            merged_bullets.append((start, end))
    return "".join(chunks), merged_bullets, parsed


def build_structured_text_requests(object_id, raw_text, existing_has_text, allow_bullets=True):
    insert_text, bullet_ranges, parsed = parse_structured_lines(raw_text, allow_bullets=allow_bullets)
    requests = []
    if existing_has_text:
        requests.append({"deleteText": {"objectId": object_id, "textRange": {"type": "ALL"}}})
    if insert_text:
        requests.append({"insertText": {"objectId": object_id, "insertionIndex": 0, "text": insert_text}})
        requests.append({"deleteParagraphBullets": {"objectId": object_id, "textRange": {"type": "ALL"}}})
        # Apply bullets in reverse document order so stripping leading tab prefixes leaves earlier UTF-16 offsets valid.
        for start, end in reversed(bullet_ranges):
            if end > start:
                requests.append({
                    "createParagraphBullets": {
                        "objectId": object_id,
                        "textRange": {"type": "FIXED_RANGE", "startIndex": start, "endIndex": end},
                        "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE",
                    }
                })
    return requests, insert_text, parsed


def format_notes_display(notes_shape):
    lines = []
    for el in (notes_shape.get("text") or {}).get("textElements", []):
        if "paragraphMarker" in el:
            bullet = el["paragraphMarker"].get("bullet")
            level = bullet.get("nestingLevel", 0) if bullet is not None else None
            lines.append({"level": level, "text": ""})
        elif (el.get("textRun") or el.get("autoText")) and lines:
            part = el.get("textRun") or el.get("autoText")
            lines[-1]["text"] += part.get("content", "").replace("\x0b", "\n").rstrip("\n")
    rendered = []
    for row in lines:
        if not row["text"].strip():
            continue
        if row["level"] is not None:
            rendered.append("  " * row["level"] + "- " + row["text"])
        else:
            rendered.append(row["text"])
    return "\n".join(rendered) if rendered else "<empty>"


def speaker_notes_element(slide):
    notes_page = (slide.get("slideProperties") or {}).get("notesPage") or {}
    notes_id = (notes_page.get("notesProperties") or {}).get("speakerNotesObjectId")
    if not notes_id:
        raise ValueError("Slide does not expose a speakerNotesObjectId")
    shape = next((el.get("shape") or {} for el in notes_page.get("pageElements", []) if el.get("objectId") == notes_id), {})
    return notes_id, shape


def check_expect_and_revision(expected, fingerprint, live_revision, preview_revision):
    if expected is not None and expected != fingerprint:
        raise ValueError("Preview hash (--expect) does not match live preview; inspect before executing")
    if not live_revision or live_revision != preview_revision:
        raise ValueError("Presentation changed after preview (revision mismatch); re-run preview before executing")


def command_set_notes(args):
    pid = presentation_id_from(args)
    raw_notes = text_argument(args.text, args.file, "Speaker notes", allow_empty=True)
    token = access_token()
    pres = get_presentation(pid, token)
    slide = require_slide(pres, args.slide)
    notes_id, notes_shape = speaker_notes_element(slide)
    revision_id = pres.get("revisionId")
    current_display = format_notes_display(notes_shape)
    requests, insert_text, parsed = build_structured_text_requests(
        notes_id, raw_notes, shape_has_text(notes_shape), allow_bullets=True
    )
    preview_obj = {
        "presentation_id": pid,
        "revision": revision_id,
        "slide_number": args.slide,
        "slide_id": slide.get("objectId"),
        "speaker_notes_id": notes_id,
        "proposed_lines": parsed,
    }
    fingerprint = digest(json.dumps(preview_obj, sort_keys=True, ensure_ascii=False).encode("utf-8"))

    print("Google Slides set-notes plan:")
    print(f"Presentation: {pres.get('title', 'Untitled presentation')} ({pid})")
    print(f"Slide: {args.slide} ({slide.get('objectId')}) · speakerNotesObjectId: {notes_id}")
    print(f"Revision read: {revision_id or '<missing>'}")
    print("--- current notes ---")
    print(current_display)
    print("--- proposed lines ---")
    if not parsed:
        print("<empty>")
    else:
        for level, content in parsed:
            print(("  " * level + "- " + content) if level is not None else content)
    print("--- end plan ---")
    print(f"Preview SHA-256: {fingerprint}")

    if not args.execute:
        print("DRY RUN: no presentation edit applied. Re-run with --execute to update speaker notes in place.")
        return 0

    live = get_presentation(pid, token)
    check_expect_and_revision(args.expect, fingerprint, live.get("revisionId"), revision_id)
    live_slide = require_slide(live, args.slide)
    live_notes_id, live_notes_shape = speaker_notes_element(live_slide)
    live_requests, _, _ = build_structured_text_requests(
        live_notes_id, raw_notes, shape_has_text(live_notes_shape), allow_bullets=True
    )
    if not live_requests:
        print(f"Slide {args.slide} speaker notes already empty; no update required.")
        return 0
    batch_update(pid, token, live_requests, live.get("revisionId"))
    after = get_presentation(pid, token)
    _, after_shape = speaker_notes_element(require_slide(after, args.slide))
    print(f"Updated slide {args.slide} speaker notes in place on {pid} (revision {live.get('revisionId')} -> {after.get('revisionId')}).")
    print("--- verified notes ---")
    print(format_notes_display(after_shape))
    return 0


def walk_elements(elements, slide_number, slide_id):
    for raw in elements or []:
        if "elementGroup" in raw:
            yield from walk_elements(raw["elementGroup"].get("children", []), slide_number, slide_id)
        else:
            yield slide_number, slide_id, raw


def count_literal(haystack, needle, match_case):
    if not needle:
        return 0
    if match_case:
        return haystack.count(needle)
    return haystack.lower().count(needle.lower())


def count_matches_in_presentation(presentation, old_text, match_case, slide_number=None):
    slides = [require_slide(presentation, slide_number)] if slide_number is not None else presentation.get("slides", [])
    start_num = slide_number if slide_number is not None else 1
    total = 0
    per_slide = []
    for offset, slide in enumerate(slides):
        num = start_num if slide_number is not None else offset + 1
        sid = slide.get("objectId")
        slide_hits = 0
        for _, _, el in walk_elements(slide.get("pageElements", []), num, sid):
            if "shape" in el:
                slide_hits += count_literal(shape_text_string(el["shape"]), old_text, match_case)
            elif "table" in el:
                for row in el["table"].get("tableRows", []):
                    for cell in row.get("tableCells", []):
                        slide_hits += count_literal(shape_text_string({"text": cell.get("text")}), old_text, match_case)
        if slide_hits:
            per_slide.append((num, sid, slide_hits))
            total += slide_hits
    return total, per_slide


def find_element(presentation, object_id, kind_key, slide_number=None):
    matches = []
    slides = [require_slide(presentation, slide_number)] if slide_number is not None else presentation.get("slides", [])
    start_num = slide_number if slide_number is not None else 1
    for offset, slide in enumerate(slides):
        num = start_num if slide_number is not None else offset + 1
        sid = slide.get("objectId")
        for _, _, el in walk_elements(slide.get("pageElements", []), num, sid):
            if el.get("objectId") == object_id:
                if kind_key not in el:
                    raise ValueError(f"Element {object_id} on slide {num} is not a {kind_key}")
                matches.append((num, sid, el))
    if not matches:
        scope = f"slide {slide_number}" if slide_number is not None else "presentation"
        raise ValueError(f"No {kind_key} element with objectId {object_id} found in {scope}")
    if len(matches) != 1:
        raise ValueError(f"Expected one element matching {object_id}, found {len(matches)}")
    return matches[0]


def command_replace_text(args):
    pid = presentation_id_from(args)
    if args.object_id is not None and (args.old is not None or args.old_file is not None):
        raise ValueError("Specify either --object-id OR --old/--old-file, not both")
    if args.object_id is None and args.old is None and args.old_file is None:
        raise ValueError("Specify --old/--old-file or --object-id")

    token = access_token()
    pres = get_presentation(pid, token)
    revision_id = pres.get("revisionId")
    new_text = text_argument(args.new, args.new_file, "Replacement text", allow_empty=(args.object_id is not None))

    if args.object_id is not None:
        num, sid, el = find_element(pres, args.object_id, "shape", args.slide)
        shape = el["shape"]
        current_text = shape_text_string(shape).rstrip("\n") or "<empty>"
        requests, _, parsed = build_structured_text_requests(
            args.object_id, new_text, shape_has_text(shape), allow_bullets=bool(args.bullets)
        )
        preview_obj = {
            "mode": "shape",
            "presentation_id": pid,
            "revision": revision_id,
            "slide_number": num,
            "object_id": args.object_id,
            "bullets": bool(args.bullets),
            "new_text": new_text,
        }
        fingerprint = digest(json.dumps(preview_obj, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        print("Google Slides replace-text (shape) plan:")
        print(f"Presentation: {pres.get('title', 'Untitled presentation')} ({pid})")
        print(f"Slide: {num} ({sid}) · shape objectId: {args.object_id}")
        print(f"Revision read: {revision_id or '<missing>'}")
        print("--- current shape text ---")
        print(current_text)
        print("--- proposed shape text ---")
        print(new_text if new_text else "<empty>")
        print("--- end plan ---")
        print(f"Preview SHA-256: {fingerprint}")
        if not args.execute:
            print("DRY RUN: no slide text changed. Re-run with --execute to apply.")
            return 0
        live = get_presentation(pid, token)
        check_expect_and_revision(args.expect, fingerprint, live.get("revisionId"), revision_id)
        _, _, live_el = find_element(live, args.object_id, "shape", args.slide)
        live_requests, _, _ = build_structured_text_requests(
            args.object_id, new_text, shape_has_text(live_el["shape"]), allow_bullets=bool(args.bullets)
        )
        batch_update(pid, token, live_requests, live.get("revisionId"))
        after = get_presentation(pid, token)
        print(f"Replaced shape {args.object_id} text in place on {pid} (revision {live.get('revisionId')} -> {after.get('revisionId')}).")
        return 0

    old_text = text_argument(args.old, args.old_file, "Old text", allow_empty=False)
    total, per_slide = count_matches_in_presentation(pres, old_text, args.match_case, args.slide)
    if total == 0:
        scope = f"slide {args.slide}" if args.slide is not None else "presentation"
        raise ValueError(f"Old text was not found in {scope}; run `slides read` first to verify exact text")
    if total > 1 and not args.allow_multiple:
        raise ValueError(f"Old text matched {total} occurrences; pass --slide N or --allow-multiple to replace all matches")

    target_slide_id = require_slide(pres, args.slide).get("objectId") if args.slide is not None else None
    preview_obj = {
        "mode": "replace_all",
        "presentation_id": pid,
        "revision": revision_id,
        "slide_number": args.slide,
        "match_case": bool(args.match_case),
        "old_text": old_text,
        "new_text": new_text,
        "matches": total,
    }
    fingerprint = digest(json.dumps(preview_obj, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    print("Google Slides replace-text plan:")
    print(f"Presentation: {pres.get('title', 'Untitled presentation')} ({pid})")
    print(f"Scope: {'slide ' + str(args.slide) if args.slide is not None else 'all slides'} · matches: {total} ({per_slide})")
    print(f"Revision read: {revision_id or '<missing>'}")
    print(f"Old text: {old_text!r}")
    print(f"New text: {new_text!r}")
    print(f"Preview SHA-256: {fingerprint}")
    if not args.execute:
        print("DRY RUN: no slide text changed. Re-run with --execute to apply.")
        return 0

    live = get_presentation(pid, token)
    check_expect_and_revision(args.expect, fingerprint, live.get("revisionId"), revision_id)
    live_total, _ = count_matches_in_presentation(live, old_text, args.match_case, args.slide)
    if live_total != total:
        raise ValueError("Match count changed before execution; re-run preview")
    req = {
        "replaceAllText": {
            "containsText": {"text": old_text, "matchCase": bool(args.match_case)},
            "replaceText": new_text,
        }
    }
    if target_slide_id:
        req["replaceAllText"]["pageObjectIds"] = [target_slide_id]
    resp = batch_update(pid, token, [req], live.get("revisionId"))
    changed = (
        resp.get("replies", [{}])[0].get("replaceAllText", {}).get("occurrencesChanged")
    )
    after = get_presentation(pid, token)
    print(
        f"Replaced {changed if changed is not None else live_total} occurrence(s) in place on {pid} "
        f"(revision {live.get('revisionId')} -> {after.get('revisionId')})."
    )
    return 0


def image_dimensions(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return "png", *struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return "gif", *struct.unpack("<HH", data[6:10])
    if data.startswith(b"\xff\xd8"):
        stream = io.BytesIO(data[2:])
        while True:
            marker = stream.read(1)
            if not marker:
                break
            if marker != b"\xff":
                continue
            while marker == b"\xff":
                marker = stream.read(1)
            if not marker or marker in (b"\xd9", b"\xda"):
                break
            if marker == b"\x01" or 0xD0 <= marker[0] <= 0xD8:
                continue
            length = stream.read(2)
            if len(length) != 2:
                break
            size = struct.unpack(">H", length)[0]
            if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                head = stream.read(5)
                if len(head) == 5:
                    h, w = struct.unpack(">HH", head[1:])
                    return "jpg", w, h
                break
            if size < 2:
                break
            stream.seek(size - 2, 1)
    raise ValueError("Unsupported or malformed image; supply a valid PNG, JPEG, or GIF")


def read_regular_image(path):
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ValueError("Image source must be an explicit regular file, not a symlink")
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Image source must be a regular file")
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image source exceeds 20 MiB")
    ext, w, h = image_dimensions(data)
    if w <= 0 or h <= 0 or w * h > 25_000_000:
        raise ValueError("Image dimensions must be positive and at most 25 megapixels")
    return source.resolve(), data, ext, w, h


def check_private_drive_folder(folder, token):
    fields = "id,mimeType,trashed,driveId,ownedByMe,capabilities(canAddChildren),permissions(type,role,deleted)"
    result = api_json("GET", f"{DRIVE_API}/{urllib.parse.quote(folder)}?supportsAllDrives=true&fields={fields}", token)
    permissions = result.get("permissions")
    if (
        result.get("id") != folder
        or result.get("trashed")
        or result.get("driveId")
        or result.get("ownedByMe") is not True
        or result.get("mimeType") != "application/vnd.google-apps.folder"
        or not result.get("capabilities", {}).get("canAddChildren")
    ):
        raise ValueError("Temporary folder must be an owned, writable My Drive folder")
    if not isinstance(permissions, list) or len(permissions) != 1 or permissions[0].get("type") != "user" or permissions[0].get("role") != "owner" or permissions[0].get("deleted"):
        raise ValueError("Temporary folder must have owner-only sharing")


def carrier_docx_bytes(data, ext, width_px, height_px):
    buf = io.BytesIO()
    width_pt = 432.0
    height_pt = round(width_pt * height_px / width_px, 4)
    cx, cy = int(width_pt * 12700), int(height_pt * 12700)
    media_name = f"image1.{ext}"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/media/" + media_name, data)
        zf.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Default Extension="{ext}" ContentType="image/{"jpeg" if ext == "jpg" else ext}"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{media_name}"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<w:body><w:p><w:r><w:drawing><wp:inline>'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="1" name="Image 1"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="' + media_name + '"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
            '</w:body></w:document>',
        )
    return buf.getvalue()


def stage_image_via_carrier_doc(data, ext, width_px, height_px, folder, token):
    payload_docx = carrier_docx_bytes(data, ext, width_px, height_px)
    boundary = "slides-img-" + uuid.uuid4().hex
    meta = {"name": "Temporary Slides image stage " + uuid.uuid4().hex, "mimeType": "application/vnd.google-apps.document", "parents": [folder]}
    body = (
        ("--" + boundary + "\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" + json.dumps(meta)
         + "\r\n--" + boundary + "\r\nContent-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n").encode()
        + payload_docx
        + ("\r\n--" + boundary + "--\r\n").encode()
    )
    req = urllib.request.Request(
        f"https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true&fields=id,mimeType,parents",
        data=body,
        headers={"Authorization": "Bearer " + token, "Content-Type": "multipart/related; boundary=" + boundary},
        method="POST",
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
        created = json.load(resp)
    temp_id = created.get("id")
    if not temp_id or created.get("mimeType") != meta["mimeType"] or created.get("parents") != [folder]:
        raise RuntimeError("Temporary image stage response was unexpected; inspect temporary folder before retrying")
    return temp_id


def read_staged_content_uri(temp_id, token):
    doc = api_json("GET", f"{DOCS_API}/{urllib.parse.quote(temp_id)}?includeTabsContent=true", token)
    for obj in (doc.get("inlineObjects") or {}).values():
        uri = (((obj.get("inlineObjectProperties") or {}).get("embeddedObject") or {}).get("imageProperties") or {}).get("contentUri")
        if uri:
            return uri
    for tab in doc.get("tabs", []):
        for obj in ((tab.get("documentTab") or {}).get("inlineObjects") or {}).values():
            uri = (((obj.get("inlineObjectProperties") or {}).get("embeddedObject") or {}).get("imageProperties") or {}).get("contentUri")
            if uri:
                return uri
    raise RuntimeError("Temporary carrier Doc did not return an image contentUri")


def trash_drive_file(file_id, token):
    api_json("PATCH", f"{DRIVE_API}/{urllib.parse.quote(file_id)}?supportsAllDrives=true&fields=id,trashed", token, {"trashed": True})


def validate_https_image_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or len(url) > 2048:
        raise ValueError("Image URL must be an HTTPS URL <= 2048 characters without embedded credentials")
    return url


def command_replace_image(args):
    pid = presentation_id_from(args)
    if (args.image_file is None) == (args.image_url is None):
        raise ValueError("Specify exactly one of --image-file or --image-url")
    if args.image_file is not None and not args.temporary_folder:
        raise ValueError("--image-file requires --temporary-folder MY_DRIVE_FOLDER_ID")

    token = access_token()
    pres = get_presentation(pid, token)
    revision_id = pres.get("revisionId")
    slide_num, slide_id, el = find_element(pres, args.object_id, "image", args.slide)
    method = "CENTER_CROP" if args.center_crop else "CENTER_INSIDE"

    preview_obj = {
        "presentation_id": pid,
        "revision": revision_id,
        "slide_number": slide_num,
        "object_id": args.object_id,
        "method": method,
    }
    staged = None
    if args.image_file is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", args.temporary_folder):
            raise ValueError("Invalid Drive temporary folder ID")
        if os.environ.get("GOOGLE_SLIDES_IMAGE_IMPORT_ENABLED") != "true":
            raise ValueError("Local image replacement requires drive.write_enabled=true on this account")
        source_path, data, ext, w, h = read_regular_image(args.image_file)
        check_private_drive_folder(args.temporary_folder, token)
        src_sha = digest(data)
        preview_obj.update({"source_file": str(source_path), "sha256": src_sha, "format": ext, "pixels": f"{w}x{h}", "temporary_folder": args.temporary_folder})
        staged = (source_path, data, ext, w, h, src_sha)
    else:
        url = validate_https_image_url(args.image_url)
        preview_obj["image_url"] = url

    fingerprint = digest(json.dumps(preview_obj, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    print("Google Slides replace-image plan:")
    print(f"Presentation: {pres.get('title', 'Untitled presentation')} ({pid})")
    print(f"Slide: {slide_num} ({slide_id}) · image objectId: {args.object_id}")
    print(f"Method: {method} · revision read: {revision_id or '<missing>'}")
    if staged:
        print(f"Source file: {staged[0]} ({staged[2]} {staged[3]}x{staged[4]}, sha256={staged[5]})")
        print(f"Temporary private folder: {args.temporary_folder}")
    else:
        print(f"Image URL: {args.image_url}")
    print(f"Preview SHA-256: {fingerprint}")

    if not args.execute:
        print("DRY RUN: no image replaced or temporary file uploaded. Re-run with --expect PREVIEW_SHA256 --execute.")
        return 0
    if not args.expect:
        raise ValueError("Executing replace-image requires --expect PREVIEW_SHA256 from preview")

    live = get_presentation(pid, token)
    check_expect_and_revision(args.expect, fingerprint, live.get("revisionId"), revision_id)
    find_element(live, args.object_id, "image", args.slide)

    temp_id = None
    cleanup_error = None
    try:
        if staged:
            _, fresh_data, ext, w, h = read_regular_image(args.image_file)
            if digest(fresh_data) != src_sha:
                raise ValueError("Source image changed after preview; re-run preview")
            temp_id = stage_image_via_carrier_doc(fresh_data, ext, w, h, args.temporary_folder, token)
            image_url = read_staged_content_uri(temp_id, token)
        else:
            image_url = args.image_url

        req = {"replaceImage": {"imageObjectId": args.object_id, "url": image_url, "imageReplaceMethod": method}}
        batch_update(pid, token, [req], live.get("revisionId"))
    finally:
        if temp_id:
            try:
                trash_drive_file(temp_id, token)
            except Exception as exc:
                cleanup_error = str(exc)

    after = get_presentation(pid, token)
    find_element(after, args.object_id, "image", slide_num)
    if cleanup_error:
        raise RuntimeError(f"Replaced image in place, but cleanup of temporary file {temp_id} failed: {cleanup_error}")
    print(f"Replaced image {args.object_id} on slide {slide_num} in place on {pid} (revision {live.get('revisionId')} -> {after.get('revisionId')}).")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="Edit existing Google Slides presentations in place via Slides API batchUpdate.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_notes = sub.add_parser("set-notes", help="Replace speaker notes on one slide in place (supports indented bullet hierarchies)")
    p_notes.add_argument("--presentation-id", required=True)
    p_notes.add_argument("--slide", type=int, required=True)
    grp_n = p_notes.add_mutually_exclusive_group(required=True)
    grp_n.add_argument("--text")
    grp_n.add_argument("--file")
    p_notes.add_argument("--expect")
    p_notes.add_argument("--execute", action="store_true")
    p_notes.set_defaults(func=command_set_notes)

    p_text = sub.add_parser("replace-text", help="Replace matched text across slides/slide or overwrite a specific shape's text and bullets")
    p_text.add_argument("--presentation-id", required=True)
    p_text.add_argument("--slide", type=int)
    p_text.add_argument("--object-id")
    p_text.add_argument("--old")
    p_text.add_argument("--old-file")
    p_text.add_argument("--new")
    p_text.add_argument("--new-file")
    p_text.add_argument("--match-case", action="store_true")
    p_text.add_argument("--allow-multiple", action="store_true")
    p_text.add_argument("--bullets", action="store_true")
    p_text.add_argument("--expect")
    p_text.add_argument("--execute", action="store_true")
    p_text.set_defaults(func=command_replace_text)

    p_img = sub.add_parser("replace-image", help="Replace an existing image element in place from a local image file or HTTPS URL")
    p_img.add_argument("--presentation-id", required=True)
    p_img.add_argument("--object-id", required=True)
    p_img.add_argument("--slide", type=int)
    p_img.add_argument("--image-file")
    p_img.add_argument("--temporary-folder")
    p_img.add_argument("--image-url")
    p_img.add_argument("--center-crop", action="store_true")
    p_img.add_argument("--expect")
    p_img.add_argument("--execute", action="store_true")
    p_img.set_defaults(func=command_replace_image)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
