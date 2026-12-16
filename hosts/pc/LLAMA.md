# PC 上的 Pi 模型服务

只在 `.#pc` 部署。配置选择 **Niko1221/Strata v0.2.32，HIP 0.1.81**（RX 7800 XT / `gfx1101`）。只驻留一个模型，219,000 tokens、4-bit KV、原生 MTP、CPU BF16 视觉编码。`qwen4-titan`（Unsloth `UD-Q4_K_M`）是主力；`qwen4-atomic`（AtomicChat `AD-IQ3_S`，无 LoRA）只作手动备用；不注册 DASLab。

`pc-llama.service` 是兼容单元名，实际只运行 Strata。Pi 仍用原模型名、原有 `/llama` 切换及 `/llama stop` 卸载，不用重新登录。路由只监听 `127.0.0.1:9931`，子进程只监听 `127.0.0.1:9933`；Tailscale Serve 保留 `https://pc.tail5e192.ts.net`，不启用 Funnel。不在开机或收到聊天时自动加载。兼容路由提供 API，不暴露子进程的 Web UI 或运行时下载接口。卸载不会删除权重、Pi 会话或改动生图模型；活动推理不允许卸载。

原 GGUF 仍在 `~/.local/share/pc-llama/models`，使用 `pc-llama-fetch-models` 下载校验。新部署以 `keke` 运行 `pc-strata-prepare titan` 和 `pc-strata-prepare --mtp titan`；Atomic 同样运行这两条命令，把 `titan` 换成 `atomic`。版本化的本地 pack、trunk 及草稿层在 `~/.local/share/pc-strata/engine-0.1.79/`。已有旧包只补 `--mtp`，已有草稿目录时不重复生成。不要把模型、pack 或会话状态提交到 Git / Nix store。启动路由不要求 Atomic 存在；只在手动加载时检查所需文件。切换也不改 Pi 的 32,768-token 压缩预留。可用 `/props?model=qwen4-titan` 核对配置窗口。

PC 对照：同一份 216,380-token TITAN 检索，llama.cpp Vulkan 850.6 秒、RustingStrata Vulkan 559.6 秒、Strata HIP 106.3 秒首字，三者均答对。Strata HIP 近满窗整卡峰值约 15.28 GiB；这不代表与 Sunshine 推流并行也有同样余量。原始输出保留在 PC `~/.local/state/pc-engine-bench/`。

## PC 和 MBA 同步切换

两端的 Pi 共用同一个尾网路由。任一端用 `/llama` 加载，已有模型时选 **Unload all and load**。以路由唯一的 `loaded` 模型为准，两端已选 PC 本地模型的交互会话空闲时每 5 秒检查一次，发新消息前也检查。首次没有可用模型的 PC 会从路由刷新目录，不必复制 MBA 的登录文件。Pi 的 `/model` 只列出已加载的本地模型；`/llama` 也能看到未加载的备用模型。

同步不发送聊天内容，不主动加载、卸载或中断推理。等两端当前任务完成再手动切换。`/llama stop` 后状态栏提示已停止；在另一端重新加载后即可继续。之前选的是 PC 的会话恢复时不会因为本地缓存缺失而改用云端。云端会话不会被拉到本地；要加入同步，先在 `/model` 选中当前 PC 模型。其他 llama.cpp 地址、显式限定范围外的模型和 `PI_OFFLINE` 下不自动跟随。两端安装新 Pi 后，已打开的旧进程需在任务结束后退出并用 `pi -c` 恢复；`/reload` 不能更新内置代码。

## 219K 完整配置对照（2026-12-16）

两个版本共用 `engine-0.1.79` 目录的原始 trunk、pack、tokenizer 与 PLE，不覆盖任何已生成的文件。`pcStrataBaseline` 是原始 HIP 0.1.79 路由，`pcStrataTuned` 用 [Strata v0.2.32](https://github.com/Niko1221/Strata/releases/tag/v0.2.32) 的 HIP 0.1.81，两个引擎都保留 Atomic 专属重复推理恢复。构建 JSON 不会重启路由；`llama.nix` 的 `routerConfig` 选择实际部署的配置。升级前先构建下方 `pcStrataPrepare` 并补齐两套草稿层，再在日用空闲时卸载、正式切换和重新加载。回退只需将 `routerConfig = tunedProfile;` 改为 `routerConfig = baseline;` 再按同一流程切换，不删权重或草稿文件。

- 已核对 [Unsloth](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad) 和 [AtomicChat](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/tree/4facfd43a2c7e86ceca5197a7a20f86cee0939b5) 的文件清单。当前四个分片及两个 BF16 投影文件的 SHA-256 均与 `llama-models.sh` 和上游一致。Atomic 的新提交未改变这组文件。没有更换量化、混用两个仓库的 PLE 或叠加 LoRA。
- 第一个分片里的 `blk.40` 在创建 trunk 时被剥离。用 [上游工具](https://github.com/Niko1221/Strata/blob/v0.2.32/terminal/tools/qwen4_mtp_rt.py) 从**各自的原始首片**额外提取为 `titan-mtp`（Q5_K）和 `atomic-mtp`（Q8_0），不二次量化草稿专家。第二片是词表而非另一半可任意分配的计算层，仍用 NVMe mmap。不要用 `.strata` 的草稿文件替换 GGUF 的运行时目录。
- 调优档用 `--spec 3 --spec-min-p 0.5`、预填充分块上限 16384、上游 Qwen4 专家排序表，保持静态 219000 / Q4 KV、显存预留 768 MiB 和 CPU 视觉编码。两模型都设 `STRATA_PREFILL_CPU_SHARE=0`，关闭短提示的 CPU 混合预填充，不改变采样参数。**不用 `--kv-grow`**：本机 gfx1101 上 TITAN 的 HIP 虚拟地址预留失败，Atomic 从长请求切到短请求时也发生了非法内存访问。
- 在内存中暂存最多四段不少于 8192 token 的会话，合计上限 6144 MiB，暂存时要求额外留出 6144 MiB 可用内存。切换思考模式可能改变提示开头；两槽在 105K 分支、另一段 13K 会话和短读图交替时驱逐了原文。增加槽位不增加字节上限。短读图请求不占暂存位，`--conversation-spill-mib 0` 禁止溢写磁盘。不是并发服务、不会跨卸载保存，也不保证每次都命中。
- 这次不更换主权重。Unsloth `UD-IQ4_XS` 的首片比 `UD-Q4_K_M` 小约 3.15 GB，但需要重新验证质量。Atomic 的 `AD-IQ4_XS` 两片比 `AD-IQ3_S` 合计大约 4.34 GB，且第二片的散列也不同。上游的 v6 + Repair 对比用的是 llama.cpp 和两张 A100，不是这台机器的 HIP 无 LoRA 路径。没有对这些备选量化做完整跑分。

复测（在 PC 仓库根目录用 Bash；先确认日用空闲，再 `/llama stop`，不要同时生图、构建或启动第二个模型）：

```bash
set -euo pipefail
umask 077
build() { nix build --no-link --print-out-paths ".#nixosConfigurations.pc.config.system.build.$1"; }
old=$(build pcStrataBaseline)
new=$(build pcStrataTuned)
prep=$(build pcStrataPrepare)
for key in titan atomic; do
  if [[ ! -d "$HOME/.local/share/pc-strata/engine-0.1.79/$key-mtp" ]]; then
    "$prep/bin/pc-strata-prepare" --mtp "$key"
  fi
done
py=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["python"])' "$old")
out=$(mktemp -d "$HOME/.local/state/strata-pair.XXXXXXXX")
"$py" hosts/pc/strata-ab.py "$old" "$new" "$out/results" --compare-config --long --reverse >"$out/events"
```

`--reverse` 先跑调优 TITAN，再跑基线 TITAN，Atomic 反序。去掉它可反向复测。输出是本地合成数据的 JSONL；`quality.checks` 包含独立功能检查，开启暂存时 `--long` 还要求读图后复用至少 210K token，任一组失败时最终退出非零。`quality.fixed` 只统计达到指定长度的样本，按模型比较请看 `matched` 行：任一侧提前结束就两侧都剔除。首个流式 token 归入首字延迟，其余 token 总数除以生成总秒数；`total` 包含首字时间。定长生成允许 `length`，不能把它当作已完成任务。`cold-*` 指没有复用提示，不代表冷盘；`follow-*`、`long-follow-*` 和 `resume-after-image` 要同时看 `usage.prompt_tokens_details.cached_tokens`。只开 loopback，不会加载或卸载日用模型。

### 实测：原始 0.1.79 → 四槽 0.1.81

Ryzen 7 5700X3D / RX 7800 XT；两次测试使用同一套合成输入，未清系统页缓存。冷提示首字不含加载模型，26.5K 取三次中位数，长提示每轮一次。读图是短请求插入长会话，不是 215K 文本和图片同请求。

| 指标                                  |                   TITAN |                  Atomic |
| ------------------------------------- | ----------------------: | ----------------------: |
| 匹配定长生成（tok/s）                 | 59.20 → 84.47（+42.7%） | 53.41 → 89.04（+66.7%） |
| 同组耗时，含首字（秒）                |         144.68 → 114.11 |         192.02 → 123.13 |
| 26.5K 冷提示首字（秒）                |           11.95 → 11.49 |           19.84 → 13.39 |
| 214,597-token 检索首字（秒）          |          103.74 → 95.96 |         152.97 → 109.12 |
| 读图后约 216K 续问首字（秒）          |           104.02 → 0.75 |           149.41 → 0.35 |
| 105K 分支跨会话、读图后恢复首字（秒） |            47.67 → 0.53 |            69.66 → 0.44 |
| 整卡显存峰值（GiB）                   |         15.377 → 15.405 |         15.363 → 15.390 |

每档生成含代码、中文、思考、冷提示和长短续写。TITAN 有一次自然 `stop` 在 333/384 token，两侧都剔除这题后为 17 对、每侧 6144 个输出 token；Atomic 为 18 对、6528 个。所有匹配样本生成均加速，但 AMD 驱动迁移停顿计入耗时，Atomic 基线受影响尤其大，不能将单轮增幅当成保证。另一次两槽版交错重载（旧、新、新、旧）用三种 320-token 采样任务，每侧六次，TITAN 57.62 → 75.33，Atomic 63.23 → 89.77 tok/s。并非每项延迟都降：TITAN 单图首字 0.76 → 1.39 秒，这一轮加载 19 → 26 秒。

最终 `accept` 两模型各 20 项通过，包括工具往返、算术、三位置检索、视觉及分支隔离。读图后分别复用 215,539 / 215,929 token；切换思考、处理另一段 12,790-token 输入和图片后都复用了 105,479 token。额外分支压力测试在 PC 的 `verify.py`，不属于仓库脚本的标准 `--long` 项。没有测试与 Sunshine 推流同时满载。

### 哪些改动有效

主要收益来自使用原生草稿层、预填充分块和 RAM 暂存，不能归功于版本号。在 105,484-token 的六个分支任务上，给两个引擎相同的 MTP、分块、专家排名和两槽配置，0.1.79 → 0.1.81 的生成速度分别是 TITAN 75.23 → 73.62、Atomic 80.38 → 80.14 tok/s。单次差异小，不能证明新版更快；原始无 MTP 基线是 53.89 / 59.22 tok/s。Atomic 再关掉混合预填充测得 84.33 tok/s。切换思考开关会改变模板前缀，首次切换仍可能完整重读，不能把所有后续请求都当成缓存命中。

真实 Pi 1.10.0 在临时 HOME 下只启用本地 provider 和 `read`，读合成文件，核对工具返回值、最终答案、实际模型与 `stop`。早期 Atomic 调优档有一次读到正确内容后仍反复调用工具，人工终止了该测试。随后两批共 200 次限次探针覆盖多种配置，第三次读取即中断测试。关闭混合预填充后，Atomic 44/44 成功（两次多读一次），TITAN 26/28 成功（两次 `off` 只说要读）；相应基线 44/44、7/12。任务样本少、部分使用同一目录，不代表通用成功率。两模型用 `low` 的这些调优样本都通过，建议工具任务保留思考。测试上限不是生产拦截策略，跨轮重复工具调用也不属于单次输出的 `⇒` 保护范围。

在最终四槽配置上另用真实 Pi 1.10.0（`low`）和临时 HOME 续接同一段 12K 会话。仅将读图扩展的目标地址换成隔离的 loopback 路由，核对请求元数据：两模型均只调用一次 `read`，正确返回各自图片的颜色及上一轮的随机项目编号，最终 `stop`。视觉副请求只有一条消息，无旧项目编号、旧日志、工具或认证头；续写请求只带文字观察，TITAN / Atomic 分别复用 12,610 / 12,603 token。记录位于 `frontend/`，不是正式尾网部署验收。

原始数据在 PC `~/.local/state/strata-tune-1216/`：`pilot`、`scan`、`ranks`、`gate` 为筛选，`paired` 为第一轮长对照，`pireal`、`reads`、`near` 为隔离 Pi 测试，`work` 为 105K 分支试验。`work` 的 `hot-*` 检查按每个分支都能复用 99K 设计，切换思考时该假设不成立；基线 TITAN 还缺一次工具调用。早期 `paired` 外层脚本收尾报错，已单独核对四组 136 条记录、所有功能项和模型恢复状态，不能把外层退出码当作成功。

## 早期无 MTP 的引擎对照与 Atomic 恢复

`nix build .#pc-strata-candidate --no-link --print-out-paths` 在 PC 构建上游 0.2.32 的 AMD Qwen4 引擎 0.1.81，不会激活。`strata-ab.py` 用当前路由 JSON 和现有 pack 串行比较候选和基线，不读 Pi 会话。先在空闲时 `/llama stop`，也不要同时跑生图。用路由 JSON 中的 `python` 启动脚本（包含 Pillow）：`strata-ab.py ROUTER_JSON CANDIDATE_STORE_PATH NEW_OUTPUT_DIR --long`。脚本只开 loopback，若发现日用模型启动会终止。`--recovery-only` 只测 Atomic 的恢复配置；要覆盖单 token 恢复，传入启用了 `recoverRepeatedTokens` 的包。

首次只换引擎时保留了 0.1.79：同权重、219K / Q4 KV、无 MTP 下，四组都读对色块、检索到 178K 输入内的票号，整卡峰值约 15.35–15.37 GiB；TITAN 在 0.1.81 的同一工具用例未发出 `check_build` 调用，0.1.79 正常往返。

| 模型   | 约 26.5K 冷提示首字（两次均值） |     178K 检索首字 | 工具往返（0.1.79 → 0.1.81） |
| ------ | ------------------------------: | ----------------: | --------------------------- |
| TITAN  |                 11.57 → 12.45 s |   82.53 → 83.72 s | 通过 → 未调用               |
| Atomic |                 17.95 → 20.31 s | 124.59 → 127.93 s | 通过 → 通过                 |

Atomic 新版首轮有两次 6–8 秒 AMD 驱动迁移显存停顿且与系统构建重叠；不能把那两次生成变慢归因于引擎本身。随后启用上游恢复配置的新版短测平均 60.71 tok/s、读图与工具正常。原始结果位于 PC `~/.local/state/strata-ab-032/`；这些是筛选数据，不是多轮统计或长会话稳定性保证。

Atomic 单独启用 `reasoning_loop_recovery = "recover"`，并将单 token 连续重复也纳入上游已有的一次性推理恢复。保留已经流式返回的前缀与原请求输出预算；图片、最终答复、取消请求、以及恢复后再次撞到停止条件时不强行恢复，也不把真实 `length` 改写为 `stop`。两模型 ID、权重与 219K 配置不变。包构建时运行上游及新增的重复推理单测。

## Pi 长会话读图

使用 `https://pc.tail5e192.ts.net` 的有视觉能力的模型时，`System/Common/pi-pc-vision.ts` 先用当前模型单独处理图片和本轮问题，再把文字观察交回原会话。附图、`read` 返回的图片，以及本机临时目录和 Rex 上传目录中的受支持剪贴板路径都适用。附图和每批工具结果各最多三张；旧批次不占新批次配额。再次追问旧图片时请重新附图。不会改写 session 文件中的原图，也不切换模型或转发到其他服务。尾网或视觉请求失败时明确标记失败。只有带图的轮次会发额外请求；该请求可能替换 Strata 的热前缀缓存，接下来的长会话请求可能重新 prefill。

## 历史：llama.cpp 的 TITAN LAYER 参数试验

参考 [TITAN LAYER 的复现记录](https://github.com/elouardighi/titan-layer/blob/main/REPRODUCE.md)。待 PC 日用任务完成后，在 Pi 手动 `/llama stop`，然后在 PC 运行：

```fish
python3 hosts/pc/llama-titan-bench.py qwen4-atomic
```

也可以换 `qwen4-daslab`。默认逐个测三个 384K 配置：日用基线、只改 Q4_0 K/V + `ubatch=1024`、只加 `draft-mtp`（最多提议 3 token）。输出实际输入 token 数、首字、生成速度、双位置检索命中数及整卡显存峰值。要先快速验证能否启动，可加 `--rows 100`；完整试验的长提示可能需要较长时间。测试只使用合成资料、本地 loopback 和现有权重，不改变日用服务、不加载日用模型，若日用模型被加载则中止试验。与生图互斥。当前不手工清页缓存，因此加载时间不是冷盘对照；若要判断某项优化的独立收益，应以不同候选顺序复测，并单独验收真实 Pi 工具调用和 `/compact`。

### TITAN README 对标门槛

参考固定提交 [`5073882`](https://github.com/elouardighi/titan-layer/blob/5073882a83b30f594a6d0349a0fec899af792b84/REPRODUCE.md)。不要把下面两个分别测得的目标当作同一档可以同时达到的速度：

| TITAN 档位                         | 验收目标                                                                                                  |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------- |
| 102,400 context，热态默认          | 约 8K 检索未命中缓存 prefill ≥294.3 tok/s，检索生成 ≥60.4 tok/s；检索、JSON、prose 的生成均值 ≥61.9 tok/s |
| 256,000 context，热态大 microbatch | 长上下文检索 prefill ≥418 tok/s，生成约 31 tok/s，3/3 检索正确                                            |

各用例至少重复 3 次取中位数，报告实际输入长度、缓存命中数、显存（不能把整卡占用直接和 TITAN 的进程占用比）及检索正确率。当前对照脚本的两位置合成清单只筛选候选，不等同于上游的三位置检索及 JSON/prose 组合。可用 `--profiles titan-384k` 测保留 384K 的组合档：Q4 K/V、ubatch 512、MTP d3、backend sampling 与 8/8 CPU 线程。通过短提示速度目标，不代表该组合已通过 384K 长会话、Pi `/compact` 或读图回归。

### 同参数复现 CAND4

`llama-titan-reference.py` 单独运行 TITAN `verify34` 的 102,400 context / CAND4：b13016 Linux Vulkan（`fac2b1567`）、Unsloth `UD-Q4_K_M` 两个 GGUF（revision `3260a77d6f04ad2a5b227b1915b6a1d148140fad`）、22 层 CPU 专家、Q4/Q4、2048/512、8/8 CPU 线程、MTP d3/p-min -1、backend sampling、CPU sparse-table override、RAM prompt cache 关闭。按原测试读取 CPU 专家文件区间预热，用固定提交的文档生成器及相同采样参数跑 3 轮，每轮两次 retrieval、JSON 和 prose。进程显存取 Linux DRM `fdinfo` 的 resident VRAM，另报整卡峰值。Linux/RADV 和 5700X3D 并非原 Windows 参考机，结果不是同硬件复现。

测试产物放在 PC `~/.local/share/pc-llama/titan-reference-5073882/`：下载后必须分别通过发布二进制和两片模型的 SHA-256；脚本也核对读取的上游 Python 源文件。只运行独立 loopback worker，不修改日用配置。这套复现只针对 102,400 context 的默认基准，不用于声称达成不同参数的 256,000 context 或 384K 目标。

PC 实测（102,400 context，三轮 18 项，8,010-token retrieval2）：prefill 中位数 **380.91 tok/s**（TITAN 294.3），检索生成 **52.16 tok/s**（60.4），混合生成均值 **49.96 tok/s**（61.86）。检索三轮均命中 3/3；检索 MTP 接受 43/58（74.1%）；进程/整卡显存峰值分别为 13.68/13.92 GiB。Prefill 超过参考，生成未达标。PC 原始输出：`reference-results.log`。

用相同复现流程加 `--model atomic`，仅替换为 AtomicChat GGUF（不加 LoRA），比较同一文档与生成参数下的性能。运行前确认日用模型已卸载。

## 64K 历史性能对照

在 PC 上用临时 loopback 实例比较旧 384K 与新 64K，保留读图配置及 Atomic Repair LoRA。相同 6,582-token 合成提示、96-token 输出；首字时间不含加载权重、Pi 工具或 thinking，缓存命中测试只变更结尾。显存为 64K 实例就绪时整卡占用，不代表 Sunshine 正在推流或长序列时的峰值。

| 模型       | 未命中首字 384K → 64K | 命中首字 384K → 64K | 冷请求生成 384K → 64K | 64K 就绪显存 |
| ---------- | --------------------: | ------------------: | --------------------: | -----------: |
| DASLab     |        13.90 → 3.68 s |       1.07 → 0.15 s |     33.0 → 59.6 tok/s |    14.48 GiB |
| AtomicChat |        19.37 → 8.27 s |       0.23 → 0.19 s |     31.8 → 38.4 tok/s |    14.06 GiB |

## 1M 历史验收

两个模型逐个加载后，`/props` 均返回 `n_ctx=1048576`，并各自通过短请求。MBA 上 Pi 的 `/llama` 和状态行也确认 DASLab 为 1.0M。DASLab 驻留时整卡用量约 13.1 GiB。用 33,214-token 的合成清单测试跨段检索，模型正确返回靠近开头和结尾的两个验证码；未命中提示缓存，prefill 约 204 tok/s，完整请求约 163 秒。该测试未填满 1M，不代表容量上限处的速度或质量。

## 16K 基线验收

已从 MBA 经 tailnet HTTPS 验证 router、依次加载 DASLab → AtomicChat → DASLab（每次仅一个模型驻留），并在 Mac 的 Pi 完成 llama.cpp 登录、列出两个模型和选中 DASLab。另用隔离的 OpenAI 兼容 Pi 测试配置验证了 DASLab 的读文件、修改和 Bash 校验工具调用。

16K 配置下，DASLab 加载时系统报告约 14.0 GiB 已用显存（含桌面）；短提示、约 130 token 的生成约 58 tok/s。AtomicChat 的相同短任务约 35 tok/s。两者都不含模型首次加载时间，也不是长上下文或并发吞吐保证。这组结果是调整到 1M 之前的基线，不能外推给新配置。
