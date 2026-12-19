"""Server-issued item mail for the Classic 946 mailbox."""
from time import time

from native946_codec import packet, text_notice
from native946_storage import transaction
from native946_story_comments import table_wire

REQUESTS={4137,4138,4139}

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_reward_mail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        origin TEXT NOT NULL, template INTEGER NOT NULL, position INTEGER NOT NULL,
        born INTEGER NOT NULL, expires INTEGER NOT NULL, item_type INTEGER NOT NULL,
        amount INTEGER NOT NULL CHECK(amount>0), bind_days INTEGER NOT NULL DEFAULT 0,
        seen INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0, removed INTEGER NOT NULL DEFAULT 0,
        UNIQUE(recipient,origin))""")
    db.execute('CREATE INDEX IF NOT EXISTS native_reward_mail_box ON native_reward_mail(recipient,removed,id)')

def issue(db,recipient,origin,template,rank,born,lifetime,rule,bind_days):
    db.execute("""INSERT INTO native_reward_mail
        (recipient,origin,template,position,born,expires,item_type,amount,bind_days)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(recipient,origin) DO NOTHING""",
        (recipient,origin,template,rank,born,born+lifetime,rule['ItemType'],rule['Amount'],bind_days if rule.get('NoTrade') else 0))

def wire(row):
    saved=dict(Type=row['item_type'],Amount=row['amount'],NoTrade=int(bool(row['bind_days'])))
    return packet(4136,['string',*['number']*5,*['string']*3],[str(row['id']),row['seen'],row['claimed'],
        row['born'],row['expires'],row['template'],table_wire([row['position']]),
        table_wire({'ItemObjs':[{'SaveData':saved}]}),'{}'])

def letters(game,db,after=0):
    rows=db.execute('SELECT * FROM native_reward_mail WHERE recipient=? AND removed=0 AND id>? ORDER BY id',
                    (game.character['id'],after)).fetchall()
    if rows:game._reward_mail_cursor=rows[-1]['id']
    return tuple(wire(row) for row in rows)

def receive(game,mid,reader):
    raw=reader.string()
    reader.finish()
    if raw==b'-1' and mid!=4139:
        mail_id=None
    elif raw.isdigit() and 1<=len(raw)<=18:
        mail_id=int(raw)
    else:
        raise ValueError('邮件编号无效。')
    cid=game.character['id']
    stamp=int(time())
    with transaction(game.characters.database,write=True) as db:
        rows=db.execute('SELECT * FROM native_reward_mail WHERE recipient=? AND removed=0 AND (id=? OR ? IS NULL) ORDER BY id',
                        (cid,mail_id,mail_id)).fetchall()
        replies=[]
        granted=False
        for row in rows:
            key=row['id']
            if mid==4139:
                if not row['seen']:
                    db.execute('UPDATE native_reward_mail SET seen=1 WHERE id=?',(key,))
                return None
            if mid==4137:
                if row['expires']>stamp and not (row['seen'] and row['claimed']):
                    if mail_id is not None:
                        return wire(row),text_notice('请先阅读邮件并领取附件。')
                    continue
                db.execute('UPDATE native_reward_mail SET removed=1 WHERE id=?',(key,))
                replies.append(packet(4135,['string'],[str(key)]))
                continue
            if row['expires']<=stamp or row['claimed']:
                if mail_id is not None:
                    return wire(row),text_notice('邮件附件已领取或已过期。')
                continue
            if row['bind_days']:
                from native946_featured_signin import CONFIG,dated_items
                from native946_farm import DATA
                key_type=str(row['item_type'])
                item=CONFIG['items'].get(key_type) or DATA['items'].get(key_type,{})
                dated_items(db,cid,row['item_type'],row['amount'],stamp+row['bind_days']*86400,item.get('max_stack') or 1)
            else:
                from native946_player_market import bag_slot
                page,slot=bag_slot(db,cid)
                db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                           (cid,row['item_type'],page,slot,row['amount']))
            db.execute('UPDATE native_reward_mail SET seen=1,claimed=1 WHERE id=?',(key,))
            replies.append(wire(db.execute('SELECT * FROM native_reward_mail WHERE id=?',(key,)).fetchone()))
            granted=True
    if granted:
        game.progression._cached_snapshot=None
        replies.extend(game.progression.item_packets())
        replies.append(text_notice('邮件附件已放入背包。'))
    return tuple(replies) or None
