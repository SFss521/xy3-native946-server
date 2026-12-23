"""Same-server player mail carried by the 946 friend-message interface."""
from time import time

from native946_codec import packet, text_notice
from native946_friends import BLOCKED, NORMAL, CUSTOM_GROUPS
from native946_storage import transaction


from native946_reward_mail import REQUESTS as REWARD_REQUESTS

# s_private_chat(111) 属于好友私聊（native946_friend_chat），不在此处认领：
# 邮件模块若抢先处理 111，会绕过离线消息落库与 ItemLinks 透传。
REQUESTS = frozenset(range(926, 931)) | {1518,1519,1520} | REWARD_REQUESTS
NORMAL_MESSAGE = 1
AUTOMATIC_MESSAGE = 7


def schema(db):
    from native946_reward_mail import schema as reward_schema
    from native946_farm_settlement import schema as farm_periods_schema
    from native946_weekly_blessing import schema as weekly_blessing_schema
    weekly_blessing_schema(db)
    reward_schema(db)
    farm_periods_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_mail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        receiver INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        kind INTEGER NOT NULL,
        content TEXT NOT NULL,
        sent INTEGER NOT NULL,
        itemlink TEXT NOT NULL DEFAULT '',
        CHECK(sender <> receiver))''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_player_mail)')}
    if 'itemlink' not in columns:
        db.execute("ALTER TABLE native_player_mail ADD COLUMN itemlink TEXT NOT NULL DEFAULT ''")
    db.execute('''CREATE TABLE IF NOT EXISTS native_postbox_read (
        mail_id INTEGER PRIMARY KEY REFERENCES native_player_mail(id) ON DELETE CASCADE)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_player_mail_recipient ON native_player_mail(receiver,kind,sender,id)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_mail_preferences (
        character_id INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        auto_reply TEXT NOT NULL DEFAULT '',
        deny_group INTEGER NOT NULL DEFAULT 0 CHECK(deny_group IN (0,1)))''')


def notice(sender, kind=NORMAL_MESSAGE):
    return packet(924, ['number', 'number'], [kind, sender])


def preferences(db, cid):
    saved = db.execute('SELECT auto_reply, deny_group FROM native_player_mail_preferences WHERE character_id=?',
                       (cid,)).fetchone()
    return tuple(saved) if saved is not None else ('', 0)


def initial_packets(game):
    cid = game.character['id']
    from native946_farm_settlement import check
    rewards=check(game,login=True)
    with transaction(game.characters.database) as db:
        auto, deny = preferences(db, cid)
        pending = db.execute('SELECT kind,sender FROM native_player_mail WHERE receiver=? GROUP BY kind,sender ORDER BY min(id)',
                             (cid,)).fetchall()
        return (packet(922, ['number', 'string'], [int(bool(auto)), auto]),
                packet(923, ['number'], [deny]), *(notice(sender, kind) for kind, sender in pending),*rewards)


def message_text(raw):
    text = raw.decode('gb18030').strip()
    if not text or len(raw) > 1024 or any(not c.isprintable() and c != '\n' for c in text):
        raise ValueError('请填写有效的留言内容。')
    return text


def ensure_itemlink(db):
    """旧库升级：运行中的存档可能还没跑过新版 schema()。"""
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_player_mail)')}
    if columns and 'itemlink' not in columns:
        db.execute("ALTER TABLE native_player_mail ADD COLUMN itemlink TEXT NOT NULL DEFAULT ''")


def link_text(raw):
    """留言附带的物品/守护链接表（与私聊同一格式，如 `{['1']='i145',}`）。

    客户端 s_mail_send 第 4 个字段是原样的 item_links 字符串：正文里是
    `[链接1:名称]` 占位符，链接表记录占位符到 `i<物品id>` / `s<守护id>` 的
    对应关系。之前服务端一律拒绝非空链接（“请先移除留言里的物品链接。”），
    导致好友离线时无法发送装备/道具/守护。这里只做格式与长度校验并原样保存，
    收信方 c_mail_read 会把它放回 mail.itemlink，聊天框据此渲染可点击链接。
    """
    raw = raw.encode('gb18030') if isinstance(raw, str) else bytes(raw or b'')
    if raw in (b'', b'{}'):
        return ''
    if not (len(raw) <= 2048 and raw.startswith(b'{') and raw.endswith(b'}')
            and all(byte >= 32 and byte != 127 for byte in raw)):
        raise ValueError('留言物品链接格式无效。')
    try:
        return raw.decode('gb18030')
    except UnicodeDecodeError:
        raise ValueError('留言物品链接编码不正确。')


def blocked(db, receiver, sender):
    return db.execute('SELECT 1 FROM native_contacts WHERE character_id=? AND target_id=? AND group_id=?',
                      (receiver, sender, BLOCKED)).fetchone() is not None


class Mail:
    def __init__(self, service, game):
        self.service = service
        self.game = game
        self.cid = game.character['id']

    def private_chat(self, reader):
        from native946_nice_ids import identity
        from native946_role_growth import jing

        channel, recipient = reader.integer(), reader.integer()
        raw, links = reader.string(), reader.string()
        reader.finish()
        if channel != 1 or recipient == self.cid:
            raise ValueError('请选择其他玩家作为私聊对象。')
        if links not in (b'', b'{}') or b'#' in raw or len(raw) > 512:
            raise ValueError('当前私聊支持普通文字，最多 512 字节。')
        body = message_text(raw)
        peer = self.service.online(recipient)
        sender = self.service.online(self.cid)
        if peer is None or sender is None:
            raise ValueError('对方当前无法接收私聊。')
        with transaction(self.service.database) as db:
            if blocked(db, recipient, self.cid) or blocked(db, self.cid, recipient):
                raise ValueError('对方当前无法接收私聊。')
            display_id = identity(db, self.cid)['showid']
            realm = jing(db, self.cid)['level']
        reply = packet(94, ['number', 'number', 'string', 'number', 'string', 'string',
                            'string', 'number', 'byte', 'number', 'byte'],
                       [channel, self.cid, sender.character['name'], recipient, peer.character['name'],
                        body, '{}', display_id, int(display_id != self.cid), realm, 0])
        self.service.enqueue(peer, reply)
        return reply

    def postbox(self, mid, reader):
        if mid == 1519:
            reader.finish()
            with transaction(self.service.database) as db:
                rows = db.execute('''SELECT m.id,m.sent,c.name,c.role_id,r.mail_id FROM native_player_mail m
                    JOIN characters c ON c.id=m.sender LEFT JOIN native_postbox_read r ON r.mail_id=m.id
                    WHERE m.receiver=? ORDER BY m.id DESC LIMIT 254''', (self.cid,)).fetchall()
            self.game._postbox_slots = tuple(row['id'] for row in rows)
            letters = [dict(type=2,icon=row['role_id'],time=row['sent'],read=int(row['mail_id'] is not None),
                            title='来自'+row['name']+'的留言') for row in rows]
            return packet(1516,[('array','post_info')],[letters])
        slots = getattr(self.game,'_postbox_slots',())
        selected = list(reader.take(reader.take(1)[0])) if mid == 1518 else list(reader.take(1))
        reader.finish()
        if not selected or len(set(selected)) != len(selected) or any(not 1 <= i <= len(slots) for i in selected):
            raise ValueError('邮件列表已变化，请重新打开收件箱。')
        with transaction(self.service.database,write=True) as db:
            if mid == 1520:
                i=selected[0]
                row=db.execute('''SELECT m.content,m.sent,c.name FROM native_player_mail m
                    JOIN characters c ON c.id=m.sender WHERE m.receiver=? AND m.id=?''',(self.cid,slots[i-1])).fetchone()
                if not row:
                    raise ValueError('邮件已移除，请重新打开收件箱。')
                db.execute('INSERT OR IGNORE INTO native_postbox_read VALUES(?)',(slots[i-1],))
                return packet(1517,['byte','byte','string','string','number','string'],
                    [i,len(slots),row['name'],'来自'+row['name']+'的留言',row['sent'],row['content'].replace('#','＃')])
            for i in selected:
                removed=db.execute('DELETE FROM native_player_mail WHERE receiver=? AND id=?',(self.cid,slots[i-1]))
                if not removed.rowcount:
                    raise ValueError('选中的邮件已有变化，请重新打开收件箱。')
        # The old interface identifies letters by their position. Close its snapshot
        # after deleting so a repeated byte index can never select a different letter.
        self.game._postbox_slots=()
        return (packet(1183,['string'],['dlg_read_post']),packet(1183,['string'],['dlg_post_recv_list']),
                text_notice('选中的邮件已删除，可重新打开收件箱。'))

    def receive(self, mid, reader):
        if mid in REWARD_REQUESTS:
            from native946_reward_mail import receive
            return receive(self.game,mid,reader)
        if mid in (1518,1519,1520):
            return self.postbox(mid,reader)
        if mid == 111:
            return self.private_chat(reader)
        if mid == 926:
            enabled, raw = reader.integer(), reader.string()
            reader.finish()
            if enabled not in (0, 1):
                raise ValueError('自动回复状态无效。')
            text = message_text(raw) if enabled else ''
            with transaction(self.service.database, write=True) as db:
                db.execute('INSERT INTO native_player_mail_preferences(character_id,auto_reply) VALUES(?,?) '
                           'ON CONFLICT(character_id) DO UPDATE SET auto_reply=excluded.auto_reply', (self.cid, text))
            return (packet(922, ['number', 'string'], [enabled, text]),)
        if mid == 927:
            deny = reader.integer()
            reader.finish()
            if deny not in (0, 1):
                raise ValueError('群发留言设置无效。')
            with transaction(self.service.database, write=True) as db:
                db.execute('INSERT INTO native_player_mail_preferences(character_id,deny_group) VALUES(?,?) '
                           'ON CONFLICT(character_id) DO UPDATE SET deny_group=excluded.deny_group', (self.cid, deny))
            return (packet(923, ['number'], [deny]),)
        if mid == 929:
            kind, sender = reader.integer(), reader.integer()
            reader.finish()
            return self.read(kind, sender)

        group = None
        if mid == 928:
            group = reader.integer()
            if group != NORMAL and group not in CUSTOM_GROUPS:
                raise ValueError('请选择可群发留言的好友分组。')
            targets = ()
        else:
            targets = tuple(dict.fromkeys(reader.integer() for _ in range(reader.take(1)[0])))
        text, kind = message_text(reader.string()), reader.integer()
        links = reader.string() if mid == 930 else b''
        reader.finish()
        if kind != NORMAL_MESSAGE:
            raise ValueError('玩家只能发送普通留言。')
        return self.send(text, targets, group, link_text(links))

    def send(self, text, targets, group, links=''):
        now = int(time())
        delivered = []
        with transaction(self.service.database, write=True) as db:
            ensure_itemlink(db)
            if group is not None:
                targets = [row[0] for row in db.execute('SELECT target_id FROM native_contacts WHERE character_id=? AND group_id=?',
                                                        (self.cid, group))]
            for cid in targets:
                if cid == self.cid or not db.execute('SELECT 1 FROM characters WHERE id=?', (cid,)).fetchone():
                    continue
                auto, deny = preferences(db, cid)
                if blocked(db, cid, self.cid) or (group is not None and deny):
                    continue
                db.execute('INSERT INTO native_player_mail(sender,receiver,kind,content,sent,itemlink) VALUES(?,?,?,?,?,?)',
                           (self.cid, cid, NORMAL_MESSAGE, text, now, links))
                delivered.append((cid, self.cid, NORMAL_MESSAGE))
                if auto and group is None and not blocked(db, self.cid, cid):
                    db.execute('INSERT INTO native_player_mail(sender,receiver,kind,content,sent) VALUES(?,?,?,?,?)',
                               (cid, self.cid, AUTOMATIC_MESSAGE, auto, now))
                    delivered.append((self.cid, cid, AUTOMATIC_MESSAGE))
        if not delivered:
            raise ValueError('没有可接收这条留言的角色。')
        for receiver, sender, kind in delivered:
            game = self.service.online(receiver)
            if game is not None:
                self.service.enqueue(game, notice(sender, kind))
        recipients = sum(kind == NORMAL_MESSAGE for _, _, kind in delivered)
        return (text_notice(f'留言已发送给{recipients}位角色。'),)

    def read(self, kind, sender):
        with transaction(self.service.database, write=True) as db:
            ensure_itemlink(db)
            where = 'm.receiver=?'
            parameters = [self.cid]
            if kind != -1:
                where += ' AND m.kind=?'
                parameters.append(kind)
            if sender != -1:
                where += ' AND m.sender=?'
                parameters.append(sender)
            rows = db.execute('SELECT m.*,c.name FROM native_player_mail m JOIN characters c ON c.id=m.sender '
                              f'WHERE {where} ORDER BY m.id LIMIT 100', parameters).fetchall()
            db.executemany('DELETE FROM native_player_mail WHERE id=? AND receiver=?', ((row['id'], self.cid) for row in rows))
            pending = {(k, s) for k, s in db.execute('SELECT DISTINCT kind,sender FROM native_player_mail WHERE receiver=?',
                                                     (self.cid,))}
        replies = []
        for row in reversed(rows):
            key = row['kind'], row['sender']
            data = {'from': row['sender'], 'type': row['kind'], 'content': row['content'], 'name': row['name'],
                    'date': row['sent'], 'itemlink': row['itemlink'] or ''}
            replies.append(packet(925, ['number', 'mail'], [int(key in pending), data]))
            pending.add(key)
        return (*reversed(replies), packet(3563, [], []))
