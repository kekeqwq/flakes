#!/usr/bin/env bash
set -euo pipefail
umask 077
vision_only=false
trials=false
while [[ ${1:-} == --* ]]; do
	case $1 in
	--vision-only) vision_only=true ;;
	--trials) trials=true ;;
	*)
		echo 'usage: pc-strata-fetch-models [--vision-only] [--trials] [root]' >&2
		exit 2
		;;
	esac
	shift
done
[[ $# -le 1 ]] || exit 2
root=${1:-$HOME/.local/share/pc-llama/models}
mkdir -p "$root"
exec 9>"$root/.download.lock"
flock -n 9

fetch() {
	local repo=$1 rev=$2 src=$3 target="$root/$4" hash=$5
	mkdir -p "$(dirname "$target")"
	if [[ -e "$target" || -L "$target" ]]; then
		if [[ ! -f "$target" ]] || ! printf '%s  %s\n' "$hash" "$target" | sha256sum --check --status; then
			printf 'Existing file failed verification; refusing to replace %s\n' "$target" >&2
			return 1
		fi
		return
	fi
	if [[ -L "$target.part" || (-e "$target.part" && ! -f "$target.part") ]]; then
		printf 'Not a regular partial download: %s.part\n' "$target" >&2
		return 1
	fi
	printf 'Downloading %s\n' "$src"
	curl --fail --silent --show-error --location --retry 4 --retry-delay 3 --connect-timeout 20 \
		--continue-at - --output "$target.part" "https://huggingface.co/$repo/resolve/$rev/$src" || [[ -f "$target.part" ]]
	printf '%s  %s\n' "$hash" "$target.part" | sha256sum --check
	# Do not overwrite a file supplied separately while curl was running.
	mv -T --update=none-fail -- "$target.part" "$target"
}

# Trial models are opt-in. Never download them on activation or change
# the cost of the existing Qwen-only fetch command.
if "$trials"; then
	manifest=${PC_GGUF_MANIFEST:-$(dirname "$0")/llama-gguf.json}
	entries=$(jq -er 'to_entries[] | [.key, .value.repo, .value.rev, .value.file, .value.sha256, .value.projector, .value.projectorSha256] | @tsv' "$manifest")
	while IFS=$'\t' read -r key repo rev file hash projector projection_hash; do
		fetch "$repo" "$rev" "$projector" "$key/${projector##*/}" "$projection_hash"
		if ! "$vision_only"; then
			fetch "$repo" "$rev" "$file" "$key/${file##*/}" "$hash"
		fi
	done <<<"$entries"
	exit 0
fi

titan_repo=unsloth/Qwen4-35B-A3B-GGUF
titan_rev=3260a77d6f04ad2a5b227b1915b6a1d148140fad
fetch "$titan_repo" "$titan_rev" mmproj-BF16.gguf titan/mmproj-bf16.gguf db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e
if "$vision_only"; then exit 0; fi

base=Qwen4-35B-A3B-UD-Q4_K_M
fetch "$titan_repo" "$titan_rev" "UD-Q4_K_M/$base-00001-of-00002.gguf" "titan/$base-00001-of-00002.gguf" d37d19099ff3c2eebc58c0bea9e0919fb4a1a4697d61e6081660762489b5f433
fetch "$titan_repo" "$titan_rev" "UD-Q4_K_M/$base-00002-of-00002.gguf" "titan/$base-00002-of-00002.gguf" 419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4
