tools/yt-dlp.zip 未随 MCP 上传（约 2.9 MB 二进制）。
本地运行前先把它放到 `tools/yt-dlp.zip`：

```bash
# 从你的本地技能目录拷贝
cp /path/to/skills/video-download/tools/yt-dlp.zip tools/
```

或自行下载 yt-dlp 并打包成 `yt-dlp.zip`（需包含 `yt_dlp` 包与 `__main__.py`）。
`scripts/run_ytdlp.py` 与 `scripts/download.py` 都从 `tools/yt-dlp.zip` 读包。
