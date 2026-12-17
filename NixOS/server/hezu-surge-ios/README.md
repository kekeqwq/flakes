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
