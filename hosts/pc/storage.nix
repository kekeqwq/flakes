{
  config,
  lib,
  pkgs,
  ...
}:
let
  pool = "pcpool";
  luks = config.my.luks;
  members = {
    pcroota = luks.device;
    pcrootb = luks.extraDevices.pcrootb;
  };
  mapperUnit = name: "dev-mapper-${name}.device";
  mapperUnits = map mapperUnit (builtins.attrNames members);
  native = "${config.boot.initrd.systemd.package}/bin/systemd-cryptsetup";
  opts = "tries=0,fido2-device=auto,fido2-pin=no,fido2-up=yes,fido2-uv=no,token-timeout=${toString luks.fido2.deviceTimeoutSeconds}s";
  attach = pkgs.writeShellScript "pc-luks-attach" (
    builtins.readFile ../../NixOS/server/luks-attach-with-recovery.sh
  );
  checkedAttach =
    pkgs.runCommand "pc-checked-luks-attach"
      {
        crypttab = config.boot.initrd.systemd.contents."/etc/crypttab".source;
      }
      ''
        ${lib.concatStringsSep "\n" (
          lib.mapAttrsToList (name: device: ''
            grep -Fxq -- '${name} ${device} - ${opts}' "$crypttab" || { echo 'Unexpected crypttab for ${name}' >&2; exit 1; }
          '') members
        )}
        cp ${attach} "$out"
      '';
  earlyDataset = dataset: {
    device = "${pool}/${dataset}";
    fsType = "zfs";
    options = [ "zfsutil" ];
    neededForBoot = true;
  };
in
{
  networking.hostId = "999a8ebf";
  my.luks = {
    enable = true;
    name = "pcroota";
    device = "/dev/disk/by-partuuid/a94b6797-cbdb-4d16-8829-1ab620e8e356";
    extraDevices.pcrootb = "/dev/disk/by-partuuid/a14ad84d-4de8-472d-9524-dd76cf45690c";
    fido2.enable = true;
  };
  # 7.3.10 saw repeated GPU bus loss; tracking the 7.3 series is not enough.
  # Pin only the kernel. Build ZFS and other modules with the current package set.
  boot.kernelPackages =
    let
      source = builtins.fetchTree {
        type = "github";
        owner = "NixOS";
        repo = "nixpkgs";
        rev = "8ac91319e85142e36882c2bd7188850690198c97";
        narHash = "sha256-VqIbs7P2LNHwp8QxeOs+kiAmpsOM3ybJbWFu1GjTkIw=";
      };
      kernel = (import source { system = pkgs.stdenv.hostPlatform.system; }).linuxPackages_7_3.kernel;
    in
    assert kernel.version == "7.3.9";
    pkgs.linuxPackagesFor kernel;
  boot.supportedFilesystems = [ "zfs" ];
  boot.zfs = {
    devNodes = "/dev/mapper";
    forceImportRoot = false;
    forceImportAll = false;
    requestEncryptionCredentials = false;
  };

  boot.initrd.systemd = {
    storePaths = [ checkedAttach ];
    services =
      lib.mapAttrs' (
        name: device:
        lib.nameValuePair "systemd-cryptsetup@${name}" (
          {
            overrideStrategy = "asDropin";
            serviceConfig.ExecStart = [
              ""
              "${checkedAttach} ${native} ${name} ${device} ${opts}"
            ];
          }
          # Only one request talks to the physical authenticator at a time.
          // lib.optionalAttrs (name == "pcrootb") {
            requires = [
              (mapperUnit "pcroota")
              "systemd-cryptsetup@pcroota.service"
            ];
            after = [
              (mapperUnit "pcroota")
              "systemd-cryptsetup@pcroota.service"
            ];
          }
        )
      ) members
      // {
        "zfs-import-${pool}" = {
          requires = mapperUnits;
          after = mapperUnits;
        };
      };
    units = lib.genAttrs mapperUnits (_: {
      overrideStrategy = "asDropin";
      text = ''
        [Unit]
        JobTimeoutSec=infinity
        JobRunningTimeoutSec=infinity
      '';
    });
  };

  fileSystems = {
    "/boot" = {
      device = "/dev/disk/by-partuuid/1c277abd-e7ba-46f2-9778-2371a1d21be6";
      fsType = "vfat";
      options = [ "umask=0077" ];
    };
    "/" = earlyDataset "root";
    "/nix" = earlyDataset "nix";
  };
  # Preserve native ZFS mounting; fail rather than log into an empty /home.
  systemd.services.zfs-mount = {
    requiredBy = [ "local-fs.target" ];
    before = [ "local-fs.target" ];
    serviceConfig.ExecStartPost = pkgs.writeShellScript "pc-check-zfs-home" ''
      set -eu
      test "$(${lib.getExe' pkgs.util-linux "findmnt"} -nro SOURCE,FSTYPE --mountpoint /home)" = "${pool}/home zfs"
    '';
  };
  swapDevices = [ ];
}
