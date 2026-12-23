# -*- coding: utf-8 -*-
"""三界令套装档位描述（数据来自真服快照 downstream.yssuit）。

物品悬浮里追加的格式与官服一致：

    套装：
    [2] 附加雷法攻击几率+30.0%
    [4] 攻击+160 狂暴几率+25.0%
    [6] 狂暴几率+25.0%
"""
import json
from pathlib import Path

_PATH = Path(__file__).with_name('native946_suit_data.json')
_DATA = None

# 这些属性按百分比显示（+30.0%），其余按点数显示（+160）
PERCENT_ATTRS = ('几率', '伤害', '加强', '忽视', '抗', '治疗', '上限')
# 例外：抗毒伤害是固定减伤点数，按点数显示（+153）
POINT_ATTRS = ('抗毒伤害',)

# 建号时的 (race, sex) → 套装表里的种族桶名。男=1 女=2。
RACE_BY_CODE = {
    (1, 1): '男人', (1, 2): '女人',
    (2, 1): '男妖', (2, 2): '女妖',
    (3, 1): '男仙', (3, 2): '女仙',
    (7, 1): '男巫', (7, 2): '女巫',
}


def data():
    global _DATA
    if _DATA is None:
        _DATA = json.loads(_PATH.read_text('utf-8'))
    return _DATA


def set_id(item_type, race=None):
    """Return the suit id of a client item type, or '' when it has none."""
    block = data()
    key = str(item_type)
    by_race = block.get('by_race') or {}
    if race:
        hit = (by_race.get(race) or {}).get(key)
        if hit:
            return hit
    return (block.get('by_type') or {}).get(key, '')


def _value(attr, raw):
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return '%s+%s' % (attr, raw)
    if any(mark in attr for mark in PERCENT_ATTRS) and not any(mark in attr for mark in POINT_ATTRS):
        return '%s+%.1f%%' % (attr, number)
    if number == int(number):
        return '%s+%d' % (attr, int(number))
    return '%s+%g' % (attr, number)


def describe(item_type, race=None):
    """Coloured tooltip block for the suit bonuses, '' when not a suit item."""
    suit = (data().get('sets') or {}).get(set_id(item_type, race))
    if not suit:
        return ''
    grouped = {}
    for pieces, attr, value in suit.get('bonus') or ():
        grouped.setdefault(int(pieces), []).append(_value(attr, value))
    if not grouped:
        return ''
    lines = ['[%d] %s' % (pieces, ' '.join(grouped[pieces])) for pieces in sorted(grouped)]
    return '#r#G套装：#n' + ''.join('#r#G%s#n' % line for line in lines)
