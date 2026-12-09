---
name: video-download
description: 下载自媒体平台视频（小红书、抖音、快手、B站、微博、今日头条、西瓜视频、YouTube、TikTok、Instagram 等）到本地。用户发来视频链接、短链、口令，或说"下载/存下/扒下来/去水印保存"时启用。优先 yt-dlp，平台专属解析用 page_parse（小红书已验证），设备无 ffmpeg 时用 mux_mp4 自行合流，最后统一命名并校验交付到 outputs/。
---

# 自媒体视频下载

目标：链接 → 本地可播放文件 + 规整命名 + 校验结论 + 失败原因。不逆向签名、不伪造 cookie、不碰 DRM。

## 环境事实（先读，能省掉全部试错）

设备是 HarmonyOS 应用沙箱，实测限制：

| 限制 | 表现 | 对策 |
|---|---|---|
| 禁用子进程 / 外部二进制 | `os.execv is disabled`，`which ffmpeg` 空，`prctl` 报错 | 全程纯 Python；yt-dlp 走进程内 API |
| yt-dlp 启动即崩 | `PermissionError: ctypes symbol 'prctl' is disabled` | 必须用 `scripts/run_ytdlp.py` / `download.py`，已内置补丁 |
| requests 后端报错 | `'Urllib3PercentREOverride' object has no attribute 'sub'` | 启动前 `sys.modules['requests']=None`，退回 urllib（已内置） |
| 默认 pypi 镜像 403 | `HTTP error 403 ...pypi.tuna` | 装包显式 `--index-url https://pypi.org/simple` |
| 没有 ffmpeg | 分离音视频无法合并 | `scripts/mux_mp4.py` 自建合流（已验证） |
| 桌面 UA 打不开小红书 | 跳 `/login` | 换 iPhone Safari UA（`scripts/page_parse.py` 说明里给了串） |
| GitHub 直连失败 | `HTTP transport failed` | 镜像前缀 `https://ghproxy.net/https://github.com/...` |

## 抖音官方播放通道（首选，已实测）

yt-dlp 要 cookie，但平台自己有一条公开播放通道：**只要拿到 `video_id`（形如 `v0d00fg10000...`），不需要 cookie、不需要签名**。

```
https://aweme.snssdk.com/aweme/v1/play/?video_id=<vid>&ratio=1080p&line=0
```

实测（2026-12-09）：302 到 `*.douyinvod.com`，Range 返回 `206 video/mp4`，`Content-Range: bytes 0-1023/25601611`，即 24.4 MB 的 1080p 原片。

```bash
python scripts/douyin_play.py probe <vid|含vid的URL>          # 只验通道，不下全片
python scripts/douyin_play.py download <vid> --title 标题 --author 作者 --out outputs
```

- `ratio` 可换 `1080p` / `720p` / `540p`；`play_addr` 系无水印，平台滚动水印不在此流里。
- 这条路径只剩一个前提：**vid 从哪来**。vid 通常出现在移动分享页、浏览器网络请求或 detail JSON 的 `video.play_addr.uri` 里；本环境拿不到页面里的 vid，所以要么用户提供，要么用户浏览器抓一次。
- 不要为拿 vid 去解 `a_bogus`/WAF/设备指纹。

## 抖音合规兜底：用户自备浏览器 + 详情 JSON

抖音的播放地址只在浏览器里生成。可行且不越界的做法是**用户自己的正常浏览器**打开作品页，播放后从开发者工具/网络面板保存公开的 detail JSON（形如 `{"aweme_detail":{...}}`），再交给技能解析：

```bash
python scripts/page_parse.py douyin <detail.json> [--json]   # 列出全部码率、给出最高档地址
# 然后 http_request responseType=file，saveToFile=outputs/<建议文件名>，带 Referer: https://www.douyin.com/
python scripts/mp4check.py <成品.mp4>
```

解析字段：`aweme_detail.video.bit_rate[].play_addr.url_list`（按 `bit_rate` 降序，`play_addr` 为无水印源），以及 `desc` / `author.nickname` / `create_time` / `duration`。

**不做**：反检测/指纹伪装插件、解 WAF 挑战、解 `a_bogus`/`x-bogus`、伪造 UIFID。这类「能下成功」靠的是绕过平台风控，不是解析技巧；命中就停下来讲清替代方案。

通用的「让页面自己播、从网络响应取数」方法论见 `references/browser-capture.md`（含失败信号表和可迁移平台）。

## 抖音现状（2026-12 实测）

- `yt-dlp` 2026.12.06 的 Douyin 提取器必须走 `aweme/v1/web/aweme/detail/`，匿名请求返回 `403 Blocked by ArgusSecurityPlugin`，报 "Fresh cookies (not necessarily logged in) are needed"。
- 上游 issue #16803 记录：即使用浏览器导出完整登录 cookie 仍失败，已被标记为 not planned —— 属于平台改动，不是参数问题。
- 公开分享页（`iesdouyin`、`m.douyin.com`、`www.douyin.com`）能拿到标题/作者/封面/发布时间，但 `aweme` 为 null，播放地址只在客户端 JS 里生成（`blob:`），页面源码无 `play_addr`。
- 因此：命中该错误就**直接判定失败并说明**，不要反复换 UA/重试；不要解 `a_bogus`/`x-bogus` 签名、不要解 WAF 挑战。
- 可行替代：抖音 App「分享 → 保存到本地」（作者允许才行）；或用户在已登录电脑上用浏览器抓取/专用下载器，再把文件发来做校验和命名。

## 覆盖情况

| 平台 | 路径 | 状态 |
|---|---|---|
| 小红书 | `page_parse.py xhs`（移动 UA 抓页 → `__INITIAL_STATE__` → `masterUrl`） | 实测通过（720×960 双编码） |
| B站 / YouTube | `download.py`（yt-dlp，DASH 分离流 → `mux_mp4` 合流） | 实测通过（1080p 合流 212s 结构校验 OK） |
| 抖音 / TikTok / 微博 / 头条 / 西瓜 / IG | `download.py`（yt-dlp，多为单文件 mp4） | yt-dlp 有对应 extractor，网络可用即走通 |
| 快手 / 视频号 / 其它站 | yt-dlp 无提取器 → 移动 UA 抓页面 → `page_parse.py sniff` 捞直链 | 兜底方案，按页面实际结构判定，失败要如实说 |

## 决策流程

1. **归一链接**：短链（`v.douyin.com`、`xhslink.com`、`b23.tv`）先跟随跳转拿真实地址；口令类从文本里抠出 http 链接。
2. **小红书**：`http_request`（移动 UA）抓页面 → `python scripts/page_parse.py xhs <html>` → 取 `best_url` → `http_request responseType=file` 下载（带 `Referer: https://www.xiaohongshu.com/`）→ `mp4check`。
3. **其它平台**：`python scripts/download.py <URL> --out outputs`。脚本自动：探测格式 → 单文件优先 → 只有分离流就分别下再合流 → 按规则命名 → 结构校验 → 输出 JSON 摘要。
4. **yt-dlp 失败或无提取器**：移动 UA 抓页面 → `python scripts/page_parse.py sniff <html>` → 候选里挑 mp4 直链下载 → `mp4check`。
5. **收拾结果**：`python scripts/mp4check.py <文件>`，`playable: true` 才算成功。

## 命令速查

```bash
S=<skill_dir>/scripts
python $S/download.py "<URL>" --out outputs [--max-height 1080] [--audio-only]
python $S/run_ytdlp.py -F "<URL>"                      # 只看格式，不下载
python $S/page_parse.py xhs  <html> [--json|--h265]     # 小红书专用解析
python $S/page_parse.py sniff <html> [--json]           # 通用直链嗅探
python $S/mux_mp4.py <video> <audio> <out.mp4>          # 手动合流
python $S/mp4check.py <file>                            # 结构校验
```

## B站静音根因与修复（重要）

早期纯 Python 合流版本虽然有 `vide`、`soun` 两个 handler，151 个分片偏移也正确，却出现静音。根因是该视频的源 video/audio 文件都把轨道编号写为 1：`tkhd`、`trex`、`tfhd` 的 ID 冲突，播放器把两条轨道当成同一条。

修复已进入 `mux_mp4.py`：
- 把音轨 ID 统一重编号为 2（`tkhd`、`trex`、所有音频 `tfhd` 一起更新），视频保留 ID 1；
- 按 `tfdt` 解码时间将视频/音频分片交错排列；`mfhd` 序号全局唯一；
- `mp4check.py` 新增 `track_ids_ok`，要求 `tkhd` 轨道 ID 唯一，并与分片 `tfhd` ID 集合一致。

修复后的本例复验：视频轨 ID 1（76 个分片）、音轨 ID 2（75 个分片），151 个分片偏移无异常，`track_ids_ok: true`、`playable: true`。任何合流结果只要 `track_ids_ok` 为 false，不得当成成功交付。

## 选流与质量

- 单文件（`vcodec`/`acodec` 都有值）优先，省掉合流风险；否则最高 ≤1080p 视频 + 最佳音频。
- 小红书公开档位常只有 720×960；B站 1080p 高码率要会员，普通 1080p 免登录可下 —— 拿到多少报多少，不虚标。
- 只有 h265/AV1 时提醒兼容性风险；音频模式保留原始容器（无 ffmpeg 转不了 mp3）。

## 命名与交付

`{平台}_{作者}_{发布日期}_{标题前20字}_{视频ID}.{扩展名}`
例：`小红书_AI酋长Andy_20261206_别只当笔记了2026榨干Obsid_6b1554f3.mp4`
`download.py` 已内置；小红书分支用 `page_parse.py` 输出的 `filename`。
交付表格 `序号 / 标题 / 清晰度 / 时长 / 大小 / 文件名`，失败项单列原因 + 一句话下一步建议。

## 批量

- 先下 1 条小样，成功后跑全量；`--out` 分目录避免混。
- 单账号单次 ≤200 条，>20 条先给清单确认；并发 ≤3，间隔 1–3s。
- 播放列表链接 `download.py` 会返回 `need_playlist`：先取前 N 条逐个跑。
- 断点续跑：目标文件已存在就跳过。

## 边界

- 不破解 DRM/签名（`x-s`、`a_bogus` 等），不伪造设备指纹绕过风控。
- 会员、付费、私密、已删除、地区限制 → 直接说拿不到，给替代方案（App 内保存 / 用户自己导出后上传）。
- 需要登录态的，请用户自己在浏览器完成登录；绝不索要账号密码或验证码。
- 只处理用户有权保存的内容，提醒勿二次分发。
- 合流的文件务必跑 `mp4check`：`fragments_bad > 0` 或 `offsets_ok=false` 就判失败，别交付半成品。
