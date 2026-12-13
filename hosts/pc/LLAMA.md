# PC 上的 Pi 模型服务

只在 `.#pc` 部署。`llama.nix` 用锁定的 llama.cpp Vulkan 构建，启动单 GPU router；服务只监听 `127.0.0.1:9931`，保留默认 Web UI。不改共享 Pi 配置，不安装模型到其他主机。

| Pi 中的模型 | 文件 | batch / ubatch |
|---|---|---|
| `qwen4-titan`（主力） | Unsloth `UD-Q4_K_M` | 2048 / 512 |
| `qwen4-atomic` | AtomicChat v6 `AD-IQ3_S`（不加载 Repair LoRA） | 2048 / 512 |

两个日用 preset 共用 TITAN CAND4 参数，但上下文扩大到 219,000 tokens：固定 b13016 Vulkan、单并发、Flash Attention、Q4_0 K/V、22 层 CPU MoE、8/8 CPU 线程、MTP d3/p-min -1、backend sampling、CPU sparse-table override、关闭 RAM prompt cache。各自保留配套 BF16 视觉投影（在 CPU），纯文本对照不加载投影。DASLab 权重保留但不再注册。GGUF 保持 NVMe mmap 懒加载，不启用 swap 或磁盘 slot 快照。

`System/Common/pi.nix` 对两个模型预留 32,768 tokens（以配置窗口计算，越过约 186K 触发自动压缩），以保留最近约 12K 为目标。过长的旧会话应先压缩；处理大文件时分段读取，避免单个工具响应吃完预留空间。重启不删除客户端会话。

两个模型各启用厂商对应的 BF16 `mmproj`（约 903 MB），视觉投影先在 CPU 运行，避免挤占 GPU 缓存。支持图片输入、文字输出，不是生图。两套权重加视觉组件约 89.4 GB；已有主权重时可用 `pc-llama-fetch-models --vision-only` 只下载视觉组件。以 `keke` 运行下载命令；脚本固定 Hugging Face revision 和 SHA-256，可续传，校验后才将文件移到最终位置。模型在 `~/.local/share/pc-llama/models`，不进 Git 或 Nix store。若完成下载前已激活系统，下载结束后执行 `sudo systemctl start pc-llama`。下载未齐时服务不会启动。校验失败应先检查具体 `.part` 文件，不删除已通过校验的分片。

在 Pi 输入 `/llama stop` 可卸载该路由器上已加载、休眠或正在加载的模型，释放其显存；路由器保持在线，不删除权重或 Pi 会话。它影响共用该路由器的其他客户端，不取消下载或独立的生图任务。PC 关闭了自动加载；恢复时用 `/llama` 手动加载。

重启后 `pc-llama.service` 等 `/home` 数据集挂载，并在权重齐全时自动启动 router；不开机预加载权重。`pc-llama-serve.service` 在 Tailscale 就绪后确认或恢复 `https://pc.tail5e192.ts.net` 的 tailnet-only 入口。Serve 本身也将配置保存在 tailscaled 状态中。恢复只处理空配置，不覆盖其他规则，也不启用 Funnel。新 tailnet 若尚未启用 HTTPS，需按 Tailscale 提示先授权。客户端需有尾网对 PC 的 TCP 443 访问权限。

MBA 的 Home Manager 会配置 Pi 内置 llama.cpp provider 的 URL `https://pc.tail5e192.ts.net`（不带 `/v1`）；不写 API 密钥，不覆盖任何其他凭据。激活后从 MBA 开 Pi，直接用 `/llama` 加载模型、用 `/model` 选择，不必登录 PC。限制同时驻留一个模型，切换时会重新加载权重。若 PC 仍在 LUKS 开机解锁界面，先按现有磁盘解锁流程解锁，模型服务不能先于系统和 ZFS 启动。用 `/props?model=<id>` 核对实际 `n_ctx`，并重新打开 Pi 的 `/llama` 刷新已有模型的上下文信息。验收应分别记录加载容量和长提示的首字时间、检索正确性、显存与系统内存峰值。

## TITAN LAYER 参数试验（不改日用配置）

参考 [TITAN LAYER 的复现记录](https://github.com/elouardighi/titan-layer/blob/main/REPRODUCE.md)。待 PC 日用任务完成后，在 Pi 手动 `/llama stop`，然后在 PC 运行：

```fish
python3 hosts/pc/llama-titan-bench.py qwen4-atomic
```

也可以换 `qwen4-daslab`。默认逐个测三个 384K 配置：日用基线、只改 Q4_0 K/V + `ubatch=1024`、只加 `draft-mtp`（最多提议 3 token）。输出实际输入 token 数、首字、生成速度、双位置检索命中数及整卡显存峰值。要先快速验证能否启动，可加 `--rows 100`；完整试验的长提示可能需要较长时间。测试只使用合成资料、本地 loopback 和现有权重，不改变日用服务、不加载日用模型，若日用模型被加载则中止试验。与生图互斥。当前不手工清页缓存，因此加载时间不是冷盘对照；若要判断某项优化的独立收益，应以不同候选顺序复测，并单独验收真实 Pi 工具调用和 `/compact`。

### TITAN README 对标门槛

参考固定提交 [`5073882`](https://github.com/elouardighi/titan-layer/blob/5073882a83b30f594a6d0349a0fec899af792b84/REPRODUCE.md)。不要把下面两个分别测得的目标当作同一档可以同时达到的速度：

| TITAN 档位 | 验收目标 |
|---|---|
| 102,400 context，热态默认 | 约 8K 检索未命中缓存 prefill ≥294.3 tok/s，检索生成 ≥60.4 tok/s；检索、JSON、prose 的生成均值 ≥61.9 tok/s |
| 256,000 context，热态大 microbatch | 长上下文检索 prefill ≥418 tok/s，生成约 31 tok/s，3/3 检索正确 |

各用例至少重复 3 次取中位数，报告实际输入长度、缓存命中数、显存（不能把整卡占用直接和 TITAN 的进程占用比）及检索正确率。当前对照脚本的两位置合成清单只筛选候选，不等同于上游的三位置检索及 JSON/prose 组合。可用 `--profiles titan-384k` 测保留 384K 的组合档：Q4 K/V、ubatch 512、MTP d3、backend sampling 与 8/8 CPU 线程。通过短提示速度目标，不代表该组合已通过 384K 长会话、Pi `/compact` 或读图回归。

### 同参数复现 CAND4

`llama-titan-reference.py` 单独运行 TITAN `verify34` 的 102,400 context / CAND4：b13016 Linux Vulkan（`fac2b1567`）、Unsloth `UD-Q4_K_M` 两个 GGUF（revision `3260a77d6f04ad2a5b227b1915b6a1d148140fad`）、22 层 CPU 专家、Q4/Q4、2048/512、8/8 CPU 线程、MTP d3/p-min -1、backend sampling、CPU sparse-table override、RAM prompt cache 关闭。按原测试读取 CPU 专家文件区间预热，用固定提交的文档生成器及相同采样参数跑 3 轮，每轮两次 retrieval、JSON 和 prose。进程显存取 Linux DRM `fdinfo` 的 resident VRAM，另报整卡峰值。Linux/RADV 和 5700X3D 并非原 Windows 参考机，结果不是同硬件复现。

测试产物放在 PC `~/.local/share/pc-llama/titan-reference-5073882/`：下载后必须分别通过发布二进制和两片模型的 SHA-256；脚本也核对读取的上游 Python 源文件。只运行独立 loopback worker，不修改日用配置。这套复现只针对 102,400 context 的默认基准，不用于声称达成不同参数的 256,000 context 或 384K 目标。

PC 实测（102,400 context，三轮 18 项，8,010-token retrieval2）：prefill 中位数 **380.91 tok/s**（TITAN 294.3），检索生成 **52.16 tok/s**（60.4），混合生成均值 **49.96 tok/s**（61.86）。检索三轮均命中 3/3；检索 MTP 接受 43/58（74.1%）；进程/整卡显存峰值分别为 13.68/13.92 GiB。Prefill 超过参考，生成未达标。PC 原始输出：`reference-results.log`。

用相同复现流程加 `--model atomic`，仅替换为 AtomicChat GGUF（不加 LoRA），比较同一文档与生成参数下的性能。运行前确认日用模型已卸载。

## 64K 历史性能对照

在 PC 上用临时 loopback 实例比较旧 384K 与新 64K，保留读图配置及 Atomic Repair LoRA。相同 6,582-token 合成提示、96-token 输出；首字时间不含加载权重、Pi 工具或 thinking，缓存命中测试只变更结尾。显存为 64K 实例就绪时整卡占用，不代表 Sunshine 正在推流或长序列时的峰值。

| 模型 | 未命中首字 384K → 64K | 命中首字 384K → 64K | 冷请求生成 384K → 64K | 64K 就绪显存 |
|---|---:|---:|---:|---:|
| DASLab | 13.90 → 3.68 s | 1.07 → 0.15 s | 33.0 → 59.6 tok/s | 14.48 GiB |
| AtomicChat | 19.37 → 8.27 s | 0.23 → 0.19 s | 31.8 → 38.4 tok/s | 14.06 GiB |

## 1M 历史验收

两个模型逐个加载后，`/props` 均返回 `n_ctx=1048576`，并各自通过短请求。MBA 上 Pi 的 `/llama` 和状态行也确认 DASLab 为 1.0M。DASLab 驻留时整卡用量约 13.1 GiB。用 33,214-token 的合成清单测试跨段检索，模型正确返回靠近开头和结尾的两个验证码；未命中提示缓存，prefill 约 204 tok/s，完整请求约 163 秒。该测试未填满 1M，不代表容量上限处的速度或质量。

## 16K 基线验收

已从 MBA 经 tailnet HTTPS 验证 router、依次加载 DASLab → AtomicChat → DASLab（每次仅一个模型驻留），并在 Mac 的 Pi 完成 llama.cpp 登录、列出两个模型和选中 DASLab。另用隔离的 OpenAI 兼容 Pi 测试配置验证了 DASLab 的读文件、修改和 Bash 校验工具调用。

16K 配置下，DASLab 加载时系统报告约 14.0 GiB 已用显存（含桌面）；短提示、约 130 token 的生成约 58 tok/s。AtomicChat 的相同短任务约 35 tok/s。两者都不含模型首次加载时间，也不是长上下文或并发吞吐保证。这组结果是调整到 1M 之前的基线，不能外推给新配置。
