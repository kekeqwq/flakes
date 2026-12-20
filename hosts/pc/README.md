# PC — 两盘 LUKS2 + ZFS 条带

AMD Ryzen 7 5700X3D、Radeon Navi 32、Intel AX200 / I225-V、两块 Solidigm P44 Pro 2 TB。继承通用桌面和服务器配置；使用锁定 Nixpkgs 的标准 `linuxPackages_latest` 与匹配 ZFS；不用 Surface 内核、设备树、固件或 FullIO。新实例 `system.stateVersion = "27.05"`（安装所用锁定发行系列）。

| 盘                  | 分区                                                                                    |
| ------------------- | --------------------------------------------------------------------------------------- |
| `SJC7N44291170792S` | `1c277abd-e7ba-46f2-9778-2371a1d21be6`（600 MiB ESP、FAT32）；剩余为 `pcroota`（LUKS2） |
| `SDC7N458711107D3M` | `pcrootb`（LUKS2）                                                                      |

同一把 FIDO2 Key 分别登记两个 LUKS2 头，要求物理触摸，不存 PIN、恢复口令、密钥或头部备份。启动顺序 A → B → 导入池；各卷保留不依赖 Key 的恢复口令。安装用 `systemd-cryptenroll --fido2-device=auto --fido2-with-client-pin=no --fido2-with-user-presence=yes --fido2-with-user-verification=no` 分别登记。另行验证两卷的恢复口令，并分别离线备份 LUKS 头。

用两块 `/dev/mapper/pcroot{a,b}` 建两项单盘 vdev（**不写 `mirror`/`raidz`**），`ashift=12`、`compression=zstd`、`atime=off`，无冗余。`pcpool/root`、`pcpool/nix` 分别在 `/`、`/nix` 早装载，`pcpool/home` 保持原生 ZFS 挂载。安装完成后正常卸载和导出池，再从 EFI 启动；Live 的开放 root SSH 不属于安装配置。构建通过不等同于冷启动双触摸验收。

## Strata 本地推理

Pi 用 `/strata` 手动加载或切换 `unsloth/Qwen4` 和 `AtomicChat-Qwen4`，用 `/strata stop` 卸载。参见[部署、迁移与实测](./STRATA.md)和[本地生图](./QWEN-IMAGE.md)。

## `vpc` — RX 7800 XT 和 USB 控制器交接（仅 PC）

- `vpc start` / `vpc stop`：虚拟 VGA 模式，Linux 保留 AMD 显卡和推理；Windows 不启动 Sunshine。
- `vpc drop`：先阻止新推理和生图；有活跃作业（包括模型切换或下载）就拒绝，不取消任务。若模型已加载但空闲，通过路由正常卸载并确认 worker 已退出；再把 ZFS ARC 有效上限临时收至最多 3 GiB，等待实际回收且 `MemAvailable` 至少 57 GiB。之后退出图形会话，并在解绑 PCI 和启动 Windows 前复查余量，留至少 4 GiB 启动余量。日志区分模型卸载前、卸载后和 ARC 回收后的可用内存；不杀其他应用、不清全局缓存。若自动回收仍不够，保持 Linux 桌面和 GPU 原样，在终端列出用户常驻内存最大的几个进程（RSS 仅供参考），让用户先保存并退出不需要的程序。按 Enter 反复复查；按 Ctrl-C 或断开终端取消，恢复 ARC 原策略并撤销交接门闩。只有达到门槛才继续；若此前已卸载空闲模型，仍可按需手动加载，不会自动抢显存。临时 XML 给 Windows 53 GiB、7 核 14 线程（逐一固定，宿主和 QEMU 模拟线程保留第 0 个物理核的两个线程），并设置用于实体 HDMI 枚举的 Hyper-V vendor ID。来宾任务启用 AMD 后启动 Windows Sunshine；持久 VGA XML、系统盘和数据盘不变。
- `vpc get`：先让来宾停止 Sunshine、停用 AMD，再正常关机。确认来宾已退出才恢复交接前的 ARC 调优值及有效上限；检查真实 PCI 配置空间，分段解绑 VFIO、回绑原生驱动，恢复 Linux 空载模型服务和省电设置。公共 CLI 无 `--force`；不回退到不安全的裸关机，也不强制断电。
- `vpc status [--json]` 只读。短期 tailnet noVNC `:8443` 在 Windows 运行时可用，关机后撤销；模型路由 `:443` 独立保留。Windows Sunshine 与 Moonlight 使用来宾自己的尾网地址。

**使用 `vpc drop` / `vpc get` 前，必须先在 Windows 来宾内安装 `KekeVPC` 守护任务。** PC 上 `git pull`、`nixos-rebuild switch` 不会替你安装 Windows 组件。新装或重装 Windows 时，按[一次性安装说明](./WINDOWS-GPU-SHUTDOWN.md)确认 VirtIO 串口驱动和官方 `SunshineService`（LocalSystem、Manual、Stopped），再以管理员身份运行 [`windows-vpc-install.ps1`](./windows-vpc-install.ps1)。安装器使用同目录中的 [`windows-vpc-agent.ps1`](./windows-vpc-agent.ps1) 和 [`windows-gpu-prepare.ps1`](./windows-gpu-prepare.ps1)，注册随 Windows 开机运行的 SYSTEM 任务。没有守护任务或收不到它的确认时，**不要使用直通流程**；仅需虚拟 VGA 的 `vpc start` / `vpc stop` 不依赖该任务。

默认不启动来宾，Linux 原生持有 GPU。Linux Sunshine 使用 Niri 的 Wayland screencopy 抓 SAMZHE `HDMI-A-2`，不把 GC553PRO 当远程画面，也不依赖 `get` 之后强制重启 Sunshine。上机前应保留 LUKS 解锁和默认启动项回退条件；构建、热激活、重启后完整往返是不同的验收阶段。

`pc-win` 的 1 TB SATA 数据盘在私有持久 libvirt 定义中以 `/dev/disk/by-id/ata-…` 整盘挂载为 `sdc`，不随 GPU 交接添加或删除。宿主仍枚举它，但不要在宿主挂载、导入或清理签名；虚拟机定义备份保留在 PC 私有目录，不纳管盘内容或私有身份。板载 SATA 与网卡、NVMe 等共享 IOMMU 组，不直通整个控制器。

### USB 按控制器分区，不按外设筛选

- **Linux 启动、`vpc start` 和 `vpc stop`**：两块 xHCI 都归 Linux。没有 initrd 抢占、全局 `vfio-pci.ids` 或常驻 USB 转发服务；持久来宾定义中没有物理直通设备。
- **`vpc drop`**：只在临时 XML 中增加 `0000:0e:00.3`（AMD `1022:149c`，ASUS `1043:87c0`）。用来宾空闲的 PCIe 根端口 6，地址 `06:00.0`；虚拟 xHCI 和 GPU/音频 `07:00.0/.1` 的布局不变。libvirt `managed=yes` 自动接管整块控制器，Windows 可用该区所有已插入和后插入的外设，包括 YubiKey。没有设备名单、序列号绑定或额外确认。切换前请在当前系统先安全卸载使用中的 USB 存储。
- **`vpc get`**：Windows 正常关机后由 libvirt 自动归还控制器，检查原生 `xhci_hcd`、配置空间及两组根端口。GPU 仍走独立的分段回收；`drop --detach-only` 不碰 USB。USB 回收异常只报告，不强行复位、解绑或重试。

现场用 USB 2.0 设备测到 `0e:00.3` 下四条路径，其中 C 口 `3-3` 属于直通区。另一个 C 口 `1-8` 在 `02:00.0`，这块芯片组控制器与网卡、SATA 和 NVMe 同组，始终留给 Linux。总线号可变，以 `vpc status --json` 的 `hardware.usb` 和 PCI 地址为准。两个控制器在启动时均可用于 Linux；Windows 运行期间如需在 Linux 上触摸认证，请把 Key 插在保留区。设备归属不改变任何认证登记。

PCI 直通也包括 `0e:00.3` 的 SuperSpeed 通道，不能只交出 USB 2.0 或排除单个设备；USB 2.0 探针不能验证高速接线。控制器须独占 IOMMU 组、复位方式为 `pm`；同一上游下的其他 PCI 功能不交出，不复位共享上游桥。启动前验证 PCI 身份和空闲地址，来宾暂停时核验三个 PCI 功能、各自的管理模式和 QEMU 实际 VFIO 节点，不允许额外 USB 设备直通。

### 历史故障与备用诊断

2026-12-18 的虚拟 HDMI 测试出现 DMCUB 错误和 atomic commit 超时；随后的强制直通卡在 `amdgpu_pci_remove` 等 `drm_mode_rmfb` 工作完成。`driver` 链接消失不代表解绑已经返回。`vpc status` 的 `force_submission_unverified=true` 或来宾状态未知时，不重复提交、不强行回绑，也不删除回执。已移除 PC 的软件 EDID 注入；`vpc` 不再读取或写入显卡 EDID。Linux 远程桌面（Sunshine/Moonlight）使用 RX 7800 XT 上常驻的 SAMZHE HDMI 欺骗器 `HDMI-A-2`（1080p60），Niri 启动时优先聚焦该输出。`HDMI-A-1` 的 AVerMedia GC553PRO（1440p120）只作本地 USB 采集监看。Windows 的 tailnet noVNC 仍是独立的虚拟 VGA 控制台。

不要重放已淘汰的软件虚拟 HDMI 或强制解绑路径。遇到 DMCUB、runtime resume 或 CRTC timeout 异常就停并检查 `vpc status`，不进入解绑。

临时启用 `my.pc.gpuHandoff.bootTests.enable = true;` 可添加两个 **非默认**的 systemd-boot 选项；它们基于原配置，内核、固件、ZFS 和磁盘解锁策略不变。只选一项，不叠加：

| 启动项 | 唯一实验参数 | 核对与代价 |
|---|---|---|
| `pc-gpu-runpm-off` | `amdgpu.runpm=0` | `/sys/module/amdgpu/parameters/runpm` 应是 `0`。仅做短时对照：日志的 DMCUB 错误紧跟在 runtime resume 之后，但不证明因果。可能增加空闲功耗，不作为 24 小时运行的配置。 |
| `pc-gpu-no-fbdev` | `drm_client_lib.active=` | `/sys/module/drm_client_lib/parameters/active` 应为空。不创建内核 DRM fbdev 客户端，隔离本次 `rmfb` 路径，但不保证能避免 AMD 显示卡死；可能影响 Plymouth、VT 或开机解锁画面。只在有默认启动项和本地恢复手段时测。 |

常用启动项保留 AMD runtime PM 的 `auto`；先完成不开虚拟 HDMI 的基线，再决定是否临时使用 `pc-gpu-runpm-off` 对照。即使该对照不复现，也不把它直接作为常驻修复：优先使用常驻硬件欺骗器，或进一步查找只针对显示激活路径的驱动/固件修复。对照结束回默认项；检查 GPU 的 `power/runtime_status` 能否在真正空闲时进入 `suspended`，不把 `auto` 设置等同于已测到省电。

不使用 `nomodeset`、`amdgpu.dc=0`、强制卸载驱动或绕过 IOMMU 作为默认预防。若同一输入下仍复现，再比较已验证能构建匹配 ZFS 模块的内核/固件版本；一次只换一个变量，保留已知可启动的 generation。这里只准备候选，不会自动安装启动项或重启。
