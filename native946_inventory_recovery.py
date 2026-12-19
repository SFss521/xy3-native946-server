"""Local recovery for discarded ordinary supplies."""

from time import time

from native946_codec import packet, text_notice
from native946_mall_bags import pages

REQUEST = 2813
KEEP_SECONDS = 7 * 86400
LIMIT = 48
TYPES = frozenset((*range(4000, 4039), *range(4050, 4060), *range(6010, 6015), *range(6421, 6426)))


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_discarded_supplies (
        item_id INTEGER PRIMARY KEY,
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        type INTEGER NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
        expiry INTEGER NOT NULL, discarded INTEGER NOT NULL
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS native_discarded_supplies_owner
        ON native_discarded_supplies(character_id, discarded DESC, item_id DESC)""")


def remember(db, row):
    from native946_progression import DATA
    if row['type'] not in TYPES or str(row['type']) not in DATA['items']:
        return
    now = int(time())
    cid = row['character_id']
    expiry = db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?', (row['id'],)).fetchone()
    db.execute('INSERT INTO native_discarded_supplies VALUES(?,?,?,?,?,?)',
               (row['id'], cid, row['type'], row['amount'], expiry[0] if expiry else 0, now))
    db.execute("""DELETE FROM native_discarded_supplies WHERE character_id=? AND
                  (discarded<=? OR expiry BETWEEN 1 AND ? OR item_id IN (
                     SELECT item_id FROM native_discarded_supplies WHERE character_id=?
                     ORDER BY discarded DESC, item_id DESC LIMIT -1 OFFSET ?))""",
               (cid, now - KEEP_SECONDS, now, cid, LIMIT))


def listing(game):
    p = game.progression
    now = int(time())
    with p.transaction(write=False) as db:
        rows = db.execute("""SELECT item_id id,type,amount FROM native_discarded_supplies
                             WHERE character_id=? AND discarded>? AND (expiry<=0 OR expiry>?)
                             ORDER BY discarded DESC, item_id DESC LIMIT ?""",
                          (p.cid, now - KEEP_SECONDS, now, LIMIT)).fetchall()
        items = [dict(row, page=8, slot=i % 24 + 1) for i, row in enumerate(rows)]
        records = p.item_records(db, items)
    for entry in records:
        entry['can_trade'] = 0
    return packet(2812, [('array', 'item_info')], [records])


def recover(game, reader):
    iid = reader.integer()
    reader.finish()
    if game.battle is not None:
        raise ValueError('请先完成当前战斗。')
    p = game.progression
    now = int(time())
    with p.transaction() as db:
        row = db.execute("""SELECT * FROM native_discarded_supplies WHERE item_id=? AND character_id=?
                             AND discarded>? AND (expiry<=0 OR expiry>?)""",
                         (iid, p.cid, now - KEEP_SECONDS, now)).fetchone()
        if not row or row['type'] not in TYPES:
            raise ValueError('这件物品没有可用的本服取回记录。')
        page, slot = p._free_bag_slot(db, pages(db, p.cid))
        db.execute('INSERT INTO inventory(id,character_id,type,page,slot,amount) VALUES(?,?,?,?,?,?)',
                   (iid, p.cid, row['type'], page, slot, row['amount']))
        if row['expiry']:
            db.execute('INSERT INTO cosmetic_expiry(item_id,expires) VALUES(?,?)', (iid, row['expiry']))
        db.execute('DELETE FROM native_discarded_supplies WHERE item_id=?', (iid,))
    return game.defer_packets(lambda: (*p.item_packets(item_ids={iid}), listing(game), text_notice('物品已取回。')))
