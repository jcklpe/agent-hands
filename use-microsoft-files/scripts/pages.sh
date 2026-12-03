# The commands write bounded modern page drafts with text web parts only.
_m365_files_create_page_draft() (
    set -o pipefail
    local mode="$1"; shift
    local alias="${1:-}" site="" spec="" expected="" execute=0 payload site_meta plan fingerprint name created id="" saved baseline=null page_url=""
    [ -n "$alias" ] || { _m365_error "create-page-draft requires an account alias"; return 1; }
    shift
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --site) site="${2:?--site requires a site ID}"; shift 2 ;;
            --spec) spec="${2:?--spec requires a JSON file}"; shift 2 ;;
            --page) id="${2:?--page requires a page ID}"; shift 2 ;;
            --expected-sha256) expected="${2:?--expected-sha256 requires a hash}"; shift 2 ;;
            --execute) execute=1; shift ;;
            *) _m365_error "Unknown create-page-draft option: $1"; return 1 ;;
        esac
    done
    [[ "$site" =~ ^[a-zA-Z0-9.-]+\.sharepoint\.com,[0-9a-fA-F-]{36},[0-9a-fA-F-]{36}$ ]] || { _m365_error "Use a canonical commercial SharePoint site ID"; return 1; }
    _m365_files_check_local "$spec" || return 1
    [ "$(_m365_files_local_size "$spec")" -le 16000 ] || { _m365_error "Page spec exceeds 16 KB"; return 1; }
    payload="$(jq -ces -f "$SCRIPTS/page-draft.jq" "$spec")" || return 1
    _m365_require_enabled "$alias" files || return 1
    local url="https://graph.microsoft.com/v1.0/sites/$site"
    site_meta="$(_m365_get "$alias" "$url")" || return 1
    jq -e --arg id "$site" '.id == $id and (.webUrl | startswith("https://"))' <<<"$site_meta" >/dev/null || { _m365_error "Site identity could not be verified"; return 1; }
    name="$(jq -r .name <<<"$payload")"
    if [ "$mode" = update ]; then
        [[ "$id" =~ ^[A-Fa-f0-9-]{36}$ ]] || { _m365_error 'Updating requires an exact page ID'; return 1; }
        page_url="$url/pages/$id/microsoft.graph.sitePage"
        baseline="$(_m365_get "$alias" "$page_url" --data-urlencode '$expand=canvasLayout')" || return 1
        jq -e --arg id "$id" --arg name "$name" '
          .id == $id and .name == $name and (.publishingState.level == "draft" or .publishingState.level == "checkout") and
          (.canvasLayout.verticalSection == null) and
          all(.canvasLayout.horizontalSections[].columns[].webparts[]; ."@odata.type" == "#microsoft.graph.textWebPart")
        ' <<<"$baseline" >/dev/null || { _m365_error 'Only the selected unpublished text-only page can be updated'; return 1; }
        baseline="$(jq -c '{id,name,title,lastModifiedDateTime,publishingState,canvasLayout}' <<<"$baseline")"
    elif [ -n "$id" ]; then
        _m365_error 'Creation does not accept a page ID'
        return 1
    fi
    plan="$(jq -ncS --arg account "$alias" --argjson site "$site_meta" --argjson page "$payload" --argjson before "$baseline" '{account:$account,site:($site|{id,webUrl}),page:$page} + (if $before==null then {} else {before:$before} end)')"
    fingerprint="$(printf '%s' "$plan" | _m365_python "$MICROSOFT_FILES_DIR" -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')" || return 1
    if [ "$execute" -eq 0 ]; then
        jq --arg hash "$fingerprint" '. + {status:"preview",sha256:$hash}' <<<"$plan"
        return
    fi
    [ "$expected" = "$fingerprint" ] || { _m365_error "A matching reviewed preview hash is required"; return 1; }
    _m365_files_require_write "$alias" || return 1
    if [ "$mode" = update ]; then
        local patch
        patch="$(jq -c '{"@odata.type",title,canvasLayout}' <<<"$payload")"
        _m365_write PATCH "$alias" "$page_url" "$patch" >/dev/null || { _m365_error 'Draft update failed or is uncertain; inspect the exact page before retrying'; return 1; }
    else
    _m365_work_begin || return 1
    M365_REQUIRE_COMPLETE=1 _m365_get_paginated "$alias" 500 "$M365_WORK/site-pages.json" "$url/pages/microsoft.graph.sitePage" --data-urlencode "\$filter=name eq '$name'" || return 1
    jq -e --arg name "$name" '.value | map(select((.name|ascii_downcase) == ($name|ascii_downcase))) | length == 0' "$M365_WORK/site-pages.json" >/dev/null || { _m365_error "A page with that filename already exists"; return 1; }
    created="$(_m365_write POST "$alias" "$url/pages" "$payload")" || { _m365_error "Page creation failed or is uncertain; inspect Site Pages before any retry"; return 1; }
    id="$(jq -er '.id | select(test("^[0-9A-Fa-f-]{36}$"))' <<<"$created")" || { _m365_error "No usable page ID returned; inspect Site Pages before retrying"; return 1; }
    page_url="$url/pages/$id/microsoft.graph.sitePage"
    fi
    saved="$(_m365_get "$alias" "$page_url" --data-urlencode '$expand=canvasLayout')" || { _m365_error "Page $id was written; readback failed"; return 1; }
    jq -e --arg id "$id" --argjson wanted "$payload" '
      def signature: [.canvasLayout.horizontalSections[] | {layout, columns: [.columns[] | {width, parts: [.webparts[].innerHtml | gsub("%(?<hex>[A-Fa-f0-9]{2})"; "%" + (.hex|ascii_upcase))]}]}];
      .id == $id and .name == $wanted.name and .title == $wanted.title and
      (.publishingState.level == "draft" or .publishingState.level == "checkout") and
      (signature == ($wanted|signature))
    ' <<<"$saved" >/dev/null || { _m365_error "Page $id was written; draft state or exact content could not be verified"; return 1; }
    jq '{status:"draft_verified",id,name,title,webUrl,publishingState}' <<<"$saved"
)
