# KVM template only. The first Windows boot already created private state.
# Do not define this file directly: carry over UUID, MAC, NVRAM and TPM (TODO.md).
{ pkgs }:
let
  firmware = pkgs.OVMFFull.fd;
  drivers = pkgs.virtio-win.src;
in
pkgs.writeTextFile {
  name = "pc-win-install.xml";
  text = ''
    <domain type="kvm">
      <name>pc-win</name>
      <memory unit="GiB">32</memory>
      <vcpu>12</vcpu>
      <os>
        <type arch="x86_64" machine="pc-q35-11.1">hvm</type>
        <loader readonly="yes" secure="yes" type="pflash" format="raw">${firmware}/FV/OVMF_CODE.fd</loader>
        <nvram template="${firmware}/FV/OVMF_VARS.ms.fd" templateFormat="raw" format="raw">/var/lib/libvirt/qemu/nvram/pc-win_VARS.fd</nvram>
      </os>
      <features>
        <acpi/>
        <apic/>
        <smm state="on"/>
      </features>
      <cpu mode="host-passthrough">
        <topology sockets="1" cores="6" threads="2"/>
      </cpu>
      <clock offset="localtime"/>
      <on_poweroff>destroy</on_poweroff>
      <on_reboot>restart</on_reboot>
      <on_crash>preserve</on_crash>
      <devices>
        <emulator>/run/libvirt/nix-emulators/qemu-system-x86_64</emulator>
        <controller type="scsi" index="0" model="virtio-scsi"/>
        <disk type="block" device="disk">
          <driver name="qemu" type="raw" cache="none" discard="unmap"/>
          <source dev="/dev/zvol/pcpool/vm/windows"/>
          <target dev="sda" bus="scsi"/>
          <blockio logical_block_size="512" physical_block_size="4096" discard_granularity="16384"/>
          <boot order="1"/>
        </disk>
        <!-- Read-only VirtIO guest tools for OOBE; never boot installation media. -->
        <disk type="file" device="cdrom">
          <driver name="qemu" type="raw"/>
          <source file="${drivers}"/>
          <target dev="sdb" bus="sata"/>
          <readonly/>
        </disk>
        <interface type="bridge">
          <source bridge="br0"/>
          <model type="virtio"/>
        </interface>
        <channel type="unix">
          <target type="virtio" name="org.qemu.guest_agent.0"/>
        </channel>
        <tpm model="tpm-crb">
          <backend type="emulator" version="2.0"/>
        </tpm>
        <controller type="usb" model="qemu-xhci"/>
        <input type="tablet" bus="usb"/>
        <graphics type="vnc" autoport="yes">
          <listen type="address" address="127.0.0.1"/>
        </graphics>
        <video>
          <model type="vga"/>
        </video>
      </devices>
    </domain>
  '';
  checkPhase = ''
    test -s ${firmware}/FV/OVMF_CODE.fd
    test -s ${firmware}/FV/OVMF_VARS.ms.fd
    test -s ${drivers}
    ${pkgs.libxml2.bin}/bin/xmllint --nonet --noout \
      --relaxng ${pkgs.libvirt}/share/libvirt/schemas/domain.rng "$target"
  '';
}
