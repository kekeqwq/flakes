{ pkgs, ... }:
let
  sd = pkgs.stable-diffusion-cpp.override { vulkanSupport = true; };
  job = pkgs.writeText "qwen-image-job.py" (import ./model-script.nix ./qwen-image-job.py);
in
{
  # Internal entry point for the MBA Pi provider. No PATH command or open port.
  environment.etc."pc-qwen-image/execute".source = pkgs.writeShellScript "pi-image-execute" ''
    exec ${pkgs.python3}/bin/python3 ${job} ${sd}/bin/sd-cli ${import ./gpu-handoff-gate.nix}
  '';
}
