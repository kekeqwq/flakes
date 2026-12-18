# @hezu2 → iPhone

按用户单独安装的 Linux 服务，不由 NixOS base 自动启用。无需桌面会话、sudo、
开放端口或复制 Telegram Desktop 的 `tdata`。要在退出登录后继续运行，先用
`loginctl show-user "$USER" -p Linger` 确认 `Linger=yes`。

## 安装与更新

在目标 Linux 主机的仓库根目录执行。只构建这个程序，不切换系统：

```sh
app="$HOME/.local/share/hezu-surge-ios"
mkdir -p "$HOME/.local/share" "$HOME/.config/systemd/user"
nix build --out-link "$app" --impure --expr '
  let src = (builtins.getFlake (toString ./.)).inputs.nixpkgs;
  in import ./NixOS/server/hezu-surge-ios {
    pkgs = src.legacyPackages.${builtins.currentSystem};
  }'
install -m 0644 "$app/lib/systemd/user/hezu-surge-ios.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user try-restart hezu-surge-ios.service
```

首次安装或更换设备时，在自己的交互终端运行：

```sh
~/.local/share/hezu-surge-ios/bin/hezu-surge-ios setup
```

1. iPhone Bark → 设置 → 点 **Device Token** 复制，在终端粘贴。不是公共服务器的
   URL 或 Key。本机 Bark Server 通过私有临时 Unix socket 接收请求，向 Apple
   APNs 发送测试通知。服务端接受不等于手机已显示，请检查声音和时效性通知权限。
   重装 Bark、换手机或设备标识失效后需重新配对。
2. 测试推送被接受后启用用户服务。暂未授权 Telegram 时，每轮间隔 20 秒检查
   公开预览，网页缓存、网络和列表长度都可能造成延迟或漏报。
3. 实时模式需要已加入 `@hezu2` 的账号。用自己在 <https://my.telegram.org/apps>
   取得的 API ID、API hash，在终端中输入，再从 Telegram 的「设备」扫码授权。
   可用专用小号。程序只处理该频道，但 Telegram 会话本身具有账号访问权限。
   授权后使用 MTProto 新消息事件，另每 90 秒补查最近 50 条。连接中断会重试；
   若实时模式失败并退回公开预览，`StatusText` 显示 `Public fallback`。

仅匹配正文或媒体说明中同时出现 Surge 和 iOS/iPhone 的消息，不区分大小写，
跳过已满员的内容。按消息 ID 去重；忽略首次配对前的历史和超过五分钟的旧消息。
推送包含截短的正文和固定格式的原帖链接，点击跳转 Telegram。

## 可选：同时发到 Outlook

PC 只需授权**发件小号**，不需要安装或启动 Outlook。收件邮箱登录在 Mac 和
手机上，建议与发件小号分开。先启动并配对 Bark；已有配对升级时只需执行上面
的安装与更新步骤，不要重新运行 `setup`。

```bash
bin="$HOME/.local/share/hezu-surge-ios/bin/hezu-surge-ios"
"$bin" setup-mail  # 在 PC 私人交互终端运行；不发送测试，不需要 sudo
"$bin" test        # 显式测试：给已启用的每个通道各发一次，不改生产去重记录
"$bin" timings     # 本机最近 64 条匹配的时间记录，无需读取系统日志
```

输入两遍收件地址（不回显）。仅在微软的 <https://microsoft.com/devicelogin>
输入本次设备码并登录**发件小号**，确认 Microsoft Graph Command Line Tools
的委托发信权限 `Mail.Send` 及登录/续期权限，不授权读信或设备管理。不要把设备码、
账号、密码、二维码或令牌发到聊天。准备好再按回车取码：交互登录调用 Graph SDK
的 `AuthenticateAsync`，不使用 `Connect-MgGraph` 的 120 秒交互限制；设备码有效期
由微软决定（通常 15 分钟）。失败时原终端可回车换码，收件地址只在本次配对期间
暂存；Ctrl+C 退出。固定版本的微软 Graph PowerShell 模块由 Nix 校验、安装，
使用私有 D-Bus 与仅提供 secrets 的独立密钥环。配对后会另起无桌面进程验证缓存
可用，成功才启用；已有服务从下一条新匹配开始生效，不补发历史。程序向个人账号
请求的 Graph 权限只有 `Mail.Send`。个人账号的令牌可能不向 SDK 提供权限列表，
因此仍需自行核对微软同意页面，不能靠 `Get-MgContext` 证明完整授权范围。

邮件只包含固定的频道原帖链接、编号和时间，不转发帖子正文或 UID；微软会处理邮件，
发件箱和收件箱会保留副本。邮件后台提交，不阻塞 Bark。仅在发信提交前认证网络
失败（15）或密钥环锁繁忙（75）时独立重试，分别等待 5、15 秒；重启时只恢复
这类已记录的待重试项，超过五分钟跳过。不会因 Bark 重试而重复提交邮件；若提交
后响应丢失或进程中断，无法判断成败，为避免重复不再补发，可能漏报。
`timings` 从原帖发布时间计算偏移，区分 PC 首次发现、通道开始和结束。
`APNs accepted`、`Graph accepted`（HTTP 202）仅代表各服务接受，不代表客户端弹出。
`Graph failed (10)` 表示认证失败，`11/12` 为缓存或权限异常，`20/21` 为发信未确认。
对比提醒时记录同一编号的 Mac 横幅和 iPhone 响铃时间。邮件方式本身不保证秒到，
也未证明 Outlook 客户端的所有路径都绕开 APNs。

`~/.local/state/hezu-surge-ios/outlook/`（0700）含收件地址、MSAL 缓存和私有密钥环，
解锁材料也在同一目录，以便磁盘解锁后无人值守启动。不防同用户或 root 读取。
不要复制到 Git、Nix store 或未加密备份；恢复时重新授权。要停用邮件并保留 Bark，
先将此目录移到同一私有目录下的未使用名称，再用发件小号在
<https://account.live.com/consent/Manage> 撤销应用授权（注意对该小号其他 Graph
命令行会话的影响），清理私有旧目录；已经发出的请求无法撤回。

## 检查、停用与隐私

```sh
systemctl --user show hezu-surge-ios -p ActiveState -p UnitFileState -p StatusText
~/.local/share/hezu-surge-ios/bin/hezu-surge-ios check  # 只读预览，不推送
systemctl --user disable --now hezu-surge-ios.service   # 停用
```

`~/.local/state/hezu-surge-ios/` 为私有目录（0700），内含设备标识 `device`、
可选的完整登录凭据 `telegram.json`、时间和去重 ID `history.json`（0600）。不要
上传、提交或传入 Nix。推荐重新配对而非备份；如需备份，只能用加密私有备份。
要撤销登录，在 Telegram → 设备中结束 `Surge iOS alerts` 对应的会话，再移除
本地 `telegram.json`，重新运行 `setup`。只停服务或删除文件不能使会话失效。

离线测试（在仓库根目录，使用带 Telethon 与 qrcode 的 Python）：

```sh
python3 -BI tests/hezu-surge-ios.py NixOS/server/hezu-surge-ios/monitor.py
```
