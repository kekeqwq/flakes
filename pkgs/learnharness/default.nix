{
  lib,
  stdenvNoCC,
  fetchzip,
  fetchurl,
  fetchNpmDeps,
  nodejs_26,
}:
let
  rev = lib.trim (builtins.readFile ./revision);
  src = fetchzip {
    name = rev;
    url = "https://codeload.github.com/amosblomqvist/learnharness/tar.gz/${rev}";
    extension = "tar.gz";
    hash = "sha256-M0v5dVrQV4sUKX2htSXPfwhOWnk14Wev95rd8gUz4p4=";
  };
  patches = [ ./codex-only.patch.gz ];
  electron = fetchurl {
    url = "https://github.com/electron/electron/releases/download/v44.9.3/electron-v44.9.3-darwin-arm64.zip";
    hash = "sha256-SvUTgieNACkd/NomXt3ZurbpjOuwn0aq3IQ4v2Bt4WI=";
  };
  npmDeps = fetchNpmDeps {
    inherit src patches;
    name = "learnharness-npm-deps";
    nativeBuildInputs = [ nodejs_26 ];
    postPatch = ''
      node ${./npm-cache.mjs} > combined-lock.json
      mv combined-lock.json package-lock.json
    '';
    hash = "sha256-SUwrNX+9kXHgKiCVCycXlH9a3SCnvAfjR6rqFfhFlwY=";
  };
  common = {
    inherit src patches;
    version = "0.9.3-codex";
    nativeBuildInputs = [ nodejs_26 ];
    dontFixup = true;
    configurePhase = ''
      export HOME="$TMPDIR" NEXT_TELEMETRY_DISABLED=1 ELECTRON_SKIP_BINARY_DOWNLOAD=1
      export npm_config_cache=${npmDeps} npm_config_offline=true npm_config_ignore_scripts=true
      export npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false
      npm ci
    '';
  };
  # Keep the standalone build independent of the Electron packaging and signing step.
  server = stdenvNoCC.mkDerivation (
    common
    // {
      pname = "learnharness-server";
      buildPhase = ''
        npm run plugins:setup
        npm run build
        node scripts/smoke-provider-runtime.mjs
        node scripts/build-server.mjs
        catalogs=.next/standalone/node_modules/@earendil-works/pi-ai/dist/providers/data
        test "$(ls -A "$catalogs")" = openai-codex.json
      '';
      installPhase = ''
        mv .next/standalone "$out"
      '';
    }
  );
in
stdenvNoCC.mkDerivation (
  common
  // {
    pname = "learnharness";
    passthru = { inherit server npmDeps; };
    buildPhase = ''
      # The flake, not the upstream GitHub updater, owns this fork's updates.
      substituteInPlace electron/main.cjs \
        --replace-fail 'setupAutoUpdater();' 'reportUpdateStatus("disabled");'
      mkdir .next
      cp -R ${server} .next/standalone
      export CSC_IDENTITY_AUTO_DISCOVERY=false
      node <<'JS'
      const fs = require('node:fs');
      const config = require('js-yaml').load(fs.readFileSync('electron-builder.yml', 'utf8'));
      config.electronDist = '${electron}';
      config.npmRebuild = false;
      config.publish = null;
      config.files = ['!**/*', 'electron/**/*.cjs', 'package.json'];
      Object.assign(config.mac, { icon: 'build/icon.icns', identity: null, notarize: false });
      fs.writeFileSync('nix-builder.json', JSON.stringify(config));
      JS
      node_modules/.bin/electron-builder --config nix-builder.json --mac dir --arm64 --publish never
    '';
    installPhase = ''
      mkdir -p "$out/Applications" "$out/bin"
      app="$out/Applications/LearnHarness.app"
      mv dist/mac-arm64/LearnHarness.app "$app"
      chmod -R u+w "$app"
      resources="$app/Contents/Resources"
      # With a custom electronDist, electron-builder skips its usual cleanup.
      rm -f "$resources/default_app.asar"
      test -s "$resources/app.asar"
      cp LICENSE "$resources/licenses/LearnHarness.txt"
      test ! -e "$resources/app-update.yml"
      test -f "$resources/server-title-guard.cjs"
      test -f "$resources/server/standalone/server.js"
      test -z "$(find "$resources" \( -name auth.json -o -name codex-accounts -o -name '.env*' -o -name '*-credentials.json' \) -print -quit)"
      # Ad-hoc signatures for local Apple Silicon use, without a developer key.
      for nested in "$app"/Contents/Frameworks/*.{framework,app}; do
        /usr/bin/codesign --force --sign - --timestamp=none "$nested"
      done
      /usr/bin/codesign --force --sign - --timestamp=none --entitlements build/entitlements.mac.plist "$app"
      /usr/bin/codesign --verify --deep --strict "$app"
      ln -s ../Applications/LearnHarness.app/Contents/MacOS/LearnHarness "$out/bin/learnharness"
      node scripts/smoke-provider-runtime.mjs --standalone "$resources/server/standalone" \
        --runtime "$app/Contents/MacOS/LearnHarness"
    '';
    meta = {
      description = "LearnHarness desktop with account-scoped Codex OAuth";
      homepage = "https://github.com/kekeqwq/learnharness";
      license = lib.licenses.agpl3Only;
      platforms = [ "aarch64-darwin" ];
      mainProgram = "learnharness";
    };
  }
)
