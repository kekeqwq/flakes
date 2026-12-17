{ pkgs, ... }:
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./storage.nix
    ./llama.nix
    ./qwen-image.nix
  ];

  # An offline installer definition only. No VM, disk or network is created at activation.
  system.build.pcWindowsInstall = import ./windows-install.nix { inherit pkgs; };

  networking.hostName = "pc";
  networking.networkmanager.enable = true;

  # The only attached display is the HDMI capture card (A/Vaux GC553PRO).
  # Keep the desktop at its 1440p120 mode with an enlarged scale; Sunshine is
  # assigned to this connector only and creates no virtual output.
  my.desktop.niri.outputs = ''
    output "HDMI-A-1" {
        mode "2560x1440@119.998"
        scale 2
    }
  '';

  my.sunshine = {
    enable = true;
    capture = "HDMI-A-1";
    proxy = false;
    settings.sunshine_name = "pc";
  };

  # Ryzen 7 5700X3D, Radeon Navi 32, Intel AX200 and I225-V. Use the
  # ordinary in-tree drivers and distribution firmware.
  hardware.cpu.amd.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;
  boot.initrd.availableKernelModules = [ "nvme" ];

  # Chosen for this fresh installation from the locked 27.05 package set.
  system.stateVersion = "27.05";
}
