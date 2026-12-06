{ inputs, pkgs, ... }:
let
  # Use only the audited native client, Valve runtime and 4K host launcher.
  # No x86 client, host FEX/binfmt, VM, global overlay or firewall changes.
  src = inputs.steam-arm64-src.outPath;
  client = pkgs.callPackage (src + "/package.nix") { channel = "publicbeta"; };
  runtime = pkgs.callPackage (src + "/runtime.nix") { };
  runtimeLibs = pkgs.callPackage (src + "/runtime-libs.nix") {
    steam-runtime-arm64 = runtime;
  };
  fhs = pkgs.callPackage (src + "/fhs.nix") {
    steam-runtime-arm64 = runtime;
    steam-runtime-arm64-libs = runtimeLibs;
  };
  rootfs = pkgs.callPackage ./steam-fex-rootfs.nix { };
  upstreamFex = pkgs.callPackage ../../pkgs/steam-fex-upstream.nix { inherit rootfs; };
  sdk64 = pkgs.writeShellApplication {
    name = "surface-steam-sdk64";
    runtimeInputs = with pkgs; [
      binutils
      coreutils
      gnugrep
    ];
    text = builtins.readFile ./steam-sdk64-link.sh;
  };
  proton = pkgs.callPackage ../../pkgs/steam-proton-arm64/redist.nix {
    name = "Proton-Experimental-11.0-ARM64-9b2d233";
    hash = "sha256-Nqc70PBD4m99BZZuGjy6ElWXDni/SYGpU/5gzvqWXlU=";
  };
  nativeLauncher = pkgs.callPackage (src + "/launcher.nix") {
    guest = false;
    channel = "publicbeta";
    steam-arm64-client = client;
    steam-arm64-fhs = fhs;
    steam-x86-rootfs = null;
    extraCompatTools = [ proton ];
    muvm = null;
  };
  launcher = nativeLauncher.overrideAttrs (old: {
    buildCommand = old.buildCommand + ''
      script="$out/bin/steam-arm64"
      substituteInPlace "$script" \
        --replace-fail 'export STEAM_COMPAT_GRAPHICS_PROVIDER=/run/fex-emu/rootfs/graphics_provider.json' \
                       'export STEAM_COMPAT_GRAPHICS_PROVIDER=${rootfs}/graphics_provider.json' \
        --replace-fail 'ln -sfn -- "$steam_root/steamrtarm64" "$HOME/.steam/bin64"' \
                       'ln -sfn -- "$steam_root/steamrtarm64" "$HOME/.steam/bin64"
      ${pkgs.lib.getExe sdk64} "$steam_root"'
      test -s ${rootfs}/graphics_provider.json
      ${pkgs.bash}/bin/bash -n "$script"
    '';
  });
in
{
  assertions = [
    {
      assertion = pkgs.stdenv.hostPlatform.isAarch64;
      message = "The Surface Steam launcher requires AArch64.";
    }
  ];

  environment.systemPackages = [
    launcher
    upstreamFex
  ];
}
