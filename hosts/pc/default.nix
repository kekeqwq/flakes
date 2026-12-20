{
  config,
  lib,
  pkgs,
  ...
}:
let
  gpuHandoffGate = import ./gpu-handoff-gate.nix;
in
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./storage.nix
    ./strata.nix
    ./qwen-image.nix
    ./gpu-handoff.nix
    ./gpu-handoff-boot-tests.nix
    ./win-console.nix
  ];

  # Keep the public OVMF and VirtIO paths referenced by the private domain alive.
  # Activation never defines a guest, creates storage or touches the LAN bridge.
  system.build.pcWindowsInstall = import ./windows-install.nix { inherit pkgs; };
  system.extraDependencies = [ config.system.build.pcWindowsInstall ];

  # An on-demand report, not a service or a privileged switching wrapper.
  system.build.pcGpuStatus = pkgs.writeTextFile {
    name = "gpu-status";
    destination = "/bin/gpu-status";
    executable = true;
    text =
      "#!${pkgs.python3}/bin/python3 -ISB\n"
      + builtins.replaceStrings [ "@handoffGate@" ] [ gpuHandoffGate ] (
        import ./model-script.nix ./gpu-status.py
      );
    checkPhase = ''
      ${pkgs.python3}/bin/python3 -ISB ${./gpu-status.test.py} "$target"
    '';
  };
  environment.systemPackages = [ config.system.build.pcGpuStatus ];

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
  my.pc.gpuHandoff = {
    enable = true;
    splitPciTrial = true;
    vfioDisableIdleD3 = true;
    windowsControl = true;
    windowsPerformance = true;
    # Only the temporary passthrough XML gets this ID. Without it Windows
    # reported AMD vDisplay instead of the physical GC553PRO and SAMZHE.
    windowsHypervVendorTrial = true;
  };

  # Stage 2 only. Both xHCIs must remain available throughout both initrd
  # unlocks. Neither a switch to this generation nor a service restart may
  # take ports away from a running desktop. Failure must not block login.
  systemd.services.pc-windows-usb = {
    description = "Reserve the isolated PC xHCI for Windows after both disk unlocks";
    wantedBy = [ "multi-user.target" ];
    wants = [ "libvirtd.service" ];
    after = [
      "local-fs.target"
      "libvirtd.service"
    ];
    before = [
      "libvirt-guests.service"
      "greetd.service"
    ];
    restartIfChanged = false;
    unitConfig = {
      RefuseManualStart = true;
      ConditionPathExists = [
        "/run/booted-system/etc/systemd/system/pc-windows-usb.service"
        "!/run/pc-windows-usb"
      ];
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = 50;
      ExecStart = "${lib.getExe' config.system.build.pcGpuHandoff "pc-gpu-handoff-controller"} reserve-boot-usb";
    };
  };

  # Conditions gate *new starts* only. The handoff must still let the existing
  # compositor exit normally and confirm that no locker or GPU user remains.
  # With no handoff in progress, greetd autologin and idle locking are unchanged.
  systemd.user.services = lib.genAttrs [ "niri" "pipewire" "pipewire-pulse" "wireplumber" ] (_: {
    overrideStrategy = "asDropin";
    unitConfig.ConditionPathExists = "!${gpuHandoffGate}";
  });
  systemd.user.sockets = lib.genAttrs [ "pipewire" "pipewire-pulse" ] (_: {
    overrideStrategy = "asDropin";
    unitConfig.ConditionPathExists = "!${gpuHandoffGate}";
  });
  systemd.services.greetd.unitConfig.ConditionPathExists = "!${gpuHandoffGate}";
  systemd.services.pc-strata.unitConfig.ConditionPathExists = "!${gpuHandoffGate}";

  # The GC553PRO is a local USB monitoring path, not the remote display.
  # The always-connected SAMZHE HDMI emulator supplies the remote output.
  my.desktop.niri.outputs = ''
    output "HDMI-A-1" {
        mode "2560x1440@119.998"
        scale 2
    }
    output "HDMI-A-2" {
        mode "1920x1080@60.000"
        scale 1
        focus-at-startup
    }
  '';

  my.sunshine = {
    enable = true;
    capture = "HDMI-A-2";
    proxy = false;
    # Niri's direct Wayland screencopy keeps the SAMZHE output without a
    # portal chooser. KMS capture could stream only the cursor after get.
    settings = {
      sunshine_name = "pc";
      capture = "wlr";
    };
  };

  # Ryzen 7 5700X3D, Radeon Navi 32, Intel AX200 and I225-V. Use the
  # ordinary in-tree drivers and distribution firmware.
  hardware.cpu.amd.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;
  boot.initrd.availableKernelModules = [ "nvme" ];

  # Chosen for this fresh installation from the locked 27.05 package set.
  system.stateVersion = "27.05";
}
