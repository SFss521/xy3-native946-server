"""Revision 946 guardian flash queue, shared by the panel and combat."""
from native946_codec import packet
from native946_innate_effects import has
from native946_role_systems import save, state

REQUESTS = {3124,3126,3761,3762}
SYSTEM = 'guardian_flash_order'


def eligible(pet):
    return has(pet, 4144) or has(pet, 4630)


def ordered(db, owner, pets):
    saved = state(db, owner, SYSTEM).get('ids', [])
    ranks = {sid: rank for rank, sid in enumerate(saved)}
    return sorted(pets, key=lambda pet: ranks.get(pet['id'], len(saved)))


def combat_order(db, owner, pets):
    # Preserve other guardians' positions for the separate entry-assist skill.
    entries = iter(ordered(db, owner, [pet for pet in pets if eligible(pet)]))
    return [next(entries) if eligible(pet) else pet for pet in pets]


def needle_order(db,cid,pets):
    ranks={sid:i for i,sid in enumerate(state(db,cid,'needle_guardian_order').get('ids',[]))}
    return sorted(pets,key=lambda p:(ranks.get(p['id'],len(ranks)),p['id']))

def needle_receive(game,mid,reader):
    from native946_mount_growth import LOCAL,MountGrowth
    if mid==3126:
        sid,action=reader.integer(),reader.take(1)[0]
        if action not in (0,1):raise ValueError('守护次序只能上移或下移一位。')
    reader.finish()
    cid=game.character['id']
    with game.progression.transaction(write=mid==3126) as db:
        MountGrowth(game).owned(db,LOCAL['needle_entry']['mount'])
        ids=[p['id'] for p in needle_order(db,cid,game.summons.snapshot())]
        if mid==3126:
            if game.battle or sid not in ids:raise ValueError('请在战斗外选择自己的携带守护。')
            index=ids.index(sid)
            target=index+(1 if action else -1)
            if 0<=target<len(ids):
                ids[index],ids[target]=ids[target],ids[index]
                save(db,cid,'needle_guardian_order',{'ids':ids})
    return packet(3125 if mid==3126 else 3123,[('array','number')],[ids])

def receive(game, mid, reader):
    if mid in (3124,3126):
        return needle_receive(game,mid,reader)
    if mid == 3762:
        sid, offset = reader.integer(), reader.integer()
    reader.finish()
    cid = game.character['id']
    with game.progression.transaction(write=mid == 3762) as db:
        pets = [pet for pet in game.summons.snapshot() if eligible(pet)]
        sequence = [pet['id'] for pet in ordered(db, cid, pets)]
        fought = set((game.battle or {}).get('participants', {}))
        remaining = [pet_id for pet_id in sequence if pet_id not in fought]
        if mid == 3762:
            if offset not in (-1, 1):
                raise ValueError('守护闪现顺序每次只能移动一位。')
            if sid in remaining:
                index = remaining.index(sid)
                target = index + offset
                if 0 <= target < len(remaining):
                    other = remaining[target]
                    a, b = sequence.index(sid), sequence.index(other)
                    sequence[a], sequence[b] = other, sid
                    remaining[index], remaining[target] = other, sid
                    save(db, cid, SYSTEM, {'ids': sequence})
        used = [pet_id for pet_id in sequence if pet_id in fought]
    return packet(3760, [('array', 'number'), ('array', 'number')], [remaining, used])
