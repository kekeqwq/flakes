# Surface：LUKS2 → ZFS

- 目标：Surface Pro 11 Denali OLED（非 5G），`flakes#surface`，原生 AArch64。硬件、FullIO、触屏、OLED 和 HHKB 仍来自锁定的 `surface.nix`。不改已部署实例的 `system.stateVersion = "27.05"`。
- **这是重装布局，不是原地 `nixos-rebuild switch` 转换。** 已安装系统没有 `surfacepool` 时，不要用这份配置 switch 或尝试启动新布局。先保留离盘备份和独立救援入口。
- `7.4.0-rc4-Surface` 和匹配的 OpenZFS PR 构建用于当前验收。正式 7.4 和官方支持该内核的 OpenZFS 发布后，换 pin 并重跑启动与恢复验证，才作为长期日用基线。

## 跨屏返回内屏时闪烁（2026-12-17）

Gen 55（`48ac41c`）实测：Niri 26.04，内屏 2880×1920、120 Hz、2 倍缩放，右侧 DP-2 为 1920×1080、60 Hz、1 倍缩放，两屏均未启用 VRR。指针从 DP-2 移回内屏时机主仍看到闪烁。仅增加 `debug { disable-cursor-plane; }`，通过 Niri 重载当前深色配置，机主按相同方向复试反馈不再闪烁。两屏模式和布局未变。这是运行会话对照，不是睡醒时开盖红闪的修复，也不能区分合成器和驱动责任。

[主机设置](default.nix)通过 `my.desktop.niri.extraConfig` 给两套主题加入同一选项，光标改由合成器绘制，内屏单独使用时也适用。保留正常合盖逻辑、触控映射及直接扫描输出选项。切换主题后验证指针往返、触控、全屏视频和 Sunshine；另看移动指针时的流畅度和清醒功耗。升级 Niri、Smithay 或 DPU 驱动后，如需复验，仅去掉该设置并相应更新[主机检查](../../tests/surface.nix)，保持两屏模式不变。

## 单屏合盖熄屏与锁屏开盖红闪

Gen 55：单屏合盖约 31 秒，机主观察 OLED 仍亮，Niri 没有移除内屏。双屏合盖时 Niri 移除内屏，开盖重建：未锁屏不闪，已锁屏闪红。无需系统睡眠即可复现。这不是软件光标解决的跨屏闪烁。

Niri 26.04 在没有外屏时保留最后一个输出；`power-off-monitors` 又是全局动作。[两条盖子绑定](lid-display.nix)调用[当前用户的一次性助手](lid-display.py)，仅当缓存输出只有活动 eDP-1、两路外接 DRM 状态均断开、logind 确认合盖，才请求 DPMS 熄屏，不删输出或锁屏表面。双屏保持原行为，不关 Sunshine 的 `Virtual-1` 或外接输出。开盖只恢复本会话请求过的关屏，标记在 `$XDG_RUNTIME_DIR`，不触发睡眠、解锁、改亮度或更改唤醒策略。

两次检查之间若开盖或接入外屏，立即请求恢复。不是常驻监听：后续输入可重新点亮，关屏后才热插外屏可能需开盖或动触控板。若开盖未亮，先动触控板，必要时在该 Niri 会话使用 `niri msg action power-on-monitors`。验收时先保存工作，不按电源键，分别检查单屏锁屏合盖熄灭、开盖自动点亮且仍锁屏，以及双屏合盖时外屏可用。不要直接拔有挂载存储的坞。

`nix build --no-link --max-jobs 1 --cores 2 .#checks.aarch64-linux.surface-boundaries` 验证两套主题和[模拟边沿](../../tests/surface-lid.py)，不打开真实显示连接。当前会话热载不是切换系统代，重新登录或切换主题前须区分已安装版本和仓库版本。

12 月 17 日现场对照（Gen 55 深色会话热载 `c368c02` 的绑定）：单拔 HDMI 显示头后 DP-2 在约 3.27 秒后重新出现，合盖时 DP-2 仍输出。拔坞后锁屏合盖实测内屏 DPMS Off、四个 CRTC 均停用，Niri 仍保留 eDP-1。两轮单屏开合未见内屏移除或重建，随后 DPMS On，机主反馈未闪红。不是双屏红闪修复、持续熄屏保证或睡眠功耗测试。

## 无外接设备时的 Sunshine

现在由 [Linux 桌面的公共开关](../../NixOS/desktop/README.md#virtual-sunshine-output)创建 `Virtual-1`，不是 DP-2 回退或 HDMI 欺骗器。内屏及触控继续使用 `eDP-1`；虚拟输出正常时，合盖按 Niri 的双输出路径关内屏，Sunshine 继续指向虚拟输出。不改变 logind、挂起、密钥或 FullIO 策略。虚拟 CRTC 常驻是新的显示条件，不把它与旧 Gen 55 裸机待机数据混算。

锁定的 Surface Niri 26.04 同时启用已通过隔离对照的黑底补丁：只在已确认锁屏、有同一锁屏程序的另一张已绘制表面且内屏重建时，短暂以不透明黑色代替暗红；断线或超时仍警告。不会更改初次锁屏、认证或串流目标的颜色。须在新 Niri 会话中检查实机开盖，不凭测试结果宣称已消除闪光。

ESP 保留上限从 4 增到 5，使从 Gen 55 首次正常 `switch` 时仍可保留 52–55。部署前核对这些入口和 ESP 空间；不把额外一代当独立 ARM64 救援。模块构建、切换、新会话，以及实机连上 Moonlight，是不同的验收步骤。

## `deep` 驻留试验（CXSD/AOSD）

实测过的 ACWake + GMU 补丁栈并入正式 `7.4.0-rc4-Surface`，主机保留 ACWake 启动参数和 `power.fullioDeepWaitForWsaIdle`，不再选择带实验后缀的内核。GMU 正常绑定后 GCC/GPUCC 完成同步、闲置域自然关断，Linux 能在入睡前释放 CX；FullIO 再等 WSA/VA 自然挂起，同一次跟踪确认 CX 和四笔 LPASS 请求均释放。单独修 GMU 不会使 CXSD/AOSD 增长。正式命名的内核仍待原生构建和重启回归；昨夜数据来自相同补丁栈的实验内核。

首次同时释放后，USB PHY、随后是盖子 GPIO，曾分别导致毫秒级提前唤醒。一次性对照用标准 `power/wakeup` 临时退出两个 USB 控制器和 `gpio-keys` 的唤醒许可，保留独立 PMIC 电源键，不断 USB 电、不改永久策略。实睡 **372.982 秒**，电源键唤醒；CXSD **285.095 秒（76.44%）**、AOSD **279.550 秒（74.95%）**。醒后恢复三处权限、FullIO 和 Sunshine。后续用相同唤醒设置，2026-12-12 **00:35:59 → 08:27:09** 接电实睡 **7 小时 51 分 7 秒**，唯一一次挂起成功，按实体电源键（PMIC IRQ236）唤醒。醒后 CXSD 累计 **6:39:47**、AOSD 累计 **6:32:43**（19.2 MHz）；无同 boot 睡前快照，不计算单夜增量或百分比，不是电池续航或 VBUS 断电验收。

日用配置已收录同一策略：合盖在电池、外电和坞接时均不触发睡眠；短按电源键保持 suspend。每次 `systemd-suspend` 前的主机专用服务确认 PMIC 电源键唤醒已启用，再关闭两个 DWC3 与 `gpio-keys` 的唤醒许可。不会关闭 USB 供电，不改其它主机。正式配置由机主常规 rebuild 后生效；首次回归应核对该服务成功，建议普通重启后再确认不依赖旧的 `/run` 临时策略。

从 `~/Repos/flakes` 按普通流程重建；`surface` 输入锁钉在公开的硬件提交和 NAR 哈希。这里发布的是源码及结果说明，不是私有固件、UKI 或原始回执。

## 磁盘与密钥

| GPT 分区            | 用途                                                             |
| ------------------- | ---------------------------------------------------------------- |
| `surface-efi`       | 889 MiB FAT32 明文 ESP，挂载 `/boot`，存放正常生成的私有固件 UKI |
| `surface-cryptroot` | LUKS2 AES-XTS → `/dev/mapper/cryptroot` → `surfacepool`          |

没有 LVM、swap 或磁盘休眠。保留 Plymouth、FIDO2 一次触摸（无 PIN）与独立恢复口令；PAM key 不代替磁盘登记。没有 Key 时保留 10 秒设备枚举窗口，之后可输恢复口令；ZFS 导入在 mapper 出现前不开始，也不会因这段等待而提前耗尽导入重试。LUKS initrd 仍保留 NixOS 用于安装 device-mapper 规则的工具。Key 优先插已实测可预插解锁的下口 `a600000.usb`。

**错过开机触摸（待实机验收）。** 10 秒是找设备，不是等手指。Gen 15 的 cryptsetup 服务和 mapper 本已无限等待。systemd 262.2 的 `libfido2-util.c` 可把 Key 的 `FIDO_ERR_ACTION_TIMEOUT` 返回为 `-ENOSTR`；`cryptsetup.c` 的普通重试循环只在 `-EAGAIN` 时进入下一种凭据。没有那次强制关机前的 initrd 日志，不能断言就是这条路径。Surface 的 `cryptroot-attach.sh` 保留正常解锁；若原生命令报错退出，在**同一个启动任务**内再调用一次不探测 token 的原生 LUKS 解锁。此时请在 Plymouth 输入独立恢复口令（不是登录密码），不限等待时间，输错可重输；不必再摸 Key，也不改变磁盘槽。若是坏盘/坏头仍会报错，不重启循环。这只处理凭据选择，不负责键盘枚举。

**磁吸键盘的开机口令输入（12 月 5 日）。** 机主复测定位到键盘无法输入，不需要长等才复现。Gen 18 的 initrd 有 `surface_hid`，但缺 `surface_aggregator_registry` 和 `surface_aggregator_hub`；两者正是开机后磁吸键盘的实际父驱动。新版硬件输入补齐这两项，并检查最终 initrd 内的模块和 udev 所用的别名索引。未改变解锁时间、Plymouth、FIDO2 触摸或恢复口令槽。机主已在正常重启后确认磁吸键盘可用于磁盘口令输入；通过 SSH 核对实测启动为 Gen 19，并重新检查了该代 initrd。这个结果仅验收开机键盘，不证明修复了 FIDO2 触摸超时或提前唤醒；不用为键盘重复长测。

| ZFS dataset        | 属性                                                        | 由谁挂载         |
| ------------------ | ----------------------------------------------------------- | ---------------- |
| `surfacepool`      | `mountpoint=none,canmount=off,compression=zstd-9,atime=off` | 不挂载           |
| `surfacepool/root` | `mountpoint=/,canmount=noauto`                              | initrd           |
| `surfacepool/nix`  | `mountpoint=/nix,canmount=noauto`                           | initrd           |
| `surfacepool/home` | `mountpoint=/home,canmount=on`                              | ZFS 原生批量挂载 |

Dataset 使用原生路径，不使用 `mountpoint=legacy`。只有 `/` 和 `/nix` 在 NixOS 声明为 early mount，使用 `zfsutil`；`/home` 没有 fstab 条目。压缩继承自池的根 dataset，不是挂载选项；`zstd-9` 只作用于新写入。池内各 dataset 共享空间。以后按需建立私密 dataset，指定 `encryption=on,keyformat=passphrase,keylocation=prompt,canmount=noauto`；不开机加载密钥，不预留固定容量。外层解锁不打开私密 dataset。

导入范围只限 `/dev/mapper/cryptroot` 上的 `surfacepool`，固定 host ID `594eff80`；不开启强制导入，不依赖持久缓存，不自动加载 dataset 密钥。

## 测试安装准备

**先准备能执行 OpenZFS 的 AArch64 安装/救援环境。** 当前 `regkeys` Live USB 可以建 ESP、登记 Key 并打开 LUKS，但没有 ZFS 模块，不能单凭这张介质完成新布局安装。不要为了试启把仍可用的目标系统清除。测试介质和原盘如有重复 GPT 分区名，必须先隔离，不能靠同名链接决定目标。

仅在已确认可清空的目标盘上用 `fdisk` 的 `g`、`w` 写空 GPT，再在 Live 本地控制台运行 `kekedepoly --regkeys /dev/<目标盘>`。设独立恢复口令并触摸指定 Key。确认 ESP 和打开的 mapper 确属该目标盘，且安装环境已加载兼容的 ZFS，才可为**空白 mapper**建池。例如在目标 mapper 是 `cryptroot` 且 `/mnt` 为未挂载的空目录时：

```sh
zpool create -R /mnt -o cachefile=none -o ashift=12 \
  -o compatibility=openzfs-2.3-linux \
  -O mountpoint=none -O canmount=off -O compression=zstd-9 -O atime=off \
  surfacepool /dev/mapper/cryptroot
zfs create -u -o mountpoint=/ -o canmount=noauto surfacepool/root
zfs mount surfacepool/root
zfs create -u -o mountpoint=/nix -o canmount=noauto surfacepool/nix
zfs mount surfacepool/nix
zfs create -o mountpoint=/home -o canmount=on surfacepool/home
zpool set bootfs=surfacepool/root surfacepool
```

核对 `/mnt`、`/mnt/nix`、`/mnt/home` 的实际来源，再把已确认的 ESP 挂到 `/mnt/boot`。从 Live 的 `/iso/surface-install/firmware/` 按清单校验并部署到 `/mnt/var/lib/surface-firmware`。使用两个仓库已提交的版本以及 `flakes` 的锁，走 `nixos-install --root /mnt --flake /mnt/etc/nixos#surface`，原生 AArch64 构建用 `--max-jobs 1 --cores 4`。私有固件、UKI 和恢复材料始终留在本地，不进 Git/Nix store。完成后卸载 ESP 及池上的非 ZFS 挂载并正常 `zpool export surfacepool`，然后关闭 mapper；不要强制导入来掩盖未导出或选盘错误。

## 冷启动放行

分别验证触摸启动、延迟触摸、拔掉 Key 后恢复口令启动；核对 mapper 后才导入、`/` 和 `/nix` 实际在 ZFS、`/home` 由 ZFS 挂载、压缩继承且私密 dataset 仍锁定。再测普通 switch 后重启、可用代回退，以及独立救援介质解锁后只读导入和读回文件。不要先启用更高版本的池特性。构建与 U 盘上的 ZFS 冒烟测试不等于新布局的空白盘首启。

仍按原配置验收触控、HHKB、OLED、SSH/sudo、Niri/Sunshine、FullIO 0 dB / GainStep 30 与独立 MicArray。`deep` 仍是唯一挂起模式，短按电源键仍请求休眠，未接电且未扩展时合盖也请求休眠；插电或连接扩展显示器时暂不自动合盖休眠，以免恢复异常后反复入睡。空闲只锁屏；有活动音频流时 FullIO 拒绝本次挂起，不绕过保护。

## 已知风险与取证

存储栈是**未合并上游的实验性 OpenZFS**（PR #19507，`2.4.99-1`，内核每次启动都会打印
EXPERIMENTAL 警告），这是当前基线的已知风险。2026-11-30 gen6 首启出现过一次早期
stage 2 卡死：FIDO 解锁后 Plymouth 转圈持续较久，日志停在 `zfs-mount` 与 journald
转持久化同一秒，随后整机复位回固件徽标；该 boot 记录 `ff5fa090…` 无 panic/oops、
无正常关机，initrd（解锁、导入、挂载、激活）全部健康。同代其后两次启动正常，
属非确定性故障；证据指向 zfs-mount/日志转储并发窗口的 I/O 层停摆，但尚未抓到具体
死锁点，ZFS 之下的 LUKS/NVMe 与 udev 冷插拔期探测顺序也未排除。

为此 journald 设为 `Storage=persistent`（去掉与 zfs-mount 竞争的转储爆发），并启用
`kernel.hung_task_timeout_secs=120` 留下卡死线程告警。若再次复现，先取
`journalctl --list-boots` 与该 boot 的完整日志，再对照 hung_task 输出；不要先改
ZFS/挂载语义。根治依赖 Linux 7.4 正式版与官方支持的 OpenZFS 版本，在此之前接受
偶发启动风险并保留救援介质与上一代回退。
