#!/usr/bin/env bash
set -eu
umask 077
agent=$1
url=$2
auth=$agent/auth.json
lock=$auth.lock
tmp=

mkdir -p "$agent"
# Pi's proper-lockfile uses this same mkdir lock for a regular auth.json.
# Do not follow a separate secrets manager's symlink or take over a lock.
if ! mkdir "$lock" 2>/dev/null; then
  echo 'Pi auth.json is locked; retry activation after the other writer finishes.' >&2
  exit 1
fi
cleanup() {
  if [[ -n "$tmp" ]]; then rm -f "$tmp"; fi
  rmdir "$lock"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
if [[ -L "$auth" || ( -e "$auth" && ! -f "$auth" ) ]]; then
  echo 'Pi auth.json is not a regular file; left untouched.' >&2
  exit 1
fi

source=$auth
[[ -e "$auth" ]] || source=/dev/null
if [[ "$source" != /dev/null ]] && jq -e --arg url "$url" '
  .["llama.cpp"].type == "api_key" and .["llama.cpp"].env.LLAMA_BASE_URL == $url
' "$source" >/dev/null 2>&1; then
  exit 0
fi

tmp=$(mktemp "$agent/.auth.json.XXXXXXXX")
if ! jq -e -s --arg url "$url" --arg source "$source" '
  (if $source == "/dev/null" and length == 0 then {} else
    if length == 1 and (.[0] | type == "object") then .[0] else error("invalid auth file") end
  end)
  | .["llama.cpp"] |= (
      if . == null then {type: "api_key", env: {LLAMA_BASE_URL: $url}}
      elif .type == "api_key" and (has("key") | not) then .env.LLAMA_BASE_URL = $url
      else error("existing credential needs manual review") end
    )
' "$source" > "$tmp" 2>/dev/null; then
  echo 'Cannot seed the PC endpoint without touching an existing credential or invalid auth file; left untouched.' >&2
  exit 1
fi
chmod 600 "$tmp"
mv -f "$tmp" "$auth"
tmp=
