"""Offline MIME helpers for bounded Gmail attachments and manually sent drafts."""
import argparse
import base64
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses
import hashlib
from html import escape as html_escape
from html.parser import HTMLParser
import json
import mimetypes
from pathlib import Path
import re
import sys


def load(path):
    return json.loads(Path(path).read_text())


def decode(data):
    if not isinstance(data, str) or not re.fullmatch(r"[A-Za-z0-9_-]*={0,2}", data):
        raise ValueError("Invalid attachment base64url data; existing output was preserved")
    return base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)


def message(path, expected):
    item = load(path)
    if item.get("id") != expected or not isinstance(item.get("payload"), dict) or item.get("error"):
        raise ValueError("Message response did not match the exact requested message ID")
    return item


def walk(part):
    yield part
    for child in part.get("parts", []):
        yield from walk(child)


def attachments(item):
    result = []
    seen = set()
    for part in walk(item["payload"]):
        body = part.get("body", {})
        headers = {x["name"].lower(): x["value"] for x in part.get("headers", [])}
        disposition = headers.get("content-disposition", "").split(";", 1)[0].lower()
        if not (part.get("filename") or body.get("attachmentId") or disposition == "attachment"):
            continue
        part_id = part.get("partId") or "root"
        if part_id in seen:
            raise ValueError("Ambiguous attachment part IDs; no attachment was selected")
        seen.add(part_id)
        result.append({"partId": part_id, "filename": part.get("filename", ""), "mimeType": part.get("mimeType", "application/octet-stream"), "size": body.get("size"), "attachmentId": body.get("attachmentId"), "disposition": disposition, "body": body})
    return result


def selected(item, part_id):
    matches = [x for x in attachments(item) if x["partId"] == part_id]
    if len(matches) != 1:
        raise ValueError("No unique attachment with that --part; run gmail attachments for this message")
    return matches[0]


def header(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Mail headers must not contain control characters")
    return value


def addresses(values):
    result = []
    for value in values:
        header(value)
        parsed = getaddresses([value])
        if not parsed or any(not re.fullmatch(r"[^\s<>@,;]+@[^\s<>@,;]+", address) for _, address in parsed):
            raise ValueError("Supply explicit valid recipient email addresses")
        result.extend(address for _, address in parsed)
    return result


ALLOWED_HTML_TAGS = {"p", "br", "ul", "ol", "li", "strong", "b", "em", "i", "code", "pre", "blockquote", "a"}
SKIP_HTML_CONTENT = {"script", "style"}


class _SafeEmailHtmlSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in SKIP_HTML_CONTENT:
            self.skip_depth += 1
            return
        if self.skip_depth or tag not in ALLOWED_HTML_TAGS:
            return
        if tag == "a":
            href = next((v for k, v in attrs if k.lower() == "href" and v), "")
            if not re.match(r"^(?:https?://|mailto:)", href, re.I):
                raise ValueError("HTML draft links must use https://, http://, or mailto:")
            self.out.append(f'<a href="{html_escape(href, quote=True)}">')
        else:
            self.out.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if not self.skip_depth and tag == "br":
            self.out.append("<br>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in SKIP_HTML_CONTENT and self.skip_depth:
            self.skip_depth -= 1
            return
        if not self.skip_depth and tag in ALLOWED_HTML_TAGS and tag != "br":
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip_depth:
            self.out.append(html_escape(data, quote=False))

    def handle_entityref(self, name):
        if not self.skip_depth:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip_depth:
            self.out.append(f"&#{name};")


def sanitize_email_html(raw_html):
    parser = _SafeEmailHtmlSanitizer()
    parser.feed(raw_html)
    parser.close()
    cleaned = "".join(parser.out).strip()
    if not cleaned:
        raise ValueError("Supplied --body-html-file produced empty HTML content")
    return cleaned


FONT_NAME = r"[\w][\w -]{0,79}|-[\w][\w -]{0,78}"
CSS_LENGTH = r"(?:\d{1,3}(?:\.\d{1,4})?|\.\d{1,4})(?:px|pt|em|rem|%)"
CSS_COLOR = r"(?:[a-zA-Z]{3,24}|\#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})|rgba?\([0-9.,% ]{3,44}\))"
SIGNATURE_STYLES = {
    "color": CSS_COLOR,
    "background-color": CSS_COLOR,
    "font-size": CSS_LENGTH + r"|(?:xx-small|x-small|small|medium|large|x-large|xx-large)",
    "font-weight": r"normal|bold|[1-9]\d{0,2}|1000",
    "font-style": r"normal|italic|oblique",
    "letter-spacing": rf"normal|0|-?{CSS_LENGTH}",
    "line-height": rf"normal|[0-9](?:\.\d{{1,4}})?|{CSS_LENGTH}",
    "text-decoration": r"none|underline|overline|line-through",
    "text-decoration-line": r"none|underline|overline|line-through",
    "text-align": r"left|center|right|start|end",
}
for side in ("top", "bottom", "left", "right"):
    SIGNATURE_STYLES[f"margin-{side}"] = f"0|{CSS_LENGTH}"
    SIGNATURE_STYLES[f"padding-{side}"] = f"0|{CSS_LENGTH}"
    SIGNATURE_STYLES[f"border-{side}"] = rf"{CSS_LENGTH}\s+solid\s+{CSS_COLOR}"


def font_family(value):
    names = [family.strip() for family in value.split(",")]
    return len(names) <= 12 and all(
        re.fullmatch(FONT_NAME, name[1:-1] if len(name) > 1 and name[0] in ("'", '"') and name[-1] == name[0] else name)
        for name in names
    )


def signature_style(style):
    declarations = {}
    for raw in style.split(";"):
        if not raw.strip():
            continue
        key, sep, val = raw.partition(":")
        key, val = key.strip().lower(), val.strip()
        pattern = SIGNATURE_STYLES.get(key)
        valid = font_family(val) if key == "font-family" else pattern and re.fullmatch(pattern, val, re.I)
        if not sep or not valid or key in declarations:
            raise ValueError(f"Unsupported or duplicate Gmail signature style: {key}")
        declarations[key] = val
    return "; ".join(f"{key}: {val}" for key, val in declarations.items())


class _SignatureHtml(HTMLParser):
    tags = ALLOWED_HTML_TAGS | {"div", "span", "u", "font"}
    block = {"p", "div", "li", "ol", "ul", "blockquote", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html = []
        self.text = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags or len(dict(attrs)) != len(attrs):
            raise ValueError("Unsupported tag or duplicate attribute in Gmail signature")
        kept = []
        for key, value in attrs:
            value = value or ""
            if key == "style":
                value = signature_style(value)
            elif key == "href" and tag == "a" and re.match(r"^(?:https?://|mailto:)", value, re.I) and not re.search(r"[\x00-\x1f\x7f]", value):
                pass
            elif key == "dir" and value in ("ltr", "rtl", "auto"):
                pass
            elif tag == "font" and (
                (key == "face" and font_family(value)) or
                (key == "size" and re.fullmatch(r"[1-7]", value)) or
                (key == "color" and re.fullmatch(CSS_COLOR, value))
            ):
                pass
            elif key in ("class", "data-smartmail") and value == "gmail_signature":
                continue
            elif key == "target" and tag == "a" and value == "_blank":
                continue
            else:
                raise ValueError(f"Unsupported Gmail signature attribute: {key}")
            kept.append(f' {key}="{html_escape(value, quote=True)}"')
        self.html.append(f"<{tag}{''.join(kept)}>")
        if tag == "br" or tag in self.block:
            self.text.append("\n")
        if tag != "br":
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("Gmail signature tags must be balanced")
        self.html.append(f"</{tag}>")
        if tag in self.block:
            self.text.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag != "br":
            self.handle_endtag(tag)

    def handle_data(self, data):
        self.html.append(html_escape(data, quote=False))
        self.text.append(data)

    def handle_decl(self, data):
        raise ValueError("Use an HTML signature fragment without document declarations")


def signature_parts(args, sender):
    if args.saved_signature_response:
        source = load(args.saved_signature_response)
        if source.get("verificationStatus", "accepted") != "accepted":
            raise ValueError("The Gmail Send-As address is not verified")
        account, raw = source.get("sendAsEmail"), source.get("signature")
    else:
        source = load(args.signature_file)
        if set(source) != {"account", "format", "content"} or source["format"] != "html":
            raise ValueError("Use a private signature JSON file with account, format html, and content")
        account, raw = source["account"], source["content"]
    if not isinstance(account, str) or account.casefold() != sender.casefold():
        raise ValueError("Gmail signature account differs from the exact From address")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 10000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", raw):
        raise ValueError("The selected Gmail signature is empty or exceeds the supported fragment limits")
    fragment = _SignatureHtml()
    fragment.feed(raw)
    fragment.close()
    plain = "\n".join(line.strip() for line in "".join(fragment.text).splitlines() if line.strip())
    if fragment.stack or not plain:
        raise ValueError("Use a balanced Gmail signature with visible text")
    return plain, "".join(fragment.html)


def snapshot(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    headers = {name: str(msg.get(name, "")) for name in ["From", "To", "Cc", "Bcc", "Subject", "In-Reply-To", "References"]}
    files = [{"filename": part.get_filename(), "type": part.get_content_type(), "sha256": hashlib.sha256(part.get_payload(decode=True)).hexdigest()} for part in msg.iter_attachments()]
    plain = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))
    return {
        "headers": headers,
        "body": plain.get_content().replace("\r\n", "\n") if plain else None,
        "html": html_part.get_content().replace("\r\n", "\n") if html_part else None,
        "attachments": files,
    }


def draft(args):
    sender = addresses([args.sender])
    if len(sender) != 1:
        raise ValueError("Configured account email must be one email address")
    from_header = addresses([args.from_email]) if args.from_email else sender
    if len(from_header) != 1:
        raise ValueError("--from must be one valid email address")
    to = addresses(args.to)
    if not to:
        raise ValueError("At least one explicit --to recipient is required")
    msg = EmailMessage()
    msg["From"] = from_header[0]
    msg["To"] = ", ".join(to)
    for name, values in [("Cc", args.cc), ("Bcc", args.bcc)]:
        resolved = addresses(values)
        if resolved:
            msg[name] = ", ".join(resolved)
    thread = None
    subject = args.subject
    if args.reply_source:
        source = message(args.reply_source, args.reply_message)
        source_headers = {x["name"].lower(): x["value"] for x in source["payload"].get("headers", [])}
        original_subject = source_headers.get("subject", "")
        message_id = source_headers.get("message-id", "")
        if not source.get("threadId") or not re.fullmatch(r"<[^\s<>]+@[^\s<>]+>", message_id):
            raise ValueError("Reply source lacks a valid thread or Message-ID; create an unthreaded draft explicitly instead")
        if subject and re.sub(r"^(re:\s*)+", "", subject, flags=re.I) != re.sub(r"^(re:\s*)+", "", original_subject, flags=re.I):
            raise ValueError("Reply subject must match the source subject")
        subject = subject or (original_subject if original_subject.lower().startswith("re:") else "Re: " + original_subject)
        msg["In-Reply-To"] = header(message_id)
        msg["References"] = header((source_headers.get("references", "") + " " + message_id).strip())
        thread = source["threadId"]
    if not subject:
        raise ValueError("A --subject is required for a new draft")
    msg["Subject"] = header(subject)
    body = Path(args.body_file).read_text(encoding="utf-8")
    html_body = None
    if args.body_html_file:
        html_body = sanitize_email_html(Path(args.body_html_file).read_text(encoding="utf-8"))
    if args.signature_file or args.saved_signature_response:
        plain, styled = signature_parts(args, from_header[0])
        if body.rstrip().endswith(plain):
            raise ValueError("The draft body already ends with the supplied signature")
        if html_body is None:
            html_body = "".join("<p>" + "<br>".join(html_escape(line) for line in paragraph.splitlines()) + "</p>"
                                for paragraph in body.split("\n\n") if paragraph.strip())
        body = f"{body.rstrip()}\n\n{plain}\n"
        html_body += f"<div><br>{styled}</div>"
    msg.set_content(body)
    if html_body is not None:
        msg.add_alternative(html_body, subtype="html")
    for filename in args.attach:
        path = Path(filename)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        main, sub = mime.split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=main, subtype=sub, filename=header(path.name))
    raw = msg.as_bytes(policy=policy.SMTP)
    request = {"message": {"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")}}
    if thread:
        request["message"]["threadId"] = thread
    Path(args.request).write_text(json.dumps(request))
    Path(args.expected).write_text(json.dumps(snapshot(raw)))
    print(json.dumps({"from": from_header[0], "to": to, "cc": addresses(args.cc), "bcc": addresses(args.bcc), "subject": subject, "threadId": thread, "body": body, "html": html_body, "attachments": [str(Path(x)) for x in args.attach]}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ["attachments", "select", "decode"]:
        p = sub.add_parser(command)
        p.add_argument("message_file")
        p.add_argument("message_id")
        if command != "attachments":
            p.add_argument("part_id")
        if command == "decode":
            p.add_argument("body_file")
            p.add_argument("output")
    p = sub.add_parser("draft")
    for name in ["sender", "body-file", "request", "expected"]:
        p.add_argument("--" + name, required=True)
    p.add_argument("--from-email")
    p.add_argument("--body-html-file")
    signature_source = p.add_mutually_exclusive_group()
    signature_source.add_argument("--signature-file")
    signature_source.add_argument("--saved-signature-response")
    for name in ["to", "cc", "bcc", "attach"]:
        p.add_argument("--" + name, action="append", default=[])
    p.add_argument("--subject")
    p.add_argument("--reply-source")
    p.add_argument("--reply-message")
    p = sub.add_parser("verify-draft")
    p.add_argument("readback")
    p.add_argument("expected")
    p.add_argument("draft_id")
    p.add_argument("message_id")
    p.add_argument("thread_id")
    args = parser.parse_args()
    if args.command == "draft":
        return draft(args)
    if args.command == "verify-draft":
        value = load(args.readback)
        msg = value.get("message", {})
        if value.get("id") != args.draft_id or msg.get("id") != args.message_id or "DRAFT" not in msg.get("labelIds", []) or "SENT" in msg.get("labelIds", []):
            raise ValueError("Draft identity or DRAFT label was not confirmed")
        if args.thread_id and msg.get("threadId") != args.thread_id:
            raise ValueError("Draft reply thread did not match")
        if snapshot(decode(msg.get("raw"))) != load(args.expected):
            raise ValueError("Draft recipients, subject, body, reply headers or attachments differ from the preview")
        return
    item = message(args.message_file, args.message_id)
    if args.command == "attachments":
        print(json.dumps([{k: v for k, v in x.items() if k != "body"} for x in attachments(item)], indent=2))
    elif args.command == "select":
        print(json.dumps(selected(item, args.part_id)))
    else:
        part = selected(item, args.part_id)
        body = load(args.body_file)
        data = decode(body.get("data"))
        if body.get("size") != len(data) or part.get("size") != len(data):
            raise ValueError("Attachment byte count did not match the message; existing output was preserved")
        Path(args.output).write_bytes(data)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
