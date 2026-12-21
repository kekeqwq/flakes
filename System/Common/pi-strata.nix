{
  inputs,
  lib,
  pkgs,
  ...
}:
let
  host = "pc.tail5e192.ts.net";
  endpoint = "https://${host}";
  # Public ED25519 host key, verified independently on the existing PC SSH connection.
  # Scope the pin to this invocation; do not alter users' SSH config or known_hosts.
  knownHosts = pkgs.writeText "pi-pc-image-known-hosts" ''
    ${host} ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGOfZ3Ngjob/iCn4SvCzwn0L36MEsl5mbVpBNsWrGbdF
  '';
  deployment = {
    inherit endpoint host;
    chatModels =
      lib.attrValues (lib.importJSON ./pi-pc-models.json) ++ lib.importJSON ./pi-pc-legacy.json;
    knownHosts = toString knownHosts;
    ssh = if pkgs.stdenv.hostPlatform.isDarwin then "/usr/bin/ssh" else "${pkgs.openssh}/bin/ssh";
  };
  # Escape the JSON for insertion inside a TypeScript string literal.
  encodedDeployment = builtins.toJSON (builtins.toJSON deployment);
  extension = pkgs.replaceVars ./pi-pc-image.ts {
    deployment = builtins.substring 1 (builtins.stringLength encodedDeployment - 2) encodedDeployment;
  };
  seed = pkgs.writeShellApplication {
    name = "pi-seed-pc-strata-endpoint";
    runtimeInputs = [ pkgs.jq ];
    text = ''
      exec ${pkgs.bash}/bin/bash ${./pi-strata-auth.sh} "$1" ${endpoint}
    '';
  };
in
{
  myuser.hm.home.file.".pi/agent/extensions/pc-image.ts".source = extension;
  myuser.hm.home.file.".pi/agent/extensions/pc-vision.ts".source = ./pi-pc-vision.ts;
  myuser.hm.home.activation.seedPcStrataEndpoint =
    inputs.home-manager.lib.hm.dag.entryAfter [ "writeBoundary" ]
      ''
        run ${seed}/bin/pi-seed-pc-strata-endpoint "$HOME/.pi/agent"
      '';
}
