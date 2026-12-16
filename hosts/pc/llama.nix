{
  config,
  lib,
  pkgs,
  ...
}:
let
  strata = import ./strata-package.nix {
    inherit pkgs;
    recoverRepeatedTokens = true;
  };
  python = lib.getExe strata.python;
  models = "/home/keke/.local/share/pc-llama/models";
  packs = "/home/keke/.local/share/pc-strata/engine-${strata.engineVersion}";
  state = "/var/cache/pc-strata";
  context = 219000;
  workerPort = 9933;
  port = 9931;
  hostname = "pc.tail5e192.ts.net";
  upstream = "http://127.0.0.1:${toString port}";
  tailscale = lib.getExe' config.services.tailscale.package "tailscale";
  jq = lib.getExe pkgs.jq;
  names = {
    titan = "Qwen4-35B-A3B-UD-Q4_K_M";
    atomic = "Qwen4-35B-A3B-Uncensored-AD-IQ3_S";
  };
  worker =
    key: base:
    let
      name = "qwen4-${key}";
      folder = "${packs}/${key}";
      pack = "${folder}/pack";
      trunk = "${folder}/trunk.gguf";
      ple = "${models}/${key}/${base}-00002-of-00002.gguf";
      projector = "${models}/${key}/mmproj-bf16.gguf";
      template = "${pack}/tokenizer/chat_template.jinja";
    in
    {
      inherit template;
      required = [
        trunk
        ple
        projector
        template
        "${pack}/native_experts.txt"
        "${pack}/dense.bin"
        "${packs}/expert-profile.bin"
      ];
      file = pkgs.writeText "pc-strata-${key}.json" (
        builtins.toJSON (
          {
            exe = "${strata}/bin/strata";
            cwd = state;
            log = "${state}/${key}-engine.log";
            tokenizer = "${pack}/tokenizer";
            model_name = name;
            arch = "qwen4exp";
            args = [
              "--pack"
              pack
              "--native"
              trunk
              "--native-dense-gguf"
              trunk
              "--ple-gguf"
              ple
              "--ple-io"
              "mmap"
              "--expert-profile"
              "${packs}/expert-profile.bin"
              "--expert-cache"
              "auto"
              "--prefill"
              "4096"
              "--max-context"
              (toString context)
              "--kv"
              "q4_0"
              "--vram-reserve-mib"
              "768"
              "--spec"
              "2"
              "--suffix-draft"
              "0"
              "--conversation-cache-mib"
              "0"
              "--vision"
            ]; # --spec 2 selects the native path; no drafter is loaded.
            vision = {
              exe = "${strata}/bin/strata-vision";
              mmproj = projector;
              model = trunk;
              gpu = false;
              max_tokens = 1024;
            };
          }
          // lib.optionalAttrs (key == "atomic") {
            # Recover once from a reasoning loop; never disguise a true length stop.
            reasoning_loop_recovery = "recover";
          }
        )
      );
    };
  routerConfig = pkgs.writeText "pc-strata-router.json" (
    builtins.toJSON {
      inherit port context;
      inherit python;
      worker_port = workerPort;
      server = "${strata}/share/strata/serve/server.py";
      models = lib.mapAttrs' (key: base: lib.nameValuePair "qwen4-${key}" (worker key base)) names;
    }
  );
  prepare = pkgs.writeShellApplication {
    name = "pc-strata-prepare";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.util-linux
    ];
    text = ''
      umask 077
      case "''${1:-titan}" in
        titan) key=titan; shard=${lib.escapeShellArg "${models}/titan/${names.titan}-00001-of-00002.gguf"} ;;
        atomic) key=atomic; shard=${lib.escapeShellArg "${models}/atomic/${names.atomic}-00001-of-00002.gguf"} ;;
        *) echo 'usage: pc-strata-prepare [titan|atomic]' >&2; exit 2 ;;
      esac
      test -r "$shard"
      root=${lib.escapeShellArg packs}
      mkdir -p "$root"
      exec 9>"$root/.prepare.lock"
      flock -n 9
      if [[ -e "$root/$key" ]]; then
        echo "Pack already exists: $root/$key" >&2
        exit 1
      fi
      tmp=$(mktemp -d "$root/.prepare.XXXXXXXX")
      trap 'rm -rf -- "$tmp"' EXIT
      tools=${strata}/share/strata/tools
      ${python} "$tools/qwen4_split_gguf.py" --gguf "$shard" --out "$tmp/trunk.gguf"
      ${python} "$tools/iq_pack.py" --gguf "$tmp/trunk.gguf" --out "$tmp/pack" --compat-bf16
      if [[ ! -f "$root/expert-profile.bin" ]]; then
        ${python} "$tools/make_profile.py" --no-base --n-layer 40 --n-expert 256 --out "$tmp/expert-profile.bin"
        mv "$tmp/expert-profile.bin" "$root/expert-profile.bin"
      fi
      mv "$tmp" "$root/$key"
    '';
  };
  fetchModels = pkgs.writeShellApplication {
    name = "pc-llama-fetch-models";
    runtimeInputs = with pkgs; [
      coreutils
      curl
      util-linux
    ];
    text = ''
      exec ${pkgs.bash}/bin/bash ${./llama-models.sh} "$@"
    '';
  };
in
{
  environment.systemPackages = [
    fetchModels
    prepare
  ];

  # Keep the unit name and the Pi protocol stable; no llama.cpp worker remains.
  systemd.services.pc-llama = {
    description = "PC Strata HIP model router (TITAN / Atomic backup)";
    wantedBy = [ "multi-user.target" ];
    unitConfig.RequiresMountsFor = [
      models
      packs
    ];
    environment.XDG_CACHE_HOME = state;
    serviceConfig = {
      User = "keke";
      SupplementaryGroups = [ "render" ];
      CacheDirectory = "pc-strata";
      CacheDirectoryMode = "0700";
      UMask = "0077";
      MemoryHigh = "51G";
      MemoryMax = "54G";
      ExecStart = "${python} ${./strata-router.py} ${routerConfig}";
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = "read-only";
      PrivateTmp = true;
      Restart = "on-failure";
      RestartSec = 5;
    };
  };

  # Serve state normally survives reboot. Also recover an empty Serve config
  # after tailscaled starts, without overriding other routes or enabling Funnel.
  systemd.services.pc-llama-serve = {
    description = "Publish PC Strata to the tailnet only";
    wantedBy = [ "multi-user.target" ];
    after = [ "tailscaled.service" ];
    requires = [ "tailscaled.service" ];
    unitConfig.StartLimitIntervalSec = 0;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      Restart = "on-failure";
      RestartSec = 30;
    };
    script = ''
      set -euo pipefail
      ${tailscale} status --json | ${jq} -e --arg name ${lib.escapeShellArg "${hostname}."} \
        '.BackendState == "Running" and .Self.DNSName == $name' >/dev/null
      current=$(${tailscale} serve status --json)
      if printf '%s\n' "$current" | ${jq} -e --arg host ${lib.escapeShellArg "${hostname}:443"} --arg upstream ${lib.escapeShellArg upstream} '
        .TCP["443"].HTTPS == true and .Web[$host].Handlers["/"].Proxy == $upstream
        and (.AllowFunnel[$host] // false) == false
      ' >/dev/null; then
        exit 0
      fi
      if ! printf '%s\n' "$current" | ${jq} -e '. == {} or . == null' >/dev/null; then
        echo 'Existing Tailscale Serve configuration differs; left untouched.' >&2
        exit 0
      fi
      exec ${tailscale} serve --bg --yes ${lib.escapeShellArg upstream}
    '';
  };
}
