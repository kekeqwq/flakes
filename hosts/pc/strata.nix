{
  config,
  lib,
  pkgs,
  ...
}:
let
  strata = import ./strata-package.nix { inherit pkgs; };
  python = lib.getExe strata.python;
  glimmer = import ./strata-package.nix {
    inherit pkgs;
    glimmer = true;
  };
  ids = lib.importJSON ../../System/Common/pi-pc-models.json;
  trials = lib.importJSON ./llama-gguf.json;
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
  qwenBase = "Qwen4-35B-A3B-UD-Q4_K_M";
  qwenWorker =
    let
      key = "titan";
      draft = "${packs}/${key}-mtp";
      folder = "${packs}/${key}";
      pack = "${folder}/pack";
      trunk = "${folder}/trunk.gguf";
      ple = "${models}/${key}/${qwenBase}-00002-of-00002.gguf";
      projector = "${models}/${key}/mmproj-bf16.gguf";
      template = "${pack}/tokenizer/chat_template.jinja";
      workerFile =
        lowMemory:
        pkgs.writeText "pc-strata-${key}${lib.optionalString lowMemory "-lean"}.json" (
          builtins.toJSON {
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
              # Keep the GPU cache's complement plus the slots borrowed during
              # prefill (14.85 / 12.22 GiB total), not every GPU expert twice.
              "--resident-budget-gib"
              "15"
              "--ram-keep-gib"
              "6"
              "--prefill"
              (if lowMemory then "4096" else "16384")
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
              # Let the native reader resize small signs before encoding. No
              # client-side recompression, cropping or extra inspection request.
              min_tokens = 384;
              max_tokens = 1024;
            };
            env = {
              # The mixed short-prefill path changed tool selection on gfx1101.
              STRATA_PREFILL_CPU_SHARE = "0";
              # Request O_DIRECT into aligned CPU buffers for the expert tier
              # only. Buffered fallback remains possible on unsupported filesystems.
              STRATA_UNBUFFERED_LOAD = "1";
            }
            // lib.optionalAttrs lowMemory {
              # Allocate parked KV and checkpoints on demand. Keep the same
              # conversation cache size, slots, RAM floor and no-spill policy.
              STRATA_PARK_SEGPOOL_MIB = "0";
              STRATA_CKPT_POOL_READY = "0";
            };
          }
        );
    in
    {
      inherit template;
      # Detect failed command loops across successive Qwen tool calls.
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
      file = workerFile false;
      # ~21 GiB observed at startup + 6 GiB headroom + room for cache growth.
      low_memory = {
        below_gib = 30;
        file = workerFile true;
      };
    };
  museWorker =
    let
      model = trials.muse;
      weight = "${models}/muse/${baseNameOf model.file}";
      projector = "${models}/muse/${baseNameOf model.projector}";
    in
    {
      server = "${glimmer}/share/strata/serve/server.py";
      reasoning_effort_levels = [
        "low"
        "medium"
        "high"
        "xhigh"
      ];
      required = [
        weight
        projector
      ];
      file = pkgs.writeText "pc-strata-muse.json" (
        builtins.toJSON {
          exe = "${glimmer}/bin/strata-glimmer";
          cwd = state;
          log = "${state}/muse-engine.log";
          # serve exports the tokenizer and template from this GGUF on first use.
          tokenizer = "${state}/muse-${model.sha256}/tokenizer";
          model_name = ids.muse;
          arch = "muse-glimmer";
          family = "glimmer";
          backend = "hip";
          reasoning_effort = "low";
          # Use the model card's coding/tool preset unless the client overrides it.
          sampling = {
            temperature = 0.7;
            top_p = 0.95;
            top_k = 64;
            min_p = 0;
          };
          # Avoid repacking IQ matrices at load only to evict them for vision.
          env.GLIMMER_IQ_REPACK = "0";
          # Sampled code + Chinese was faster without DFlash-2 on gfx1101.
          # Spend part of the saved VRAM on higher-precision global KV instead.
          drafting = "off";
          glimmer_mmproj = projector;
          glimmer_vision_device = "auto";
          args = [
            "--model"
            weight
            "--ctx"
            (toString context)
            "--parallel"
            "1"
            "--kv"
            "q8_0"
            "--kv-swa"
            "fp16"
            "--prefill-chunk"
            "768"
            "--elastic"
            "0"
            "--suffix"
            "1"
            "--slot-cache-mib"
            "4096"
            "--mmproj"
            projector
            "--vision-mode"
            "auto"
          ];
        }
      );
    };
  workers = {
    titan = qwenWorker;
    muse = museWorker;
  };
  routerConfig = pkgs.writeText "pc-strata-router.json" (
    builtins.toJSON {
      inherit port context python;
      worker_port = workerPort;
      gpu_handoff_gate = import ./gpu-handoff-gate.nix;
      image_job_lock = "/home/keke/.local/share/pc-qwen-image/.chat-block.lock";
      server = "${strata}/share/strata/serve/server.py";
      models = lib.mapAttrs' (key: spec: lib.nameValuePair ids.${key} spec) workers;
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
      if [[ $# -gt 1 || ''${1-titan} != titan ]]; then
        echo 'usage: pc-strata-prepare [--mtp] [titan]' >&2
        exit 2
      fi
      key=titan
      shard=${lib.escapeShellArg "${models}/titan/${qwenBase}-00001-of-00002.gguf"}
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
    runtimeInputs = [
      pkgs.coreutils
      pkgs.curl
      pkgs.jq
      pkgs.util-linux
    ];
    text = ''
      export PC_GGUF_MANIFEST=${./llama-gguf.json}
      exec ${pkgs.bash}/bin/bash ${./strata-models.sh} "$@"
    '';
  };
in
{
  assertions = [
    {
      assertion =
        builtins.attrNames trials == [ "muse" ]
        && trials.muse.repo == ids.muse
        && builtins.attrNames workers == builtins.attrNames ids
        && lib.allUnique (lib.attrValues ids);
      message = "PC worker keys and unique Pi model IDs must match";
    }
  ];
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
    description = "PC LLM router (Strata HIP: Qwen4 and Muse-Glimmer)";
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
      # Both runtimes are offline. Tailscale Serve and the worker use loopback.
      IPAddressDeny = "any";
      IPAddressAllow = "localhost";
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
    description = "Publish PC LLM router to the tailnet only";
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
