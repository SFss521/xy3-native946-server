"""Seasonal 946 spending and level rankings backed by settled payments and grade history."""
from time import time

from native946_codec import packet,text_notice
from native946_story_comments import table_wire
from native946_server_benefits import BOOKS,START

DAY=86400
BEGIN=int(START.timestamp())
CLOCK_BASE=1072886400
PERIODS={'new':(14,), 'featured':(7,14,21,30)}
CLAIM_DAYS=7
REQUESTS={3916,3927,5385,5392}
CLAIMS={3927,5385}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_benefit_spending(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        total INTEGER NOT NULL CHECK(total>0),reached INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_benefit_grades(
        seq INTEGER PRIMARY KEY,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        grade INTEGER NOT NULL,stamp INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_benefit_grade_cutoff ON native_benefit_grades(cid,stamp,seq)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_benefit_rank_claims(
        kind TEXT NOT NULL,period INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,PRIMARY KEY(kind,period,cid))''')
    # Snapshot only grade transitions. Changes after a period closes cannot rewrite its rankings.
    source="""SELECT c.id AS cid,c.level+1000*coalesce(t.rebirth,0)+10000*coalesce(t.ascension,0)
              +100000*coalesce(t.sanctification,0) AS grade FROM characters c
              LEFT JOIN cultivation_state t ON t.character_id=c.id"""
    now_sql="CAST(strftime('%s','now') AS INTEGER)"
    db.execute(f"""INSERT INTO native_benefit_grades(cid,grade,stamp) SELECT cid,grade,{now_sql} FROM ({source}) candidate
        WHERE {now_sql} BETWEEN {BEGIN} AND {BEGIN+30*DAY-1}
        AND NOT EXISTS(SELECT 1 FROM native_benefit_grades h WHERE h.cid=candidate.cid)""")
    for table,column,event,name in (
            ('characters','id','INSERT','new_role'),('characters','id','UPDATE OF level','level'),
            ('cultivation_state','character_id','INSERT','new_grade'),
            ('cultivation_state','character_id','UPDATE OF rebirth,ascension,sanctification','cultivation')):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS native_benefit_track_{name} AFTER {event} ON {table}
            WHEN {now_sql} BETWEEN {BEGIN} AND {BEGIN+30*DAY-1}
            BEGIN INSERT INTO native_benefit_grades(cid,grade,stamp)
            SELECT cid,grade,{now_sql} FROM ({source}) candidate WHERE cid=NEW.{column}
            AND grade IS NOT (SELECT h.grade FROM native_benefit_grades h WHERE h.cid=candidate.cid ORDER BY seq DESC LIMIT 1);
            END""")


def record_spend(db,cid,amount,stamp=None):
    stamp=int(time() if stamp is None else stamp)
    if cid is not None and amount>0 and BEGIN<=stamp<BEGIN+14*DAY:
        db.execute('''INSERT INTO native_benefit_spending VALUES(?,?,?) ON CONFLICT(cid) DO UPDATE SET
                      total=total+excluded.total,reached=excluded.reached''',(cid,amount,stamp))


def standing(db,kind,period,stamp):
    cutoff=min(stamp+1,BEGIN+PERIODS[kind][period-1]*DAY)
    if kind=='new':
        return db.execute('''SELECT cid,total AS value FROM native_benefit_spending
                             ORDER BY total DESC,reached,cid LIMIT 20''').fetchall()
    return db.execute('''WITH latest AS (
        SELECT cid,grade,stamp,row_number() OVER(PARTITION BY cid ORDER BY stamp DESC,seq DESC) AS last
        FROM native_benefit_grades WHERE stamp<?)
        SELECT cid,grade AS value FROM latest WHERE last=1 AND grade>=50 ORDER BY grade DESC,stamp,cid LIMIT 100''',
        (cutoff,)).fetchall()


def claimable_periods(db,cid,kind,stamp):
    for n,day in enumerate(PERIODS[kind],1):
        end=BEGIN+day*DAY
        if end<=stamp<end+CLAIM_DAYS*DAY and not db.execute(
                'SELECT 1 FROM native_benefit_rank_claims WHERE kind=? AND period=? AND cid=?',(kind,n,cid)).fetchone():
            yield n


def position(rows,cid):
    return next((i for i,r in enumerate(rows,1) if r['cid']==cid),0)


def shown_period(db,cid,kind,stamp):
    for n in claimable_periods(db,cid,kind,stamp):
        if position(standing(db,kind,n,stamp),cid):return n
    return next((n for n,end in enumerate(PERIODS[kind],1) if stamp<BEGIN+end*DAY),len(PERIODS[kind]))


def times(kind,period):
    end=BEGIN+DAY*PERIODS[kind][period-1]-1
    expiry=end+CLAIM_DAYS*DAY
    if kind=='new':
        rel=lambda ts:(ts-CLOCK_BASE)//DAY+1
        return packet(3914,['string','number','number'],['本服玉帛消费排行',rel(end),rel(expiry)])
    return packet(5376,['string','number','number','number'],['流年服等级排行',end,expiry,period])


def result(db,p,kind,period,stamp):
    from native946_cosmetics import appearance
    from native946_nice_ids import identity
    from native946_role_systems import grade
    rows=standing(db,kind,period,stamp)
    short=[];top=[]
    for i,r in enumerate(rows,1):
        cid=r['cid']
        name=db.execute('SELECT name FROM characters WHERE id=?',(cid,)).fetchone()[0]
        display=identity(db,cid)['showid']
        short.append(table_wire([i,display,name,r['value']]))
        if i<=3:
            look=appearance(db,cid)
            shape=look.pop('shape')
            top.append(dict(look,Shape=shape,UserId=display,Name=name,Value=r['value'],Level=r['value']))
    rank=position(rows,p.cid)
    kinds=['number','string',('array','string'),'string','number']
    at=BEGIN+PERIODS[kind][period-1]*DAY
    desc=('本期已结榜，七天内可领奖。' if stamp>=at else '本期正在统计。')
    if kind=='new':
        spent=db.execute('SELECT total FROM native_benefit_spending WHERE cid=?',(p.cid,)).fetchone()
        return packet(3915,kinds,[rank,desc,short,table_wire(top),spent[0] if spent else 0])
    exp=db.execute('SELECT experience FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
    return packet(5374,[*kinds,'number'],[rank,desc,short,table_wire(top),grade(db,p.cid),exp])


def claim(db,p,kind,stamp):
    from native946_inventory_features import give
    from native946_hero_titles import grant_temporary
    for n in claimable_periods(db,p.cid,kind,stamp):
        rank=position(standing(db,kind,n,stamp),p.cid)
        if not rank:continue
        book=BOOKS[kind]['ToplistRewards']
        rows=book if kind=='new' else book[n-1]
        row=next(r for r in rows if r['From']<=rank<=r['To'])
        for item,amount in row['Items']:give(db,p,item,amount)
        if row.get('Title'):
            grant_temporary(db,p.cid,row['Title'],stamp+row['TitleTimeOut']*DAY,'流年等级排行第%d名。'%rank)
        db.execute('INSERT INTO native_benefit_rank_claims VALUES(?,?,?,?)',(kind,n,p.cid,rank))
        return n
    raise ValueError('本服当前没有可领取的结榜奖励。')


def receive(game,kind,mid,stamp):
    if not BEGIN<=stamp<BEGIN+(PERIODS[kind][-1]+CLAIM_DAYS)*DAY:
        raise ValueError('本期排行尚未开始或已过领奖期限。')
    p=game.progression
    with p.transaction(write=mid in CLAIMS) as db:
        n=claim(db,p,kind,stamp) if mid in CLAIMS else shown_period(db,p.cid,kind,stamp)
        replies=(times(kind,n),result(db,p,kind,n,stamp))
    if mid not in CLAIMS:return replies
    return game.defer_packets(lambda:(*p.item_packets(),*replies,text_notice('本期排名奖励已领取。')))
