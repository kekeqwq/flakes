{
  config,
  lib,
  pkgs,
  ...
}:
let
  gate = import ./gpu-handoff-gate.nix;
  controller = pkgs.writeTextFile {
    name = "pc-gpu-handoff-controller";
    destination = "/bin/pc-gpu-handoff-controller";
    executable = true;
    text =
      "#!${pkgs.python3}/bin/python3 -ISB\n"
      +
        builtins.replaceStrings
          [
            "@gate@"
            "@status@"
            "@consoleHost@"
            "@splitPci@"
            "@windowsControl@"
            "@windowsHypervVendorTrial@"
            "@windowsPerformance@"
            "@windowsUsb@"
          ]
          [
            gate
            (lib.getExe' config.system.build.pcGpuStatus "gpu-status")
            (import ./win-console-host.nix)
            (if config.my.pc.gpuHandoff.splitPciTrial then "yes" else "no")
            (if config.my.pc.gpuHandoff.windowsControl then "yes" else "no")
            (if config.my.pc.gpuHandoff.windowsHypervVendorTrial then "yes" else "no")
            (if config.my.pc.gpuHandoff.windowsPerformance then "yes" else "no")
            (if config.my.pc.gpuHandoff.windowsUsb then "yes" else "no")
          ]
          (import ./model-script.nix ./gpu-handoff.py);
    checkPhase = ''
      ${pkgs.python3}/bin/python3 -ISB ${./gpu-handoff.test.py} "$target"
    '';
  };
  command = pkgs.writeShellApplication {
    name = "vpc";
    text = ''
      help() {
        echo 'Usage: vpc <start|stop|drop|get|status>   (run on pc, e.g. over SSH from Rex)

        start          Start Windows with virtual VGA. Linux keeps the RX 7800 XT and models.
        stop           Shut down VGA-only Windows normally; close its web console.
        drop           Give Windows the RX 7800 XT and HDMI audio. Keep virtual VGA.
                       Busy model jobs block the switch. Niri quits without unlocking.
        ${lib.optionalString config.my.pc.gpuHandoff.windowsUsb ''
          USB (drop/get) All ports of 0e:00.3 follow Windows until shutdown; 02:00.0 stays on Linux.
                         Eject mounted USB disks before switching. VGA-only start leaves USB alone.
        ''}
        get            Shut down passthrough Windows normally and return the GPU to Linux.
                       Restore desktop autologin, the existing idle lock and an empty router.
        get --headless  Legacy alias for get. No mode injects a synthetic HDMI display.
        ${lib.optionalString config.my.pc.gpuHandoff.splitPciTrial ''
          drop --detach-only  Diagnostic: park both functions on VFIO without starting Windows.
          get --park          Diagnostic: stop Windows but leave both functions parked on VFIO.
          get --unprobe       Diagnostic: from parked, only unbind the GPU from VFIO (no native probe).
        ''}
        status [--json] Read-only host, GPU and guest status (no sudo).
        --help         Show this manual.

        start/drop print a Tailscale HTTPS console link. No Mac forward or public Funnel.
        A shutdown timeout never forces Windows off. Inspect guest and PCI state before recovery.
        After a Linux reboot, Linux owns the GPU; Windows and the console do not autostart.
        Mutating commands use normal PC sudo in an attended terminal.'
      }
      case "''${1:-}" in
        ""|--help|-h|help) help ;;
        status)
          shift
          if [[ $# -gt 1 || ( $# -eq 1 && $1 != --json ) ]]; then help >&2; exit 2; fi
          exec ${lib.getExe' config.system.build.pcGpuStatus "gpu-status"} "$@"
          ;;
        start|stop|drop|get)
          if [[ ! -t 0 ]] || ! [[ $# -eq 1 || ( $# -eq 2 && ( ( $1 == get && ( $2 == --headless ${lib.optionalString config.my.pc.gpuHandoff.splitPciTrial "|| $2 == --park || $2 == --unprobe"} ) ) ${lib.optionalString config.my.pc.gpuHandoff.splitPciTrial "|| ( $1 == drop && $2 == --detach-only )"} ) ) ]]; then
            help >&2; exit 2
          fi
          io=(--pipe --property=RuntimeMaxSec=480)
          # Drop may wait for the operator before exiting the desktop. A PTY
          # delivers Ctrl-C and terminal hangup to the waiting controller.
          if [[ $1 == drop && $# -eq 1 ]] && ${
            if config.my.pc.gpuHandoff.windowsPerformance then "true" else "false"
          }; then
            io=(--pty)
          fi
          exec /run/wrappers/bin/sudo -- ${lib.getExe' pkgs.systemd "systemd-run"} \
            --unit=pc-vpc-"$1" --wait "''${io[@]}" --collect \
            --property=Type=exec --property=LimitCORE=0 \
            -- ${lib.getExe' controller "pc-gpu-handoff-controller"} "$@"
          ;;
        *) help >&2; exit 2 ;;
      esac
    '';
  };
in
{
  # Explicitly opt in only after validating the locked-session path on hardware.
  options.my.pc.gpuHandoff = {
    enable = lib.mkEnableOption "attended PC GPU handoff commands";
    windowsControl = lib.mkEnableOption "the dedicated Windows GPU/Sunshine control channel under attended testing";
    windowsHypervVendorTrial = lib.mkEnableOption "a temporary Windows Hyper-V vendor ID for AMD physical display detection testing";
    windowsPerformance = lib.mkEnableOption "the PC-only 14-vCPU, 53-GiB GPU passthrough and transactional ZFS ARC budget";
    windowsUsb = lib.mkEnableOption "libvirt-managed PC xHCI passthrough during Windows GPU handoff";
    splitPciTrial = lib.mkEnableOption ''
      the PC-only trial that separates guest shutdown from native PCI reattach
    '';
    vfioDisableIdleD3 = lib.mkEnableOption ''
      the PC-only VFIO idle D3 workaround while testing managed GPU return
    '';
  };
  config = lib.mkMerge [
    {
      system.build.pcGpuHandoff = controller;
      system.build.pcGpuHandoffCommands = command;
    }
    (lib.mkIf config.my.pc.gpuHandoff.enable {
      environment.systemPackages = [ config.system.build.pcGpuHandoffCommands ];
      assertions = [
        {
          assertion = !config.my.pc.gpuHandoff.windowsPerformance || config.my.pc.gpuHandoff.windowsControl;
          message = "PC Windows performance profile requires controlled guest shutdown";
        }
        {
          assertion = !config.my.pc.gpuHandoff.windowsControl || config.my.pc.gpuHandoff.splitPciTrial;
          message = "PC Windows GPU control requires split PCI return";
        }
        {
          assertion = !config.my.pc.gpuHandoff.windowsUsb || config.my.pc.gpuHandoff.windowsControl;
          message = "PC USB passthrough requires the controlled split handoff";
        }
      ];
      systemd.tmpfiles.rules = lib.optionals config.my.pc.gpuHandoff.windowsControl [
        "d /run/pc-win-control 0770 root qemu-libvirtd -"
      ];
      # VFIO decides at probe/close whether the PCI function may runtime
      # suspend. This does not change amdgpu.runpm or other native drivers.
      environment.etc."modprobe.d/pc-vfio-handoff.conf" =
        lib.mkIf config.my.pc.gpuHandoff.vfioDisableIdleD3
          {
            text = "options vfio-pci disable_idle_d3=1\n";
          };
    })
  ];
}
