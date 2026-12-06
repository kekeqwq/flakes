# Run Valve's build in its SDK, with an isolated, rootless Podman store.
# This is a build recipe, not a Nix sandbox build or a game installer.
rev=9b2d233cff80aa4070bcd0b75eb784bee7d691e4
repo=https://github.com/ValveSoftware/Proton.git
image=registry.gitlab.steamos.cloud/proton/steamrt4/sdk/arm64-llvm@sha256:3a8199ffdd54c51f47e1b0d059e6fe583745214043f1f8c2e2e18377e72a3776
name=Proton-Experimental-11.0-ARM64-${rev:0:7}

if [[ $# != 2 || ! $1 =~ ^(source|sdk|build)$ ]]; then
    echo 'Usage: steam-proton-arm64-build {source|sdk|build} PRIVATE_WORK_DIR' >&2
    exit 2
fi
if [[ $(uname -m) != aarch64 || $(id -u) == 0 ]]; then
    echo 'Requires a native aarch64 Linux build host and an unprivileged user' >&2
    exit 2
fi
step=$1
umask 077
mkdir -p -- "$2"
work=$(realpath -- "$2")
# Valve's Makefiles expand paths into shell commands.
if [[ ! $work =~ ^/[a-zA-Z0-9_./-]+$ || ! -O $work || $(stat -c %a "$work") != 700 ]]; then
    echo 'Work directory must be owned by you, mode 0700, with a simple absolute path' >&2
    exit 2
fi
exec 9>"$work/build.lock"
flock -n 9 || { echo 'Another Proton build step is using this workspace' >&2; exit 1; }
export PATH="/run/wrappers/bin:$PATH"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export CARGO_HOME="$work/cargo"
source_dir="$work/Proton"
output="$work/build"

prepare_source() {
    if [[ ! -d $source_dir/.git ]]; then
        git init "$source_dir"
        git -C "$source_dir" remote add origin "$repo"
    fi
    test "$(git -C "$source_dir" remote get-url origin)" = "$repo"
    if ! git -C "$source_dir" cat-file -e "$rev^{commit}" 2>/dev/null; then
        git -C "$source_dir" fetch --tags origin "$rev"
    fi
    if git -C "$source_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
        test "$(git -C "$source_dir" rev-parse HEAD)" = "$rev"
    else
        git -C "$source_dir" checkout --detach "$rev"
    fi
    git -C "$source_dir" diff --exit-code
    git -C "$source_dir" diff --cached --exit-code
    git -C "$source_dir" submodule update --init --recursive --jobs 2
    git -C "$source_dir" submodule status --recursive > "$work/submodules.txt"
    if grep -q '^[+-U]' "$work/submodules.txt"; then
        echo 'Submodule checkout does not match the pinned gitlinks' >&2
        exit 1
    fi
    git -C "$source_dir" submodule foreach --quiet --recursive 'git diff --quiet && git diff --cached --quiet'
}

prepare_sdk() {
    # Valve's images are fetched over TLS by their manifest digest, not by a
    # mutable tag. Only this exact remote image may be pulled by this policy.
    printf '{"default":[{"type":"reject"}],"transports":{"docker":{"%s":[{"type":"insecureAcceptAnything"}]}}}\n' "$image" > "$work/policy.json"
    export DENALI_PROTON_PODMAN_STORE="$work"
    if ! steam-proton-podman image exists "$image"; then
        steam-proton-podman pull --platform linux/arm64 --signature-policy "$work/policy.json" "$image"
    fi
    test "$(steam-proton-podman image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/arm64
    steam-proton-podman image inspect --format '{{.Digest}}' "$image" | grep -Fx "${image##*@}"
}

case "$step" in
    source) prepare_source; exit ;;
    sdk) prepare_sdk; exit ;;
esac
prepare_source
prepare_sdk
mkdir -p "$output" "$CARGO_HOME"
cd "$output"
bash "$source_dir/configure.sh" --target-arch=arm64 --build-name="$name" \
    --container-engine=steam-proton-podman --proton-sdk-image="$image"
# The upstream Makefile hardcodes /bin/bash, which only exists in the SDK.
# It reuses its first Makefile inside the container, so guard the override.
# shellcheck disable=SC2016
printf 'ifeq ($(CONTAINER),)\noverride SHELL := %s\nendif\ninclude Makefile\n' "$(command -v bash)" > Makefile.host
source_epoch=$(git -C "$source_dir" show -s --format=%ct "$rev")
make -f Makefile.host J=4 SOURCE_DATE_EPOCH="$source_epoch" redist
for file in proton compatibilitytool.vdf toolmanifest.vdf version; do
    test -s "redist/$file"
done
for bin in wine wineserver; do
    LC_ALL=C readelf -h "redist/files/bin-arm64/$bin" | grep 'Machine:.*AArch64'
done
# The upstream build also fetches Wine/Gecko/Mono/etc. and writes a timestamp.
# Record this artifact's exact hash; do not promise bit-identical redists yet.
tar -cf "$work/$name.tar" -C "$output" redist
sha256sum "$work/$name.tar" > "$work/$name.sha256"
printf 'Proton ARM64 redist: %s\n' "$work/$name.tar"
