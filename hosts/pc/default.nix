{ ... }:
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./storage.nix
  ];

  # The upstream AppImage download is unreliable during installation.
  my.desktop.snipaste.enable = false;

  networking.hostName = "pc";
  networking.networkmanager.enable = true;

  # Ryzen 7 5700X3D, Radeon Navi 32, Intel AX200 and I225-V. Use the
  # ordinary in-tree drivers and distribution firmware.
  hardware.cpu.amd.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;
  boot.initrd.availableKernelModules = [ "nvme" ];

  # Chosen for this fresh installation from the locked 27.05 package set.
  system.stateVersion = "27.05";
}
