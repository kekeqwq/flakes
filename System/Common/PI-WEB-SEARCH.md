# Pi 网络搜索

- 支持原生搜索的模型（例如 Sol）继续用 `pi-web-search` 的 `web_search`；原有提供方、认证和显式模型配置不变。
- 不支持原生搜索的模型（例如 PC 上的 TITAN / Atomic）使用 `pi-web-access` 的 `access_search`、`access_fetch`、`access_sources` 和 `access_content`。两套路由不会同时启用。

MBA 的 Web Access 仅允许 Gemini 搜索。官方 Gemini API 不可用时，使用经用户授权的 Chrome `Default` 配置访问 Gemini Web；首次读取时，若系统询问 `Chrome Safe Storage`，由用户在钥匙串窗口授权。扩展最多等 45 秒，不更改钥匙串权限。Chrome 未登录或无法读取 Cookie 时明确报错，不切换搜索服务。这不是浏览器标签页自动化，也不使用其他网站的登录 Cookie。Linux 使用 DuckDuckGo，不扫描浏览器 Cookie。DuckDuckGo 可能返回限流或人机检查；不会转用 Exa。

查询文字会发送给实际执行搜索的服务；不要查询私密内容。网页正文走本机 HTTP；MBA 仅在检测到 Surge fake-IP 隧道时接受公网域名的合成 DNS 结果，关闭 Surge 后自动恢复默认地址检查，不用重启 Pi。保留上游防 SSRF 检查，不启用远端抓取服务、任意登录域或托管网页问答。独立配置为 `~/.pi/agent/web-access.json`，不影响已有 `web-search.json`。Cookie 由上游运行时读取，不写入 Git 或 Nix store。若需更换浏览器配置文件，调整受管的浏览器配置名，不要复制 Cookie 数据库。
