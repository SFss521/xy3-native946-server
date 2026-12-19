"""Persist both 946 advisor slots and apply their contributions to the parent guardian."""
from native946_canjun import ATTRS, CATALOG, POLICY, floor_of, progress, relation, sources
from native946_codec import packet
from native946_growth import species
from native946_progression import lua_data

EXCLUDED_KINDS = (9, 10, 11, 12, 14)
UNBOUND = '请先解除守护的参军关系。'


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_canjun_slots(
        main INTEGER NOT NULL REFERENCES summons(id) ON DELETE CASCADE,
        slot INTEGER NOT NULL CHECK(slot IN (1,2)),
        helper INTEGER NOT NULL UNIQUE REFERENCES summons(id) ON DELETE CASCADE,
        PRIMARY KEY(main,slot), CHECK(main<>helper))''')


def bound(db, sid):
    return db.execute('SELECT 1 FROM native_canjun_slots WHERE main=? OR helper=?', (sid, sid)).fetchone()


def leader(db, sid):
    row = db.execute('SELECT main FROM native_canjun_slots WHERE helper=?', (sid,)).fetchone()
    return row[0] if row else 0


def helpers(db, sid):
    return {r['slot']: dict(r) for r in db.execute('''SELECT a.slot,h.* FROM native_canjun_slots a
        JOIN summons h ON h.id=a.helper JOIN summons m ON m.id=a.main AND m.character_id=h.character_id
        WHERE a.main=? ORDER BY a.slot''', (sid,))}


def wared(db, sid, stage):
    seats = helpers(db, sid)
    return packet(3019, ['number']*3, [sid, seats.get(1, {}).get('id', 0),
                                      seats.get(2, {}).get('id', 0 if stage >= 57 else -1)])


def status(db, game, record):
    from native946_guardian_chamber import AVAILABLE
    values = {}
    cid = game.progression.cid
    for pet in db.execute('SELECT * FROM summons WHERE character_id=? AND '+AVAILABLE, (cid,)):
        sid = pet['id']
        owner = leader(db, sid)
        if owner:
            values[sid] = [2, owner]
        elif helpers(db, sid):
            values[sid] = [3]
        elif pet['fight']:
            values[sid] = [4]
        elif not activated(pet, record):
            values[sid] = [5]
    return packet(3018, ['string'], [lua_data(values)])


def activated(pet, record):
    return pet['type'] in CATALOG and CATALOG[pet['type']]['floor'] <= floor_of(record)


def select(game, sid, first, second):
    from native946_mount_stunts import load_controls
    from native946_player_market import is_held
    if game.battle is not None:
        raise ValueError('请先结束战斗再调整参军。')
    p = game.progression
    with p.transaction() as db:
        main = game.summons._owned(db, sid)
        record = progress(db, p.cid)
        if species(main['type'])['kind'] in EXCLUDED_KINDS or leader(db, sid) or is_held(db, 2, sid):
            raise ValueError('该守护当前不能担任主守护。')
        if second == -1 and record['stage'] < 57:
            second = 0
        if second and record['stage'] < 57:
            raise ValueError('第七层第三阶解锁第二个参军位。')
        chosen = [i for i in (first, second) if i]
        if sid in chosen or len(set(chosen)) != len(chosen):
            raise ValueError('主守护与各参军不能重复。')
        controls = load_controls(db, p.cid) if chosen else {}
        for hid in chosen:
            pet = game.summons._owned(db, hid)
            if not activated(pet, record):
                raise ValueError('万妖塔境界不足，或该种守护未开放参军。')
            if (pet['fight'] or pet['show'] or hid in controls or is_held(db, 2, hid)
                or leader(db, hid) not in (0, sid) or helpers(db, hid)
                or db.execute('SELECT 1 FROM native_team_guardian_assists WHERE summon_id=?',(hid,)).fetchone()):
                raise ValueError('请先让候选守护休息并解除展示、挂牌、助战、管制或原有依附。')
        db.execute('DELETE FROM native_canjun_slots WHERE main=?', (sid,))
        db.executemany('INSERT INTO native_canjun_slots VALUES(?,?,?)',
                       [(sid, slot, hid) for slot, hid in enumerate((first, second), 1) if hid])
        reply = wared(db, sid, record['stage'])
        status_packet = status(db, game, record)
    return game.defer_packets(lambda: (reply, status_packet, *game.summons.sync()), fallback=(reply,status_packet))


def add(row, values):
    for key, value in values.items():
        row[key] = row.get(key, 0) + value


def basic_values(kind, pet, stage):
    base, inherent = sources(kind, pet)
    floor = CATALOG[kind]['floor']
    steps = min(9, max(0, stage - (floor - 1) * 9))
    raised = sum(i % 3 != 0 for i in range(1, steps + 1))
    percent = 100 + raised * (10,10,12,12,14,14,15,15,17)[floor - 1]
    return [b * percent // 100 for b in base], inherent


def decorate(db, row):
    record = progress(db, row['character_id'])
    stage = record['stage']
    row['canjun'] = int(bool(leader(db, row['id'])))
    resists = {}
    for ability in POLICY['global_stats']:
        if ability['stage'] <= stage:
            add(row, ability['stats'])
            add(resists, {k:v for k,v in ability['stats'].items() if k.startswith('Re')})
    row['canjun_resists'] = resists
    seats = helpers(db, row['id'])
    from native946_canjun_skills import unlocked
    row['canjun_skills'] = unlocked(row['type'], (pet['type'] for pet in seats.values()))
    for slot, pet in seats.items():
        base, inherent = basic_values(pet['type'], pet, stage)
        percents = [POLICY['relation_percent'][1 + relation(row, pet)]]
        if len(seats) == 2:
            percents.append(POLICY['relation_percent'][1 + relation(pet, seats[3-slot])])
        add(row, dict(zip(ATTRS, [(b+i) * sum(percents) // (100 * len(percents)) for b,i in zip(base,inherent)])))
        floor = CATALOG[pet['type']]['floor']
        if stage >= floor * 9:
            add(row, POLICY['active_stats'][str(floor)])
