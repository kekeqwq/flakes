# Pi 网络搜索

- 支持原生搜索的模型（例如 Sol）继续用 `pi-web-search` 的 `web_search`；原有提供方、认证和显式模型配置不变。
- 不支持原生搜索的模型（例如 PC 上的 TITAN / Atomic）使用 `pi-web-access` 的 `access_search`、`access_fetch`、`access_sources` 和 `access_content`。两套路由不会同时启用。

MBA 的 Web Access 搜索优先 Gemini，然后是 Exa。官方 Gemini API 不可用时，Gemini 路由可经用户授权读取本机 Chrome `Default` 配置的 Gemini Cookie，使用 Gemini Web。这不是浏览器标签页自动化，也不使用其他网站的登录 Cookie。Chrome 未登录或 Cookie 不可用时，Gemini 可能被跳过；Web Access 会报告使用了哪个搜索源。Linux 默认使用 Exa，不扫描浏览器 Cookie。

查询文字会发送给实际执行搜索的服务；不要查询私密内容。网页正文走本机 HTTP，保留上游防 SSRF 检查，不启用远端抓取服务、任意登录域或托管网页问答。独立配置为 `~/.pi/agent/web-access.json`，不影响已有 `web-search.json`。Cookie 由上游运行时读取，不写入 Git 或 Nix store。若需更换浏览器配置文件，调整受管的浏览器配置名，不要复制 Cookie 数据库。
