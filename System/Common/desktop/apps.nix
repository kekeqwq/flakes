{
  lib,
  pkgs,
  inputs,
  config,
  ...
}:
let
  hasPyCharm = builtins.elem pkgs.stdenv.hostPlatform.system [
    "aarch64-darwin"
    "aarch64-linux"
    "x86_64-linux"
  ];
  fonts = import ./font-policy.nix;
  ps = if pkgs.stdenv.hostPlatform.isDarwin then "/bin/ps" else "${pkgs.procps}/bin/ps";
  pycharmNixPython = pkgs.writeShellApplication {
    name = "pycharm-nix-python";
    text = ''
      exec ${config.my.pythonEnvironment}/bin/python3 -I ${./pycharm-nix-python.py} \
        --ps ${lib.escapeShellArg ps} --font-family ${lib.escapeShellArg fonts.latin} \
        --ide-version ${lib.escapeShellArg (lib.versions.majorMinor pkgs.pycharm.version)} "$@"
    '';
  };
in
{
  # GUI/tools used on both macOS and NixOS. Import this from both hosts.
  # Do not also list these in environment.systemPackages: on Darwin that
  # creates a second .app under /Applications/Nix Apps.
  myuser.hm = {
    xdg.configFile."mpv/mpv.conf".text = ''
      save-position-on-quit
      volume-max=300
      stop-screensaver=yes
    '';

    # PikPakTUI 0.0.56 reads ~/.config directly, not XDG_CONFIG_HOME.
    # Only manage preferences; login.toml and session.json stay local.
    home.file.".config/pikpaktui/config.toml" = {
      force = true;
      text = ''
        nerd_font = true
        cli_nerd_font = true
        sort_field = "created"
        sort_reverse = false
        player = "mpv"
        show_preview = true
        lazy_preview = true
        thumbnail_mode = "auto"
      '';
    };
    # JetBrains must be closed when editing its writable application settings.
    home.activation.pycharmNixPython = lib.mkIf hasPyCharm (
      inputs.home-manager.lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        run ${pycharmNixPython}/bin/pycharm-nix-python
      ''
    );
  };

  environment.systemPackages =
    with pkgs;
    [
      dbgate
      mpv
      pikpaktui
      scrcpy
    ]
    ++ lib.optionals hasPyCharm [
      pycharm
      pycharmNixPython
    ]
    # Match SpotX-Nix's supported platforms exactly. In particular, ARM Linux
    # must not evaluate the Spotify package or pull it into the system closure.
    ++
      lib.optionals
        (builtins.elem stdenv.hostPlatform.system [
          "aarch64-darwin"
          "x86_64-linux"
        ])
        [
          (spotify-spotx.override {
            # SpotX applies its free-tier patches by default. --premium skips them.
            spotxArgs = [
              "--hide"
            ]
            ++ lib.optionals stdenv.hostPlatform.isDarwin [
              # Prevent Spotify's macOS updater from replacing the Nix-built app.
              "--blockupdates"
            ];
          })
        ];
}
