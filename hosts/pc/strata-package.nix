{
  pkgs,
  glimmer ? false,
}:
let
  # Each engine must use the serve frontend from its own release. Keep the
  # validated Qwen build (including its local recovery patch) independent.
  release = if glimmer then "v0.2.49" else "v0.2.32";
  engineVersion = if glimmer then "0.1.101" else "0.1.81";
  component = if glimmer then "strata-glimmer" else "strata-q4-lite";
  archive = pkgs.fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/${release}/${component}-${engineVersion}-linux-x86_64-hip-rx7900.tar.gz";
    sha256 =
      if glimmer then
        "0158939e28d04698816b0aadcb954ec1f1ed6762a84e4b679293968f1237a195"
      else
        "b2474bd2978b7d0d4aa6d5cf74189a3efc644c85bab25d1364c7e3971dca49ae";
  };
  sourceArchive = pkgs.fetchurl {
    url = "https://codeload.github.com/Niko1221/Strata/tar.gz/refs/tags/${release}";
    sha256 =
      if glimmer then
        "16e98121bf2b79ae43bba3248af536bc3b7273f859d7c4a2ecff39e6b7890042"
      else
        "56739174377756e9208592f61a81a2ce79bfc322ba8bf5d5ad2f6be738598361";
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
pkgs.runCommand "strata${pkgs.lib.optionalString glimmer "-glimmer"}-hip-${engineVersion}"
  { passthru = { inherit python; }; }
  ''
    mkdir -p "$out/bin" "$out/libexec/engine" "$out/share/strata"
    tar -xf ${archive} -C "$out/libexec/engine"
    tar -xzf ${sourceArchive} --strip-components=2 -C "$out/share/strata" --wildcards '*/terminal/*'
    ${
      if glimmer then
        ''
          (cd "$out/share/strata" && ${pkgs.lib.getExe python} -B -m unittest \
            serve.test_muse_dialect serve.test_muse_kind serve.test_muse_vision)
        ''
      else
        ''
          ${pkgs.patch}/bin/patch --batch --fuzz=0 -d "$out/share/strata" -p1 < ${./strata-repeated-token.patch}
          (cd "$out/share/strata" && ${pkgs.lib.getExe python} -B -m unittest serve.test_reasoning_loop_recovery)
        ''
    }
    for exe in ${if glimmer then "strata-glimmer" else "strata strata-vision"}; do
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
