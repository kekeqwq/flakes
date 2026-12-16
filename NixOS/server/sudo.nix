{ config, lib, ... }:
{
  options.my.passwordlessSudo.enable = lib.mkEnableOption "passwordless sudo for keke";

  config.security.sudo.extraRules = lib.mkIf config.my.passwordlessSudo.enable (
    lib.mkAfter [
      {
        users = [ "keke" ];
        commands = [
          {
            command = "ALL";
            options = [ "NOPASSWD" ];
          }
        ];
      }
    ]
  );
}
