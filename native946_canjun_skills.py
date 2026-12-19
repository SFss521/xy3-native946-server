"""946 guardian bond combinations, native active spells and local passive effects."""
from native946_canjun import CATALOG, POLICY

BALANCE = POLICY['bond_skills']
SKILLS = {}
for family, definition in BALANCE['families'].items():
    for tier, sid in enumerate(definition['ids']):
        SKILLS[sid] = dict(family=family, **{
            key: val[tier] if isinstance(val, list) else val
            for key, val in definition.items() if key != 'ids'
        })


def unlocked(main_kind, helper_kinds):
    selected = set(helper_kinds)
    return sorted({row['skill'] for row in CATALOG.get(main_kind, {}).get('combos', ())
                   if len(selected.intersection(row['partners'])) >= row['count']})


def cost(pet, rule):
    return rule.get('mana', max(1, (pet['mpmax'] * BALANCE['cost_mp_percent'] + 99) // 100))


def describe(skill):
    r = SKILLS[skill]
    family, power, rounds = r['family'], r['power'], r.get('rounds', 0)
    if family == 'wards':
        return f"己方{r['targets']}人三项人法抗性提高{power}点，物理与仙法减伤{power / 10:g}%，持续{rounds}回合。"
    if family == 'shield':
        return f"己方{r['targets']}人获得{power}点护盾，持续{rounds}回合，冷却2回合。"
    if family == 'confuse':
        return f"对{r['targets']}名敌人施加真混乱，基础概率{power / 10:g}%，持续{rounds}回合。"
    if family in ('strike', 'nova'):
        return f"对5名敌人造成{power}点基础{'物理' if family == 'strike' else '仙法'}伤害。"
    if family == 'restore':
        return f'回合开始恢复自身气血与法力上限的{power / 10:g}%。'
    if family == 'ferocity':
        return f'回合开始提高自身攻击力{power / 10:g}%，持续一回合。'
    element = {'flame':'火法', 'dragons':'水法', 'tigers':'物理'}[family]
    return f"主动普攻命中后有{BALANCE['hit_proc_per_mille'] / 10:g}%概率，对最多{r['targets']}名敌人追加自身攻击力{power / 10:g}%的{element}伤害。"


def catalogue_notes(kind):
    from native946_role_battle import DATA
    combos = CATALOG.get(kind, {}).get('combos', ())
    return ''.join('#r本服情义技·' + DATA['native_skills'][str(sid)]['name'] + '：' + describe(sid)
                   for sid in dict.fromkeys(row['skill'] for row in combos))


def cast_list(pet):
    result = []
    for skill in pet.get('canjun_skills', ()):
        rule = SKILLS[skill]
        if 'event' not in rule:
            result.append(dict(skill_id=skill, cost='法力：'+str(cost(pet, rule)),
                               des=describe(skill) + ('' if 'mana' in rule else '当前法力至少三成。')))
    return result


def active_rule(pet, skill):
    if skill not in pet.get('canjun_skills', ()):
        return None
    from native946_guardian_magic import InsufficientGuardianMana
    rule = SKILLS[skill]
    if 'event' in rule:
        raise ValueError('该情义技在符合条件时自动触发。')
    mana = cost(pet, rule)
    if (pet['mp'] < mana or ('mana' not in rule and
                             pet['mp'] * 100 < pet['mpmax'] * BALANCE['minimum_mp_percent'])):
        raise InsufficientGuardianMana()
    return dict(rule, mana=mana, target_side=rule['side'])


def cast(runtime, pet, target_id, skill):
    if skill not in pet.get('canjun_skills', ()):
        return None
    from native946_guardian_magic import InsufficientGuardianMana
    from native946_guardian_stunts import cast_targets
    from native946_innate_effects import soul_cast
    from native946_codec import text_notice
    try:
        rule = active_rule(pet, skill)
    except InsufficientGuardianMana:
        runtime.out.append(text_notice('守护当前法力不足，情义技未发动。'))
        return False
    if pet['role_cooldowns'].get('skill:'+str(skill), 0) > runtime.round:
        return False
    targets = cast_targets(runtime, pet, target_id, skill, rule)
    if not targets:
        return False
    family, power = rule['family'], rule['power']
    soul_cast(runtime, pet)
    pet['mp'] -= rule['mana']
    if 'cooldown' in rule:
        pet['role_cooldowns']['skill:'+str(skill)] = runtime.round + rule['cooldown'] + 1
    runtime.bars(pet)
    runtime.group(pet, targets, skill)
    for i, target in enumerate(targets):
        if family in ('strike', 'nova'):
            if not runtime.misdirection_blocks(pet, target):
                runtime.damage(pet, target, power, 'physical' if family == 'strike' else 'fire', primary=i == 0)
        elif family == 'wards':
            for key in ('ReSeal', 'ReFaint', 'ReDisorder', 'canjun_physical_spell_reduction'):
                runtime.buff(target, key, power, rule['rounds'], 4172)
        elif family == 'shield':
            target.setdefault('role_absorb_hp', {})[4176] = power
            target.setdefault('role_absorb_hp_until', {})[4176] = runtime.round + rule['rounds'] - 1
        elif runtime.control(pet, target, 'disorder', primary=i == 0, duration=rule['rounds'], base=power):
            target['role_control_info']['disorder']['friendly_until'] = runtime.round + rule['rounds'] - 1
    runtime.end()
    return True


def round_start(runtime, pet):
    for skill in pet.get('canjun_skills', ()):
        rule = SKILLS[skill]
        if rule.get('event') != 'round':
            continue
        power = rule['power']
        if rule['family'] == 'restore':
            if pet['hp'] == pet['hpmax'] and pet['mp'] == pet['mpmax']:
                continue
            runtime.group(pet, [pet], skill)
            runtime.heal(pet, pet, pet['hpmax'] * power // 1000)
            runtime.mana(pet, pet['mpmax'] * power // 1000)
        else:
            runtime.group(pet, [pet], skill)
            runtime.buff(pet, 'attack', pet['attack'] * power // 1000, 1, skill)
        runtime.end()


def after_hit(runtime, pet, target):
    if target['camp'] == pet['camp']:
        return
    for skill in pet.get('canjun_skills', ()):
        rule = SKILLS[skill]
        if rule.get('event') != 'hit' or pet['hp'] <= 0 or pet.get('removed'):
            continue
        enemies = runtime.enemies(pet)
        if not enemies or runtime.rng.randrange(1000) >= BALANCE['hit_proc_per_mille']:
            continue
        targets = sorted(enemies, key=lambda f: (f is not target, f['id']))[:rule['targets']]
        element = {'flame':'fire', 'dragons':'water', 'tigers':'physical'}[rule['family']]
        runtime.group(pet, targets, skill)
        for i, unit in enumerate(targets):
            if not runtime.misdirection_blocks(pet, unit):
                runtime.damage(pet, unit, max(1, pet['attack'] * rule['power'] // 1000), element,
                               primary=i == 0, active=False)
        runtime.end()
