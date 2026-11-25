#!/usr/bin/env bash
##- The shared file download against a stand-in curl: no token in arguments, and failures name only status and reason.
set -eu
AUTH="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$AUTH/scripts/client.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/bin"
cat > "$WORK/bin/curl" <<'CURL'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$STAND_IN/arguments"
cat > "$STAND_IN/config"
[ "$STAND_IN_CODE" != 000 ] || exit 63
while [ "$#" -gt 0 ]; do [ "$1" = --output ] && cp "$STAND_IN/body" "$2"; shift; done
printf '%s' "$STAND_IN_CODE"
CURL
chmod +x "$WORK/bin/curl"
export PATH="$WORK/bin:$PATH" STAND_IN="$WORK" STAND_IN_CODE=200
_google_access_token() { printf '%s\n' synthetic-token; }
printf '%s' '{"title":"ok"}' > "$WORK/body"
_google_get_file example https://sheets.googleapis.com/v4/x "$WORK/out.json" --data-urlencode fields=title
grep -F '"ok"' "$WORK/out.json" >/dev/null
if grep -F synthetic-token "$WORK/arguments"; then exit 1; fi
grep -F 'Authorization: Bearer synthetic-token' "$WORK/config" >/dev/null
grep -Fx -- --max-filesize "$WORK/arguments" >/dev/null
printf '%s' '{"error":{"status":"PERMISSION_DENIED","message":"private words","details":[{"reason":"SERVICE_DISABLED"},{"reason":"lower private"}]}}' > "$WORK/body"
if STAND_IN_CODE=403 _google_get_file example https://slides.googleapis.com/v1/x "$WORK/out.json" 2> "$WORK/error"; then exit 1; fi
grep -F 'Google returned HTTP 403 (PERMISSION_DENIED, SERVICE_DISABLED)' "$WORK/error" >/dev/null
if grep -F private "$WORK/error"; then exit 1; fi
[ ! -e "$WORK/out.json" ]
printf '%s' 'not json' > "$WORK/body"
if STAND_IN_CODE=500 _google_get_file example https://slides.googleapis.com/v1/x "$WORK/out.json" 2> "$WORK/error"; then exit 1; fi
grep -F 'Google returned HTTP 500;' "$WORK/error" >/dev/null
if STAND_IN_CODE=000 _google_get_file example https://slides.googleapis.com/v1/x "$WORK/out.json" 2> "$WORK/error"; then exit 1; fi
grep -F 'too large' "$WORK/error" >/dev/null
[ ! -e "$WORK/out.json" ]
printf '%s\n' 'Google file download checks passed'
