{ pkgs }:
let
  # Only spawn on a physical lid edge. Use this session's NIRI_SOCKET, not
  # another user's socket, and keep the Type Cover tablet switch unrelated.
  command = ''"${pkgs.python3}/bin/python3" "-IB" "${./lid-display.py}" "${pkgs.niri}/bin/niri" "${pkgs.systemd}/bin/busctl"'';
in
''
  switch-events {
      lid-close { spawn ${command} "close"; }
      lid-open { spawn ${command} "open"; }
  }
''
