{ pkgs }:
let
  version = "0.48.0";
  release = pkgs.fetchzip {
    url = "https://registry.npmjs.org/pi-web-access/-/pi-web-access-${version}.tgz";
    hash = "sha256-jEsoEm+Yre+vzbjCYpSsY1tID4Z6AiEZPuq86BkKLx8=";
  };
  lock = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/nicobailon/pi-web-access/v${version}/package-lock.json";
    hash = "sha256-KJgQM43T2ro5LPiT+mi342mT73uJxroVLNFwXJm33fQ=";
  };
  src = pkgs.runCommand "pi-web-access-${version}-src" { nativeBuildInputs = [ pkgs.jq ]; } ''
    mkdir "$out"
    cp -r ${release}/dist "$out/"
    # The distributed bundle imports TypeBox at runtime, although upstream
    # lists it as a dev/peer dependency supplied by Pi.
    jq '.dependencies.typebox = .devDependencies.typebox | del(.devDependencies)' \
      ${release}/package.json > "$out/package.json"
    jq '.packages[""].dependencies.typebox = .packages[""].devDependencies.typebox |
        del(.packages[""].devDependencies, .packages["node_modules/typebox"].dev) |
        .packages |= with_entries(select(.value.dev != true))' \
      ${lock} > "$out/package-lock.json"
  '';
in
pkgs.buildNpmPackage {
  pname = "pi-web-access";
  inherit version src;
  npmDepsHash = "sha256-2ShAD+6BuxBF1Hf2iODAc0jCiWGl9VaevSNZylDpDto=";
  dontNpmBuild = true;
  npmInstallFlags = [ "--omit=dev" ];
  postPatch = ''
    chmod u+w dist/index.js
    substituteInPlace dist/index.js \
      --replace-fail 'return join(getWebSearchConfigDir(), "web-search.json");' \
                     'return join(getWebSearchConfigDir(), "web-access.json");' \
      --replace-fail '"-s", service], { timeout: 5e3 }, (err, stdout)' \
                     '"-s", service], { timeout: 45e3 }, (err, stdout)' \
      --replace-fail '[...allowRanges, ...parseAllowRanges(LOOPBACK_ALLOW_RANGES)] : allowRanges;' \
                     'parseAllowRanges(LOOPBACK_ALLOW_RANGES) : [];' \
      --replace-fail 'const allowRanges = parseAllowRanges(options.allowRanges);' \
                     'const allowRanges = hostname2.includes(".") && !/(?:^|\.)(?:local|lan|internal|home\.arpa|ts\.net)$/.test(hostname2) ? parseAllowRanges(options.allowRanges) : [];'
  '';
  installPhase = ''
    mkdir -p "$out"
    cp -r dist node_modules package.json "$out/"
  '';
}
