{ inputs, ... }:
{
  # Personal server: Rex over SSH runs as the authenticated Linux user.
  # The server base already enables linger for this account.
  myuser.hm =
    { config, lib, ... }:
    {
      imports = [ inputs.rex.homeManagerModules.default ];

      services.rex.enable = true;
      # Leave existing SSH client configuration alone. No public listener.
      programs.rex.sshGuard = false;

      # Rex's SSH bootstrap also checks this path when the remote command's
      # non-interactive PATH does not include the Home Manager profile.
      home.file.".local/bin/rex".source = lib.getExe config.programs.rex.package;
    };
}
