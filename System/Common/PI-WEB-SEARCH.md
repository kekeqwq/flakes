# Pi 网络搜索

Pi 只注册一个 `web_search`。按当前模型能力选路，不按模型名称匹配：

- 原生搜索兼容的模型（例如 OpenAI Sol）继续使用锁定的 `pi-web-search`。保留原有提供方、认证和显式搜索模型配置。原生路径出错不会改走 Exa。
- 不被上游识别为原生搜索兼容的模型（例如 PC 上的 TITAN / Atomic、其他本地 OpenAI-compatible completions 模型）用 Exa 公共 MCP 的 `web_search_exa` 检索。不需要 API key，也不切换当前聊天模型。这里不接受 `urls` 参数，不做网页抓取。

在第二种路由上，**查询文字会发送给 Exa**。工具不发送会话历史、浏览器 cookie、Pi 登录凭据或本地文件；不要把敏感内容写进查询。Exa 的公开服务可能限流、不可用或变更；失败会显式报错，不会换其他服务。

若未来需要抓网页、PDF、视频或多个搜索源，可考虑 `pi-web-access` 的检索模式，但不要把它的同名 `web_search` 并装进同一个 Pi。若需要控制搜索服务与日志，优先评估自托管 SearXNG（它查询的上游搜索引擎仍会收到查询）；若需要独立 API key 和明确额度，评估 Brave Search API。
