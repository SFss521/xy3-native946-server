"""Native 946 disposition (秉性) data and lookup helpers.

Data source: client-946/bin_script.wdf chunk 0xE2834, COMMON_CONST.BINGXING.
The client exposes each row through ``GINFO.get_chc_cfg(id)`` and builds the
race dropdown in ``INFO`` panels by filtering ``BINGXING[row].race`` against
``HERO_D.get('race')`` then sorting by ``id``.  ``figure`` encodes the school
family plus the birth race (e.g. 妖人 = demon-family school, human character),
so we also use it to narrow the choices to the character's current school as
requested by the local server rules.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
with (ROOT / 'native946_bingxing_data.json').open(encoding='utf-8') as _fh:
    DATA = json.load(_fh)
ROWS = DATA['bingxing']

# Race constants in the client (mR_HUMAN / mR_DEMON / mR_IMMOR / mR_WITCH).
RACE_FIGURE = {1: '人', 2: '妖', 3: '仙', 7: '巫'}
# School id ranges from native946_role_growth.school_choices().
SCHOOL_FIGURE = {
    **{school: '人' for school in range(1, 5)},
    **{school: '仙' for school in range(5, 9)},
    **{school: '妖' for school in range(9, 13)},
    **{school: '巫' for school in range(15, 20)},
}
ATTRIBUTE_LABELS = (('cor', '气血'), ('mag', '法力'), ('str', '攻击'), ('spe', '速度'))


def get_chc_cfg(chc_id):
    """Mirror the client's ``GINFO.get_chc_cfg(id)`` (adds ``name``)."""
    row = ROWS.get(str(int(chc_id)))
    if not row:
        return None
    return dict(row, name=row['name'])


def school_figure(school):
    """School family used by the ``figure`` field (first character)."""
    school = int(school or 0)
    from native946_school import base_school

    return SCHOOL_FIGURE.get(base_school(school), '')


def available(race, school=0, *, ascension=0, sanctification=0):
    """Rows the master should offer, in the native dropdown order (by id)."""
    race = int(race or 0)
    birth = RACE_FIGURE.get(race, '')
    family = school_figure(school)
    result = []
    for key in sorted(ROWS, key=lambda value: int(value)):
        row = ROWS[key]
        if row['race'] != race:
            continue
        figure = row['figure']
        # A single-character figure is the neutral choice for this birth race;
        # a two-character figure is <school family><birth race>.
        matches_birth = figure == birth
        matches_school = bool(family) and len(figure) == 2 and figure == family + birth
        if not (matches_birth or matches_school):
            continue
        if row.get('need_feng') and not (ascension or sanctification):
            continue
        result.append(dict(row, name=row['name']))
    return result


def attribute_fix(chc_id):
    """Human-readable attribute modifiers from the native growth table."""
    from native946_growth import DATA

    row = DATA['dispositions'].get(str(int(chc_id)))
    if not row:
        return ''
    parts = []
    for key, label in ATTRIBUTE_LABELS:
        value = row.get(key, 1000) / 1000
        text = f'{value:.2f}'.rstrip('0').rstrip('.')
        parts.append(f'{label}修正{text}')
    return '、'.join(parts) + '。'
