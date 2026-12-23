"""946 时装基础属性：熙阳融雪 / 沁水晴岚（头冠、服装、肩饰，装备页 20/21/22）。

来源与缺口见 analysis/fashion-attributes-20261218/查证记录.md：
- 基础条：CBG kind29 展示值减去强化括号后的观察区间。本机规则：按物品 id 在区间内固定取整，
  同一件时装每次登录取值一致，不随机漂移。
- 激活条：官方规则「强化 +4/+7/+10 各激活一条」，数值取 CBG 观察值，达到强化等级才计。
- 强化括号增量：只掌握增量区间，随强化等级的加成曲线仍未核实，暂不启用。
"""
import json
import zlib
from pathlib import Path

DATA = json.loads(Path(__file__).with_name('native946_fashion_attributes_data.json').read_text('utf8'))
FASHION = DATA['fashion']

SLOTS = (20, 21, 22)
CORE = {'根骨': 'cor', '灵性': 'mag'}
DIRECT = {'最大气血': 'hpmax', '速度': 'initiative'}
# 946 的 DudsReTianya/DudsReXiaolou/DudsReJieti/DudsReQingmian/DudsReHaoran 都是点值。
FLAT = {'抗天涯': 'ReTianya', '抗解体': 'ReJieti', '抗青面': 'ReQingmian',
        '抗小楼': 'ReXiaolou', '抗浩然': 'ReHaoran'}
# 人法抗性在 946 按千分位存（装备 PERCENT 同样 ×10），CBG 展示的是百分点。
PERCENT = {'抗封印': 'ReSeal', '抗混乱': 'ReDisorder', '抗昏睡': 'ReFaint'}


def rolled(item_id, name, low, high):
    """在观察区间内按物品 id 固定取整，避免同一件时装上下线数值变化。"""
    if low == high:
        return int(low)
    span = int(high) - int(low)
    return int(low) + zlib.crc32(f'{item_id}:{name}'.encode('utf8')) % (span + 1)


def values(kind, item_id, level=0):
    """单件时装的属性（展示单位：抗性点为点，人法抗性为百分点）。"""
    meta = FASHION.get(str(kind))
    if not meta:
        return {}
    out = {name: rolled(item_id, name, spec['low'], spec['high']) for name, spec in meta['base'].items()}
    for name, spec in meta['activated'].items():
        if level >= spec['gate']:
            out[name] = out.get(name, 0) + int(spec['value'])
    return out


def levels(db, cid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_fashion_strength'").fetchone():
        return {}
    return {row['item_id']: row['level'] for row in db.execute(
        'SELECT item_id,level FROM native_fashion_strength WHERE character_id=?', (cid,))}


def effects(db, cid, page):
    """返回 (core, battle)。core 要在 hero_stats 之前并入基础能力，battle 并入出值与抗性。"""
    core, battle = {}, {}
    rows = db.execute('SELECT id,type FROM inventory WHERE character_id=? AND page=? AND slot IN (%s)'
                      % ','.join('?' for _ in SLOTS), (cid, page, *SLOTS)).fetchall()
    if not rows:
        return core, battle
    worn = levels(db, cid)
    for row in rows:
        if str(row['type']) not in FASHION:
            continue
        for name, amount in values(row['type'], row['id'], worn.get(row['id'], 0)).items():
            if key := CORE.get(name):
                core[key] = core.get(key, 0) + amount
            elif key := (DIRECT.get(name) or FLAT.get(name)):
                battle[key] = battle.get(key, 0) + amount
            elif key := PERCENT.get(name):
                battle[key] = battle.get(key, 0) + amount * 10
    return core, battle
