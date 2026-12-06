{
  bash,
  coreutils,
  git,
  gnumake,
  gnugrep,
  gnutar,
  binutils,
  podman,
  util-linux,
  writeShellApplication,
}:
let
  isolatedPodman = writeShellApplication {
    name = "steam-proton-podman";
    text = ''
      work="''${DENALI_PROTON_PODMAN_STORE:?Proton build work directory required}"
      if [ "''${1:-}" = run ]; then
        shift
        # Denali has no CONFIG_TUN, so pasta cannot start. Only the
        # rootless SDK build uses host networking for upstream downloads.
        set -- run --pull=never --network=host "$@"
      fi
      exec ${podman}/bin/podman --storage-driver=vfs \
        --root "$work/podman-graph" --runroot "$work/podman-run" "$@"
    '';
  };
in
writeShellApplication {
  name = "steam-proton-arm64-build";
  runtimeInputs = [
    bash
    coreutils
    git
    gnumake
    gnugrep
    gnutar
    binutils
    util-linux
    isolatedPodman
  ];
  text = builtins.readFile ./build.sh;
}
