"""师门「技能学习 → 转换潜能」的真实兑换。

客户端 exp2pot_panel（bin_script 0x00A60A8E）按 HERO_D 的 pote / potemax
决定输入框上限，并用 738 s_hero_exc_pote 把「要换多少潜能」发上来；
1 点潜能按原生比例消耗 2 点经验（输入框上限 = floor(exp / 2)）。
这里负责分档上限、经验扣减、潜能存档以及属性回包刷新。
"""

from native946_codec import text_notice

REQUEST = 738
EXPERIENCE_PER_POTE = 2
UNLIMITED = 9_999_999_999


def capacity(character):
    """按转生/飞升/封圣/化境档位返回可兑换潜能上限。"""
    rei = int(character.get('rei') or 0)
    fly = int(character.get('fly') or 0)
    feng = int(character.get('feng') or 0)
    jing = int(character.get('jing') or 0)
    level = int(character.get('level') or 0)
    if jing > 0:
        return UNLIMITED
    if feng > 0 and level >= 185:
        return UNLIMITED
    if fly > 0 and level >= 180:
        return 120_000_000
    if rei >= 2 and level >= 140:
        return 90_000_000
    if rei >= 1 and level >= 120:
        return 50_000_000
    return 20_000_000


def ensure(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_hero_potential (
      character_id INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
      pote INTEGER NOT NULL DEFAULT 0 CHECK(pote>=0))''')


def stored(db, cid):
    ensure(db)
    row = db.execute('SELECT pote FROM native_hero_potential WHERE character_id=?', (cid,)).fetchone()
    return int(row[0]) if row else 0


def stage_from_db(db, cid):
    row = db.execute('SELECT c.level,coalesce(s.rebirth,0) AS rei,coalesce(s.ascension,0) AS fly,'
                     'coalesce(s.sanctification,0) AS feng FROM characters c LEFT JOIN '
                     'cultivation_state s ON s.character_id=c.id WHERE c.id=?', (cid,)).fetchone()
    if row is None:
        return 20_000_000, 0
    return capacity(dict(row)), stored(db, cid)


def receive(game, reader):
    amount = reader.integer()
    reader.finish()
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError('兑换潜能数量无效。')
    progression = game.progression
    with progression.transaction(write=True) as db:
        cap, current = stage_from_db(db, progression.cid)
        if current + amount > cap:
            raise ValueError('本次兑换超过当前阶段潜能上限。')
        row = db.execute('SELECT experience FROM characters WHERE id=?', (progression.cid,)).fetchone()
        experience = int(row[0]) if row else 0
        cost = amount * EXPERIENCE_PER_POTE
        if experience < cost:
            raise ValueError('当前经验不足，未兑换潜能。')
        db.execute('UPDATE characters SET experience=experience-? WHERE id=?', (cost, progression.cid))
        ensure(db)
        db.execute('INSERT INTO native_hero_potential(character_id,pote) VALUES(?,?) '
                   'ON CONFLICT(character_id) DO UPDATE SET pote=pote+excluded.pote',
                   (progression.cid, amount))
        game.character['experience'] = experience - cost
        game.character['pote'] = current + amount
        game.last_event = {'action': 'hero_exchange_pote', 'message_id': REQUEST,
                           'pote': amount, 'experience': cost}
    return game.defer_packets(lambda: (*progression.sync(skills=False),
                                       text_notice(f'兑换成功：消耗{amount * EXPERIENCE_PER_POTE}经验，获得{amount}潜能。')))
