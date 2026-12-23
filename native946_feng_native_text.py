"""Native 946 feng-skill (圣心秘法) effect text.

The client's 研修面板 shows the service-sent ``base_eff`` string verbatim, and the
character sheet (699 hero_skill_info) shows ``desc``.  Both used to fall back to a
locally invented "本机结算预览" wording, which reads nothing like the skill the
player actually cast.  This module renders the native ``des`` template of
``native946_role_combat.json`` with the numbers the local battle model really
uses, so the wording matches the original client and the figures match the fight.
"""
from native946_role_battle import (
    CONTROL_ROUNDS, DATA, SECONDARY_PROC_RATE, STUNT_ROUNDS,
    attack_buff_power, base_spell_targets, cleanse_chance, feng_spell_base,
    guard_buff_defense, gushu_damage, hunyuan_power, level, profile,
    spell_feng_power, value, xuelong_heal_rate,
)
from native946_feng_panel_data import feng_targets_at_level
from native946_spell_preview import calculator_stats, render

RATE = SECONDARY_PROC_RATE / 10


def _stats(actor, sid):
    try:
        return calculator_stats(sid, actor)
    except (KeyError, ValueError):
        return {}


def _bonus(actor, sid, key):
    """原生「血法/人法/仙法/妖法加点」加成，单位百分点。"""
    return _stats(actor, sid).get(key, 0) * 100


def _targets(actor, meta, lvl):
    pair = feng_targets_at_level(meta['cast_id'], lvl)
    if pair is not None:
        return pair
    main = base_spell_targets(actor, meta)
    return main, max(1, main - 1)


def _level_of(actor, sid, lvl):
    if lvl:
        return int(lvl)
    return int(actor.get('role_feng', {}).get(sid, {}).get('level', 0) or 0)


def _damage(actor, meta, factor=1.0):
    return int(feng_spell_base(actor, meta) * factor)


def _guard(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        defense = guard_buff_defense(actor, spell_feng_power(actor, sid))
        resist = defense
        reduce_points = 100 + level(actor, 7039) + value(actor, 'RoleLineupGuardBuff') // 10
        if sid == 6012:
            return (main, resist, reduce_points, _bonus(actor, sid, 'hpmpadd2'),
                    special, STUNT_ROUNDS, 100 + actor.get('level', 1) * 2)
        return main, resist, reduce_points, _bonus(actor, sid, 'hpmpadd2')
    return values


def _attack(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        power = attack_buff_power(actor, spell_feng_power(actor, sid)) / 10
        ignore = level(actor, 7322) * 20
        if sid in (6014, 6030):
            return main, power, special, ignore + 100, _bonus(actor, sid, 'hpmpadd2')
        return main, power, special, ignore, _bonus(actor, sid, 'hpmpadd2')
    return values


def _confuse(actor, meta, lvl):
    """五行破魔阵：混乱固定 5 回合，后面跟中毒人数/回合与首回合伤害。"""
    main, special = _targets(actor, meta, lvl)
    poison = int(100 + actor.get('level', 1) * 6 + level(actor, 7410) * 10)
    return (main, 100.0, _bonus(actor, 6000, 'hpmpadd1'), RATE, special, STUNT_ROUNDS, poison)


def _control(sid, extra='item'):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        return (main, CONTROL_ROUNDS, 100.0, _bonus(actor, sid, 'hpmpadd1'),
                RATE, special, CONTROL_ROUNDS)
    return values


def _element(sid, main_default=6, extra=2):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        if lvl >= 10:
            special = max(special, extra + 1)
        dmg = _damage(actor, meta)
        extra_dmg = _damage(actor, meta, 0.70)
        bonus = _bonus(actor, sid, 'hpmpadd3')
        if sid in (6016, 6032):
            return (main, dmg, special, RATE, extra_dmg, max(1, dmg // 5), bonus)
        if sid == 6018:
            return (main, dmg, special, RATE, extra_dmg, bonus)
        if sid in (6020, 6034):
            return (main, dmg, max(1, dmg // 5), special, RATE, extra_dmg, bonus)
        if sid == 6022:
            return (main, dmg, special, RATE, extra_dmg, bonus)
        return (main, dmg, bonus)
    return values


def _poison(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        stats = _stats(actor, sid)
        poison = int(100 + actor.get('level', 1) * 6 + level(actor, 7410) * 10)
        return (main, 5, 100.0, poison, _bonus(actor, sid, 'hpmpadd1'),
                RATE, special)
    return values


def _dispel_slow(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        return (main, 20.0, 20.0, _bonus(actor, sid, 'hpmpadd1'),
                RATE, special, STUNT_ROUNDS, max(1, actor.get('mpmax', 0) // 20))
    return values


def _speed(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        power = spell_feng_power(actor, sid)
        speed_pct = 10.0 + power / 100
        regen = 100 + actor.get('level', 1) * 2
        return (main, speed_pct, _bonus(actor, sid, 'hpmpadd2'),
                special, STUNT_ROUNDS, regen)
    return values


def _heal(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        healing = xuelong_heal_rate(actor) / 10
        return (healing, main, RATE, special, 100 + actor.get('level', 1))
    return values


def _gushu(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        physical, spell = gushu_damage(actor, {}, sid)
        return (main, physical, spell, RATE, special, 3)
    return values


def _cleanse(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        chance = cleanse_chance(actor, sid) / 100
        return (chance, main, 25.0, special, 25.0, RATE, special, 25.0)
    return values


def _hunyuan(sid):
    def values(actor, meta, lvl):
        main, _ = _targets(actor, meta, lvl)
        amount = hunyuan_power(actor)
        return (main, amount, amount, amount // 10)
    return values


def _heavy(sid):
    def values(actor, meta, lvl):
        main, special = _targets(actor, meta, lvl)
        scale = 1000 + profile(sid)['tier'] * 100
        dmg = int(actor.get('attack', 0) * scale / 1000)
        return (main, dmg, RATE, special, dmg // 2)
    return values


NATIVE_VALUES = {
    1710: lambda actor, meta, lvl: (
        30.0 + level(actor, 7501), 30.0 + level(actor, 7501)),
    6000: _confuse,
    6002: _control(6002),
    6024: _control(6024),
    6006: _control(6006),
    6026: _control(6026),
    6004: _poison(6004),
    6008: _dispel_slow(6008),
    6028: _dispel_slow(6028),
    6010: _speed(6010),
    6012: _guard(6012),
    6014: _attack(6014),
    6030: _attack(6030),
    6016: _element(6016),
    6032: _element(6032),
    6018: _element(6018),
    6020: _element(6020),
    6034: _element(6034),
    6022: _element(6022),
    6124: _heal(6124),
    6133: _gushu(6133),
    6112: _cleanse(6112),
    6038: _hunyuan(6038),
    6105: _heavy(6105),
    6036: _heavy(6036),
}


def native_feng_text(sid, actor=None, level_value=None):
    """Render the original ``des`` wording with the local battle numbers."""
    sid = int(sid)
    fn = NATIVE_VALUES.get(sid)
    if fn is None:
        return None
    meta = profile(sid)
    if not meta:
        return None
    template = (DATA['native_skills'].get(str(sid)) or {}).get('des')
    if not template:
        return None
    actor = dict(actor or {})
    lvl = _level_of(actor, sid, level_value)
    try:
        values = fn(actor, meta, lvl)
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return None
    text = render(template, values)
    if '—' in text:
        return None
    return text