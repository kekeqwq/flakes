{
  config,
  lib,
  pkgs,
  ...
}:
let
  strata = import ./strata-package.nix { inherit pkgs; };
  python = lib.getExe strata.python;
  ids = lib.importJSON ../../System/Common/pi-pc-models.json;
  # Keep existing shards and download locks in place across upgrades/rollbacks.
  models = "/home/keke/.local/share/pc-llama/models";
  # Existing packs reference this directory. Its name is not an engine version pin.
  packs = "/home/keke/.local/share/pc-strata/engine-0.1.79";
  profile = "${strata}/share/strata/data/qwen4_strp_ranks.bin";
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
      draft = "${packs}/${key}-mtp";
      folder = "${packs}/${key}";
      pack = "${folder}/pack";
      trunk = "${folder}/trunk.gguf";
      ple = "${models}/${key}/${base}-00002-of-00002.gguf";
      projector = "${models}/${key}/mmproj-bf16.gguf";
      template = "${pack}/tokenizer/chat_template.jinja";
    in
    {
      inherit template;
      # Both Qwen variants can repeat a no-op edit across successive tool calls.
      # This is independent of Atomic's single-generation reasoning guard.
      recover_failed_commands = true;
      required = [
        trunk
        ple
        projector
        template
        "${pack}/native_experts.txt"
        "${pack}/dense.bin"
        profile
        "${draft}/dense.bin"
        "${draft}/dense.txt"
        "${draft}/experts.bin"
        "${draft}/experts.txt"
        "${draft}/draft_vocab.bin"
      ];
      file = pkgs.writeText "pc-strata-${key}.json" (
        builtins.toJSON (
          {
            exe = "${strata}/bin/strata";
            cwd = state;
            log = "${state}/${key}-engine.log";
            tokenizer = "${pack}/tokenizer";
            model_name = ids.${key};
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
              profile
              "--expert-cache"
              "auto"
              "--prefill"
              "16384"
              "--max-context"
              (toString context)
              "--kv"
              "q4_0"
              "--vram-reserve-mib"
              "768"
              "--spec"
              "3"
              "--suffix-draft"
              "0"
              "--conversation-cache-mib"
              "6144"
              "--vision"
              "--mtp"
              draft
              "--spec-min-p"
              "0.5"
              # A short vision call must not evict a long Pi conversation. RAM only.
              # Thinking/non-thinking histories have different prompt roots.
              # Two slots evicted the original when a second session ran.
              "--conversation-cache-slots"
              "4"
              "--conversation-cache-min-free-mib"
              "6144"
              "--conversation-cache-min-tokens"
              "8192"
              "--conversation-cache-rewind-keep"
              "8192"
              "--conversation-spill-mib"
              "0"
            ];
            vision = {
              exe = "${strata}/bin/strata-vision";
              mmproj = projector;
              model = trunk;
              gpu = false;
              max_tokens = 1024;
            };
            # On gfx1101 the mixed short-prefill path changed tool selection
            # on TITAN and repeated some successful Pi reads on Atomic.
            env.STRATA_PREFILL_CPU_SHARE = "0";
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
      inherit port context python;
      worker_port = workerPort;
      gpu_handoff_gate = import ./gpu-handoff-gate.nix;
      server = "${strata}/share/strata/serve/server.py";
      models = lib.mapAttrs' (key: base: lib.nameValuePair ids.${key} (worker key base)) names;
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
      draft=false
      if [[ ''${1:-} == --mtp ]]; then draft=true; shift; fi
      case "''${1:-titan}" in
        titan) key=titan; shard=${lib.escapeShellArg "${models}/titan/${names.titan}-00001-of-00002.gguf"} ;;
        atomic) key=atomic; shard=${lib.escapeShellArg "${models}/atomic/${names.atomic}-00001-of-00002.gguf"} ;;
        *) echo 'usage: pc-strata-prepare [--mtp] [titan|atomic]' >&2; exit 2 ;;
      esac
      test -r "$shard"
      root=${lib.escapeShellArg packs}
      mkdir -p "$root"
      exec 9>"$root/.prepare.lock"
      flock -n 9
      if "$draft"; then key="$key-mtp"; fi
      if [[ -e "$root/$key" || -L "$root/$key" ]]; then
        echo "Pack already exists: $root/$key" >&2
        exit 1
      fi
      tmp=$(mktemp -d "$root/.prepare.XXXXXXXX")
      trap 'rm -rf -- "$tmp"' EXIT
      tools=${strata}/share/strata/tools
      if "$draft"; then
        ${python} "$tools/qwen4_mtp_rt.py" --gguf "$shard" --experts native --out "$tmp/rt"
        cp ${strata}/share/strata/data/draft_vocab.bin "$tmp/rt/"
        mv -T "$tmp/rt" "$root/$key"
        exit 0
      fi
      ${python} "$tools/qwen4_split_gguf.py" --gguf "$shard" --out "$tmp/trunk.gguf"
      ${python} "$tools/iq_pack.py" --gguf "$tmp/trunk.gguf" --out "$tmp/pack" --compat-bf16
      mv "$tmp" "$root/$key"
    '';
  };
  fetchModels = pkgs.writeShellApplication {
    name = "pc-strata-fetch-models";
    runtimeInputs = with pkgs; [
      coreutils
      curl
      util-linux
    ];
    text = ''
      exec ${pkgs.bash}/bin/bash ${./strata-models.sh} "$@"
    '';
  };
in
{
  system.build = {
    pcStrataRouter = routerConfig;
    pcStrataFetch = fetchModels;
    pcStrataPrepare = prepare;
  };
  environment.systemPackages = [
    fetchModels
    prepare
  ];

  systemd.services.pc-strata = {
    description = "PC Strata HIP router (Qwen4: Unsloth / AtomicChat)";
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
  systemd.services.pc-strata-serve = {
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
