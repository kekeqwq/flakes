{
  lib,
  stdenv,
  fetchurl,
  dpkg,
  autoPatchelfHook,
  makeWrapper,
  rootfs,
}:
# Official upstream PPA build for ARMv8.2. This is a standalone Linux guest
# launcher for native probes, not the Steam emulator depot or a Wine DLL.
stdenv.mkDerivation {
  pname = "steam-fex-upstream";
  version = "2612";
  src = fetchurl {
    name = "fex-emu-armv8.2-2612-arm64.deb";
    url = "https://ppa.launchpadcontent.net/fex-emu/fex/ubuntu/pool/main/f/fex-emu-armv8.2/fex-emu-armv8.2_2612-1~n_arm64.deb";
    hash = "sha256-l8DpCYEXJQIHPMLFBQvA0i2A+fam4fnqKcxICpKqIvo=";
  };
  nativeBuildInputs = [
    dpkg
    autoPatchelfHook
    makeWrapper
  ];
  buildInputs = [ stdenv.cc.cc.lib ];
  dontUnpack = true;
  dontBuild = true;
  dontStrip = true;
  installPhase = ''
    runHook preInstall
    dpkg-deb -x "$src" unpacked
    mkdir -p "$out/libexec" "$out/bin" "$out/share/doc"
    install -m755 unpacked/usr/bin/{FEX,FEXServer} "$out/libexec"
    cp -r unpacked/usr/share/doc/fex-emu-armv8.2 "$out/share/doc/"
    makeWrapper "$out/libexec/FEX" "$out/bin/steam-fex-upstream" \
      --set FEX_ROOTFS ${rootfs}
    runHook postInstall
  '';
  meta = {
    platforms = [ "aarch64-linux" ];
    license = lib.licenses.mit;
    mainProgram = "steam-fex-upstream";
  };
}
