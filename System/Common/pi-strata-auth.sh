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
	echo 'Pi auth.json is locked; skipped default Strata endpoint.' >&2
	exit 0
fi
cleanup() {
	if [[ -n "$tmp" ]]; then rm -f "$tmp"; fi
	rmdir "$lock"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
if [[ -L "$auth" || (-e "$auth" && ! -f "$auth") ]]; then
	echo 'Pi auth.json is not a regular file; left untouched.' >&2
	exit 0
fi

source=$auth
[[ -e "$auth" ]] || source=/dev/null
# Never replace a Strata login. Keep the old entry usable for rollback.
if [[ "$source" != /dev/null ]] && jq -e 'type == "object" and has("strata")' "$source" >/dev/null 2>&1; then
	exit 0
fi

tmp=$(mktemp "$agent/.auth.json.XXXXXXXX")
if ! jq -e -s --arg url "$url" --arg source "$source" '
  (if $source == "/dev/null" and length == 0 then {} else
    if length == 1 and (.[0] | type == "object") then .[0] else error("invalid auth file") end
  end)
  | if has("llama.cpp") then
      # Carry a saved key only with its exact server. Never associate an
      # unscoped key or a different login type with the default PC URL.
      .["llama.cpp"] as $old
      | if $old.type == "api_key" and ($old.env.LLAMA_BASE_URL | type == "string" and length > 0)
           and ($old.env | has("STRATA_BASE_URL") | not)
        then .strata = ($old | .env.STRATA_BASE_URL = .env.LLAMA_BASE_URL | del(.env.LLAMA_BASE_URL))
        else error("unknown legacy credential") end
    else .strata = {type: "api_key", env: {STRATA_BASE_URL: $url}} end
' "$source" >"$tmp" 2>/dev/null; then
	echo 'Cannot seed Strata: invalid auth file or ambiguous legacy credential; left untouched.' >&2
	exit 0
fi
chmod 600 "$tmp"
mv -f "$tmp" "$auth"
tmp=
