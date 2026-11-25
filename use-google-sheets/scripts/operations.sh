#!/usr/bin/env bash
##- Read Sheets directly, without requiring the Drive capability.
_google_sheets_id() {
    local file_id="$1"
    case "$file_id" in
        https://docs.google.com/spreadsheets/d/*) file_id="${file_id#https://docs.google.com/spreadsheets/d/}"; file_id="${file_id%%/*}"; file_id="${file_id%%\?*}" ;;
    esac
    printf '%s' "$file_id" | grep -Eq '^[A-Za-z0-9_-]+$' || { _google_error 'Expected a Google Sheets URL or file ID'; return 1; }
    printf '%s\n' "$file_id"
}

_google_sheets_default_range() {
    local title row_limit
    jq -e '(.sheets | type == "array" and length > 0)' "$2" >/dev/null || { _google_error 'No sheet tabs were returned'; return 1; }
    title="$(jq -r '.sheets[0].properties.title' "$2" | sed "s/'/''/g")" || return 1
    row_limit="$(_google_account_value "$1" '.sheets.row_limit // .drive.sheet_row_limit // 200')" || return 1
    printf '%s' "$row_limit" | grep -Eq '^[1-9][0-9]*$' || { _google_error 'The configured sheet row limit must be a positive integer'; return 1; }
    printf "'%s'!A1:Z%s\\n" "$title" "$row_limit"
}

_google_sheets_read() (
    set -o pipefail
    local alias="${1:-}" reference="${2:-}" range="" file_id directory
    [ -n "$alias" ] && [ -n "$reference" ] || { _google_error 'sheets read requires ALIAS and FILE_URL_OR_ID'; return 1; }
    shift 2
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --range) [ -n "${2:-}" ] || { _google_error '--range requires RANGE'; return 1; }; range="$2"; shift 2 ;;
            *) _google_error 'Unknown Sheets read option'; return 1 ;;
        esac
    done
    file_id="$(_google_sheets_id "$reference")" || return 1
    directory="$(mktemp -d "${TMPDIR:-/tmp}/google-sheets.XXXXXX")" || return 1
    trap 'rm -rf "$directory"' EXIT
    trap 'exit 130' HUP INT TERM
    _google_get_url "$alias" "https://sheets.googleapis.com/v4/spreadsheets/${file_id}" \
        --data-urlencode 'fields=properties(title),sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)))' > "$directory/meta.json" || return 1
    jq -e '(.sheets | type == "array" and length > 0)' "$directory/meta.json" >/dev/null || { _google_error 'No sheet tabs were returned'; return 1; }
    [ -n "$range" ] || range="$(_google_sheets_default_range "$alias" "$directory/meta.json")" || return 1
    range="$(jq -rn --arg value "$range" '$value | @uri')" || return 1
    _google_get_url "$alias" "https://sheets.googleapis.com/v4/spreadsheets/${file_id}/values/${range}" > "$directory/values.json" || return 1
    jq -e '(.values == null) or (.values | type == "array")' "$directory/values.json" >/dev/null || { _google_error 'Unexpected Sheets values response'; return 1; }
    _google_python "$GOOGLE_SHEETS_DIR" "$GOOGLE_AUTH_DIR/scripts/sheets_render.py" "$alias" "$file_id" "$directory/meta.json" "$directory/values.json"
)

##- Structure and cell detail, without writes. Fields that name editors or hold cell data are left out of the structure request.
_google_sheets_detail() (
    set -o pipefail
    local view="$1" alias="${2:-}" reference="${3:-}" range="" limit=2000 json="" file_id directory text
    [ -n "$alias" ] && [ -n "$reference" ] || { _google_error "sheets $view requires ALIAS and FILE_URL_OR_ID"; return 1; }
    shift 3
    while [ "$#" -gt 0 ]; do
        case "$view:$1" in
            *:--json) json=--json; shift ;;
            cells:--range) [ -n "${2:-}" ] || { _google_error '--range requires RANGE'; return 1; }; range="$2"; shift 2 ;;
            cells:--limit) printf '%s' "${2:-}" | grep -Eq '^[1-9][0-9]{0,5}$' || { _google_error '--limit requires a positive number of cells'; return 1; }; limit="$2"; shift 2 ;;
            *) _google_error "Unknown sheets $view option"; return 1 ;;
        esac
    done
    file_id="$(_google_sheets_id "$reference")" || return 1
    directory="$(mktemp -d "${TMPDIR:-/tmp}/google-sheets.XXXXXX")" || return 1
    trap 'rm -rf "$directory"' EXIT
    trap 'exit 130' HUP INT TERM
    if [ "$view" = inspect ]; then
        _google_get_file "$alias" "https://sheets.googleapis.com/v4/spreadsheets/${file_id}" "$directory/data.json" \
            --data-urlencode 'fields=properties(title,locale,timeZone),namedRanges(name,range),dataSources(dataSourceId,sheetId),sheets(properties(sheetId,title,index,sheetType,hidden,gridProperties(rowCount,columnCount,frozenRowCount,frozenColumnCount)),merges,conditionalFormats(ranges,booleanRule(condition),gradientRule(minpoint(type),maxpoint(type))),filterViews(title,range),protectedRanges(range,description,warningOnly),basicFilter(range),charts(chartId,spec,position(sheetId,overlayPosition(anchorCell))),bandedRanges(range),slicers(spec(title,dataRange)),tables(name,range,columnProperties(columnName,columnType)),rowGroups(range),columnGroups(range))' || return 1
    else
        if [ -z "$range" ]; then
            _google_get_file "$alias" "https://sheets.googleapis.com/v4/spreadsheets/${file_id}" "$directory/meta.json" --data-urlencode 'fields=sheets(properties(title))' || return 1
            range="$(_google_sheets_default_range "$alias" "$directory/meta.json")" || return 1
        fi
        text='bold,italic,underline,strikethrough,foregroundColorStyle'
        _google_get_file "$alias" "https://sheets.googleapis.com/v4/spreadsheets/${file_id}" "$directory/data.json" --data-urlencode "ranges=$range" \
            --data-urlencode "fields=properties(title),sheets(properties(sheetId,title),merges,data(startRow,startColumn,rowData(values(userEnteredValue,effectiveValue,formattedValue,hyperlink,note,textFormatRuns(startIndex,format($text,link)),dataValidation(condition,strict,inputMessage),pivotTable(source,rows(sourceColumnOffset),columns(sourceColumnOffset),values(name,summarizeFunction,formula,sourceColumnOffset)),chipRuns,userEnteredFormat(numberFormat,backgroundColorStyle,horizontalAlignment,wrapStrategy,textFormat($text,fontFamily,fontSize)))),rowMetadata(hiddenByUser,hiddenByFilter),columnMetadata(hiddenByUser)))" || return 1
    fi
    _google_python "$GOOGLE_SHEETS_DIR" "$GOOGLE_SHEETS_DIR/scripts/detail.py" "$view" "$alias" "$file_id" "$directory/data.json" --range "$range" --limit "$limit" $json
)
_google_sheets_inspect() { _google_sheets_detail inspect "$@"; }
_google_sheets_cells() { _google_sheets_detail cells "$@"; }
