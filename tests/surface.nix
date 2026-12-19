{ pkgs, surface }:
let
  cfg = surface.config;
  lib = pkgs.lib;
  keeper = cfg.systemd.user.services.fullio-endpoint-keeper;
  holder = cfg.systemd.user.services.fullio-graph-holder;
  nativeTouch = cfg.surface.devices.denali.touchscreen.native.enable;
  mainBar = cfg.home-manager.users.keke.programs.waybar.settings.mainBar;
  appearance = cfg.my.desktop.appearance.files;
  touchPopups = [
    "custom/control-center"
    "custom/network"
    "wireplumber"
    "backlight"
    "bluetooth"
  ];
  packages = cfg.environment.systemPackages ++ cfg.home-manager.users.keke.home.packages;
  names = map (p: p.pname or (p.name or "")) packages;
  excluded = [
    "spotify"
    "spotify-spotx"
    "discord"
    "snipaste"
    "via"
    "steam"
  ];
in
assert surface.pkgs.stdenv.hostPlatform.system == "aarch64-linux";
assert cfg.my.desktop.enable && cfg.programs.niri.enable;
assert cfg.surface.devices.denali.enable;
# The daily host must not silently opt into build-only hardware experiments.
assert nativeTouch && cfg.surface.devices.denali.touchscreen.native.panelRecovery;
assert !cfg.surface.devices.denali.touchscreen.native.pen.enable;
assert !cfg.surface.devices.denali.iris.enable;
assert !cfg.surface.devices.denali.vbusCutoff.enable;
assert cfg.services.iptsd.enable == !nativeTouch;
assert (cfg.systemd.services ? denali-iptsd) == !nativeTouch;
assert
  (lib.any (p: lib.hasPrefix "mshw0485_touch-candidate-" p.name) cfg.boot.extraModulePackages)
  == nativeTouch;
assert cfg.boot.kernelPackages.kernel.pname == "surface-mainline";
assert lib.any (
  patch: patch.name == "denali-lpass-fsgen-pm-order"
) cfg.boot.kernelPackages.kernel.kernelPatches;
assert cfg.boot.kernelPackages.kernel.modDirVersion == "7.4.0-rc4-Surface";
assert lib.all
  (name: lib.any (patch: patch.name == name) cfg.boot.kernelPackages.kernel.kernelPatches)
  [
    "denali-deep-ac-wake-comparison"
    "denali-adreno-gmu-driver-v2-build-only"
  ];
assert builtins.elem "qcom_glink_smem.denali_deep_ac_wake_compare=1" cfg.boot.kernelParams;
assert cfg.surface.devices.denali.power.fullioDeepWaitForWsaIdle;
assert lib.hasInfix "--wait-wsa-idle"
  cfg.systemd.services.systemd-suspend.serviceConfig.ExecStartPre;
assert cfg.boot.initrd.supportedFilesystems.zfs;
assert cfg.boot.supportedFilesystems.zfs;
assert cfg.boot.zfs.package.drvPath == cfg.boot.zfs.modulePackage.drvPath;
assert lib.versionAtLeast cfg.boot.zfs.package.version "2.4.99";
assert
  lib.count (p: p.drvPath == cfg.boot.zfs.modulePackage.drvPath) cfg.boot.extraModulePackages == 1;
assert cfg.networking.hostId == "594eff80";
assert cfg.boot.zfs.devNodes == "/dev/mapper/cryptroot";
assert !cfg.boot.zfs.forceImportRoot && !cfg.boot.zfs.forceImportAll;
assert cfg.boot.zfs.requestEncryptionCredentials == false;
assert cfg.boot.zfs.extraPools == [ ];
assert builtins.elem "zfs" cfg.boot.initrd.kernelModules;
assert builtins.elem "dev-mapper-cryptroot.device"
  cfg.boot.initrd.systemd.services.zfs-import-surfacepool.requires;
assert builtins.elem "dev-mapper-cryptroot.device"
  cfg.boot.initrd.systemd.services.zfs-import-surfacepool.after;
assert cfg.boot.initrd.systemd.units."dev-mapper-cryptroot.device".overrideStrategy == "asDropin";
assert cfg.boot.initrd.luks.devices.cryptroot.timeout == null;
assert
  cfg.boot.initrd.systemd.services."systemd-cryptsetup@cryptroot".overrideStrategy == "asDropin";
assert lib.hasInfix "JobTimeoutSec=infinity"
  cfg.boot.initrd.systemd.units."dev-mapper-cryptroot.device".text;
assert builtins.elem "default.target" holder.wantedBy;
assert builtins.elem "default.target" keeper.wantedBy;
assert lib.hasSuffix " 0" keeper.serviceConfig.ExecStart;
assert keeper.serviceConfig.Restart == "no" && cfg.security.rtkit.enable;
assert !(cfg.systemd.user.services ? fullio-audio-monitor);
assert builtins.all (
  name: !(lib.hasPrefix "sp11-fullio-" name || lib.hasPrefix "fullio-audio-" name)
) names;
assert cfg.hardware.deviceTree.name == "qcom/x1e80100-microsoft-denali-oled.dtb";
assert lib.hasInfix cfg.surface.devices.denali.niriOutputs cfg.my.desktop.niri.outputs;
assert lib.hasInfix ''output "Virtual-1"'' cfg.my.desktop.niri.outputs;
assert lib.hasInfix "disable-cursor-plane" cfg.my.desktop.niri.extraConfig;
assert lib.hasInfix "lid-close { spawn " cfg.my.desktop.niri.extraConfig;
assert lib.hasInfix "lid-open { spawn " cfg.my.desktop.niri.extraConfig;
assert cfg.my.desktop.battery.device == "BAT1";
assert mainBar.battery.bat == "BAT1";
assert lib.all (
  name:
  let
    module = mainBar.${name};
  in
  lib.hasPrefix "KEKE_PANEL_TOUCH_OUTPUT=${lib.escapeShellArg "eDP-1"} " module.on-touch-tap
  && lib.hasSuffix module.on-click module.on-touch-tap
) touchPopups;
assert !(cfg.environment.sessionVariables ? FD_MESA_DEBUG);
assert cfg.home-manager.users.keke.programs.ghostty.settings.background-opacity == [ 0.70 ];
assert cfg.networking.hostName == "surface" && cfg.networking.networkmanager.enable;
assert cfg.system.stateVersion == "27.05";
assert cfg.surface.devices.denali.keyboard.hhkb.enable;
assert cfg.fileSystems."/boot".device == "/dev/disk/by-partlabel/surface-efi";
assert cfg.fileSystems."/boot".fsType == "vfat";
assert cfg.fileSystems."/".device == "surfacepool/root";
assert cfg.fileSystems."/nix".device == "surfacepool/nix";
assert lib.all
  (
    path:
    cfg.fileSystems.${path}.fsType == "zfs"
    && cfg.fileSystems.${path}.neededForBoot
    && builtins.elem "zfsutil" cfg.fileSystems.${path}.options
  )
  [
    "/"
    "/nix"
  ];
assert !(cfg.fileSystems ? "/home");
assert builtins.elem "local-fs.target" cfg.systemd.services.zfs-mount.requiredBy;
assert cfg.swapDevices == [ ];
assert builtins.elem "nohibernate" cfg.boot.kernelParams;
assert builtins.elem "mem_sleep_default=deep" cfg.boot.kernelParams;
assert cfg.services.logind.settings.Login.HandlePowerKey == "suspend";
assert cfg.services.logind.settings.Login.HandleLidSwitch == "ignore";
assert cfg.systemd.services.denali-power-key-wake.requiredBy == [ "systemd-suspend.service" ];
assert cfg.systemd.services.denali-power-key-wake.before == [ "systemd-suspend.service" ];
assert cfg.systemd.services.denali-power-key-wake.serviceConfig.Type == "oneshot";
assert cfg.services.logind.settings.Login.HandleLidSwitchExternalPower == "ignore";
assert cfg.services.logind.settings.Login.HandleLidSwitchDocked == "ignore";
assert cfg.services.logind.settings.Login.IdleAction == "ignore";
assert
  cfg.systemd.sleep.settings.Sleep == {
    AllowSuspend = true;
    MemorySleepMode = "deep";
    SuspendState = "mem";
    AllowHibernation = false;
    AllowHybridSleep = false;
    AllowSuspendThenHibernate = false;
  };
assert cfg.surface.devices.denali.power.fullioDeepSuspendUser == "keke";
assert lib.hasInfix "denali-fullio-suspend.py"
  cfg.systemd.services.systemd-suspend.serviceConfig.ExecStartPre;
assert cfg.my.luks.enable && cfg.boot.initrd.systemd.fido2.enable;
# No LVM volumes are used, but initrd LVM tooling installs the dm udev rules.
assert cfg.boot.initrd.services.lvm.enable;
assert cfg.boot.plymouth.enable;
assert cfg.my.luks.fido2.deviceTimeoutSeconds == 10;
assert cfg.boot.initrd.systemd.services.plymouth-fido2-wait.wantedBy == [ "sysinit.target" ];
assert !(cfg.boot.initrd.systemd.services ? denali-fido-cold-trace);
assert lib.all (m: builtins.elem m cfg.boot.initrd.kernelModules) [
  "phy-qcom-eusb2-repeater"
  "phy-qcom-qmp-combo"
  "phy-snps-eusb2"
];
assert cfg.surface.devices.denali.boot.earlyDisplay;
assert cfg.surface.devices.denali.boot.earlyBrightnessPercent == 100;
assert lib.hasInfix ''ATTR{brightness}="4095"'' cfg.boot.initrd.services.udev.rules;
assert lib.all (m: builtins.elem m cfg.boot.initrd.kernelModules) [
  "dispcc-x1e80100"
  "gpucc-x1e80100"
  "qcom_glink_smem"
  "qrtr"
  "pmic_glink"
  "pmic_glink_altmode"
  "ps883x"
];
assert lib.hasInfix "softdep pmic_glink pre: qrtr"
  cfg.boot.initrd.systemd.contents."/etc/modprobe.d/denali-display.conf".text;
assert !lib.any (p: p == "keep_bootcon" || lib.hasPrefix "earlycon=" p) cfg.boot.kernelParams;
assert !(cfg.boot.initrd.systemd.services ? denali-preunlock-display);
assert cfg.boot.initrd.luks.devices.cryptroot.device == "/dev/disk/by-partlabel/surface-cryptroot";
assert
  cfg.boot.initrd.luks.cryptoModules == [
    "aes"
    "xts"
    "sha256"
    "sha512"
    "input_leds"
  ];
assert lib.all (opt: builtins.elem opt cfg.boot.initrd.luks.devices.cryptroot.crypttabExtraOpts) [
  "fido2-device=auto"
  "fido2-pin=no"
  "fido2-up=yes"
  "tries=0"
];
assert cfg.services.sunshine.enable && !cfg.my.sunshine.proxy;
assert cfg.my.sunshine.virtual && !cfg.services.sunshine.capSysAdmin;
assert cfg.services.sunshine.settings.output_name == "Virtual-1";
assert cfg.services.sunshine.settings.capture == "wlr";
assert cfg.services.sunshine.package.strictVirtualOutput;
assert cfg.systemd.services.sunshine-virtual-display.serviceConfig.Type == "oneshot";
assert builtins.elem "niri.service" cfg.systemd.user.services.sunshine.partOf;
assert lib.hasInfix "sunshine-virtual-ready"
  cfg.systemd.user.services.sunshine.serviceConfig.ExecStartPre;
assert
  map builtins.baseNameOf cfg.my.desktop.niri.patches == [ "denali-niri-lock-replug-check.patch" ];
assert cfg.boot.loader.systemd-boot.configurationLimit >= 5;
assert nativeTouch && cfg.my.desktop.niri.touchOutput == "eDP-1";
assert cfg.services.sunshine.settings.upnp == "disabled";
assert !(cfg.services.nginx.virtualHosts ? sunshine-proxy);
assert !cfg.services.qemuGuest.enable;
assert !cfg.boot.loader.grub.enable && cfg.boot.loader.systemd-boot.enable;
assert cfg.boot.loader.systemd-boot.consoleMode == "auto";
assert !lib.any (lib.hasPrefix "plymouth.use-simpledrm") cfg.boot.kernelParams;
assert cfg.system.activationScripts.surfacePrivateFirmware.deps == [ "udevd" ];
assert cfg.security.sudo.enable;
assert lib.any (
  rule:
  rule.users == [ "keke" ]
  && rule.groups == [ ]
  && lib.any (
    cmd: builtins.isAttrs cmd && cmd.command == "ALL" && cmd.options == [ "NOPASSWD" ]
  ) rule.commands
) cfg.security.sudo.extraRules;
assert cfg.security.sudo.wheelNeedsPassword;
assert
  cfg.services.openssh.enable && !(cfg.services.openssh.settings.PermitEmptyPasswords or false);
assert !(lib.hasInfix "Match User keke" cfg.services.openssh.extraConfig);
assert !(cfg.security.pam.services.sshd.rules.auth ? surface-test-keke);
assert cfg.security.pam.services.sudo.u2f.enable;
assert cfg.security.pam.services.sudo-i.u2f.enable;
assert cfg.environment.etc."security/flakes-u2f-keys".enable;
assert lib.hasInfix "pam_u2f.so" cfg.security.pam.services.swaylock-key.text;
assert !cfg.programs.steam.enable;
assert builtins.all (name: !(builtins.elem name names)) excluded;
assert builtins.all (p: lib.meta.availableOn surface.pkgs.stdenv.hostPlatform p) packages;
assert builtins.isString cfg.system.build.toplevel.drvPath;
assert builtins.isString cfg.system.build.uki.drvPath;
pkgs.runCommand "surface-formal-desktop-boundaries"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.zstd
      pkgs.cpio
      pkgs.kmod
    ];
  }
  ''
    bash ${./surface-initrd-cover.sh} ${cfg.system.build.initialRamdisk}/initrd
    bash ${./surface-cryptroot-attach.sh} ${../NixOS/server/luks-attach-with-recovery.sh}
    python3 -IB ${./surface-lid.py} ${../hosts/surface/lid-display.py}
    # Check the validated files actually loaded by both appearance modes.
    for kdl in ${appearance.light."niri.kdl"} ${appearance.dark."niri.kdl"}; do
      test "$(grep -Ec '^output "Virtual-1"' "$kdl")" -eq 1
      test "$(grep -Ec '^[[:space:]]*disable-cursor-plane[[:space:]]*$' "$kdl")" -eq 1
      for edge in close open; do
        test "$(grep -Ec "^[[:space:]]*lid-$edge " "$kdl")" -eq 1
        grep -F "lid-$edge { spawn " "$kdl" | grep -F '"${../hosts/surface/lid-display.py}"' \
          | grep -F "\"$edge\"; }" >/dev/null
      done
      if grep -Eq '^[[:space:]]*(disable-direct-scanout|keep-laptop-panel-on-when-lid-is-closed)\b' "$kdl"; then
        exit 1
      fi
    done
    touch "$out"
  ''
