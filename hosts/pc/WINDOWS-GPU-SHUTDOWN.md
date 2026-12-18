# `pc-win`：先停用 GPU，再正常关机（待接入）

在本机保持 Gen4 的一次实测中，Windows 内先停用 AMD 显示适配器后正常关机，VFIO 仍执行复位，但显卡分支保持可访问；Linux 随后恢复 GPU/音频并通过 HIP 读写。见 [TODO.md](./TODO.md)。这不是普通 ACPI 关机已经修复，也不是卸载驱动。PC 配置启用 `my.pc.gpuHandoff.windowsControl`。宿主候选热激活和 Windows agent 实装后已通过自动往返与 HIP；用户另外确认最终串流工作流正常。正式 generation 重启后的复验单独记录，不以热测试代替。

## 先验证 Windows 端

用设备管理器或管理员 Windows PowerShell 读取显示设备的准确实例 ID（只读）：

```powershell
Get-PnpDevice -PresentOnly -Class Display | Format-List FriendlyName,InstanceId,Status
```

记录 AMD `VEN_1002&DEV_747E` 与保留的 QEMU VGA `VEN_1234&DEV_1111` 的完整实例 ID。不要记录或匹配音频，不要用通配符。不经确认不上传脚本或在来宾修改设置。

[`windows-gpu-prepare.ps1`](./windows-gpu-prepare.ps1) 只接受这两个完整 ID。它只停用 AMD 显示设备，要求错误码 22、设备不再启动且无待重启标记，重新确认 VGA 正常；输出一个简短 JSON 结果。它不关机、不卸载驱动、不自动重新启用。若输出失败，要从 VGA 检查状态，不盲重试。该脚本尚待真实 Windows 测试；现有一次成功来自手动操作。

## 锁屏 Sunshine 与安装验收

- 使用官方 `SunshineService`，启动类型 **Manual**，默认状态 **Stopped**。VGA-only 不添加专用控制通道，也不启动 Sunshine。只有直通来宾收到 `start`、AMD 已确认启用且可用，agent 才启动服务。官方服务包装器由 LocalSystem 把 Sunshine 启动到活动控制台会话，不让 agent 在 Session 0 直接启动 `sunshine.exe`。不自动登录、不绕过锁屏。服务 Running 不等于锁屏画面可捕获。
- 捕获目标是**常插在 RX 7800 XT 上的 SAMZHE 实体 HDMI dummy**（Linux `HDMI-A-2`），不是虚拟显示驱动或虚拟 VGA。Windows 用 AMD 驱动枚举该接收端；不装 WDDM/IddCx 虚拟显示驱动，也不注入 EDID。Sunshine `adapter_name` 选 RX 7800 XT，`output_name` 使用该实体接收端在 Windows/Sunshine 枚举中的具体 ID；不能照搬 Linux 的接口名或误选 GC553PRO/QEMU VGA。不启用 `ensure_only_display`；保留 QEMU VGA 仅作临时控制台。`windowsHypervVendorTrial` 只影响临时直通 XML；此前实测它使 Windows 枚举出实体 GC553PRO 和 SAMZHE。Sunshine 的 SAMZHE ID 在该来宾中实测为 `{19cdd17e-d044-55c7-964e-b6f81238b5ff}`；如果重装驱动或换插口，按实际枚举核验。
- 安装包由管理员一次性用虚拟 VGA 进入 Windows，复制三份脚本到同一目录，审查脚本来源及启动账号。运行 [`windows-vpc-install.ps1`](./windows-vpc-install.ps1) 并传入两个实际实例 ID；会注册开机即运行的 LocalSystem 计划任务，把脚本/配置存入只对管理员和 SYSTEM 可写的位置。不会自动启动任务、操作显卡、修改 Sunshine 或关机。
- 只对尾网放行 Sunshine/Moonlight 所需端口，不开 UPnP、Funnel 或公网转发。Moonlight 配对单独授权，不在聊天传 PIN；确认无既有配对时可能需要一次初始配对，以后的启动才是免网页控制台。
- 真实验收：全新 Windows 开机，不碰 VGA、不登录，Moonlight 能看到并控制 Windows 登录界面（不是仅验证一个 TCP 端口或服务状态）；用户从 Moonlight 正常认证。测试 `get` 后 Sunshine 消失、端点保持可读、Linux 原生回绑及 HIP。

## 守护进程及 `vpc get` 接入约束

- 直通启动的临时 XML 才增加一条专用 virtio-serial 通道（例如 `org.keke.vpc.shutdown.1`），宿主为私有 Unix socket。保留现有 VGA、QGA 通道、来宾身份和持久 XML；不打开客机或宿主 TCP 端口。确认 Windows `vioserial` 驱动和该独立端口可用。
- Windows 服务只接受版本固定的 `prepare` / `shutdown` 请求和关联 ID；不接受设备 ID、命令、脚本路径或任意参数。管理员在本地配置完整设备实例 ID，服务/脚本和配置不可由普通来宾用户写入。相同请求回放不得重复关机；不提供任意执行接口，不依赖 QGA `guest-exec`。
- `prepare` 完成后才回 `gpu-disabled`；`shutdown` 必须与同一个短时有效的准备请求匹配，并复核停用仍成立，然后发正常 Windows 关机（无强制结束应用）。不把“消息已接收”当作设备已停用或关机完成。
- `vpc get` 得到准备回执、发一次正常关机后，独立等待 libvirt 确认相同来宾已关机、QEMU 已释放设备；关闭临时网页入口，再通过真实 PCI 配置 ID、驱动和 GPU holder 检查后才回绑。回执缺失、关机超时或 PCI 不可达均保留门闩，不退回裸 ACPI、不发第二次关机、不强制断电。`--force` 同样不跳过这些检查。
- 再次启动直通时，设备可能仍禁用；[`windows-vpc-agent.ps1`](./windows-vpc-agent.ps1) 仅在专用 VirtIO 通道收到 `start` 后启用、确认 PnP 已启动，再启动 SunshineService；不在 VGA-only 启动时企图启用，不自动改变 Windows 更新策略。

验收顺序：Windows 手动再次启用并确认有实际 GPU 工作；手动运行 helper 并从 VGA 确认结果，再正常关机及 HIP 测试；然后测试专用通道的成功、EOF、超时、重复请求，最后才跑连续往返与 `--force` 对照。
