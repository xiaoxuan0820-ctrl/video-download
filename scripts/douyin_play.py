#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音官方播放通道下载（不碰签名/风控）。

拿到 video_id（形如 v0d00fg10000...）后，平台自身提供：
  https://aweme.snssdk.com/aweme/v1/play/?video_id=<vid>&ratio=1080p&line=0
该地址 302 到 CDN，返回 video/mp4，无水印。

用法:
  python douyin_play.py probe <vid|含vid的URL>
  python douyin_play.py download <vid|含vid的URL> [--title 标题] [--author 作者] [--out outputs] [--ratio 1080p]
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request

UA = ('Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36')
API = 'https://aweme.snssdk.com/aweme/v1/play/?video_id=%s&ratio=%s&line=0'
VID_RE = re.compile(r'(v[0-9a-z]{15,})')


def extract_vid(s):
    m = VID_RE.search(s or '')
    if not m:
        raise SystemExit('没找到 video_id（应形如 v0d00fg10000xxxx）')
    return m.group(1)


def head(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA,
                                              'Referer': 'https://www.douyin.com/',
                                              'Range': 'bytes=0-1023'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return {
            'status': r.status,
            'type': r.headers.get('Content-Type'),
            'range': r.headers.get('Content-Range'),
            'final_host': urllib.parse.urlparse(r.geturl()).netloc,
        }


def download(vid, ratio, outdir, title, author):
    url = API % (vid, ratio)
    req = urllib.request.Request(url, headers={'User-Agent': UA,
                                              'Referer': 'https://www.douyin.com/'})
    os.makedirs(outdir, exist_ok=True)
    name = '抖音_%s_%s_%s.mp4' % (author or 'unknown', title or vid, vid)
    name = re.sub(r'[\\/:*?"<>|\s]+', '', name)
    dest = os.path.join(outdir, name)
    tmp = dest + '.part'
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0)
        got = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
    os.replace(tmp, dest)
    res = {'file': dest, 'size': got, 'expected': total, 'ratio': ratio,
           'complete': (not total) or got == total}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import mp4check
        res['check'] = mp4check.check(dest)
    except Exception as e:
        res['check_error'] = str(e)[:120]
    return res


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, arg = argv[1], argv[2]
    ratio = '1080p'
    if '--ratio' in argv:
        ratio = argv[argv.index('--ratio') + 1]
    vid = extract_vid(arg)
    url = API % (vid, ratio)
    if cmd == 'probe':
        print(json.dumps({'vid': vid, 'url': url, **head(url)}, ensure_ascii=False, indent=2))
        return 0
    if cmd == 'download':
        title = argv[argv.index('--title') + 1] if '--title' in argv else ''
        author = argv[argv.index('--author') + 1] if '--author' in argv else ''
        outdir = argv[argv.index('--out') + 1] if '--out' in argv else 'outputs'
        res = download(vid, ratio, outdir, title, author)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res['complete'] and res.get('check', {}).get('playable', True) else 1
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
