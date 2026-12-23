"""守护凝神丹孔位资源核对：图标与特效取自 946 原生 ui 卷，不改写任何归档。

孔位条的渲染链在 bin_script 0x0110EE1D：控件是 UContainer 里的 URichText，
把 `MixPillStr` 的每个字符按客户端内置字符表换成 `#e%d` 富文本内联图标。
字符表（该 chunk 的常量表原样读出）是 `'0'→906, '1'→905, '2'→904,
'3'→903, '4'→902, '5'→901, '6'→900, '7'→899, '8'→898, '9'→897`，
URichText 再按 `emote/%d.tcp` 取图；串长之外的位置保持面板自带的“封”底图；
第 5/8/10 孔的字符大于 '1' 时再从 `module/守护凝神化生/effect1-3.tcp`
叠加 USprite 服用特效。

946 的界面资源分卷保存（ui.wdf + ui.wd1..7），客户端按卷叠加索引。
ui.wdf 里没有 emote/897-906 与三个 effect，它们在 ui.wd2 卷内、为原生美术，
所以这里只做只读核对，不再向 ui.wdf 写入任何补丁美术。
"""

from pathlib import Path
import struct

M = 0xffffffff


def _rol(x, n):
    return ((x << n) | (x >> (32 - n))) & M


def _mix(ecx, edi, ebx):
    s = ebx + edi
    edx = (s & M) | 0x02040801
    edx &= 0xBFEF7FDF
    prod = ecx * edx
    lo = prod & M
    hi = (prod >> 32) & M
    r = lo + hi + (1 if hi else 0)
    ecx_new = (r + (1 if r > M else 0)) & M
    s2 = ebx + ecx
    edx2 = (s2 & M) | 0x00804021
    edx2 &= 0x7DFEFBFF
    prod2 = edi * edx2
    lo2 = prod2 & M
    hi2 = (prod2 >> 32) & M
    s3 = hi2 + hi2
    r2 = lo2 + (s3 & M) + (1 if s3 > M else 0)
    eax = r2 & M
    if r2 > M:
        eax = (eax + 2) & M
    return ecx_new, eax


def path_hash(path):
    """客户端 WDF 资源路径哈希；中文路径按 GBK 字节逐字节小写。"""
    data = path.encode('gb18030') if isinstance(path, str) else path
    out = bytearray()
    for c in data:
        if 0x41 <= c <= 0x5A:
            c += 0x20
        elif c == 0x2F:
            c = 0x5C
        out.append(c)
    data = bytes(out) + b'\0' * 9
    esi = 0
    ebp = 0xF4FA8928
    ecx = 0x37A8470E
    edi = 0x7758B42B
    while True:
        ebx = 0x267B0B11
        ebp = _rol(ebp, 1)
        ebx ^= ebp
        eax = struct.unpack_from('<I', data, esi)[0]
        esi += 4
        if (eax & 0xff) == 0:
            break
        partial = False
        if (eax & 0xff00) == 0:
            eax &= 0xff
            partial = True
        elif (eax & 0xff0000) == 0:
            eax &= 0xffff
            partial = True
        elif (eax & 0xff000000) == 0:
            partial = True
        ecx ^= eax
        edi ^= eax
        ecx, edi = _mix(ecx, edi, ebx)
        if partial:
            ebx = 0x267B0B11
            ebp = _rol(ebp, 1)
            ebx ^= ebp
            break
    ecx ^= 0x9be74448
    edi ^= 0x9be74448
    ecx, edi = _mix(ecx, edi, ebx)
    ebx = 0x267B0B11
    ebp = _rol(ebp, 1)
    ebx ^= ebp
    ecx ^= 0x66f42c48
    edi ^= 0x66f42c48
    ecx2, edi2 = _mix(ecx, edi, ebx)
    return (edi2 ^ ecx2) & M


def _keystream():
    state = (0x78616e67 ^ 0x19790205) & M
    words = []
    eax = state
    for _ in range(0x1000):
        for _ in range(0x20):
            ebx = eax
            eax = (eax << 1) & M
            ebx &= 0xe7bd2160
            edx = ebx
            ebx = ((ebx & 0xff) << 24) | (((ebx >> 8) & 0xff) << 16) | \
                  (((ebx >> 16) & 0xff) << 8) | (ebx >> 24)
            ebx = (ebx & 0xffff0000) | ((ebx ^ edx) & 0xffff)
            r = ((ebx >> 8) & 0xff) ^ (ebx & 0xff)
            ebx = (ebx & 0xffffff00) | r
            if bin(r).count('1') & 1:
                eax = (eax + 1) & M
        words.append(eax)
    buf = bytearray()
    for word in words:
        buf += word.to_bytes(4, 'little')
    return bytes(buf[2 * i] for i in range(256))


KS = _keystream()

ROOT = Path(__file__).with_name('client-946')
VOLUME_NAMES = ['ui.wdf'] + ['ui.wd%d' % index for index in range(1, 8)]

# 客户端字符表：MixPillStr 的字符 -> emote 图标号（0x0110EE1D 常量表）。
DIGIT_ICONS = {str(digit): 906 - digit for digit in range(10)}
ICON_IDS = tuple(range(897, 907))
EFFECT_PATHS = ['module/守护凝神化生/effect%d.tcp' % index for index in (1, 2, 3)]


# ---------- 最小 SP 解码（核对卷内图标可解析） ----------

def _decode_sp(sp):
    if sp[:2] != b'SP':
        raise ValueError('不是 SP 精灵。')
    header_size = struct.unpack_from('<H', sp, 2)[0]
    dirs, frames, width, height = struct.unpack_from('<HHHH', sp, 4)
    base = max(header_size, 16)
    palette = []
    for index in range(256):
        color = struct.unpack_from('<H', sp, base + index * 2)[0]
        r = (color >> 11) & 0x1f
        g = (color >> 5) & 0x3f
        b = color & 0x1f
        palette.append((((r << 3) | (r >> 2)) & 0xff, ((g << 2) | (g >> 4)) & 0xff,
                        ((b << 3) | (b >> 2)) & 0xff))
    out = []
    for index in range(dirs * frames):
        position = struct.unpack_from('<i', sp, base + 512 + index * 4)[0]
        if position <= 0:
            out.append(None)
            continue
        start = position + 16
        iw, ih = struct.unpack_from('<ii', sp, start + 8)
        if iw <= 0 or ih <= 0 or iw * ih > 8000000:
            out.append(None)
            continue
        rgba = bytearray(iw * ih * 4)
        for row in range(ih):
            offset = struct.unpack_from('<i', sp, start + 16 + row * 4)[0]
            _decode_row(sp, start + offset, iw, rgba, row * iw, palette)
        out.append((bytes(rgba), iw, ih))
    return {'w': width, 'h': height, 'frames': out}


def _decode_row(sp, pos, width, rgba, base, palette):
    x = 0
    guard = 0
    while x < width:
        guard += 1
        if guard > width + 8 or pos >= len(sp):
            break
        c = sp[pos]
        pos += 1
        hi = c & 0xC0
        if hi == 0x00:
            if c & 0x20:
                index = sp[pos]
                pos += 1
                r, g, b = palette[index]
                a = ((c & 0x1f) << 3) | (c & 7)
                if x < width:
                    rgba[(base + x) * 4:(base + x) * 4 + 4] = bytes((r, g, b, a))
                x += 1
            elif c == 0:
                break
            else:
                count = c & 0x1f or 32
                a = ((sp[pos] & 0x1f) << 3) | (sp[pos] & 7)
                index = sp[pos + 1]
                pos += 2
                r, g, b = palette[index]
                for _ in range(count):
                    if x < width:
                        rgba[(base + x) * 4:(base + x) * 4 + 4] = bytes((r, g, b, a))
                    x += 1
        elif hi == 0x40:
            count = c & 0x3f or 64
            for _ in range(count):
                index = sp[pos]
                pos += 1
                r, g, b = palette[index]
                if x < width:
                    rgba[(base + x) * 4:(base + x) * 4 + 4] = bytes((r, g, b, 255))
                x += 1
        elif hi == 0x80:
            count = c & 0x3f or 64
            index = sp[pos]
            pos += 1
            r, g, b = palette[index]
            for _ in range(count):
                if x < width:
                    rgba[(base + x) * 4:(base + x) * 4 + 4] = bytes((r, g, b, 255))
                x += 1
        else:
            x += c & 0x3f or 64


# ---------- 原生卷检索 ----------

class Volume:
    """只读 ui 卷：先读末尾目录（每项 16 字节、按 KS 异或），再按需取单条资源。"""

    def __init__(self, path):
        self.path = Path(path)
        with self.path.open('rb') as handle:
            head = handle.read(12)
            self.magic = head[:4]
            if self.magic not in (b'XFDW', b'HFDW'):
                raise ValueError('不是客户端界面归档：' + self.path.name)
            count, index_offset = struct.unpack_from('<II', head, 4)
            handle.seek(index_offset)
            table = bytearray(handle.read(count * 16))
        for position in range(len(table)):
            table[position] ^= KS[position % 256]
        self.entries = {}
        for index in range(count):
            key, offset, size, _ = struct.unpack_from('<IIII', table, index * 16)
            self.entries.setdefault(key, (offset, size))

    def read(self, path):
        row = self.entries.get(path_hash(path))
        if row is None:
            return None
        with self.path.open('rb') as handle:
            handle.seek(row[0])
            return handle.read(row[1])


def open_volumes():
    return [Volume(ROOT / 'resource' / name) for name in VOLUME_NAMES]


def find_resource(path, archive_list=None):
    """按卷顺序查找资源，返回 (所在卷, 字节)；都没有时返回 (None, None)。"""
    for volume in archive_list or open_volumes():
        blob = volume.read(path)
        if blob is not None:
            return volume, blob
    return None, None


def _decode_checked(path, archive_list):
    volume, blob = find_resource(path, archive_list)
    if blob is None:
        raise ValueError('客户端 ui 卷缺少 ' + path)
    if not any(_decode_sp(blob)['frames']):
        raise ValueError('客户端 ' + path + ' 解码失败（' + volume.path.name + ' 卷）。')
    return volume.path.name


def verify_ui_icons():
    """核对 10 个孔位图标与 3 个服用特效都能在原生 ui 卷内解析并解码。"""
    archive_list = open_volumes()
    found = {}
    for icon in ICON_IDS:
        found['emote/%d.tcp' % icon] = _decode_checked('emote/%d.tcp' % icon, archive_list)
    for path in EFFECT_PATHS:
        found[path] = _decode_checked(path, archive_list)
    return found
