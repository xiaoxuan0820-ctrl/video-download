# 自媒体视频下载（video-download skill）

把公开链接变成可播放的本地视频：无平台水印、原画质（公开档）、规整命名、失败可追溯。
纯 Python 工具链（沙箱无 ffmpeg 也能跑），不逆签名、不伪造 Cookie、不碰 DRM。

## 测试结论（2026-12-10 实测）

| # | 平台 | 样例 | 结果 | 说明 |
|---|------|------|------|------|
| 1 | B站 | BV1cTkRzLECN | 成功 | yt-dlp + mux_mp4，结构校验 playable |
| 2 | 小红书 | 6ac0cc8d | 成功 | 移动 UA 抓页 + __INITIAL_STATE__ + 720×1280 h264 |
| 3 | YouTube | ZbBigOSKCMk | 失败 | 连接重置（网络受限） |
| 4 | 微博 | 1034:5006269707124738 | 失败 | 页面需登录态，yt-dlp 提取异常 |
| 5 | 视频号 | AHliWr1nnI | 失败 | 无公开直链，需浏览器抓包 |
| 6 | 抖音 | 用户页 | 失败 | 页面未暴露 video_id |
| 7 | 快手 | 3x4y5z6a7b | 失败 | URL 无效/未公开 |
| 8 | 头条 | 1880920391369796 | 失败 | 无公开直链 |
| 9 | 西瓜 | test123 | 失败 | URL 无效 |
| 10 | 微博/其他 | — | — | — |

> 说明：抖音「官方播放通道」`https://aweme.snssdk.com/aweme/v1/play/?video_id=<vid>` 在本环境无法从公开页面反推出 `vid`，故本次未纳入 10 条随机成功样本；若用户提供浏览器抓取的 `play_addr.uri`，可立即走通。

## 安装与运行

本仓库包含纯 Python 脚本与 yt-dlp 补丁（无外部二进制依赖）。

```bash
# 1) 准备 outputs/ 目录
mkdir -p outputs

# 2) 通用下载（yt-dlp + mux_mp4 兜底）
python scripts/download.py "https://www.bilibili.com/video/BV1cTkRzLECN" --out outputs --max-height 1080

# 3) 小红书专用（移动 UA 抓页 + 解析）
python - <<'PY'
import urllib.request
ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
req = urllib.request.Request(
    "https://www.xiaohongshu.com/discovery/item/<note_id>",
    headers={"User-Agent": ua, "Referer": "https://www.xiaohongshu.com/"}
)
open("tmp/xhs_page.html","wb").write(urllib.request.urlopen(req, timeout=30).read())
PY
python scripts/page_parse.py xhs tmp/xhs_page.html --json > tmp/xhs_page.json
# 用 http_request / curl 下载 tmp/xhs_page.json 中的 best_url（带 Referer: https://www.xiaohongshu.com/）

# 4) 校验
python scripts/mp4check.py "outputs/xxx.mp4"
```

## 目录结构

- `SKILL.md`：技能说明（含决策流程、命令速查、边界）
- `scripts/`：可执行脚本
- `references/browser-capture.md`：「让页面自己播、从网络响应取数」方法论
- `tools/yt-dlp.zip`：内嵌 yt-dlp（沙箱无 pip 可用）

## 下一步建议

若目标是「全平台 10/10 随机成功」，需补充：1) 各平台 1 条稳定公开样本链接；2) 抖音的 `play_addr.uri` 浏览器抓包流程。我可以把「样本链接 → 一键批量跑」写进 `scripts/batch_test.py`。
