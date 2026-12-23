"""Classic 946 guardian experience pill panel and local consolidation rules."""
from collections import Counter
from time import monotonic

from native946_codec import packet, text_notice

REFERENCE_WIRE_VERSION = 1
NPC = (2055, 3304)
SESSION = 'guardian_xp_forge'
PREVIEW, CONFIRM = 1344, 1369
REQUESTS = frozenset({PREVIEW, CONFIRM})
PRODUCT = 6025
ARRAY = ('array', 'number')
MAX_SLOTS = 6  # 5fbdd7e4[1,0] creates six material buttons.
LOCAL_MIN_MATERIALS = 2
# Local forge policy: one unit per occupied slot, full experience retained,
# no cash charge. Values agree with the 946 item table and existing item uses.
MATERIAL_XP = {6023: 10_000, 47100: 200_000, 47101: 1_000_000,
               47102: 5_000_000, 47606: 500_000_000}
# The lottery's existing item route records use of 47606 separately.
DIRECT_USE_TYPES = (MATERIAL_XP.keys() - {47606}) | {PRODUCT}
ITEMS = {
    '6025': dict(name='神兽丹', icon=5235, max_stack=1, trade_flag=0,
                 desc='可以为守护增加一定的经验。#r【使用方法】物品栏切换使用对象为守护，右键点击使用'),
    '47101': dict(name='元婴灵丹', icon=5233, max_stack=999, trade_flag=1,
                  desc='可以为守护增加经验1000000。#r【品阶】珍品#r【使用方法】物品栏切换使用对象为守护，右键点击使用'),
    '47102': dict(name='九转元婴丹', icon=5234, max_stack=999, trade_flag=1,
                  desc='可以为守护增加经验5000000。#r【品阶】极品#r【使用方法】物品栏切换使用对象为守护，右键点击使用'),
}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_xp_pills (
        item_id INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        experience INTEGER NOT NULL CHECK(experience > 0))''')


def product_experience(db, item_id):
    row = db.execute('SELECT experience FROM native_guardian_xp_pills WHERE item_id=?', (item_id,)).fetchone()
    return row[0] if row else None


def _item_name(kind):
    from native946_progression import DATA
    return str(DATA['items'].get(str(kind), {}).get('name') or '道具')


def use_experience(summons, db, pet, item, count=1):
    from native946_mall_uses import consume
    from native946_neidan import MAX_SUMMON_EXPERIENCE

    kind = item['type']
    unit = product_experience(db, item['id']) if kind == PRODUCT else MATERIAL_XP[kind]
    if unit is None:
        raise ValueError('这枚神兽丹没有可核实的经验记录。')
    if type(count) is not int or count < 1 or item['amount'] < count:
        raise ValueError('物品数量不足。')
    experience = unit * count
    if pet['experience'] + experience > MAX_SUMMON_EXPERIENCE:
        if count > 1:
            remaining = max(0, (MAX_SUMMON_EXPERIENCE - pet['experience']) // unit)
            raise ValueError('守护当前最多还能使用%d个%s，请减少数量；道具未消耗。' % (remaining, _item_name(kind)))
        raise ValueError('请先消化当前守护经验，道具未消耗。')
    consume(db, item, count)
    summons.add_experience(db, pet['id'], experience)


def open_panel(services, nid):
    game = services.g
    npc = services.validate(nid)
    if (npc['scene_id'], nid) != NPC:
        raise ValueError('请向灵兽大仙办理守护经验丹合成。')
    game.npc_service_session = dict(kind=SESSION, npc=nid, scene=NPC[0], expires=monotonic()+120)
    return (packet(1183, ['string'], ['dlg_npc_chat']),
            packet(1263, [ARRAY], [list(MATERIAL_XP)]))


def materials(db, cid, ids):
    from native946_inventory_features import owned
    from native946_neidan import MAX_SUMMON_EXPERIENCE

    selected = []
    total = 0
    earliest_expiry = 0
    for iid, count in Counter(ids).items():
        item = owned(db, cid, iid)
        if item['type'] not in MATERIAL_XP:
            raise ValueError('这种道具不能作为本服经验丹合成材料。')
        if count > item['amount']:
            raise ValueError('背包中所选经验丹数量不足。')
        selected.append((item, count))
        total += MATERIAL_XP[item['type']] * count
        expiry = db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?', (iid,)).fetchone()
        if expiry and expiry[0] > 0 and (not earliest_expiry or expiry[0] < earliest_expiry):
            earliest_expiry = expiry[0]
    if total > MAX_SUMMON_EXPERIENCE:
        raise ValueError('合成经验超过单枚上限，请减少材料。')
    return selected, total, earliest_expiry


def receive(game, mid, reader):
    from native946_npc_services import NpcServices

    size = reader.take(1)[0]
    if size > MAX_SLOTS:
        raise ValueError('最多放入六枚守护经验丹。')
    ids = tuple(reader.integer() for _ in range(size))
    reader.finish()
    session = NpcServices(game)._session(SESSION, NPC[1])
    p = game.progression
    if mid == PREVIEW:
        with p.transaction(write=False) as db:
            _, experience, expires = materials(db, p.cid, ids)
        session['quote'] = (ids, experience, expires)
        return packet(1158, [ARRAY, 'number', 'number'], [ids, experience, 0])

    from native946_inventory_features import PERMANENT_BINDING
    from native946_mall_uses import consume

    quote = session.get('quote')
    if not quote or quote[0] != ids or len(ids) < LOCAL_MIN_MATERIALS:
        raise ValueError('请先放入至少两枚经验丹，并按当前预览确认合成。')
    with p.transaction() as db:
        rows, experience, expires = materials(db, p.cid, ids)
        if (experience, expires) != quote[1:]:
            raise ValueError('合成材料已变化，请重新放入。')
        for item, count in rows:
            consume(db, item, count)
        page, slot = p.free_bag_slot()
        iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                         (p.cid, PRODUCT, page, slot)).lastrowid
        db.execute('INSERT INTO cosmetic_expiry(item_id,expires) VALUES(?,?)', (iid, expires or PERMANENT_BINDING))
        db.execute('INSERT INTO native_guardian_xp_pills(item_id,experience) VALUES(?,?)', (iid, experience))
    game.npc_service_session = None
    notice = text_notice(f'合成获得神兽丹一枚，含{experience}点守护经验。')
    return game.defer_packets(lambda:(*p.item_packets(), notice), fallback=(notice,))
