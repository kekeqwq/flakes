# x86-64 PC Live ISO

从本仓库的锁定 `nixpkgs` 在 x86-64 Linux（或本地 x86-64 构建环境）构建：

```sh
nix build .#pc-live-iso --no-write-lock-file
sha256sum result/iso/*.iso
```

标准 NixOS 最小安装介质，支持 UEFI 与 USB 启动。使用锁定 Nixpkgs 的 `linuxPackages_latest`（当前 Linux 7.3.8）及相同 ABI 的 ZFS，包含 AMD 微码、常见网络驱动/固件、`cryptsetup`、`systemd-cryptenroll`、`fido2-token`、ZFS、分区和磁盘诊断工具。不开机分区、不自动解锁、不指定池或磁盘布局。进入 Live 后先用 `lsblk` 和 `zpool import`（不带池名，仅列出）核对设备。安装目标独立配置用户、SSH、hostId、磁盘和恢复凭据，不能复制此 Live 主机模块。

**只在隔离安装网络使用。** 有线网络默认 DHCP；控制台 `ip -br addr` 查看地址。`ssh root@<IP>` 不需要密码或客户端密钥，任何能访问端口 22 的机器都能取得 root。连接时核对 Live 控制台的主机密钥指纹（`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`）。装完关掉 Live 并拔出介质。该 ISO 不作为公开制品发布。

写盘前按容量、USB 总线和序列号核实目标是可覆盖的整块 U 盘；不能写内部盘、分区或正在使用的设备。写入后以 ISO 文件的字节长度回读并核对 SHA-256；哈希吻合不代替实机启动验收。
