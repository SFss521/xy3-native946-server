"""聊天物品链接与分享：合并本机旧链接（按 inventory.id 直查）与线上分享快照。

一、本机旧链接（原 native946_chat_links）：
s_new_chat_item_string(110) -> c_new_chat_item_string(92)，
s_chat_item_string(107) -> c_chat_item_string(89)。

客户端点击聊天/留言里的物品链接时，item_links.ask_chat_item_string(item_id) 按
ScreenSize==2 且 DiffEquipShow==1 发 110（回 92，8 字段：item_info, item_desc,
item_record_id, equip_score, equip_diff_flag, equip_diff, equip_lingqi,
equip_carve），否则发 107（回 89，6 字段：item_info, item_desc, item_record_id,
equip_score, equip_lingqi, equip_carve）。之前服务端没有处理这两个上行，
客户端一直停在“正在请求”，所以除守护（走 727/684）外装备/道具都弹不出面板。

item_id 是 inventory.id，链接可能来自其他角色、也可能在仓库/当铺/摘星袋页面，
所以按 id 全局查 inventory，再用归属角色的 Progression 生成与 791 同源的
说明正文、装备评价与刻字数据。equip_diff_flag=0/equip_diff='' 让客户端跳过对比区，
equip_lingqi=-1 让客户端不画“灵气：”一行（show_item_links_info 仅在 0<=值 时显示）。

二、线上分享链接（Validated 946 chat hyperlinks and per-recipient, bounded
history of shared tooltips）：
s_public_chat(112) 里客户端 process_item_links 生成的链接表（如 [链接1:名称] 配对
{['1']='i145',} 或任务 t<cid>_<qid>）由 share() 校验后写入 native_chat_links 快照，
收件人点击时 s_chat_item_string(107/110/108) 从快照返回当时的道具说明；找不到快照时
回退到上面的 inventory 直查（兼容本机旧链接与守护/武器 s/w 令牌）。
"""
import json
import re
from pathlib import Path
from time import time
from native946_codec import packet, text_notice
from native946_role_systems import require

REQUESTS = frozenset((107, 110))
WRITES = frozenset()

PACKET_FIELDS = {
    110: ('item_info', 'string', 'number', 'number', 'byte', 'string', 'number', 'carve_info'),
    107: ('item_info', 'string', 'number', 'number', 'number', 'carve_info'),
}

ENTRY = re.compile(r"\['([1-9][0-9]?)'\]='(i[1-9][0-9]{0,11}|t[1-9][0-9]{0,11}_[1-9][0-9]{0,11})',")
MARKER = re.compile(r'\[链接([1-9][0-9]?):([^\[\]]+)\]')
EMOTES = json.loads(Path(__file__).with_name('native946_chat_emotes.json').read_text('utf8'))
EMOTE_NAMES = {row['chinese'] for row in EMOTES.values()}
HISTORY = 128
LIFETIME = 7 * 86400


def progression_for(game, cid):
    """取得任意角色(pid=cid)的 Progression：自己/在线玩家直接复用，离线才新建。

    聊天物品链接与守护查看都可能指向其他玩家的资产，必须用归属角色的
    progression 读取，否则会被“守护/物品不属于当前角色”的归属校验拒绝。
    """
    if cid == game.progression.cid:
        return game.progression
    service = getattr(game, 'party_service', None)
    peer = service.online(cid) if service is not None else None
    if peer is not None and getattr(peer, 'progression', None) is not None:
        return peer.progression
    with game.progression.transaction(write=False) as db:
        row = db.execute('SELECT owner FROM characters WHERE id=?', (cid,)).fetchone()
    if row is None:
        raise ValueError('角色不存在。')
    from native946_progression import Progression
    return Progression(game.characters.database, row[0], cid)


def render_emote(game, text, targets):
    if not text.startswith('/'):
        return text
    words = text[1:].split()
    if not words or words[0] not in EMOTES:
        return text
    row = EMOTES[words[0]]
    actor = game.character['name']
    target = ''
    if len(words) == 1:
        form = 'toall'
    elif words[1:] in (['i'], ['me']):
        form = 'toself'
        target = actor
    elif len(words) == 3 and words[1] in ('u', 'you'):
        target = next((peer.character['name'] for peer in targets if peer.character['name'] == words[2]), '')
        require(target, '当前频道中没有这个动作目标。')
        form = 'toself' if target == actor else 'toplayer'
    else:
        return text
    return row[form].replace('$N', actor).replace('$n', target)


def report_action(game, reader):
    from native946_role_systems import state, save
    action = reader.take(1)[0]
    label = reader.string().decode('gb18030')
    reader.finish()
    require((action == 0 and label in EMOTE_NAMES) or (1 <= action <= 13 and not label), '未知的原版表情动作。')
    with game.progression.transaction() as db:
        cid = game.progression.cid
        counts = state(db, cid, 'chat_action_counts')
        key = label if action == 0 else str(action)
        counts[key] = counts.get(key, 0) + 1
        save(db, cid, 'chat_action_counts', counts)
    return None


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_chat_links(
        recipient INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        token TEXT NOT NULL,older BLOB NOT NULL,newer BLOB NOT NULL,created INTEGER NOT NULL,
        PRIMARY KEY(recipient,token))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_chat_links_age ON native_chat_links(recipient,created)')


def task_data(p, qid):
    _, groups = p.task_records()
    for group in groups.values():
        if isinstance(group, dict):
            row = group.get(qid) or group.get(str(qid))
            if row and row.get('n'):
                return row['n'], text_notice(row['n'] + '#r' + (row.get('t') or row.get('d') or row['n']))
    raise ValueError('当前角色没有这项可分享的任务。')


def share_form(raw):
    """链接表是否全部是线上分享令牌（i 道具 / t 任务）；s/w 等旧链接走原样透传。"""
    if isinstance(raw, str):
        raw = raw.encode('gb18030')
    if not raw or raw == b'{}':
        return False
    try:
        source = raw.decode('ascii')
    except UnicodeDecodeError:
        return False
    if not (source.startswith('{') and source.endswith('}')):
        return False
    pos = 1
    tokens = []
    while pos < len(source) - 1:
        match = ENTRY.match(source, pos)
        if not match:
            return False
        tokens.append(match[2])
        pos = match.end()
    return bool(tokens)


def share(game, db, text, raw, recipients):
    if raw in (b'', b'{}'):
        return text, ''
    require(len(raw) <= 1024, '分享链接过长。')
    require(raw.isascii(), '分享链接格式无效。')
    source = raw.decode('ascii')
    require(source.startswith('{') and source.endswith('}'), '分享链接格式无效。')
    pos = 1
    entries = {}
    while pos < len(source) - 1:
        match = ENTRY.match(source, pos)
        require(match and match[1] not in entries, '仅支持当前人物的物品或任务链接。')
        entries[match[1]] = match[2]
        pos = match.end()
    require(entries and {m[1] for m in MARKER.finditer(text)} == entries.keys(),
            '正文与分享链接不匹配。')
    p = game.progression
    seen = {}
    stamp = int(time())
    for token in set(entries.values()):
        if token.startswith('t'):
            who, qid = map(int, token[1:].split('_'))
            require(who == p.cid, '只能分享本人的任务。')
            name, older = task_data(p, qid)
            newer = older
        else:
            iid = int(token[1:])
            item = next((i for i in p.inventory_rows(db) if i['id'] == iid), None)
            require(item, '请选择自己物品栏中的道具。')
            info = p.item_records(db, [item])[0]
            older, newer = p.item_description(iid, chat_record=info)
            name = info['name']
        seen[token] = name.replace('[', '【').replace(']', '】')
        db.executemany('INSERT INTO native_chat_links VALUES(?,?,?,?,?) ON CONFLICT(recipient,token) DO UPDATE SET '
                       'older=excluded.older,newer=excluded.newer,created=excluded.created',
                       [(cid, token, older, newer, stamp) for cid in recipients])
    for cid in recipients:
        db.execute('DELETE FROM native_chat_links WHERE recipient=? AND (created<? OR token IN '
                   '(SELECT token FROM native_chat_links WHERE recipient=? ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET ?))',
                   (cid, stamp - LIFETIME, cid, HISTORY))
    canonical = '{' + ''.join("['" + index + "']='" + token + "'," for index, token in entries.items()) + '}'
    return MARKER.sub(lambda m: '[链接' + m[1] + ':' + seen[entries[m[1]]] + ']', text), canonical


def _shared_tooltip(p, mid, token):
    """收件人已保存的分享快照（107 取 older，110 取 newer）。"""
    try:
        with p.transaction(write=False) as db:
            row = db.execute('SELECT older,newer FROM native_chat_links WHERE recipient=? AND token=? AND created>=?',
                             (p.cid, token, int(time()) - LIFETIME)).fetchone()
    except Exception:
        return None
    if row:
        return bytes(row[int(mid == 110)])
    return None


def _inventory_tooltip(game, mid, item_id):
    item = None
    with game.progression.transaction(write=False) as db:
        row = db.execute('SELECT * FROM inventory WHERE id=?', (item_id,)).fetchone()
        if row is None:
            raise ValueError('该物品已不存在。')
        item = dict(row)
        from native946_inventory_locks import records as item_locks
        item.update(item_locks(db, int(item['character_id'])).get(item_id, dict(lock=0, lock_block_time=0)))
    progression = progression_for(game, int(item['character_id']))
    _, desc, score, carve = progression.item_detail(item_id, include_storage=True, include_pawn=True, item=item)
    meta = None
    item_type = item['type']
    from native946_progression import DATA, SANJIE_KIT_WIRE_ITEMS
    meta = DATA['items'].get(str(item_type))
    if item_type == 6052:
        try:
            from native946_progression import legacy_neidan
            with game.progression.transaction(write=False) as db:
                meta = legacy_neidan.item_metadata(db, item['id']) or meta
        except Exception:
            pass
    if meta is None:
        raise ValueError('该物品暂无说明。')
    wire_type, icon = SANJIE_KIT_WIRE_ITEMS.get(item_type, (item_type, meta.get('icon', 0)))
    from native946_jing_gems import TRADEABLE as JING_TRADEABLE
    from native946_trade import ITEM_TYPES as PLAIN_TRADEABLE
    from native946_temp_inventory import PAGE as TEMP_PAGE
    info = dict(id=item['id'], type=wire_type, page=item['page'], grid=item['slot'], amount=item['amount'],
                name=meta.get('name', ''), icon=icon,
                can_trade=int(item['page'] != TEMP_PAGE and
                              (item_type in JING_TRADEABLE or item_type in PLAIN_TRADEABLE)),
                lock=item.get('lock', 0), lock_block_time=item.get('lock_block_time', 0))
    if mid == 110:
        values = (info, desc, 0, score, 0, '', -1, carve)
    else:
        values = (info, desc, 0, score, -1, carve)
    return (packet(92 if mid == 110 else 89, PACKET_FIELDS[mid], values),)


def receive(game, mid, reader):
    p = game.progression
    owner = reader.integer() if mid == 108 else None
    item = reader.integer()
    reader.finish()
    if mid == 108:
        token = f't{owner}_{item}'
        with p.transaction(write=False) as db:
            row = db.execute('SELECT older,newer FROM native_chat_links WHERE recipient=? AND token=? AND created>=?',
                             (p.cid, token, int(time()) - LIFETIME)).fetchone()
            if row:
                return bytes(row[0])
            if owner == p.cid:
                return task_data(p, item)[1]
        raise ValueError('当前聊天记录中没有这条有效分享。')
    shared = _shared_tooltip(p, mid, f'i{item}')
    if shared is not None:
        return shared
    try:
        return _inventory_tooltip(game, mid, item)
    except (ValueError, KeyError):
        return (text_notice('该物品已不存在或暂时无法查看。'),)


class ChatLinks:
    def __init__(self, game):
        self.g = game
        self.database = game.characters.database

    def receive(self, mid, reader):
        if mid == 108:
            return receive(self.g, mid, reader)
        item_id = reader.integer()
        reader.finish()
        shared = _shared_tooltip(self.g.progression, mid, f'i{item_id}')
        if shared is not None:
            return shared
        try:
            return _inventory_tooltip(self.g, mid, item_id)
        except (ValueError, KeyError):
            return (text_notice('该物品已不存在或暂时无法查看。'),)

    def _progression(self, cid):
        return progression_for(self.g, cid)
