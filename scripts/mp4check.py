#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MP4 结构校验（无 ffprobe 时的替代）：可播放性、时长、轨道、分片对齐。"""
import json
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


def check(path):
    data = open(path, 'rb').read()
    res = {'path': path, 'size': len(data)}
    tops = list(iter_boxes(data, 0, len(data)))
    res['ftyp'] = data[4:12].decode('latin1', 'ignore')
    kinds = [t for t, _, _, _ in tops]
    res['boxes'] = sorted(set(kinds))
    res['fragmented'] = 'moof' in kinds
    res['mdat_count'] = kinds.count('mdat')
    res['moof_count'] = kinds.count('moof')

    tracks = []
    track_ids = []
    fragment_track_ids = []
    mdat_ranges = [(o + h, o + s) for t, o, s, h in tops if t == 'mdat']
    offsets_ok = True
    checked = 0

    for t, o, s, h in tops:
        if t != 'moov':
            continue
        for t2, o2, s2, h2 in iter_boxes(data, o + h, o + s):
            if t2 == 'mvhd':
                ver = data[o2 + h2]
                if ver == 0:
                    ts, dur = struct.unpack('>II', data[o2 + h2 + 12:o2 + h2 + 20])
                else:
                    ts, dur = struct.unpack('>IQ', data[o2 + h2 + 20:o2 + h2 + 32])
                res['duration_s'] = round(dur / ts, 2) if ts else 0
                movie_ts = ts or 1000
            if t2 == 'mvex':
                # 碎片化 MP4：mvhd 常常是 0，真实时长在 mehd
                for t3, o3, s3, h3 in iter_boxes(data, o2 + h2, o2 + s2):
                    if t3 != 'mehd':
                        continue
                    ver = data[o3 + h3]
                    frag = (struct.unpack('>I', data[o3 + h3 + 4:o3 + h3 + 8])[0] if ver == 0
                            else struct.unpack('>Q', data[o3 + h3 + 4:o3 + h3 + 12])[0])
                    if frag and not res.get('duration_s'):
                        res['duration_s'] = round(frag / (locals().get('movie_ts') or 1000), 2)
            if t2 != 'trak':
                continue
            info = {'handler': None, 'track_id': None, 'chunks': 0, 'first_offset': None, 'last_end': None}
            for t3, o3, s3, h3 in iter_boxes(data, o2 + h2, o2 + s2):
                if t3 == 'tkhd':
                    version = data[o3 + h3]
                    pos = o3 + h3 + (20 if version == 1 else 12)
                    info['track_id'] = struct.unpack('>I', data[pos:pos + 4])[0]
                    track_ids.append(info['track_id'])
                if t3 != 'mdia':
                    continue
                for t4, o4, s4, h4 in iter_boxes(data, o3 + h3, o3 + s3):
                    if t4 == 'hdlr':
                        info['handler'] = data[o4 + h4 + 8:o4 + h4 + 12].decode('latin1', 'ignore')
                    if t4 != 'minf':
                        continue
                    for t5, o5, s5, h5 in iter_boxes(data, o4 + h4, o4 + s4):
                        if t5 != 'stbl':
                            continue
                        offs, sizes = [], []
                        for t6, o6, s6, h6 in iter_boxes(data, o5 + h5, o5 + s5):
                            if t6 == 'stco':
                                n = struct.unpack('>I', data[o6 + h6 + 4:o6 + h6 + 8])[0]
                                offs = list(struct.unpack('>%dI' % n, data[o6 + h6 + 8:o6 + h6 + 8 + 4 * n]))
                            elif t6 == 'co64':
                                n = struct.unpack('>I', data[o6 + h6 + 4:o6 + h6 + 8])[0]
                                offs = list(struct.unpack('>%dQ' % n, data[o6 + h6 + 8:o6 + h6 + 8 + 8 * n]))
                            elif t6 == 'stsz':
                                cnt = struct.unpack('>I', data[o6 + h6 + 8:o6 + h6 + 12])[0]
                                if cnt:
                                    sizes = list(struct.unpack('>%dI' % cnt,
                                                               data[o6 + h6 + 12:o6 + h6 + 12 + 4 * cnt]))
                        if offs:
                            info['chunks'] = len(offs)
                            info['first_offset'] = offs[0]
                            info['last_end'] = offs[-1] + (sizes[-1] if sizes else 0)
                            ok = all(any(a <= x < b for a, b in mdat_ranges) for x in offs)
                            offsets_ok = offsets_ok and ok
            tracks.append(info)
    res['tracks'] = tracks
    res['mdat_ranges'] = len(mdat_ranges)

    # 分片轨道 ID 必须与 moov 中轨道一一对应，否则播放器可能无声。
    for t, o, s, h in tops:
        if t != 'moof':
            continue
        for t2, o2, s2, h2 in iter_boxes(data, o + h, o + s):
            if t2 != 'traf':
                continue
            for t3, o3, s3, h3 in iter_boxes(data, o2 + h2, o2 + s2):
                if t3 == 'tfhd':
                    fragment_track_ids.append(struct.unpack('>I', data[o3 + h3 + 4:o3 + h3 + 8])[0])
    track_ids_ok = (len(set(track_ids)) == len(track_ids)
                    and (not fragment_track_ids or set(fragment_track_ids) == set(track_ids)))
    res['track_ids'] = track_ids
    res['fragment_track_ids'] = sorted(set(fragment_track_ids))
    res['track_ids_ok'] = track_ids_ok

    # 分片对齐：moof 的 trun data_offset 应指向紧随其后的 mdat 负载
    frag_checked = frag_bad = 0
    if res['fragmented']:
        for i, (t, o, s, h) in enumerate(tops):
            if t != 'moof':
                continue
            nxt = tops[i + 1] if i + 1 < len(tops) else None
            for t2, o2, s2, h2 in iter_boxes(data, o + h, o + s):
                if t2 != 'traf':
                    continue
                for t3, o3, s3, h3 in iter_boxes(data, o2 + h2, o2 + s2):
                    if t3 != 'trun':
                        continue
                    delta = struct.unpack('>i', data[o3 + h3 + 8:o3 + h3 + 12])[0]
                    frag_checked += 1
                    if not (nxt and nxt[0] == 'mdat' and o + delta == nxt[1] + nxt[3]):
                        frag_bad += 1
    res['fragments_checked'] = frag_checked
    res['fragments_bad'] = frag_bad
    res['offsets_ok'] = offsets_ok and frag_bad == 0

    handlers = [x['handler'] for x in tracks]
    res['valid'] = (res['ftyp'].startswith('ftyp') and 'moov' in kinds and res['mdat_count'] > 0)
    res['handlers'] = handlers
    res['playable'] = bool(res['valid'] and res['offsets_ok'] and res['track_ids_ok']
                           and handlers and res.get('duration_s', 0) > 0)
    return res


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    print(json.dumps(check(sys.argv[1]), ensure_ascii=False, indent=2))
