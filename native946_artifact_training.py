"""Five-element materials and the old three-position artifact furnace."""
from time import time

from native946_role_systems import notice, require, save, state, wire

POWDERS = {kind: (element, duration) for start, duration in ((6010, 1), (6421, 5))
           for element, kind in enumerate(range(start, start + 5))}
PERIOD = 360
EXP_PER_PERIOD = 670
EXP_LIMIT = 9000
REQUESTS = {311, 312, 315, 323, 324}


def furnace(db, cid):
    return state(db, cid, 'artifact_furnace', dict(stock={}, credit=[0]*5, next_at=0, targets={}, experience={}))


def units(saved, element):
    return saved['credit'][element] + sum(row['count'] * POWDERS[int(key)][1]
                                          for key, row in saved['stock'].items() if POWDERS[int(key)][0] == element)


def remaining(saved, owned):
    return {iid: skill for iid, skill in saved['targets'].items()
            if int(iid) in owned and owned[int(iid)]['skill'] == skill
            and saved['experience'].get(str(skill), 0) < EXP_LIMIT}


def settle(saved, owned, now):
    if not saved['next_at']:
        return False
    targets = remaining(saved, owned)
    if not targets:
        saved['next_at'] = 0
        return True
    if now < saved['next_at']:
        return False
    eligible = max((EXP_LIMIT - saved['experience'].get(str(skill), 0) + EXP_PER_PERIOD - 1) // EXP_PER_PERIOD
                   for skill in targets.values())
    cycles = min(1 + (now - saved['next_at']) // PERIOD, eligible, *(units(saved, e) for e in range(5)))
    for element in range(5):
        needed = max(0, cycles - saved['credit'][element])
        saved['credit'][element] = max(0, saved['credit'][element] - cycles)
        if not needed:
            continue
        key, row = next((k, v) for k, v in saved['stock'].items() if POWDERS[int(k)][0] == element)
        per_item = POWDERS[int(key)][1]
        consumed = (needed + per_item - 1) // per_item
        saved['credit'][element] += consumed * per_item - needed
        row['count'] -= consumed
        if not row['count']:
            del saved['stock'][key]
    for skill in set(targets.values()):
        key = str(skill)
        saved['experience'][key] = min(EXP_LIMIT, saved['experience'].get(key, 0) + cycles * EXP_PER_PERIOD)
    saved['next_at'] += cycles * PERIOD
    if not remaining(saved, owned) or not all(units(saved, e) for e in range(5)):
        saved['next_at'] = 0
    return True


def packets(saved):
    materials = [dict(key=int(key), value=row['count']) for key, row in sorted(saved['stock'].items())]
    return [wire(309, materials), wire(307, int(bool(saved['next_at'])))]


def move_in(db, cid, saved, iid):
    from native946_inventory_features import owned, consume
    item = owned(db, cid, iid)
    kind = item['type']
    require(item['page'] == 8 and kind in POWDERS, '请从第一页普通背包选择五行材料。')
    expiry = db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?', (iid,)).fetchone()
    binding = expiry[0] if expiry else 0
    require(binding <= 0, '有使用期限的材料不能长期存入炉内。')
    element = POWDERS[kind][0]
    for key in saved['stock']:
        require(int(key) == kind or POWDERS[int(key)][0] != element, '请先取回同一五行栏中的另一种材料。')
    row = saved['stock'].setdefault(str(kind), dict(count=0, bound=binding < 0))
    require(row['bound'] == (binding < 0), '请先取回绑定状态不同的材料。')
    amount = min(item['amount'], 99 - row['count'])
    require(amount > 0, '该材料栏已放满99个。')
    consume(db, cid, iid, amount)
    row['count'] += amount


def receive(game, db, mid, args, equipped, owned):
    from native946_inventory_features import give
    cid = game.progression.cid
    saved = furnace(db, cid)
    now = int(time())
    changed = settle(saved, owned, now)
    if mid in (311, 312):
        require(not saved['next_at'], '修炼期间不可操作物品。')
        if mid == 311:
            move_in(db, cid, saved, args[0])
        else:
            row = saved['stock'].pop(str(args[0]), None)
            require(row is not None, '炉内没有这种待取材料。')
            give(db, game.progression, args[0], row['count'], bound=row['bound'])
    elif mid == 323 and not saved['next_at']:
        targets = {str(iid): owned[iid]['skill'] for iid in equipped if iid}
        saved['targets'] = targets
        require(remaining(saved, owned), '请先在炼妖炉装入可继续修炼的法宝。')
        require(all(units(saved, e) for e in range(5)), '请放齐金、木、土、水、火五种材料。')
        saved['next_at'] = now + PERIOD
    elif mid == 324:
        saved['next_at'] = 0
    if changed or mid != 315:
        save(db, cid, 'artifact_furnace', saved)
    game._artifact_due = saved['next_at']
    game._artifact_panel_used = True
    result = packets(saved)
    if mid == 324 and any(saved['credit']):
        result.append(notice('未用完的超级材料效力已保留，下次修炼会先使用。'))
    return result


def tick(game):
    due = getattr(game, '_artifact_due', None)
    now = int(time())
    if due is None:
        from native946_storage import StorageBusy
        try:
            with game.progression.transaction(write=False) as db:
                due = furnace(db, game.progression.cid)['next_at']
            game._artifact_due = due
        except StorageBusy:
            return ()
    if not due or now < due:
        return ()
    from native946_role_artifacts import available
    from native946_storage import StorageBusy
    try:
        with game.progression.transaction() as db:
            cid = game.progression.cid
            saved = furnace(db, cid)
            changed = settle(saved, available(db, cid), now)
            if changed:
                save(db, cid, 'artifact_furnace', saved)
    except StorageBusy:
        return ()
    game._artifact_due = saved['next_at']
    return tuple(packets(saved)) if changed and getattr(game, '_artifact_panel_used', False) else ()
