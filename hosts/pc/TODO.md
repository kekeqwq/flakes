# PC：Windows 11 单显卡热切换

目标：在 Mac 的 Rex 会话里用 `live-drop-gpu` / `live-get-gpu` 交接 RX 7800 XT，`gpu-status` 只读查询。宿主不重启，Windows 冷启动、正常关机；不是两个系统同时用卡。默认启动始终是 Linux 桌面。先验证热切换，不同时开发重启方案；若不可行，先撤销热切换专用改动再另议。

**06f 已安全关闭 Windows，下一项 07 是现场开启 SVM。** TCG 速度过慢，用户决定改用 KVM 继续；只确认到 OOBE，未验收登录、桌面或 BitLocker 状态。未注册 libvirt 域、未迁移宿主网络、未直通物理设备。

## 1. 现在：不重启、不停业务

- [x] 01. 已独立下载 Atomic 第二分片（2026-12-17），保存在 PC `~/.local/state/pc-live-gpu/spare/Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf`。按 `llama-models.sh` 的 `dbc6fe05`，11,520,258,240 字节，下载后及独立复读 SHA-256 均为 `49b857ad091ade192fedea77effbb613853803ec78cfef2a021d0502106ad089`。不同 inode、权限 0600，线上替换见 06。
- [x] 02. 2026-12-17 复核 `~/29728/29728.1002_MULTI_X64_EN-US.ISO`，SHA-256 `47cc0d26900820fe0139db452d1d3c1ae229995d8cdb2b75e9decb1134f0b425`。含 x64 EFI 引导、BCD；`boot.wim` 与 `install.wim` 均通过 `wimlib-imagex verify`。Windows 11 29728.1002 en-US，索引 1 Professional，2 Pro for Workstations。7-Zip 仍提示 UDF 尾部数据，尚未实际引导。
- [x] 03. 运行 `7.3.8`，当前系统/下次默认 `7.3.9`；两者都已有匹配的 ZFS 2.4.5、KVM AMD、VFIO PCI、amdgpu 模块（vermagic 已核对）。[上游 2.4.5](https://github.com/openzfs/zfs/releases/tag/zfs-2.4.5) 与本仓库锁定的 nixpkgs 均支持到 7.3；不升 7.4、不预装第三方模块。硬件与进程基线见下。
- [x] 04. PC `~/.local/state/pc-live-gpu/tools/` 已用锁定的 nixpkgs `769f2ab` 缓存 QEMU/KVM 11.1.2、libvirt 12.8.0、swtpm、OVMFFull 202611 与 `virtio-win` 0.1.302-1。驱动 ISO 已校验，含 Win11 amd64 的 `vioscsi`、`NetKVM`、`vioserial` 和 `guest-agent/qemu-ga-x86_64.msi`。`OVMF_VARS.ms.fd` 启用了 Secure Boot，内含微软 2011/2023 证书；用模板内的 PCA 2011 验证了 Windows ISO 的 El Torito 和 UDF 两份 `bootx64.efi` 签名。未启动虚拟机。
- [x] 05. `windows-install.nix` 仅提供离线构建产物。Mac 求值与 PC 隔离构建得到相同的 `pc-win-install.xml`，通过 libvirt 12.8.0 的 `domain.rng` 和 `virt-xml-validate`；已核对无 `hostdev`、无目录共享、仅回环 VNC、独立 TPM 与 NVRAM。PC 预备副本：`~/.local/state/pc-live-gpu/windows-install.xml`。不代表实机引导通过。

## 2. 维护窗口：需要空闲或现场确认

- [x] 06. 2026-12-17 16:27 CST，确认空闲后卸载 Atomic，原子替换第二分片（inode 8432 → 89588）。新文件完整复读 SHA-256 与 01 一致，独立备用文件仍保留。重新加载后核对 Strata 实际 mmap 的是 89588；Mac 经尾网流式请求 `137 × 21` 返回 `2877`、`stop`，恢复 219K 空闲槽。
- [x] 06a. 2026-12-17 16:32:37–16:36:13 CST 完整 `zpool scrub -w pcpool`，耗时 3 分 36 秒，修复 0 B、0 个错误。16:36:24 复查 `ONLINE`、`No known data errors`。`pcrootb` 的 CKSUM 仍为 2，扫描未新增，设备告警仍在，未执行 `zpool clear`。两盘扫描前后 SMART 严重警告、介质错误、错误日志均为 0，寿命消耗分别为 2% / 0%。本次 `pcrootb` 对应 `nvme0n1p1`，重启后重查映射；原错误原因未确定，继续观察新增校验错误。
- [x] 06b. 用户选定 **Windows 11 Pro for Workstations**。重验 ISO 摘要，确认 `install.wim` 索引 2、`ProfessionalWorkstation`、x64 en-US 29728.1002。按准备前可用空间 3,670,734,778,368 字节 × 75% 向下取整到 64 GiB 倍数，虚拟盘 2560 GiB。已在 `pcpool/home` 的私有临时稀疏文件中校验 GPT：512 MiB EFI、16 MiB MSR、2 GiB 恢复区、Windows 位于最后，便于将来扩容。
- [x] 06c. 2026-12-17 17:24 CST，临时 Q35/OVMF 的 WinPE 使用微软 DISM `/Apply-Image /Index:2 /EA`、`/Add-Driver`，BCDBoot 建立 UEFI 引导，ReAgentC 暂存 WinRE，随后关机。已离线核对 GPT、注册表 `ProfessionalWorkstation 29728.1002`、内核和 OOBE 文件、EFI 签名、BCD 指向此盘 Windows 分区、WinRE 文件及位置。VirtIO 三套 INF/CAT/SYS 均与驱动盘一致；`vioscsi` 为启动驱动，实际路径是 DriverStore（INF 目录号 13），不是 `System32/drivers`。Linux `wimlib` 忽略扩展属性的试展开未用作系统盘。WinRE 是否启用留待首次启动后确认。
- [x] 06d. 2026-12-17 17:28 CST，池在线、无已知数据错误、目标不存在，创建 `pcpool/vm/windows`。2560 GiB、16 KiB 块、zstd、`sync=standard`、`volmode=dev`，两项预留均为 0。118 个数据区段共 11,822,301,184 字节，全部复读与源摘要一致，空洞抽检为零。此时 ZVOL 实占 7.02 GiB。宿主可下发 discard，粒度 16 KiB；客机端到端回收待 10。更新后的 KVM XML 在 Mac 求值与 PC 隔离构建一致，libvirt 校验通过，唯一启动项是此盘，不挂 Windows 安装 ISO。
- [x] 06e. 2026-12-17 17:48 CST，预览副本退出后，`pc-win-tcg02.service` 使用正式 ZVOL、TPM 2.0、UEFI、4 vCPU、5 GiB RAM 及经用户确认的临时 NAT 开机。核对了实际设备、非特权 QEMU、来宾 NAT 连接和 Windows Boot Manager。18:46 确认 OOBE 国家或地区页。noVNC 键鼠测试在独立空盘环境进行，正式控制台仅通过 SSH 转发到 Mac 回环，已核实浏览器连接。交接后不截图、不读取或代输账号。网页两小时后自动关闭，不会关闭虚拟机。
- [x] 06f. 2026-12-17 18:50 CST，用户要求停止 TCG。Guest Agent 未响应，18:50:18 发送一次 ACPI 电源键请求，18:50:47 收到 `SHUTDOWN guest-shutdown`。确认 QEMU 正常退出（`Result=success`、状态 0），swtpm 退出，ZVOL 已释放，临时 NAT 和 Mac 网页隧道已关闭。未强制断电。原 ZVOL、TPM、NVRAM、身份文件保留，尚未制作关机一致性备份。
- [ ] 07. 用户在 ASUS BIOS 打开 SVM，保持 IOMMU。启动默认 Linux，照常触摸两次解锁。验证 `svm`、`/dev/kvm`、ZFS、网卡、Rex、显卡与 IOMMU 分组，记录实际内核。
- [ ] 08. 现场建立持久 `br0`，宿主和 Windows 各自通过 OpenWrt DHCP 获取地址。保留宿主网络身份，准备超时回退，重新验证 LAN、Tailscale 和 Rex。不用 NAT、Macvtap 或静态租约。
- [ ] 09. 迁移前私下备份同一关机时点的系统盘、TPM、NVRAM 和身份，核实 BitLocker 状态及恢复路径。启用 NixOS libvirt、QEMU 和 swtpm；首次定义 `pc-win`，复用 06d 的盘和 06e 的私有状态。KVM、Q35、OVMF、TPM 2.0、临时虚拟显卡，控制台经 SSH 转发；由用户继续 OOBE 和登录，确认桌面及上网，不重装。
- [ ] 10. 安装或确认 Guest Agent，核对设备、WinRE、DHCP、TRIM、远程关机和冷启动。关机后一起备份磁盘、NVRAM、TPM。

## 3. 现场：先 GPU，后 USB

- [ ] 11. `gpu-status` 核实驱动、设备使用者、虚拟机、模型/生图、锁屏、网络与 Rex。锁屏中先人工解锁；禁止杀 locker、停止含活动 locker 的服务组或终止整个用户会话。
- [ ] 12. 先测试无虚拟机的显卡与 HDMI 音频解绑、复位和回绑。检查 Niri、Sunshine、显示输出、HIP 推理、Rex 连接和失败恢复。
- [ ] 13. `live-drop-gpu`：互斥并阻止新请求，忙时拒绝，卸载空闲模型，正常退出图形会话，确认设备释放，交给 VFIO，再启动 Windows。验证 HDMI 采集卡、AMD 驱动、Windows Sunshine。
- [ ] 14. `live-get-gpu`：Guest Agent/ACPI 关机，确认 QEMU 释放设备后恢复 amdgpu、HDMI 音频、Linux 桌面和服务。处理客机自行关机、启动失败和重复调用，不自动强制断电。
- [ ] 15. 在主板旁逐口映射、确认独立 USB 控制器及复位范围后再启用。YubiKey、宿主网卡、NVMe 必须保留；不拆分 IOMMU 隔离组。
- [ ] 16. 多轮游戏负载和模型推理往返，验证显示、编码、音频、网络、锁屏和 ZFS。原生复位确实失败才评估单独的 Navi 32 补丁；不以升级到 ZFS 未支持的内核作为默认解法。

## 操作记录与约束

### 热切换前基线（2026-12-17，BIOS 更改后重测）

- ASUS ROG STRIX B550-XE GAMING WIFI：[官方手册](https://dlcdnets.asus.com/pub/ASUS/mb/SocketAM4/ROG_STRIX_B550-XE_GAMING_WIFI/E17678_ROG_STRIX_B550-XE_GAMING_WIFI_BIOS_EM_WEB.pdf#page=27) 第 27 页 Advanced → CPU Configuration → SVM Mode；第 37 页 AMD CBS → IOMMU。当前已有 IOMMU，但 CPU 不报告 `svm`，没有 `/dev/kvm`。
- `0000:0c:00.0` 为 RX 7800 XT（`1002:747e`，子系统 `1458:2413`），当前 `amdgpu`，启动显卡，`reset_method=bus`；`0000:0c:00.1` 是 `1002:ab30` HDMI 音频，当前 `snd_hda_intel`。两功能各自独占组 18 / 19。总线复位不等于保证可回绑。只处理对应 PCI 功能，不全局卸载音频驱动。
- USB 组 15 同组有宿主网卡和 NVMe，禁止直通；组 23 仅一个控制器，尚未确认物理端口。数字不是授权依据；重启后按设备身份、同组成员和上游复位范围重新核对。
- 本次快照中 Niri 持有 DRM；Strata、Sunshine、Xwayland、Telegram、桌面门户持有渲染设备，Strata 还使用 KFD，WirePlumber 打开了 HDMI 音频控制设备。非特权进程视图不完整，切换前必须重新核对。Rex 在用户 `app.slice`、linger 已开，不随 `graphical-session.target` 停止。不能用 `terminate-user`。锁屏保护和生图锁必须覆盖交接窗口，不能只检查一次 `/slots`。

### Windows 首次 KVM 引导交接

- 系统盘已就绪，**不要重新创建、格式化或再次应用 WIM**。保留同池的只读初装副本 `~/.local/state/pc-live-gpu/win-deploy/layout/pc-win.raw`（稀疏文件，实占约 5.8 GiB），首次冷启动验收后再处理。两者 GPT 标识相同，不可同时挂给客机；同池副本不替代独立备份。
- 临时 WinPE 的 `serial.log` 中 `STAGE_FAILED` 是按旧目录检查 `vioscsi.sys` 产生的误报。按驱动 INF 核实 DriverStore 后继续引导配置，最终 `WORKSTATION_OFFLINE_DONE`，关机后已核对注册表启动路径及驱动文件。不要复用临时 WinPE 变量盘。

- 06e 起以 PC `~/.local/state/pc-win/` 保存的 `identity.json`、`pc-win_VARS.fd`、`tpm2/` 为准。已校验 `pc-win-kvm.xml` 私有草稿沿用实际 UUID/MAC，仅供关机迁移后使用。**禁止直接用通用模板定义域、重新初始化 swtpm 或覆盖已有变量盘。** 确认旧 QEMU 和 swtpm 都退出后，按私有 XML 的目标路径迁移状态并复核权限、内容及 BitLocker 恢复路径，严禁两套 QEMU 同时访问系统盘。运行中不要拷贝状态当备份。

在 PC 仓库根目录构建（只生成通用模板；保留输出链接，避免固件和驱动被 GC）：

```bash
nix build .#nixosConfigurations.pc.config.system.build.pcWindowsInstall \
  -o "$HOME/.local/state/pc-live-gpu/windows-install.xml"
```

1. 现场另行启用 NixOS libvirt、`qemu_kvm`、swtpm，核对非特权 QEMU 的设备权限、`/run/libvirt/nix-emulators/qemu-system-x86_64` 和 `br0`。不开放远程 libvirt，不给普通账户任意管理宿主设备的权限。桥的物理口是 `enp9s0`，不桥接 Tailscale。
2. 唯一系统盘为 `/dev/zvol/pcpool/vm/windows`（VirtIO SCSI raw、`cache=none`、`discard=unmap`），不直通物理盘。Windows ISO、磁盘、NVRAM、TPM 状态与恢复材料不进仓库或 Nix store。不要向虚拟机共享 home。
3. 首次定义 `pc-win`（Q35、6 核 12 线程、32 GiB）须使用核对过的私有 XML，定义前检查同名域和残留状态，禁止覆盖。不设置自启动。通过 SSH 转发实际分配的回环 VNC 端口；此时没有 GPU / 物理 USB 直通。只挂载只读 VirtIO 驱动盘供安装 `guest-agent/qemu-ga-x86_64.msi`，用完移除。
4. 后续修改既有域，保留 UUID、MAC、系统盘和私有状态，不反复重套初装模板。切换硬件前确认 BitLocker 状态与恢复路径。Windows 可用独立 Tailscale 身份，Sunshine 在真卡阶段配置。

### 共用池空间

- ZVOL 逻辑大小固定，`refreservation=none` 不提前占满。宿主和客机按实际写入共用池空间，Windows 显示的可用空间不代表池一定有这么多余量。观察 `zfs list -o name,used,avail,refer,usedbysnapshots -r pcpool` 和 `zpool list pcpool`，保留宿主及快照余量。
- Windows 删除文件后清空回收站，管理员 PowerShell 执行 `Optimize-Volume -DriveLetter C -ReTrim -Verbose`。用非稀疏、不可高度压缩的测试文件比较写入前、写入后与回收后的 ZVOL 占用和池可用量。压缩、分配粒度、快照或克隆引用都会影响释放量；不靠 `zpool trim` 回收客机文件。
- 腾空间不用缩 C 盘。扩容需检查余量、备份，先扩大 ZVOL，再处理 GPT 备用表并扩展 Windows 分区和 NTFS。缩容须先缩 NTFS 和分区、确保末尾不留数据并正确处理 GPT；直接调小 `volsize` 会截断数据。优先迁移到较小的新卷并验证后再处理旧卷。
