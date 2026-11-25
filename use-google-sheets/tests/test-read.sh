#!/usr/bin/env bash
set -eu
GOOGLE_SHEETS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$GOOGLE_SHEETS_DIR/../setup-google-services/scripts/client.sh"
source "$GOOGLE_SHEETS_DIR/scripts/operations.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/temp"
export TMPDIR="$WORK/temp" GOOGLE_CONFIG_DIR="$WORK" GOOGLE_PYTHON="${GOOGLE_PYTHON:-python3}"
jq '.accounts[0].docs.enabled=false | .accounts[0].sheets.enabled=true' "$GOOGLE_AUTH_DIR/google-accounts.example.json" > "$WORK/google-accounts.json"
[ "$(_google_account_scopes example)" = 'https://www.googleapis.com/auth/spreadsheets.readonly' ]
_google_get_url() {
    printf '%s\n' "$2" >> "$WORK/requests"
    case "$2" in
        */values/*)
            [ "${FAIL_VALUES:-0}" = 0 ] || return 1
            cat "$GOOGLE_SHEETS_DIR/tests/fixtures/sheet-values.json" ;;
        *) cat "$GOOGLE_SHEETS_DIR/tests/fixtures/sheet-meta.json" ;;
    esac
}
_google_sheets_read example https://docs.google.com/spreadsheets/d/synthetic-sheet/edit > "$WORK/result"
grep -F '# Google Sheet - Test Sheet' "$WORK/result" >/dev/null
grep -F 'Account alias: `example`' "$WORK/result" >/dev/null
grep -F '| Name | Role | Link |' "$WORK/result" >/dev/null
grep -F '| Taylor | Designer | notes \| context |' "$WORK/result" >/dev/null
"$GOOGLE_PYTHON" - "$WORK/requests" <<'PY'
from pathlib import Path
import sys
from urllib.parse import unquote
request = Path(sys.argv[1]).read_text().splitlines()[-1]
assert unquote(request).endswith("/values/'People'!A1:Z200"), request
PY
_google_sheets_read example synthetic-sheet --range "'Apostrophe''s Tab'!B2:D4" > "$WORK/result"
"$GOOGLE_PYTHON" - "$WORK/requests" <<'PY'
from pathlib import Path
import sys
from urllib.parse import unquote
request = Path(sys.argv[1]).read_text().splitlines()[-1]
assert unquote(request).endswith("/values/'Apostrophe''s Tab'!B2:D4"), request
PY
if FAIL_VALUES=1 _google_sheets_read example synthetic-sheet > "$WORK/failed"; then exit 1; fi
[ ! -s "$WORK/failed" ]
for residual in "$WORK/temp"/google-sheets.*; do [ ! -e "$residual" ] || exit 1; done
if _google_sheets_read example 'https://example.com/wrong' > /dev/null 2>&1; then exit 1; fi
printf '%s\n' 'Sheets fixtures, range routing, failed-read handling, scopes, and cleanup passed'
: > "$WORK/requests"
_google_get_file() {
    printf '%s\n' "$@" >> "$WORK/requests"
    [ "${FAIL_VALUES:-0}" = 0 ] || return 1
    case "$3 $*" in
        *meta.json*) cat "$GOOGLE_SHEETS_DIR/tests/fixtures/sheet-meta.json" > "$3" ;;
        *rowData*) cat "$GOOGLE_SHEETS_DIR/tests/fixtures/sheet-cells.json" > "$3" ;;
        *) cat "$GOOGLE_SHEETS_DIR/tests/fixtures/sheet-structure.json" > "$3" ;;
    esac
}
_google_sheets_inspect example https://docs.google.com/spreadsheets/d/synthetic-sheet/edit | grep -F '# Google Sheet structure - Example budget' >/dev/null
if grep -E 'rowData|editors|email' "$WORK/requests"; then exit 1; fi
: > "$WORK/requests"
_google_sheets_cells example synthetic-sheet > "$WORK/result"
grep -Fx "ranges='People'!A1:Z200" "$WORK/requests" >/dev/null
grep -F "Range: \`'People'!A1:Z200\`" "$WORK/result" >/dev/null
: > "$WORK/requests"
_google_sheets_cells example synthetic-sheet --range "'Budget'!B3:C6" --limit 1 --json | jq -e '.cells_shown == 1 and .cells_with_content == 6' >/dev/null
[ "$(grep -c '^https://sheets.googleapis.com/v4/spreadsheets/synthetic-sheet$' "$WORK/requests")" = 1 ]
: > "$WORK/requests"
if _google_sheets_inspect example synthetic-sheet --range A1 >/dev/null 2>&1; then exit 1; fi
if _google_sheets_cells example synthetic-sheet --limit none >/dev/null 2>&1; then exit 1; fi
if _google_sheets_cells example 'https://example.com/wrong' >/dev/null 2>&1; then exit 1; fi
[ ! -s "$WORK/requests" ]
if FAIL_VALUES=1 _google_sheets_cells example synthetic-sheet > "$WORK/failed" 2>/dev/null; then exit 1; fi
[ ! -s "$WORK/failed" ]
for residual in "$WORK/temp"/google-sheets.*; do [ ! -e "$residual" ] || exit 1; done
printf '%s\n' 'Sheets structure and cell routing, refusals and cleanup passed'
