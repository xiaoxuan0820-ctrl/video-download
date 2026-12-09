#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用自媒体视频下载：yt-dlp 解析 + 单文件优先 + 无 ffmpeg 时自建合流 + 统一命名 + 校验。

用法:
  python download.py <URL> [--out outputs] [--max-height 1080] [--audio-only] [--json]

说明:
  * 设备沙箱禁用子进程与外部二进制，所以不用 ffmpeg：分离音视频由 mux_mp4 自行合成。
  * 平台专属解析（目前是小红书）见 page_parse.py；yt-dlp 覆盖不到时用它兜底。
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ZIP = os.path.abspath(os.path.join(HERE, '..', 'tools', 'yt-dlp.zip'))
sys.modules['requests'] = None
sys.modules['urllib3'] = None
sys.path.insert(0, ZIP)

import yt_dlp.utils._utils as _u  # noqa: E402

_u.setproctitle = lambda *a, **k: None
import yt_dlp  # noqa: E402

yt_dlp.setproctitle = _u.setproctitle

sys.path.insert(0, HERE)
import mux_mp4  # noqa: E402
import mp4check  # noqa: E402

PLATFORM = {
    'bilibili': 'B站', 'douyin': '抖音', 'tiktok': 'TikTok', 'youtube': 'YouTube',
    'xiaohongshu': '小红书', 'weibo': '微博', 'toutiao': '今日头条', 'ixigua': '西瓜视频',
    'instagram': 'Instagram', 'kuaishou': '快手', 'acfun': 'A站', 'douyu': '斗鱼',
    'huya': '虎牙', 'zhihu': '知乎', 'weixin': '微信视频号', 'qq': '腾讯视频',
}
BAD = r'[\\/:*?"<>|\r\n\t！？，。；：“”‘’]'


def safe(t, n=None):
    t = re.sub(BAD, '', str(t or '')).strip().replace(' ', '')
    return (t[:n] if n else t) or 'untitled'


def platform_name(info):
    key = (info.get('extractor_key') or info.get('extractor') or '').lower()
    for k, v in PLATFORM.items():
        if key.startswith(k) or k in key:
            return v
    return info.get('extractor_key') or 'video'


def final_name(info, ext):
    date = (info.get('upload_date') or '')[:8] or 'nodate'
    author = info.get('uploader') or info.get('channel') or info.get('creator') or 'unknown'
    return '%s_%s_%s_%s_%s.%s' % (platform_name(info), safe(author), date,
                                   safe(info.get('title'), 20), info.get('id'), ext)


def pick(formats, max_h, audio_only=False):
    def h(f):
        return f.get('height') or 0

    def short_side(f):
        # 竖屏视频 height 会到 1280，按短边算分辨率上限更合理
        return min(h(f) or 99999, f.get('width') or 99999)

    def tbr(f):
        return f.get('tbr') or f.get('vbr') or 0

    vids = [f for f in formats if f.get('vcodec') != 'none'
            and (not max_h or short_side(f) <= max_h)]
    auds = [f for f in formats if f.get('vcodec') == 'none' and f.get('acodec') != 'none']
    muxed = [f for f in vids if f.get('acodec') != 'none']
    if audio_only:
        return None, (max(auds, key=lambda f: f.get('abr') or 0) if auds else None), 'audio'
    if muxed:
        return None, max(muxed, key=lambda f: (h(f), tbr(f))), 'muxed'
    if vids and auds:
        return max(vids, key=lambda f: (h(f), tbr(f))), max(auds, key=lambda f: f.get('abr') or 0), 'split'
    if vids:
        return max(vids, key=lambda f: (h(f), tbr(f))), None, 'video-only'
    return None, None, 'none'


def fetch(url, fid, tmpdir):
    params = {
        'format': fid,
        'outtmpl': os.path.join(tmpdir, '%(id)s.%(format_id)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': True,
        'socket_timeout': 30,
    }
    with yt_dlp.YoutubeDL(params) as ydl:
        ydl.download([url])


def run(url, outdir, max_h, audio_only):
    try:
        return _run(url, outdir, max_h, audio_only)
    except yt_dlp.utils.DownloadError as e:
        msg = str(e).replace('ERROR: ', '').strip()
        hint = ''
        if 'Fresh cookies' in msg or 'cookies' in msg.lower():
            hint = ('该平台要求有效访问状态，匿名解析拿不到播放地址。'
                    '可选：平台 App 内保存后上传；或在已登录的电脑浏览器里用网络抓取/cookies 方式下载。'
                    '本环境无浏览器登录态，不索要账号凭据。')
        return {'error': 'extract_failed', 'platform': 'douyin' if 'douyin' in url else None,
                'message': msg, 'hint': hint}


def _run(url, outdir, max_h, audio_only):
    with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True, 'skip_download': True,
                           'noplaylist': True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get('_type') == 'playlist':
        entries = [e for e in (info.get('entries') or []) if e]
        if len(entries) > 1:
            return {'need_playlist': True, 'title': info.get('title'), 'count': len(entries)}

    vfmt, afmt, mode = pick(info.get('formats') or [], max_h, audio_only)
    if mode == 'none':
        return {'error': 'no_formats', 'title': info.get('title'), 'extractor': platform_name(info)}

    tmpdir = os.path.join(outdir, '.parts')
    os.makedirs(tmpdir, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)

    if mode == 'audio':
        fetch(url, afmt['format_id'], tmpdir)
        src = os.path.join(tmpdir, '%s.%s.%s' % (info['id'], afmt['format_id'], afmt.get('ext') or 'm4a'))
        ext = afmt.get('ext') or 'm4a'
        merged = None
    elif mode == 'muxed':
        fetch(url, afmt['format_id'], tmpdir)
        src = os.path.join(tmpdir, '%s.%s.%s' % (info['id'], afmt['format_id'], afmt.get('ext') or 'mp4'))
        ext = afmt.get('ext') or 'mp4'
        merged = None
    else:
        fetch(url, vfmt['format_id'], tmpdir)
        vsrc = os.path.join(tmpdir, '%s.%s.%s' % (info['id'], vfmt['format_id'], vfmt.get('ext') or 'mp4'))
        if afmt:
            fetch(url, afmt['format_id'], tmpdir)
            asrc = os.path.join(tmpdir, '%s.%s.%s' % (info['id'], afmt['format_id'], afmt.get('ext') or 'm4a'))
            merged = os.path.join(tmpdir, info['id'] + '.merged.mp4')
            mux_mp4.mux(vsrc, asrc, merged)
            src, ext = merged, 'mp4'
        else:
            src, ext = vsrc, vfmt.get('ext') or 'mp4'
            merged = None

    final = os.path.join(outdir, final_name(info, ext))
    if not os.path.exists(src):
        cands = [f for f in os.listdir(tmpdir) if f.startswith(str(info['id']))]
        if not cands:
            return {'error': 'download_missing', 'title': info.get('title')}
        src = os.path.join(tmpdir, sorted(cands)[-1])
    os.replace(src, final)

    chk = mp4check.check(final) if final.lower().endswith(('.mp4', '.m4a')) else {'skipped': True}
    for f in os.listdir(tmpdir):
        try:
            os.remove(os.path.join(tmpdir, f))
        except OSError:
            pass
    return {
        'title': info.get('title'),
        'author': info.get('uploader') or info.get('channel'),
        'date': info.get('upload_date'),
        'id': info.get('id'),
        'platform': platform_name(info),
        'mode': mode,
        'height': (vfmt or afmt or {}).get('height'),
        'duration_s': info.get('duration'),
        'file': os.path.basename(final),
        'size': os.path.getsize(final),
        'check': chk,
    }


def main(argv):
    args = [a for a in argv[1:] if not a.startswith('--')]
    if not args:
        print(__doc__)
        return 2
    outdir = 'outputs'
    max_h = 1080
    audio_only = '--audio-only' in argv
    for i, a in enumerate(argv):
        if a == '--out':
            outdir = argv[i + 1]
        if a == '--max-height':
            max_h = int(argv[i + 1])
    res = run(args[0], outdir, max_h, audio_only)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if 'error' not in res else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
