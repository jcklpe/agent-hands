#!/usr/bin/env bash
set -eu
SKILL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$SKILL/../setup-google-services/scripts/client.sh"
source "$SKILL/scripts/operations.sh"
source "$SKILL/scripts/content.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export GOOGLE_PYTHON="${GOOGLE_PYTHON:-python3}" GOOGLE_GMAIL_AUDIT_LOG="$WORK/audit.jsonl"
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
expect_fail() { if "$@" > "$WORK/out" 2> "$WORK/err"; then fail "unexpected success: $*"; fi; }
_gmail_require_enabled() { [ "$1" = example ]; }
_google_account_email() { printf 'person@example.com'; }
printf 'hello\000\377' > "$WORK/source.bin"
printf 'Hello there,\nPlease review this draft.\n' > "$WORK/body.txt"
"$GOOGLE_PYTHON" - "$WORK" <<'PY'
import base64,json,sys
from pathlib import Path
p=Path(sys.argv[1]); data=base64.urlsafe_b64encode((p/'source.bin').read_bytes()).decode()
(p/'message.json').write_text(json.dumps({'id':'m1','threadId':'t1','payload':{'headers':[{'name':'Subject','value':'Agreement'},{'name':'Message-ID','value':'<original@example.com>'}],'parts':[{'partId':'1','filename':'../../unsafe.bin','mimeType':'application/octet-stream','body':{'size':7,'attachmentId':'external'}},{'partId':'2','filename':'inline.bin','body':{'size':7,'data':data}}]}}))
(p/'external.json').write_text(json.dumps({'size':7,'data':data}))
PY
_gmail_get() {
    printf '%s\n' "$2" >> "$WORK/reads"
    case "$2" in
        */messages/m1) cat "$WORK/message.json" ;;
        */attachments/external) cat "$WORK/external.json" ;;
        */profile) printf '{"emailAddress":"%s"}' "${PROFILE_EMAIL:-person@example.com}" ;;
        */settings/sendAs/alias%40example.org)
            jq -cn --arg address "${SAVED_FROM:-alias@example.org}" --arg signature "$(cat "$WORK/signature.html")" \
                '{sendAsEmail:$address,verificationStatus:"accepted",signature:$signature}' ;;
        */drafts/d1)
            [ "${FAIL_READBACK:-0}" = 0 ] || return 1
            jq --arg id "${READBACK_ID:-d1}" --arg message "${READBACK_MESSAGE:-md1}" --arg thread "${READBACK_THREAD:-${CREATED_THREAD:-t1}}" --arg tamper "${TAMPER_READBACK:-}" '{id:$id,message:{id:$message,threadId:$thread,labelIds:(["DRAFT"] + (if $tamper == "sent" then ["SENT"] else [] end)),raw:(if $tamper == "body" then "U3ViamVjdDogV3JvbmdcclxuXHJcbkNoYW5nZWQ" else .message.raw end)}}' "$WORK/draft-request.json" ;;
        *) return 1 ;;
    esac
}
_gmail_send() {
    [ "$1:$3" = "POST:${_GMAIL_API}/drafts" ] || fail 'unexpected write endpoint'
    printf '%s' "$4" > "$WORK/draft-request.json"
    printf 'created\n' >> "$WORK/writes"
    jq -cn --arg thread "${CREATED_THREAD:-t1}" '{id:"d1",message:{id:"md1",threadId:$thread}}'
}
_gmail_attachments example --message m1 --json > "$WORK/list.json"
jq -e 'length == 2 and .[0].filename == "../../unsafe.bin"' "$WORK/list.json" >/dev/null || fail 'attachment listing preserves metadata'
_gmail_download_attachment example --message m1 --part 1 --output "$WORK/external.bin"
cmp "$WORK/source.bin" "$WORK/external.bin" || fail 'external binary bytes differ'
_gmail_download_attachment example --message m1 --part 2 --output "$WORK/inline.bin"
cmp "$WORK/source.bin" "$WORK/inline.bin" || fail 'embedded binary bytes differ'
[ "$(stat -f %Lp "$WORK/external.bin" 2>/dev/null || stat -c %a "$WORK/external.bin")" = 600 ] || fail 'attachment output permissions'
expect_fail _gmail_download_attachment example --message m1 --part 1 --output "$WORK/external.bin"
expect_fail _gmail_download_attachment example --message m1 --part missing --output "$WORK/missing.bin"
[ ! -e "$WORK/missing.bin" ] || fail 'missing attachment created output'
ln -s "$WORK/source.bin" "$WORK/link.bin"
expect_fail _gmail_download_attachment example --message m1 --part 1 --output "$WORK/link.bin" --overwrite
printf '{"size":7,"data":"!!!"}' > "$WORK/external.json"
expect_fail _gmail_download_attachment example --message m1 --part 1 --output "$WORK/external.bin" --overwrite
cmp "$WORK/source.bin" "$WORK/external.bin" || fail 'failed decode replaced previous output'
printf '{"size":2,"data":"aGk"}' > "$WORK/external.json"
expect_fail _gmail_download_attachment example --message m1 --part 1 --output "$WORK/wrongsize.bin"
[ ! -e "$WORK/wrongsize.bin" ] || fail 'wrong-size response created output'

_gmail_create_draft example --to recipient@example.com --body-file "$WORK/body.txt" --reply-to-message m1 --attach "$WORK/source.bin" > "$WORK/preview"
grep -F 'DRY RUN' "$WORK/preview" >/dev/null || fail 'draft preview missing'
[ ! -e "$WORK/writes" ] || fail 'preview wrote remotely'
expect_fail _gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute
grep -F -- '--allow-draft-write' "$WORK/err" >/dev/null || fail 'action-time opt-in remedy missing'
[ ! -e "$WORK/writes" ] || fail 'missing opt-in wrote remotely'
PROFILE_EMAIL=other@example.com
expect_fail _gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write
[ ! -e "$WORK/writes" ] || fail 'wrong mailbox wrote remotely'
unset PROFILE_EMAIL
expect_fail _gmail_create_draft example --to $'recipient@example.com\r\nBcc: other@example.com' --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write
[ ! -e "$WORK/writes" ] || fail 'header injection wrote remotely'
expect_fail _gmail_create_draft example --to recipient@example.com --subject Wrong --body-file "$WORK/body.txt" --reply-to-message m1 --execute --allow-draft-write
_gmail_create_draft example --to recipient@example.com --cc cc@example.com --bcc bcc@example.com --body-file "$WORK/body.txt" --reply-to-message m1 --attach "$WORK/source.bin" --execute --allow-draft-write > "$WORK/created"
grep -F 'content confirmed by readback' "$WORK/created" >/dev/null || fail 'draft readback missing'
grep -Fx 'Review: https://mail.google.com/mail/u/?authuser=person%40example.com#drafts/t1' "$WORK/created" >/dev/null || fail 'draft review link must use encoded account and returned thread ID'
grep -Fx 'Drafts folder: https://mail.google.com/mail/u/?authuser=person%40example.com#drafts' "$WORK/created" >/dev/null || fail 'draft folder fallback missing'
"$GOOGLE_PYTHON" - "$WORK/draft-request.json" <<'PY'
import base64,json,sys
from email import policy
from email.parser import BytesParser
r=json.load(open(sys.argv[1])); raw=r['message']['raw']; m=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
assert r['message']['threadId']=='t1'
assert m['In-Reply-To']=='<original@example.com>'
assert m['Subject']=='Re: Agreement'
assert len(list(m.iter_attachments()))==1
PY
jq -e '.action == "create-draft" and .verified' "$GOOGLE_GMAIL_AUDIT_LOG" >/dev/null || fail 'private draft audit missing'
FAIL_READBACK=1
expect_fail _gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write
grep -F 'Do not create it again' "$WORK/err" >/dev/null || fail 'uncertain outcome recovery missing'
[ "$(wc -l < "$WORK/writes" | tr -d ' ')" = 2 ] || fail 'draft creation was retried'
unset FAIL_READBACK

##- New drafts have no reply headers/thread request; links use the server-returned thread.
CREATED_THREAD=t-new
_gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write > "$WORK/new-draft"
jq -e '.message | has("threadId") | not' "$WORK/draft-request.json" >/dev/null || fail 'new draft inherited a reply thread'
grep -Fx 'Review: https://mail.google.com/mail/u/?authuser=person%40example.com#drafts/t-new' "$WORK/new-draft" >/dev/null || fail 'new draft link ignored returned thread ID'
unset CREATED_THREAD

##- HTML draft bodies build multipart/alternative MIME with sanitized links and optional From alias.
cat > "$WORK/body.html" <<'HTML'
<p>Hello <a href="https://example.org/docs" onclick="evil()">docs</a>.</p>
<ul><li>First</li><li>Second</li></ul>
<script>alert('xss')</script>
HTML
CREATED_THREAD=t-html
_gmail_create_draft example --to recipient@example.com --from alias@example.org --subject 'HTML Review' --body-file "$WORK/body.txt" --body-html-file "$WORK/body.html" --execute --allow-draft-write > "$WORK/html-draft"
grep -Fx 'Review: https://mail.google.com/mail/u/?authuser=person%40example.com#drafts/t-html' "$WORK/html-draft" >/dev/null || fail 'HTML draft link missing'
"$GOOGLE_PYTHON" - "$WORK/draft-request.json" <<'PY'
import base64, email, json, sys
raw = json.loads(open(sys.argv[1]).read())['message']['raw']
msg = email.message_from_bytes(base64.urlsafe_b64decode(raw + '==='))
assert msg['From'] == 'alias@example.org', msg['From']
assert msg.get_content_type() == 'multipart/alternative', msg.get_content_type()
parts = {p.get_content_type(): p.get_payload(decode=True).decode() for p in msg.get_payload()}
assert 'text/plain' in parts and 'text/html' in parts, parts.keys()
html = parts['text/html']
assert 'href="https://example.org/docs"' in html, html
assert 'onclick' not in html and '<script' not in html and "alert('xss')" not in html, html
assert '<ul><li>First</li><li>Second</li></ul>' in html, html
PY
unset CREATED_THREAD
printf '<p><a href="javascript:alert(1)">bad</a></p>\n' > "$WORK/bad.html"
expect_fail _gmail_create_draft example --to recipient@example.com --subject 'Bad HTML' --body-file "$WORK/body.txt" --body-html-file "$WORK/bad.html"
grep -F 'https://, http://, or mailto:' "$WORK/err" >/dev/null || fail 'unsafe HTML scheme error missing'

##- The exact Send-As signature retains mixed typography and has a plain-text alternative.
cat > "$WORK/signature.html" <<'HTML'
<div dir="ltr" class="gmail_signature" data-smartmail="gmail_signature"><div style="font-size:9.75pt;color:rgb(0,0,255)"><b>______</b></div><div><span style="font-family:Arial,Helvetica,sans-serif"><b>Sam</b> Becker</span> <span style="font-family:&quot;Arial Narrow&quot;,sans-serif;font-size:12.8px">Program</span><br><font face="monospace" size="2">ID 42</font><br><a href="https://example.org" target="_blank"><u>Website</u></a></div></div>
HTML
jq -Rs '{account:"alias@example.org",format:"html",content:.}' "$WORK/signature.html" > "$WORK/signature.json"
CREATED_THREAD=t-signature
_gmail_create_draft example --to recipient@example.com --from alias@example.org --subject 'Styled signature' --body-file "$WORK/body.txt" --use-saved-signature --execute --allow-draft-write > "$WORK/styled-draft"
grep -F 'content confirmed by readback' "$WORK/styled-draft" >/dev/null || fail 'styled signature readback missing'
"$GOOGLE_PYTHON" - "$WORK/draft-request.json" <<'PY'
import base64, json, sys
from email import policy
from email.parser import BytesParser

raw = json.load(open(sys.argv[1]))["message"]["raw"]
message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw + "==="))
html = message.get_body(preferencelist=("html",)).get_content()
plain = message.get_body(preferencelist=("plain",)).get_content().replace("\r\n", "\n")
assert "<b>Sam</b> Becker" in html and "color: rgb(0,0,255)" in html
assert 'font-family: &quot;Arial Narrow&quot;,sans-serif; font-size: 12.8px' in html
assert '<font face="monospace" size="2">ID 42</font>' in html
assert '<a href="https://example.org"><u>Website</u></a>' in html
assert "Sam Becker Program\nID 42\nWebsite" in plain
PY
"$GOOGLE_PYTHON" - "$WORK" "$SKILL/scripts" <<'PY'
import base64, json, sys
from email import policy
from email.parser import BytesParser
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from content import snapshot

path = Path(sys.argv[1])
raw = json.loads((path / "draft-request.json").read_text())["message"]["raw"]
original = base64.urlsafe_b64decode(raw + "===")
message = BytesParser(policy=policy.default).parsebytes(original)
part = message.get_body(preferencelist=("html",))
part.set_content(part.get_content().replace("Arial Narrow", "Arial"), subtype="html")
altered = base64.urlsafe_b64encode(message.as_bytes(policy=policy.SMTP)).decode()
(path / "signature-expected.json").write_text(json.dumps(snapshot(original)))
(path / "signature-tampered.json").write_text(json.dumps({
    "id": "d1", "message": {"id": "md1", "threadId": "t-signature", "labelIds": ["DRAFT"], "raw": altered},
}))
PY
expect_fail _gmail_content_helper verify-draft "$WORK/signature-tampered.json" "$WORK/signature-expected.json" d1 md1 t-signature
grep -F 'differ from the preview' "$WORK/err" >/dev/null || fail 'altered signature font escaped readback'
_gmail_create_draft example --to recipient@example.com --from alias@example.org --subject 'Local signature' --body-file "$WORK/body.txt" --signature-file "$WORK/signature.json" > "$WORK/local-preview"
grep -F 'DRY RUN' "$WORK/local-preview" >/dev/null || fail 'local signature preview missing'
write_count="$(wc -l < "$WORK/writes")"
expect_fail _gmail_create_draft example --to recipient@example.com --subject 'Different From' --body-file "$WORK/body.txt" --signature-file "$WORK/signature.json" --execute --allow-draft-write
SAVED_FROM=other@example.org expect_fail _gmail_create_draft example --to recipient@example.com --from alias@example.org --subject 'Wrong saved identity' --body-file "$WORK/body.txt" --use-saved-signature --execute --allow-draft-write
jq -n '{account:"alias@example.org",format:"html",content:"<span style=\"font-family:url(https://example.org/pixel)\">Signature</span>"}' > "$WORK/bad-signature.json"
expect_fail _gmail_create_draft example --to recipient@example.com --from alias@example.org --subject 'Unsafe signature' --body-file "$WORK/body.txt" --signature-file "$WORK/bad-signature.json" --execute --allow-draft-write
[ "$(wc -l < "$WORK/writes")" = "$write_count" ] || fail 'unverified signature reached draft creation'
unset CREATED_THREAD

##- A success response and its readback must agree on draft/message/thread identity and content.
for corruption in id message body sent; do
    case "$corruption" in id) READBACK_ID=wrong ;; message) READBACK_MESSAGE=wrong ;; *) TAMPER_READBACK="$corruption" ;; esac
    expect_fail _gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write
    grep -F 'Do not create it again' "$WORK/err" >/dev/null || fail 'corrupt readback lacked recovery guidance'
    unset READBACK_ID READBACK_MESSAGE TAMPER_READBACK
done
CREATED_THREAD=t-wrong
READBACK_THREAD=t1
expect_fail _gmail_create_draft example --to recipient@example.com --body-file "$WORK/body.txt" --reply-to-message m1 --execute --allow-draft-write
unset CREATED_THREAD READBACK_THREAD
CREATED_THREAD=t-new
READBACK_THREAD=t-wrong
expect_fail _gmail_create_draft example --to recipient@example.com --subject Review --body-file "$WORK/body.txt" --execute --allow-draft-write
unset CREATED_THREAD READBACK_THREAD

##- Real transport must refuse both Gmail send endpoints before requesting a token or calling curl.
source "$SKILL/scripts/operations.sh"
_google_access_token() { printf 'called\n' >> "$WORK/token-called"; printf 'secret'; }
curl() { printf 'called\n' >> "$WORK/curl-called"; return 1; }
expect_fail _gmail_send POST example "${_GMAIL_API}/messages/send" '{}'
expect_fail _gmail_send POST example "${_GMAIL_API}/drafts/send" '{}'
[ ! -e "$WORK/token-called" ] && [ ! -e "$WORK/curl-called" ] || fail 'send endpoint reached transport'
if bash "$SKILL/scripts/gmail" send example > "$WORK/out" 2> "$WORK/err"; then fail 'CLI exposes send'; fi
printf 'Gmail attachment and manual-draft checks passed\n'
