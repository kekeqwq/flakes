{ pkgs }:
let
  release = "v0.2.30";
  engineVersion = "0.1.79";
  archive = pkgs.fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/${release}/strata-q4-lite-${engineVersion}-linux-x86_64-hip-rx7900.tar.gz";
    sha256 = "f87354fce86734de0914675f101f9ac84f80938ff57518277c1d90e1d49f2e23";
  };
  sourceArchive = pkgs.fetchurl {
    url = "https://codeload.github.com/Niko1221/Strata/tar.gz/refs/tags/${release}";
    sha256 = "5e7d7bf00863b44a950c34828f711fbf4f5149076b5005285290653a9394039c";
  };
  python = pkgs.python3.withPackages (p: with p; [ numpy regex jinja2 requests pyyaml pillow zstandard ]);
in
pkgs.runCommand "strata-hip-${engineVersion}" { passthru = { inherit python engineVersion; }; } ''
  mkdir -p "$out/bin" "$out/libexec/engine" "$out/share/strata"
  tar -xf ${archive} -C "$out/libexec/engine"
  tar -xzf ${sourceArchive} --strip-components=2 -C "$out/share/strata" --wildcards '*/terminal/*'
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
