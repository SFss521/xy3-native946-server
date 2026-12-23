"""GM 测试装备：固定属性的通用武器与项链，用于单机服验证伤害、命中、控制与免伤数值。

下发方式：
    python native946_gm_test_weapon.py --cid 1            # 武器（放入已开启的普通背包）
    python native946_gm_test_weapon.py --cid 1 --kind 项链  # 项链（放入已开启的普通背包）
GM 工具里的「发放测试武器 / 发放测试项链」按钮走同一份实现，重复下发只会刷新属性，不会堆叠。
两件装备 role 均为「通用」，任何种族、任何角色都能装备（无等级、转生、能力点门槛）。
2026-12-21：GM 发放装备统一进背包（不再直接写装备页），右键背包里的装备即可穿戴。
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 武器沿用原有物品编号（reference 100225 青龙战戟 / native_type 5573），装备角色改为通用。
PROFILE = {
    'reference_id': 100225,
    'native_type': 5573,
    'grade': 11,
    'slot': 4,
    'role': '通用',
    'need': {},
    'level': 0,
    'rebirth': 0,
    'durability': 9999,
}
NAME = 'GM测试武器'
# 项链：原生通用项链底版（reference 100545 月牙链坠 / native_type 5264，role 全部、等级 0）。
PROFILE_NECKLACE = {
    'reference_id': 100545,
    'native_type': 5264,
    'grade': 11,
    'slot': 2,
    'role': '通用',
    'need': {},
    'level': 0,
    'rebirth': 0,
    'durability': 9999,
}
NAME_NECKLACE = 'GM测试项链'
PROPERTIES = {
    '攻击': 999999,
    '命中': 9999,
    '致命率': 1000,            # 百分比：战斗内换算为千分比
    '狂暴率': 2000,            # 百分比
    '加强混乱': 500,
    '加强昏睡': 500,
    '加强封印': 500,
    '加强毒': 500,             # 加强毒伤害
    '加强震慑': 500,           # 百分比
    '加强加攻': 500,           # 百分比
    '加强加速': 500,           # 百分比
    '加强加防': 500,           # 百分比
    '加强再生': 500,
    '加强仙法伤害': 999999,
    '法术连击率': 100,         # 百分比
    '法术连击次数': 5,
    '防御': 50000,
    '法术躲闪': 100,           # 百分比
    '免疫一切伤害和法术': 100,  # 百分比，>0 即完全免疫
}
EQUIP_PAGE = 1
WEAPON_SLOT = 4
NECKLACE_SLOT = 2


def _bag_pages(db, cid):
    from native946_mall_bags import pages
    return pages(db, cid)


def _free_bag_slot(db, cid):
    for page in _bag_pages(db, cid):
        used = {row['slot'] for row in db.execute(
            'SELECT slot FROM inventory WHERE character_id=? AND page=?', (cid, page))}
        for slot in range(1, 25):
            if slot not in used:
                return page, slot
    raise ValueError('已开启的物品栏都已放满，装备无法放入背包。')


def _existing(db, cid, profile):
    return db.execute(
        'SELECT i.id,i.type,i.page,i.slot,e.reference_id FROM inventory i '
        'JOIN native_equipment e ON e.item_id=i.id '
        'WHERE i.character_id=? AND i.type=? AND e.reference_id=? '
        'ORDER BY i.page,i.slot LIMIT 1',
        (cid, profile['native_type'], profile['reference_id'])).fetchone()


def _grant(db, cid, profile, properties, *, refresh_only=False, to_bag=True):
    """下发固定属性装备（默认放入已开启的普通背包），返回 (状态, 物品实例 id, 附加信息)。"""
    from native946_equipment import persist, profile_requirements

    cid = int(cid)
    slot = profile['slot']
    row = _existing(db, cid, profile)
    if row is not None:
        # 旧版测试装备也走这里：属性、装备角色与穿戴条件一并刷新为通用版。
        db.execute('UPDATE native_equipment SET properties=?,durability=?,max_durability=?,role=?,requirements=?, '
                   'grade=?,slot=? WHERE item_id=?',
                   (json.dumps(properties, ensure_ascii=False), profile['durability'],
                    profile['durability'], profile['role'],
                    json.dumps(profile_requirements(profile), ensure_ascii=False),
                    profile['grade'], slot, int(row['id'])))
        return 'refreshed', int(row['id']), ''

    if refresh_only:
        return 'missing', 0, ''
    moved = ''
    if to_bag:
        page, bag_slot = _free_bag_slot(db, cid)
        moved = f"已放入背包第 {page} 页第 {bag_slot} 格"
    else:
        old = db.execute(
            'SELECT id FROM inventory WHERE character_id=? AND page=? AND slot=?',
            (cid, EQUIP_PAGE, slot)).fetchone()
        page, bag_slot = EQUIP_PAGE, slot
        if old is not None:
            bag_page, bag_pos = _free_bag_slot(db, cid)
            db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?', (bag_page, bag_pos, int(old['id'])))
            moved = f"原槽位装备 item {int(old['id'])} 已移入背包第 {bag_page} 页第 {bag_pos} 格"
    item_id = db.execute(
        'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
        (cid, profile['native_type'], page, bag_slot)).lastrowid
    persist(db, cid, item_id, profile, properties)
    return 'granted', int(item_id), moved


def grant(db, cid, *, refresh_only=False, to_bag=True):
    """下发 GM 测试武器。"""
    return _grant(db, cid, PROFILE, PROPERTIES, refresh_only=refresh_only, to_bag=to_bag)


def grant_necklace(db, cid, *, refresh_only=False, to_bag=True):
    """下发 GM 测试项链（与武器同属性，槽位不同，可同时佩戴）。"""
    return _grant(db, cid, PROFILE_NECKLACE, PROPERTIES, refresh_only=refresh_only, to_bag=to_bag)


def battle_skill_test_kit(db, cid):
    """为测试角色配齐「种族法宝主动/被动 + 绝世神器主动技能」的实机验证条件。

    用于精确验证问题1（战斗内主动/被动技能是否生效、卡在哪一环节）：
    1) 封圣 180 级（种族法宝解锁、2149/4467/5258 下发门槛）；
    2) 种族法宝：层阶 2、阴属性主动技能、两仪被动属性（人族即阴·大曼陀罗 4857）；
    3) 绝世神器：选一件匹配角色的一级神器，进阶 +1 自动领悟主动技能，
       设为当前装备页 23 号槽并激活。
    调用方负责事务；返回发放结果摘要。
    """
    import native946_jueshi as j
    from native946_equipment import persist as equip_persist
    from native946_inventory import active_page
    from native946_jueshi import (advance_of, ensure_skills, first_skill,
                                  profile, skill_rows, stats, tier)
    from native946_jueshi_effects import ACTIVE as JUESHI_ACTIVE
    from native946_race_fabao import schema as race_fabao_schema
    from native946_race_fabao_battle import participant_skill

    cid = int(cid)
    row = db.execute('SELECT race,level FROM characters WHERE id=?', (cid,)).fetchone()
    if row is None:
        raise ValueError('角色不存在。')
    race = row['race']
    level = max(180, int(row['level'] or 0))
    db.execute('UPDATE characters SET level=? WHERE id=?', (level, cid))
    db.execute('''INSERT INTO cultivation_state(character_id,rebirth,ascension,sanctification)
                  VALUES(?,2,1,1) ON CONFLICT(character_id) DO UPDATE SET
                  rebirth=max(rebirth,2),ascension=max(ascension,1),sanctification=1''', (cid,))
    race_fabao_schema(db)
    db.execute('''INSERT INTO native_race_fabao(character_id,tier,experience,nectar_day,nectar_count,skill_yinyang)
                  VALUES(?,2,0,'',0,1)
                  ON CONFLICT(character_id) DO UPDATE SET
                  tier=2,experience=0,nectar_day='',nectar_count=0,skill_yinyang=1''', (cid,))
    db.execute('DELETE FROM native_race_fabao_attributes WHERE character_id=?', (cid,))
    db.execute('INSERT INTO native_race_fabao_attributes VALUES(?,1,1,17,25)', (cid,))
    db.execute('INSERT INTO native_race_fabao_attributes VALUES(?,2,1,16,20)', (cid,))
    spec = participant_skill(db, cid, race)
    kind = next((k for k in j.ITEMS if tier(k) == 1
                 and first_skill(k) in JUESHI_ACTIVE
                 and j._role_matches(db, cid, k)), None)
    if kind is None:
        raise ValueError('找不到与该角色匹配的一级绝世神器。')
    page = active_page(db, cid)
    existing = db.execute(
        'SELECT e.item_id,i.type FROM native_equipment e JOIN inventory i ON i.id=e.item_id '
        'WHERE e.character_id=? AND i.page=? AND i.slot=23', (cid, page)).fetchone()
    if existing and str(existing['type']) in j.ITEMS:
        item_id, k = existing['item_id'], str(existing['type'])
    else:
        item_id = db.execute(
            'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,23,1)',
            (cid, int(kind), page)).lastrowid
        equip_persist(db, cid, item_id, profile(kind, 0), stats(kind, 0))
        k = kind
    props = json.loads(db.execute(
        'SELECT properties FROM native_equipment WHERE item_id=?', (item_id,)).fetchone()[0] or '{}')
    if advance_of(k, props) < 1:
        db.execute('DELETE FROM native_equipment WHERE item_id=?', (item_id,))
        equip_persist(db, cid, item_id, profile(k, 1), stats(k, 1))
    if not skill_rows(db, item_id):
        ensure_skills(db, cid, item_id, 1)
    j.schema(db)
    db.execute('INSERT INTO native_jueshi_state(item_id,character_id,active_slot) VALUES(?,?,0) '
               'ON CONFLICT(item_id) DO UPDATE SET active_slot=0', (item_id, cid))
    jueshi_active = j.active_skill(db, cid)
    return dict(race=race,
                race_fabao_skill=spec[0] if spec else None,
                jueshi_kind=k,
                jueshi_skill=jueshi_active['skill'] if jueshi_active else None)


KINDS = {'武器': (NAME, PROFILE, grant), '项链': (NAME_NECKLACE, PROFILE_NECKLACE, grant_necklace)}


def main():
    from native946_sqlite_runtime import bootstrap
    bootstrap(strict=True)
    import sqlite3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=str(ROOT / 'client-946-accounts.sqlite3'))
    parser.add_argument('--cid', type=int, help='角色 id；省略时按 --account 取该账号的第一个角色')
    parser.add_argument('--account', default='123123123')
    parser.add_argument('--kind', default='武器', choices=(*KINDS, '战斗技能测试包'))
    parser.add_argument('--refresh-only', action='store_true', help='只刷新已存在的测试装备属性')
    args = parser.parse_args()

    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row
    cid = args.cid
    if cid is None:
        found = [r['id'] for r in db.execute('SELECT id FROM characters WHERE owner=? ORDER BY id', (args.account,))]
        if not found:
            raise SystemExit(f'账号 {args.account} 下没有角色。')
        cid = found[0]
    if args.kind == '战斗技能测试包':
        with db:
            result = battle_skill_test_kit(db, cid)
        print(json.dumps(dict(kind=args.kind, character=cid, **result), ensure_ascii=False, indent=2))
        return
    name, profile, handler = KINDS[args.kind]
    with db:
        status, item_id, moved = handler(db, cid, refresh_only=args.refresh_only)
    print(json.dumps(dict(kind=args.kind, name=name, status=status, item_id=item_id, character=cid,
                          slot=profile['slot'], role=profile['role'], moved=moved,
                          properties=PROPERTIES), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()