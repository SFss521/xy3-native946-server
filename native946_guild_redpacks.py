"""Native guild-channel red packets backed by the realm account wallet."""
from secrets import randbelow, token_hex
from time import time

from native946_codec import packet, text_notice
from native946_friends import clean_text
from native946_guilds import CORE_GROUP, _membership
from native946_mall_portraits import current as portrait
from native946_player_market import MAX_CASH, cash
from native946_story_comments import table_wire

REQUESTS={5154,5155,5156,5159}
WRITES={5155,5156}
# Classic 946 INFO_ORG.BaseConfig (configs.wdf ab0e6f02 and dc9670c3).
PRICES=(88,688,1288,8888)
RATIO=2000
LIFETIME=24*3600
DAILY_COUNT=10
DAILY_YUBO=20000
CHAT_TYPES=['number']*2+['string']*3+['number']*4+['byte']+['number']*2+['byte']*2+['number']*2+['string']*2+['number','string']
DETAIL_TYPES=['string','string',*['number']*5,'string','number','number',('array','redpack_record')]


def schema(db):
    # Retain outstanding sender refunds when a guild disbands.
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_redpacks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, draft TEXT NOT NULL UNIQUE, guild_id INTEGER NOT NULL,
        sender INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, owner TEXT NOT NULL,
        sender_name TEXT NOT NULL, icon INTEGER NOT NULL, showid INTEGER NOT NULL,
        tier INTEGER NOT NULL, price INTEGER NOT NULL, portions INTEGER NOT NULL,
        total INTEGER NOT NULL, message TEXT NOT NULL, created INTEGER NOT NULL,
        refunded INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_redpack_guild ON native_guild_redpacks(guild_id,created)')
    db.execute('CREATE INDEX IF NOT EXISTS native_redpack_sender ON native_guild_redpacks(sender,created)')
    db.execute('CREATE INDEX IF NOT EXISTS native_redpack_daily ON native_guild_redpacks(owner,created)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_redpack_claims (
        pack INTEGER NOT NULL REFERENCES native_guild_redpacks(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL, user_name TEXT NOT NULL, icon INTEGER NOT NULL,
        amount INTEGER NOT NULL CHECK(amount>0), time INTEGER NOT NULL, PRIMARY KEY(pack,user_id))''')


def paid_balance(db,owner):
    row=db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(owner,)).fetchone()
    return row[0] if row else 0


def award_record(db,row):
    return [dict(r) for r in db.execute('SELECT user_id,user_name,icon,amount,time FROM native_guild_redpack_claims '
                                        'WHERE pack=? ORDER BY time,rowid',(row['id'],))]


def detail(row,records,now):
    return packet(5157,DETAIL_TYPES,[str(row['id']),row['sender_name'],row['icon'],0,row['tier'],row['total'],
                  row['portions'],row['message'],row['created'],int(now>=row['created']+LIFETIME),records])


def status(row,records,now):
    return packet(5158,['string','number','number','number'],
                  [str(row['id']),len(records),row['portions'],int(now>=row['created']+LIFETIME)])


def bubble(row):
    return packet(95,CHAT_TYPES,[3,row['sender'],row['sender_name'],row['message'],'',row['created'],0,0,
        row['showid'],int(row['showid']!=row['sender']),0,0,0,0,row['icon'],0,'','本服',0,
        table_wire({'OrgRedPackId':str(row['id'])})])


def member(db,cid,*,send=False):
    m=_membership(db,cid)
    if not m:raise ValueError('请先加入帮派。')
    if send and m['member_group']!=CORE_GROUP and m['master']!=cid:
        raise ValueError('只有帮派核心成员可以发放帮派红包。')
    return m


def open_panel(game):
    now=int(time())
    with game.progression.transaction(write=False) as db:
        m=member(db,game.progression.cid,send=True)
        guild=m['guild_id']
        count=db.execute('SELECT count(*) FROM native_guild_members WHERE guild_id=?',(guild,)).fetchone()[0]
        balance=paid_balance(db,game.progression.owner)
    game._guild_redpack_draft=(token_hex(16),guild,now)
    return packet(695,['number','number'],[74,balance]),packet(5160,['number'],[count])


def after_commit(game,db,guild,public,private,refresh=None):
    recipients=[r[0] for r in db.execute('SELECT character_id FROM native_guild_members WHERE guild_id=?',(guild,))]
    def deliver():
        service=game.party_service
        with service.lock:
            for cid in recipients:
                other=service.online(cid)
                if other is not None and other is not game:
                    for frame in public:service.enqueue(other,frame)
        return (*public,*private,*(refresh() if refresh else ()))
    return game.defer_packets(deliver,fallback=(*public,*private))


def send(game,tier,count,message):
    from native946_cosmetics import Cosmetics
    from native946_nice_ids import identity
    p=game.progression
    now=int(time())
    draft=getattr(game,'_guild_redpack_draft',None)
    with p.transaction() as db:
        m=member(db,p.cid,send=True)
        guild=m['guild_id']
        if not draft or draft[1]!=guild or not 0<=now-draft[2]<=600:
            raise ValueError('请重新打开帮派红包面板。')
        old=db.execute('SELECT * FROM native_guild_redpacks WHERE draft=?',(draft[0],)).fetchone()
        if old:return detail(old,award_record(db,old),now)
        members=db.execute('SELECT count(*) FROM native_guild_members WHERE guild_id=?',(guild,)).fetchone()[0]
        if tier not in range(1,len(PRICES)+1) or not 1<=count<=min(254,members):
            raise ValueError('请选择有效档位，份数不能超过帮派人数。')
        start=((now+8*3600)//86400)*86400-8*3600
        n,spent=db.execute('SELECT count(*),coalesce(sum(price),0) FROM native_guild_redpacks WHERE owner=? AND created>=? AND created<?',
                           (p.owner,start,start+86400)).fetchone()
        price=PRICES[tier-1]
        if n>=DAILY_COUNT or spent+price>DAILY_YUBO:raise ValueError('本账号今日红包次数或玉帛额度已用尽。')
        if not db.execute('UPDATE mall_account_wallet SET yubo=yubo-? WHERE owner=? AND yubo>=?',(price,p.owner,price)).rowcount:
            raise ValueError('本服账号的可用玉帛不足。')
        idx=db.execute('''INSERT INTO native_guild_redpacks
            (draft,guild_id,sender,owner,sender_name,icon,showid,tier,price,portions,total,message,created)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(draft[0],guild,p.cid,p.owner,game.character['name'],
            portrait(db,p.cid) or game.character['role_id'],identity(db,p.cid)['showid'],
            tier,price,count,price*RATIO,message,now)).lastrowid
        row=db.execute('SELECT * FROM native_guild_redpacks WHERE id=?',(idx,)).fetchone()
        paid=packet(695,['number','number'],[74,paid_balance(db,p.owner)])
        return after_commit(game,db,guild,(bubble(row),status(row,[],now)),(paid,),Cosmetics(game).currency_packets)


def access(game,key,grab):
    p=game.progression
    now=int(time())
    with p.transaction(write=grab) as db:
        guild=member(db,p.cid)['guild_id']
        row=db.execute('SELECT * FROM native_guild_redpacks WHERE id=? AND guild_id=?',(key,guild)).fetchone()
        if not row:raise ValueError('本帮没有这个红包。')
        records=award_record(db,row)
        if now>=row['created']+LIFETIME:
            return status(row,records,now),detail(row,records,now),text_notice(f"红包已过期，共领取{len(records)}/{row['portions']}份。")
        if not grab or len(records)>=row['portions'] or any(r['user_id']==p.cid for r in records):
            return detail(row,records,now)
        left=row['total']-sum(r['amount'] for r in records)
        slots=row['portions']-len(records)
        amount=left if slots==1 else 1+randbelow(min(left-slots+1,2*left//slots))
        cash(db,p.cid,amount)
        db.execute('INSERT INTO native_guild_redpack_claims VALUES(?,?,?,?,?,?)',(key,p.cid,game.character['name'],
                   portrait(db,p.cid) or game.character['role_id'],amount,now))
        records=award_record(db,row)
        return after_commit(game,db,guild,(status(row,records,now),),(detail(row,records,now),),p.attribute_packets)


def on_login(game):
    p=game.progression
    now=int(time())
    with p.transaction() as db:
        owed=db.execute('''SELECT p.id,p.total-p.refunded-coalesce(sum(c.amount),0) due
            FROM native_guild_redpacks p LEFT JOIN native_guild_redpack_claims c ON c.pack=p.id
            WHERE p.sender=? AND p.created<=? GROUP BY p.id HAVING due>0 ORDER BY p.id''',(p.cid,now-LIFETIME)).fetchall()
        credited=0
        if owed:
            capacity=MAX_CASH-db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            for key,due in owed:
                amount=min(due,capacity-credited)
                if amount<=0:break
                db.execute('UPDATE native_guild_redpacks SET refunded=refunded+? WHERE id=?',(amount,key))
                credited+=amount
            if credited:cash(db,p.cid,credited)
        frames=[]
        m=_membership(db,p.cid)
        if m:
            for row in reversed(db.execute('SELECT * FROM native_guild_redpacks WHERE guild_id=? AND created>? ORDER BY id DESC LIMIT 50',
                                           (m['guild_id'],now-LIFETIME)).fetchall()):
                records=award_record(db,row)
                if len(records)<row['portions']:frames.extend((bubble(row),status(row,records,now)))
    if credited:
        p._cached_snapshot=None
        frames.extend((*p.attribute_packets(),text_notice(f'过期帮派红包余款已返还{credited}两。')))
    return tuple(frames)


def receive(game,mid,reader):
    if mid==5159:
        reader.finish()
        return open_panel(game)
    if mid==5156:
        tier,count=reader.integer(),reader.integer()
        message=clean_text(reader.string(),48,allow_empty=True) or '恭喜发财，大吉大利'
        reader.finish()
        if len(message)>12:raise ValueError('红包祝福最多十二个字。')
        return send(game,tier,count,message)
    raw=reader.string()
    reader.finish()
    if not raw.isdigit() or len(raw)>18 or raw.startswith(b'0'):raise ValueError('红包编号无效。')
    return access(game,int(raw),mid==5155)
