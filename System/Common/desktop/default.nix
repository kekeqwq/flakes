{ lib, ... }:
{
  options.my.desktop.snipaste.enable = lib.mkOption {
    type = lib.types.bool;
    default = true;
    description = "Include the x86-64 Linux Snipaste app, tray service and clipboard binding.";
  };
  # Shared graphical programs only. Merely importing Common must not install
  # these on a headless Linux server.
  imports =
    map
      (
        path:
        {
          config,
          lib,
          pkgs,
          inputs,
          ...
        }@args:
        {
          _file = toString path;
          config = lib.mkIf config.my.desktop.enable (import path args);
        }
      )
      [
        ./fonts.nix
        ./apps.nix
        ./emacs.nix
        ./emacs-fonts.nix
        ./emacs-rime.nix
        ./ghostty.nix
        ./playwright.nix
        ./snipaste.nix
      ];
}
