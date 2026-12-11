{ pkgs, ... }:
{
  # Surface-only diagnostics for unexpected resets while awake.
  systemd.services.denali-reset-lan-mirror = {
    description = "Mirror new Surface kernel journal messages to the LAN diagnostic receiver";
    wantedBy = [ "multi-user.target" ];
    after = [
      "NetworkManager.service"
      "systemd-journald.service"
    ];
    conflicts = [ "denali-reset-kernel-mirror.service" ];
    path = [ pkgs.systemd ];
    serviceConfig = {
      ExecStart = "${pkgs.python3}/bin/python3 ${./reset-lan-forward.py}";
      Restart = "always";
      RestartSec = "20s";
      DynamicUser = true;
      SupplementaryGroups = [ "systemd-journal" ];
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
      RestrictAddressFamilies = [
        "AF_UNIX"
        "AF_INET"
      ];
      IPAddressDeny = "any";
      IPAddressAllow = "192.168.2.1/32";
    };
    unitConfig.StartLimitIntervalSec = 0;
  };
}
