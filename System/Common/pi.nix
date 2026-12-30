{
  pkgs,
  lib,
  inputs,
  ...
}:
let
  piPackage = import ./pi-native-theme.nix {
    inherit pkgs;
    raw = inputs.pi.packages.${pkgs.stdenv.hostPlatform.system}.coding-agent;
  };
  catppuccinThemes = import ./pi-catppuccin.nix {
    inherit pkgs;
    pi = piPackage;
  };
  # Discoverable extension, not a wrapper --extension flag: child Pi processes
  # launched with --no-extensions must keep their restricted loadout. This
  # package publishes loopback account routes for those children itself.
  # Reports only editor focus for the input-method switcher; no prompt text.
  # Shared by macOS (Hammerspoon) and Linux (fcitx5 watcher).
  inputMethod = pkgs.runCommand "pi-input-method" { nativeBuildInputs = [ pkgs.nodejs ]; } ''
    node ${./input-method/pi-ime.test.mjs} ${./input-method/pi-ime.ts}
    mkdir -p "$out"
    cp ${./input-method/pi-ime.ts} "$out/input-method.ts"
  '';
  webSearchUpstream = pkgs.fetchzip {
    url = "https://registry.npmjs.org/pi-web-search/-/pi-web-search-1.7.0.tgz";
    hash = "sha256-8HgICeK/HB07pLb+KRpB6kxIRW9Vc8s0VcJmtutuKr8=";
  };
  webSearch = pkgs.runCommand "pi-web-search-with-pc-astra" { } ''
    cp -r ${webSearchUpstream}/src "$out"
    chmod -R u+w "$out"
    ${pkgs.gnupatch}/bin/patch -d "$out" -p1 --fuzz=0 < ${./pi-web-search.patch}
    cp ${./pi-web-search-http.ts} "$out/search-http.ts"
    # Use the same Undici dispatcher API as Pi, including in the bundled CLI.
    mkdir "$out/node_modules"
    ln -s ${piPackage}/lib/node_modules/undici "$out/node_modules/undici"
    cp ${./pi-pc-search.ts} "$out/pc-search.ts"
    cp ${./pi-pc-models.json} "$out/pi-pc-models.json"
    cp ${./pi-pc-legacy.json} "$out/pi-pc-legacy.json"
    substituteInPlace "$out/utils.ts" \
      --replace-fail 'import { getProviderKind } from "./api.ts";' \
        $'import { getProviderKind } from "./api.ts";\nimport { pcSearchModel, usesPcSearch } from "./pc-search.ts";' \
      --replace-fail 'export async function getWebSearchModel(ctx: ExtensionContext): Promise<Model<Api> | undefined> {' \
        $'export async function getWebSearchModel(ctx: ExtensionContext): Promise<Model<Api> | undefined> {\n    if (usesPcSearch(ctx.model)) {\n        const model = ctx.modelRegistry.find(pcSearchModel.provider, pcSearchModel.id);\n        return model?.api === "openai-codex-responses" ? model : undefined;\n    }' \
      --replace-fail 'export function missingWebSearchConfigResult(ctx: ExtensionContext): AgentToolResult<any> {' \
        $'export function missingWebSearchConfigResult(ctx: ExtensionContext): AgentToolResult<any> {\n    if (usesPcSearch(ctx.model)) {\n        return errorResult(new Error("PC web_search requires openai-codex/gpt-6.3-astra in Pi. Configure its login first."));\n    }'
    substituteInPlace "$out/index.ts" \
      --replace-fail 'import { getProviderKind } from "./api.ts";' \
        $'import { getProviderKind } from "./api.ts";\nimport { usesPcSearch } from "./pc-search.ts";' \
      --replace-fail '        label: "Web Search",' \
        $'        label: "Web Search",\n        promptSnippet: "Find current public information and authoritative sources on the web",\n        promptGuidelines: [\n            "Use web_search proactively when answering requires current public information or verifying public sources, even if the user does not explicitly name the tool. Do not use shell commands to query search engines instead. If web_search fails, report the failure rather than switching search providers.",\n        ],' \
      --replace-fail 'using the current supported provider' 'using the configured search provider' \
      --replace-fail 'if (!supportsUrlContext(model)) {' \
        $'if (model && !usesPcSearch(model) && getProviderKind(model) === "unsupported") {\n            desiredActiveTools.delete(WEB_SEARCH_TOOL);\n            if (preferredActiveTools.has(WEB_SEARCH_TOOL)) suppressedTools.add(WEB_SEARCH_TOOL);\n        }\n        if (!supportsUrlContext(model)) {'
    ${lib.getExe pkgs.nodejs} ${./pi-web-search.test.mjs} \
      ${piPackage}/lib/node_modules/@earendil-works/pi-coding-agent "$out"
  '';
  # Shared Heptabase CLI skill, pinned to one GitHub commit for all platforms.
  # Runtime prerequisite: `heptabase` CLI >= 0.10.0 from the desktop app.
  heptabaseSkills = pkgs.fetchFromGitHub {
    owner = "heptameta";
    repo = "heptabase-cli-skills";
    rev = "e7bdc81c46f95e0bbde93108bc713e5e6fb9d02b";
    hash = "sha256-oaG6dhjq9grRkJc0A8iq3zS3AV+UVV9xJ7ec9F4C7yc=";
  };
  codexGoal = pkgs.fetchzip {
    url = "https://registry.npmjs.org/pi-codex-goal/-/pi-codex-goal-0.7.11.tgz";
    hash = "sha256-VLtDvSZ/xeR7pyTriilFvCos7NPh00jBRDlquqqrlKg=";
  };
  workbuddySrc = pkgs.fetchFromGitHub {
    owner = "lorlike";
    repo = "pi-provider-workbuddy";
    rev = "d1dcbef137ac74d99669d3814abe3825f1e15a5a"; # 0.2.0
    hash = "sha256-gAqRLjc2fBA32CexRUzW8/8NvRCFA7I3jb9BPV28wRE=";
  };
  # Only explicit /login accounts. Pi supplies the extension's peer dependencies.
  workbuddy = pkgs.runCommand "pi-provider-workbuddy" { nativeBuildInputs = [ pkgs.nodejs ]; } ''
    mkdir -p "$out/src"
    cp ${workbuddySrc}/{LICENSE,package.json} "$out/"
    cp ${workbuddySrc}/src/*.ts "$out/src/"
    cd "$out/src"
    chmod u+w *.ts
    node ${./pi-workbuddy.mjs}
  '';
  multiAccountSrc = pkgs.fetchzip {
    url = "https://registry.npmjs.org/pi-multi-account/-/pi-multi-account-1.28.1.tgz";
    hash = "sha256-TUjGG5hi83voCw/pek2NzvD/z4zKbChl4Rbv16MDDFg=";
  };
  multiAccountNpmSrc = pkgs.runCommand "pi-multi-account-npm-src" { } ''
    mkdir $out
    cp ${multiAccountSrc}/package.json $out/package.json
    cp ${./pi-multi-account/package-lock.json} $out/package-lock.json
  '';
  multiAccountNpmDeps = pkgs.fetchNpmDeps {
    src = multiAccountNpmSrc;
    hash = "sha256-qhrOjH2KfaHYlLJ4uR68HhJyiIw514we/4iveoox18E=";
  };
  multiAccount = pkgs.stdenv.mkDerivation {
    pname = "pi-multi-account";
    version = "1.28.1";
    src = multiAccountSrc;
    nativeBuildInputs = [
      pkgs.nodejs
      pkgs.npmHooks.npmConfigHook
    ];
    npmDeps = multiAccountNpmDeps;
    npmFlags = [ "--ignore-scripts" ];
    postPatch = ''
      cp ${./pi-multi-account/package-lock.json} package-lock.json
    '';
    dontBuild = true;
    installPhase = ''
      mkdir -p $out
      cp -a . $out/
    '';
  };
in
{
  imports = [ ./pi-strata.nix ];

  nix.settings = {
    extra-substituters = [
      "https://pi.cachix.org"
      "https://nix-community.cachix.org"
    ];
    extra-trusted-public-keys = [
      "pi.cachix.org-1:lGeoGJaZ5ZDabuRzkcD5EBTNnDM4HJ1vqeOxlWk1Flk="
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
    ];
  };

  myuser.hm = { config, ... }: {
    imports = [
      inputs.pi.homeModules.default
    ];
    # Prefer only this Pi wrapper in new shells (no unrelated PATH shadowing).
    # useUserPackages otherwise leaves a narrow HM deployment on the old system
    # profile's Pi until a full system switch. The local link also serves shells
    # that were already running before this activation.
    home.sessionPath = [ "${config.programs.pi.coding-agent.finalPackage}/bin" ];
    home.file.".local/bin/pi".source = "${config.programs.pi.coding-agent.finalPackage}/bin/pi";
    home.file.".pi/agent/extensions/chatgpt-account-3.ts".source = ./pi-chatgpt-account-3.ts;
    home.file.".pi/agent/extensions/chatgpt-quota.ts".source = ./pi-chatgpt-quota.ts;
    home.file.".pi/agent/extensions/astra.ts".source = ./pi-astra.ts;
    home.file.".pi/agent/extensions/compact-footer.ts".source = ./pi-compact-footer.ts;
    # home.file.".pi/agent/extensions/pi-multi-account".source = multiAccount;
    home.file.".pi/agent/extensions/input-method.ts".source = "${inputMethod}/input-method.ts";
    # The published entry point is src/index.ts.
    home.file.".pi/agent/extensions/pi-web-search".source = webSearch;
    home.file.".pi/agent/extensions/pi-codex-goal".source = codexGoal;
    home.file.".pi/agent/extensions/pi-provider-workbuddy".source = workbuddy;
    home.file.".pi/agent/prompts/create-goal.md".source = "${codexGoal}/prompts/create-goal.md";
    home.file.".pi/agent/skills/heptabase-cli".source = "${heptabaseSkills}/skills/heptabase-cli";
    # Seed the public endpoint without replacing the user's mutable MCP config.
    # OAuth authorization is done per user through /mcp, outside activation.
    home.activation.seedHeptabaseMcp = inputs.home-manager.lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      agentDir="''${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
      mcpConfig="$agentDir/mcp.json"
      hasHeptabase=false
      if [[ -e "$mcpConfig" ]]; then
        hasHeptabase="$(${pkgs.jq}/bin/jq -r '.mcpServers // {} | has("heptabase")' "$mcpConfig")"
      fi
      if [[ "$hasHeptabase" == false ]]; then
        run ${config.programs.pi.coding-agent.finalPackage}/bin/pi mcp add heptabase \
          --url https://api.heptabase.com/mcp
      fi
    '';
    home.file.".pi/agent/themes/catppuccin-latte.json".source =
      "${catppuccinThemes}/catppuccin-latte.json";
    home.file.".pi/agent/themes/catppuccin-mocha.json".source =
      "${catppuccinThemes}/catppuccin-mocha.json";
    programs.pi.coding-agent = {
      enable = true;
      # Ghostty/tmux and Rex use Pi's native terminal appearance support (mode 2031).
      # No WezTerm-specific periodic palette-query patch is needed.
      package = piPackage;
      # Upstream merges these managed defaults into mutable settings.json;
      # accounts, models, extensions and other private settings remain untouched.
      settings = {
        theme = "catppuccin-latte/catppuccin-mocha";
        # Native cursor inherits Ghostty's color/shape across appearance changes.
        showHardwareCursor = true;
        # Pi sends its own effort, even when the worker defaults to low.
        modelThinkingLevels =
          let
            ids = lib.importJSON ./pi-pc-models.json;
          in
          {
            "strata/${ids.muse}" = "low";
          };
        compaction.modelOverrides = import ./pi-strata-compaction.nix lib;
      };
      extensions = [ ];
    };
  };
}
