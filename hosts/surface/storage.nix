{ lib, pkgs, ... }:
let
  pool = "surfacepool";
  mapper = "/dev/mapper/cryptroot";
  mapperUnit = "dev-mapper-cryptroot.device";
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
