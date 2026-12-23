"""Native 946 guardian stunt wording (``stunt_info.desc``).

The guardian skill card in ``summon_skill`` draws its text verbatim from
``info.desc`` (service payload), so the server has to send the finished Chinese
sentence.  These helpers render the original ``des`` template from
``native946_role_combat.json`` with the numbers the local battle rules really
use, replacing the hand-written paragraph that read like a different skill.
"""
from native946_guardian_stunts import DEFAULTS, RULES
from native946_innate_effects import chengsheng_hits, elemental_base, target_count
from native946_role_battle import DATA
from native946_spell_preview import render


def _practice(pet):
    return max(1000, int(pet.get('level', 0) or 0) * 66)


def _damage(pet, skill, factor=1.0):
    try:
        return int(elemental_base(pet, skill) * factor)
    except (KeyError, ValueError, ZeroDivisionError):
        return max(1, int(pet.get('mag', 0) or 0))


def _targets(pet, skill, rule):
    try:
        return target_count(pet, skill, rule)
    except (KeyError, ValueError):
        return rule.get('targets', 1)


def _rounds(rule):
    return rule.get('rounds', DEFAULTS['rounds'])


def _heal_flat(pet):
    return 500 + int(pet.get('level', 0) or 0) * 20 + int(pet.get('mag', 0) or 0) * 2


def _percent(rule, key, default=0):
    return rule.get(key, default) / 10


def _hp_cost(pet, rule):
    return int(pet.get('hpmax', 0) or 0) * rule.get('hp_cost_per_mille', 0) // 1000


GUARD_VALUES = {
    315: lambda pet, rule: (_practice(pet),),
    318: lambda pet, rule: (_practice(pet),),
    320: lambda pet, rule: (_hp_cost(pet, rule), _hp_cost(pet, rule), 0, 0),
    322: lambda pet, rule: (_percent(rule, 'medicine_per_mille'), _rounds(rule)),
    330: lambda pet, rule: (_targets(pet, 330, rule), _percent(rule, 'medicine_per_mille'),
                           _rounds(rule), 0.0),
    331: lambda pet, rule: (_targets(pet, 331, rule), rule.get('hp_regen', 0), _rounds(rule), 0, 0),
    333: lambda pet, rule: (_targets(pet, 333, rule), _percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']), 0.0),
    345: lambda pet, rule: (_targets(pet, 345, rule), _percent(rule, 'mana_damage_per_mille'), 0),
    347: lambda pet, rule: (_practice(pet), _damage(pet, 347), 0, 0),
    355: lambda pet, rule: (_targets(pet, 355, rule), _rounds(rule)),
    357: lambda pet, rule: (_targets(pet, 357, rule), _rounds(rule)),
    358: lambda pet, rule: (_targets(pet, 358, rule), _rounds(rule)),
    359: lambda pet, rule: (_targets(pet, 359, rule), _rounds(rule)),
    360: lambda pet, rule: (_percent(rule, 'chance', DEFAULTS['chance']), 0.0),
    362: lambda pet, rule: (_percent(rule, 'chance', DEFAULTS['chance']), 0.0),
    363: lambda pet, rule: (_targets(pet, 363, rule), rule.get('execute_below_percent', 0)),
    364: lambda pet, rule: (_practice(pet), 0),
    398: lambda pet, rule: (rule.get('hits', 1), rule.get('accuracy', 0)),
    399: lambda pet, rule: (_targets(pet, 399, rule), _percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']), 0.0),
    4002: lambda pet, rule: (_damage(pet, 4002),),
    4007: lambda pet, rule: (_targets(pet, 4007, rule), _damage(pet, 4007)),
    4008: lambda pet, rule: (_targets(pet, 4008, rule),),
    4010: lambda pet, rule: (_heal_flat(pet),),
    4011: lambda pet, rule: (_targets(pet, 4011, rule),),
    4012: lambda pet, rule: (_damage(pet, 4012),),
    4013: lambda pet, rule: (_targets(pet, 4013, rule),),
    4015: lambda pet, rule: (_damage(pet, 4015),),
    4016: lambda pet, rule: (_targets(pet, 4016, rule),),
    4017: lambda pet, rule: (_targets(pet, 4017, rule),),
    4018: lambda pet, rule: (_targets(pet, 4018, rule), _damage(pet, 4018)),
    4020: lambda pet, rule: (_targets(pet, 4020, rule), _damage(pet, 4020)),
    4022: lambda pet, rule: (_targets(pet, 4022, rule),),
    4024: lambda pet, rule: (_targets(pet, 4024, rule), _damage(pet, 4024),
                            _percent(rule, 'crit_per_mille')),
    4026: lambda pet, rule: (_damage(pet, 4026),),
    4028: lambda pet, rule: (_targets(pet, 4028, rule),),
    4030: lambda pet, rule: (_percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']),),
    4031: lambda pet, rule: (_damage(pet, 4031), _damage(pet, 4031, 0.7)),
    4033: lambda pet, rule: (),
    4035: lambda pet, rule: (),
    4037: lambda pet, rule: (_damage(pet, 4037),),
    4040: lambda pet, rule: (),
    4045: lambda pet, rule: (_targets(pet, 4045, rule), _damage(pet, 4045), 0, 0),
    4048: lambda pet, rule: (_targets(pet, 4048, rule), rule.get('physical_scale_per_mille', DEFAULTS['physical_scale_per_mille']) / 10),
    4049: lambda pet, rule: (rule.get('recovery_per_mille', DEFAULTS['recovery_per_mille']),),
    4050: lambda pet, rule: (_heal_flat(pet),),
    4051: lambda pet, rule: (_targets(pet, 4051, rule), _damage(pet, 4051), _damage(pet, 4051) // 10),
    4052: lambda pet, rule: (_targets(pet, 4052, rule), _damage(pet, 4052), DEFAULTS['human_resist_down']),
    4054: lambda pet, rule: (_targets(pet, 4054, rule), _damage(pet, 4054),
                            rule.get('heal_allies', 1), _heal_flat(pet)),
    4056: lambda pet, rule: (_targets(pet, 4056, rule), _damage(pet, 4056)),
    4058: lambda pet, rule: (_targets(pet, 4058, rule),),
    4060: lambda pet, rule: (_targets(pet, 4060, rule), _damage(pet, 4060)),
    4061: lambda pet, rule: (_targets(pet, 4061, rule), _damage(pet, 4061), _damage(pet, 4061, 0.7),
                            max(1, _damage(pet, 4061) // 5)),
    4063: lambda pet, rule: (_targets(pet, 4063, rule), _damage(pet, 4063), _damage(pet, 4063, 0.7)),
    4133: lambda pet, rule: (rule.get('targets', 1), 100.0),
    4135: lambda pet, rule: (_percent(rule, 'chance', DEFAULTS['chance']), rule.get('targets', 1),
                            15.0, _rounds(rule)),
    4138: lambda pet, rule: (_targets(pet, 4138, rule),
                            int((pet.get('mpmax', 0) or 0) * rule.get('mana_damage_per_mille', 0) // 1000)),
    4139: lambda pet, rule: (100.0, _targets(pet, 4139, rule), _rounds(rule)),
    4142: lambda pet, rule: (rule.get('wrath_down', 0),),
    4145: lambda pet, rule: (_targets(pet, 4145, rule), _rounds(rule), _damage(pet, 4145)),
    4150: lambda pet, rule: (24.0, 1),  # 真服飞升180级截图：24.00％攻击力、1回合
    4151: lambda pet, rule: (_percent(rule, 'control_chance', DEFAULTS['control_chance']),
                            _targets(pet, 4151, rule), 2),
    4153: lambda pet, rule: (_targets(pet, 4153, rule), _percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille'])),
    4154: lambda pet, rule: (_percent(rule, 'chance', DEFAULTS['chance']), _targets(pet, 4154, rule),
                            DEFAULTS['speed_per_mille'] / 10, _rounds(rule), 5),
    4155: lambda pet, rule: (_percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']),
                            _percent(DEFAULTS, 'chance')),
    4156: lambda pet, rule: (_percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']),
                            _percent(DEFAULTS, 'chance')),
    4157: lambda pet, rule: (_percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']),
                            _percent(DEFAULTS, 'chance')),
    4161: lambda pet, rule: (rule.get('flat_damage', 0),),
    4162: lambda pet, rule: (rule.get('flat_damage', 0),),
    4163: lambda pet, rule: (rule.get('flat_damage', 0),),
    4228: lambda pet, rule: (_percent(DEFAULTS, 'chance'),),
    4229: lambda pet, rule: (_percent(DEFAULTS, 'chance'), rule.get('targets', 1)),
    4231: lambda pet, rule: (_targets(pet, 4231, rule), _percent(rule, 'mana_damage_per_mille'), 30.0),
    4232: lambda pet, rule: (_percent(DEFAULTS, 'chance'), rule.get('targets', 1), 2),
    4233: lambda pet, rule: (_damage(pet, 4233),),
    4540: lambda pet, rule: (_targets(pet, 4540, rule), _damage(pet, 4540), _damage(pet, 4540, 0.7), 0, 0),
    4560: lambda pet, rule: (_percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille']),
                            rule.get('targets', 1),
                            _percent(rule, 'recovery_per_mille', DEFAULTS['recovery_per_mille'])),
    4562: lambda pet, rule: (_targets(pet, 4562, rule), rule.get('accuracy', 0)),
    4767: lambda pet, rule: (_targets(pet, 4767, rule), _damage(pet, 4767),
                            _percent(rule, 'chance', 1000), 0),
    4769: lambda pet, rule: (rule.get('physical_scale_per_mille', DEFAULTS['physical_scale_per_mille']) / 10,
                            _percent(rule, 'chance', 500), _rounds(rule)),
    4814: lambda pet, rule: (3.0, 100.0),
}


def _grade(pet):
    return int(pet.get('_grade', 0) or 0)


def _rei(pet):
    return int(pet.get('_rei', 0) or 0)


def _fly(pet):
    return int(pet.get('_fly', 0) or 0)


def _accuracy(pet, rule):
    """面板命中率：真服「2 转 140 级 = 16.53％」作为锚点，按等级线性折算。

    本机 rule['accuracy'] 是命中点数（战斗时加到 AttValue），面板显示的是
    折算后的百分比，两者分开，不改结算。
    """
    return 5.0 + _grade(pet) * 0.08235


def _hits(pet, rule):
    """物理攻击次数：客户端已 patch 为直显服务端 desc，这里发真实次数（不再补偿）。

    真服：0 转 2 次、2 转 4 次 → 2 + 转数。
    """
    return 2 + _rei(pet)


def _chengsheng_hits(pet):
    """乘胜追击(317)：2 次起、随等级成长到 4 次封顶。

    真服截图：0 转 0 级 2 次；1 转 120 级、2 转 140 级、飞升 180 级均为 4 次。
    → 2 + 等级 // 50，上限 4。与战斗结算共用 chengsheng_hits，口径不再分叉。
    """
    return chengsheng_hits(_grade(pet))


def _chengsheng_accuracy(pet):
    """乘胜追击(317)：按真服四张截图拟合（0 转 0 级 0.00、1 转 120 级 15.41、
    2 转 140 级 26.61、飞升 180 级 49.34）。

    解出：等级 × 0.0421 + 转数 × 10.358 + 飞升 × 21.046（飞升时 rei=2、fly=1，
    等价于 4.03 个位阶档）。四点全部命中，误差 < 0.01。
    """
    return (_grade(pet) * 0.0421 + _rei(pet) * 10.358 + _fly(pet) * 21.046)


GUARD_VALUES[317] = lambda pet, rule: (_chengsheng_hits(pet), _chengsheng_accuracy(pet))
GUARD_VALUES[398] = lambda pet, rule: (_hits(pet, rule), _accuracy(pet, rule))
GUARD_VALUES[4562] = lambda pet, rule: (_targets(pet, 4562, rule), _accuracy(pet, rule))


def native_guard_text(pet, skill, grade=0, rei=0, as_args=False, fly=0):
    """Render the original stunt wording with local numbers, or None.

    ``as_args=True`` 返回原生参数数组（面板 722/721 用，客户端 process_skill_info
    会用 info 表 des 模板渲染）；默认返回渲染好的中文（战斗技能条等直显场景）。
    """
    skill = int(skill)
    rule = RULES.get(skill) or {}
    fn = GUARD_VALUES.get(skill)
    if fn is None:
        return None
    template = (DATA['native_skills'].get(str(skill)) or {}).get('des')
    if not template:
        return None
    pet = dict(pet or {})
    pet['_grade'] = int(grade or 0)
    pet['_rei'] = int(rei or 0)
    pet['_fly'] = int(fly or 0)
    try:
        values = fn(pet, rule)
    except (KeyError, TypeError, ZeroDivisionError):
        return None
    if not values:
        return template
    if as_args:
        # 面板：desc 传参数数组，由客户端原生模板渲染（本机面板已确认会渲染）。
        return '{' + ','.join(str(round(v, 2)) if isinstance(v, float) else str(v)
                             for v in values) + '}'
    text = render(template, values)
    return None if '—' in text else text