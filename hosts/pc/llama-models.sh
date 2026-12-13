#!/usr/bin/env bash
set -euo pipefail
umask 077
vision_only=false
if [[ ${1:-} == --vision-only ]]; then
  vision_only=true
  shift
fi
root=${1:-$HOME/.local/share/pc-llama/models}
mkdir -p "$root"
exec 9>"$root/.download.lock"
flock -n 9

fetch() {
  local repo=$1 rev=$2 src=$3 target="$root/$4" hash=$5
  mkdir -p "$(dirname "$target")"
  if [[ -f "$target" ]]; then
    printf '%s  %s\n' "$hash" "$target" | sha256sum --check --status
    return
  fi
  printf 'Downloading %s\n' "$src"
  curl --fail --silent --show-error --location --retry 4 --retry-delay 3 --connect-timeout 20 \
    --continue-at - --output "$target.part" "https://huggingface.co/$repo/resolve/$rev/$src" || [[ -f "$target.part" ]]
  printf '%s  %s\n' "$hash" "$target.part" | sha256sum --check
  mv -- "$target.part" "$target"
}

titan_repo=unsloth/Qwen4-35B-A3B-GGUF
titan_rev=3260a77d6f04ad2a5b227b1915b6a1d148140fad
atomic_repo=AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF
atomic_rev=dbc6fe05b1d4f517c2a7f166f092b7ff91c844fd
projector=mmproj-Qwen4-35B-A3B-BF16.gguf
fetch "$titan_repo" "$titan_rev" mmproj-BF16.gguf titan/mmproj-bf16.gguf db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e
fetch "$atomic_repo" "$atomic_rev" "$projector" atomic/mmproj-bf16.gguf 50f12922161be273b5c369663863f9e6f9d64023eaabc367905154fa5a8a7ae1
if "$vision_only"; then exit 0; fi

base=Qwen4-35B-A3B-UD-Q4_K_M
fetch "$titan_repo" "$titan_rev" "UD-Q4_K_M/$base-00001-of-00002.gguf" "titan/$base-00001-of-00002.gguf" d37d19099ff3c2eebc58c0bea9e0919fb4a1a4697d61e6081660762489b5f433
fetch "$titan_repo" "$titan_rev" "UD-Q4_K_M/$base-00002-of-00002.gguf" "titan/$base-00002-of-00002.gguf" 419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4

repo=$atomic_repo
rev=$atomic_rev
base=Qwen4-35B-A3B-Uncensored-AD-IQ3_S
fetch "$repo" "$rev" "$base-00001-of-00002.gguf" "atomic/$base-00001-of-00002.gguf" 62aff77b4b3e26b23c6e1e50c3e9eb6f185585a4b9d5f2361789377de966d0dc
fetch "$repo" "$rev" "$base-00002-of-00002.gguf" "atomic/$base-00002-of-00002.gguf" 49b857ad091ade192fedea77effbb613853803ec78cfef2a021d0502106ad089
