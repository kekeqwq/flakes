{ config, lib, pkgs, ... }:
let
  llama = pkgs.llama-cpp.override { vulkanSupport = true; };
  models = "/home/keke/.local/share/pc-llama/models";
  daslab = "${models}/daslab/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS";
  atomic = "${models}/atomic/Qwen4-35B-A3B-Uncensored-AD-IQ3_S";
  port = 9931;
  hostname = "pc.tail5e192.ts.net";
  upstream = "http://127.0.0.1:${toString port}";
  tailscale = lib.getExe' config.services.tailscale.package "tailscale";
  jq = lib.getExe pkgs.jq;
  presets = pkgs.writeText "pc-llama-models.ini" ''
    version = 1

    [*]
    # Long tool runs can rebuild >75K of context even after compaction.
    ctx-size = 393216
    parallel = 1
    n-gpu-layers = all
    batch-size = 2048
    flash-attn = on
    cache-type-k = q8_0
    cache-type-v = q4_0
    cache-ram = 4096
    no-mmproj-offload = true
    load-mode = mmap
    lazy-mode = on
    jinja = true

    [qwen4-daslab]
    model = ${daslab}-00001-of-00002.gguf
    mmproj = ${models}/daslab/mmproj-bf16.gguf
    n-cpu-moe = 12
    ubatch-size = 256

    [qwen4-atomic]
    model = ${atomic}-00001-of-00002.gguf
    lora = ${models}/atomic/repair-lora.gguf
    mmproj = ${models}/atomic/mmproj-bf16.gguf
    n-cpu-moe = 20
    ubatch-size = 512
  '';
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
  environment.systemPackages = [ fetchModels ];

  # Reach this loopback-only service via Tailscale Serve, not Funnel.
  systemd.services.pc-llama = {
    description = "PC llama.cpp model router (DASLab / AtomicChat)";
    wantedBy = [ "multi-user.target" ];
    unitConfig.RequiresMountsFor = models;
    unitConfig.ConditionPathExists = [
      "${daslab}-00001-of-00002.gguf"
      "${daslab}-00002-of-00002.gguf"
      "${atomic}-00001-of-00002.gguf"
      "${atomic}-00002-of-00002.gguf"
      "${models}/atomic/repair-lora.gguf"
      "${models}/daslab/mmproj-bf16.gguf"
      "${models}/atomic/mmproj-bf16.gguf"
    ];
    environment = {
      XDG_CACHE_HOME = "/var/cache/pc-llama";
      HF_HOME = "/var/cache/pc-llama/huggingface";
    };
    serviceConfig = {
      User = "keke";
      SupplementaryGroups = [ "render" ];
      CacheDirectory = "pc-llama";
      ExecStart = "${llama}/bin/llama-server --host 127.0.0.1 --port ${toString port} --models-preset ${presets} --models-max 1 --no-models-autoload";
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
    description = "Publish PC llama.cpp to the tailnet only";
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
