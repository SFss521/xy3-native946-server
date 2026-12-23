"""Native 946 圣心秘法 panels and persistent training and washing."""

import json
from pathlib import Path
from secrets import randbelow

from native946_codec import packet, text_notice
from native946_role_systems import day, give, pay, save, state, take


WIRE_VERSION = 2
MANUAL = 45672
ITEM = dict(name='易筋心法', icon=6379, max_stack=99,
            desc='可用于圣心秘法洗髓，可用意守丹田进度撰写。')
# The client displays these server-supplied values. This is the local balance.
MAX_LEVEL = 10
# 2014-08-20 官方公告《化境新突破》：化境贰境界「圣心秘法可研习 12 级」。
# 客户端 686 的 jing_flag_fengskill 就是这把锁：1=开启的锁，0=未开启的锁
# （module/huajing/开启的锁.tcp、未开启的锁.tcp），锁上的提示为
# 「通过化境，达到贰境界可解锁」。所以 12 级上限与锁一并不再由封圣决定，
# 而是按当前化境境数（progression/cultivation_state 的 jing_stage）判定。
JING_FENG_STAGE = 2
JING_MAX_LEVEL = 12
# 本机口径：每天可研习 80 次，其中前 40 次为高额奖励（每次丹田气 ×1.5）。
TRAIN_TIMES = 80            # 每日研习总次数
HIGH_REWARD_TIMES = 40      # 其中高额奖励的次数
HIGH_REWARD_MULTIPLIER = 1.5
DAILY_TRAIN = TRAIN_TIMES   # 兼容旧引用
TRAIN_QI = 100  # 本机真气经济量级（打坐 +20/次），不改，避免牵连天赋/师门。
TRAIN_EXP = 40000  # 每次研习基础丹田之气（2013-02-08 公告「由30000提升至40000」）。


def train_gain(count):
    """当天第 count 次研习获得的丹田之气：前 40 次 ×1.5，其余基础值。"""
    gain = TRAIN_EXP * HIGH_REWARD_MULTIPLIER if count <= HIGH_REWARD_TIMES else TRAIN_EXP
    return int(gain)


def train_threshold(level):
    """升到下一级所需丹田之气 = (当前等级+10)^6。

    真服实机研修面板：10 级 64,000,000 = 20^6，11 级 85,766,121 = 21^6，
    两个数据点完全吻合（B站视频 BV1v315zcEC2 逐帧读取 + 手机截图交叉验证）。
    原端「丹田气长满后自动升级」，本机按此门槛累进。
    """
    return (level + 10) ** 6


MANUAL_EXP = 100
REQUESTS = set(range(1874, 1883)) | {2817}
WRITES = {1874, 1875, 1877, 1878, 1880, 1882, 2817}
ARGUMENTS = {1874: 0, 1875: 1, 1876: 1, 1877: 2, 1878: 3, 1879: 0,
             1880: 2, 1881: 1, 1882: 2, 2817: 1}

POWER_FAMILIES = {'fire', 'water', 'thunder', 'wind', 'gushu', 'poison', 'wuli',
                  'physical', 'heal', 'attack_buff', 'guard_buff', 'speed_buff',
                  'shock', 'seal', 'disorder', 'faint', 'wenxin', 'jin_gu', 'entangle'}
AFFIXES = {'mana': ('节省法力（千分比）', 10, 60), 'power': ('秘法效果（千分比）', 10, 100)}
# 946 info_hero_school_skill entries with series='圣心秘法'.
SCHOOL_FENG_SKILLS = frozenset({
    1710, 6000, 6002, 6004, 6006, 6008, 6010, 6012, 6014, 6016,
    6018, 6020, 6022, 6024, 6026, 6028, 6030, 6032, 6034, 6036,
    6038, 6105, 6112, 6124, 6133,
})
# 化境贰境界后的“圣心秘法 12 级”由 JING_FENG_STAGE/JING_MAX_LEVEL 接管，
# 这里的 2 只剩历史语义：封圣时一次放开本门派全部秘法，不再按境数逐条领悟。
EXTRA_FENG_STAGE = 2
# 化境伍境界「同时用两个灵络秘法」。
SECOND_PASSIVE_STAGE = 5
PASSIVE_START = {1:6051, 2:6056, 3:6061}
PASSIVE_IDS = frozenset(range(6051,6066))
PASSIVE_INACTIVE, PASSIVE_EQUIPPED = 1, 2
# 946 configs.wdf/505d8e68 (items) and e26764c2 (shared wash result panel).
PASSIVE_WASH_MATERIALS = (45674, 45675)
KEEP_ORIGINAL_COST = 5000
RETALIATION_LIMIT = 50000  # Classic 3.0.851, also in the 946 skill description.
LOCAL_LINGLUO = json.loads(Path(__file__).with_name('native946_lingluo_rules.json').read_text('utf8'))
MANUAL_COSTS = {MANUAL: MANUAL_EXP, **{item: LOCAL_LINGLUO['materials'][str(item)]['dantian']
                                      for item in PASSIVE_WASH_MATERIALS}}


def school_skills(school):
    from native946_role_battle import profile
    from native946_school import EXTRA_SKILLS, base_school

    available = EXTRA_SKILLS.get(base_school(school), ())
    modern = tuple(skill for skill in available if profile(skill)['source'] == 'modern')
    return modern + tuple(skill for skill in available if skill in SCHOOL_FENG_SKILLS and skill not in modern)


# 官服 686 圣心秘法面板是固定 3 列 × 2 行（active_frame1..6），每列画一个门派，
# 列内先基础秘法（上）后进阶秘法（下）；客户端按服务端数组里门派第一次出现的
# 顺序建列（bin_script set_skill6 → add_icon_in_frame），自己不再排序。官服截图
# （女妖/男妖）证实官服按角色种族+性别下发 3 个门派共 5 条秘法，顺序与「本门派
# 优先」无关：
#   女妖：幽冥地府(12) → 白骨洞(10) → 盘丝洞(11)
#   男妖：幽冥地府(12) → 白骨洞(10) → 黑风洞(9)
# 每个种族都是「两个两性共有门派（各 2 条，占前两列）+ 一个性别专属门派（1 条，
# 占第三列）」。共有门派按基础秘法 skill_id 升序（同 info_hero_school_skill 表序），
# 妖族 (12,10) 与官服截图一致，其余种族按同一规律补齐，避免男女专属门派错列
# （本机旧顺序按「本门派优先」排，会把自己性别的门派排到第一列、异性门派顶进来）。
# 魔西天(19) 占第三列：飞升后它顶替了男专属门派的位置。
PANEL_SCHOOLS = {
    1: ((2, 4), 1, 3),      # 方寸山、大唐官府；男化生寺、女掖庭宫
    2: ((12, 10), 9, 11),   # 幽冥地府、白骨洞；男黑风洞、女盘丝洞
    3: ((5, 7), 6, 8),      # 瑶池、东海龙宫；男五庄观、女普陀山
    7: ((18, 17), 15, 16),  # 蜥王殿、不周山；男流光坛、女东岚居
}


def _ordered_feng_skills(character=None, *, panel_order=False):
    """按给定口径排 946 全部圣心秘法。

    panel_order=True 是客户端 686 面板的展示顺序（3 列门派：两性共有门派
    占前两列 + 性别专属门派占第三列）。客户端 sub_panel_skill6 按
    feng_skill_info / levar_more_skill_list 里 school_id 首次出现的顺序建列，
    所以解锁顺序（unlock_order_skills）也直接用这套列序，保证任意化境境数下
    原生 3×2 面板的列不会错位。panel_order=False 保留旧的「本门派优先」口径，
    只用于兜底/对照。
    """
    from native946_role_battle import profile
    from native946_school import EXTRA_SKILLS, base_school

    character = character or {}
    own = base_school(character.get('school', 0))
    race = character.get('race', 0)
    sex = character.get('sex', 0)
    groups = []
    for school, ids in sorted(EXTRA_SKILLS.items()):
        skills = tuple(skill for skill in ids if skill in SCHOOL_FENG_SKILLS)
        if skills:
            groups.append((school, skills))

    # 没入门派（或门派没有圣心秘法）就没有秘法可修，别把别人门派的推给他。
    if not own:
        return ()

    if panel_order:
        spec = PANEL_SCHOOLS.get(race)
        if spec:
            common, male_school, female_school = spec
            if own == 19:
                tail = (19,)
            elif sex == 2:
                tail = (female_school,)
            elif sex == 1:
                tail = (male_school,)
            else:
                tail = (male_school, female_school)
            preferred = tuple(common) + tail
            order = []
            for school in preferred:
                for g_school, skills in groups:
                    if g_school == school:
                        order.extend(skills)
                        break
            # 兜底：本角色种族以外的秘法按原顺序补在后面。客户端 3×2 面板只给
            # 前 3 个门派建列（active_frame1..6），后面这些不会画出来，但保留在
            # levar_more_skill_list 里，保证「全种族接入」的数量不变。
            for school, skills in groups:
                if school not in preferred:
                    order.extend(skills)
            return tuple(dict.fromkeys(order))

    order = []
    for school, skills in groups:
        if school == own:
            order.extend(skills)
    if not order:
        return ()
    for school, skills in groups:
        if school == own:
            continue
        meta = profile(skills[0])
        if meta and meta.get('race') == race:
            order.extend(skills)
    for school, skills in groups:
        order.extend(skills)
    return tuple(dict.fromkeys(order))


def all_feng_skills(character=None):
    """686 面板展示用的 946 全部圣心秘法顺序。

    客户端「圣心秘法」页是按门派分组画格子（门派归属在客户端本地表
    IHERO_SCHOOL_SKILL 的 school_id 上），服务端只下发有哪几条；不下发的门派
    就只剩空位/绿三角。所以「所有种族全部接入」= 24 条（人/妖/仙/新族各 4 个
    门派）全部出现在 feng_skill_info 或 levar_more_skill_list 里。
    """
    return _ordered_feng_skills(character, panel_order=True)


def unlock_order_skills(character=None):
    """研修/战斗解锁顺序与 686 面板一致。

    客户端 sub_panel_skill6（bin_script chunk 0x73b5df34 path 0.28）先把
    feng_skill_info 逐条按 school_id 首次出现的顺序建列（active_frame1..6
    固定 3 列 × 2 行），再处理 levar_more_skill_list；只有前 3 个门派能画进
    列里。所以解锁顺序必须从面板第一列门派开始，否则 0 境时先解本门派会把
    本门派顶到第一列、把原生列序打乱。老存档已研修的秘法由
    available_skills() 额外放行，不受换序影响。
    """
    return _ordered_feng_skills(character, panel_order=True)


def unlocked_count(character):
    """按化境境数逐条解锁：封圣给第 1 条，此后每提升 1 境再解 1 条。"""
    if not character.get('sanctification'):
        return 0
    total = len(unlock_order_skills(character))
    return min(total, 1 + max(0, int(character.get('jing_stage', 0))))


def unlocked_skills(character):
    return unlock_order_skills(character)[:unlocked_count(character)]


def available_skills(character, data):
    """当前可研修/生效的秘法：按化境境数解锁的前缀 + 老存档已登记秘法。

    旧版解锁顺序（本门派优先）留下的研修记录不能因为面板改回原生列序而失效，
    所以已登记在 skill6 数据里的秘法继续放行；新角色没有历史记录时与
    unlocked_skills() 完全一致。
    """
    unlocked = set(unlocked_skills(character))
    saved_skills = set((data or {}).get('skills', ()))
    return tuple(skill for skill in all_feng_skills(character)
                 if skill in unlocked or str(skill) in saved_skills)


def saved(db, cid):
    return state(db, cid, 'skill6', dict(skills={}, pending={}, train_day='', train_count=0,
                                        passive_selections={}, passive_washes={}))


def combat_bonuses(db, cid):
    from native946_role_growth import jing, school
    from native946_training import state as cultivation

    if not cultivation(db, cid)['sanctification']:
        return {}
    race = db.execute('SELECT race FROM characters WHERE id=?', (cid,)).fetchone()[0]
    character = dict(school=school(db, cid), race=race, sanctification=1,
                     jing_stage=jing(db, cid)['level'])
    data = saved(db, cid)
    allowed = set(available_skills(character, data))
    return {int(key): dict(power=20 * (row['level'] - 1) + row['wash'].get('power', 0),
                           mana=row['wash'].get('mana', 0), level=row['level'])
            for key, row in data['skills'].items() if int(key) in allowed}


def learn_primary(db, cid, character):
    """按化境境数把已解锁的圣心秘法按一级登记。

    封圣解第 1 条，之后每 1 境再解 1 条（顺序同 686 原生面板：门派列序
    第一列 → 第二列 → 第三列）。等级仍然靠研修（1875/1876）往上涨，目标数
    跟着秘法等级变。返回是否真的补了条目，调用方据此决定要不要刷新面板。
    """
    character = character if isinstance(character, dict) else dict(
        school=character or 0, sanctification=1, jing_stage=0)
    known = unlocked_skills(character)
    if not known:
        return False
    data = saved(db, cid)
    missing = [skill for skill in known if str(skill) not in data['skills']]
    if not missing:
        return False
    for skill in missing:
        data['skills'][str(skill)] = dict(level=1, exp=0, wash={})
        db.execute('INSERT OR IGNORE INTO learned_skills VALUES(?,?,1)', (cid, skill))
    save(db, cid, 'skill6', data)
    return True


def skill_row(skill, row, character=None):
    from native946_role_battle import cost_description, description, profile

    # 秘法等级决定目标数（base_spell_targets 读 feng_level），面板拿不到
    # 战斗快照里的 role_feng，所以把这一条的等级直接带上。
    actor = dict(character or {}, feng_level=row.get('level', 0))
    return dict(skill_id=skill, skill_exp=row['exp'], skill_level=row['level'],
                desc=description(skill, actor), cost=cost_description(actor, profile(skill)))


def level_cap(character):
    """圣心秘法等级上限：化境贰境界后 12 级，未到则 10 级（2014-08-20 公告）。"""
    return JING_MAX_LEVEL if character.get('jing_stage', 0) >= JING_FENG_STAGE else MAX_LEVEL


def jing_unlocked(character):
    """686 的 jing_flag_fengskill：化境是否已解锁圣心秘法新等级（决定锁图标）。"""
    return int(level_cap(character) > MAX_LEVEL)


def passive_capacity(character):
    return 2 if character.get('jing_stage', 0) >= SECOND_PASSIVE_STAGE else 1


def passive_identity(character):
    return [character['race'], character['sex']]


def passive_progress(character, data):
    first = PASSIVE_START.get(character.get('race'))
    if first is None or not character.get('sanctification'):
        return None, 0, ()
    active = data['skills']
    # 灵络格按「最高一条已解锁圣心秘法的等级」解封；全种族接入后等级最高的那条
    # 可能不是本门派的，所以这里按可用列表取最大值，不再只看本门派。
    allowed = available_skills(character, data)
    highest = max((active[str(skill)]['level'] for skill in allowed
                   if str(skill) in active), default=0)
    selection = data['passive_selections']
    selected = selection.get('skills', ()) if selection.get('identity') == passive_identity(character) else ()
    unlocked = range(first, first + max(0, min(5, highest - 2)))
    equipped = tuple(skill for skill in selected if skill in unlocked)[:passive_capacity(character)]
    return first, highest, equipped


def wash_records(character, data):
    identity = passive_identity(character)
    saved_washes = data['passive_washes']
    if saved_washes.get('identity') == identity:
        return saved_washes
    return dict(identity=identity, current={}, receipts={})


def passive_values(skill, stored):
    return {field['key']: stored.get(field['key'], field['max' if field.get('prefer_lower') else 'min'])
            for field in LOCAL_LINGLUO['skills'][str(skill)]}


def passive_description(skill, values):
    fields = LOCAL_LINGLUO['skills'][str(skill)]
    lines = ['#Y当前灵络属性#n']
    for field in fields:
        current = values[field['key']]
        display = f'{current / 100:.2f}%' if field.get('unit') == 'bp' else f'{current:+d}'
        best = field['min'] if field.get('prefer_lower') else field['max']
        label = '最低消耗' if field.get('prefer_lower') else '最大值'
        lines.append(f'{field["title"]} #G{display}#n' + (f' #Y{label}#n' if current == best else ''))
    return '#r'.join(lines)


def apply_passive_stats(db, cid, character):
    from native946_role_battle import RESIST

    values = {}
    character['role_lingluo'] = values
    if not character['sanctification']:
        return
    data = saved(db, cid)
    _, _, equipped = passive_progress(character, data)
    records = wash_records(character, data)['current']
    for skill in equipped:
        values.update(passive_values(skill, records.get(str(skill), {})))
    for attr in ('attack', 'initiative', 'hpmax', 'mpmax'):
        if attr in values:
            character[attr] = max(0 if attr == 'initiative' else 1, character[attr] + values[attr])
    for kind in ('seal', 'disorder', 'faint', 'thunder'):
        points = values.get(kind + '_resist', 0) + (values.get('human_resist', 0) if kind != 'thunder' else 0)
        if points:
            resist = RESIST[kind]
            character['cultivation'][resist] = character['cultivation'].get(resist, 0) + points
    for attr in ('hp', 'mp'):
        character[attr] = min(character[attr], character[attr + 'max'])


def passive_slot_limit(character, highest):
    """灵络秘法 5 个格位里开几个。

    客户端 dlg_passive_skill_forge 完全按服务端 skill_status 画格子：0 是未开启
    的锁（item/feng.tcp），1 可研习，2 已装备。本机口径：
    - 任意圣心秘法 3 级起开第一格，之后每 1 级开一格（3/4/5/6/7 级）；
    - 化境伍境界（686 第 4 段 jing_flag_passiveskill，伍境公告「同时使用两个
      灵络秘法」）直接把 5 格全部放开，不再要研修到 6、7 级才看得见后两条。
    """
    limit = min(5, max(0, int(highest) - 2))
    if character.get('jing_stage', 0) >= SECOND_PASSIVE_STAGE:
        limit = 5
    return limit


def current_passives(character, data):
    from native946_role_battle import DATA

    first, highest, equipped = passive_progress(character, data)
    if first is None:
        return []
    catalog = DATA['passive_skill_catalog']
    records = wash_records(character, data)['current']
    limit = passive_slot_limit(character, highest)
    rows = []
    for offset, skill in enumerate(range(first, first + 5)):
        key = str(skill)
        status = (PASSIVE_EQUIPPED if skill in equipped
                  else PASSIVE_INACTIVE if offset < limit else 0)
        detail = (passive_description(skill, passive_values(skill, records.get(key, {})))
                  if status else f'最高主动圣心研修等级：{highest}')
        desc = catalog[key]['desc'] + '#n'
        if skill == 6057:
            desc += f'#r单次扣血上限#R{RETALIATION_LIMIT}#n点。'
        rows.append(dict(skill_id=skill, skill_status=status, cost='', desc=f'{desc}#r{detail}'))
    return rows


def list_packet(db, cid, character):
    data = saved(db, cid)
    stored = data['skills']
    # 所有种族的 24 条秘法全部接入：解锁的（1+化境境数）进 feng_skill_info 画实格，
    # 其余进第 5 段 levar_more_skill_list 由客户端按 not_learned 补灰格 ——
    # 灰格就是「还没到这个境界」，面板不会再出现空门派/绿三角占位。
    ordered = all_feng_skills(character) if character['sanctification'] else ()
    allowed = set(available_skills(character, data))
    active, more = [], []
    for skill in ordered:
        if skill in allowed:
            active.append(skill_row(skill, stored.get(str(skill)) or dict(level=1, exp=0, wash={}),
                                    character))
        else:
            more.append(skill)
    passives = current_passives(character, data)
    # 第 3、4 段是客户端那把「化境锁」：1 = 开启的锁（已解锁），0 = 未开启的锁。
    # 第 3 段管圣心秘法新等级（贰境界 12 级），第 4 段管灵络秘法（伍境界双灵络）。
    feng_flag = jing_unlocked(character) if ordered else 0
    passive_flag = int(passive_capacity(character) >= 2)
    return packet(686, [('array', 'feng_skill_info'), ('array', 'passive_skill_info'),
                        'number', 'number', ('array', 'number')],
                  [active, passives, feng_flag, passive_flag, more])


def native_eff_text(skill, level):
    """研修面板「技能效果」栏的原端展示文案。

    原端计算器（configs.wdf f18c9529）里圣心秘法没有公式，本机无法按等级和
    加点复算实机截图上的伤害/概率。已从 2026-12-11 实机截图逐字录入的档位
    直接套原生模板还原文案；没截到的等级返回 None，由调用方回落本机预览。
    只影响面板展示，战斗结算规则不变。
    """
    from native946_feng_panel_data import FENG_PANEL_VALUES_BY_LEVEL, FENG_PANEL_VALUES_12
    from native946_role_battle import DATA
    from native946_spell_preview import render

    values = FENG_PANEL_VALUES_BY_LEVEL.get((skill, level))
    if values is None and level >= JING_MAX_LEVEL:
        values = FENG_PANEL_VALUES_12.get(skill)
    meta = DATA['native_skills'].get(str(skill))
    if values is None or not meta:
        return None
    template = meta.get('des') or meta.get('war_des')
    if not template:
        return None
    return render(template, values)


def panel_effect_text(skill, level, character=None):
    """研修面板「技能效果」栏。

    客户端 active_skill_forge 该栏原本取 process_skill_info(...).desc，而
    process_skill_info 是引擎 C++ 方法：圣心秘法在客户端没有逐级数值表，它对
    任何输入都返回不带 desc 的表（客户端日志无报错、desc 为空），所以服务端
    发什么都显示不出来。已把客户端该处指令改成直接取本字段（desc -> base_eff）。

    渲染口径：
      1. 有该等级的实机截图（FENG_PANEL_VALUES_BY_LEVEL）→ 逐字还原原生模板；
      2. 12 级且有 12 级截图（FENG_PANEL_VALUES_12）→ 同上；
      3. 其它等级 → 用本服战斗模型按该等级现算（目标数、杀伤力、附加人数、
         概率都随等级走），不再拿 12 级数值顶替，避免「1 级显示满级数值」。
"""
    from native946_role_battle import description
    from native946_feng_native_text import native_feng_text

# 有实机截图的档位优先用逐字还原值；其余等级用原生模板 + 本机数值。
    exact = native_eff_text(skill, level)
    if exact is not None:
        return exact.replace('%', '％')
    native = native_feng_text(skill, character or {}, level)
    if native:
        return native
    actor = dict(character or {}, feng_level=level)
    if level and not actor.get('role_feng') and skill:
        actor['role_feng'] = {skill: dict(level=level)}
    return description(skill, actor).replace('%', '％')


def training_detail(skill, row, character=None):
    """研修面板「技能效果 / 洗髓效果」两栏。

    客户端 feng_skill_info_detail 只有 base_eff、add_eff 两个字符串槽：
    base_eff 交给 process_skill_info 处理并显示技能效果；add_eff 直接显示
    洗髓效果。两栏都不写自造的研修加成/等级上限行，保持原端口径。
    """
    cap = level_cap(character or {})
    additions = [f'{AFFIXES[key][0]}：{amount}' for key, amount in row['wash'].items()]
    base_eff = panel_effect_text(skill, row['level'], character)
    if not additions:
        ranges = []
        for name, (title, low, high) in AFFIXES.items():
            ranges.append(f'{title} {low} 至 {high}')
        add_eff = ('洗髓后可以增强圣心秘法的效果（秘法等级越高可洗髓的效果越佳）。#r'
                   + '#Y可洗范围#n#r' + '#r'.join(ranges)
                   + f'#r保留原效果需{KEEP_ORIGINAL_COST}两。')
    else:
        add_eff = '#r'.join(additions)
    return dict(skill_id=skill, level=row['level'], exp=row['exp'],
                exp_next=train_threshold(row['level']) if row['level'] < cap else 0,
                base_eff=base_eff, add_eff=add_eff.replace('%', '％'))


def wash_preview(skill, row, result):
    draws = []
    for name, amount in result.items():
        title, low, high = AFFIXES[name]
        draws.append(dict(title=title, min=low, max=high, value=amount,
                          base=row['wash'].get(name, 0), value_type=0))
    return packet(1872, ['number', 'number', ('array', 'skill6_lianhua_random')], [skill, 0, draws])


def wash_panel(row, materials, tip):
    return packet(1871, ['feng_skill_info', ('array', 'number'), 'string'], [row, materials, tip])


def close_wash_panel():
    return packet(1869, [], [])


def passive_wash_result(skill, previous, current):
    draws = [dict(title=field['title'], min=field['min'], max=field['max'],
                  base=previous[field['key']], value=current[field['key']],
                  value_type=1 if field.get('unit') == 'bp' else 2)
             for field in LOCAL_LINGLUO['skills'][str(skill)]]
    return packet(1872, ['number', 'number', ('array', 'skill6_lianhua_random')], [skill, 0, draws])


def passive_wash_panel(row):
    skill = row['skill_id']
    terms = f'洗髓每次使用一本。洗髓心经同范围择优。保留原效果需{KEEP_ORIGINAL_COST}两。'
    ranges = []
    for field in LOCAL_LINGLUO['skills'][str(skill)]:
        low, high = field['min'], field['max']
        numbers = f'{low / 100:.2f}% 至 {high / 100:.2f}%' if field.get('unit') == 'bp' else f'{low} 至 {high}'
        ranges.append(f'{field["title"]} {numbers}')
    desc = f'{row["desc"]}#r{terms}#r#Y洗髓范围#n#r' + '#r'.join(ranges)
    info = dict(skill_id=skill, skill_exp=0, skill_level=0, desc=desc, cost='')
    return wash_panel(info, PASSIVE_WASH_MATERIALS, terms)


def passive_action(db, cid, character, mid, args):
    data = saved(db, cid)
    rows = current_passives(character, data)
    skill = args[0]
    key = str(skill)
    row = next((row for row in rows if row['skill_id'] == skill and row['skill_status']), None)
    if row is None:
        raise ValueError('该灵络秘法尚未解封或不属于当前种族。')
    if mid == 1881:
        show = passive_wash_panel(row)
        records = wash_records(character, data)
        if key in records['receipts']:
            return show, passive_wash_result(skill, passive_values(skill, records['receipts'][key]),
                                             passive_values(skill, records['current'][key]))
        return show
    if mid == 1882:
        requested = args[1]
        if requested not in (PASSIVE_INACTIVE, PASSIVE_EQUIPPED):
            raise ValueError('无效的灵络秘法激活状态。')
        show = packet(1873, ['number', 'byte'], [skill, requested])
        if requested == row['skill_status']:
            return show
        equipped = [record['skill_id'] for record in rows if record['skill_status'] == PASSIVE_EQUIPPED]
        if requested == PASSIVE_EQUIPPED:
            if len(equipped) >= passive_capacity(character):
                raise ValueError('灵络秘法激活槽已满，请先取消一条。')
            equipped.append(skill)
        else:
            equipped.remove(skill)
        data['passive_selections'] = dict(identity=passive_identity(character), skills=equipped)
    else:
        records = wash_records(character, data)
        current, receipts = records['current'], records['receipts']
        if mid == 1880:
            book = args[1]
            material = LOCAL_LINGLUO['materials'].get(str(book))
            if material is None:
                raise ValueError('灵络秘法洗髓需要洗髓心法或洗髓心经。')
            take(db, cid, book, material['amount'])
            before = current.get(key, {})
            result = {}
            for field in LOCAL_LINGLUO['skills'][key]:
                low, high = field['min'], field['max']
                best = min if field.get('prefer_lower') else max
                result[field['key']] = best(low + randbelow(high - low + 1) for _ in range(material['draws']))
            receipts[key] = before
            current[key] = result
            show = passive_wash_result(skill, passive_values(skill, before), result)
        else:
            if args[1] != 0 or key not in receipts:
                raise ValueError('没有可以保留原效果的洗髓记录。')
            pay(db, cid, cash=KEEP_ORIGINAL_COST)
            current[key] = receipts.pop(key)
            show = close_wash_panel()
        data['passive_washes'] = records
    save(db, cid, 'skill6', data)
    if mid in (1880, 1877):
        updated = next(row for row in current_passives(character, data) if row['skill_id'] == skill)
        panel = passive_wash_panel(updated)
        return (panel, show) if mid == 1880 else (show, panel)
    return show


def receive(game, mid, reader):
    from native946_role_battle import profile
    from native946_role_growth import talents

    args = [reader.integer() for _ in range(ARGUMENTS[mid])] if mid != 1882 else [reader.integer(), reader.take(1)[0]]
    reader.finish()
    if game.battle:
        raise ValueError('请先结束战斗再修习圣心秘法。')
    p = game.progression
    show = None
    refresh = False
    with p.transaction(write=mid in WRITES) as db:
        character = p._snapshot(db)
        if not character['sanctification']:
            raise ValueError('人物封圣后方可修习圣心秘法。')
        if mid == 1882 or (mid in (1880, 1881, 1877) and args[0] in PASSIVE_IDS):
            result = passive_action(db, p.cid, character, mid, args)
            if mid == 1881:
                return result
            if any(f['key'] in ('hpmax', 'mpmax') for f in LOCAL_LINGLUO['skills'][str(args[0])]):
                after = p._snapshot(db)
                db.execute('UPDATE progression SET hp=min(hp,?),mp=min(mp,?) WHERE character_id=?',
                           (after['hpmax'], after['mpmax'], p.cid))
            outbound = result if isinstance(result, tuple) else (result,)
            return game.defer_packets(lambda: (*p.sync(), *outbound), fallback=outbound)
        school = character['school']
        # 研修界面列「按化境境数已解锁」+ 老存档已登记的秘法：全种族 25 条都在
        # 数据里，但当前能看到/能研修的是原生面板列序里的前 1+境数 条。
        data = saved(db, p.cid)
        options = available_skills(character, data)
        if not options:
            raise ValueError('请加入传授圣心秘法的门派，并达到化境解锁条件。')
        # 旧存档第一次进研修界面时在这里补齐登记。
        if mid in WRITES and learn_primary(db, p.cid, character):
            refresh = True
            data = saved(db, p.cid)
        active = data['skills']
        rows = [training_detail(s, active[str(s)], character) for s in options if str(s) in active]
        if mid == 1874:
            show = packet(1867, [('array', 'feng_skill_info_detail')], [rows])
        elif mid == 1879:
            if not any(row['level'] >= 3 for row in rows):
                raise ValueError('任意圣心秘法达到3级后可撰写洗髓物品。')
            show = packet(1870, [('array', 'number'), ('array', 'number'), ('array', 'feng_skill_info_detail')],
                          [list(MANUAL_COSTS), list(MANUAL_COSTS.values()), rows])
        else:
            skill = args[0]
            key = str(skill)
            if skill not in options:
                raise ValueError('该秘法尚未解锁：封圣后每提升 1 境解锁 1 条圣心秘法。')
            if mid == 2817:
                if key in active:
                    raise ValueError('该秘法已习得，无需再领悟。')
                active[key] = dict(level=1, exp=0, wash={})
                db.execute('INSERT OR IGNORE INTO learned_skills VALUES(?,?,1)', (p.cid, skill))
            else:
                if key not in active:
                    raise ValueError('请先从圣心秘法研修界面开启该秘法。')
                row = active[key]
                cap = level_cap(character)
                if mid in (1875, 1876):
                    today = day()
                    count = data['train_count'] if data['train_day'] == today else 0
                    if mid == 1875:
                        talent = talents(db, p.cid)
                        if row['level'] >= cap:
                            raise ValueError('该秘法已到 %d 级上限%s。'
                                             % (cap, '' if cap > MAX_LEVEL else '，化境贰境界可研习至 %d 级' % JING_MAX_LEVEL))
                        if count >= DAILY_TRAIN:
                            raise ValueError('今日研修次数已达上限，明天再来。')
                        if talent['zhenqi'] < TRAIN_QI:
                            raise ValueError('真气不足。')
                        talent['zhenqi'] -= TRAIN_QI
                        save(db, p.cid, 'talent', talent)
                        count += 1
                        data.update(train_day=today, train_count=count)
                        gain = train_gain(count)
                        row['exp'] += gain
                        while row['level'] < cap and row['exp'] >= train_threshold(row['level']):
                            row['exp'] -= train_threshold(row['level'])
                            row['level'] += 1
                    show = packet(1868, ['feng_skill_info_detail', 'number', 'number', 'number'],
                                  [training_detail(skill, row, character), train_gain(count), TRAIN_QI,
                                   max(0, DAILY_TRAIN - count) if row['level'] < cap else 0])
                elif mid == 1878:
                    item, count = args[1:]
                    unit_cost = MANUAL_COSTS.get(item)
                    if unit_cost is None or not 1 <= count <= 99 or row['level'] < 3 or row['exp'] < count * unit_cost:
                        raise ValueError('撰写洗髓物品需要秘法达到3级且有足够的丹田进度。')
                    give(db, p, item, count)
                    row['exp'] -= count * unit_cost
                elif mid == 1881:
                    show = wash_panel(skill_row(skill, row, character), [MANUAL],
                                      '放入易筋心法进行洗髓，可保留本次结果或重新洗髓。')
                    if key in data['pending']:
                        show = (show, wash_preview(skill, row, data['pending'][key]))
                elif mid == 1880:
                    if args[1] != MANUAL:
                        raise ValueError('洗髓需要易筋心法。')
                    take(db, p.cid, MANUAL)
                    names = ('mana', 'power') if profile(skill)['family'] in POWER_FAMILIES else ('mana',)
                    result = {}
                    for name in names:
                        _, low, high = AFFIXES[name]
                        result[name] = low + randbelow(high - low + 1)
                    data['pending'][key] = result
                    show = wash_preview(skill, row, result)
                elif mid == 1877:
                    if args[1] not in (0, 1) or key not in data['pending']:
                        raise ValueError('没有可以确认的洗髓结果。')
                    result = data['pending'].pop(key)
                    if args[1] == 0:
                        row['wash'] = result
                    show = close_wash_panel()
        if mid in WRITES and mid != 1874:
            save(db, p.cid, 'skill6', data)
            refresh = True

    def reply():
        updates = p.sync() if refresh else ()
        if mid == 1878:
            return (*updates, text_notice('已撰写洗髓物品。'))
        if isinstance(show, tuple):
            return (*updates, *show)
        return (*updates, show) if show is not None else updates

    return game.defer_packets(reply)
