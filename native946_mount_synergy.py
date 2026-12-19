"""Classic mount rune and guardian stunt combinations, shared by combat and the 946 panel."""
import json
from math import ceil
from pathlib import Path

DATA = json.loads(Path(__file__).with_name('native946_mount_synergy_data.json').read_text('utf8'))
PAIRS = {int(k): tuple(v) for k, v in DATA['runes'].items()}
RULES = {int(k): v for k, v in DATA['skills'].items()}
LOCAL = DATA['local']
SPELL_DAMAGE = frozenset((335,336,337,338,339,346,347,348,4042,4044,4045,4615))
ATTRIBUTES = {300: (('hpmax','mpmax'),('attack','initiative')), 301: (('mpmax',),), 302: (('initiative',),),
              303: (('attack',),), 304: (('hpmax',),), 305: (('DodValue',),), 306: (('AttValue',),),
              307: (('FatalRate',),), 308: (('CruelRate',),), 309: (('FanjiRate',),)}


def base_strength(direction, active, attributes, practice, rebirth, grade):
    mag, strength, cor, multiplier = DATA['weights'][str(active)]
    fix = DATA['fix_factor'][str(direction)] if direction <= 5 else 1 + (grade // 121) / 10
    weighted = attributes['mag']*mag + attributes['str']*strength + attributes['cor']*cor
    return ceil(multiplier * (fix * weighted / 462 + practice / 250000 + rebirth / 60))


def apply(guardian, fu, direction, record):
    from native946_mount_growth import ADVANCED, WATER_BEAST, stats
    attributes = stats(fu)
    others = [row for key, row in record['runes'].items() if row is not fu and row.get('opened')
              and int(key.split(':')[0]) not in ADVANCED and int(key.split(':')[0]) != WATER_BEAST]
    cross = min(LOCAL['cross_cap'], sum(row['grade'] for row in others) // LOCAL['cross_levels_per_point']
                + sum(sum(row['practice'].values()) for row in others) // LOCAL['cross_practice_per_point'])
    known = {s['stunt_id'] for s in guardian.get('innate_skills', ())}
    known.update(s['skill'] for s in guardian.get('learned_books', ()))
    if 4724 in known:
        known.discard(308)
    totals = {}
    panels = []
    for active in fu['active']:
        strength = base_strength(direction, active, attributes, fu['practice'].get(str(active), 0),
                                 fu['rei'], fu['grade']) + cross
        entries = []
        for skill in PAIRS.get(active, ()):
            if skill not in known:
                continue
            rule = RULES[skill]
            hundredths = [strength * factor // 10 for factor in rule['factors_milli']]
            if rule['floor']:
                hundredths = [n // 100 * 100 for n in hundredths]
            entries.append(dict(add_skillid=skill, des=[n//100 if n%100==0 else n/100 for n in hundredths]))
            if skill not in totals or totals[skill][0] < strength:
                totals[skill] = strength, hundredths
        panels.append(entries)
    for skill, (_, amounts) in totals.items():
        for group, amount in zip(ATTRIBUTES.get(skill, ()), amounts):
            for key in group:
                multiplier = 10 if key in ('FatalRate','CruelRate','FanjiRate') else 1
                guardian[key] = guardian.get(key, 0) + multiplier * amount // 100
    guardian['mount_rune_panels'] = panels
    guardian['mount_stunt_bonus'] = {skill: amounts[0] for skill, (_, amounts) in totals.items()}


def bonus(actor, skill, scale=1):
    """Return flat points by default, or percentage points multiplied by scale."""
    return actor.get('mount_stunt_bonus', {}).get(skill, 0) * scale // 100
