# PC：Pi 本地生图

在使用本仓库 `System/Common/` 的机器上，通过 flake 激活部署 Pi 扩展，无需手动安装。用 `/llm` 加载并选中 PC 的任一[受管聊天模型](../../System/Common/pi-pc-models.json)后，Pi 注册 `pc-image/qwen-image-2.1` 为 image 模型；切换到其他聊天模型时撤销注册。当前会话有 Pi 内置 Codemode 时，通过原生 `models.generateImages` 生图，并把 PNG 附在会话中；没启用时，扩展不会提示模型去调用它。读图不需要 Codemode，生图失败不自动改用云端。

仓库不管理 `defaultTools`、`codemode.mode` 或 MCP 的 `autoEnableCodemode`。Pi 继续按原生默认值、用户设置和启动参数决定工具：已配置的 MCP 可以按 Pi 默认策略启用 Codemode，也可以用 `pi --tools +codemode` 为单次会话显式启用。旧版本曾把 `autoEnableCodemode: false` 和 `codemode.mode: "on"` 写进可变用户配置；如果这两项并非你的自主选择，请分别从 `~/.pi/agent/mcp.json` 和 `~/.pi/agent/settings.json` 删除对应字段，再重开 Pi。新版不自动覆盖难以区分来源的现有用户设置。

PC 本机直接调用 `/etc/pc-qwen-image/execute`；MBA、Surface、Deck 等通过普通 tailnet SSH 调用同一后端，使用 flake 固定的 PC 公共主机密钥和各机现有的 SSH 身份，不新增端口或分发私钥。共享层保留已配置的地址，仅为首次使用的 Pi 写入 PC 默认 URL；已有其他 endpoint 的机器可在需要时用 `/login strata` 选 `https://pc.tail5e192.ts.net`。收到请求后验证输入、权重及聊天槽状态，串行执行「卸载当前聊天模型 → 启动 Vulkan 生图 → 退出生图子进程 → 恢复原聊天模型 → 返回 PNG」。失败和取消也尝试恢复；若恢复失败，Pi 报错并提示用 `/llm` 手动恢复。没有聊天模型时不主动加载。活动 Pi 会话不删除，但卸载会清掉 PC 的 prompt/KV 缓存，后续文本回复可能要重算。`.generate.lock` 串行化生图请求，并覆盖恢复过程；`.chat-block.lock` 从检查聊天槽前持有到生图进程退出，这期间路由拒绝新的聊天加载。若释放后其他客户端抢先加载了不同的模型，恢复时不会将它挤掉。

Unsloth Qwen4 和 HauhauCS Muse Aggressive 共用原来的 Qwen-Image 2.1，不是由聊天模型或 Astra 生成图片。后端使用 `stable-diffusion.cpp` Vulkan、ChatR Labs 合并版 Q5_K_M、Qwen3-VL-8B Q4_K_M 编码器及 Qwen-Image 2.1 VAE；改图可带一张 PNG/JPEG 参考图。默认 1K、35 步、CFG 5、ER-SDE/simple。PC 不在开机时加载权重。`qwen-image-models.sh` 固定了模型 revision 和 SHA-256，支持续传。模型约 12.1 GB，保存在 PC 的 `~/.local/share/pc-qwen-image/models`，不进 Git/Nix store。ChatR 合并版遵循上游 Qwen Research 许可。

2026-12-20 在 PC 隔离路由上用 Pi 1.10.0 的 `generateImages` 接口实测：分别从 AtomicChat Muse、已移出目录的 AtomicChat Nano 出发，使用同一条纸船提示词各生成一张 1024×1024 PNG。含卸载、生成和恢复用时约 232 秒、240 秒。两次都观察到生图时无聊天进程、加载被锁定；恢复后原模型以新进程继续回答，最后用 `/llm stop` 卸载。测试只替换了本机执行入口和路由地址，不代表已验收远程 SSH 或模型自主编写的 Codemode 脚本。

同日用已移出目录的 Unsloth Nano 临时权重副本和当时的四模型候选配置复测：Pi 发起同一条纸船请求，卸载、生成和恢复共约 225 秒。生图时无聊天进程、加载返回 409，PNG 经解码为 1024×1024；恢复后新进程回答 `43+12=55`，最后正常卸载。

## Unsloth Qwen4 生图后恢复（2026-12-21）

MBA 调用实际构建的 Pi 生图扩展，经固定主机密钥的尾网 SSH 发送同一条纸船请求。PC 使用隔离的执行入口、作业目录和路由端口，生图模型及参数不变。三次测试均使用 ZFS 自动 ARC 上限，未清空系统缓存。

| 测试                                                       | 生图后恢复                                                                                      | MBA 收图和原会话续聊                          |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------- | --------------------------------------------- |
| 原配置                                                     | Linux 可用内存降至 3.59 GiB，触发原测试的 3.8 GiB 保护线                                        | 未收到 PNG，未完成续聊                        |
| 仅改专家读取和驻留，固定 16384 分块                        | 生图期间 ARC 从 26.11 增到 35.87 GiB；恢复时可用内存降至 6.23 GiB，触发加严后的 6.25 GiB 保护线 | 未收到 PNG，未完成续聊                        |
| [按可用内存选档](./STRATA.md#qwen4-加载时的内存2026-12-21) | 恢复前可用 23.27 GiB，选 4096 分块；新进程从 `loading` 到 `loaded` 约 26.27 秒                  | 240.25 秒收到 PNG，原 Pi 测试会话连续答对两次 |

前两次是测试程序主动中止，没有观察到 OOM；保护线不是生产路由的拒绝条件。最后一次的验收同时检查：

- 生图时原聊天进程已退出，实际加载请求返回 409，未观察到生图和聊天 worker 同时运行。
- MBA 收到 1024×1024 PNG（1,341,805 字节），通过解码、CRC 校验，PC 与 MBA 的 SHA-256 一致。240.25 秒包含卸载、生成、恢复和传输，不是纯生图耗时。
- PC 恢复的进程 PID 不同，`/health` 确认为原来的 `unsloth/Qwen4-35B-A3B`、`strata-hip`。同一个 Pi 会话从历史中找回生图前的 `BIRCH-406728`，再答对 `43+12=55`，均正常结束，最后 `/llm stop`。这是会话历史续接，不是跨进程保留 KV 缓存。

最后一次初次加载和恢复均选省内存档。ARC 已热（约 35.9 GiB），全程 `MemAvailable` 最低 8.09 GiB，恢复并续聊阶段最低 8.15 GiB；测试 cgroup 无 `high`、`max` 或 OOM 事件。各轮缓存冷热和 cgroup 不同，不能把差值全部归因于选档。这是隔离实机验收，不代表已激活日用服务、已测试模型自主生成的 Codemode 脚本，或保证任意内存压力下都能恢复。
