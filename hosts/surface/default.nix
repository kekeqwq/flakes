{
  config,
  lib,
  inputs,
  ...
}:
let
  dailyBoot = inputs.surface.denaliDailyBoot;
in
{
  imports = [
    ../../NixOS/desktop/baseline.nix
    ./sunshine-output.nix
    ./storage.nix
    ./steam-arm64.nix
    inputs.surface.nixosModules.default
    inputs.surface.nixosModules.denali-qce-experiment
    # Test machine: verify the AC-disconnect wake comparator in the normal
    # host configuration while retaining Gen 30 as the verified rollback.
    inputs.surface.nixosModules.denali-deep-ac-wake-comparison
    inputs.surface.nixosModules.denali-zfs-mainline
    inputs.surface.nixosModules.fullio-reference-render
    inputs.surface.nixosModules.fullio-reference-clock-audit
  ];

  networking.hostName = "surface";
  networking.networkmanager.enable = true;

  # This Surface kernel does not ship CONFIG_TUN. Rex only needs inbound
  # SSH, which Tailscale's userspace network stack can forward without TUN.
  services.tailscale.interfaceName = "userspace-networking";

  # Rex on iOS requires the non-EtM SHA-256 MAC. Keep the existing EtM
  # algorithms ahead of this compatibility fallback; no SHA-1 MACs.
  services.openssh.settings.Macs = [
    "hmac-sha2-512-etm@openssh.com"
    "hmac-sha2-256-etm@openssh.com"
    "umac-128-etm@openssh.com"
    "hmac-sha2-256"
  ];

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
      # TODO-#1: retain the current touch PM policy and test bounded A1
      # recovery when the internal OLED is enabled after a closed-lid wake.
      a1Diagnostic = true;
      retainAcrossSuspend = true;
      panelRecovery = true;
    };
    # Disable the unused QCE node so the two ICC providers can synchronize.
    power.disableUnusedQce = true;
    power.disableUnusedUfsIce = true;
    power.cpuThermalGuard = true;
    # Temporary Denali-only CXSD/AOSD comparator; default hardware flake remains stock.
    power.gmuBindingTrial = true;
    # Release the idle protected playback graph before normal suspend.
    power.fullioDeepSuspendUser = "keke";
    # Compare LPASS clock release only after the GMU/CX path is fixed.
    power.fullioDeepWaitForWsaIdle = true;
    privateFirmwareDirectory = "/var/lib/surface-firmware";
    # This device lacks an accessible factory Bluetooth address.
    bluetoothAddress = "02:11:5A:AD:00:01";
  };
  # SAM and Qualcomm report the same physical pack. Display the SAM gauge.
  my.desktop.battery.device = "BAT1";
  my.desktop.performance.thermalZonePattern = "cpu[0-9].*-thermal|cpuss[0-9].*-thermal";
  my.desktop.niri.outputs = config.surface.devices.denali.niriOutputs;
  my.desktop.niri.touchOutput = "eDP-1";
  # Stream the physical external display without creating a virtual output.
  my.sunshine = {
    enable = true;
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
  boot.kernelParams = [ "mem_sleep_default=deep" ];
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
  # Keep the known-good Gen 30 entry when adding the next test generation.
  boot.loader.systemd-boot.configurationLimit = 10;
}
