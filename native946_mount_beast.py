"""商会总管章嘉的坐骑与灵兽入口，打开客户端原生坐骑窗口。

原生链路（946 客户端注册表）：
- 上行 `2302` 打开坐骑窗口，服务端回 `2265`（选择坐骑 / 骑乘·飞行 / 等级·经验·魔界·灵气 /
  补充灵气 / 属性 / 管制守护 / 骑乘技能·幻兽元魂 / 属性增强·降阵神技 / 购买天数）。
- 上行 `2294`（坐骑编号、灵符方向）取灵兽页数据，服务端回 `2261`。
- 上行 `2274` 取管制守护列表，服务端回对应列表包。
客户端打开窗口后，右侧「坐骑 / 灵兽 / 坐骑浣色」页签由这些既有上行驱动。
"""
from native946_codec import packet

MOUNT_PANEL_REQUEST = 2302
MOUNT_PANEL = 2265
MOUNT_LIST = 2280
BEAST_PAGE = 2261
DIRECTION = 1
CLOSE = packet(1183, ['string'], ['dlg_npc_chat'])


def owned_mounts(features, hero=None):
    from native946_mall_uses import mount_order_key
    return sorted((int(key.split(':')[1]) for key in features if key.startswith('mount:')),
                  key=mount_order_key(hero))


def current_mount(features, hero=None):
    """骑乘中的坐骑优先，否则取编号最小的已拥有坐骑，都没有则为 0。"""
    owned = owned_mounts(features, hero)
    ride = features.get('ride', {}).get('value', 0)
    if ride in owned:
        return ride
    return owned[0] if owned else 0


def open_mount_window(game):
    """原生坐骑窗口：先发 2280 坐骑列表，再发 2265（2 字段：显示标志、选中坐骑号）。

    客户端 `s_show_zuoqi_panel` 处理原型只收 2 个参数（0x00B3EF6E proto#33 params=2），
    窗口里的「选择坐骑」由 2280 的已拥有列表 + 选中号渲染；此前发 6 个字段会让选择区变空。
    """
    from native946_mall_uses import features
    p = game.progression
    with p.transaction(write=False) as db:
        row = features(db, p.cid)
        hero = db.execute('SELECT role_id,race,sex FROM characters WHERE id=?', (p.cid,)).fetchone()
    hero = dict(hero) if hero else None
    owned = owned_mounts(row, hero)
    index = current_mount(row, hero)
    return (packet(MOUNT_LIST, [('array', 'number'), 'number'], [owned, index]),
            packet(MOUNT_PANEL, ['number', 'number'], [1, index]))


def control_rows(game, db, cid, mount, direction=DIRECTION):
    controlled = set()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='native_mount_guardians'").fetchone():
        controlled = {row['summon_id'] for row in db.execute(
            'SELECT summon_id FROM native_mount_guardians WHERE character_id=? AND mount=? AND direction=?',
            (cid, mount, direction))}
    pets = game.summons.snapshot()
    return [dict(summon_id=row['id'], summon_type=row['type'], summon_name=row['name'],
                 summon_honest=row['honesty'],
                 ctrl_zuoqi=mount if row['id'] in controlled else 0,
                 ctrl_lingfu=direction if row['id'] in controlled else 0) for row in pets]


def beast_page(game, mount=None, direction=None):
    """灵兽页（2261）：当前坐骑 + 已被管制的守护列表。

    不硬绑避水金睛兽：任何已拥有坐骑都能取到灵兽页，未拥有坐骑时坐骑号为 0、列表为空。
    """
    from native946_mall_uses import features
    p = game.progression
    direction = DIRECTION if direction is None else direction
    with p.transaction(write=False) as db:
        features_row = features(db, p.cid)
        hero = db.execute('SELECT role_id,race,sex FROM characters WHERE id=?', (p.cid,)).fetchone()
        if mount is None:
            mount = current_mount(features_row, dict(hero) if hero else None)
        rows = control_rows(game, db, p.cid, mount, direction)
    return packet(BEAST_PAGE,
                  ['number', 'number', 'number', 'fu_info', ('array', 'zq_skill_info'),
                   ('array', 'zq_ctrl_summon'), 'number', 'string', 'number', 'number', 'byte', 'number'],
                  [mount, direction, 1, {}, [], rows, 0, '', 0, 0, 0, 2])


def mount_info(game, mount):
    """坐骑信息（2260）：未拥有降阵神技坐骑时的通用回包，保证窗口正常打开。"""
    from native946_mall_uses import features
    p = game.progression
    with p.transaction(write=False) as db:
        row = features(db, p.cid)
    riding = int(row.get('ride', {}).get('value') == mount) if mount else 0
    return packet(2260, ['number', 'number', ('array', 'number'), 'number', 'byte', ('array', 'byte')],
                  [mount, riding, [DIRECTION], DIRECTION, 0, [0, 0, 0]])


def panel(game, op):
    """商会总管选项：坐骑 / 灵兽。都先关对话再打开原生窗口，灵兽额外带一次灵兽页。"""
    window = open_mount_window(game)
    if op == 'mount':
        return (CLOSE, *window)
    return (CLOSE, *window, beast_page(game))