# PC — 两盘 LUKS2 + ZFS 条带

AMD Ryzen 7 5700X3D、Radeon Navi 32、Intel AX200 / I225-V、两块 Solidigm P44 Pro 2 TB。继承通用桌面和服务器配置；使用锁定 Nixpkgs 的标准 `linuxPackages_latest` 与匹配 ZFS；不用 Surface 内核、设备树、固件或 FullIO。新实例 `system.stateVersion = "27.05"`（安装所用锁定发行系列）。

| 盘                  | 分区                                                                                    |
| ------------------- | --------------------------------------------------------------------------------------- |
| `SJC7N44291170792S` | `1c277abd-e7ba-46f2-9778-2371a1d21be6`（600 MiB ESP、FAT32）；剩余为 `pcroota`（LUKS2） |
| `SDC7N458711107D3M` | `pcrootb`（LUKS2）                                                                      |

同一把 FIDO2 Key 分别登记两个 LUKS2 头，要求物理触摸，不存 PIN、恢复口令、密钥或头部备份。启动顺序 A → B → 导入池；各卷保留不依赖 Key 的恢复口令。安装用 `systemd-cryptenroll --fido2-device=auto --fido2-with-client-pin=no --fido2-with-user-presence=yes --fido2-with-user-verification=no` 分别登记。另行验证两卷的恢复口令，并分别离线备份 LUKS 头。

用两块 `/dev/mapper/pcroot{a,b}` 建两项单盘 vdev（**不写 `mirror`/`raidz`**），`ashift=12`、`compression=zstd`、`atime=off`，无冗余。`pcpool/root`、`pcpool/nix` 分别在 `/`、`/nix` 早装载，`pcpool/home` 保持原生 ZFS 挂载。安装完成后正常卸载和导出池，再从 EFI 启动；Live 的开放 root SSH 不属于安装配置。构建通过不等同于冷启动双触摸验收。
