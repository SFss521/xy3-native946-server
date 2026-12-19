"""946 参军守护的图鉴、依附属性和万妖塔境界。"""
import json
from pathlib import Path

from native946_codec import packet
from native946_growth import species
from native946_role_systems import state


DATA = json.loads(Path(__file__).with_name('native946_canjun_data.json').read_text('utf8'))
POLICY = DATA['policy']
CATALOG = {int(kind): value for kind, value in DATA['species'].items()}
FLOORS = DATA['floors']
FLOOR_NUMBER = {row['scene']: i for i, row in enumerate(FLOORS, 1)}
ATTRS = ('hpmax', 'mpmax', 'attack', 'initiative')
LABELS = ('气血', '法力', '攻击', '速度')
INITIAL = ('hp', 'mp', 'attack', 'speed')
FIELDS = ('hp_max', 'mp_max', 'att_max', 'dod_max')
KEY = 'canjun_tower'
NPC = 7226
VALLEY = 2416


def progress(db, cid):
    return state(db, cid, KEY, dict(stage=0, exp=0, day='', wins=0))


def floor_of(record):
    return min(9, record['stage'] // 9 + 1)


def threshold(record):
    return POLICY['training_per_stage'] * floor_of(record)


def panel(db, cid):
    record = progress(db, cid)
    floor = floor_of(record)
    return packet(3020, ['number'] * 4, [floor, record['stage'] - (floor - 1) * 9,
                                         record['exp'], threshold(record)])


def sources(kind, pet=None):
    if kind not in CATALOG:
        raise ValueError('这种守护不在946参军图鉴中。')
    native = species(kind)
    base = [pet['initial_' + a + '_adj'] for a in INITIAL] if pet else [native[k] for k in FIELDS]
    high = max(range(4), key=lambda i: native[FIELDS[i]])
    raw = [value // divisor for value, divisor in zip(base, POLICY['base_divisors'])]
    return raw, [value if i == high else 0 for i, value in enumerate(POLICY['inherent'])]


def property_packet(wire_id, wire_type, kind, pet=None, *, stage=0):
    from native946_canjun_roster import basic_values
    from native946_canjun_skills import catalogue_notes
    base, inherent = basic_values(kind, pet, stage)
    def describe(values):
        return '、'.join(f'{name}+{value}' for name, value in zip(LABELS, values) if value) or '无'
    return packet(3016, ['number', 'number', 'string', 'string'],
                  [wire_id, wire_type, '本服基础：' + describe(base), '本服固有：' + describe(inherent) + catalogue_notes(kind)])


def relation(left, right):
    if not left or not right:
        return 0
    a, b = left['type'], right['type']
    if b in CATALOG.get(a, {}).get('partners', ()) or a in CATALOG.get(b, {}).get('partners', ()):
        return 1
    races = sorted((species(a)['race'], species(b)['race']))
    if races in POLICY['averse_races']:
        return -1
    return 0


def navigation():
    from native946_navigation import npc_auto_trace
    from native946_world import world
    npc = world().npc(VALLEY, NPC)
    return npc_auto_trace(VALLEY, npc['x']//20, npc['y']//20, NPC, npc['name'])


def query(game, mid, r):
    if mid in (3025, 3026):
        r.finish()
        if mid == 3025:
            if game.battle:
                raise ValueError('战斗中不能前往蓝叶处。')
            return navigation()
        with game.progression.transaction(write=False) as db:
            return panel(db, game.progression.cid)
    sid = r.integer()
    value = r.integer()
    third = r.integer() if mid == 3022 else None
    r.finish()
    with game.progression.transaction(write=False) as db:
        if mid == 3021:
            stage = progress(db, game.progression.cid)['stage']
            if not sid and value:
                return property_packet(0, value, value, stage=stage)
            if sid > 0 and value == 0:
                pet = game.summons._owned(db, sid)
                return property_packet(sid, 0, pet['type'], pet, stage=stage)
            raise ValueError('请选择一个图鉴种类或一只携带守护。')
        main = game.summons._owned(db, sid)
        selected = [sid, *(i for i in (value, third) if i)]
        if len(selected) != len(set(selected)):
            raise ValueError('参军选择不能重复。')
        helpers = [game.summons._owned(db, i) if i else None for i in (value, third)]
        if any(p and p['type'] not in CATALOG for p in helpers):
            raise ValueError('候选守护不在参军图鉴中。')
        return packet(3017, ['number']*3,
                      [relation(main, helpers[0]), relation(main, helpers[1]), relation(*helpers)])
