"""Treasure map instances awarded by the existing NPC quest system."""
from functools import lru_cache
from random import Random
from time import time

from native946_codec import packet, text_notice
from native946_daily_content import DATA
from native946_afei_expansion import DATA as AFEI
from native946_inventory_features import consume, give, owned
from native946_npc_quests import spawn_position
from native946_world import world


RULE = DATA['treasure']
ITEM = RULE['item']
GIVER = tuple(RULE['giver'])
ADVANCED = AFEI['advanced_treasure']
SUPER = RULE['super']
MAP_TYPES = frozenset((ITEM, ADVANCED['item'], SUPER['item']))
EXCHANGE_NPC = tuple(ADVANCED['giver'])
RECORD_BOOK = 6022
# 946 info_item[6022] specifies the two book exchanges. The other recipes
# are the previously configured local path from ordinary to superior maps.
EXCHANGE_RECIPES = {
    ('book', 'advanced'): (RECORD_BOOK, 3, ADVANCED['item']),
    ('book', 'super'): (RECORD_BOOK, 15, SUPER['item']),
    ('map', 'advanced'): (ITEM, ADVANCED['ordinary_cost'], ADVANCED['item']),
    ('map', 'super'): (ADVANCED['item'], SUPER['advanced_cost'], SUPER['item']),
}


@lru_cache(maxsize=256)
def destination(iid):
    # The destination belongs to the durable inventory instance, including
    # after relogging, moving the item to storage, or rolling back a dig.
    rng = Random(f"ordinary-map-v1:{iid}")
    scene = rng.choice(RULE['maps'])
    return (scene, *spawn_position(scene, rng))


def location(iid):
    scene, x, y = destination(iid)
    return f'宝藏地点：{world().scene(scene)["scene_name"]}（{x}，{y}）。'


def dig(game, iid):
    if game.battle:
        raise ValueError('请先结束战斗再挖宝。')
    p = game.progression
    scene, x, y = destination(iid)
    role = game.character
    with p.transaction() as db:
        item = owned(db, p.cid, iid)
        if item['type'] not in MAP_TYPES or item['amount'] != 1:
            raise ValueError('这张藏宝图的物品状态无效。')
        distance_squared = (x - role['x']) ** 2 + (y - role['y']) ** 2
        if role['map_id'] != scene or distance_squared > RULE['radius'] ** 2:
            return text_notice(location(iid) + '请在目标附近再次右键使用。')
        advanced = item['type'] == ADVANCED['item']
        superior = item['type'] == SUPER['item']
        table = SUPER if superior else ADVANCED if advanced else RULE
        drops = table['drops']
        seed = 'super-dig-v1' if superior else 'advanced-dig-v1' if advanced else 'ordinary-dig-v1'
        kind = Random(f'{seed}:{iid}').choice(drops)
        consume(db, p.cid, iid)
        give(db, p, kind)
        db.execute("INSERT INTO native_role_system_events VALUES(?,'treasure_dig',?,?)",
                   (p.cid, str(iid), int(time())))
        cash = table.get('cash',0)
        if cash:
            db.execute('UPDATE characters SET gold=gold+? WHERE id=?', (cash, p.cid))
    p._cached_snapshot = None
    name = (AFEI if advanced else DATA)['items'][str(kind)]['name']
    text = f'挖到{name}。四级灵石奖池参考阿飞。' if advanced else f'挖到{name}和{cash}现金。奖励为本服规则。'
    return game.defer_packets(lambda: (*p.item_packets(), *p.attribute_packets(), text_notice(text)))


def exchange_menu(game, npc):
    if (npc['scene_id'], npc['npc_id']) != EXCHANGE_NPC:
        return None
    from native946_progression import DATA as PROGRESSION

    labels = []
    game.dialog_actions = []
    for key, (material, count, product) in EXCHANGE_RECIPES.items():
        names = PROGRESSION['items']
        labels.append(f'{count}份{names[str(material)]["name"]}兑换{names[str(product)]["name"]}')
        game.dialog_actions.append(dict(kind='treasure_exchange', recipe=key))
    game.dialog_actions.append(dict(kind='close_dialogue'))
    return game.menu('可用见闻录或本服现有藏宝图配方换取新的宝图。', [*labels, '离开'], npc['npc_id'],
                     speaker=npc['npc_id'])


def exchange(services, nid, recipe):
    from native946_inventory_features import PERMANENT_BINDING
    from native946_inventory_locks import require_unlocked
    from native946_mall_bags import pages
    from native946_mall_uses import consume as consume_item
    from native946_progression import DATA as PROGRESSION

    npc = services.validate(nid)
    if (npc['scene_id'], nid) != EXCHANGE_NPC or recipe not in EXCHANGE_RECIPES:
        raise ValueError('请在江湖百晓生处选择藏宝图兑换。')
    material, count, product = EXCHANGE_RECIPES[recipe]
    p = services.p
    with p.transaction() as db:
        bag_pages = set(pages(db, p.cid))
        ingredients = db.execute(
            'SELECT i.*,coalesce(e.expires,0) AS expires FROM inventory i '
            'LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
            'WHERE i.character_id=? AND i.type=? AND i.amount>0 ORDER BY i.page,i.slot',
            (p.cid, material)).fetchall()
        remaining, bound, deadlines = count, False, []
        for row in ingredients:
            if row['page'] not in bag_pages:
                continue
            try:
                require_unlocked(db, p.cid, row['id'])
            except ValueError:
                continue
            use = min(remaining, row['amount'])
            consume_item(db, row, use)
            remaining -= use
            bound |= bool(row['expires'])
            if row['expires'] > 0:
                deadlines.append(row['expires'])
            if not remaining:
                break
        names = PROGRESSION['items']
        if remaining:
            raise ValueError(f'已开启背包中需要{count}份可用的{names[str(material)]["name"]}。')
        page, slot = p.free_bag_slot()
        iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                         (p.cid, product, page, slot)).lastrowid
        if bound:
            db.execute('INSERT INTO cosmetic_expiry(item_id,expires) VALUES(?,?)',
                       (iid, min(deadlines, default=PERMANENT_BINDING)))
    game = services.g
    notice = text_notice(f'获得{names[str(product)]["name"]}一张。')
    close = packet(1183, ['string'], ['dlg_npc_chat'])
    return game.defer_packets(lambda:(close, *p.item_packets(), notice), fallback=(close, notice))
