{ lib, pkgs, ... }:

{
  # Let systemd-boot pick a firmware text mode based on the screen resolution.
  # This is a UEFI console mode, not a pixel-size setting or a KMS mode.
  boot.loader.systemd-boot = {
    enable = true;
    consoleMode = lib.mkDefault "auto";
  };
  boot.loader.efi.canTouchEfiVariables = true;
  boot.supportedFilesystems = [ "ntfs" ];
  services.openssh = {
    enable = true;
    # Rex on iOS needs the non-EtM SHA-256 MAC. Keep the existing EtM
    # algorithms first; do not enable any SHA-1 MACs.
    settings.Macs = [
      "hmac-sha2-512-etm@openssh.com"
      "hmac-sha2-256-etm@openssh.com"
      "umac-128-etm@openssh.com"
      "hmac-sha2-256"
    ];
  };

  # Locale
  i18n.defaultLocale = "en_US.UTF-8";
  time.timeZone = "Asia/Shanghai";

  # Shell
  programs.bash = {
    interactiveShellInit = ''
      if [[ $(${pkgs.procps}/bin/ps --no-header --pid=$PPID --format=comm) != "fish" && -z ''${BASH_EXECUTION_STRING} ]]
      then
        shopt -q login_shell && LOGIN_OPTION='--login' || LOGIN_OPTION=""
        exec ${pkgs.fish}/bin/fish $LOGIN_OPTION
      fi
    '';
  };
}
