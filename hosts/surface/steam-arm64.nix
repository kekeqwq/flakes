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
  launcher = pkgs.callPackage (src + "/launcher.nix") {
    guest = false;
    channel = "publicbeta";
    steam-arm64-client = client;
    steam-arm64-fhs = fhs;
    steam-x86-rootfs = null;
    muvm = null;
  };
in
{
  assertions = [
    {
      assertion = pkgs.stdenv.hostPlatform.isAarch64;
      message = "The Surface Steam launcher requires AArch64.";
    }
  ];

  environment.systemPackages = [ launcher ];
}
