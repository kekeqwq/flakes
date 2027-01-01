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
        move_mode = "picker"
        show_help_bar = true
        quota_bar_style = "bar"
        cli_nerd_font = true
        border_style = "rounded"
        color_scheme = "vibrant"
        show_preview = true
        columns = 2
        column_min_width = 28
        inline_thumbnails = false
        inline_thumbnail_size = "tiny"
        thumbnail_placeholders = true
        folder_stats = false
        cli_folder_stats = false
        lazy_preview = true
        preview_max_size = 65536
        thumbnail_mode = "auto"
        thumbnail_size = "medium"
        sort_field = "name"
        sort_reverse = false
        playback_quality = "original"
        download_jobs = 1
        update_check = "notify"
        sort_field = "created"
        sort_reverse = false
        player = "mpv"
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
