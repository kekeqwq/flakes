# Standalone, opt-in user unit. Not imported by the NixOS base.
{ pkgs }:
let
  python = pkgs.python3.withPackages (ps: [
    ps.telethon
    ps.qrcode
  ]);
  program = pkgs.writeShellScript "hezu-surge-ios" ''
    set -eu
    umask 077
    ulimit -c 0
    export HEZU_OUTLOOK=${import ./outlook.nix { inherit pkgs; }}
    export PATH=${
      pkgs.lib.makeBinPath [
        pkgs.bark-server
        pkgs.systemd
      ]
    }
    exec ${python}/bin/python3 -Iu ${./monitor.py} "$@"
  '';
in
pkgs.linkFarm "hezu-surge-ios" {
  "bin/hezu-surge-ios" = program;
  "lib/systemd/user/hezu-surge-ios.service" = ./hezu-surge-ios.service;
}
