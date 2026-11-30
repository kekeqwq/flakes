---
name: pikpak
description: PikPak 云盘随机观影。关键词 本周 / 本月 / 本年 / 以前 直接触发完整流程：随机挑一部该时段添加的影片用 mpv 串流播放，关闭 mpv 后移入回收站并核对。也支持列出、上传下载、分享、回收站。不用于管理本机服务。
---

# PikPak 云盘（pikpaktui）

用户说 **本周 / 本月 / 本年 / 以前**，就是完整动作，直接做到底：
**搜索该时段影片 → 随机一部 → mpv 串流 → 关闭后进回收站**。
不用中途确认（播放前会报片名），不要停在列表。

## 1. 搜索（按桶取 DAYS：本周=7、本月=30、本年=365；「以前」加 OLDER=1）

```bash
DAYS=7 python3 - <<'PY'
import json, subprocess, datetime, os
bin = "/run/current-system/sw/bin/pikpaktui"
days = int(os.environ.get("DAYS", "7"))
older = os.environ.get("OLDER") == "1"
cut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
exts = {'.mp4','.mkv','.avi','.mov','.wmv','.flv','.webm','.m4v','.ts','.m2ts','.rmvb'}
res = []
def walk(p, d):
    if d > 4: return
    try: items = json.loads(subprocess.run([bin,'ls','-J',p], capture_output=True, text=True, timeout=20).stdout)
    except Exception: return
    for i in items:
        n = i.get('name','')
        if i.get('kind') == 'Folder': walk(f"{p.rstrip('/')}/{n}", d+1)
        elif '.' in n and n[n.rfind('.'):].lower() in exts:
            t = datetime.datetime.fromisoformat(i['created_time'])
            if (t < cut if older else t >= cut):
                res.append((f"{p.rstrip('/')}/{n}", i['created_time'][:10], round(i['size']/1e6)))
walk('/', 0)
for x in res: print('\t'.join(map(str, x)))
print(f"matches={len(res)}", file=sys.stderr)
PY
```

## 2. 随机一部并播报

`shuf -n1` 从结果取一行，向用户报「片名（日期，大小）」。没有命中就说没有，结束。

## 3. mpv 串流（阻塞到用户关闭）

```bash
url=$(pikpaktui link -J "<云路径>" | jq -r .url); mpv "$url"
```

## 4. 关闭 mpv 后 → 回收站

1. `pikpaktui rm "<云路径>"`（进回收站，不是永久删）；
2. `pikpaktui trash` 核对这部片确实在回收站；
3. 汇报「已移入回收站」。

## 其他命令（用户单独要求时才用）

```bash
pikpaktui ls -l|ls -J <path> / info -J <path> / cat <txt> / quota
pikpaktui download -t ./local <path> / upload -t /Remote <file>
pikpaktui mv|cp|rename|mkdir（先 -n 预览）/ offline <url|magnet> / share -p -d 7 <path>
pikpaktui untrash <name>          # 从回收站找回
```

## 边界

- 只操作 PikPak 云盘；密码不进 argv/聊天（未登录让用户自己 `pikpaktui login`）。
- 永久删除（`rm -rf`）、覆盖同名、清空回收站：必须用户明说。
- Nix 管理下不用 `pikpaktui update`，升级走 flakes。
