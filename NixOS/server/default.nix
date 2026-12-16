{ lib, ... }:
{
  imports = [
    ../../System/Common
    ./sys.nix
    ./services.nix
    ./rex.nix
    ./qbittorrent.nix
    ./luks.nix
    ./security-keys.nix
    ./sudo.nix
  ];

  # Only the physical short power press and lid close initiate sleep through
  # logind. Desktop idle policy may lock the session, but never suspends it.
  services.logind.settings.Login = {
    HandlePowerKey = "suspend";
    HandlePowerKeyLongPress = "ignore";
    HandleLidSwitch = "suspend";
    HandleLidSwitchExternalPower = "suspend";
    HandleLidSwitchDocked = "suspend";
    HandleSuspendKey = "ignore";
    HandleSuspendKeyLongPress = "ignore";
    HandleHibernateKey = "ignore";
    HandleHibernateKeyLongPress = "ignore";
    IdleAction = "ignore";
  };

  # If UPower is enabled, keep critical-battery protection without letting
  # its default HybridSleep policy initiate automatic suspend.
  services.upower.criticalPowerAction = lib.mkDefault "PowerOff";

  # Linux-specific, non-graphical account defaults. Shell/editor/Git/Pi and
  # other portable terminal tools come from System/Common above.
  myuser.users = {
    isNormalUser = true;
    # Start the per-user Emacs and Rex services before login.
    linger = true;
    extraGroups = [ "wheel" ];
  };
  myuser.hm.home.stateVersion = lib.mkDefault "24.11";
}
