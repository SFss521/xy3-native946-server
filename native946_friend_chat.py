"""好友私聊（同服）：s_private_chat(111) 上行 → c_private_chat(94) 下发。

客户端 `for_caller.s_private_chat(channel, target_id, msg, item_links)`：
channel 固定为 PRIVATE_CHANNEL(1)，target_id 才是私聊对象角色 id。
c_private_chat(94) 在客户端聊天面板里按 target_id 归档会话，字段共 11 个：
(channel, id, name, target_id, target_name, msg, ItemLinks, showid, isniceid, jing, match_space)。
之前把 channel 误当成 target_id，又把私聊会话号误写成 ALLIANCE_CHANNEL(5)，
导致消息只闪好友图标、点开好友栏却看不到内容。

离线消息落 native_friend_chat，目标登录时补发最近若干条并标记已送达。
"""
from native946_codec import packet, public_chat_packet

REQUESTS = frozenset({111})
MAX_LEN = 512
KEEP_PER_TARGET = 500
REPLAY_LIMIT = 20


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_friend_chat (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        target_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        links TEXT NOT NULL DEFAULT '',
        created INTEGER NOT NULL DEFAULT 0,
        delivered INTEGER NOT NULL DEFAULT 0 CHECK(delivered IN (0,1)))''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_friend_chat)')}
    if 'links' not in columns:
        db.execute("ALTER TABLE native_friend_chat ADD COLUMN links TEXT NOT NULL DEFAULT ''")
    db.execute('CREATE INDEX IF NOT EXISTS native_friend_chat_pending ON native_friend_chat(target_id, delivered, id)')


def clean_text(raw):
    try:
        text = raw.decode('gb18030')
    except UnicodeDecodeError:
        raise ValueError('聊天内容编码不正确。')
    text = text.strip()
    if not text or len(raw) > MAX_LEN:
        raise ValueError('聊天内容为空或过长。')
    if any(not char.isprintable() for char in text):
        raise ValueError('聊天内容包含不可见字符。')
    return text


def clean_links(raw):
    """客户端 process_item_links 生成的链接表原样透传（默认空表 "{}"）。

    格式形如 `{['1']='s100014',}`，与正文里的 `[链接1:名称]` 占位符配对；
    私聊/公聊都要把原始字符串放进下行包的 item_links 字段，客户端才能渲染链接。
    """
    raw = raw.encode('gb18030') if isinstance(raw, str) else bytes(raw or b'')
    if raw in (b'', b'{}'):
        return ''
    if not (len(raw) <= 2048 and raw.startswith(b'{') and raw.endswith(b'}')
            and all(byte >= 32 and byte != 127 for byte in raw)):
        raise ValueError('聊天物品链接格式无效。')
    try:
        text = raw.decode('gb18030')
    except UnicodeDecodeError:
        raise ValueError('聊天物品链接编码不正确。')
    # 客户端 process_item_links 生成的是 {['1']='s100014',} 形式的 Lua 表；
    # 每个键必须是 ['序号']，值必须是 ='...'，否则不是可渲染的链接表。
    import re
    if not re.fullmatch(r"\{\s*(?:\['\d+'\]\s*=\s*'[^']*'\s*,?\s*)+\}", text):
        raise ValueError('聊天物品链接格式无效。')
    return text


def _sender_profile(db, cid):
    """聊天行需要的头像、头像框、靓号与境界天数。"""
    from native946_fashion_shop import current_frame
    from native946_mall_portraits import current as portrait
    from native946_nice_ids import identity
    from native946_role_growth import jing as realm

    row = db.execute('SELECT id,name,role_id FROM characters WHERE id=?', (cid,)).fetchone()
    head = portrait(db, cid) or row['role_id']
    return dict(row, icon=head, frame=current_frame(db, cid),
                showid=identity(db, cid)['showid'], jing=realm(db, cid)['level'] * 10)


# 客户端 946 `chat_const` 全局常量：1=私聊、2=当前、3=帮派、4=队伍、5=联盟、
# 6=谣言、7=世界、8=系统、9=消息、10=门派、11=全部、12=同服、13=GM、
# 14=跨服、15=本服、16=无帮派、17=队伍平台（bin_script.wdf@0xE2834 实测）。
PRIVATE_CHANNEL = 1


def private_chat_packet(db, sender_id, target_id, text, links=''):
    """c_private_chat(94)：发给目标聊天窗口的私聊行（11 字段实测）。"""
    from native946_codec import packet as native_packet
    sender = _sender_profile(db, sender_id)
    target = db.execute('SELECT name FROM characters WHERE id=?', (target_id,)).fetchone()
    target_name = target['name'] if target else ''
    showid = sender['showid']
    return native_packet(94, ['number', 'number', 'string', 'number', 'string',
                              'string', 'string', 'number', 'byte', 'number', 'number'],
                         [PRIVATE_CHANNEL, sender_id, sender['name'], target_id,
                          target_name, text, links or '{}', showid,
                          int(showid != 0 and showid != sender_id), sender['jing'], 0])


def line_packets(db, sender_id, text, *, channel=None, links=''):
    """一条私聊在客户端聊天窗口里的聊天行（c_public_chat 95）。

    c_private_chat(94) 实测字段与客户端不符（客户端报 index=3 read length is 0），
    因此先只发聊天行：channel 用私聊频道号，头像/名字/正文取发送者。
    """
    sender = _sender_profile(db, sender_id)
    line = public_chat_packet(PRIVATE_CHANNEL if channel is None else channel, sender_id,
                              sender['name'], text,
                              icon=sender['icon'], frame=0, showid=sender['showid'],
                              icon_frame=sender['frame'], jing=sender['jing'],
                              links=links)
    return (line,)


class FriendChat:
    def __init__(self, game):
        self.game = game
        self.cid = game.character['id']
        self.service = game.party_service

    def receive(self, mid, reader):
        if mid != 111:
            raise ValueError('未知的好友聊天请求。')
        channel = reader.integer()
        target_id = reader.integer()
        text = clean_text(reader.string())
        links = clean_links(reader.string())
        reader.finish()
        if channel != PRIVATE_CHANNEL:
            raise ValueError('私聊频道不正确。')
        return self.send(target_id, text, links)

    def send(self, target_id, text, links=''):
        target_id = int(target_id)
        if target_id == self.cid:
            raise ValueError('不能给自己发私聊。')
        with self.game.progression.transaction() as db:
            schema(db)
            target = db.execute('SELECT id FROM characters WHERE id=?', (target_id,)).fetchone()
            if target is None:
                raise ValueError('没有找到该角色。')
            blocked = db.execute('SELECT group_id FROM native_contacts WHERE character_id=? AND target_id=? AND group_id=?',
                                 (target_id, self.cid, 2)).fetchone()
            if blocked is not None:
                raise ValueError('对方已把你加入屏蔽名单。')
            db.execute('INSERT INTO native_friend_chat(sender_id,target_id,text,links,created,delivered) '
                       'VALUES(?,?,?,?,?,0)', (self.cid, target_id, text, links or '', int(__import__('time').time())))
            db.execute('DELETE FROM native_friend_chat WHERE target_id=? AND id<=?',
                       (target_id, db.execute('SELECT MAX(id) FROM native_friend_chat WHERE target_id=?',
                                              (target_id,)).fetchone()[0] - KEEP_PER_TARGET))
            packets = (private_chat_packet(db, self.cid, target_id, text, links),)
        receiver = self.service.online(target_id)
        if receiver is not None:
            self.service.enqueue(receiver, *packets)
            with self.game.progression.transaction() as db:
                db.execute('UPDATE native_friend_chat SET delivered=1 WHERE target_id=? AND delivered=0', (target_id,))
        # 客户端发送私聊后不本地回显，把同一条 94 回给发言者，聊天窗口按
        # target_id 归档到与对方的会话（而不是只闪好友图标）。
        return packets


def pending_packets(game):
    """登录补发离线私聊：最近的未送达消息逐条下发，并标记为已送达。"""
    cid = game.character['id']
    with game.progression.transaction() as db:
        schema(db)
        rows = db.execute('SELECT id,sender_id,text,links FROM native_friend_chat '
                          'WHERE target_id=? AND delivered=0 ORDER BY id DESC LIMIT ?',
                          (cid, REPLAY_LIMIT)).fetchall()
        if not rows:
            return ()
        packets = []
        for row in reversed(rows):
            packets.append(private_chat_packet(db, row['sender_id'], cid, row['text'], row['links']))
        db.execute('UPDATE native_friend_chat SET delivered=1 WHERE target_id=? AND delivered=0', (cid,))
    return tuple(packets)