{
  config,
  pkgs,
  lib,
  ...
}:
{
  # Ghostty starts the login shell. macOS will not switch to a shell
  # that is missing from /etc/shells.
  programs.fish.enable = true;
  myuser.users.shell = pkgs.fish;
  environment.shells = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin [ pkgs.fish ];

  myuser.hm = {
    programs.starship = {
      enable = true;
      enableFishIntegration = true;
      settings = {
        # Explicitly place host identity first; keep all other default modules.
        format = "$os$hostname$all";
        os = {
          disabled = false;
          format = "[$symbol]($style) ";
          style = "bold cyan";
          symbols = {
            Macos = "";
            NixOS = "";
          };
        };
        hostname = {
          ssh_only = false;
          trim_at = ".";
          format = "[$hostname]($style) · ";
          style = "bold cyan";
        };
      };
    };

    # Fish 4.3 can freeze old defaults into unmanaged conf.d files. Keep the
    # declared setup, removing only files identified as that auto-migration.
    # Never erase fish_variables, history or user-authored conf.d scripts.
    home.activation.removeFishFrozenDefaults = {
      after = [ "writeBoundary" ];
      before = [ ];
      data = ''
        for name in fish_frozen_theme.fish fish_frozen_key_bindings.fish; do
          file="$HOME/.config/fish/conf.d/$name"
          if [ -f "$file" ] && [ ! -L "$file" ] && \
            ${pkgs.gnugrep}/bin/grep -q 'This file was created by fish when upgrading to version 4.3' "$file"; then
            rm -- "$file"
          fi
        done
      '';
    };

    programs.fish = {
      enable = true;

      functions.e = {
        description = "Connect to the managed Emacs server in this terminal";
        wraps = "emacsclient";
        body = ''
          command ${
            config.home-manager.users.${config.myuser.name}.programs.emacs.finalPackage
          }/bin/emacsclient --tty --alternate-editor=false $argv
        '';
      };

      interactiveShellInit = ''
        set fish_greeting # Disable greeting
        set -g fish_cursor_default block
        set -g fish_cursor_insert block
        set -g fish_cursor_replace_one block
        set -g fish_cursor_replace block
        set -g fish_cursor_visual block
        alias ls="exa"
      '';
    };
  };
}
