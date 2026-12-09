#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""页面解析：小红书 __INITIAL_STATE__ 专用解析 + 通用视频地址嗅探。

联网抓页面交给 http_request（移动 UA），本脚本只做本地解析。

用法:
  python page_parse.py xhs <笔记页.html> [--json]
  python page_parse.py sniff <任意页面.html> [--json]
  python page_parse.py douyin <详情JSON> [--json]
"""
import json
import os
import re
import sys


def _balanced(text, start):
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def parse_state(html, key='__INITIAL_STATE__'):
    idx = html.find(key)
    if idx < 0:
        return None
    start = html.find('{', idx)
    if start < 0:
        return None
    raw = _balanced(html, start)
    if not raw:
        return None
    return json.loads(raw.replace('undefined', 'null'))


def is_login_wall(html):
    return '/login?redirectPath=' in html


# ---------------- 小红书 ----------------

BAD = r'[\\/:*?"<>|\r\n\t！？，。；：、]'


def xhs_note(html):
    st = parse_state(html)
    if not st:
        return None
    return ((st.get('noteData') or {}).get('data') or {}).get('noteData')


def xhs_streams(note):
    media = ((note.get('video') or {}).get('media') or {})
    out = []
    for codec, lst in (media.get('stream') or {}).items():
        for s in lst or []:
            s = dict(s)
            s['codec_key'] = codec
            out.append(s)
    return out


def xhs_best(note, prefer='h264'):
    streams = xhs_streams(note)
    if not streams:
        return None
    streams.sort(key=lambda s: (1 if s.get('codec_key') == prefer else 0,
                                (s.get('height') or 0) * (s.get('width') or 1),
                                s.get('avgBitrate') or 0), reverse=True)
    return streams[0]


def safe(t, n=None):
    t = re.sub(BAD, '', str(t or '')).strip().replace(' ', '')
    return (t[:n] if n else t) or 'untitled'


def xhs_name(note, ext='mp4'):
    import datetime
    ts = note.get('time') or 0
    date = datetime.datetime.fromtimestamp(ts / 1000).strftime('%Y%m%d') if ts else 'nodate'
    return '%s_%s_%s_%s_%s.%s' % ('小红书', safe((note.get('user') or {}).get('nickName')),
                                   date, safe(note.get('title'), 20),
                                   str(note.get('noteId'))[:8], ext)


def xhs_report(note, prefer='h264'):
    best = xhs_best(note, prefer)
    rows = [{'codec': s['codec_key'], 'desc': s.get('streamDesc'),
             'quality': s.get('qualityType'), 'w': s.get('width'), 'h': s.get('height'),
             'fps': s.get('fps'), 'bitrate': s.get('avgBitrate'), 'bytes': s.get('size'),
             'url': s.get('masterUrl'), 'backup': (s.get('backupUrls') or [])[:2]}
            for s in xhs_streams(note)]
    import datetime
    ts = note.get('time') or 0
    return {
        'title': note.get('title'),
        'author': (note.get('user') or {}).get('nickName'),
        'date': datetime.datetime.fromtimestamp(ts / 1000).strftime('%Y-%m-%d %H:%M') if ts else '',
        'noteId': note.get('noteId'),
        'type': note.get('type'),
        'duration_s': round(((note.get('video') or {}).get('capa') or {}).get('duration') or 0, 1),
        'images': [i.get('urlDefault') or (i.get('infoList') or [{}])[-1].get('url')
                   for i in (note.get('imageList') or [])],
        'streams': rows,
        'best_url': (best or {}).get('masterUrl'),
        'filename': xhs_name(note, (best or {}).get('format') or 'mp4') if best else None,
        'headers': {'Referer': 'https://www.xiaohongshu.com/', 'User-Agent': 'mobile'},
    }


# ---------------- 通用嗅探 ----------------

URL_RE = re.compile(r'https?://[^"\'\s<>(){}\[\]]{8,600}')
KEYS = ('masterUrl', 'play_addr', 'playAddr', 'url_list', 'playUrl', 'video_url',
        'videoUrl', 'main_url', 'base_url', 'src')
CTA = ('.mp4', '.m3u8', '.flv', 'video/tos', 'sns-video', 'play')


def flatten(html):
    """把页面里转义过的斜杠还原，方便统一抓链接。"""
    h = html.replace('\\u002F', '/').replace('\\u002f', '/').replace('\\/', '/')
    h = h.replace('\\u0026', '&').replace('\\u003D', '=').replace('\\u003d', '=')
    return h


def sniff(html):
    """从页面里捞候选视频地址：直链 mp4 / m3u8 / play_addr 之类。"""
    flat = flatten(html)
    found = []
    for key in KEYS:
        for m in re.finditer(r'"%s"\s*:\s*(\[[^\]]*\]|"[^"]+"|\{[^}]*\})' % key, flat):
            for u in URL_RE.findall(m.group(1)):
                found.append((u, key))
    for u in URL_RE.findall(flat):
        if any(c in u for c in CTA):
            found.append((u, 'raw'))
    seen, out = set(), []
    for u, src in found:
        u = u.rstrip('\\,;"\'')
        if u in seen or u.startswith('data:') or len(u) < 12:
            continue
        seen.add(u)
        kind = 'hls' if '.m3u8' in u else ('mp4' if '.mp4' in u else 'other')
        out.append({'url': u, 'from': src, 'kind': kind})
    out.sort(key=lambda x: ({'mp4': 0, 'hls': 1}.get(x['kind'], 2), -len(x['url'])))
    return {'login_wall': is_login_wall(html), 'candidates': out[:20]}


# ---------------- 抖音（用户自备浏览器抓取的公开详情 JSON） ----------------

def _dig(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def douyin_detail(obj):
    """从抖音 web detail JSON（用户自己在浏览器里抓到的）提取播放地址。

    支持 {"aweme_detail": {...}}、{"aweme_detail": {...}, "status_code": 0}、
    或直接传 {...} 结构。只读公开字段，不做签名/风控绕过。
    """
    node = obj
    if isinstance(obj, dict) and obj.get('aweme_detail'):
        node = obj['aweme_detail']
    elif isinstance(obj, list):
        node = obj[0] if obj else {}
    if not isinstance(node, dict) or not node.get('video'):
        return {'error': 'no_video_node'}

    video = node.get('video') or {}
    rates = []
    for b in (video.get('bit_rate') or []):
        pa = b.get('play_addr') or {}
        urls = pa.get('url_list') or []
        if not urls:
            continue
        rates.append({
            'gear': b.get('gear_name'),
            'bitrate': b.get('bit_rate'),
            'width': pa.get('width') or b.get('width'),
            'height': pa.get('height') or b.get('height'),
            'bytes': pa.get('data_size'),
            'url': urls[0],
        })
    if not rates:
        pa = video.get('play_addr') or {}
        for u in (pa.get('url_list') or [])[:1]:
            rates.append({'gear': 'default', 'bitrate': None, 'width': pa.get('width'),
                          'height': pa.get('height'), 'bytes': pa.get('data_size'), 'url': u})
    rates.sort(key=lambda x: (x['bitrate'] or 0), reverse=True)

    author = (_dig(node, 'author', 'nickname')
              or _dig(node, 'author', 'unique_id') or 'unknown')
    created = node.get('create_time') or 0
    import datetime
    date = datetime.datetime.fromtimestamp(created).strftime('%Y%m%d') if created else 'nodate'
    title = node.get('desc') or node.get('item_title') or ''
    best = rates[0] if rates else None
    name = '%s_%s_%s_%s_%s.%s' % ('抖音', safe(author), date, safe(title, 20),
                                  node.get('aweme_id') or 'unknown', 'mp4')
    return {
        'platform': '抖音',
        'title': title,
        'author': author,
        'date': date,
        'aweme_id': node.get('aweme_id'),
        'duration_s': round((node.get('duration') or 0) / 1000, 1),
        'streams': rates,
        'best_url': (best or {}).get('url'),
        'watermark_free': True,
        'filename': name if best else None,
        'headers': {'Referer': 'https://www.douyin.com/'},
    }


def _load_json(path):
    import json as _json
    return _json.load(open(path, encoding='utf-8'))


def _load(path):
    if not os.path.isfile(path):
        raise SystemExit('文件不存在: %s' % path)
    return open(path, encoding='utf-8', errors='ignore').read()


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, path = argv[1], argv[2]
    html = _load(path)
    as_json = '--json' in argv
    if cmd == 'xhs':
        note = xhs_note(html)
        if not note:
            print(json.dumps({'error': 'login_wall' if is_login_wall(html) else 'no_note_data',
                              'hint': '换 iPhone Safari 移动 UA 重抓页面'}, ensure_ascii=False))
            return 1
        rep = xhs_report(note, 'h265' if '--h265' in argv else 'h264')
        if as_json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print('标题: %s' % rep['title'])
            print('作者: %s ｜ 发布: %s ｜ noteId: %s ｜ 类型: %s' %
                  (rep['author'], rep['date'], rep['noteId'], rep['type']))
            print('时长: %ss ｜ 图片: %d 张' % (rep['duration_s'], len(rep['images'])))
            for r in rep['streams']:
                print('  %-4s %-16s %sx%s %sfps %skbps %sB' %
                      (r['codec'], r['desc'], r['w'], r['h'], r['fps'],
                       round((r['bitrate'] or 0) / 1000), r['bytes']))
            print('建议地址: %s' % rep['best_url'])
            print('建议文件名: %s' % rep['filename'])
        return 0
    if cmd == 'douyin':
        rep = douyin_detail(_load_json(path))
        if rep.get('error'):
            print(json.dumps(rep, ensure_ascii=False))
            return 1
        if as_json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print('标题: %s' % rep['title'])
            print('作者: %s ｜ 发布: %s ｜ awemeId: %s ｜ 时长: %ss' %
                  (rep['author'], rep['date'], rep['aweme_id'], rep['duration_s']))
            for r in rep['streams'][:6]:
                print('  %-10s %sx%s %skbps %sB' % (r['gear'], r['width'], r['height'],
                                                    round((r['bitrate'] or 0) / 1000), r['bytes']))
            print('建议地址: %s' % rep['best_url'])
            print('建议文件名: %s' % rep['filename'])
        return 0
    if cmd == 'sniff':
        rep = sniff(html)
        if as_json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print('登录墙: %s ｜ 候选: %d' % (rep['login_wall'], len(rep['candidates'])))
            for c in rep['candidates'][:10]:
                print('  %-6s %-10s %s' % (c['kind'], c['from'], c['url'][:120]))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
