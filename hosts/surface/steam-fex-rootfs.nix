{
  fetchurl,
  runCommand,
  squashfsTools,
  binutils,
  jq,
  xxHash,
}:
let
  upstream = fetchurl {
    name = "fex-arch-2026-08-11.sqsh";
    url = "https://rootfs.fex-emu.gg/ArchLinux/2026-08-11/ArchLinux.sqsh";
    hash = "sha256-XQwaOFkMaOXCWXwsiibS+AFwsbc4yFfWPhza2tpfXyo=";
  };
in
runCommand "fex-arch-rootfs-2026-08-11"
  {
    nativeBuildInputs = [ squashfsTools binutils jq xxHash ];
    passthru.image = upstream;
    # Do not patch, strip, wrap or rewrite foreign userspace libraries.
    dontFixup = true;
  }
  ''
    test "$(xxhsum -H3 ${upstream} | awk '{print $NF}')" = 23350f949fc1413d
    unsquashfs -no-progress -no-xattrs -processors "$NIX_BUILD_CORES" -d "$out" ${upstream}
    jq -e '.graphics_provider_v0 | .root == "./" and
      .architectures["x86_64-linux-gnu"].dri == "/usr/lib/dri" and
      .architectures["i386-linux-gnu"].dri == "/usr/lib32/dri"' "$out/graphics_provider.json"
    for elf in /usr/lib/ld-linux-x86-64.so.2 /usr/lib/libGLX_mesa.so.0 /usr/lib/dri/msm_dri.so; do
      readelf -h "$out$elf" | grep 'Machine:.*X86-64'
    done
    jq -e '.ICD.library_path | strings | length > 0' "$out/usr/share/vulkan/icd.d/freedreno_icd.x86_64.json"
  ''
