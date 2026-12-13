# PC：Pi 本地生图

在使用本仓库 `System/Common/` 的机器上，通过 flake 激活部署 Pi 扩展，无需手动安装；已运行的 Pi 会话执行 `/reload`。选择 PC 的 DASLab / AtomicChat 后直接说「帮我画一张……」。Pi 仅在选中该 PC 上的 DASLab / AtomicChat 时注册 `pc-image/qwen-image-2.1` 为 image 模型，供 `codemode` 发现和调用；切回 Sol 或其他聊天模型时撤销注册，不改变其生图路径。它不在聊天模型 `/model` 列表里，不加 slash 命令，也不安装用户 CLI。正常工具调用会把 PNG 附在当前会话，默认不另存文件。本地 Qwen 不自动将失败的本地请求转给云端生图模型。Pi 需启用 `codemode`。

PC 本机直接调用 `/etc/pc-qwen-image/execute`；MBA、Surface、Deck 等通过普通 tailnet SSH 调用同一后端，使用 flake 固定的 PC 公共主机密钥和各机现有的 SSH 身份，不新增端口或分发私钥。共享层只为尚未配置 llama.cpp 的 Pi 写入 PC 默认 URL；已有其他 endpoint 的机器可在需要时用 `/login llama.cpp` 选 `https://pc.tail5e192.ts.net`。收到请求后验证输入、权重及聊天槽状态，串行执行「卸载当前聊天模型 → 启动 Vulkan 生图 → 退出生图子进程 → 恢复原聊天模型 → 返回 PNG」。失败和取消也尝试恢复；若恢复失败，Pi 报错并提示用 `/llama` 手动恢复。没有聊天模型时不主动加载。活动 Pi 会话不删除，但卸载会清掉 PC 的 prompt/KV 缓存，后续文本回复可能要重算。日用避免在另一个客户端同时请求聊天或操作 `/llama`；内部锁只串行化生图，不能拦截直接操作 llama.cpp 的客户端。

生图使用 `stable-diffusion.cpp` Vulkan、ChatR Labs Q5_K_M、Qwen3-VL-8B Q4_K_M 编码器及 Qwen-Image 2.1 VAE；改图可带一张 PNG/JPEG 参考图。默认 1K、35 步、CFG 5、ER-SDE/simple。PC 不在开机时加载权重。`qwen-image-models.sh` 固定了模型 revision 和 SHA-256，支持续传。模型约 12.1 GB，保存在 PC 的 `~/.local/share/pc-qwen-image/models`，不进 Git/Nix store。ChatR 合并版遵循上游 Qwen Research 许可。
