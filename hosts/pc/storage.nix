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
  # Use the newest vanilla kernel supported by the root pool's ZFS module.
  boot.kernelPackages =
    let
      inherit (config.boot.zfs.package) kernelModuleAttribute;
      # Nixpkgs keeps throwing aliases for removed branches in vanillaPackages.
      available = lib.filter (ps: (builtins.tryEval ps).success) (
        builtins.attrValues pkgs.linuxKernel.vanillaPackages
      );
      newestFirst = lib.sort (a: b: lib.versionOlder b.kernel.version a.kernel.version) available;
      supported = ps: !ps.${kernelModuleAttribute}.meta.broken;
    in
    lib.findFirst supported (throw "PC: no ZFS-compatible kernel in Nixpkgs") newestFirst;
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
