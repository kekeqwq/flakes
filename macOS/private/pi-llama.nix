{ inputs, pkgs, ... }:
let
  seed = pkgs.writeShellApplication {
    name = "pi-seed-pc-llama-endpoint";
    runtimeInputs = [ pkgs.jq ];
    text = ''
      exec ${pkgs.bash}/bin/bash ${./pi-llama-auth.sh} "$1" https://pc.tail5e192.ts.net
    '';
  };
in
{
  myuser.hm.home.activation.seedPcLlamaEndpoint =
    inputs.home-manager.lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      run ${seed}/bin/pi-seed-pc-llama-endpoint "$HOME/.pi/agent"
    '';
}
