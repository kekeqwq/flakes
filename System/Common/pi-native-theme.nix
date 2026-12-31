{ pkgs, raw }:
let
  # Patch source before compilation: Pi runs a bundled CLI.
  workspacePackages = raw.workspacePackages.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      ${pkgs.python3}/bin/python3 ${./pi-native-theme-patch.py} .
      ${pkgs.python3}/bin/python3 ${./pi-astra-patch.py}
      ${pkgs.gnupatch}/bin/patch -d packages/coding-agent/src/core -p1 --fuzz=0 < ${./pi-compaction.patch}
      cp ${./pi-strata-sync.ts} packages/coding-agent/src/extensions/llama/pc-sync.ts
      ${pkgs.python3}/bin/python3 ${./pi-strata-stop-patch.py} . ${./pi-pc-models.json}
    '';
  });
  # The outer factory accepts buildNpmPackage, not the runtime's private args.
  # Reuse its original workspace derivation/toolchain with just our source fix.
  package = raw.override { buildNpmPackage = _: workspacePackages; };
in
package.overrideAttrs (old: {
  installCheckPhase = (old.installCheckPhase or "") + ''
    ${pkgs.nodejs}/bin/node ${./pi-native-theme.test.mjs} "$out/lib/node_modules/@earendil-works/pi-coding-agent"
    ${pkgs.nodejs}/bin/node ${./pi-strata-stop.test.mjs} "$out/lib/node_modules/@earendil-works/pi-coding-agent"
    ${pkgs.nodejs}/bin/node ${./pi-strata-sync.test.mjs} "$out/lib/node_modules/@earendil-works/pi-coding-agent" ${./pi-pc-models.json}
  '';
})
