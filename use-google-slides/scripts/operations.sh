#!/usr/bin/env bash
##- Read Google Slides directly, without requiring the Drive capability.
_google_slides() (
    set -o pipefail
    local view="$1" alias="${2:-}" file_id="${3:-}" directory
    [ -n "$alias" ] && [ -n "$file_id" ] || { _google_error "slides $view requires ALIAS and FILE_URL_OR_ID"; return 1; }
    shift 3
    case "$file_id" in
        https://docs.google.com/presentation/d/*) file_id="${file_id#https://docs.google.com/presentation/d/}"; file_id="${file_id%%/*}"; file_id="${file_id%%\?*}" ;;
    esac
    printf '%s' "$file_id" | grep -Eq '^[A-Za-z0-9_-]+$' || { _google_error 'Expected a Google Slides URL or file ID'; return 1; }
    directory="$(mktemp -d "${TMPDIR:-/tmp}/google-slides.XXXXXX")" || return 1
    trap 'rm -rf "$directory"' EXIT
    trap 'exit 130' HUP INT TERM
    _google_python "$GOOGLE_SLIDES_DIR" "$GOOGLE_SLIDES_DIR/scripts/render.py" "$view" "$alias" "$file_id" --check "$@" || return 1
    _google_get_file "$alias" "https://slides.googleapis.com/v1/presentations/${file_id}" "$directory/data.json" \
        --data-urlencode 'fields=presentationId,title,locale,pageSize,layouts(objectId,layoutProperties(displayName)),slides(objectId,pageElements,slideProperties(layoutObjectId,isSkipped,notesPage(notesProperties,pageElements(objectId,shape(text)))))' || return 1
    _google_python "$GOOGLE_SLIDES_DIR" "$GOOGLE_SLIDES_DIR/scripts/render.py" "$view" "$alias" "$file_id" --data "$directory/data.json" "$@"
)
