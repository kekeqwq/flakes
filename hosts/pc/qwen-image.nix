{ pkgs, ... }:
let
  sd = pkgs.stable-diffusion-cpp.override { vulkanSupport = true; };
in
{
  # Internal entry point for the MBA Pi provider. No PATH command or open port.
  environment.etc."pc-qwen-image/execute".source = pkgs.writeShellScript "pi-image-execute" ''
    exec ${pkgs.python3}/bin/python3 ${./qwen-image-job.py} ${sd}/bin/sd-cli ${import ./gpu-handoff-gate.nix}
  '';
}
