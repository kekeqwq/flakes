{
  lib,
  stdenv,
  kmod,
  kernel,
  kernelModuleMakeFlags,
}:
let
  dir = "lib/modules/${kernel.modDirVersion}";
  kdir = "${kernel.dev}/${dir}/build";
in
stdenv.mkDerivation {
  pname = "sunshine-vkms";
  inherit (kernel) version;
  nativeBuildInputs = kernel.moduleBuildDependencies ++ [ kmod ];
  dontUnpack = true;
  dontConfigure = true;
  dontStrip = true; # Preserve the Kbuild signature.
  dontPatchELF = true;
  buildPhase = ''
    runHook preBuild
    test -f ${kdir}/.config
    # Reuse a distro-provided VKMS, if present. Never install two copies.
    if ! grep -Eq '^CONFIG_DRM_VKMS=[ym]$' ${kdir}/.config; then
      for option in DRM DRM_CLIENT_SELECTION DRM_KMS_HELPER DRM_GEM_SHMEM_HELPER CRC32 CONFIGFS_FS; do
        grep -Eq "^CONFIG_$option=[ym]$" ${kdir}/.config || {
          echo "VKMS needs CONFIG_$option in the selected kernel" >&2
          exit 1
        }
      done
      cp -r ${kernel.src}/drivers/gpu/drm/vkms ./vkms
      chmod -R u+w vkms
      make -C ${kdir} M="$PWD/vkms" CONFIG_DRM_VKMS=m \
        ${lib.escapeShellArgs kernelModuleMakeFlags} -j"$NIX_BUILD_CORES" modules
      test "$(modinfo -F vermagic vkms/vkms.ko | cut -d ' ' -f 1)" = ${lib.escapeShellArg kernel.modDirVersion}
    fi
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    mkdir -p "$out/${dir}"
    if [[ -f vkms/vkms.ko ]]; then
      # Use modules_install so signed kernels retain the normal signing path.
      make -C ${kdir} M="$PWD/vkms" CONFIG_DRM_VKMS=m INSTALL_MOD_PATH="$out" DEPMOD=true \
        ${lib.escapeShellArgs kernelModuleMakeFlags} modules_install
      find "$out/${dir}" -name 'vkms.ko*' -type f | grep -q .
    fi
    runHook postInstall
  '';
  meta = {
    description = "VKMS from the running kernel's source and module ABI, when not already enabled";
    license = lib.licenses.gpl2Only;
    platforms = lib.platforms.linux;
  };
}
