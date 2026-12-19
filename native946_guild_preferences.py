"""Construction limits belong to the guild, automatic-donation selections to its member."""
import json
import re
from pathlib import Path
from time import monotonic

from native946_codec import packet
from native946_guilds import _membership
from native946_lua_values import table
from native946_role_systems import save, state

REQUESTS = {2632, 2640, 3372, 3373, 3375}
WRITES = {2640, 3373}
MATERIALS = frozenset(json.loads(Path(__file__).with_name('native946_org_donation_items.json').read_text('utf8')))
SLICE = 128  # b6a6089c, send a short final slice (possibly empty) after full slices.


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_repair_limits (
        guild_id INTEGER NOT NULL REFERENCES native_guilds(id) ON DELETE CASCADE,
        building INTEGER NOT NULL CHECK(building BETWEEN 31 AND 51),
        selection INTEGER NOT NULL CHECK(selection IN (1,2)),
        PRIMARY KEY(guild_id,building))''')


def serialized(items):
    return '{' + ','.join(f'[{key}]=true' for key in items) + '}'


def receive(game, mid, reader):
    p = game.progression
    with p.transaction(write=mid in WRITES) as db:
        member = _membership(db, p.cid)
        if member is None:
            raise ValueError('请先加入帮派。')
        guild = member['guild_id']
        if mid in (2632, 2640):
            from native946_guild_construction import BUILDINGS
            if mid == 2640:
                pairs = [(reader.integer(), reader.integer()) for _ in range(reader.take(1)[0])]
                reader.finish()
                if member['master'] != p.cid:
                    raise ValueError('只有帮主可以修改建筑维修限制。')
                if len(dict(pairs)) != len(pairs) or any(k not in BUILDINGS or v not in (1,2) for k,v in pairs):
                    raise ValueError('建筑维修选项无效。')
                db.executemany('''INSERT INTO native_guild_repair_limits VALUES(?,?,?)
                    ON CONFLICT(guild_id,building) DO UPDATE SET selection=excluded.selection''',
                    [(guild,k,v) for k,v in pairs])
            else:
                reader.finish()
            selected = dict(db.execute('SELECT building,selection FROM native_guild_repair_limits WHERE guild_id=?',(guild,)))
            return packet(2633, [('array','pair_number')],
                          [[dict(key=k, value=selected.get(k, 1)) for k in BUILDINGS]])

        if mid == 3372:
            reader.finish()
            settings = state(db, p.cid, 'org_auto_donation')
            items = settings.get('items', [])
            parts = [packet(3374, ['string'], [serialized(items[i:i+SLICE])]) for i in range(0,len(items),SLICE)]
            # The final callback applies the check box and refreshes both item lists.
            return (*parts, packet(3371, ['number'], [settings.get('ignore', 0)]))
        if mid == 3375:
            flag = reader.integer()
            reader.finish()
            if flag not in (0,1):
                raise ValueError('自动帮派捐献选项无效。')
            game._org_donation_draft = (guild, flag, frozenset(), monotonic())
            return None

        draft = vars(game).pop('_org_donation_draft', None)
        raw = reader.string().decode('gb18030')
        reader.finish()
        if not draft or draft[0] != guild or monotonic() - draft[3] > 60:
            raise ValueError('请重新打开自动帮派捐献设置后保存。')
        part = table(re.sub(r'\bTrue\b', 'true', raw), nodes=2*SLICE+1)
        if len(part) > SLICE or not part.keys() <= MATERIALS or any(v is not True and not (type(v) is int and v == 1) for v in part.values()):
            raise ValueError('所选物品不在原版帮派捐献目录内。')
        combined = draft[2] | part.keys()
        if len(part) == SLICE:
            game._org_donation_draft = (guild, draft[1], frozenset(combined), monotonic())
            return None
        save(db,p.cid,'org_auto_donation',dict(ignore=draft[1],items=sorted(combined)))
        return None
