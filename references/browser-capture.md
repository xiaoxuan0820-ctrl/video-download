# 浏览器抓取法：抖音这类强风控平台的通用套路

## 一句话
不要跟接口签名硬碰，让页面自己在真实浏览器里播放，再从网络响应里取它已经拿到的 JSON / 媒体地址。

## 链路（可复用到快手、视频号等）

1. **归一链接**：短链跟随跳转，拿到作品 ID（如 `7685914425656625862`）。
2. **判断是否可直接解析**：先看 SSR 源码里有没有 `play_addr` / `__INITIAL_STATE__` / `noteData`。
   - 有 → 直接走技能里的解析器，省掉浏览器。
   - 没有（`aweme: null`、只有 `blob:`）→ 进入浏览器路径。
3. **真实浏览器打开作品页**：必须让页面完成播放器初始化，`<video>` 的 `src` 是 blob，不能直接下。
4. **监听网络**：抓 `aweme/v1/web/aweme/detail/` 的响应 JSON，或直接抓媒体域（`*.douyinvod.com`）的 mp4 请求。
5. **解析字段**：
   - 标题 `aweme_detail.desc`
   - 作者 `aweme_detail.author.nickname`
   - 发布时间 `create_time`（秒）
   - 时长 `duration`（毫秒）
   - 码率列表 `aweme_detail.video.bit_rate[]`：`bit_rate`、`play_addr.width/height/data_size/url_list`
   - 选 `bit_rate` 最大的一档；`play_addr` 是无水印源，`download_addr` 通常带水印
6. **下载 + 校验**：带 `Referer: https://www.douyin.com/` 取文件；校验时长、分辨率、`vide`/`soun` 双轨。

## 失败信号对照

| 现象 | 含义 | 处理 |
|---|---|---|
| `Fresh cookies (not necessarily logged in) are needed` | yt-dlp 的 detail 接口被拦 | 换浏览器路径，别反复重试 |
| `403 Blocked by ArgusSecurityPlugin` | 缺设备指纹/风控未过 | 浏览器路径；不要手搓签名 |
| 页面 `<title>` 为空、只有框架 | 触发验证页 | 如实报告，不绕 |
| `UIFID_TEMP` 存在但无 `UIFID` | 设备指纹未成熟 | 同上 |
| `aweme: null` | 服务端没给作品数据 | 只能在浏览器里等客户端请求 |

## 更短的路径：vid + 官方 play 通道

如果页面/JSON 里能拿到 `video_id`（`v0d00fg10000...`），**不必再抓 mp4 响应**：

```
https://aweme.snssdk.com/aweme/v1/play/?video_id=<vid>&ratio=1080p&line=0
```

- 无需 cookie、无需签名，302 到 CDN，返回 `video/mp4`
- 实测：`206`，`Content-Range: bytes 0-1023/25601611` → 24.4 MB / 1080p
- 命令：`python scripts/douyin_play.py probe|download <vid>`
- 仍缺的一环是 vid 本身：它只在页面渲染后的数据里，源码/SSR 不一定有

## vid 能否从 aweme_id 自动推导？不能

`aweme_id` 是作品 ID，`video_id` 是文件级 ID，两者无换算关系。实测：

- `aweme/v1/play/?aweme_id=<id>` → HTTP 200 但 `content-length: 0`
- `aweme/v1/aweme/detail/?aweme_ids=<id>` → 空 body
- 静态分享页/移动页/客户端渲染前的 HTML → 无 `video_id`、无 `play_addr`

结论：**要自动拿 vid，必须有能执行页面 JS 的浏览器上下文，或已有 detail JSON**。只靠短链 + 静态请求拿不到；不要试图用签名接口硬解。

## 边界

浏览器抓取的前提是：**用户自己的正常浏览器、公开可播放内容**。不做反检测/指纹伪装插件、不破 WAF 挑战、不伪造 `a_bogus`/`x-bogus`/UIFID。命中风控就停，给替代方案（App 保存、用户导出后上传）。

## 本环境为什么只能做后半段

- 浏览器自动化要 Pro；沙箱禁 `exec`，装不了 Chromium。
- 所以：**抓取由用户在自己的浏览器完成**，把 detail JSON 或直链交进来；技能负责解析、挑档、下载、校验、命名。
- 命令：`python scripts/page_parse.py douyin <detail.json>` → 取 `best_url` → `http_request` 下载 → `mp4check`。

## 可迁移性

同一套「抓响应」思路适用：
- 抖音 / 快手 / 视频号：页面内动态取流
- B站 / YouTube：直接用 yt-dlp 的 DASH，不需要浏览器
- 小红书：SSR 里有 `masterUrl`，也不需要浏览器
