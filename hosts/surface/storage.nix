{
  config,
  lib,
  pkgs,
  ...
}:
let
  pool = "surfacepool";
  mapper = "/dev/mapper/cryptroot";
  mapperUnit = "dev-mapper-cryptroot.device";
  luks = config.my.luks;
  native = "${config.boot.initrd.systemd.package}/bin/systemd-cryptsetup";
  # This adapter handles only the tested Surface crypttab contract. Fail the
  # build rather than silently dropping future keyfile/header/activation flags.
  opts = "tries=0,fido2-device=auto,fido2-pin=no,fido2-up=yes,fido2-uv=no,token-timeout=${toString luks.fido2.deviceTimeoutSeconds}s";
  attach = pkgs.writeShellScript "surface-cryptroot-attach" (
    builtins.readFile ../../NixOS/server/luks-attach-with-recovery.sh
  );
  checkedAttach =
    pkgs.runCommand "surface-checked-cryptroot-attach"
      {
        crypttab = config.boot.initrd.systemd.contents."/etc/crypttab".source;
        expected = "cryptroot ${luks.device} - ${opts}";
      }
      ''
        grep -Fxq -- "$expected" "$crypttab" || { echo 'Unexpected Surface crypttab; review the recovery path.' >&2; exit 1; }
        cp ${attach} "$out"
      '';
  earlyDataset = dataset: {
    device = "${pool}/${dataset}";
    fsType = "zfs";
    # The datasets retain native mountpoint properties, not legacy mounts.
    # Only the two early mounts have to be declared for NixOS's initrd.
    options = [ "zfsutil" ];
    neededForBoot = true;
  };
in
{
  networking.hostId = "594eff80";
  boot.supportedFilesystems = lib.mkForce [
    "zfs"
    "vfat"
  ];
  boot.zfs = {
    devNodes = mapper;
    forceImportRoot = false;
    forceImportAll = false;
    requestEncryptionCredentials = false;
  };

  boot.initrd.systemd = {
    storePaths = [ checkedAttach ];
    # Keep the generator's device ordering, keyring, infinite service timeout
    # and detach action. Only the attach command gains a bounded failover.
    services."systemd-cryptsetup@cryptroot" = {
      overrideStrategy = "asDropin";
      serviceConfig.ExecStart = [
        ""
        "${checkedAttach} ${native} cryptroot ${luks.device} ${opts}"
      ];
    };
    # Wait for FIDO2 or the recovery passphrase before the ZFS import starts.
    services."zfs-import-${pool}" = {
      requires = [ mapperUnit ];
      after = [ mapperUnit ];
    };
    units.${mapperUnit} = {
      overrideStrategy = "asDropin";
      text = ''
        [Unit]
        JobTimeoutSec=infinity
        JobRunningTimeoutSec=infinity
      '';
    };
  };

  fileSystems = {
    "/boot" = {
      device = "/dev/disk/by-partlabel/surface-efi";
      fsType = "vfat";
      options = [ "umask=0077" ];
    };
    "/" = earlyDataset "root";
    "/nix" = earlyDataset "nix";
  };

  # ZFS mounts /home by property along with any later automatic datasets.
  # Do not start the normal system with an empty /home on the root dataset
  # if the expected dataset is missing or failed to mount.
  systemd.services.zfs-mount = {
    requiredBy = [ "local-fs.target" ];
    before = [ "local-fs.target" ];
    serviceConfig.ExecStartPost = pkgs.writeShellScript "surface-check-zfs-home" ''
      set -eu
      test "$(${lib.getExe' pkgs.util-linux "findmnt"} -nro SOURCE,FSTYPE --mountpoint /home)" = "${pool}/home zfs"
    '';
  };

  swapDevices = [ ];
}
