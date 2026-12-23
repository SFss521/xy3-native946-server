"""绝世神器技能的战斗加成。

规则来源：
- 技能解锁与等级上限：946 0x0089C580/0x0089FCFA、2014 官方《绝世神器介绍》第 4 页
  （领悟上限 5、每次进阶 +2、+5 后 15、仙芝洗髓丹 +5、最高 20）。
- 技能名与作用描述：946 configs.wdf 0x011785C6 技能表 2045-2054「·培元」系列原文。
- 每级效果系数官方未公布，本模块按本机规则给线性系数，逐项标注在 EFFECTS 里。

只在「神器已穿在装备页 23 号槽」时生效；加成在战斗开始时一次性施加。
"""
EFFECTS = {
    # 流星追月·培元：提升自身与参战守护速度
    2044: dict(self={'initiative': 30}, guardian={'initiative': 30}),
    # 斗志昂扬·培元：自身与守护气血 + 抗风/抗火
    2045: dict(self={'hpmax': 200, 'ReFire': 20, 'ReWind': 20},
               guardian={'hpmax': 200, 'ReFire': 20, 'ReWind': 20}),
    # 拔山盖世·培元：自身与守护攻击 + 命中
    2046: dict(self={'attack': 40, 'AttValue': 20},
               guardian={'attack': 40, 'AttValue': 20}),
    # 气贯长虹·培元：自身气血 + 四抗，全队参战守护气血 + 四抗
    2047: dict(self={'hpmax': 200, 'ReThunder': 20, 'ReWind': 20, 'ReFire': 20, 'ReWater': 20},
               guardian={'hpmax': 200, 'ReThunder': 20, 'ReWind': 20, 'ReFire': 20, 'ReWater': 20},
               team=True),
    # 勇冠三军·培元：自身攻击 + 命中，全队参战守护攻击 + 命中
    2048: dict(self={'attack': 40, 'AttValue': 20},
               guardian={'attack': 40, 'AttValue': 20}, team=True),
    # 如虎添翼·培元：全队角色与守护基础气血 +1%/级
    2049: dict(self={'hpmax_percent': 100}, guardian={'hpmax_percent': 100}, team=True),
    # 甘霖雨露·培元：全队角色与守护每回合自动回血
    2050: dict(self={'EquipHpRegen': 50}, guardian={'EquipHpRegen': 50}, team=True),
    # 怒发冲冠·培元：首回合怨气 +20/级
    2051: dict(anger=20),
    # 波澜不惊·培元：全队角色与守护抗解体、抗天涯
    2052: dict(self={'ReJieti': 20, 'ReTianya': 20},
               guardian={'ReJieti': 20, 'ReTianya': 20}, team=True),
    # 百毒不侵·培元：全队角色与守护抗毒伤害、抗蛊术
    2053: dict(self={'EquipRePoisonDamage': 20, 'ReGushu': 20},
               guardian={'EquipRePoisonDamage': 20, 'ReGushu': 20}, team=True),
    # 2054 曜剑临空·求仁 是主动封印/混乱技能，属于技能系统未接通部分，
    # 不进被动加成表，避免把控制类技能当成常驻属性。
    # 2040-2043「·固本」是二级技能位的默认技能（946 物品「神器基础技能」），
    # 原文只写「战斗中提升自身气血X、防御/躲闪/法力/攻击Y」，数值未公布，按本机规则。
    2040: dict(self={'hpmax': 200, 'defense': 20}),
    2041: dict(self={'hpmax': 200, 'DodValue': 20}),
    2042: dict(self={'hpmax': 200, 'mpmax': 100}),
    2043: dict(self={'hpmax': 200, 'attack': 40}),
}
# 战斗提示里的属性中文名；只用于把已施加的本机系数说明给玩家看。
LABELS = {'initiative': '速度', 'hpmax': '最大气血', 'hpmax_percent': '基础气血百分比',
          'attack': '攻击', 'AttValue': '命中', 'ReFire': '抗火法', 'ReWind': '抗风法',
          'ReThunder': '抗雷法', 'ReWater': '抗水法', 'ReJieti': '抗解体',
          'ReTianya': '抗天涯', 'EquipRePoisonDamage': '抗毒伤害', 'ReGushu': '抗蛊术',
          'EquipHpRegen': '每回合回气血', 'defense': '防御', 'DodValue': '躲闪',
          'mpmax': '最大法力'}
SOURCE_NOTE = ('系数为本机规则；技能名/描述/解锁条件见 946 configs.wdf 0x011785C6 与 '
               '2014 官方《绝世神器介绍》第 4 页。')


def _apply(runtime, target, values, grade):
    if not values:
        return
    before_hpmax = int(target.get('hpmax', 0))
    for key, amount in values.items():
        value = int(amount) * max(1, int(grade))
        # 绝世神器被动按描述真实生效数值，但 hpmax 不挂 status 248 白色环形光环
        # （configs status 248→status_type 1823→magic.wdf status/1823.tcp）。
        # 2026-12-22 实机：2041 固本被动 +4000 hpmax 的 2130(3,248,0) 白环与
        # 2068 主动施法动画（INFO_SKILL[2068].res_id=8004→skill/8004/0.tcp 蓝青冰晶）
        # 在首回合同帧叠加，玩家看到「释放一次神器技能却冒出两种光效」。
        # 数值照常生效（hpmax/hp 同步、血条满），只去掉多余的状态光环。
        status_icon = (key != 'hpmax')
        if key == 'hpmax_percent':
            value = target.get('hpmax', 0) * int(amount) * max(1, int(grade)) // 10000
            runtime.buff(target, 'hpmax', value, permanent=True, status=False)
            continue
        runtime.buff(target, key, value, permanent=True, status=status_icon)
    # 被动提升最大气血时同步抬当前气血，避免满血单位血条右端出现空缺。
    # 2026-12-22 实机：2041 固本 20 级 +200×20=4000，hpmax 10150→14150 而 hp 仍 10150，
    # 客户端血条只填 10150/14150（约 72%），右端空一截。
    delta = int(target.get('hpmax', 0)) - before_hpmax
    if delta > 0 and int(target.get('hp', 0)) > 0:
        target['hp'] = min(target['hpmax'], int(target['hp']) + delta)


def passive_rules(hero):
    """返回英雄装备绝世神器上全部被动技能 [(skill, grade, rule), ...]。

    以装备神器为准（role_jueshi_skills），兼容旧快照只有 role_jueshi 激活技能的情形。
    被动（培元/固本）按技能描述在战斗里自动生效，与「激活」状态无关。
    """
    rows = hero.get('role_jueshi_skills')
    if not rows:
        data = hero.get('role_jueshi') or {}
        rows = [dict(skill=data.get('skill', 0), grade=data.get('grade', 0))]
    out = []
    for row in rows:
        skill = int(row.get('skill') or 0)
        rule = EFFECTS.get(skill)
        if rule is not None:
            out.append((skill, max(0, int(row.get('grade') or 0)), rule))
    return out


def castable_rules(hero):
    """返回英雄装备绝世神器上全部可主动释放的技能 {skill: grade}。

    与「激活」状态无关：神器上有哪些主动技能就都能在战斗里点放（怨气/冷却校验见 cast）。
    """
    rows = hero.get('role_jueshi_skills')
    if not rows:
        data = hero.get('role_jueshi') or {}
        rows = [dict(skill=data.get('skill', 0), grade=data.get('grade', 0))]
    return {int(row['skill']): max(1, int(row.get('grade') or 1))
            for row in rows if int(row.get('skill') or 0) in ACTIVE}


def prepare(runtime, fighter):
    """在 Runtime 构造或单位入场时施加一次装备绝世神器上全部被动技能的加成。

    主动技能由玩家在战斗指令里选择释放（见 cast），这里只处理常驻被动加成；
    怨气沿用战斗内的 role_wrath，不另起资源。
    """
    if fighter.get('jueshi_skill_applied') or fighter['hp'] <= 0:
        return
    hero = next((f for f in runtime.fighters.values()
                 if f.get('kind') == 'hero' and (f.get('role_jueshi_skills') or f.get('role_jueshi'))), None)
    if hero is None:
        return
    rules = passive_rules(hero)
    if not rules:
        return
    if fighter['id'] == hero['id']:
        fighter['jueshi_skill_applied'] = True
        for skill, grade, rule in rules:
            _apply(runtime, fighter, rule.get('self'), grade)
            if rule.get('team'):
                for ally in runtime.allies(fighter):
                    if ally.get('kind') == 'pet':
                        _prepare_guardian(runtime, ally, skill, rule, grade)
        return
    if fighter.get('kind') == 'pet' and fighter['camp'] == hero['camp']:
        fighter['jueshi_skill_applied'] = True
        for skill, grade, rule in rules:
            _prepare_guardian(runtime, fighter, rule, grade)


def _prepare_guardian(runtime, fighter, rule, grade):
    _apply(runtime, fighter, rule.get('guardian'), grade)


def notice(runtime):
    """战斗开始不发「已生效/已激活」文字提示（2165）。

    被动技能按技能描述真实施加数值（见 prepare / round_begin），不靠文字触发；
    主动技能由玩家在战斗指令面板「神器」行点放，释放成功的反馈见 cast。
    """
    return ()


# ---------------------------------------------------------------- 主动神器技能（战斗内释放）
# 946 技能表原文（native946_role_combat_data.json native_skills）：
#   一级 2000-2038（破胆/断肠/战魂/固守/龙吟/凤鸣/噬灵/喋血）消耗 750 怨气、3 回合后可再用；
#   三级 2054-2060（求仁）消耗 1000 怨气、5 回合后可再用。
# 官方只公布消耗与冷却，以及「游龙惊凤·固守」录屏里 18→19 级的 4200→4600、42→46 两帧；
# 其余每级数值官方未公布，按用户 2026-12-19 的明确要求用本机规则补齐，全部标注在本表。
# 怨气就是战斗内的 role_wrath：946 客户端 c_init_fighter_comp 下发 0~1000，
# c_set_hpmp 的 index 8/9 分别更新当前值与上限，客户端 rage_progress 即法力条下方黄条
# （bin_script 0x013BA265 的 set_hpmp 分派：7=angry_progress、8/9=rage_progress）。
# 之前另开 role_yuanqi 与客户端黄条完全脱节，黄条永远不会变化；现统一共用 role_wrath。
WRATH = dict(maximum=1000, start=250,
             source='946 客户端 c_init_fighter_comp(250/1000) 与 c_set_hpmp index 8/9；'
                    '初始值与 role_combat_data.local_rules.wrath_start 一致')
# 2051 怒发冲冠：946 技能文本「战斗中首回合提升 %d 点怨气」，20 级为 750。
ANGER_FIRST_ROUND_MAX = 750
# 固守：以官方录屏两帧为锚点反推——18 级 4200/42、19 级 4600/46，
# 等价于 15 级 3000/30、每级 +400/+4（15 级是未服用仙芝洗髓丹时的封顶，基数取整）。
GUARD = dict(targets=6, rounds=5, base_reduce=3000, step_reduce=400,
             base_resist=30, step_resist=4, source='官方录屏 18/19 级两帧')


def _guard(grade):
    return dict(targets=GUARD['targets'], rounds=GUARD['rounds'],
                reduce=max(0, GUARD['base_reduce'] + GUARD['step_reduce'] * (grade - 15)),
                resist=max(0, GUARD['base_resist'] + GUARD['step_resist'] * (grade - 15)))


# 每个技能一条：mode 决定结算方式，cost/cooldown 取 946 技能表「怨气」「N回合后可再次使用」，
# 其余系数为本机规则（本机 daily 数值表集中在这里，替换成官方数值只需改这一张表）。
ACTIVE = {
    # 破胆 / 断肠：解控 + 自身抗性 + 自身物理伤害提升
    2000: dict(mode='breakfree', cost=750, cooldown=3),
    2002: dict(mode='breakfree', cost=750, cooldown=3),
    2020: dict(mode='breakfree', cost=750, cooldown=3),
    2022: dict(mode='breakfree', cost=750, cooldown=3),
    # 战魂：对 N 人造成攻击力百分比的物理伤害
    2005: dict(mode='strike', cost=750, cooldown=3),
    2025: dict(mode='strike', cost=750, cooldown=3),
    # 固守：降低 N 人受到的物理伤害结果并提升其四抗
    2007: dict(mode='guard', cost=750, cooldown=3),
    2027: dict(mode='guard', cost=750, cooldown=3),
    # 龙吟：雷法 + 风法伤害
    2009: dict(mode='dragon', cost=750, cooldown=3),
    2029: dict(mode='dragon', cost=750, cooldown=3),
    # 凤鸣：雷 / 火 / 水 三系法术伤害
    2012: dict(mode='phoenix', cost=750, cooldown=3),
    2032: dict(mode='phoenix', cost=750, cooldown=3),
    # 噬灵：巫力攻击 + 回复队友气血
    2015: dict(mode='siphon', cost=750, cooldown=3),
    2035: dict(mode='siphon', cost=750, cooldown=3),
    # 喋血：消融法术 + 蛊术
    2018: dict(mode='blood', cost=750, cooldown=3),
    2038: dict(mode='blood', cost=750, cooldown=3),
    # 求仁：封印 / 混乱
    2054: dict(mode='justice', cost=1000, cooldown=5),
    2056: dict(mode='justice', cost=1000, cooldown=5),
    # 求仁：毒伤（蛟灵佑海 / 汇雪凌华）
    2058: dict(mode='venom', cost=1000, cooldown=5),
    2060: dict(mode='venom', cost=1000, cooldown=5),
    # 本心：削当前气血/法力 + 提升我方攻击命中
    2062: dict(mode='heart', cost=1000, cooldown=5),
    2064: dict(mode='heart', cost=1000, cooldown=5),
    2066: dict(mode='heart', cost=1000, cooldown=5),
    2068: dict(mode='heart', cost=1000, cooldown=5),
    # 天道：肯定受雷击
    2070: dict(mode='thunder', cost=1000, cooldown=5),
    2072: dict(mode='thunder', cost=1000, cooldown=5),
    2074: dict(mode='thunder', cost=1000, cooldown=5),
    2076: dict(mode='thunder', cost=1000, cooldown=5),
    # 地祖：回复队友气血 / 巫力攻击
    2078: dict(mode='mend', cost=1000, cooldown=5),
    2080: dict(mode='mend', cost=1000, cooldown=5),
    2082: dict(mode='witch', cost=1000, cooldown=5),
    2084: dict(mode='witch', cost=1000, cooldown=5),
}
ACTIVE_NOTE = ('消耗/冷却取 946 技能表；其余系数为本机规则，固守锚定官方录屏 18/19 级两帧。')


def _numbers(mode, grade):
    """本机系数表：按技能族给一套随等级线性变化的数值（集中在此，便于整体替换）。"""
    grade = max(1, int(grade))
    if mode == 'guard':
        return _guard(grade)
    if mode == 'breakfree':
        return dict(rounds=3, resist=20 + 2 * grade, percent=100 + 5 * grade)
    if mode == 'strike':
        return dict(targets=4, percent=300 + 10 * grade)
    if mode == 'dragon':
        return dict(targets=4, thunder=300 + 40 * grade, wind=200 + 30 * grade)
    if mode == 'phoenix':
        return dict(targets=4, thunder=250 + 30 * grade, fire=250 + 30 * grade,
                    water=250 + 30 * grade)
    if mode == 'siphon':
        return dict(targets=4, damage=300 + 50 * grade, heal_targets=3,
                    heal_percent=30 + 2 * grade)
    if mode == 'blood':
        return dict(targets=3, rate=400 + 10 * grade, rounds=3,
                    hit=100 + 10 * grade, spell=100 + 10 * grade)
    if mode == 'justice':
        return dict(seal_targets=2, seal_rounds=2, seal_rate=400 + 10 * grade,
                    confuse_targets=2, confuse_rounds=2, confuse_rate=300 + 10 * grade)
    if mode == 'venom':
        return dict(targets=3, rounds=2, damage=200 + 20 * grade)
    if mode == 'heart':
        return dict(targets=3, percent=150 + 10 * grade, buff_targets=3, rounds=2,
                    attack_percent=100 + 10 * grade, hit=100 + 5 * grade)
    if mode == 'thunder':
        return dict(targets=3, damage=800 + 80 * grade)
    if mode == 'mend':
        return dict(targets=3, percent=150 + 10 * grade)
    if mode == 'witch':
        return dict(targets=3, damage=400 + 40 * grade)
    return {}


def _alive(runtime, fighters, limit):
    return [f for f in fighters if f['hp'] > 0 and not f.get('removed')][:limit]


def _cast(runtime, hero, skill, spec, grade):
    """按技能族结算一次神器主动技能，返回给战斗提示用的中文描述。"""
    mode = spec['mode']
    p = _numbers(mode, grade)
    # 先发施法窗口（2157 do_set_actor），客户端才会播放技能动作与特效；
    # 目标列表只用于表现，实际结算仍由下面各分支按规则挑人。
    if mode == 'breakfree':
        show = [hero]
    else:
        roster = runtime.allies(hero) if mode in ('guard', 'mend') else runtime.enemies(hero)
        show = _alive(runtime, roster, max(1, int(p.get('targets') or 1)))
    if show and hasattr(runtime, 'group'):
        runtime.group(hero, show, skill)
    if mode == 'guard':
        targets = _alive(runtime, runtime.allies(hero), p['targets'])
        for target in targets:
            # 官方是「受到的物理伤害结果 -X 点」，引擎按千分比结算，
            # 折算成目标最大气血的千分比，标注为本机换算。
            per_mille = min(900, p['reduce'] * 1000 // max(1, int(target.get('hpmax') or 1)))
            runtime.buff(target, 'role_physical_taken', -per_mille, p['rounds'], skill)
            for key in ('ReFire', 'ReWind', 'ReThunder', 'ReWater'):
                runtime.buff(target, key, p['resist'], p['rounds'], skill)
        return '己方%d人物理伤害-%d点、四抗+%d（%d回合）' % (
            len(targets), p['reduce'], p['resist'], p['rounds'])
    if mode == 'breakfree':
        runtime.cleanse(hero, hero, ('seal', 'faint', 'disorder', 'wenxin', 'jin_gu'))
        for key in ('ReFire', 'ReWind', 'ReThunder', 'ReWater'):
            runtime.buff(hero, key, p['resist'], p['rounds'], skill)
        runtime.buff(hero, 'role_physical_stack', p['percent'], p['rounds'], skill)
        return '解除自身控制，四抗+%d、物理伤害+%.2f%%（%d回合）' % (
            p['resist'], p['percent'] / 10, p['rounds'])
    if mode == 'strike':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for index, target in enumerate(targets):
            amount = max(1, int(hero.get('attack') or 0) * p['percent'] // 1000)
            runtime.damage(hero, target, amount, 'physical', primary=(index == 0))
        return '%d人受到攻击力%.2f%%的物理伤害' % (len(targets), p['percent'] / 10)
    if mode in ('dragon', 'phoenix'):
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        families = ('thunder', 'wind') if mode == 'dragon' else ('thunder', 'fire', 'water')
        for index, target in enumerate(targets):
            for family in families:
                runtime.damage(hero, target, max(1, p[family]), family, primary=(index == 0))
        label = '雷/风' if mode == 'dragon' else '雷/火/水'
        return '%d人受到%s法伤害（%s）' % (len(targets), label,
                                          '/'.join(str(p[family]) for family in families))
    if mode == 'siphon':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for index, target in enumerate(targets):
            amount = max(1, int(hero.get('attack') or 0) * p['damage'] // 1000)
            runtime.damage(hero, target, amount, 'physical', primary=(index == 0))
        healed = _alive(runtime, runtime.allies(hero), p['heal_targets'])
        for target in healed:
            amount = min(20000, int(target.get('hpmax') or 0) * p['heal_percent'] // 1000)
            if amount:
                runtime.heal(hero, target, amount)
        return '%d人受伤并回复%d人气血（%.2f%%）' % (
            len(targets), len(healed), p['heal_percent'] / 10)
    if mode == 'blood':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        controlled = 0
        for index, target in enumerate(targets):
            if runtime.control(hero, target, 'disorder', primary=(index == 0),
                               duration=p['rounds'], base=p['rate']):
                controlled += 1
            if index == 0:
                runtime.add_poison_dot(target, hero['id'], skill, p['hit'],
                                       runtime.round + p['rounds'], 'gushu')
        return '消融%d人、蛊术%db%dd（物理%d/法术%d）' % (
            controlled, p['rounds'], p['rounds'], p['hit'], p['spell'])
    if mode == 'justice':
        enemies = _alive(runtime, runtime.enemies(hero), max(p['seal_targets'],
                                                             p['confuse_targets']))
        sealed = sum(1 for index, target in enumerate(enemies[:p['seal_targets']])
                     if runtime.control(hero, target, 'seal', primary=(index == 0),
                                        duration=p['seal_rounds'], base=p['seal_rate']))
        confused = sum(1 for index, target in enumerate(enemies[:p['confuse_targets']])
                       if runtime.control(hero, target, 'disorder', primary=False,
                                          duration=p['confuse_rounds'],
                                          base=p['confuse_rate']))
        return '封印%d人%d回合、混乱%d人%d回合' % (
            sealed, p['seal_rounds'], confused, p['confuse_rounds'])
    if mode == 'venom':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for target in targets:
            runtime.add_poison_dot(target, hero['id'], skill, p['damage'],
                                   runtime.round + p['rounds'], 'poison')
        return '%d人中毒%d回合（每回合%d点，共2次）' % (
            len(targets), p['rounds'], p['damage'])
    if mode == 'heart':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for index, target in enumerate(targets):
            hp = max(1, int(target.get('hp') or 0) * p['percent'] // 1000)
            mp = int(target.get('mp') or 0) * p['percent'] // 1000
            runtime.damage(hero, target, hp, 'thunder', primary=(index == 0))
            if mp > 0:
                runtime.buff(target, 'mp', -mp, 0, skill, permanent=True)
        allies = _alive(runtime, runtime.allies(hero), p['buff_targets'])
        for target in allies:
            runtime.buff(target, 'attack',
                         int(target.get('attack') or 0) * p['attack_percent'] // 1000,
                         p['rounds'], skill)
            runtime.buff(target, 'AttValue', p['hit'], p['rounds'], skill)
        return '削弱%d人当前气血/法力%.1f%%，己方%d人攻击+%.1f%%、命中+%d（%d回合）' % (
            len(targets), p['percent'] / 10, len(allies), p['attack_percent'] / 10,
            p['hit'], p['rounds'])
    if mode == 'thunder':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for index, target in enumerate(targets):
            runtime.damage(hero, target, max(1, p['damage']), 'thunder', primary=(index == 0))
        return '%d人遭受雷击（%d点）' % (len(targets), p['damage'])
    if mode == 'mend':
        targets = _alive(runtime, runtime.allies(hero), p['targets'])
        healed = 0
        for target in targets:
            amount = min(20000, int(target.get('hpmax') or 0) * p['percent'] // 1000)
            if amount:
                runtime.heal(hero, target, amount)
                healed += 1
        return '回复%d人气血（%.1f%%）' % (healed, p['percent'] / 10)
    if mode == 'witch':
        targets = _alive(runtime, runtime.enemies(hero), p['targets'])
        for index, target in enumerate(targets):
            runtime.damage(hero, target, max(1, p['damage']), 'gushu', primary=(index == 0))
        return '%d人受到巫力攻击（%d点）' % (len(targets), p['damage'])
    return ''


def first_round_wrath_bonus(hero):
    """装备绝世神器上「首回合增加怨气/怒气」被动技能给的总增量。

    初始怨气 250 是固定给的基础值；其余增量完全看玩家装备的绝世神器上
    是否有相关技能（与「激活」状态无关）。目前只有 2051 怒发冲冠·培元：
    946 原文「战斗中首回合提升 %d 点怨气」，20 级为 750。
    增量合计封顶在「上限 - 固定初始」，避免超过 1000 怨气上限。
    """
    bonus = 0
    for skill, grade, _ in passive_rules(hero):
        if skill == 2051:
            bonus += ANGER_FIRST_ROUND_MAX * max(1, grade) // 20
    return min(WRATH['maximum'] - WRATH['start'], max(0, bonus))


def initial_wrath(hero, start=None):
    """战斗入场首回合怨气 = 固定初始 250 + 装备神器增加怒气技能的增量。

    固定部分（250）不随神器变化；其余只看玩家装备的绝世神器上有没有
    增加怒气的相关技能，没有就只有 250，有怒发冲冠 750 则首回合即 1000。
    入场包（2148 / 3458）与 Runtime 基线统一走这里，避免开场 250、
    首轮才跳到 1000 的时序落差。
    """
    base = WRATH['start'] if start is None else int(start)
    return min(WRATH['maximum'], max(0, base) + first_round_wrath_bonus(hero))


def round_begin(runtime, fighter):
    """每回合开始只处理被动：装备神器上的怒发冲冠在首回合增加怨气。

    被动按技能描述真实施加数值，与「激活」状态无关；主动技能由玩家在战斗指令
    面板「神器」行点放（见 cast / is_active_skill），服务端只在收到 s_use 时结算。
    入场包已经按 initial_wrath 预置首回合怨气，这里对已预置的单位再加会被
    1000 上限截断、不会翻倍；保留此路径兼容直接构造 Runtime 的调用方。
    """
    if fighter.get('kind') != 'hero' or fighter['hp'] <= 0 or fighter.get('removed'):
        return
    if int(runtime.round) != 1:
        return
    bonus = first_round_wrath_bonus(fighter)
    if bonus:
        before = int(fighter.get('role_wrath') or 0)
        fighter['role_wrath'] = min(WRATH['maximum'], before + bonus)
        if fighter['role_wrath'] != before:
            bars = getattr(runtime, 'bars', None)
            if bars:
                bars(fighter)


def is_active_skill(skill):
    """该技能号是否是可在战斗内主动释放的神器技能（946 技能表 2000-2084）。"""
    return int(skill or 0) in ACTIVE


def on_cooldown(hero, skill, round):
    """该主动技能是否仍在冷却（按技能号独立，兼容旧的单值 role_jueshi_cd）。"""
    cds = hero.get('role_jueshi_cds') or {}
    until = cds.get(int(skill), 0)
    if not until:
        # 旧快照只有单值冷却：仅当该英雄只带一个主动技能时沿用，避免误伤其他技能。
        castable = castable_rules(hero)
        if len(castable) <= 1:
            until = int(hero.get('role_jueshi_cd') or 0)
    return int(round) < int(until)


def set_cooldown(hero, skill, round, cooldown):
    """记录某主动技能的冷却截止回合，并同步单值字段供既有断言/快照读取。"""
    until = int(round) + int(cooldown)
    hero.setdefault('role_jueshi_cds', {})[int(skill)] = until
    hero['role_jueshi_cd'] = until
    return until


def cast(runtime, hero, skill, target_id=0):
    """玩家在战斗指令里选择释放神器主动技能：校验怨气与冷却后结算。

    返回 (ok, 说明)。怨气不足或冷却中返回 (False, 原因)，由调用方按普通攻击兜底，
    并且不扣怨气、不进入冷却，保证失败时资源不变。
    """
    spec = ACTIVE.get(int(skill or 0))
    if spec is None:
        return False, '该技能不是可主动释放的神器技能。'
    castable = castable_rules(hero)
    if int(skill) not in castable:
        return False, '当前装备的绝世神器没有该主动技能。'
    grade = castable[int(skill)]
    if on_cooldown(hero, skill, runtime.round):
        return False, '该神器技能尚在冷却中。'
    if int(hero.get('role_wrath') or 0) < spec['cost']:
        return False, '怨气不足。'
    hero['role_wrath'] -= spec['cost']
    set_cooldown(hero, skill, runtime.round, spec['cooldown'])
    detail = _cast(runtime, hero, int(skill), spec, grade)
    # 主动神器技能释放不发 2165 文字提示（用户 2026-12-22 要求取消文字提示）：
    # 真实数值/特效仍由 _cast 里的 group/damage/buff 等原生协议下发，被动 notice() 亦为空。
    bars = getattr(runtime, 'bars', None)
    if bars:
        bars(hero)
    end = getattr(runtime, 'end', None)
    if end:
        end()
    return True, detail
