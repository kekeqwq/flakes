{
  anki,
  ffmpeg,
  lib,
  makeWrapper,
  symlinkJoin,
}:
symlinkJoin {
  name = "anki-${anki.version}-with-ffmpeg";
  inherit (anki) pname version;
  meta = removeAttrs anki.meta [ "outputsToInstall" ];
  paths = [
    anki
    anki.man
  ];
  nativeBuildInputs = [ makeWrapper ];

  # Migaku probes both commands via PATH before trying its own downloads.
  # Keep the dependency in Anki's environment, including desktop launches.
  postBuild = ''
    wrapProgram "$out/bin/anki" --prefix PATH : ${lib.makeBinPath [ ffmpeg ]}
  '';
}
