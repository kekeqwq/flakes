# Pi 网络搜索

- PC 上受管的两款 Strata Qwen4 使用 `web_search`，由 `openai-codex/gpt-6.3-astra` 单独执行搜索，不切换聊天模型、不发送会话历史。使用 Pi 为 Astra 解析的登录；未配置或请求失败则报错，不切换服务。
- 支持原生搜索的模型保留原来的 `web_search` 路由、登录和 `web-search.json` 配置。其他模型不提供搜索工具。
- 不部署 `pi-web-access`，不读取 Chrome Cookie，不自动回退到 Gemini Web 或 DuckDuckGo。只有显式选择支持原生 Gemini 搜索的模型时，才使用其原有的提供方。

查询文字和可选 URL 会发送给实际执行搜索的服务。不要把私密信息放入查询。
