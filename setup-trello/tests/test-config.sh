#!/usr/bin/env bash
set -eu
export AGENT_HANDS_CREDENTIALS_FILLED=1  # keep tests away from the real credentials store
TRELLO_AUTH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$TRELLO_AUTH_DIR/scripts/client.sh"
work="$(mktemp -d "${TMPDIR:-/tmp}/trello-config-check.XXXXXX")"
trap 'rm -rf "$work"' EXIT
TRELLO_ENV_FILE="$work/.env"
printf '%s\n' 'TRELLO_API_KEY=from-file' 'TRELLO_TOKEN="$(touch should-not-exist)"' 'TRELLO_WRITE_TOKEN=synthetic' > "$TRELLO_ENV_FILE"
TRELLO_API_KEY=from-environment
export TRELLO_API_KEY
cd "$work"
_trello_load_env
[ "$TRELLO_API_KEY" = from-environment ]
[ "$TRELLO_TOKEN" = '$(touch should-not-exist)' ]
[ ! -e should-not-exist ]
_trello_ready
_trello_write_ready
TRELLO_ENV_FILE="$work/missing"
if _trello_load_env > "$work/out" 2>&1; then echo 'FAIL: missing explicit env was accepted'; exit 1; fi
TRELLO_ENV_FILE="$work/.env"
printf 'PATH=sensitive-placeholder\n' > "$TRELLO_ENV_FILE"
if _trello_load_env > "$work/out" 2>&1; then echo 'FAIL: unrelated env key accepted'; exit 1; fi
if grep -q 'sensitive-placeholder' "$work/out"; then echo 'FAIL: invalid assignment disclosed its value'; exit 1; fi
(
    unset AGENT_HANDS_CREDENTIALS_FILLED TRELLO_API_KEY TRELLO_TOKEN TRELLO_WRITE_TOKEN
    mkdir "$work/bin"
    printf '#!/bin/sh\necho "uv $*"\n' > "$work/bin/uv"
    chmod 755 "$work/bin/uv"
    printf 'TRELLO_API_KEY=from-file\n' > "$TRELLO_ENV_FILE"
    export TRELLO_ENV_FILE
    out="$(PATH="$work/bin:$PATH" bash "$TRELLO_AUTH_DIR/scripts/authorize" check read)"
    case "$out" in *"run --allow-missing --name TRELLO_TOKEN --name TRELLO_WRITE_TOKEN -- bash "*"/authorize check read") ;; *) echo 'FAIL: missing keys were not filled from the credentials store'; exit 1 ;; esac
    case "$out" in *"--name TRELLO_API_KEY"*) echo 'FAIL: a key present in .env was requested from the store'; exit 1 ;; esac
)
printf 'ok: Trello literal config, precedence, and error redaction\n'
printf 'ok: Trello fills missing keys from the credentials store\n'
