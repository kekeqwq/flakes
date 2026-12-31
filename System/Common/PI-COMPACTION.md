# Pi 上下文压缩

`pi-compaction.patch` 调整 Pi 原生自动压缩和 `/compact`，不改提供方、登录、普通对话或历史 JSONL。由扩展接管的压缩仍由扩展决定。切换模型时使用 Pi 的可读交接摘要，不把 PC 对话另送到 Codex。

- **触发点和保留量是两件事。** `reserveTokens` 仍决定何时触发；`keepRecentTokens` 的缺省值从 20,000 降到 12,288，已有显式设置和模型覆盖仍按 Pi 原有优先级生效。它是近期原文的估算目标，不是续答总输入的硬上限；还要算系统提示、工具定义、摘要和消息边界。PC 原有预算见 [STRATA.md](../../hosts/pc/STRATA.md)。
- **只重写交接状态。** 正文目标 3,000 字符，优先保留用户约束、未完成请求、已验证结果、关键标识和下一步。不再要求保留历次全部进展。Pi 单独总结长轮次的前半段时目标 1,200 字符；若只有旧摘要和这一段，则合并重写一次，不反复追加。摘要输入中每次工具调用的参数预览限制为 2,000 字符，原始参数和近期原文不变。
- **清单留在本机。** 读写路径继续保存在压缩条目 `details.readFiles`、`details.modifiedFiles`，不再整体附到摘要。恢复旧会话时仅在清单后缀与原生元数据完全一致时从模型上下文中移除；正文要到下次成功压缩才会重写。没有元数据、清单不匹配或扩展自定义的摘要保持原样。
- **失败不覆盖。** 空白、截断、工具调用或未正常结束的摘要不写入；合并正文超过 12,000 个 Unicode 码点也拒绝保存。不会为了达标直接切断正文或新增整段重试。可在空闲时用 `/compact 只保留当前任务、不可违反的约束、验证结论和下一步，控制在 1500 字以内。` 指定重点。不要手工删除旧会话。

`nix build --no-link .#checks.aarch64-darwin.pi-strata-compaction` 使用隔离的合成历史及模拟响应，检查恢复、清单、拆分轮次、手动/自动流程和错误路径；不验证实际模型的总结质量。

参考 [Codex 的压缩路径选择](https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/tasks/compact.rs#L34-L64)、[远端保留策略](https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact_remote_v2.rs#L598-L630)和[本地交接提示](https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/prompts/templates/compact/prompt.md)。本实现借鉴分离摘要与近期消息的做法，不依赖 Codex 专用的加密压缩条目。上述数字是此仓库的策略，不是 Codex 的设置。
