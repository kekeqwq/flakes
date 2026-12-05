# Read the built public initrd, not the stage-2 module tree or private UKI.
set -euo pipefail
initrd=$1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
zstd -dc < "$initrd" | cpio -it --quiet > "$tmp/list"
for m in surface_aggregator surface_aggregator_registry surface_aggregator_hub surface_hid_core surface_hid; do
	grep -Eq "/$m\\.ko(\\.(zst|xz|gz))?$" "$tmp/list" || { echo "missing initrd input driver: $m" >&2; exit 1; }
done
# These enumerators have separate modaliases; modprobe surface_hid alone
# cannot discover them. Test the actual depmod alias index used by udev.
mapfile -t aliases < <(grep '/modules.alias.bin$' "$tmp/list")
[[ ${#aliases[@]} == 1 ]]
moddir=${aliases[0]%/modules.alias.bin}
[[ $moddir == nix/store/*/lib/modules/* ]]
(cd "$tmp" && zstd -dc < "$initrd" | cpio -id --quiet "$moddir/modules.*.bin")
root="$tmp/${moddir%/lib/modules/*}"
release=${moddir##*/}
check_alias() {
	modprobe -C /dev/null -d "$root" -S "$release" --resolve-alias "$1" | grep -Fx "$2"
}
check_alias 'platform:surface_aggregator_platform_hub' surface_aggregator_registry
check_alias 'ssam:d00c00t01i0Ef00' surface_aggregator_hub
check_alias 'ssam:d01c15t02i01f00' surface_hid
