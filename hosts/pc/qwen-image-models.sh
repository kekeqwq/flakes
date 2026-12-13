#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${1:-$HOME/.local/share/pc-qwen-image/models}
mkdir -p "$root"
exec 9>"$root/.download.lock"
flock -n 9

fetch() {
  local repo=$1 rev=$2 file=$3 target="$root/$4" hash=$5
  if [[ -f "$target" ]]; then
    printf '%s  %s\n' "$hash" "$target" | sha256sum --check --status
    return
  fi
  printf 'Downloading %s\n' "$file"
  curl --fail --silent --show-error --location --retry 4 --retry-delay 3 --connect-timeout 20 \
    --continue-at - --output "$target.part" "https://huggingface.co/$repo/resolve/$rev/$file" || [[ -f "$target.part" ]]
  printf '%s  %s\n' "$hash" "$target.part" | sha256sum --check
  mv -- "$target.part" "$target"
}

fetch chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized 79d823a994650dd1d9ba3222f2950a4cc088570a \
  qwen-image-2.1-step90000-Q5_K_M.gguf diffusion.gguf 5f577a47d0c53f524e4bc379aa12dc7dc85c8746379e95e0b6b71bf18f09b62e
fetch Qwen/Qwen3-VL-8B-Instruct-GGUF f982a07559d4a2f6c8744d840bf6fccab30eea96 \
  Qwen3VL-8B-Instruct-Q4_K_M.gguf text-encoder.gguf 67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2
fetch Qwen/Qwen3-VL-8B-Instruct-GGUF f982a07559d4a2f6c8744d840bf6fccab30eea96 \
  mmproj-Qwen3VL-8B-Instruct-F16.gguf edit-vision.gguf ca524100ebf825c9a870db1c580d03879e0da0ab2541697e2458e64891cf9d38
fetch Comfy-Org/Qwen-Image-2.1 aacf31a6d48e707f352ecba714cee0680da3479b \
  vae/qwen_image_2.1_vae_bf16.safetensors vae.safetensors bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9
