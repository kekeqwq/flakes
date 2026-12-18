# PC：Windows 11 单显卡热切换

目标：在 Mac 的 Rex 会话里用 `live-drop-gpu` / `live-get-gpu` 交接 RX 7800 XT，`gpu-status` 只读查询。宿主不重启，Windows 冷启动、正常关机；不是两个系统同时用卡。默认启动始终是 Linux 桌面。先验证热切换，不同时开发重启方案；若不可行，先撤销热切换专用改动再另议。

**09 进行中：2026-12-18 已用完整介质全新安装 `pc-win`，OOBE 已交给用户。** 同名旧实例因缺组件未通过验收，已正常关机并删除，无保留备份。06b–06f、09a、09c–09d 仅为旧实例历史。当前以 09e–09g 为准，勿重建或覆盖新盘、TPM 和 UEFI 状态。

## 1. 现在：不重启、不停业务

- [x] 01. 已独立下载 Atomic 第二分片（2026-12-17），保存在 PC `~/.local/state/pc-live-gpu/spare/Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf`。按 `llama-models.sh` 的 `dbc6fe05`，11,520,258,240 字节，下载后及独立复读 SHA-256 均为 `49b857ad091ade192fedea77effbb613853803ec78cfef2a021d0502106ad089`。不同 inode、权限 0600，线上替换见 06。
- [x] 02. 旧 5.51 GB 镜像虽通过 WIM 校验，却没有集成 Edge 和预装应用。2026-12-18 已用微软签名的 UUP 组件和同版 DISM 重制 [Future Platforms 29728.1002](https://learn.microsoft.com/en-us/windows-insider/release-notes/experimental-future-platforms/preview-build-29728-1002) x64 en-US。PC 仅保留 `~/29728.1002_X64_EN-US_PRO_PROWORKSTATION_UUP.ISO`（7,478,134,784 字节，SHA-256 `18a43c36b351b918536a6acf2fc7feae8e7a4b3e9514edeb67bd72c831c1d0d2`）。这是本地重制版，不是微软发布的原盘；校验值只对应本文件。
  - 索引 1 Professional、2 ProfessionalWorkstation。对照 CompDB 核实 50 个预装应用、13 个框架，DISM 集成 Edge、WebView2 及 .NET 4.8.1 KB5137301。读回 ISO 核对 BIOS / UEFI 引导、两份 WIM、两个索引的应用程序文件与 Edge 运行文件。
  - 断网 WinPE 用 DISM 从成品 ISO 对索引 2 执行 `/Apply-Image /Verify /CheckIntegrity /EA`，仅展开到临时目录。复查 63 个预配包、Edge / WebView2 主程序、WinRE 和组件存储健康状态。已删除制作环境。未启动安装后的桌面；首次登录、浏览器关联等仍须另行验收。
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
- [x] 07. 2026-12-17 19:56 CST，用户调整 BIOS 后已从默认 Linux 第 21 代启动。16/16 线程有 `svm`，`kvm_amd` 已加载，NPT 启用；普通用户打开 `/dev/kvm`，`KVM_GET_API_VERSION=12`，建议 16 vCPU。实测 Linux 7.3.9，ZFS、两块盘、网络、Rex、显卡和 IOMMU 分组复核见下。未启动虚拟机或复位显卡。
- [x] 08. 2026-12-17 20:06 CST，经现场确认，`enp9s0` 成为 `br0` 的二层端口。宿主沿用原 MAC 和 DHCP 身份，OpenWrt 仍分配 `192.168.2.150/24`。两次从 Mac 新建 LAN / 尾网 SSH 并通过 Rex 和尾网 HTTPS 检查后才保存配置、撤销两道回退；保存后复验通过。没有 NAT、Macvtap 或静态租约。跨重启验证留待下次维护，Windows 独立租约在 10 验收。
- [x] 09a. 2026-12-17 20:25 CST，关机状态下只读独占检查 ZVOL，主、备 GPT 的 CRC、分区和磁盘身份一致。Windows 分区引导扇区与 `blkid` 均识别为 NTFS，未见 BitLocker 卷标记。关机快照及 8,165,150,620 字节的本地 ZFS 导出、配套私有状态和校验记录见下。不是异机备份，不代表今后不会启用设备加密。
- [x] 09b. 2026-12-17 20:42 CST，PC `nixos-rebuild switch` 到第 23 代，libvirt 12.8.0、`qemu_kvm` 和 swtpm 已启用。旧的第 22 代 libvirt 不支持指定的挂载命名空间，勿用作虚拟化回退。无宿主重启，仍从第 21 代引导；用户监控、Rex、SSH、Niri、Sunshine 及模型接口复验正常。
- [x] 09c. 关机备份复读、旧域和状态不存在、私有 XML 与模板加既有身份匹配。首次定义 `pc-win` 后先暂停启动，验证 KVM、独立挂载命名空间、实际盘和 UEFI 文件描述符、非 root 的 QEMU / swtpm 及回环 VNC，再恢复运行。12 个 KVM vCPU 线程、32 GiB、`vnet0` 在 `br0` 转发，ZVOL 有新写入。20:42 开通 Mac 本机 SSH 网页控制台，20:43 确认有一个客户端。没有访问客机画面或账号。
- 09c 后的临时登录：2026-12-17 经用户确认，原限时网页已关闭，替换为仅限 Mac 回环的 SSH 控制台，无固定时限；隧道、来宾或原 VNC 监听结束时失效。Linux 正常解锁且 `pcscd` 空闲释放后才热插入指定单个 USB 设备，核实 QEMU 已接管 FIDO 接口，持久 XML 无 `hostdev`，控制器仍归 Linux。不是 15 的控制器直通许可。不要复用旧总线号或对同型号设备自动转交。
- [x] 09d. 2026-12-18 00:35–00:37 CST，核实原来宾身份、无 `hostdev`、FIDO 接口已回到 `usbhid`。ACPI 正常关机后核实 libvirt 关机原因、QEMU / swtpm 退出、ZVOL 无持有者、只读独占及 GPT 匹配。按用户要求删除旧来宾及所有已知恢复材料，见下。`br0` 仅余物理口，监控和网络正常。未重启 Linux，未直通 GPU 或 USB 控制器。
- [x] 09e. 2026-12-18 09:48 CST，重验 02 的 ISO、两份 WIM 和驱动盘哈希。断网 WinPE 在新 GPT 稀疏盘上应用工作站版索引 2（`/CheckIntegrity /Verify /EA`），注入 VirtIO、建立 UEFI 引导并暂存 WinRE。关机后核对注册表、BCD、EFI 签名和三套驱动；内核、OOBE、Edge、WebView2、WinRE 文件哈希与 WIM 一致，确认 Store、终端、记事本等应用目录存在。
- [x] 09f. 新建 `pcpool/vm/windows`（2560 GiB、16 KiB 块、zstd、`volmode=dev`、`sync=standard`、无预留）。复读全部 131 个数据区段（17,297,702,912 字节）与源摘要一致，空洞抽检为零。10:07 用全新 UUID、MAC、TPM 2.0 与微软密钥模板初始化的 NVRAM 启动。暂停状态下核实 KVM、实际盘、独立挂载命名空间、非特权 QEMU / swtpm、`br0` 和私有控制台后放行。无物理设备直通，未卸载 Atomic。
- [x] 09g. 10:08 首次启动检测到 CloudExperienceHost 和地区或键盘阶段标记，停止只读安装检查后交接网页。验证了 Mac 回环、网页资源、跨站拒绝、WebSocket 和实际 RFB 协议头，未请求画面或输入。已移除本次 WinPE、临时 RAW 和展开文件，保留 02 的 ISO。
- [ ] 09. 用户完成 OOBE 后，验收 Windows 桌面、上网、实际启动 Edge / WebView2、浏览器关联、Store、终端、记事本、安全中心与激活状态，核对 BitLocker 状态及恢复路径。离线文件校验和进入 OOBE 不代表验收完成。
- [ ] 10. 安装或确认 Guest Agent，在 OpenWrt 验证 Linux 与 Windows 两个独立 DHCP 客户端；核对设备、WinRE、TRIM、远程关机和冷启动。关机后一起备份磁盘、NVRAM、TPM。

## 3. 现场：先 GPU，后 USB

- [ ] 11. `gpu-status` 核实驱动、设备使用者、虚拟机、模型/生图、锁屏、网络与 Rex。锁屏中先人工解锁；禁止杀 locker、停止含活动 locker 的服务组或终止整个用户会话。
- [ ] 12. 先测试无虚拟机的显卡与 HDMI 音频解绑、复位和回绑。无头期间复查 Rex 和 `hezu-surge-ios.service` 的巡检时间持续更新。检查 Niri、Sunshine、显示输出、HIP 推理和失败恢复。
- [ ] 13. `live-drop-gpu`：互斥并阻止新请求，忙时拒绝，卸载空闲模型，正常退出图形会话，确认设备释放，交给 VFIO，再启动 Windows。验证 HDMI 采集卡、AMD 驱动、Windows Sunshine。
- [ ] 14. `live-get-gpu`：Guest Agent/ACPI 关机，确认 QEMU 释放设备后恢复 amdgpu、HDMI 音频、Linux 桌面和服务。处理客机自行关机、启动失败和重复调用，不自动强制断电。
- [ ] 15. 在主板旁逐口映射、确认独立 USB 控制器及复位范围后再启用。YubiKey、宿主网卡、NVMe 必须保留；不拆分 IOMMU 隔离组。
- [ ] 16. 多轮游戏负载和模型推理往返，验证显示、编码、音频、网络、锁屏和 ZFS。原生复位确实失败才评估单独的 Navi 32 补丁；不以升级到 ZFS 未支持的内核作为默认解法。

## 操作记录与约束

### BIOS 调整后（2026-12-17 19:56–19:58 CST）

- `9f819a8`，`/run/booted-system`、`/run/current-system` 和系统 profile 一致；`7.3.9` 的 ZFS、KVM AMD、VFIO PCI、amdgpu 模块版本匹配。`pcroota` / `pcrootb` 已打开，分别对应 `nvme1n1p2` / `nvme0n1p1`。ZFS 2.4.5，`pcpool` 在线，无已知数据错误。本次导入后两盘计数均为 0；保留 06a 的历史 CKSUM 2 记录，不据此认定原因消失。Windows ZVOL 标识、容量和私有状态文件已复核，未挂载客机卷。
- Re-Size BAR 设为 `Auto`，实测 RX 7800 XT 的 BAR0 为 16 GiB，位于 4 GiB 以上，驱动可见显存等于全部可用显存。PCIe 16 GT/s ×16，`amdgpu` / `snd_hda_intel` 仍绑定，25 个 IOMMU 组，显卡和音频仍分别独占 18 / 19。上游 `0000:0b:00.0` 下只有这两个功能，GPU 仍只报告 `bus`。直通时须验证客机 64 位 MMIO 空间、驱动及回绑，不能从宿主大 BAR 推断通过。
- **USB 组 23** 仅 `0000:0e:00.3`（`1022:149c`，本次为 USB 总线 3 / 4），但当前接有 Yubico 设备。禁止直接交给 Windows。15 时先现场确认端口，将宿主认证设备移到 Linux 保留的控制器并验证可用，再检查候选控制器没有其他宿主必需设备。`0000:02:00.0` 属组 15（总线 1 / 2），与 NVMe 和 `enp9s0` 等同组，始终留给 Linux。
- Niri、Sunshine、Rex（linger）、SSH、Tailscale、模型路由运行正常，`HDMI-A-1` 2560×1440 @ 119.998 Hz。Mac 经 LAN 和尾网 SSH、Rex 远程查询、尾网 HTTPS 均通过。
- 08 预检：NetworkManager 1.58.1，`enp9s0`（`igc`）1 Gb/s 全双工，当前为运行时 `Wired connection 1`（优先级 −999）。OpenWrt `192.168.2.1` 发放 `192.168.2.150/24`，DHCP 主机名 `pc`，客户端 ID 为 `01` 加有线口 MAC。保留此身份但不保证租约不变。支持 NetworkManager 检查点；切换前须另备不依赖 SSH 的回退，不能假定临时有线配置会保留。

### 宿主桥接（08，2026-12-17）

- 一次性现场迁移脚本 [`bridge.sh`](./bridge.sh)，不是 `switch` 时执行的激活脚本。三个配置均已由 NetworkManager 写入 `/etc/NetworkManager/system-connections/`（`Unsaved=false`、`Flags=0`）。`pc-br0`、`pc-br0-uplink` 自动连接优先级 100，桥自动连接端口，原 `Wired connection 1` 保留在 −999。不要再用 `ensureProfiles` 生成另一套同名配置。原机无需重复执行，重装系统时需重新部署；不把私有连接文件复制进仓库。
- `br0` 有唯一 IPv4 默认路由，网关、DNS、DHCP 服务均为 `192.168.2.1`。`enp9s0` 无独立 IPv4，端口 `forwarding`；单物理上联，STP 关闭，不得再接第二条会形成环路的上联。`tailscale0` 不入桥。外部 HTTPS、Rex、Niri、Sunshine 和模型服务已复核。未启动 Windows、未测试故障触发回退或重启。
- 新装同一硬件时，先确认已有直连和本地恢复手段，再运行 `bash hosts/pc/bridge.sh prepare`、`bash hosts/pc/bridge.sh try`。原直连先保存，候选配置暂存内存。180 秒 NetworkManager 检查点仅覆盖有线口，210 秒用户定时器独立恢复直连。立即从 Mac 重新验证两路 SSH、Rex 和尾网 HTTPS，在 120 秒内执行 `bash hosts/pc/bridge.sh confirm`；失联时不要重启或反复发起试切。`check` 和试切时的 `revert` 依赖本次引导的运行时状态，确认后 `revert` 不再执行。
- 持久化后如需退回直连，只在 Windows 已正常关机、现场操作 PC 时执行：先 `nmcli con mod pc-br0-uplink connection.autoconnect no`，再 `nmcli con mod pc-br0 connection.autoconnect no connection.autoconnect-ports 0`，停用活动的 `nmcli con down pc-br0`，随后 `nmcli con up 'Wired connection 1' ifname enp9s0`。核对 DHCP 和管理通道，不删除原连接或重启整个网络服务。

### BIOS 调整前基线（2026-12-17）

- ASUS ROG STRIX B550-XE GAMING WIFI：[官方手册](https://dlcdnets.asus.com/pub/ASUS/mb/SocketAM4/ROG_STRIX_B550-XE_GAMING_WIFI/E17678_ROG_STRIX_B550-XE_GAMING_WIFI_BIOS_EM_WEB.pdf#page=27) 第 27 页 Advanced → CPU Configuration → SVM Mode；第 37 页 AMD CBS → IOMMU。当时已有 IOMMU，但 CPU 不报告 `svm`，没有 `/dev/kvm`。
- `0000:0c:00.0` 为 RX 7800 XT（`1002:747e`，子系统 `1458:2413`），当前 `amdgpu`，启动显卡，`reset_method=bus`；`0000:0c:00.1` 是 `1002:ab30` HDMI 音频，当前 `snd_hda_intel`。两功能各自独占组 18 / 19。总线复位不等于保证可回绑。只处理对应 PCI 功能，不全局卸载音频驱动。
- USB 组 15 同组有宿主网卡和 NVMe，禁止直通；组 23 仅一个控制器，尚未确认物理端口。数字不是授权依据；重启后按设备身份、同组成员和上游复位范围重新核对。
- 本次快照中 Niri 持有 DRM；Strata、Sunshine、Xwayland、Telegram、桌面门户持有渲染设备，Strata 还使用 KFD，WirePlumber 打开了 HDMI 音频控制设备。非特权进程视图不完整，切换前必须重新核对。Rex 在用户 `app.slice`、linger 已开，不随 `graphical-session.target` 停止。不能用 `terminate-user`。锁屏保护和生图锁必须覆盖交接窗口，不能只检查一次 `/slots`。

### 无头期间的频道监控

- `hezu-surge-ios.service` 是 [按用户单独安装的频道监控](../../NixOS/server/hezu-surge-ios/README.md)，不随 Niri 退出。2026-12-17 此次开机在 19:54:46 启动，比 `graphical-session.target` 早 15 秒；`default.target` 已启用，`Linger=yes`。服务未持有 GPU；清空显示环境后只读 `check` 成功解析 20 条。当前走公开频道预览（正常间隔 20 秒），不依赖 Telegram Desktop 登录，不代表 APNs 已送达。保留用户管理器和网络，不要停止整个 `app.slice`。

### 旧实例清理（09d）

- 已注销 `qemu:///system` 的 `pc-win`，移除专用 NVRAM、TPM、`pcpool/vm/windows@pre-kvm-20261217`、`pcpool/vm/windows` 和 `/var/lib/pc-win-backups/pre-kvm-20261217/` 的导出与私有状态。删除前卷和快照共占 30,199,451,648 字节，并非逻辑容量 2560 GiB。空的 `pcpool/vm` 父数据集保留。
- 已删除 `~/.local/state/pc-win/` 及 `~/.local/state/pc-live-gpu/win-deploy/` 中的旧启动文件、初装 RAW、预览 QCOW2 和临时状态。旧控制台已失效。之后另按用户要求删除四个旧 UUP 下载目录（`~/2972x`、`~/29728`、`~/26300`、`~/26340`）及其中的 ISO；保留公开模板、驱动介质与模型备用分片。

### 当前实例与模板约束

- 若另行部署，需重新确认介质、磁盘目标及身份。来宾如启用 BitLocker，由用户私下保存恢复材料，不向聊天发送密钥。
- NixOS 仅在 PC 启用系统 libvirt。锁定的 libvirt 12.8 要求同时编入 libacl 与 libselinux 才能隔离 `/dev`；Meson 的存储驱动还需 `secdriver_selinux` 才链接后者。只增加此包的编译选项，不改变宿主 LSM。构建自测 137 通过、2 跳过、0 失败。`qemu-libvirtd`、`pc-swtpm` 分开运行；不授予 `keke` 管理组或磁盘组权限，不开放用户态桥接助手。宿主不自动恢复上次来宾，关机等待来宾正常退出。不要在来宾活动时回滚、切换系统或重启。

PC 的 `system.extraDependencies` 保留当前模板及其引用的公开固件、驱动盘。需要单独检查时可在 PC 仓库根目录构建（只生成通用模板，不能拿它直接定义域）：

```bash
nix build .#nixosConfigurations.pc.config.system.build.pcWindowsInstall \
  -o "$HOME/.local/state/pc-live-gpu/windows-install.xml"
```

1. 使用系统的 `/run/libvirt/nix-emulators/qemu-system-x86_64`，管理时显式指定 `sudo virsh -c qemu:///system`。不开放远程 libvirt。`br0` 的物理口是 `enp9s0`，不桥接 Tailscale。
2. 唯一系统盘为 `/dev/zvol/pcpool/vm/windows`（VirtIO SCSI raw、`cache=none`、`discard=unmap`），不直通物理盘。Windows ISO、磁盘、NVRAM、TPM 状态与恢复材料不进仓库或 Nix store。不要向虚拟机共享 home。
3. `pc-win`（Q35、6 核 12 线程）不设置自启动。现场实例与 32 GiB 模板不同：为与已加载模型共存使用 16 GiB，启用 Hyper-V 时钟、中断与计时器优化。持久配置不含 GPU 或物理 USB 设备。只挂载只读 VirtIO 驱动盘供安装 `guest-agent/qemu-ga-x86_64.msi`，用完移除。
   - 实例的 VNC 仅监听 `/run/pc-win-console/vnc.sock`，不监听 TCP。宿主重启后须先恢复 root 管理的运行目录及最小 ACL，允许 `qemu-libvirtd` 建立套接字、`keke` 穿越目录并连接套接字；不要给用户目录写权限。
   - 本次 `pc-win-web-29728.service` 是用户级临时服务，校验 QEMU 进程、启动时间及套接字身份。Rex 转发私有网页套接字到 Mac 回环，没有固定时限；浏览器可重连。关闭转发不等于关机。来宾进程或监听更换后要重新核验并开通，不能把旧网页自动接给其他实例。
4. 后续修改既有域，保留 UUID、MAC、系统盘和私有状态，不反复重套初装模板。切换硬件前确认 BitLocker 状态与恢复路径。Windows 可用独立 Tailscale 身份，Sunshine 在真卡阶段配置。

### 共用池空间

- ZVOL 逻辑大小固定，`refreservation=none` 不提前占满。宿主和客机按实际写入共用池空间，Windows 显示的可用空间不代表池一定有这么多余量。观察 `zfs list -o name,used,avail,refer,usedbysnapshots -r pcpool` 和 `zpool list pcpool`，保留宿主及快照余量。
- Windows 删除文件后清空回收站，管理员 PowerShell 执行 `Optimize-Volume -DriveLetter C -ReTrim -Verbose`。用非稀疏、不可高度压缩的测试文件比较写入前、写入后与回收后的 ZVOL 占用和池可用量。压缩、分配粒度、快照或克隆引用都会影响释放量；不靠 `zpool trim` 回收客机文件。
- 腾空间不用缩 C 盘。扩容需检查余量、备份，先扩大 ZVOL，再处理 GPT 备用表并扩展 Windows 分区和 NTFS。缩容须先缩 NTFS 和分区、确保末尾不留数据并正确处理 GPT；直接调小 `volsize` 会截断数据。优先迁移到较小的新卷并验证后再处理旧卷。
