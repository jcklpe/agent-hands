#!/usr/bin/env bash
##- Fill missing provider credentials from the Agent Hands credentials store. Sourced by Bash providers; values reach only the re-run command's environment.
_AGENT_HANDS_CREDENTIALS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Usage: agent_hands_credentials_reexec NAME... -- COMMAND [ARG...]
# Returns 0 and changes nothing when every name is already set, when the command already ran once through the store, or when uv is missing. Otherwise it replaces the current process with COMMAND run under `credentials.py run`, which adds the names the store holds.
agent_hands_credentials_reexec() {
    local missing=() name
    while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
        name="$1"; shift
        case "$name" in [A-Z]*) ;; *) continue ;; esac
        [ -n "${!name:-}" ] || missing+=(--name "$name")
    done
    [ "${1:-}" = "--" ] || return 0
    shift
    [ -z "${AGENT_HANDS_CREDENTIALS_FILLED:-}" ] || return 0
    [ "${#missing[@]}" -gt 0 ] || return 0
    command -v uv >/dev/null 2>&1 || return 0
    exec env AGENT_HANDS_CREDENTIALS_FILLED=1 uv run --quiet --project "$_AGENT_HANDS_CREDENTIALS_DIR" --locked python "$_AGENT_HANDS_CREDENTIALS_DIR/scripts/credentials.py" run --allow-missing "${missing[@]}" -- "$@"
}
