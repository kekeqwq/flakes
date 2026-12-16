{
  config,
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
  webAccess = import ./pi-web-access.nix { inherit pkgs; };
  webSearch = pkgs.runCommand "pi-web-search-with-access" { } ''
    cp -r ${webSearchUpstream}/src "$out"
    chmod u+w "$out" "$out/index.ts"
    cp ${./pi-web-access-scope.ts} "$out/access-scope.ts"
    ln -s ${webAccess} "$out/access"
    substituteInPlace "$out/index.ts" \
      --replace-fail 'import { getProviderKind } from "./api.ts";' \
        $'import { getProviderKind } from "./api.ts";\nimport { accessTools, installScopedAccess } from "./access-scope.ts";' \
      --replace-fail 'if (!supportsUrlContext(model)) {' \
        $'const useAccess = model && getProviderKind(model) === "unsupported";\n        for (const tool of useAccess ? [WEB_SEARCH_TOOL] : accessTools) {\n            desiredActiveTools.delete(tool);\n            if (preferredActiveTools.has(tool)) suppressedTools.add(tool);\n        }\n        if (!supportsUrlContext(model)) {' \
      --replace-fail 'const toolManager = createModelScopedToolManager(pi);' \
        $'installScopedAccess(pi);\n    const toolManager = createModelScopedToolManager(pi);'
  '';
  webAccessConfig = pkgs.writeText "pi-web-access-config.json" (
    builtins.toJSON {
      allowBrowserCookies = pkgs.stdenv.hostPlatform.isDarwin;
      browserCookies = {
        browser = "chrome";
        profile = "Default";
      };
      provider = if pkgs.stdenv.hostPlatform.isDarwin then "gemini" else "duckduckgo";
      webSearch.allowedProviders = [
        (if pkgs.stdenv.hostPlatform.isDarwin then "gemini" else "duckduckgo")
      ];
      workflow = "none";
      autoOpenBrowser = false;
      fetch.allowedModes = [
        "readable"
        "raw"
      ];
      fetchRouting = {
        providers = [ "http" ];
        allowRemoteHostedProviders = false;
      };
      ssrf.allowRanges = config.my.pi.webAccessFakeIpRanges;
      toolNames = {
        webSearch = "access_search";
        fetchContent = "access_fetch";
        sourceCheck = "access_sources";
        getSearchContent = "access_content";
      };
    }
  );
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
  imports = [
    ./pi-llama.nix
    {
      options.my.pi.webAccessFakeIpRanges = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        description = "Synthetic DNS ranges used by the local web proxy for public domains.";
      };
    }
  ];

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
    # home.file.".pi/agent/extensions/pi-multi-account".source = multiAccount;
    home.file.".pi/agent/extensions/input-method.ts".source = "${inputMethod}/input-method.ts";
    # The published entry point is src/index.ts; Pi supplies all runtime imports.
    home.file.".pi/agent/extensions/pi-web-search".source = webSearch;
    home.file.".pi/agent/web-access.json".source = webAccessConfig;
    home.file.".pi/agent/extensions/pi-codex-goal".source = codexGoal;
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
      # Upstream merges these public display preferences into mutable settings.json;
      # accounts, models, extensions and other private settings remain untouched.
      settings = {
        theme = "catppuccin-latte/catppuccin-mocha";
        # Native cursor inherits Ghostty's color/shape across appearance changes.
        showHardwareCursor = true;
        # Leave room for tool output in the PC models' context window.
        compaction.modelOverrides =
          lib.genAttrs
            [
              "llama.cpp/qwen4-titan"
              "llama.cpp/qwen4-atomic"
            ]
            (_: {
              reserveTokens = 32768;
              keepRecentTokens = 12288;
            });
      };
      extensions = [ ];
    };
  };
}
