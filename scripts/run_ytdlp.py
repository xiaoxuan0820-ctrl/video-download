#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受限沙箱（HarmonyOS）里运行 yt-dlp：
1) 禁用 ctypes prctl（沙箱禁用，yt-dlp 启动即崩）
2) 屏蔽 requests 后端（设备上的 urllib3 被改写过，requests 后端会报 sub 属性错误），退回 urllib
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ZIP = os.path.abspath(os.path.join(HERE, '..', 'tools', 'yt-dlp.zip'))

# 必须在 import yt_dlp 之前：让“import requests”直接失败，迫使 yt-dlp 用 urllib
sys.modules['requests'] = None
sys.modules['requests.adapters'] = None
sys.modules['urllib3'] = None

sys.path.insert(0, ZIP)

import yt_dlp.utils._utils as _u  # noqa: E402

_u.setproctitle = lambda *a, **k: None
import yt_dlp  # noqa: E402

yt_dlp.setproctitle = _u.setproctitle
try:
    yt_dlp.utils.setproctitle = _u.setproctitle
except Exception:
    pass

if __name__ == '__main__':
    sys.exit(yt_dlp.main(sys.argv[1:]))
