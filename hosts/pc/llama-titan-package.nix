{
  pkgs,
  version ? "b13016",
}:
let
  # TITAN reference, the original Muse worker and the later comparison build.
  hashes = {
    b13016 = "c42d75cbb67985d83ce3e1d93b32894618d782154e6e940acc0dff0f9f079901";
    b13514 = "f40d905a8be7ff9f42955ce7a3ceac734e2313649975e2f0e0e4746dfd88ed67";
    b13588 = "823eb3a3f38f0c92d9bd6a649573b81e2d2a639ca9e8e4987367a5ffe9d9aa98";
  };
  release = pkgs.fetchurl {
    url = "https://github.com/ggml-org/llama.cpp/releases/download/${version}/llama-${version}-bin-ubuntu-vulkan-x64.tar.gz";
    sha256 = hashes.${version};
  };
  loader = "${pkgs.glibc}/lib/ld-linux-x86-64.so.2";
  libraries = pkgs.lib.makeLibraryPath [
    pkgs.stdenv.cc.cc.lib
    pkgs.openssl
    pkgs.vulkan-loader
  ];
in
pkgs.runCommand "llama-cpp-${version}-vulkan" { nativeBuildInputs = [ pkgs.patchelf ]; } ''
  mkdir -p "$out/bin" "$out/libexec"
  tar -xzf ${release} -C "$out/libexec" --strip-components=1
  # Model-router children use /proc/self/exe, which must point at the server.
  patchelf --set-interpreter ${loader} "$out/libexec/llama-server"
  cat > "$out/bin/llama-server" <<EOF
  #!${pkgs.runtimeShell}
  export HIP_VISIBLE_DEVICES=-1
  export GGML_BACKEND_PATH="$out/libexec/libggml-vulkan.so"
  export LD_LIBRARY_PATH="$out/libexec:${libraries}:/run/opengl-driver/lib"
  exec "$out/libexec/llama-server" "\$@"
  EOF
  chmod +x "$out/bin/llama-server"
''
