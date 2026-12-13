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

daslab_repo=ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF
atomic_repo=AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF
daslab_rev=5ad37d0645bfce69cab202c1077fad1243e25bed
atomic_rev=dbc6fe05b1d4f517c2a7f166f092b7ff91c844fd
projector=mmproj-Qwen4-35B-A3B-BF16.gguf
fetch "$daslab_repo" "$daslab_rev" "$projector" daslab/mmproj-bf16.gguf 93d26db1c905ea7fe0635cd85ff7622c477b94dc5d6fbe3f9926a14ad123d69a
fetch "$atomic_repo" "$atomic_rev" "$projector" atomic/mmproj-bf16.gguf 50f12922161be273b5c369663863f9e6f9d64023eaabc367905154fa5a8a7ae1
if "$vision_only"; then exit 0; fi

repo=$daslab_repo
rev=$daslab_rev
base=Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS
fetch "$repo" "$rev" "$base-00001-of-00002.gguf" "daslab/$base-00001-of-00002.gguf" 6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033
fetch "$repo" "$rev" ngram/Qwen4-35B-A3B-ngram-BF16.gguf "daslab/$base-00002-of-00002.gguf" 7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49

repo=$atomic_repo
rev=$atomic_rev
base=Qwen4-35B-A3B-Uncensored-AD-IQ3_S
fetch "$repo" "$rev" "$base-00001-of-00002.gguf" "atomic/$base-00001-of-00002.gguf" 62aff77b4b3e26b23c6e1e50c3e9eb6f185585a4b9d5f2361789377de966d0dc
fetch "$repo" "$rev" "$base-00002-of-00002.gguf" "atomic/$base-00002-of-00002.gguf" 49b857ad091ade192fedea77effbb613853803ec78cfef2a021d0502106ad089
fetch "$repo" "$rev" Qwen4-35B-A3B-Uncensored-Repair-LoRA.gguf atomic/repair-lora.gguf 3b7dcd443e382f838a2e39a8a20d499bee2adf2f1095d1e99e263975618fb1ae
