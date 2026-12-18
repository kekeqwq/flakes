# The official Graph PowerShell module supports personal accounts, delegated
# Mail.Send and device login without an Outlook installation on the server.
{ pkgs }:
let
  graph =
    pkgs.runCommand "Microsoft.Graph.Authentication-2.42.0"
      {
        src = pkgs.fetchurl {
          url = "https://www.powershellgallery.com/api/v2/package/Microsoft.Graph.Authentication/2.42.0";
          hash = "sha256-Jbcw1CLJ/UHhBUPtUkeUoWpQGtR9MA37uOqGHDDzuAI=";
        };
        nativeBuildInputs = [ pkgs.unzip ];
      }
      ''
        unzip -q "$src" -d "$out"
        test -f "$out/Microsoft.Graph.Authentication.psd1"
      '';
  # MSAL uses libsecret on Linux. Never attach to the desktop session or its
  # login keyring. This secrets-only daemon exits with its private D-Bus.
  session = pkgs.writeShellScript "hezu-mail-session" ''
    set -eu
    export GNOME_KEYRING_CONTROL="$XDG_RUNTIME_DIR/keyring"
    mkdir -m 700 "$GNOME_KEYRING_CONTROL"
    ${pkgs.gnome-keyring}/bin/gnome-keyring-daemon --daemonize --unlock \
      --components=secrets --control-directory="$GNOME_KEYRING_CONTROL" \
      < "$HOME/key" >/dev/null
    export LD_LIBRARY_PATH=${pkgs.lib.makeLibraryPath [ pkgs.libsecret ]}
    export DOTNET_EnableDiagnostics=0 POWERSHELL_UPDATECHECK=Off POWERSHELL_TELEMETRY_OPTOUT=1
    exec ${pkgs.powershell}/bin/pwsh -NoProfile -NonInteractive -File ${./outlook.ps1} \
      ${graph}/Microsoft.Graph.Authentication.psd1 "$1"
  '';
in
pkgs.writeShellScript "hezu-outlook" ''
  set -eu
  umask 077
  cd "$HOME"
  export PATH=${
    pkgs.lib.makeBinPath [
      pkgs.coreutils
      pkgs.dbus
    ]
  }
  exec ${pkgs.util-linux}/bin/flock -w 15 -E 75 .lock \
    dbus-run-session --dbus-daemon=${pkgs.dbus}/bin/dbus-daemon -- ${session} "$1"
''
