#!/usr/bin/env bash
set -eu
GOOGLE_SLIDES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$GOOGLE_SLIDES_DIR/../setup-google-services/scripts/client.sh"
source "$GOOGLE_SLIDES_DIR/scripts/operations.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/temp"
export TMPDIR="$WORK/temp" GOOGLE_CONFIG_DIR="$WORK" GOOGLE_PYTHON="${GOOGLE_PYTHON:-python3}"
jq '.accounts[0].docs.enabled=false | .accounts[0].slides.enabled=true' "$GOOGLE_AUTH_DIR/google-accounts.example.json" > "$WORK/google-accounts.json"
[ "$(_google_account_scopes example)" = 'https://www.googleapis.com/auth/presentations.readonly' ]
: > "$WORK/requests"
_google_get_file() {
    printf '%s\n' "$2" "$@" >> "$WORK/requests"
    [ "${FAIL:-0}" = 0 ] || return 1
    cat "$GOOGLE_SLIDES_DIR/tests/fixtures/presentation.json" > "$3"
}
_google_slides read example 'https://docs.google.com/presentation/d/synthetic-deck/edit?slide=id.p#slide=id.p' > "$WORK/result"
grep -F '# Google Slides - Example deck' "$WORK/result" >/dev/null
grep -F 'File ID: `synthetic-deck`' "$WORK/result" >/dev/null
grep -Fx 'https://slides.googleapis.com/v1/presentations/synthetic-deck' "$WORK/requests" >/dev/null
if grep -F 'contentUrl' "$WORK/requests"; then exit 1; fi
_google_slides outline example synthetic-deck | grep -F -- '- 1. Welcome' >/dev/null
requests="$(wc -l < "$WORK/requests")"
if _google_slides read example 'https://docs.google.com/document/d/x/edit' >/dev/null 2>&1; then exit 1; fi
if _google_slides read example synthetic-deck --slide zero >/dev/null 2>&1; then exit 1; fi
if _google_slides outline example synthetic-deck --slide 1 >/dev/null 2>&1; then exit 1; fi
[ "$requests" = "$(wc -l < "$WORK/requests")" ]
if FAIL=1 _google_slides read example synthetic-deck > "$WORK/failed" 2>/dev/null; then exit 1; fi
[ ! -s "$WORK/failed" ]
for residual in "$WORK/temp"/google-slides.*; do [ ! -e "$residual" ] || exit 1; done
printf '%s\n' 'Slides routing, refusals, scope and cleanup passed'
