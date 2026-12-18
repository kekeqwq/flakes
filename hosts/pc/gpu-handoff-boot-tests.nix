{ config, lib, ... }:
{
  options.my.pc.gpuHandoff.bootTests.enable = lib.mkEnableOption ''
    optional PC boot-menu entries for single-variable RX 7800 XT recovery experiments
  '';

  config = lib.mkIf config.my.pc.gpuHandoff.bootTests.enable {
    # Same kernel, firmware, ZFS and LUKS setup as the normal PC entry.
    # Do not combine these two knobs: we need independent comparisons.
    specialisation.pc-gpu-runpm-off.configuration = {
      system.nixos.tags = [ "gpu-runpm-off" ];
      boot.kernelParams = [ "amdgpu.runpm=0" ];
    };
    specialisation.pc-gpu-no-fbdev.configuration = {
      system.nixos.tags = [ "gpu-no-fbdev" ];
      # drm_client_lib.active is built into the pinned kernel. Empty means no
      # kernel DRM client; this is not amdgpu.dc=0 or nomodeset. It can affect
      # the local boot/VT display, so keep it out of the default entry.
      boot.kernelParams = [ "drm_client_lib.active=" ];
    };
  };
}
