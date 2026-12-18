{
  config,
  lib,
  pkgs,
  ...
}:
let
  host = import ./win-console-host.nix;
  python = pkgs.python3;
  ws = "${pkgs.python3Packages.websockets}/${python.sitePackages}";
  assets = "${pkgs.novnc}/share/webapps/novnc";
  web = pkgs.writeTextFile {
    name = "pc-win-console.py";
    text = builtins.readFile ./win-console.py;
    checkPhase = ''
      ${lib.getExe python} -ISB ${./win-console.test.py} "$target" ${assets} ${host} ${ws}
    '';
  };
  tailscale = lib.getExe' pkgs.tailscale "tailscale";
in
{
  config = lib.mkMerge [
    { system.build.pcWinConsole = web; }
    (lib.mkIf config.my.pc.gpuHandoff.enable {
      # Recreate the private VNC directory after a host reboot, not the VM or a
      # listener. qemu-libvirtd creates the socket; keke may connect to it only.
      systemd.tmpfiles.rules = [
        "d /run/pc-win-console 0770 root root -"
        "a+ /run/pc-win-console - - - - u:qemu-libvirtd:rwx,u:keke:--x,g::---,o::---,d:u::rwx,d:u:keke:rw-,d:g::---,d:o::---"
      ];

      systemd.services.pc-win-console-web = {
        description = "Private noVNC bridge for the current PC Windows guest";
        serviceConfig = {
          Type = "notify";
          User = "keke";
          RuntimeDirectory = "pc-win-web";
          RuntimeDirectoryMode = "0700";
          UMask = "0077";
          ExecStart = "${lib.getExe python} -ISBu ${web} ${assets} ${host} ${ws}";
          NoNewPrivileges = true;
          RestrictAddressFamilies = [ "AF_UNIX" ];
          LimitCORE = 0;
          MemoryMax = "400M";
          TimeoutStartSec = "12s";
          StandardOutput = "null";
          StandardError = "null";
        };
      };

      systemd.services.pc-win-console-tailnet = {
        description = "Temporary tailnet-only web console for PC Windows";
        bindsTo = [
          "pc-win-console-web.service"
          "tailscaled.service"
        ];
        after = [
          "pc-win-console-web.service"
          "tailscaled.service"
        ];
        serviceConfig = {
          Type = "exec";
          # Deliberately foreground: the mapping dies with this CLI session and
          # is not restored by tailscaled or a PC reboot. Never reset Serve's
          # config: the 443 model route can coexist with the console.
          ExecStart = "${tailscale} serve --https=8443 --bg=false --yes unix:/run/pc-win-web/web.sock";
          UMask = "0077";
          NoNewPrivileges = true;
          Restart = "no";
        };
      };
    })
  ];
}
