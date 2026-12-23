"""副本战斗阵容（纯数据）。服务端与工作台共用同一份定义。

这里只读 json，不碰网络、数据库和 codec，工作台的「任务管理」可以直接加载
本模块，看到的就是服务端真正在打的 waves。

工作台把改动写进 native946_dungeon_route_overrides.json，加载时按场次叠加，
本文件里的默认阵容不动；覆盖文件不存在时行为与之前完全一致。

wave  = (场景, 场次名, lineup, 法术间隔)
unit  = (名称, 造型, 血量倍数, 铃铛积分[, 技能编号[, 数量]])
        血量 = max(15, 主角攻击 × 血量倍数)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OVERRIDES = ROOT / 'native946_dungeon_route_overrides.json'

_RULES = json.loads((ROOT / 'native946_activity_rules.json').read_text('utf8'))
try:
    TIANPENG = _RULES['special']['天蓬问情']
except KeyError:  # 规则表被改动时退到只认场景，不让副本入口整体崩掉
    TIANPENG = {'BaseConfig': {'Scenes': [8627, 8628, 8634]}, 'MonsterConfig': []}

# 本机已装的副本场景，和 native946_world.INSTANCE_SCENES 读的是同一份数据
try:
    SCENES = {int(key) for key in json.loads(
        (ROOT / 'native946_dungeon_scenes.json').read_text('utf8'))['scenes']}
except (OSError, ValueError, KeyError):
    SCENES = {8627, 8628, 8634}

# 本机战斗真能释放的技能：native946_role_combat_data.json 的 profiles 表。
# 战斗里 runtime.cast() 靠这张表找技能定义，表里没有的编号会直接失败。
# 光有定义还不够——控制（睡 / 混 / 封）、治疗、解控、buff、神器、影分身、
# 秘法这些家族在本机缺少配套状态机，敌人放出来会卡回合，所以只放
# 「纯伤害 / 持续伤害」这一类。
try:
    _COMBAT = json.loads((ROOT / 'native946_role_combat_data.json').read_text('utf8'))
    PROFILES = {int(key): meta for key, meta in (_COMBAT.get('profiles') or {}).items()
                if isinstance(meta, dict)}
except (OSError, ValueError, AttributeError, TypeError):
    PROFILES = {}

SAFE_FAMILIES = frozenset({
    'fire', 'thunder', 'wind', 'water', 'poison',
    'physical', 'pierce', 'wuli', 'hunyuan', 'gushu', 'shock', 'fixed',
})
SAFE_SOURCES = frozenset({'school', 'starter'})


def is_safe(sid):
    """这个编号能不能安全地让敌人放出来。"""
    meta = PROFILES.get(int(sid))
    if not meta:
        return False
    return (str(meta.get('family') or '') in SAFE_FAMILIES
            and str(meta.get('source') or '') in SAFE_SOURCES)


def castable(skills):
    """只留能安全释放的技能；全都不可放时返回空元组。"""
    picked = []
    for sid in skills or ():
        try:
            number = int(sid)
        except (TypeError, ValueError):
            continue
        if number not in picked and is_safe(number):
            picked.append(number)
    return tuple(picked)


def castable_rows():
    """[(编号, 名称, 家族)]，工作台的「选技能」直接用它，和服务端同一套判断。"""
    rows = [(sid, str(meta.get('name') or ''), str(meta.get('family') or ''))
            for sid, meta in PROFILES.items() if is_safe(sid)]
    rows.sort(key=lambda row: row[0])
    return rows

# 天蓬问情原版阶段：GroupConfig 里 Type=2 的 7 组按 NextGroups 排下来依次是
# 天涯妖魔 / 天涯妖王 / 天兵 / 昔日天蓬 / 鬼差 / 拘魂陆判 / 终章。
# 主怪和小怪的造型、名字、技能全部取自 MonsterConfig（1 起编号），
# 工作台改这两张表后热更即可生效。
TIANPENG_PLAN = (
    ('天涯妖魔', 5, (6, 7), 3, 1),
    ('天涯妖王', 1, (8, 9), 4, 2),
    ('天兵', 10, (11, 13), 4, 2),
    ('昔日天蓬', 2, (12, 14), 5, 3),
    ('鬼差', 15, (16, 18), 5, 3),
    ('拘魂陆判', 3, (17, 19), 6, 4),
    ('终章·神秘老人', 4, (5, 6, 7), 7, 5),
)


def monster(index):
    rows = TIANPENG['MonsterConfig']
    if not 1 <= index <= len(rows):
        return None
    return rows[index - 1]


def tianpeng_waves():
    """把原版 7 场战斗排进本机已安装的副本场景（按 Scenes 顺序循环）。"""
    scenes = [s for s in TIANPENG['BaseConfig'].get('Scenes', ()) if s in SCENES]
    if not scenes:
        scenes = [8627, 8628, 8634]
    waves = []
    for order, (label, boss, minions, blows, credit) in enumerate(TIANPENG_PLAN):
        lineup = []
        main = monster(boss)
        if main is not None:
            lineup.append((main.get('Name') or label, main['Type'], blows, credit,
                           main.get('Skills') or ()))
        for index in minions:
            row = monster(index)
            if row is None:
                continue
            lineup.append((row.get('Name') or '妖魔', row['Type'], max(1, blows // 2), 0,
                           row.get('Skills') or ()))
        if not lineup:  # 规则表被清空时至少留一场能打的
            lineup = [(label, 2108, blows, credit, ())]
        waves.append((scenes[order % len(scenes)], label, tuple(lineup), 3 if order % 2 else 0))
    return tuple(waves)


# 每日秘境 1-9：场景与等级来自 946 info_scene / DungeonConfig（见
# analysis/dungeons-20261222/查证记录.md），波次阵容与经验/现金为本机规则。
# wave = (场景, 场次名, lineup, 法术间隔)
DAILY_WAVES = {
    1: (('岭口怨魂', (('狮驼国怨魂', 3158, 2, 1), ('狮驼国怨灵', 3155, 2, 1)), 0),
        ('巡山小妖', (('小钻风', 3154, 3, 2), ('巡山小妖', 3156, 2, 1)), 2),
        ('狮驼三大王', (('青狮王', 3155, 6, 4), ('白象王', 3156, 4, 2), ('云鹏王', 3132, 6, 4)), 3)),
    2: (('洞中洞道', (('洞中鼠妖', 3153, 2, 1), ('洞中侍女', 3158, 2, 1)), 0),
        ('水池亭台', (('熊妖', 3155, 4, 2), ('水池侍女', 3156, 2, 1)), 2),
        ('无底洞内寝', (('白鼠精雪绒', 3136, 8, 5), ('朱虹儿', 3135, 4, 2)), 3)),
    3: (('月棠寺外', (('护寺罗汉', 3158, 2, 1), ('伏魔僧', 3155, 3, 2)), 0),
        ('月棠寺大殿', (('七彩宝匣护法', 3133, 8, 5), ('宝匣幻影', 3132, 4, 2)), 2)),
    4: (('通天台', (('守台道童', 3158, 2, 1),), 0),
        ('春华梦境', (('春华境灵', 3136, 4, 2),), 2),
        ('夏炎烈境', (('夏炎境灵', 3132, 4, 2),), 2),
        ('秋实风境', (('秋实境灵', 3155, 4, 2),), 2),
        ('冬寒水境', (('冬寒境灵', 3137, 4, 2),), 2)),
    5: (('剑冢入口', (('剑冢守卫', 3158, 2, 1), ('残剑之灵', 3132, 2, 1)), 0),
        ('剑阵', (('剑阵之灵', 3136, 4, 2), ('剑冢守卫', 3158, 2, 1)), 2),
        ('白龙剑魂', (('白龙剑魂', 3133, 9, 6), ('剑阵之灵', 3136, 4, 2)), 3)),
    6: (('万妖谷口', (('万妖守卫', 3155, 2, 1), ('万妖小妖', 3156, 2, 1)), 0),
        ('妖群拦路', (('妖群', 3158, 3, 2), ('万妖守卫', 3155, 2, 1)), 2),
        ('万妖国主', (('万妖国主', 3136, 8, 5), ('妖群', 3156, 4, 2)), 3)),
    7: (('秋实风境', (('秋实境灵', 3155, 3, 2),), 0),
        ('冬寒水境', (('冬寒境灵', 3137, 3, 2),), 0),
        ('春华梦境', (('春华境灵', 3136, 3, 2),), 0),
        ('夏炎烈境', (('夏炎境灵', 3132, 3, 2),), 0)),
    8: (('往生殿', (('往生鬼魂', 3158, 2, 1),), 0),
        ('灭世深渊', (('深渊鬼将', 3155, 4, 2),), 2),
        ('虚空洞', (('虚空鬼影', 3135, 4, 2),), 2),
        ('守灵室', (('守灵者', 3136, 5, 3),), 2),
        ('封印大殿', (('千鬼王', 3133, 10, 6), ('守灵者', 3136, 4, 2)), 3)),
    9: (('孤城外围', (('孤城守卫', 3155, 2, 1),), 0),
        ('孤城长街', (('冰雪之灵', 3137, 3, 2), ('寒冰守卫', 3156, 2, 1)), 2),
        ('孤城城主', (('孤城城主', 3133, 9, 6), ('冰雪之灵', 3137, 3, 2)), 3)),
}

DAILY_SCENES = {
    1: (8100,), 2: (8119,), 3: (8077,),
    4: (8070, 8071, 8072, 8073, 8074),
    5: (8102,), 6: (2416,),
    7: (8073, 8074, 8071, 8072),
    8: (8023, 8024, 8025, 8026, 8027),
    9: (8120,),
}

DAILY_META = {
    1: (80, '', '0转80级'), 2: (120, 'rebirth', '2转120级'), 3: (80, '', '80级'),
    4: (100, '', '100级'), 5: (160, 'ascension', '飞升160级'),
    6: (160, 'ascension', '飞升160级'), 7: (150, 'sanctification', '封圣150级'),
    8: (160, 'sanctification', '封圣160级'), 9: (160, 'ascension', '飞升160级'),
}


def daily_rewards():
    try:
        doc = json.loads((ROOT / 'native946_daily_dungeon_data.json').read_text('utf8'))
    except (OSError, ValueError):
        return {}
    out = {}
    for row in doc.get('dungeons') or ():
        total = {}
        for reward in row.get('rewards') or ():
            kind, amount = int(reward['kind']), int(reward['amount'])
            total[kind] = total.get(kind, 0) + amount
        out[int(row['index'])] = total
    return out


def daily_routes():
    rewards = daily_rewards()
    routes = {}
    for key, waves in DAILY_WAVES.items():
        scenes = DAILY_SCENES[key]
        level, cultivation, grade = DAILY_META[key]
        wave_rows = []
        for index, (label, lineup, interval) in enumerate(waves):
            scene = scenes[min(index, len(scenes) - 1)]
            wave_rows.append((scene, label, lineup, interval))
        routes[key] = dict(level=level, cultivation=cultivation, grade=grade,
                           experience=level * 20, gold=level * 3,
                           rewards=rewards.get(key, {}), waves=tuple(wave_rows))
    return routes


# 每周副本 10/12/13/14/28：场景取自 946 info_scene，阵容与经验/现金为本机规则。
WEEKLY_WAVES = {
    10: ((8529, '火焰山', (('火焰山土地', 3155, 2, 1), ('火云小妖', 3132, 3, 2)), 0),
         (8530, '芭蕉洞', (('芭蕉洞侍女', 3156, 3, 2), ('铁扇公主', 3136, 6, 4)), 2),
         (8529, '再借芭蕉扇', (('牛魔王', 3133, 10, 6), ('铁扇公主', 3136, 5, 3)), 3)),
    11: ((8660, '地不动境', (('地不动境守卫', 3155, 4, 2),), 0),
         (8661, '风不止境', (('风不止境守卫', 3132, 5, 3),), 2),
         (8662, '火不灭境', (('火不灭境守卫', 3137, 5, 3),), 2),
         (8663, '水不竭境', (('水不竭境守卫', 3135, 5, 3), ('时轮法身', 3133, 10, 6)), 3)),
    12: ((8523, '竹节山', (('狮奴', 3156, 2, 1), ('黄狮精', 3155, 5, 3)), 0),
         (8524, '玉华州王府', (('王府护卫', 3158, 3, 2), ('黄狮精', 3155, 5, 3)), 2),
         (8523, '九灵元圣', (('九灵元圣', 3133, 12, 7), ('狮奴', 3156, 3, 2)), 3)),
    13: ((8541, '三清道场', (('虎力大仙', 3155, 4, 2), ('鹿力大仙', 3156, 4, 2)), 0),
         (8541, '斗法', (('羊力大仙', 3158, 5, 3), ('虎力大仙', 3155, 4, 2)), 2),
         (8541, '三清显圣', (('三清法身', 3133, 12, 7), ('羊力大仙', 3158, 4, 2)), 3)),
    14: ((8769, '双生之境', (('白夜之影', 3136, 4, 2),), 0),
         (8772, '双生煞境·阴', (('双生煞阴', 3135, 6, 3),), 2),
         (8773, '双生煞境·阳', (('双生煞阳', 3132, 6, 3),), 2),
         (8769, '双生之主', (('双生之主', 3133, 12, 7), ('白夜之影', 3136, 4, 2)), 3)),
    28: ((2459, '般若心境', (('心境守卫', 3158, 3, 2),), 0),
         (2459, '般若心魔', (('般若心魔', 3136, 6, 4),), 2),
         (2459, '心魔之主', (('心魔之主', 3133, 12, 7), ('般若心魔', 3136, 4, 2)), 3)),
}

WEEKLY_META = {
    10: (140, 'ascension', '飞升140级'), 11: (140, 'ascension', '飞升140级'),
    12: (180, 'ascension', '飞升180级'),
    13: (165, 'sanctification', '封圣165级'), 14: (180, 'ascension', '飞升180级'),
    28: (180, 'sanctification', '封圣180级'),
}
WEEKLY_KEYS = frozenset(WEEKLY_META)


def dungeon_rewards():
    try:
        doc = json.loads((ROOT / 'native946_dungeon_catalog.json').read_text('utf8'))
    except (OSError, ValueError):
        return {}
    out = {}
    for row in doc.get('DungeonConfig') or ():
        total = {}
        for kind, amount in row.get('Rewards') or ():
            kind = int(kind)
            if kind >= 900000:
                continue
            total[kind] = total.get(kind, 0) + max(1, int(amount))
        out[int(row['Index'])] = total
    return out


def weekly_routes():
    rewards = dungeon_rewards()
    routes = {}
    for key, waves in WEEKLY_WAVES.items():
        level, cultivation, grade = WEEKLY_META[key]
        routes[key] = dict(level=level, cultivation=cultivation, grade=grade,
                           experience=level * 24, gold=level * 4,
                           rewards=rewards.get(key, {}), waves=waves,
                           weekly=True)
    return routes


# Locally authored encounters on preinstalled scenes. The battle roster entries
# describe display shape, health in ordinary attacks, and bell credit.
ROUTES = {
    25: dict(level=180, cultivation='ascension', grade='飞升180级', experience=3800, gold=480,
             waves=(
                 (8716, '巡阵', (('寻隙阵灵', 2108, 2, 1), ('护阵阵灵', 2107, 2, 1)), 0),
                 (8717, '破阵', (('回响阵灵', 2052, 3, 2), ('护阵阵灵', 2107, 2, 1)), 3),
                 (8718, '镇阵', (('镇阵幻影', 2090, 6, 4), ('回响阵灵', 2108, 2, 2)), 2),
             )),
    26: dict(level=165, cultivation='sanctification', grade='封圣165级', experience=4200, gold=520,
             waves=tianpeng_waves()),
}
ROUTES.update(weekly_routes())
ROUTES.update(daily_routes())


def _unit(unit):
    """把覆盖文件里的数组还原成 lineup 元组，字段缺省时用默认值。"""
    if not isinstance(unit, (list, tuple)) or len(unit) < 2:
        raise ValueError('阵容条目至少要有名称和造型')
    name = str(unit[0] or '')
    shape = int(unit[1])
    blows = max(1, int(unit[2])) if len(unit) > 2 and unit[2] is not None else 1
    credit = int(unit[3]) if len(unit) > 3 and unit[3] is not None else 0
    skills = ()
    if len(unit) > 4 and unit[4]:
        skills = tuple(int(sid) for sid in unit[4])
    count = 1
    if len(unit) > 5 and unit[5]:
        count = max(1, min(int(unit[5]), 10))
    if not skills and count == 1:
        return (name, shape, blows, credit)
    return (name, shape, blows, credit, skills, count)


def apply_overrides(routes=None):
    """把工作台写出的阵容覆盖叠加上去；文件不存在或损坏时原样返回。"""
    routes = ROUTES if routes is None else routes
    try:
        doc = json.loads(OVERRIDES.read_text('utf8'))
    except (OSError, ValueError):
        return routes
    if not isinstance(doc, dict):
        return routes
    patches = doc.get('routes') or {}
    if not isinstance(patches, dict):
        return routes
    for raw_key, waves in patches.items():
        try:
            route = routes[int(raw_key)]
        except (KeyError, TypeError, ValueError):
            continue
        current = list(route['waves'])
        if not isinstance(waves, dict):
            continue
        for raw_index, patch in waves.items():
            try:
                position = int(raw_index)
            except (TypeError, ValueError):
                continue
            if not 0 <= position < len(current) or not isinstance(patch, dict):
                continue
            scene, label, lineup, interval = current[position]
            if isinstance(patch.get('scene'), int) and patch['scene'] in SCENES and not any(
                    w[0] == patch['scene'] for other in routes.values() if other is not route for w in other['waves']):
                scene = patch['scene']
            if isinstance(patch.get('label'), str) and patch['label']:
                label = patch['label']
            if isinstance(patch.get('interval'), int):
                interval = patch['interval']
            rows = patch.get('lineup')
            if isinstance(rows, list) and rows:
                try:
                    units = tuple(_unit(unit) for unit in rows)
                    if sum(u[5] if len(u)>5 else 1 for u in units) <= 10:
                        lineup = units
                except (TypeError, ValueError, OverflowError):
                    pass          # 手改坏的覆盖只丢这一场，不拖垮整个副本
            current[position] = (scene, label, lineup, interval)
        route['waves'] = tuple(current)
    return routes


ROUTES = apply_overrides(ROUTES)

# 挑战玩法 15-19/27 与其它秘境 20-24：场景取自 946 info_scene，阵容与经验/现金为本机规则。
STEP5_WAVES = {
    15: ((8546, '魔狱一层', (('魔狱守卫', 3158, 3, 2),), 0),
         (8546, '魔狱二层', (('魔狱妖将', 3155, 6, 3),), 2),
         (8546, '魔狱之主', (('魔狱之主', 3133, 12, 7), ('魔狱妖将', 3155, 4, 2)), 3)),
    16: ((8515, '战火天宫', (('天兵', 2067, 3, 2), ('天将', 2068, 3, 2)), 0),
         (8516, '灵霄殿', (('灵霄守卫', 3155, 6, 3),), 2),
         (8515, '天宫神将', (('天宫神将', 3133, 12, 7), ('天将', 2068, 4, 2)), 3)),
    17: ((8089, '乾天境一层', (('幻境守卫', 3158, 3, 2),), 0),
         (8089, '守护幻影', (('守护幻影', 3136, 6, 4),), 2),
         (8089, '玄天之主', (('玄天之主', 3133, 12, 7), ('守护幻影', 3136, 4, 2)), 3)),
    18: ((2223, '第一波', (('挑战守卫', 3158, 3, 2),), 0),
         (2223, '第三波', (('挑战妖将', 3155, 5, 3),), 2),
         (2223, '第五波', (('挑战妖王', 3136, 7, 4),), 2),
         (2223, '第七波', (('挑战之主', 3133, 12, 7),), 3)),
    19: ((2223, '生肖试炼一', (('生肖守护神·鼠', 3158, 4, 2),), 0),
         (2223, '生肖试炼二', (('生肖守护神·牛', 3155, 6, 3),), 2),
         (2223, '生肖试炼三', (('生肖守护神·虎', 3133, 10, 6),), 3)),
    20: ((2030, '扶摇殿外', (('殿前守卫', 3158, 3, 2),), 0),
         (2030, '扶摇殿内', (('扶摇侍女', 3156, 5, 3),), 2),
         (2030, '扶摇殿主', (('扶摇殿主', 3133, 12, 7), ('扶摇侍女', 3156, 4, 2)), 3)),
    21: ((8040, '无极之门', (('炼狱守卫', 3155, 4, 2),), 0),
         (8042, '宝盒之钥', (('炼狱妖将', 3136, 6, 4),), 2),
         (8044, '炼狱之心', (('炼狱之主', 3133, 12, 7), ('炼狱妖将', 3136, 4, 2)), 3)),
    22: ((8052, '了然之境', (('境中守卫', 3158, 3, 2),), 0),
         (2251, '泉之源', (('泉眼守卫', 3156, 5, 3),), 2),
         (2250, '寒冰居', (('分水将军', 3133, 12, 7), ('泉眼守卫', 3156, 4, 2)), 3)),
    23: ((8057, '万蝎窟入口', (('蝎妖', 3155, 3, 2),), 0),
         (8057, '万蝎窟深处', (('蝎将', 3136, 6, 4),), 2),
         (8057, '无当老母', (('无当老母', 3133, 12, 7), ('蝎将', 3136, 4, 2)), 3)),
    24: ((8052, '了然之境', (('忘泉灵', 3158, 3, 2),), 0),
         (2251, '泉之源', (('三位龙子', 3136, 7, 4),), 2),
         (2250, '寒冰居', (('分水将军', 3133, 12, 7), ('忘泉灵', 3158, 4, 2)), 3)),
    27: ((8654, '轮回一层', (('轮回守卫', 3158, 3, 2),), 0),
         (8654, '轮回二层', (('轮回妖将', 3155, 6, 3),), 2),
         (8654, '轮回之主', (('轮回之主', 3133, 12, 7), ('轮回妖将', 3155, 4, 2)), 3)),
}

STEP5_META = {
    15: (120, 'ascension', '飞升120级', False, False),
    16: (170, 'sanctification', '封圣170级', True, False),
    17: (140, 'sanctification', '封圣140级', True, False),
    18: (165, 'ascension', '飞升165级', True, False),
    19: (165, 'sanctification', '封圣165级', True, True),
    20: (130, 'rebirth', '2转130级', False, False),
    21: (130, 'ascension', '飞升130级', False, False),
    22: (130, 'rebirth', '2转130级', False, False),
    23: (130, 'ascension', '飞升130级', False, False),
    24: (130, 'ascension', '飞升130级', False, False),
    27: (140, 'ascension', '飞升140级', False, False),
}
STEP5_KEYS = frozenset(STEP5_META)


def step5_routes():
    rewards = dungeon_rewards()
    routes = {}
    for key, waves in STEP5_WAVES.items():
        level, cultivation, grade, weekly, weekend = STEP5_META[key]
        routes[key] = dict(level=level, cultivation=cultivation, grade=grade,
                           experience=level * 22, gold=level * 3,
                           rewards=rewards.get(key, {}), waves=waves,
                           weekly=weekly, weekend=weekend)
    return routes


ROUTES.update(step5_routes())
