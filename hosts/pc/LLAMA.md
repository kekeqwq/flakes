# PC 上的 Pi 模型服务

只在 `.#pc` 部署。`llama.nix` 用锁定的 llama.cpp Vulkan 构建，启动单 GPU router；服务只监听 `127.0.0.1:9931`，保留默认 Web UI。不改共享 Pi 配置，不安装模型到其他主机。

| Pi 中的模型 | 文件 | 起始设置 |
|---|---|---|
| `qwen4-daslab`（主力） | DASLab GSQ-RCO `IQ3_XXS` + BF16 n-gram 表 | Vulkan 全计算层、16K、单并发、batch 1024 / ubatch 256 |
| `qwen4-atomic` | AtomicChat v6 `AD-IQ3_S` + Repair LoRA | Vulkan 与 CPU 混合，先将 16 层的专家权重留在 CPU；16K、单并发、batch 512 / ubatch 128 |

两套权重约 88 GB。以 `keke` 运行 `pc-llama-fetch-models`；脚本固定 Hugging Face revision 和 SHA-256，可续传，校验后才将分片移到最终位置。模型在 `~/.local/share/pc-llama/models`，不进 Git 或 Nix store。若完成下载前已激活系统，下载结束后执行 `sudo systemctl start pc-llama`。下载未齐时服务不会启动。校验失败应先检查具体 `.part` 文件，不删除已通过校验的分片。

重启后 `pc-llama.service` 等 `/home` 数据集挂载，并在权重齐全时自动启动 router；不开机预加载权重。`pc-llama-serve.service` 在 Tailscale 就绪后确认或恢复 `https://pc.tail5e192.ts.net` 的 tailnet-only 入口。Serve 本身也将配置保存在 tailscaled 状态中。恢复只处理空配置，不覆盖其他规则，也不启用 Funnel。新 tailnet 若尚未启用 HTTPS，需按 Tailscale 提示先授权。客户端需有尾网对 PC 的 TCP 443 访问权限。

MBA 的 Home Manager 会配置 Pi 内置 llama.cpp provider 的 URL `https://pc.tail5e192.ts.net`（不带 `/v1`）；不写 API 密钥，不覆盖任何其他凭据。激活后从 MBA 开 Pi，直接用 `/llama` 加载模型、用 `/model` 选择，不必登录 PC。限制同时驻留一个模型，切换时会重新加载权重。若 PC 仍在 LUKS 开机解锁界面，先按现有磁盘解锁流程解锁，模型服务不能先于系统和 ZFS 启动。先测 DASLab 的 GPU 卸载日志、显存峰值、首字延迟和真实的 Pi 工具调用；稳定后再对比 32K、较大 microbatch 或 MTP。
## 首次验收

已从 MBA 经 tailnet HTTPS 验证 router、依次加载 DASLab → AtomicChat → DASLab（每次仅一个模型驻留），并在 Mac 的 Pi 完成 llama.cpp 登录、列出两个模型和选中 DASLab。另用隔离的 OpenAI 兼容 Pi 测试配置验证了 DASLab 的读文件、修改和 Bash 校验工具调用。

16K 配置下，DASLab 加载时系统报告约 14.0 GiB 已用显存（含桌面）；短提示、约 130 token 的生成约 58 tok/s。AtomicChat 的相同短任务约 35 tok/s。两者都不含模型首次加载时间，也不是长上下文或并发吞吐保证。暂未测试 32K 和 MTP。
