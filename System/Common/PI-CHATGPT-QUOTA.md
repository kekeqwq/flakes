# Pi 的 ChatGPT 登录与额度

- Codex 有四路：`openai-codex`（#1）与 `openai-codex-account-2`、`openai-codex-account-3`、`openai-codex-account-4`。新增的 #2 在 Pi 运行 `/login openai-codex-account-2`，用要绑定的 ChatGPT 账号登录。四路登录独立保存；用同一个 ChatGPT 账号登录不会获得额外额度。
- `/quota` 手动刷新四路 Codex 并显示剩余百分比、窗口长度和本地重置时间（以服务端实际返回为准）；未登录或查询失败会单独标明。Codex 的终端页脚第一行保留目录，第二行左侧只显示 `5h 剩余 · 7d 剩余 · 上下文已用/上限`，右侧保留模型；缺失的额度显示 `—`。其他模型的第二行左侧只显示上下文；所有模型的页脚都不显示会话流量、缓存统计或费用。启动、切换模型和一轮结束后检查当前 Codex，同一路自动查询间隔至少五分钟（跨过已知重置点可提前查）。剩余 ≤20% 或达到上限时提醒。不会自动换账号。
- 原版 `openai` 保留原有登录，使用不含额度的通用精简页脚。它使用面向 `api.openai.com` 的 ChatGPT OAuth 登录；Codex 额度接口要另一种凭据。扩展不查询、不提醒、也不在 `/quota` 列出 `openai`。
- 额度只从 ChatGPT 的 Codex 用量接口读取，不发送聊天内容、不发模型请求。凭据仍由 Pi 管理，不纳入 Git/Nix。该用量接口失败时只影响提醒，不影响模型请求。
