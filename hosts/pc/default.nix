{ config, pkgs, ... }:
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./storage.nix
    ./llama.nix
    ./qwen-image.nix
  ];

  # Keep the public OVMF and VirtIO paths referenced by the private domain alive.
  # Activation never defines a guest, creates storage or touches the LAN bridge.
  system.build.pcWindowsInstall = import ./windows-install.nix { inherit pkgs; };
  system.extraDependencies = [ config.system.build.pcWindowsInstall ];

  # Only the privileged system daemon manages the bridge and guest devices.
  # Do not grant keke membership in libvirtd/disk or enable session bridging.
  security.wrappers.qemu-bridge-helper.enable = false;
  users.groups.pc-swtpm = { };
  users.users.pc-swtpm = {
    isSystemUser = true;
    group = "pc-swtpm";
  };
  virtualisation.libvirtd = {
    enable = true;
    # libvirt 12.8 requires both libacl and libselinux to construct a guest's
    # private /dev, even on a non-SELinux host. No SELinux policy is enabled.
    package = pkgs.libvirt.overrideAttrs (old: {
      buildInputs = old.buildInputs ++ [ pkgs.libselinux ];
      # The storage driver links libselinux through Meson's secdriver_dep.
      mesonFlags = old.mesonFlags ++ [
        "-Dselinux=enabled"
        "-Dsecdriver_selinux=enabled"
      ];
    });
    allowedBridges = [ ];
    sshProxy = false;
    onBoot = "ignore";
    onShutdown = "shutdown";
    shutdownTimeout = 0; # Never time out a normal guest shutdown into a power cut.
    qemu = {
      package = pkgs.qemu_kvm;
      runAsRoot = false;
      swtpm.enable = true;
      # Without an explicit account libvirt falls back to root if tss is absent.
      verbatimConfig = ''
        namespaces = [ "mount" ]
        swtpm_user = "pc-swtpm"
        swtpm_group = "pc-swtpm"
        vnc_listen = "127.0.0.1"
      '';
    };
  };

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
