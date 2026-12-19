"""Small in-world requests with contracts in the 946 client registry."""
import json
from hashlib import sha256
from pathlib import Path
from time import time

from native946_codec import packet


NOTICE_FILE = Path(__file__).with_name('native946_system_notices.json')
REQUESTS = {106, 909, 1154, 1345, 1363, 1364, 1365, 2320, 3205, 5420, 5459, 1406, 2955, 2956, 3459, 3631, 4585}
MEMORY_ONLY = REQUESTS - {2320}


def client_address_report(reader):
    from ipaddress import ip_address
    raw = (reader.string(), reader.string())
    reader.finish()
    for value, version in zip(raw, (4, 6)):
        if value and (len(value) > 64 or ip_address(value.decode('ascii')).version != version):
            raise ValueError('客户端地址报告格式无效。')
    return {'ipv4_present': bool(raw[0]), 'ipv6_present': bool(raw[1])}


def notices():
    try:
        rows = json.loads(NOTICE_FILE.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        rows = []
    if not isinstance(rows, list) or len(rows) > 254:
        raise ValueError('系统公告列表格式有误。')
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or type(row.get('id')) is not int or not 0 < row['id'] < 2**40
                or row['id'] in seen or not isinstance(row.get('msg'), str) or not row['msg'].strip()
                or len(row['msg'].encode('gb18030')) >= 32768):
            raise ValueError('系统公告的编号或正文有误。')
        seen.add(row['id'])
    reply = packet(101, [('array', 'notice_info')], [rows])
    if len(reply) >= 32768:
        raise ValueError('系统公告超过单次回包长度。')
    return reply


def mount_tip(game):
    from native946_mall_uses import DATA
    from native946_mount_growth import NAMES
    from native946_mount_stunts import load_controls

    pet = game.summons.active()
    text = ''
    if pet:
        with game.progression.transaction(write=False) as db:
            link = load_controls(db, game.progression.cid).get(pet['id'])
        if link:
            mount = DATA['mounts'][link['mount'] - 1]['name']
            rune = NAMES.get(link['direction'])
            text = '#r管制坐骑：' + mount + ('（' + rune + '）' if rune else '')
    return packet(2282, ['string'], [text])


def receive(game, mid, reader):
    if mid == 4585:
        game.last_event = dict(action='client_address_report', **client_address_report(reader))
        return None
    if mid == 1406:
        old_ui, gdi = reader.take(2)
        x, y = reader.integer(), reader.integer()
        reader.finish()
        if old_ui not in (0, 1) or gdi not in (0, 1):
            raise ValueError('客户端显示模式无效。')
        game.last_event = dict(action='client_display_report', old_ui=old_ui, gdi=gdi, chat_x=x, chat_y=y)
        return None
    if mid in (2955, 2956):
        tag = reader.integer() if mid == 2955 else None
        name = reader.string()
        reader.finish()
        game.last_event = dict(action='spirit_mail_click', tag=tag, name_bytes=len(name))
        return None
    if mid == 3459:
        panel = reader.integer()
        reader.finish()
        game.last_event = dict(action='guide_panel_visit', panel=panel)
        return None
    if mid == 3631:
        diagnostic = reader.string()
        reader.finish()
        game.last_event = dict(action='battle_client_traceback', size=len(diagnostic),
                               digest=sha256(diagnostic).hexdigest())
        return None
    if mid == 5420:
        channel=reader.integer()
        reader.finish()
        if channel<0:
            raise ValueError('下载渠道编号无效。')
        game.last_event={'action':'client_download_channel','channel':channel}
        return None
    if mid == 1363:
        count = reader.take(1)[0]
        for _ in range(count):
            reader.integer()
        reader.finish()
        game.last_event = {'action':'client_configuration_received','fields':count}
        return None
    if mid == 1365:
        # c_clientinfo -> native Lua builds one result string per requested type.
        types = reader.take(reader.take(1)[0])
        values = [reader.string() for _ in range(reader.take(1)[0])]
        reader.finish()
        if len(types) != len(values):
            raise ValueError('客户端诊断返回的项目与结果数量不一致。')
        game.last_event = {'action': 'client_info_report', 'fields':
                           [{'type': kind, 'bytes': len(value)} for kind, value in zip(types, values)]}
        return None
    if mid == 5459:
        info, directory, device_id = reader.string(), reader.string(), reader.string()
        reader.finish()
        game.last_event = {'action': 'client_device_report', 'info_bytes': len(info),
                           'has_directory': bool(directory), 'has_device_id': bool(device_id)}
        return None
    if mid == 1364:
        category, content = reader.string(), reader.string()
        reader.finish()
        # Some diagnostics carry payment or account parameters. Index repeated
        # failures without copying those parameters into persistent records.
        label = category.decode('gb18030', errors='replace')
        game.last_event = {'action': 'client_diagnostic', 'category': label[:64] if label.isidentifier() else 'other',
                           'content_bytes': len(content), 'digest': sha256(content).hexdigest()}
        return None
    if mid == 1345:
        reader.integer()  # Client's last estimated offset; the reply is absolute time.
        reader.finish()
        return packet(1317, ['number'], [int(time())])
    if mid == 909:
        sample = reader.integer()
        reader.finish()
        game.last_event = {'action': 'client_life_report', 'sample': sample}
        return None
    if mid == 1154:
        button = reader.integer()
        reader.finish()
        game.last_event = {'action': 'advertisement_closed', 'button_type': button}
        return None
    if mid == 3205:
        tag = reader.string().decode('gb18030')
        reader.finish()
        game.last_event = {'action': 'exit_prompt_clicked', 'tag': tag}
        return None
    reader.finish()
    if mid == 106:
        return notices()
    if mid == 2320:
        return mount_tip(game)
    raise ValueError('未知的客户端请求。')
