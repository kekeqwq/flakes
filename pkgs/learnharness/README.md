# LearnHarness Codex Only（Apple Silicon）

在 flakes 根目录执行 `nix build .#learnharness`，产物为
`result/Applications/LearnHarness.app`。`nix run .#learnharness` 可直接启动。
`macOS/private/system.nix` 通过 Home Manager 安装到
`~/Applications/Home Manager Apps/LearnHarness.app`。不依赖旁边的开发目录。

- `revision` 和 `default.nix` 固定上游源码、Electron ARM64 和 npm 缓存。
  `npm-cache.mjs` 合并主项目及插件的下载清单；安装仍逐个使用原始锁文件离线 `npm ci`。
- `codex-only.patch.gz` 是本地定制版相对上游的差异，含尚未发布的新文件。
  用 `gzip -dc pkgs/learnharness/codex-only.patch.gz | git apply --stat` 查看范围。
  更新时先检查开发仓库的差异和新增文件，必要时调整 `snapshot.sh` 的文件清单，
  再执行 `bash pkgs/learnharness/snapshot.sh ../learnharness`。若依赖发生变化，
  将 `npmDeps` 的哈希临时设为 `lib.fakeHash`，按构建报告更新后重新构建。
- App 使用本机 ad-hoc 签名，不做 Apple 公证，不从上游自动更新。构建检查
  Codex 模型目录、离线 SDK 初始化、独立服务器资源和签名。
- 用户数据留在 `~/Library/Application Support/LearnHarness/`。账号目录
  `codex-accounts/` 与 Pi 分开，需在应用内登录。只在私有加密备份中保存
  用户资料，不要把资料目录、凭据或 `.env` 加入补丁或 Nix store。
