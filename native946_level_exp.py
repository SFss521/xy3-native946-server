"""人物 / 守护的等级升级经验与化境经验口径。

数据来源：`native946_level_exp_data.json`，由 `tools/build_level_exp_data.py`
从《大话3等级经验表.xlsx》生成。人物 0 转、1 转为官方公式；2 转、飞升、封圣
和守护 13 级以后、守护封圣为表格推算值，来源与信心标签随数据保存。

化境（封圣 185 级之后的「N 境 M 天」）官方没有逐段经验，按用户 2026-12-17
指定的本机规则：第 n 天 = 1亿 + 0.1亿×n，人物与守护同一条曲线。
"""
import json
from pathlib import Path

DATA = json.loads(Path(__file__).with_name('native946_level_exp_data.json').read_text(encoding='utf8'))
CHARACTER = {stage: {int(level): cost for level, cost in table['levels'].items()}
             for stage, table in DATA['character'].items()}
GUARDIAN = {stage: {int(level): cost for level, cost in table['levels'].items()}
            for stage, table in DATA['guardian'].items()}
JING = DATA['jing']


def stage(cultivation):
    """修行阶段对应哪张表：封圣 > 飞升 > 转生次数（三转沿用二转表）。

    cultivation 既可能是快照 dict，也可能是 sqlite3.Row，所以按列名取。
    """
    if not cultivation:
        return '0'

    def flag(name):
        try:
            return cultivation[name]
        except (KeyError, IndexError):
            return 0

    if flag('sanctification'):
        return 'saint'
    if flag('ascension'):
        return 'flight'
    return str(min(2, max(0, int(flag('rebirth') or 0))))


def _total(table, level, target, fallback):
    total = 0
    for rank in range(int(level), int(target)):
        cost = table.get(rank)
        if cost is None:
            cost = fallback(rank)
        total += cost
    return total


def character_cost(level, target, cultivation=None):
    """人物从 level 升到 target 需要的经验；表里缺行时按原公式兜底。"""
    name = stage(cultivation)
    table = CHARACTER[name]

    def fallback(rank):
        return (rank + 1) ** 3 + 50 if name == '0' else rank * 100

    return _total(table, level, target, fallback)


def guardian_cost(level, target, pet=None):
    """守护从 level 升到 target 需要的经验；表里缺行时按原 40×等级 兜底。"""
    table = GUARDIAN[stage(pet)]
    return _total(table, level, target, lambda rank: 40 * rank)


def jing_step_cost(done):
    """化境第 done+1 天所需经验：第 1 天 1.1 亿，之后每天 +0.1 亿。"""
    return int(JING['base'] + JING['step'] * (int(done) + 1))
