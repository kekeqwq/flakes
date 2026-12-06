{
  binutils,
  gnutar,
  requireFile,
  runCommand,
  name,
  hash,
}:
let
  archiveName = "${name}.tar";
  source = requireFile {
    name = archiveName;
    inherit hash;
    message = ''
      Import the verified ARM64 Proton redist archive (${archiveName}):
        nix store prefetch-file --name ${archiveName} --expected-hash '${hash}' file:///absolute/path/${archiveName}
      To build from source on AArch64, run .#steam-proton-arm64-build; do not
      substitute a Steam-managed tool or archive with a different checksum.
    '';
  };
in
runCommand name
  {
    nativeBuildInputs = [
      binutils
      gnutar
    ];
    # The original ELF loader and relative layout belong to SteamRT4.
    dontFixup = true;
  }
  ''
    mkdir -p "$out"
    tar --extract --file ${source} --directory "$out" --strip-components=1 redist
    test -x "$out/proton"
    test -s "$out/filelock.py"
    test -s "$out/version"
    grep -F '"${name}"' "$out/compatibilitytool.vdf"
    grep -E '"require_tool_appid"[[:space:]]+"4185400"' "$out/toolmanifest.vdf"
    # A complete redist uses the pre-built template and never creates a
    # default prefix or restores SteamPipe files directly in the store.
    test -s "$out/files/share/default_pfx_arm64/system.reg"
    test ! -e "$out/steampipe_fixups.json"
    test ! -e "$out/dist"
    for f in files/bin-arm64/wine files/bin-arm64/wineserver; do
      test -x "$out/$f"
      readelf -h "$out/$f" | grep 'Machine:.*AArch64'
    done
    for f in wow64fex arm64ecfex; do
      test -s "$out/files/lib/wine/aarch64-windows/lib$f.dll"
      test -e "$out/files/share/default_pfx_arm64/drive_c/windows/system32/lib$f.dll"
      readelf -h "$out/files/lib/wine/aarch64-unix/lib$f.so" | grep 'Machine:.*AArch64'
    done
  ''
