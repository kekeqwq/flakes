{
  config,
  lib,
  pkgs,
  modulesPath,
  ...
}:
{
  imports = [ (modulesPath + "/installer/cd-dvd/installation-cd-minimal.nix") ];

  networking.hostName = "pc-live";
  # This ID is for the disposable Live session, not the installed PC.
  networking.hostId = "16d7a2c8";
  isoImage.edition = "pc-live";

  # Use the latest standard Nixpkgs 7.x kernel and its matched ZFS module,
  # with no custom kernel patches or force-imports of disks found at boot.
  boot.kernelPackages = pkgs.linuxPackages_latest;
  assertions = [
    {
      assertion = lib.hasPrefix "7." config.boot.kernelPackages.kernel.version;
      message = "PC Live requires the latest Nixpkgs Linux 7.x kernel.";
    }
  ];
  boot.supportedFilesystems.zfs = true;
  boot.zfs = {
    extraPools = [ ];
    forceImportRoot = false;
    forceImportAll = false;
    requestEncryptionCredentials = false;
  };
  systemd.services.zfs-zed.enable = false;
  boot.swraid.enable = lib.mkForce false;
  hardware.cpu.amd.updateMicrocode = true;

  # Deliberately public root login on this disposable installer only.
  # Never boot it on a network from which untrusted peers can reach it.
  services.openssh = {
    enable = true;
    settings = {
      AllowUsers = [ "root" ];
      PermitRootLogin = "yes";
      PasswordAuthentication = true;
      PermitEmptyPasswords = true;
      KbdInteractiveAuthentication = false;
    };
  };
  security.pam.services.sshd.allowNullPassword = true;
  networking.firewall.allowedTCPPorts = [ 22 ];
  services.getty.helpLine = lib.mkForce ''
    PC Live: anyone who can reach port 22 can log in as root without credentials.
    Use only on an isolated install network. Connect with: ssh root@<IPv4>
    Use ip -br addr to find the addresses. No internal disks are prepared automatically.
  '';

  environment.systemPackages = with pkgs; [
    config.boot.zfs.package
    cryptsetup
    dosfstools
    efibootmgr
    gptfdisk
    libfido2
    lvm2
    nvme-cli
    parted
    pciutils
    smartmontools
    tmux
    usbutils
    util-linux
  ];
}
