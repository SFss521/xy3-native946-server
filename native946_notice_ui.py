"""Height-aware stacking for the pinned native 946 rich-text MessageBox."""
from hashlib import sha256
from pathlib import Path

from native946_battle_ui import PrototypeReader, append_archive_chunk, archive_rows, replace_callback, word

NOTICE_BOX_KEY = 0x3aa8c131
NOTICE_BOX_SHA256 = 'b6c0aa91d7c08bf3395be14c2dd7b70c3ff7125913e5837fc5e97aa4deba63f3'
NOTICE_LAYOUT_SHA256 = '5cfdbc4666e14c835cba65fc899b6ef37d1597ec11bc8f8bcd4755ebc9443243'


def patch_notice_layout(blob):
    _, at, size, _ = next(row for row in archive_rows(blob)[2] if row[0] == NOTICE_BOX_KEY)
    raw = blob[at:at + size]
    mask = raw[0] ^ 27
    decoded = bytes(v ^ mask for v in raw)
    compiled = Path(__file__).with_name('native946_notice_layout.luac').read_bytes()
    if sha256(decoded).hexdigest() != NOTICE_BOX_SHA256 or sha256(compiled).hexdigest() != NOTICE_LAYOUT_SHA256:
        raise ValueError('客户端消息浮窗回调的校验不一致。')
    original = PrototypeReader(decoded).prototype()['children'][0]
    replacement = PrototypeReader(compiled).prototype()['children'][0]['children'][0]
    if ((replacement['params'], replacement['upvalues'], len(replacement['children'])) != (1, 2, 1)
            or replacement['children'][0]['upvalues'] != original['children'][0]['upvalues']):
        raise ValueError('客户端消息浮窗回调的闭包不兼容。')
    updated = replace_callback(decoded, original,
                               [word(op, a, b, c) for _, op, a, b, c in replacement['code']],
                               replacement['constants'], max_stack=replacement['max_stack'])
    return append_archive_chunk(blob, NOTICE_BOX_KEY, bytes(v ^ mask for v in updated))
