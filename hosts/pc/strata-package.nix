{ pkgs }:
let
  release = "v0.2.32";
  engineVersion = "0.1.81";
  archive = pkgs.fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/${release}/strata-q4-lite-${engineVersion}-linux-x86_64-hip-rx7900.tar.gz";
    sha256 = "b2474bd2978b7d0d4aa6d5cf74189a3efc644c85bab25d1364c7e3971dca49ae";
  };
  sourceArchive = pkgs.fetchurl {
    url = "https://codeload.github.com/Niko1221/Strata/tar.gz/refs/tags/${release}";
    sha256 = "56739174377756e9208592f61a81a2ce79bfc322ba8bf5d5ad2f6be738598361";
  };
  python = pkgs.python3.withPackages (
    p: with p; [
      numpy
      regex
      jinja2
      requests
      pyyaml
      pillow
      zstandard
    ]
  );
in
pkgs.runCommand "strata-hip-${engineVersion}" { passthru = { inherit python; }; } ''
  mkdir -p "$out/bin" "$out/libexec/engine" "$out/share/strata"
  tar -xf ${archive} -C "$out/libexec/engine"
  tar -xzf ${sourceArchive} --strip-components=2 -C "$out/share/strata" --wildcards '*/terminal/*'
  ${pkgs.patch}/bin/patch --batch --fuzz=0 -d "$out/share/strata" -p1 < ${./strata-repeated-token.patch}
  (cd "$out/share/strata" && ${pkgs.lib.getExe python} -B -m unittest serve.test_reasoning_loop_recovery)

  for exe in strata strata-vision; do
    test -x "$out/libexec/engine/$exe"
    cat > "$out/bin/$exe" <<EOF
  #!${pkgs.runtimeShell}
  export LD_LIBRARY_PATH="${pkgs.stdenv.cc.cc.lib}/lib:$out/libexec/engine:/run/opengl-driver/lib"
  exec ${pkgs.stdenv.cc.bintools.dynamicLinker} "$out/libexec/engine/$exe" "\$@"
  EOF
    chmod +x "$out/bin/$exe"
  done
  test -f "$out/share/strata/serve/server.py"
''
