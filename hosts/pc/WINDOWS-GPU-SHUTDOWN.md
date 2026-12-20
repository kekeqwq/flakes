# `pc-win`：直通启动时启用 GPU，归还前先停用再关机

在本机保持 Gen4 的一次实测中，Windows 内先停用 AMD 显示适配器后正常关机，VFIO 仍执行复位，但显卡分支保持可访问；Linux 随后恢复 GPU/音频并通过 HIP 读写。见 [TODO.md](./TODO.md)。这不是普通 ACPI 关机已经修复，也不是卸载驱动。PC 配置启用 `my.pc.gpuHandoff.windowsControl`。宿主候选热激活和 Windows agent 实装后已通过自动往返与 HIP；用户另外确认最终串流工作流正常。正式 generation 重启后的复验单独记录，不以热测试代替。

## 先验证 Windows 端

用设备管理器或管理员 Windows PowerShell 读取显示设备的准确实例 ID（只读）：

```powershell
Get-PnpDevice -PresentOnly -Class Display | Format-List FriendlyName,InstanceId,Status
```

记录 AMD `VEN_1002&DEV_747E` 与保留的 QEMU VGA `VEN_1234&DEV_1111` 的完整实例 ID。不要记录或匹配音频，不要用通配符。不经确认不上传脚本或在来宾修改设置。

[`windows-gpu-prepare.ps1`](./windows-gpu-prepare.ps1) 只接受这两个完整 ID。它只停用 AMD 显示设备，要求错误码 22、设备不再启动且无待重启标记，重新确认 VGA 正常；输出一个简短 JSON 结果。它不关机、不卸载驱动、不自动重新启用。若输出失败，要从 VGA 检查状态，不盲重试。

## 锁屏 Sunshine 与安装验收

- 使用官方 `SunshineService`，启动类型 **Manual**，默认状态 **Stopped**。VGA-only 不添加专用控制通道，也不启动 Sunshine。只有直通来宾收到 `start`、AMD 已确认启用且可用，agent 才启动服务。官方服务包装器由 LocalSystem 把 Sunshine 启动到活动控制台会话，不让 agent 在 Session 0 直接启动 `sunshine.exe`。不自动登录、不绕过锁屏。服务 Running 不等于锁屏画面可捕获。
- 捕获目标是**常插在 RX 7800 XT 上的 SAMZHE 实体 HDMI dummy**（Linux `HDMI-A-2`），不是虚拟显示驱动或虚拟 VGA。Windows 用 AMD 驱动枚举该接收端；不装 WDDM/IddCx 虚拟显示驱动，也不注入 EDID。Sunshine `adapter_name` 选 RX 7800 XT，`output_name` 使用该实体接收端在 Windows/Sunshine 枚举中的具体 ID；不能照搬 Linux 的接口名或误选 GC553PRO/QEMU VGA。不启用 `ensure_only_display`；保留 QEMU VGA 仅作临时控制台。`windowsHypervVendorTrial` 只影响临时直通 XML；此前实测它使 Windows 枚举出实体 GC553PRO 和 SAMZHE。Sunshine 的 SAMZHE ID 在该来宾中实测为 `{19cdd17e-d044-55c7-964e-b6f81238b5ff}`；如果重装驱动或换插口，按实际枚举核验。
- 安装包由管理员一次性用虚拟 VGA 进入 Windows，复制三份脚本到同一目录，审查脚本来源及启动账号。运行 [`windows-vpc-install.ps1`](./windows-vpc-install.ps1) 并传入两个实际实例 ID；会注册开机即运行的 LocalSystem 计划任务，把脚本/配置存入只对管理员和 SYSTEM 可写的位置。不会自动启动任务、操作显卡、修改 Sunshine 或关机。
- 只对尾网放行 Sunshine/Moonlight 所需端口，不开 UPnP、Funnel 或公网转发。Moonlight 配对单独授权，不在聊天传 PIN；确认无既有配对时可能需要一次初始配对，以后的启动才是免网页控制台。
- 真实验收：全新 Windows 开机，不碰 VGA、不登录，Moonlight 能看到并控制 Windows 登录界面（不是仅验证一个 TCP 端口或服务状态）；用户从 Moonlight 正常认证。测试 `get` 后 Sunshine 消失、端点保持可读、Linux 原生回绑及 HIP。

## `vpc drop`：等待 Windows 代理，而不是第一次端口打开

- 只有临时直通 XML 增加 `org.keke.vpc.control.1`。宿主验证私有 Unix socket、QEMU 对端和来宾身份，保留 VGA、QGA 和持久 XML。协议只接受固定版本的 `ready` / `start` / `prepare` / `shutdown` 及关联 ID；没有命令、路径、设备参数或 TCP 监听。
- `connected` 不等于 Windows 已就绪。[OVMF](https://github.com/tianocore/edk2/blob/edk2-stable202611/OvmfPkg/VirtioSerialDxe/VirtioSerialPort.c#L462-L474) 也会回应端口打开，退出引导服务时[重置队列](https://github.com/tianocore/edk2/blob/edk2-stable202611/OvmfPkg/VirtioSerialDxe/VirtioSerial.c#L421-L444)。宿主在同一连接上等待最多 105 秒，只有未收到任何回执字节、观察到来宾端口关闭再打开，才以新 ID 重新询问只读 `ready`。单纯等待过久不重发。EOF、残帧、拒绝、错 ID 或更换来宾/socket 都不能授权 `start`。
- 收到匹配的 `ready` 并复核通道后，只发一次 `start`。已有 [`KekeVPC`](./windows-vpc-agent.ps1) 对代码 22 的指定 AMD 设备执行启用，核实代码 0、已启动且无待重启，再启动 `SunshineService`。收到 `stream-started` 才算完成；这次宿主握手修复不需要重装 Windows 任务。

## `vpc get`：先拿到停用回执

- 退出直通请使用 `vpc get`，不要从 Windows 菜单直接关机或重启。即使 `drop` 超时后手动启用了 AMD，`get` 也直接走 `prepare`，不要求启动阶段的 `ready`（它要求 Sunshine 尚未运行）。代理先停 Sunshine，再停用指定 AMD 设备并核实代码 22、未启动、无需重启及 VGA 正常。
- `prepare` 完成后才回 `gpu-disabled`；`shutdown` 必须与同一个短时有效的准备请求匹配，并复核停用仍成立，然后发正常 Windows 关机（无强制结束应用）。不把“消息已接收”当作设备已停用或关机完成。
- `vpc get` 得到准备回执、发一次正常关机后，独立等待 libvirt 确认相同来宾已关机、QEMU 已释放设备；关闭临时网页入口，再通过真实 PCI 配置 ID、驱动和 GPU holder 检查后才回绑。运行中的直通来宾没有控制通道、没有匹配的停用回执，均不会收到关机请求。回执缺失、关机超时或 PCI 不可达时保留门闩，不退回裸 ACPI、不强制断电。ACPI 仅用于 VGA-only 的 `vpc stop`。
- `start`、`prepare`、`shutdown` 都不自动重发。遇错先读 `vpc status`，按报错阶段和 VGA 控制台核实状态。不能把 Windows 自行关机、重启或异常掉电当作经过 `get` 的停用流程。
