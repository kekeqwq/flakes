# Invoked by the native Steam launcher. Do not replace an existing SDK path.
root=${1:?Steam root required}
link=${HOME:?}/.steam/sdk64

x86_sdk() {
    local header
    [[ -r $1/steamclient.so ]] || return 1
    header=$(LC_ALL=C readelf -h -- "$1/steamclient.so" 2>/dev/null) || return 1
    grep -Eq '^ *Class: *ELF64$' <<< "$header" && grep -Eq '^ *Machine: *Advanced Micro Devices X86-64$' <<< "$header"
}

if [[ -e $link || -L $link ]]; then
    if x86_sdk "$link"; then exit 0; fi
    printf '%s\n' "steam-arm64: retaining $link; it does not resolve to a valid x86-64 steamclient.so" >&2
    exit 0
fi
# On a fresh client install the Valve x86-64 files may appear only after
# the first client update. Native Steam must still be able to launch.
if x86_sdk "$root/linux64"; then
    if ! ln -sT -- "$root/linux64" "$link"; then
        printf '%s\n' "steam-arm64: could not create $link; existing files were not replaced" >&2
    fi
fi
