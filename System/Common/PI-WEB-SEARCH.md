# Pi 网络搜索

- `/llm` 中的两款 [PC 模型](./pi-pc-models.json)（Unsloth Qwen4、HauhauCS Muse Aggressive）都注册 `web_search`，由 `openai-codex/gpt-6.3-astra` 单独执行搜索，不切换聊天模型、不发送会话历史。使用 Pi 为 Astra 解析的登录；未配置或请求失败则报错，不切换服务。
- 支持原生搜索的模型保留原来的 `web_search` 路由、登录和 `web-search.json` 配置。其他模型不提供搜索工具。
- `web_search` 独立构造请求，不经过 Pi 的聊天序列化器。按实际搜索模型选择可用档位后，Codex Astra 与聊天使用同样的协议映射：`persistent` → `disabled`，`ultra` → `xhigh`。不要把界面档位名直接发给服务端，否则会返回 HTTP 400。搜索不启动独立复核。
- 工具可用时，通过 Pi 原生工具提示让模型在需要查证公开来源或获取最新信息时主动使用 `web_search`，不要求用户点名；搜索失败应报告，不用 shell 换搜索引擎。提示随工具可见性生效，不强制启用 Codemode、`tool_search` 或用户排除的工具。
- 不部署 `pi-web-access`，不读取 Chrome Cookie，不自动回退到 Gemini Web 或 DuckDuckGo。只有显式选择支持原生 Gemini 搜索的模型时，才使用其原有的提供方。

仅 `web_search` 向搜索服务发出的请求把等待响应头及读取响应体的空闲超时设为 **15 分钟**，不是整次搜索的总时限。沿用 Pi 当前代理和连接池，不更改聊天、`url_context` 或全局 `httpIdleTimeoutMs`。上游或代理仍可能更早断开。

遇到临时网络错误、Codex 流缺少结束事件或 HTTP 408/500/502/503/504 时，用同一模型和查询最多再试 **3 次**（共 4 次请求，可能重复计费）。依次等待 1、2、4 秒；服务要求更久时遵守 `Retry-After`，超过 60 秒则直接报错。重试提示包含原因和次数，丢弃未完成的回答及引用。按 Esc 可中止请求或等待；取消、登录失败、限流（429）和明确返回的生成未完成不自动重试。

查询文字和可选 URL 会发送给实际执行搜索的服务。查询由模型生成，不等于用户亲自输入的搜索词。隔离测试中，已移出目录的 AtomicChat Nano 曾在本地检索题里主动把题目的编号写进搜索参数（测试未执行搜索）。不希望调用这个工具时，用 `pi --exclude-tools web_search` 启动。已在 Pi 1.10.0 新会话验证；仅用 `--tools -web_search` 时扩展工具仍然可用。禁用这一工具不代表其他工具也断网。

历史记录（2026-12-21）：在 Muse Unbound 迁移前，用 AtomicChat Muse IQ3_S、llama.cpp b13514、原生 `low` 发起中文和英文查证，MBA 审核公开参数后用真实 Pi 扩展搜索，再把完整结果交还原调用。两题各发起一次 `web_search`，均引用返回的官方链接、正确回答并停止：

- [Python `Path.read_text` 的 `newline` 参数](https://docs.python.org/3/library/pathlib.html)：3.13，Astra 侧 10.25 秒。
- [SQLite `RETURNING`](https://www.sqlite.org/lang_returning.html)：3.35.0，2021-03-12，Astra 侧 18.25 秒。首次搜索成功后，测试脚本等待两题共用的期限已过，第二题未能读回结果。修正测试期限后单独重跑了整个 SQLite 问答。

两道明确要求只读题面的题也都答对且未搜索。本次是隔离的 8K、CPU 纯文本推理，不是 219K Vulkan 部署验收，以上秒数也不含本地推理。此前临时尝试 Vulkan `--load-mode dio` 时加载报 GPUVM fault，未发出查询，未采用该加载模式。人工审核只是测试步骤。

历史记录（2026-12-20）：当时四个 ID 均选择 Astra，陌生来源不匹配。已移出目录的 Unsloth Nano 用原生 `low` 分别就中文和英文请求发出一次结构化 `web_search`。人工核对公开查询后，MBA 用 Pi 扩展将**原参数**交给 Astra 的原生搜索，再将完整工具结果交回 PC 的原调用。Nano 正确区分了 [Python 3.13 新增 `Path.read_text` 的 `newline` 参数](https://docs.python.org/3/library/pathlib.html#pathlib.Path.read_text)与 `write_text` 的较早变更，并答对 [SQLite 3.35.0 于 2021-03-12 支持 `RETURNING`](https://www.sqlite.org/lang_returning.html)。两次均正常结束，未再次搜索。Python 链接补了结果中没有的段落锚点，已在官方页面核实。两道只需读题面且明确禁止搜索的题也未调用工具。人工核对是测试步骤，日用插件不会自动替用户审批查询。
