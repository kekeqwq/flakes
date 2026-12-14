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
                     'const allowRanges = hostname2.includes(".") && !/(?:^|\.)(?:local|lan|internal|home\.arpa|ts\.net)$/.test(hostname2) && surgeFakeDnsActive(options.allowRanges) ? parseAllowRanges(options.allowRanges) : [];'
    # Recheck interface state for each request/redirect: no Pi reload when
    # switching Surge Enhanced Mode on/off. DNS and HTTP are not redirected.
    substituteInPlace dist/index.js \
      --replace-fail 'import { homedir, hostname, tmpdir } from "node:os";' \
        $'import { homedir, hostname, tmpdir, networkInterfaces } from "node:os";\nfunction surgeFakeDnsActive(ranges) {\n  return process.platform === "darwin" && ranges?.includes("198.18.0.0/15") &&\n    Object.entries(networkInterfaces()).some(([name, addresses]) => /^utun[0-9]+$/.test(name) &&\n      addresses?.some(entry => entry.family === "IPv4" && entry.address === "198.18.0.1" && entry.netmask === "255.254.0.0"));\n}'
  '';
  installPhase = ''
    mkdir -p "$out"
    cp -r dist node_modules package.json "$out/"
  '';
}
