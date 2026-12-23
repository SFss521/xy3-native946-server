"""商会交易平台（物品商铺）的原生窗口。

方向已由客户端脚本核实：`for_caller.<名字>(...)` 是客户端发包接口，所以
`s_shop_*` = 客户端上行、`c_shop_*` = 服务端下发。

- 打开面板：服务端先发 `1812`（c_shop_list：npc/0/type/page/max/[shop_info]），客户端 show 商铺列表。
- `1849`（s_shop_reqpage：type, page）→ 回 `1812` 翻页。
- `1845`（s_shop_info：shop, 0）→ 回 `1810`（shop_buy 头）+ `1819`（price_item 货架）。
- `1841`（s_shop_counter：shop, 1）→ 回 `1819`。
- `1839`（s_shop_buy：shop, listing, count, price）→ 购买回包 + 刷新 `1819`。
"""
from time import monotonic

from native946_codec import packet

from native946_afei_society import CHAMBER, CLOSE

KIND = 'item_shop_window'
TYPE_ITEM = 1
SHOPS_PER_PAGE = 10
REQUESTS = {1839, 1841, 1845, 1849}
WINDOW_SECONDS = 300


def flatten(*items):
    """把可能嵌套的回包展平成一串 bytes，避免服务器逐元素编码时崩连接。"""
    out = []
    for item in items:
        if isinstance(item, (tuple, list)):
            out.extend(flatten(*item))
        elif item is not None:
            out.append(item)
    return tuple(out)


def active(game):
    session = getattr(game, 'npc_service_session', None) or {}
    return session.get('kind') == KIND and session.get('expires', 0) > monotonic()


def open_shops(game):
    """营业中、有货、且不是本人的物品商铺。"""
    with game.progression.transaction(write=False) as db:
        return db.execute(
            'SELECT s.owner,c.name,count(g.id) AS total FROM native_afei_shops s '
            'JOIN characters c ON c.id=s.owner '
            'JOIN native_afei_shop_goods g ON g.owner=s.owner '
            'WHERE s.open=1 AND s.owner<>? GROUP BY s.owner ORDER BY s.owner',
            (game.progression.cid,)).fetchall()


def goods_of(game, shop):
    with game.progression.transaction(write=False) as db:
        return db.execute(
            'SELECT g.id,g.kind,g.quantity,g.price FROM native_afei_shop_goods g '
            'JOIN native_afei_shops s ON s.owner=g.owner WHERE g.owner=? AND s.open=1 ORDER BY g.id',
            (shop,)).fetchall()


def shop_name(game, shop):
    with game.progression.transaction(write=False) as db:
        row = db.execute('SELECT c.name FROM native_afei_shops s JOIN characters c ON c.id=s.owner '
                         'WHERE s.owner=? AND s.open=1', (shop,)).fetchone()
    return row['name'] if row else None


def header(shop, owner_name, name):
    return packet(1810, ['shop_buy', ('array', 'number')],
                  [dict(id=shop, type=TYPE_ITEM, name=name, date=0, owner_name=owner_name,
                        owner_id=shop, showid=shop), [1]])


def shelf(shop, rows):
    return packet(1819, ['number', 'number', ('array', 'price_item')],
                  [shop, 1, [dict(id=row['id'], type=row['kind'], amount=row['quantity'], price=row['price'])
                             for row in rows]])


def catalog(game, page):
    rows = open_shops(game)
    maximum = max(1, (len(rows) + SHOPS_PER_PAGE - 1) // SHOPS_PER_PAGE)
    page = min(max(page, 1), maximum)
    records = [dict(id=row['owner'], type=TYPE_ITEM, name=row['name'] + '的物品商铺',
                    valid_count=row['total'], total_count=row['total'],
                    owner_name=row['name'], date=0)
               for row in rows[(page - 1) * SHOPS_PER_PAGE:page * SHOPS_PER_PAGE]]
    return packet(1812, ['number'] * 5 + [('array', 'shop_info')],
                  [CHAMBER[1], 0, TYPE_ITEM, page, maximum, records])


def open_window(game):
    """打开原生商会交易平台：发商铺列表（1812），客户端据此 show 面板。"""
    session = getattr(game, 'npc_service_session', None)
    fresh = dict(kind=KIND, scene=game.character['map_id'], npc=CHAMBER[1],
                 expires=monotonic() + WINDOW_SECONDS, shop=0, quotes={})
    if isinstance(session, dict):
        session.clear()
        session.update(fresh)
    else:
        game.npc_service_session = fresh
    return catalog(game, 1)


def receive(game, mid, reader):
    from native946_npc_services import NpcServices

    session = NpcServices(game)._session(KIND, CHAMBER[1])
    if mid == 1849:
        shop_type, page = reader.integer(), reader.integer()
        reader.finish()
        if shop_type != TYPE_ITEM:
            raise ValueError('该窗口只提供物品商铺。')
        return catalog(game, page)
    shop, value = reader.integer(), reader.integer()
    if mid == 1845:
        reader.finish()
        if value != 0:
            raise ValueError('请从商铺列表打开货架。')
        seller = shop_name(game, shop)
        if not seller:
            raise ValueError('这间商铺已歇业或不存在。')
        rows = goods_of(game, shop)
        session.update(shop=shop, quotes={row['id']: row['price'] for row in rows})
        return flatten(header(shop, seller, seller + '的物品商铺'), shelf(shop, rows))
    if shop != session['shop']:
        raise ValueError('请先从商铺列表打开这间商铺。')
    if mid == 1841:
        reader.finish()
        if value != 1:
            raise ValueError('商会交易平台只有一个柜台。')
        return shelf(shop, goods_of(game, shop))
    count, price = reader.integer(), reader.integer()
    reader.finish()
    row = next((r for r in goods_of(game, shop) if r['id'] == value), None)
    if row is None or price != row['price'] or count != row['quantity']:
        raise ValueError('售价或柜台记录已变化，请重新打开货架。')
    from native946_afei_society import Chamber
    reply = Chamber(game).execute(CHAMBER[1], dict(kind='afei_shop', op='buy', listing=row['id']))
    return flatten(reply, shelf(shop, goods_of(game, shop)))