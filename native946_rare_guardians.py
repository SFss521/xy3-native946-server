"""珍稀守护进阶 / 炼技 / 重置（皇城袁客师的原生面板）。

规则来自客户端「进阶合成说明」与「守护炼技说明」两块帮助面板：

进阶合成
  1. 副守护永久消失；
  2. 每只珍稀守护可以进行 10 次进阶合成；
  3. 每次固定增加成长 0.05（`summons.growth_base` 以 1/1000 为单位，即 +50）；
  4. 按副守护的类型增加珍稀守护的初值：根骨→气血、灵性→法力、力量→攻击、敏捷→速度；
  5. 可以选择吸附副守护的天赋技能，成功率 100%；
  6. 最多拥有 2 个吸附技能，已满时继续吸附会随机顶替一个；
  7. 单场战斗最多上场 1 只珍稀守护（战斗侧限制，这里不重复处理）。

守护炼技
  1. 只有完成过进阶的珍稀守护才能炼技，炼技不改资质与成长；
  2. 副守护在炼技完成后永久消失；
  3. 只能改「进阶吸附」得到的技能，不动天赋技能；
  4. 吸附技能不足 2 个时直接从副守护取得对应技能；等于 2 个时任选一个替换。

规则 4 的「类型」取 `summons.direction`——属性面板上显示的「根骨方向 /
灵性方向 / 力量方向 / 敏捷方向」就是它。官方 2024-08-28 维护公告补充了
「使用单一方向的超级守护作为副守护时，对应初值提升更多」，所以单一方向只加
对应那一项（5%），复合方向（如灵性力量）两项各加一点（2%），不再是四项铺开。
转移量没有官方数值表，比例取 `ATTR_RATIO` / `ATTR_SPLIT_RATIO`。
"""

from __future__ import annotations

import json
from pathlib import Path
from random import Random, randrange
from time import monotonic

RARE_GRADE = '珍稀'
ADVANCE_MAX = 10
# 官方 2024-08-28 公告「珍稀守护进阶」：成长初值为 1.5，每次进阶固定提升 0.05，
# 最大为 2.0。growth_base 以 1/1000 为单位。
#   0 级成长 1.2 → 满级叠等级加成后正好 1.5（`guardian_growth` 里封顶到 1.5）；
#   每次进阶在封顶值上再 +0.05，10 次到 2.0。
GROWTH_BASE = 1200        # 0 级成长（初值折算也用这一档）
GROWTH_MAX = 2000         # 进阶后最高 2.0（满级 1.5 + 10×0.05）
GROWTH_STEP = 50          # 每次进阶 +0.05
# 官方第 4 条「根据副宠的类型增加珍稀守护的初值」：单一方向副守护只加一项，
# 加得多；复合方向（根骨灵性…）两项一起加，每项少一些。
ATTR_RATIO = 5            # 单一方向：副守护对应初值的 5%
ATTR_SPLIT_RATIO = 2      # 复合方向：两项各 2%
ABSORB_MAX = 2
# 种族表里的自带技能字段（按转生阶段）：0 级 / 50 级 / 100 级 / 1 转 100 级 / 2 转 120 级。
INNATE_FIELDS = ('sk0', 'sk50', 'sk100', 'sk1100', 'sk2120')
# 吸附技能只按先后顺序对应守护技能页第一排第 4/5 格的「领悟」入口；
# 进阶合成时并不直接装进技能格，玩家要去守护页点「悟」才会学会。
ABSORB_SLOTS = (4, 5)
ATTR_COLUMNS = ('initial_hp_adj', 'initial_mp_adj', 'initial_attack_adj', 'initial_speed_adj')
# 副守护类型：`summons.direction` 就是属性面板上那个「XX方向」
# （native946_summons.base_packet 的 ValueTypeName 用同一张 1~10 表）。
# 官方「进阶合成说明」第 4 条只列根骨/灵性/力量/敏捷四项；复合方向（根骨灵性、
# 力量敏捷…）两项都算，单一方向只动一项但每项加得多。
DIRECTIONS = {
    1: (('根骨', 'initial_hp_adj'),),
    2: (('灵性', 'initial_mp_adj'),),
    3: (('力量', 'initial_attack_adj'),),
    4: (('敏捷', 'initial_speed_adj'),),
    5: (('根骨', 'initial_hp_adj'), ('灵性', 'initial_mp_adj')),
    6: (('根骨', 'initial_hp_adj'), ('力量', 'initial_attack_adj')),
    7: (('根骨', 'initial_hp_adj'), ('敏捷', 'initial_speed_adj')),
    8: (('灵性', 'initial_mp_adj'), ('力量', 'initial_attack_adj')),
    9: (('灵性', 'initial_mp_adj'), ('敏捷', 'initial_speed_adj')),
    10: (('力量', 'initial_attack_adj'), ('敏捷', 'initial_speed_adj')),
}
# direction 缺失（老数据/导入数据）时的兜底：先看加点，再看初值。
KIND_COLUMNS = (
    ('cor', '根骨', 'initial_hp_adj'),
    ('mag', '灵性', 'initial_mp_adj'),
    ('strength', '力量', 'initial_attack_adj'),
    ('speed', '敏捷', 'initial_speed_adj'),
)
# 初值列 -> 面板行名 / 公式属性名 / 种族上限键
INITIAL_FIELDS = (
    ('hp', 'initial_hp_adj', 'cor', 'hp_max'),
    ('mp', 'initial_mp_adj', 'mag', 'mp_max'),
    ('attack', 'initial_attack_adj', 'str', 'att_max'),
    ('speed', 'initial_speed_adj', 'spe', 'dod_max'),
)


def kind_of(pet):
    """副守护的类型：优先 `direction`，返回全部 (中文名, 初值列)。

    面板上的「根骨方向 / 根骨灵性 / 力量敏捷」就是这一列，官方进阶说明
    说的「副宠的类型」也指它；`direction` 为空的老数据才退回加点/初值判断。
    """
    pet = dict(pet)
    entry = DIRECTIONS.get(int(pet.get('direction') or 0))
    if entry is not None:
        return entry
    level = int(pet.get('level') or 0)
    trained = [int(pet.get(column) or 0) - level for column, _, _ in KIND_COLUMNS]
    if max(trained) > 0:
        index = max(range(len(trained)), key=lambda position: trained[position])
    else:
        initial = [int(pet.get(column) or 0) for _, _, column in KIND_COLUMNS]
        index = max(range(len(initial)), key=lambda position: initial[position])
    _, name, column = KIND_COLUMNS[index]
    return ((name, column),)


def kind_columns(pet):
    """副守护这次进阶要加成的初值列（单一方向一项，复合方向两项）。"""
    return [column for _, column in kind_of(pet)]


def kind_column(pet):
    """副守护类型对应要加成的初值列（复合方向取主方向，兼容旧调用）。"""
    return kind_columns(pet)[0]


def kind_name(pet):
    """类型的中文名（复合方向拼成「灵性力量」这样）。"""
    return ''.join(name for name, _ in kind_of(pet))


def kind_ratios(pet):
    """每一列要加的比例：单一方向 5%，复合方向两项各 2%。"""
    columns = kind_columns(pet)
    ratio = ATTR_RATIO if len(columns) == 1 else ATTR_SPLIT_RATIO
    return [(column, ratio) for column in columns]


def increments(main, sub):
    """这次进阶每项初值系数要加多少（副守护对应初值 × 比例，至少 +1）。"""
    steps = {}
    for column, ratio in kind_ratios(sub):
        value = int(sub.get(column) or 0)
        steps[column] = max(1, value * ratio // 100) if value else 0
    return steps


def initial_values(pet):
    """0 级初值：面板「气血初值…」四行的显示值，返回 (当前值, 上限值)。

    客户端「0级初值」面板写的是「该守护0级极品值」，所以按 0 级、0 加点、0 级
    成长（1.2）折算，而不是直接把 `initial_*_adj` 那个千分比系数摆出来：
    逆·金角银角 2400/1500/1700/2150 折出来正是 1493/3167/515/150。
    """
    from native946_growth import KINDS, guardian_value, species

    native = species(int(pet['type']))
    direction = int(pet.get('direction') or 0)
    if direction not in native.get('direction', []):
        direction = int(native['direction'][0])
    coefficients = KINDS[int(native['kind_calc'])][str(direction)][:4]
    growth = GROWTH_BASE / 1000
    values, maximums = {}, {}
    for index, (name, column, attr, cap) in enumerate(INITIAL_FIELDS):
        maximum = int(native[cap])
        base = coefficients[index]
        values[name] = guardian_value(attr, base, int(pet.get(column) or 0) / 1000, 0, 0,
                                      0, growth, 0, maximum)
        maximums[name] = guardian_value(attr, base, maximum / 1000, 0, 0, 0,
                                        growth, 0, maximum)
    return values, maximums


def preview_adds(main, sub):
    """主守护放进这只副守护后，每项初值会涨多少（面板 Add 行的 +N）。"""
    before, _ = initial_values(main)
    steps = increments(main, sub)
    after_pet = dict(main)
    for column, step in steps.items():
        after_pet[column] = int(main.get(column) or 0) + step
    after, _ = initial_values(after_pet)
    return {name: max(0, after[name] - before[name]) for name in before}


def display_growth(pet, advances=None):
    """面板「守护成长」行：当前成长率（珍稀 1.5 起，进阶 +0.05，最多 2.0）。

    传入 `advances`（进阶次数）时按次数折算，不再信任 `summons.growth_base`：
    老档里这个字段被历史上几次「每次 +0.05」的写法叠出过 1.28/1.42 这种半格值，
    面板就会显示 1.58 / 1.72 这种不是 1.5+0.05n 的数。官方口径只有「1.5 起，
    每次固定 +0.05」，所以这里直接用 0 级 1.2 + 等级加成 0.3 = 1.5 起算。
    """
    from native946_growth import guardian_growth

    pet = dict(pet)
    if advances is not None and is_rare(pet.get('type')):
        pet['growth_base'] = GROWTH_BASE + GROWTH_STEP * int(advances)
    return round(guardian_growth(pet) / 1000, 3)



def _slot_skill(db, sid, position):
    """吸附池里对应第 4/5 格的技能编号（没有就是 None）。"""
    if int(position) not in ABSORB_SLOTS:
        return None
    absorbed = state(db, sid)['absorbed']
    index = ABSORB_SLOTS.index(int(position))
    return absorbed[index] if index < len(absorbed) else None


def _migrate_absorbed(db, sid, absorbed):
    """旧档里被直接装进「特殊技能」格的吸附技能转为「待领悟」。

    保留 native_innate_training 里的等级/经验（玩家已经学会），只删掉
    native_guardian_jing_books 里的自动安装记录；新吸附技能只写进阶池。
    """
    from native946_innate_training import schema as jing_schema

    jing_schema(db)
    for skill in absorbed:
        db.execute('DELETE FROM native_guardian_jing_books WHERE summon_id=? AND skill=?',
                   (int(sid), int(skill)))


def _clear_absorbed(db, sid, absorbed):
    """重置：连吸附池与已领悟的吸附技能一起清掉。"""
    from native946_innate_training import schema as jing_schema

    jing_schema(db)
    for skill in absorbed:
        db.execute('DELETE FROM native_guardian_jing_books WHERE summon_id=? AND skill=?',
                   (int(sid), int(skill)))
        db.execute('DELETE FROM native_innate_training WHERE summon_id=? AND skill=?',
                   (int(sid), int(skill)))


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS native_rare_guardian('
               'summon_id INTEGER PRIMARY KEY,'
               'advances INTEGER NOT NULL DEFAULT 0,'
               'absorbed TEXT NOT NULL DEFAULT "",'
               'base_growth INTEGER NOT NULL DEFAULT 0,'
               'base_hp INTEGER NOT NULL DEFAULT 0,'
               'base_mp INTEGER NOT NULL DEFAULT 0,'
               'base_attack INTEGER NOT NULL DEFAULT 0,'
               'base_speed INTEGER NOT NULL DEFAULT 0)')
    _migrate_growth(db)


def _migrate_growth(db):
    """老档珍稀守护的成长基准对齐到官方口径。

    早先生成器按种族表 `grow 100/100` 给了 1.0（1000），官方是「成长初值 1.5」
    ——0 级 1.2、满级 1.5、进阶每档 +0.05 到 2.0。不迁过来面板会显示 1，
    初值也会按 1.0 折算（气血 1260 而不是 1493）。
    """
    from native946_growth import DATA

    kinds = [int(kind) for kind, row in DATA['summon_species'].items()
             if int(row.get('kind') or 0) == 13]
    if not kinds:
        return
    marks = ','.join('?' for _ in kinds)
    guard = 'type IN (%s)' % marks
    db.execute('UPDATE summons SET growth_base=? WHERE growth_base<? AND ' + guard,
               (GROWTH_BASE, GROWTH_BASE, *kinds))
    # 有进阶记录的按次数对齐（1200 + 50×次数），把历史上「+0.04」「+0.22」这类
    # 叠歪的值一次性拉回来；没有记录的按最近的 0.05 档吸附。
    if _ready(db):
        db.execute('UPDATE summons SET growth_base=? + ?*COALESCE((SELECT advances FROM '
                   'native_rare_guardian WHERE summon_id=summons.id),0) WHERE ' + guard,
                   (GROWTH_BASE, GROWTH_STEP, *kinds))
    db.execute('UPDATE summons SET growth_base=? + ?*((growth_base-?+?)/?) WHERE '
               'growth_base>=? AND ' + guard,
               (GROWTH_BASE, GROWTH_STEP, GROWTH_BASE, GROWTH_STEP // 2, GROWTH_STEP,
                GROWTH_BASE, *kinds))


def _ready(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='native_rare_guardian'").fetchone())


def state(db, sid):
    """进阶状态：次数、已吸附技能、进阶前的基准值（重置用）。"""
    if not _ready(db):
        return dict(summon_id=int(sid), advances=0, absorbed=[], base={})
    row = db.execute('SELECT * FROM native_rare_guardian WHERE summon_id=?', (sid,)).fetchone()
    if row is None:
        return dict(summon_id=int(sid), advances=0, absorbed=[], base={})
    return dict(summon_id=int(row['summon_id']),
                advances=int(row['advances']),
                absorbed=[int(value) for value in str(row['absorbed'] or '').split(',') if value],
                base=dict(growth=int(row['base_growth']), hp=int(row['base_hp']),
                          mp=int(row['base_mp']), attack=int(row['base_attack']),
                          speed=int(row['base_speed'])))


def _save(db, sid, *, advances, absorbed, base):
    db.execute('INSERT INTO native_rare_guardian(summon_id,advances,absorbed,base_growth,'
               'base_hp,base_mp,base_attack,base_speed) VALUES(?,?,?,?,?,?,?,?) '
               'ON CONFLICT(summon_id) DO UPDATE SET advances=excluded.advances,'
               'absorbed=excluded.absorbed,base_growth=excluded.base_growth,'
               'base_hp=excluded.base_hp,base_mp=excluded.base_mp,'
               'base_attack=excluded.base_attack,base_speed=excluded.base_speed',
               (sid, advances, ','.join(str(v) for v in absorbed), base.get('growth', 0),
                base.get('hp', 0), base.get('mp', 0), base.get('attack', 0), base.get('speed', 0)))


# ---------------------------------------------------------------- 数据查询

def talent_pool(kind):
    """副守护的「天赋技能」：种族表里 **全部自带技能**。

    官方 2024-08-28 公告第 5 条：「这两个技能格需要通过守护进阶从副守护的
    **自带技能**中吸附得到，被吸附的技能必须是副守护的天生自带技能，不可以是
    后天学习的技能」。自带技能按转生阶段存在种族表的五个字段里：
    `sk0`（天生）、`sk50`、`sk100`、`sk1100`、`sk2120`（2 转 120 级）。
    公告里神珍铁写的「霸者无双、剑胆琴心、贯天撼海、玉山佛甲、定海神珍」
    正是 4140 / 306 / 4814 / 370 / 4815 这五个，一一对应。

    早先只取 `sk2120`，面板的技能选择里就只剩一个技能（截图里 1/1 且图标
    是默认头像），玩家看不到其余四个可吸附的自带技能。
    """
    from native946_growth import DATA

    row = DATA['summon_species'].get(str(int(kind))) or {}
    pool = []
    for field in INNATE_FIELDS:
        for value in row.get(field) or []:
            skill = int(value)
            if skill and skill not in pool:
                pool.append(skill)
    return pool


def skill_name(skill):
    path = Path(__file__).with_name('native946_guardian_innate_data.json')
    try:
        data = json.loads(path.read_text('utf8'))
    except (OSError, ValueError):
        return str(skill)
    for section in ('skills', 'staged_skills'):
        row = (data.get(section) or {}).get(str(int(skill)))
        if row:
            return str(row.get('name') or skill)
    return str(skill)


def _locked(game, db, cid, sid):
    from native946_court_npcs import _locked_summons

    return sid in _locked_summons(db, cid)


def species_kind(kind):
    """种族表里的品阶：13 = 珍稀守护，3 = 超级守护，2 = 高级守护。

    客户端 `SummonScoreLevel` 那份评分档（`guardian_grade`）对 33xx 的新守护
    标得和种族表不一致（把万圣灞波儿奔标成「珍稀」），珍稀进阶只认种族表。
    """
    from native946_growth import DATA

    return int((DATA['summon_species'].get(str(int(kind))) or {}).get('kind') or 0)


def is_rare(kind):
    return species_kind(kind) == 13


def is_super(kind):
    return species_kind(kind) == 3


# ---------------------------------------------------------------- 结算

def _done(game, message, sid=0, *, panel=None):
    """结算收尾。

    `panel` 传 (main_id, sup_id, sup_json) 时额外回一包 4349：
    视频里每点一次「进阶合成」，面板上的「剩余进阶N次」会减一，原先的
    「?」格会直接变成刚吸附的技能图标，靠重推 4349 才能实现。
    """
    from native946_codec import screen_notice

    def build():
        replies = [*game.progression.item_packets(), *game.summons.sync()]
        if sid:
            replies.append(game.summons.stunt_packet(int(sid)))
            replies.extend(game.summons.info_packets(int(sid)))
        if panel is not None:
            from native946_court_native import _upgrade_info_packet

            replies.append(_upgrade_info_packet(game, panel[0], panel[1],
                                                sup_json=panel[2]))
        replies.append(screen_notice(message))
        return replies

    return game.defer_packets(build)


def advance(game, main_id, sub_id, *, absorb=True):
    """进阶合成：消耗副守护，成长 +0.05、初值按副守护类型增加、可吸附天赋技能。"""
    if game.battle:
        raise ValueError('请先结束战斗再进行进阶合成。')
    main_id, sub_id = int(main_id), int(sub_id)
    if not main_id or not sub_id:
        raise ValueError('请先在面板里选好主守护与副守护。')
    if main_id == sub_id:
        raise ValueError('主守护与副守护不能是同一只。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        schema(db)
        if _locked(game, db, cid, main_id) or _locked(game, db, cid, sub_id):
            raise ValueError('加锁的守护无法进阶，请先解锁。')
        main = game.summons._owned(db, main_id)
        sub = game.summons._owned(db, sub_id)
        if not is_rare(main['type']):
            raise ValueError('主守护必须是珍稀守护。')
        if not is_super(sub['type']):
            raise ValueError('副守护必须是超级守护。')
        current = state(db, main_id)
        if current['advances'] >= ADVANCE_MAX:
            raise ValueError('这只珍稀守护已经完成 10 次进阶合成。')
        base = current['base'] or dict(growth=int(main['growth_base']),
                                       hp=int(main['initial_hp_adj']),
                                       mp=int(main['initial_mp_adj']),
                                       attack=int(main['initial_attack_adj']),
                                       speed=int(main['initial_speed_adj']))
        growth = min(GROWTH_BASE + GROWTH_STEP * (current['advances'] + 1), GROWTH_MAX)
        # 官方第 4 条：按副守护的类型加初值（根骨→气血、灵性→法力、力量→攻击、
        # 敏捷→速度）；单一方向只加一项加得多，复合方向两项各加一点。
        values = {name: int(main[name]) for name in ATTR_COLUMNS}
        for column, step in increments(main, sub).items():
            values[column] += step
        db.execute('UPDATE summons SET growth_base=?,initial_hp_adj=?,initial_mp_adj=?,'
                   'initial_attack_adj=?,initial_speed_adj=? WHERE id=?',
                   (growth, values['initial_hp_adj'], values['initial_mp_adj'],
                    values['initial_attack_adj'], values['initial_speed_adj'], main_id))
        absorbed = list(current['absorbed'])
        gained = None
        replaced = None
        if absorb:
            pool = [skill for skill in talent_pool(sub['type'])]
            chosen = (pool[0] if pool else 0) if isinstance(absorb, bool) else int(absorb)
            if chosen:
                if pool and chosen not in pool:
                    raise ValueError('副守护没有这个天赋技能。')
                gained = chosen
                if len(absorbed) < ABSORB_MAX:
                    absorbed.append(gained)
                else:
                    index = Random('%s:absorb:%s' % (sub_id, current['advances'])).randrange(ABSORB_MAX)
                    replaced = absorbed[index]
                    absorbed[index] = gained
            _migrate_absorbed(db, main_id, absorbed)
        _save(db, main_id, advances=current['advances'] + 1, absorbed=absorbed, base=base)
        sub_name = sub['name']
        # 副守护马上消失，先缓存面板要用的天赋技能清单；结算后重推 4349，
        # 让「技能进阶」行按视频那样直接显示新填充的图标。
        try:
            from native946_court_native import _empty_json, _info_json

            sub_info = _info_json(game, sub_id, talent=True)
        except (ValueError, KeyError, TypeError):
            # 兜底也必须是结构完整的档案：客户端 json 把 `{}` 解成 nil，
            # 面板遍历它时直接抛 next(nil)，整块区域都不刷新。
            sub_info = _empty_json()
        game.summons.release(sub_id)
    # 原版确认/结算口径：确认框点「确定」后只提示进阶完成与剩余次数；
    # 吸附的技能先在进阶面板「技能进阶」行显示，是否领悟由玩家去守护技能页决定。
    left = ADVANCE_MAX - (current['advances'] + 1)
    message = '恭喜您的守护进阶完成（剩余进阶次数' + str(left) + '次）'
    # 副守护已经完全消失，重推的面板把副位清空。这里发 -1（客户端唯一的
    # 「空位」哨兵，只有它才会显示「+」并跳过副守护档案）；发 0 会被当成
    # 已选中，客户端随后清空 `_summon_info2`，`show_info` 里 `next(nil)` 直接崩。
    return _done(game, message, main_id,
                 panel=(main_id, -1, None))


CONFIRM = 1031                # 原生二次确认框点选项：answer(byte) + session(number)
CONFIRM_PACKET = 1020         # 客户端弹出二次确认对话框：title/notice/option1/option2/session
CONFIRM_TIMEOUT = 60


def request_upgrade(game, main_id, sub_id, skill=0):
    """4353「进阶合成」：先弹原生二次确认框，玩家点「确认」后才真正结算。

    客户端 `click_upgrade_btn`（bin_script 0x10d23c2 proto 15）只发
    `for_caller.s_raresummon_upgrade(id1, id2, replace_skill or select_skill_id or -1)`，
    **不会自己弹确认框**。原端那个「本次进阶…进阶成功后副守护永久消失？确认/取消」
    是服务端用 1020 发的，玩家点了之后客户端回 1031（answer + session）。
    """
    if game.battle:
        raise ValueError('请先结束战斗再进行进阶合成。')
    main_id, sub_id = int(main_id), int(sub_id)
    if not main_id or not sub_id:
        raise ValueError('请先在面板里选好主守护与副守护。')
    if main_id == sub_id:
        raise ValueError('主守护与副守护不能是同一只。')
    cid = game.progression.cid
    with game.progression.transaction(write=False) as db:
        if _locked(game, db, cid, main_id) or _locked(game, db, cid, sub_id):
            raise ValueError('加锁的守护无法进阶，请先解锁。')
        main = game.summons._owned(db, main_id)
        sub = game.summons._owned(db, sub_id)
        if not is_rare(main['type']):
            raise ValueError('主守护必须是珍稀守护。')
        if not is_super(sub['type']):
            raise ValueError('副守护必须是超级守护。')
        current = state(db, main_id)
        if current['advances'] >= ADVANCE_MAX:
            raise ValueError('这只珍稀守护已经完成 10 次进阶合成。')
    skill = int(skill or 0)
    if skill and skill not in talent_pool(sub['type']):
        raise ValueError('副守护没有这个天赋技能。')
    notice = '本次进阶，不仅会提升主守护成长和初值'
    if skill:
        notice += '，而且会增加技能#G' + skill_name(skill) + '#n'
    notice += '，进阶成功后副守护永久消失？'
    token = 1_000_000_000 + randrange(1 << 29)
    game.rare_upgrade_session = dict(main=main_id, sub=sub_id, skill=skill, token=token,
                                     expires=monotonic() + CONFIRM_TIMEOUT)
    try:
        from native946_court_native import _trace

        _trace('ask', 4353, 'confirm main=%s sub=%s skill=%s token=%s'
               % (main_id, sub_id, skill, token))
    except Exception:
        pass
    from native946_codec import packet

    return packet(CONFIRM_PACKET, ['string', 'string', 'string', 'string', 'number'],
                  ['进阶确认', notice, '确认', '取消', token])


def confirm_upgrade(game, reader):
    """1031：确认框里点了「确认」或「取消」。只有 answer=1 才真正扣副守护。"""
    answer = int(reader.take(1)[0])
    token = int(reader.integer())
    reader.finish()
    session = getattr(game, 'rare_upgrade_session', None)
    if not session or int(session['token']) != token or monotonic() >= session['expires']:
        raise ValueError('进阶确认已失效，请重新点击进阶合成。')
    game.rare_upgrade_session = None
    if answer != 1:
        return ()
    return advance(game, session['main'], session['sub'], absorb=session['skill'])


def refine(game, main_id, sub_id, skill=None):
    """炼技：只改进阶吸附来的技能，不动成长与初值。

    第三段是面板里选中的天赋技能编号；不指定时取副守护的第一个天赋技能。
    吸附技能不满 2 个直接加入，已满 2 个按规则随机顶替一个。
    """
    if game.battle:
        raise ValueError('请先结束战斗再进行炼技。')
    main_id, sub_id = int(main_id), int(sub_id)
    if not main_id or not sub_id:
        raise ValueError('请先在面板里选好主守护与副守护。')
    if main_id == sub_id:
        raise ValueError('主守护与副守护不能是同一只。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        schema(db)
        if _locked(game, db, cid, main_id) or _locked(game, db, cid, sub_id):
            raise ValueError('加锁的守护无法炼技，请先解锁。')
        main = game.summons._owned(db, main_id)
        sub = game.summons._owned(db, sub_id)
        if not is_rare(main['type']):
            raise ValueError('主守护必须是珍稀守护。')
        if not is_super(sub['type']):
            raise ValueError('副守护必须是超级守护。')
        current = state(db, main_id)
        if current['advances'] <= 0:
            raise ValueError('这只珍稀守护还没有完成进阶，不能炼技。')
        pool = talent_pool(sub['type'])
        if not pool:
            raise ValueError('副守护没有可炼技的天赋技能。')
        chosen = int(skill or 0) or pool[0]
        if chosen not in pool:
            raise ValueError('副守护没有这个天赋技能。')
        gained = chosen
        absorbed = list(current['absorbed'])
        replaced = None
        if len(absorbed) < ABSORB_MAX:
            absorbed.append(gained)
        else:
            index = Random('%s:refine:%s' % (sub_id, len(absorbed))).randrange(ABSORB_MAX)
            replaced = absorbed[index]
            absorbed[index] = gained
        _migrate_absorbed(db, main_id, absorbed)
        _save(db, main_id, advances=current['advances'], absorbed=absorbed, base=current['base'])
        sub_name = sub['name']
        try:
            from native946_court_native import _empty_json, _info_json

            sub_info = _info_json(game, sub_id, talent=True)
        except (ValueError, KeyError, TypeError):
            # 兜底也必须是结构完整的档案：客户端 json 把 `{}` 解成 nil，
            # 面板遍历它时直接抛 next(nil)，整块区域都不刷新。
            sub_info = _empty_json()
        game.summons.release(sub_id)
    message = ('炼技成功：' + str(main['name']) + '吸附获得' + skill_name(gained))
    if replaced is not None:
        message += '，随机顶替了原来的' + skill_name(replaced)
    message += ('（当前 ' + str(len(absorbed)) + '/' + str(ABSORB_MAX)
                + '，已显示在进阶面板「技能进阶」行）。' + sub_name + '已永久消失。')
    return _done(game, message, main_id,
                 panel=(main_id, -1, None))


def reset(game, main_id):
    """重置：回到进阶前的成长与初值，次数清零、吸附技能清空。"""
    if game.battle:
        raise ValueError('请先结束战斗再重置。')
    main_id = int(main_id)
    if not main_id:
        raise ValueError('请先在面板里选出要重置的珍稀守护。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        schema(db)
        if _locked(game, db, cid, main_id):
            raise ValueError('加锁的守护无法重置，请先解锁。')
        main = game.summons._owned(db, main_id)
        if not is_rare(main['type']):
            raise ValueError('只有珍稀守护可以重置。')
        current = state(db, main_id)
        if current['base']:
            base = current['base']
            db.execute('UPDATE summons SET growth_base=?,initial_hp_adj=?,initial_mp_adj=?,'
                       'initial_attack_adj=?,initial_speed_adj=? WHERE id=?',
                       (base['growth'], base['hp'], base['mp'], base['attack'], base['speed'],
                        main_id))
        db.execute('DELETE FROM native_rare_guardian WHERE summon_id=?', (main_id,))
        _clear_absorbed(db, main_id, current['absorbed'])
    return _done(game, '已重置' + str(main['name']) + '：成长与初值回到进阶前，进阶次数清零、吸附技能清空。',
                 main_id)
