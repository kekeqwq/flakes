{
  lib,
  python3,
  stdenv,
  makeWrapper,
  wrapGAppsHook3,
  gobject-introspection,
  gtk3,
  gtk-layer-shell,
  brightnessctl,
  pulseaudio,
  networkmanager,
  bluez,
  iproute2,
}:

let
  # Wrapped interpreter: `gi` must be importable at runtime.
  python = python3.withPackages (ps: [
    ps.pygobject3
    ps.pycairo
  ]);
in
stdenv.mkDerivation {
  pname = "keke-waybar-panel";
  version = "1";

  dontUnpack = true;
  nativeBuildInputs = [
    makeWrapper
    wrapGAppsHook3
    gobject-introspection
  ];
  buildInputs = [
    gtk3
    gtk-layer-shell
  ];
  dontWrapGApps = false;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/bin" "$out/share/keke-waybar-panel"
    cp ${./panel.py} "$out/share/keke-waybar-panel/panel.py"
    cp ${./panel.css} "$out/share/keke-waybar-panel/panel.css"
    cp ${./geometry.py} "$out/share/keke-waybar-panel/geometry.py"
    cp ${./calendar_grid.py} "$out/share/keke-waybar-panel/calendar_grid.py"
    cp ${./performance.py} "$out/share/keke-waybar-panel/performance.py"
    ${python}/bin/python3 ${./performance.test.py} ${./performance.py}
    cp ${./actions.py} "$out/share/keke-waybar-panel/actions.py"
    cp ${./sudo_prompt.py} "$out/share/keke-waybar-panel/sudo_prompt.py"
    ${python}/bin/python3 ${./actions.test.py} ${./actions.py}
    ${python}/bin/python3 ${./sudo_prompt.test.py} ${./sudo_prompt.py}
    ${python}/bin/python3 ${./geometry.test.py} ${./geometry.py}
    ${python}/bin/python3 ${./calendar_grid.test.py} ${./calendar_grid.py}
    ${python}/bin/python3 -c "import ast; ast.parse(open('${./panel.py}').read())"
    makeWrapper ${python}/bin/python3 "$out/bin/keke-waybar-panel" \
      "''${gappsWrapperArgs[@]}" \
      --add-flags "$out/share/keke-waybar-panel/panel.py" \
      --prefix PATH : ${
        lib.makeBinPath [
          brightnessctl
          pulseaudio
          networkmanager
          bluez
          iproute2
        ]
      } \
      --set KEKE_PANEL_CSS "$out/share/keke-waybar-panel/panel.css" \
      --prefix GI_TYPELIB_PATH : "$GI_TYPELIB_PATH"
    runHook postInstall
  '';

  meta.mainProgram = "keke-waybar-panel";
}
