#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯 Python MP4 合流（替代 ffmpeg -c copy）。

设备沙箱禁用子进程，调不了 ffmpeg，所以这里自己把「视频轨文件 + 音频轨文件」
拼成一个双轨 MP4。两条路线：

1) 碎片化 MP4（fMP4，B站/YouTube 的 DASH 流基本都是）
   ftyp + moov(mvhd + trak×2 + mvex) + 视频分片(moof+mdat…) + 音频分片
   tfhd 为 default-base-is-moof 时偏移是相对的，直接拼接即可；sidx/free 丢掉。

2) 普通 MP4（moov 里带 stco/co64 绝对偏移）
   重建 moov 后按新的 mdat 位置整体平移 chunk offset。

用法:
  python mux_mp4.py <video.mp4> <audio.m4a|audio.mp4> <out.mp4>
"""
import os
import struct
import sys


def iter_boxes(buf, start, end):
    off = start
    while off + 8 <= end:
        size, typ = struct.unpack('>I4s', buf[off:off + 8])
        hdr = 8
        if size == 1:
            if off + 16 > end:
                return
            size = struct.unpack('>Q', buf[off + 8:off + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - off
        if size < hdr or off + size > end:
            return
        yield typ.decode('latin1', 'ignore'), off, size, hdr
        off += size


def parse(data):
    info = {'ftyp': b'', 'moov': None, 'mdats': [], 'rest': [], 'children': {}}
    in_moov = None
    for typ, off, size, hdr in iter_boxes(data, 0, len(data)):
        if typ == 'ftyp':
            if not info['ftyp']:
                info['ftyp'] = data[off:off + size]
            item = (off, size)
        elif typ == 'moov':
            info['moov'] = (off, size, hdr)
            info['children'] = {t: bytes(data[o:o + s]) for t, o, s, h in
                               iter_boxes(data, off + hdr, off + size)}
            continue
        if typ == 'mdat':
            info['mdats'].append((off, size, hdr))
        if info['moov'] is not None and typ not in ('free', 'sidx', 'moov', 'ftyp'):
            info['rest'].append((off, size, typ))
    return info


def is_fragmented(info):
    return 'mvex' in info['children']


def _box(typ, payload):
    return struct.pack('>I', len(payload) + 8) + typ.encode('latin1') + payload


def _fix_mvhd(mvhd, traks, seconds, fragment=False):
    mv = bytearray(mvhd)
    ver = mv[8]
    if ver == 0:
        mts = struct.unpack('>I', mv[20:24])[0] or 1000
        if seconds:
            struct.pack_into('>I', mv, 24, int(seconds * mts))
    else:
        mts = struct.unpack('>I', mv[28:32])[0] or 1000
        if seconds:
            struct.pack_into('>Q', mv, 32, int(seconds * mts))
    struct.pack_into('>I', mv, len(mv) - 4, traks + 1)
    return bytes(mv)


def _set_track_id_in_trak(trak, new_id):
    b = bytearray(trak)
    for top, root, size, h in iter_boxes(b, 0, len(b)):
        if top != 'trak':
            continue
        for t, o, box_size, bh in iter_boxes(b, root + h, root + size):
            if t != 'tkhd':
                continue
            version = b[o + bh]
            pos = o + bh + (20 if version == 1 else 12)
            struct.pack_into('>I', b, pos, new_id)
    return bytes(b)


def _track_id_scale(trak):
    tid, scale = None, None
    for top, root, size, h in iter_boxes(trak, 0, len(trak)):
        if top != 'trak':
            continue
        for t, o, box_size, bh in iter_boxes(trak, root + h, root + size):
            if t == 'tkhd':
                version = trak[o + bh]
                pos = o + bh + (20 if version == 1 else 12)
                tid = struct.unpack('>I', trak[pos:pos + 4])[0]
            elif t == 'mdia':
                for t2, o2, s2, h2 in iter_boxes(trak, o + bh, o + box_size):
                    if t2 == 'mdhd':
                        version = trak[o2 + h2]
                        pos = o2 + h2 + (20 if version == 1 else 12)
                        scale = struct.unpack('>I', trak[pos:pos + 4])[0]
    return tid, scale


def _fragment_time_and_patch(buf, moof_off, moof_size, audio=False, seq=None):
    b = bytearray(buf[moof_off:moof_off + moof_size])
    tfdt_value, track_id = 0, None
    for t, o, size, h in list(iter_boxes(b, 8, len(b))):
        if t == 'mfhd' and seq is not None:
            struct.pack_into('>I', b, o + h + 4, seq)
        if t != 'traf':
            continue
        for t2, o2, s2, h2 in list(iter_boxes(b, o + h, o + size)):
            if t2 == 'tfhd':
                old = struct.unpack('>I', b[o2 + h2 + 4:o2 + h2 + 8])[0]
                track_id = 2 if audio else old
                if audio:
                    struct.pack_into('>I', b, o2 + h2 + 4, 2)
            elif t2 == 'tfdt':
                version = b[o2 + h2]
                tfdt_value = (struct.unpack('>Q', b[o2 + h2 + 4:o2 + h2 + 12])[0]
                              if version else struct.unpack('>I', b[o2 + h2 + 4:o2 + h2 + 8])[0])
    return bytes(b), tfdt_value, track_id


def _mux_fragmented(v, a, vi, ai, out_path):
    mvhd = vi['children'].get('mvhd') or ai['children'].get('mvhd')
    v_trak = [vi['children'][k] for k in vi['children'] if k == 'trak']
    a_trak = [ai['children'][k] for k in ai['children'] if k == 'trak']
    if not v_trak or not a_trak:
        raise SystemExit('缺少 trak')

    # B站 DASH 音视频文件的 tkhd/trex/tfhd 轨道 ID 可能都从 1 开始，
    # 直接拼 moov 会让两条轨道冲突，播放器常只播视频而静音。强制音轨改为 ID=2。
    v_tid, v_scale = _track_id_scale(v_trak[0])
    a_tid, a_scale = _track_id_scale(a_trak[0])
    a_trak = [_set_track_id_in_trak(t, 2) for t in a_trak]

    mvex_v = vi['children'].get('mvex', b'')
    mvex_a = ai['children'].get('mvex', b'')
    mehd = b''
    trex_v, trex_a, other_mvex = [], [], []
    for src, is_audio in ((mvex_v, False), (mvex_a, True)):
        if not src:
            continue
        for t, o, size, h in iter_boxes(src, 8, len(src)):
            box = bytearray(src[o:o + size])
            if t == 'mehd':
                if not mehd:
                    mehd = bytes(box)
            elif t == 'trex':
                # trex 的 track_ID 位于 fullbox 之后
                struct.pack_into('>I', box, h + 4, 2 if is_audio else 1)
                (trex_a if is_audio else trex_v).append(bytes(box))
            else:
                other_mvex.append(bytes(box))

    # mehd 的 fragment_duration 以 mvhd timescale 计
    seconds = 0.0
    if mehd:
        ver = mehd[8]
        frag = (struct.unpack('>I', mehd[12:16])[0] if ver == 0
                else struct.unpack('>Q', mehd[12:20])[0])
        mts = struct.unpack('>I', mvhd[20:24])[0] or 1000
        seconds = frag / mts

    mvex = _box('mvex', mehd + b''.join(trex_v + trex_a + other_mvex)) if (mehd or trex_v or trex_a or other_mvex) else b''
    moov = _box('moov', _fix_mvhd(mvhd, len(v_trak) + len(a_trak), seconds)
                + b''.join(v_trak) + b''.join(a_trak) + mvex)

    # 提取每个 moof 与其紧邻 mdat，按解码时间交错写入；同时统一 mfhd 序号。
    fragments = []
    def collect(data, is_audio, scale):
        top = list(iter_boxes(data, 0, len(data)))
        for i, (typ, off, size, hdr) in enumerate(top):
            if typ != 'moof':
                continue
            if i + 1 >= len(top) or top[i + 1][0] != 'mdat':
                raise SystemExit('moof 后面没有 mdat，停止合流')
            _, mo, ms, mh = top[i + 1]
            patched, tfdt, tid = _fragment_time_and_patch(data, off, size, is_audio)
            ts = scale or 1000
            fragments.append((tfdt / ts, 0 if not is_audio else 1,
                              patched, bytes(data[mo:mo + ms]), is_audio))
    collect(v, False, v_scale)
    collect(a, True, a_scale)
    fragments.sort(key=lambda x: (x[0], x[1]))

    body = bytearray(vi['ftyp'] + moov)
    for seq, (_, _, moof, mdat, is_audio) in enumerate(fragments, 1):
        patched, _, _ = _fragment_time_and_patch(moof, 0, len(moof), is_audio, seq)
        body += patched
        body += mdat

    tmp = out_path + '.part'
    with open(tmp, 'wb') as f:
        f.write(body)
    os.replace(tmp, out_path)
    return {'out': out_path, 'size': len(body), 'mode': 'fragmented-interleaved',
            'traks': len(v_trak) + len(a_trak), 'fragments': len(fragments),
            'video_track_id': 1, 'audio_track_id': 2}


def _shift_offsets(buf, off, size, hdr, delta):
    for t, o, s, h in iter_boxes(buf, off + hdr, off + size):
        if t in ('stco', 'co64'):
            count = struct.unpack('>I', buf[o + h + 4:o + h + 8])[0]
            base = o + h + 8
            step = 4 if t == 'stco' else 8
            for i in range(count):
                p = base + i * step
                if t == 'stco':
                    val = struct.unpack('>I', buf[p:p + 4])[0] + delta
                    struct.pack_into('>I', buf, p, val)
                else:
                    val = struct.unpack('>Q', buf[p:p + 8])[0] + delta
                    struct.pack_into('>Q', buf, p, val)
        elif t in ('stbl', 'minf', 'mdia', 'dinf', 'edts'):
            _shift_offsets(buf, o, s, h, delta)


def _track_seconds(buf, trak_bytes):
    for t, o, s, h in iter_boxes(trak_bytes, 0, len(trak_bytes)):
        if t == 'mdia':
            for t2, o2, s2, h2 in iter_boxes(trak_bytes, o + h, o + s):
                if t2 == 'mdhd':
                    ver = trak_bytes[o2 + h2]
                    if ver == 0:
                        ts, dur = struct.unpack('>II', trak_bytes[o2 + h2 + 12:o2 + h2 + 20])
                    else:
                        ts, dur = struct.unpack('>IQ', trak_bytes[o2 + h2 + 20:o2 + h2 + 32])
                    return dur / ts if ts else 0
    return 0


def _mux_plain(v, a, vi, ai, out_path):
    mvhd = vi['children'].get('mvhd')
    v_trak = [bytearray(vi['children'][k]) for k in vi['children'] if k == 'trak']
    a_trak = [bytearray(ai['children'][k]) for k in ai['children'] if k == 'trak']
    if not mvhd or not v_trak or not a_trak:
        raise SystemExit('缺少 mvhd/trak')

    moov_size = 8 + len(mvhd) + sum(len(t) for t in v_trak + a_trak)
    start = len(vi['ftyp']) + moov_size
    delta_v = start - vi['mdats'][0][0] if vi['mdats'] else 0
    audio_start = start + sum(s for _, s, _ in vi['mdats'])
    delta_a = audio_start - ai['mdats'][0][0] if ai['mdats'] else 0

    for i, t in enumerate(v_trak + a_trak):
        _shift_offsets(t, 0, len(t), 8, delta_v if i < len(v_trak) else delta_a)

    seconds = max([_track_seconds(v, bytes(t)) for t in v_trak]
                  + [_track_seconds(a, bytes(t)) for t in a_trak])
    moov = _box('moov', _fix_mvhd(mvhd, len(v_trak) + len(a_trak), seconds)
                + b''.join(bytes(t) for t in v_trak + a_trak))

    out = bytearray(vi['ftyp']) + moov
    for off, size, hdr in vi['mdats']:
        out += v[off:off + size]
    for off, size, hdr in ai['mdats']:
        out += a[off:off + size]

    tmp = out_path + '.part'
    open(tmp, 'wb').write(out)
    os.replace(tmp, out_path)
    return {'out': out_path, 'size': len(out), 'mode': 'plain',
            'traks': len(v_trak) + len(a_trak), 'seconds': round(seconds, 2)}


def mux(video_path, audio_path, out_path):
    v = open(video_path, 'rb').read()
    a = open(audio_path, 'rb').read()
    vi, ai = parse(v), parse(a)
    if not vi['moov'] or not ai['moov']:
        raise SystemExit('输入文件缺少 moov')
    if is_fragmented(vi) and is_fragmented(ai):
        return _mux_fragmented(v, a, vi, ai, out_path)
    return _mux_plain(v, a, vi, ai, out_path)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    print(mux(sys.argv[1], sys.argv[2], sys.argv[3]))
