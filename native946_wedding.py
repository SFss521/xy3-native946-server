"""Native fish-and-goose letters, vows, lock ceremony and consensual divorce."""
from time import monotonic, time
from native946_codec import packet, text_notice
from native946_lua_values import table

MATCHMAKER = 6753
DIVORCE_NPC = 1043
SCENE = 2081
LOCK, KEY, LETTER = 46116, 46117, 46126
MIN_GRADE = 1100  # Local eligibility for the native ceremony.
TOKEN_PRICE = 5000
REQUESTS = frozenset(range(2353, 2358))


def schema(db):
    from native946_wedding_banquet import schema as banquet_schema
    banquet_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_wedding_letters (
        item INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        sender INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        recipient INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        words TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1)''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_wedding_open_letter ON native_wedding_letters(sender,recipient) WHERE active=1')
    db.execute('''CREATE TABLE IF NOT EXISTS native_wedding_engagement (
        male INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        female INTEGER NOT NULL UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        started INTEGER NOT NULL DEFAULT 0, vows INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_wedding_divorce_consent (
        cid INTEGER PRIMARY KEY REFERENCES native_afei_marriage(character_id) ON DELETE CASCADE,
        partner INTEGER NOT NULL, expires INTEGER NOT NULL)''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_wedding_relation_created AFTER INSERT ON native_afei_marriage BEGIN
        UPDATE native_wedding_letters SET active=0 WHERE sender=NEW.character_id OR recipient=NEW.character_id;
        DELETE FROM native_wedding_engagement WHERE male=NEW.character_id OR female=NEW.character_id;
        END''')
    from native946_wedding_parade import schema as parade_schema
    parade_schema(db)


def publish(game, peer_id, own, peer_messages=(), *, inventory=False, titles=False):
    def packets(target, messages):
        target.progression._cached_snapshot = None
        out = []
        if titles:
            from native946_hero_titles import HeroTitles
            out.extend(target.render_packets(HeroTitles(target).refresh()))
        elif inventory:
            out.extend(target.progression.item_packets())
        out.extend(messages)
        return tuple(out)
    def build():
        peer = game.party_service.online(peer_id)
        if peer:
            game.party_service.enqueue(peer, *packets(peer, peer_messages))
        return packets(game, own)
    return game.defer_packets(build)


def near(game, npc):
    from native946_npc_services import NpcServices
    if game.character['map_id'] != SCENE:
        raise ValueError('请到月老祠办理。')
    NpcServices(game).validate(npc)


def unattached(db, cid, sex):
    from native946_afei_society import spouse
    from native946_role_systems import grade
    role = db.execute('SELECT * FROM characters WHERE id=?', (cid,)).fetchone()
    if not role or role['sex'] != sex or grade(db, cid) < MIN_GRADE or spouse(db, cid):
        raise ValueError('鱼雁传情要求双方未婚，达到本服一转100级门槛。')
    if db.execute('SELECT 1 FROM native_wedding_engagement WHERE male=? OR female=?', (cid, cid)).fetchone():
        raise ValueError('已有双方接受的婚约。')
    return role


def letter_text(raw):
    from native946_story_comments import table_wire
    parts = table(raw.decode('gb18030'), limit=2048, nodes=16, max_depth=2)
    if set(parts) != set(range(1, 6)):
        raise ValueError('请使用原版情书的五行信笺。')
    lines = [parts[i] for i in range(1, 6)]
    if any(type(line) is not str or len(line) > 40 or any(not c.isprintable() or c == '#' for c in line) for line in lines):
        raise ValueError('情书每行最多40字，请使用普通文字。')
    if not any(line.strip() for line in lines):
        raise ValueError('请填写情书。')
    return table_wire(lines)


def letter_send(game, recipient, words):
    from native946_friends import Friends
    from native946_dating import blocked
    from native946_inventory_features import give
    near(game, MATCHMAKER)
    p = game.progression
    with p.transaction() as db:
        unattached(db, p.cid, 1)
        if getattr(game, '_wedding_write_until', 0) <= monotonic():
            raise ValueError('请先在月老处打开情书。')
        target = Friends(game).target(db, recipient, search=True)['id']
        unattached(db, target, 2)
        peer = game.party_service.online(target)
        if not peer or blocked(db, p.cid, target):
            raise ValueError('对方当前无法接收情书。')
        if db.execute('SELECT 1 FROM native_wedding_letters WHERE sender=? AND recipient=? AND active=1', (p.cid, target)).fetchone():
            raise ValueError('你的上一封情书还没有收到回复。')
        give(db, peer.progression, LETTER, 1, bound=True)
        iid = db.execute('SELECT max(id) FROM inventory WHERE character_id=? AND type=?', (target, LETTER)).fetchone()[0]
        db.execute('INSERT INTO native_wedding_letters(item,sender,recipient,words) VALUES(?,?,?,?)', (iid, p.cid, target, words))
    return publish(game, target, (text_notice('鱼雁情书已送达。'),), (text_notice('你收到了一封鱼雁情书，请在背包中打开。'),), inventory=True)


def read_letter(db, game, iid):
    from native946_inventory_features import owned
    if not iid:
        raise ValueError('请先在自己的背包中打开情书。')
    item = owned(db, game.progression.cid, iid)
    row = db.execute('SELECT l.*,c.name FROM native_wedding_letters l JOIN characters c ON c.id=l.sender WHERE l.item=? AND l.recipient=?',
                     (iid, game.progression.cid)).fetchone()
    if item['type'] != LETTER or not row:
        raise ValueError('没有可读的鱼雁情书。')
    return row


def reply_letter(game, choice):
    from native946_inventory_features import consume
    from native946_dating import blocked
    p = game.progression
    with p.transaction() as db:
        row = read_letter(db, game, getattr(game, '_wedding_letter', None))
        sender = row['sender']
        if choice == 3:
            game._wedding_letter = None
            return ()
        if choice == 1:
            if not row['active'] or blocked(db, sender, p.cid):
                raise ValueError('这份求婚已经失效，可拒绝以收起旧情书。')
            unattached(db, p.cid, 2)
            unattached(db, sender, 1)
            db.execute('INSERT INTO native_wedding_engagement(male,female) VALUES(?,?)', (sender, p.cid))
            db.execute('UPDATE native_wedding_letters SET active=0 WHERE sender=? OR recipient=?', (sender, p.cid))
            message = '双方已订下婚约。男方带队，两人携相思阁信物到月老处宣誓。'
        elif choice == 2:
            message = '这封鱼雁情书已被婉拒。'
        else:
            raise ValueError('情书选项无效。')
        consume(db, p.cid, row['item'])
        game._wedding_letter = None
    return publish(game, sender, (text_notice(message),), (text_notice(message),) if row['active'] else (), inventory=True)


def token(db, cid, kind):
    from native946_inventory_features import owned
    for iid, in db.execute('SELECT id FROM inventory WHERE character_id=? AND type=? ORDER BY id', (cid, kind)):
        try:
            return owned(db, cid, iid)
        except ValueError:
            continue
    raise ValueError('请从长安相思阁乔香玉处购买各自的信物并随身携带。')


def couple(game, db, npc):
    from native946_afei_society import Marriage
    near(game, npc)
    peer = Marriage(game).pair()
    near(peer, npc)
    man, woman = (game, peer) if game.character['sex'] == 1 else (peer, game)
    male, female = man.progression.cid, woman.progression.cid
    service = 'marry' if npc == MATCHMAKER else 'agree'
    Marriage(game).validate_pair(db, male, female, service)
    if service == 'marry' and game.party_service.team(male, db)['leader_id'] != male:
        raise ValueError('请由男方带队前往月老处。')
    token(db, male, LOCK)
    token(db, female, KEY)
    return man, woman, peer


def rite(game, action, choice=None):
    from native946_afei_society import MARRY_CASH, marry_pair, spend_cash
    p = game.progression
    with p.transaction() as db:
        man, woman, peer = couple(game, db, MATCHMAKER)
        male, female = man.progression.cid, woman.progression.cid
        pair = (male, female)
        row = db.execute('SELECT * FROM native_wedding_engagement WHERE male=? AND female=?', pair).fetchone()
        if not row:
            raise ValueError('请先完成鱼雁传情并接受婚约。')
        vows = row['vows']
        if action == 'start':
            db.execute('UPDATE native_wedding_engagement SET started=1 WHERE male=? AND female=?', pair)
        elif not row['started']:
            raise ValueError('请先和月老交谈开始宣誓。')
        elif action == 'oath':
            if choice == 0:
                db.execute('DELETE FROM native_wedding_engagement WHERE male=? AND female=?', pair)
                msg = text_notice('一方取消了誓言，婚约已解除。')
                return publish(game, peer.progression.cid, (msg,), (msg,))
            if choice != 1:
                raise ValueError('誓言选择无效。')
            vows |= 1 if p.cid == male else 2
            db.execute('UPDATE native_wedding_engagement SET vows=? WHERE male=? AND female=?', (vows, *pair))
            if vows != 3:
                return text_notice('已确认誓言，等待对方。')
        elif action == 'lock':
            if vows != 3 or p.cid != female:
                raise ValueError('双方确认誓言后由女方锁住同心锁。')
            spend_cash(db, male, MARRY_CASH)
            marry_pair(db, man, woman)
            def success(g):
                return (packet(2348, ['number'], [g.character['sex']-1]), text_notice('双方已结婚，婚姻称谓已发放。'))
            return publish(game, peer.progression.cid, success(game), success(peer), titles=True)
        if vows == 3:
            def panel(g):
                return packet(2350, ['string','string','number','number'], [man.character['name'], woman.character['name'], 1, g.character['sex']-1])
        else:
            def panel(g):
                return packet(2349, [], [])
        return publish(game, peer.progression.cid, (panel(game),), (panel(peer),))


def divorce(game, confirm):
    from native946_afei_society import DIVORCE_CASH, Marriage, spend_cash, spouse
    p = game.progression
    with p.transaction() as db:
        man, woman, peer = couple(game, db, DIVORCE_NPC)
        other = peer.progression.cid
        relation = spouse(db, p.cid)
        if not confirm:
            game._wedding_divorce = (other, relation['since'], monotonic()+120)
            return packet(2352, ['string','string','number'], [man.character['name'], woman.character['name'], LOCK if game is man else KEY])
        mine = getattr(game, '_wedding_divorce', None)
        if not mine or mine[:2] != (other, relation['since']) or mine[2] < monotonic():
            raise ValueError('请先在红娘处打开解除同心锁确认窗。')
        now = int(time())
        theirs = db.execute('SELECT 1 FROM native_wedding_divorce_consent WHERE cid=? AND partner=? AND expires>?', (other, p.cid, now)).fetchone()
        if not theirs:
            db.execute('INSERT INTO native_wedding_divorce_consent VALUES(?,?,?) ON CONFLICT(cid) DO UPDATE SET partner=excluded.partner,expires=excluded.expires', (p.cid, other, now+120))
            msg = text_notice('对方已同意解除婚姻，请在红娘处打开解除同心锁并确认。')
            return publish(game, other, (text_notice('已同意，等待配偶确认。'),), (msg,))
        spend_cash(db, other, DIVORCE_CASH)
        Marriage.clear(db, p.cid, other)
        game._wedding_divorce = None
        msg = text_notice('双方已协议离婚，婚姻称谓已收回。')
        return publish(game, other, (msg,), (msg,), titles=True)


def open_item(game, iid, target):
    if game.battle or target not in (0, 1, game.progression.cid):
        raise ValueError('请在战斗外使用自己的婚礼物品。')
    from native946_inventory_features import owned
    with game.progression.transaction(write=False) as db:
        kind = owned(db, game.progression.cid, iid)['type']
        if kind == LETTER:
            row = read_letter(db, game, iid)
            game._wedding_letter = iid
            return packet(2351, ['string','number','string'], [row['name'], row['sender'], row['words']])
        if kind != (LOCK if game.character['sex']==1 else KEY):
            raise ValueError('请使用与自己身份对应的同心信物。')
    return divorce(game, False)


def npc_action(game, npc, action):
    if npc == MATCHMAKER and action == 'write':
        near(game, npc)
        with game.progression.transaction(write=False) as db:
            role = unattached(db, game.progression.cid, 1)
            game._wedding_write_until = monotonic()+600
            return packet(2346, ['string','number'], [role['name'], role['id']])
    if npc == MATCHMAKER and action == 'gift':
        from native946_wedding_parade import claim
        return claim(game)
    if npc == MATCHMAKER and action == 'guide':
        from native946_afei_society import spouse
        near(game, npc)
        with game.progression.transaction(write=False) as db:
            if not spouse(db, game.progression.cid):raise ValueError('请先结婚。')
        return packet(2348, ['number'], [game.character['sex']-1])
    if npc == MATCHMAKER and action == 'rites':
        return rite(game, 'start')
    if npc == DIVORCE_NPC and action == 'divorce':
        return divorce(game, False)
    raise ValueError('当前NPC没有这项婚姻服务。')


def receive(game, mid, reader):
    if mid == 2357:
        target = reader.integer()
        words = letter_text(reader.string())
        reader.finish()
        return letter_send(game, target, words)
    choice = reader.integer() if mid in (2354, 2356) else None
    reader.finish()
    if mid == 2354:
        return reply_letter(game, choice)
    if mid == 2353:
        return divorce(game, True)
    return rite(game, 'oath' if mid == 2356 else 'lock', choice)
