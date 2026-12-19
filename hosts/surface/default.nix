{
  config,
  lib,
  inputs,
  pkgs,
  ...
}:
let
  dailyBoot = inputs.surface.denaliDailyBoot;
in
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./storage.nix
    ./steam-arm64.nix
    inputs.surface.nixosModules.default
    inputs.surface.nixosModules.denali-qce-experiment
    inputs.surface.nixosModules.denali-zfs-mainline
    inputs.surface.nixosModules.fullio-reference-render
    inputs.surface.nixosModules.fullio-reference-clock-audit
  ];

  networking.hostName = "surface";
  my.passwordlessSudo.enable = true;
  networking.networkmanager.enable = true;

  # This Surface kernel does not ship CONFIG_TUN. Rex only needs inbound
  # SSH, which Tailscale's userspace network stack can forward without TUN.
  services.tailscale.interfaceName = "userspace-networking";

  # First installation on NixOS 27.05; never bump on rebuild.
  system.stateVersion = "27.05";

  security.rtkit.enable = true;
  # The gen6 first boot stalled its journal right at zfs-mount while the
  # boot animation kept rendering, then reset to firmware. Keep the journal
  # persistent from PID 1's start (no volatile flush burst racing zfs-mount)
  # and leave stuck-task breadcrumbs if the storage layer wedges again.
  services.journald.settings.Journal = {
    Storage = "persistent";
  };
  boot.kernel.sysctl = {
    "kernel.hung_task_timeout_secs" = "120";
    "kernel.hung_task_check_interval_secs" = "60";
    "kernel.hung_task_warnings" = "10";
  };
  surface.devices.denali = {
    enable = true;
    boot = {
      earlyDisplay = true;
      earlyBrightnessPercent = 100;
    };
    keyboard.hhkb.enable = true;
    # Keep the native touch stack on whichever daily kernel is selected.
    touchscreen.native = {
      enable = true;
      # A successful warm ON after long deep sleep delivered IRQs but no
      # Heat frames. Use the driver's normal OFF/cold-init path and retain
      # the bounded OLED-gated A1 retry for cold initialization.
      a1Diagnostic = true;
      retainAcrossSuspend = false;
      panelRecovery = true;
    };
    # Disable the unused QCE node so the two ICC providers can synchronize.
    power.disableUnusedQce = true;
    power.disableUnusedUfsIce = true;
    power.cpuThermalGuard = true;
    # Release the idle protected playback graph and wait for WSA runtime
    # suspend before deep, without changing the speaker protection path.
    power.fullioDeepSuspendUser = "keke";
    power.fullioDeepWaitForWsaIdle = true;
    privateFirmwareDirectory = "/var/lib/surface-firmware";
    # This device lacks an accessible factory Bluetooth address.
    bluetoothAddress = "02:11:5A:AD:00:01";
  };
  # SAM and Qualcomm report the same physical pack. Display the SAM gauge.
  my.desktop.battery.device = "BAT1";
  my.desktop.performance.thermalZonePattern = "cpu[0-9].*-thermal|cpuss[0-9].*-thermal";
  my.desktop.niri.outputs = config.surface.devices.denali.niriOutputs;
  # Opt in to the already-tested patch only on this OLED host.
  my.desktop.niri.patches = [
    (
      assert
        pkgs.niri.version == "26.04"
        && pkgs.niri.src.outputHash == "sha256-ehSMsSpE+0k8r+2Vseu8kangsYxToZv3vinynsDp9zs=";
      "${inputs.surface}/pkgs/patches/denali-niri-lock-replug-check.patch"
    )
  ];
  my.desktop.niri.touchOutput = "eDP-1";
  # Crossing from the 1x DP output back to the 2x OLED flashed on Gen 55.
  # Composite the cursor on this host; keep 120 Hz and direct scanout eligible.
  # Niri keeps the last output lit. Only use global DPMS for a sole OLED.
  my.desktop.niri.extraConfig = ''
    debug {
        disable-cursor-plane
    }
  ''
  + (import ./lid-display.nix { inherit pkgs; });
  my.sunshine = {
    enable = true;
    virtual = true;
    proxy = false;
    settings.sunshine_name = "surface";
  };

  my.luks = {
    enable = true;
    name = "cryptroot";
    device = "/dev/disk/by-partlabel/surface-cryptroot";
    fido2.enable = true;
  };
  # The Type-C host controller is built in, but its board PHY suppliers
  # are modular. Load them before the initrd attempts FIDO2 discovery.
  boot.initrd.kernelModules = [
    "phy-qcom-eusb2-repeater"
    "phy-qcom-qmp-combo"
    "phy-snps-eusb2"
  ];

  # This volume uses LUKS2 AES-XTS; cryptsetup handles key derivation
  # through OpenSSL/libargon2, not the optional kernel AF_ALG interface.
  # Do not request the generic initrd list's unbuilt legacy ciphers.
  boot.initrd.luks.cryptoModules = [
    "aes"
    "xts"
    "sha256"
    "sha512"
    "input_leds"
  ];
  # Keep the defaults set by luksroot.nix: its lvm2 package supplies the
  # device-mapper udev rules and dmsetup for the encrypted root.
  # The hardware flake owns the mainline kernel and the protected FullIO/VA-before-WSA patch stack.
  boot.kernelPackages = lib.mkOverride 30 dailyBoot.kernelPackages;
  # The explicit native-touch module may replace only this DTB, not the kernel.
  hardware.deviceTree.package = lib.mkOverride 60 dailyBoot.dtbs;
  # The kernel default also applies before systemd runs; an unsupported
  # deep mode must not silently fall back to s2idle in systemd-sleep.
  boot.kernelParams = dailyBoot.kernelParams ++ [ "mem_sleep_default=deep" ];
  # Closing the Type Cover should not initiate suspend, on AC or on battery.
  # Keep the shared short power-key action (suspend) and idle action (ignore).
  services.logind.settings.Login = {
    HandleLidSwitch = lib.mkForce "ignore";
    HandleLidSwitchExternalPower = lib.mkForce "ignore";
    HandleLidSwitchDocked = lib.mkForce "ignore";
  };
  # Reapply the tested device-level permissions before each suspend, even
  # after driver rebind. Do not touch shared IRQs, USB power or the PMIC key.
  systemd.services.denali-power-key-wake = {
    description = "Prepare Surface suspend with PMIC power-key wake";
    requiredBy = [ "systemd-suspend.service" ];
    before = [ "systemd-suspend.service" ];
    serviceConfig.Type = "oneshot";
    script = ''
      set -eu
      key=/sys/bus/platform/drivers/pm8941-pwrkey/c42d000.spmi:pmic@0:pon@1300:pwrkey/power/wakeup
      if [[ ! -r "$key" || $(<"$key") != enabled ]]; then
        echo "Surface PMIC power-key wake is not enabled; refusing suspend" >&2
        exit 1
      fi
      devices=(/sys/bus/platform/devices/{a600000.usb,a800000.usb,gpio-keys}/power/wakeup)
      for wakeup in "''${devices[@]}"; do
        if [[ ! -w "$wakeup" ]]; then
          echo "Missing Surface wake attribute: $wakeup" >&2
          exit 1
        fi
      done
      for wakeup in "''${devices[@]}"; do
        printf 'disabled\n' >"$wakeup"
        [[ $(<"$wakeup") == disabled ]]
      done
    '';
  };
  systemd.sleep.settings.Sleep = {
    AllowSuspend = true;
    MemorySleepMode = "deep";
    SuspendState = "mem";
    AllowHibernation = false;
    AllowHybridSleep = false;
    AllowSuspendThenHibernate = false;
  };
  boot.loader.timeout = 5;
  # The 888 MiB ESP needs room for both systemd-boot's staged files and
  # Denali's private UKIs. Four generations keep the booted one plus three
  # rollbacks, so the system that is running survives the deployment of the
  # next one instead of having its own UKI pruned mid-install. Measured
  # 2026-12-17: each generation UKI is ~55 MiB (Gen 52 56.2, Gen 53/54 54.7),
  # the ESP also carries ~134 MiB of Image/initrd files that no boot entry
  # references, and 309 MiB of 888 MiB was used. Four UKIs therefore project
  # to ~361 MiB used and ~527 MiB free, leaving room for one staged ~56 MiB
  # UKI. Recheck the last booted generation is still selectable before each
  # deployment, and raise this further only after redoing that arithmetic.
  # Keep the four existing bootable generations (52–55) through this switch.
  boot.loader.systemd-boot.configurationLimit = 5;
}
