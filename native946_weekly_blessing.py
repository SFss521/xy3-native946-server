"""Six weekly 946 featured-server drawings, using realm battle receipts and reward mail."""
from datetime import datetime,timedelta
import json
from pathlib import Path
from secrets import randbelow
from time import time

from native946_codec import packet,text_notice
from native946_role_systems import grade
from native946_server_benefits import START,TZ
from native946_story_comments import table_wire

RULES=json.loads(Path(__file__).with_name('native946_server_benefits_data.json').read_text('utf8'))['blessing']
REQUESTS={5369,5370,5371}
LIMIT=RULES['BaseConfig']['GradeLimit']
FIRST_MONDAY=int((START-timedelta(days=START.weekday())).timestamp())
WEEK=7*86400
TASKS=RULES['realm_combat_tasks']
WEIGHT=RULES['BaseConfig']['SpecialTicketWeight']
ROUND_TIMES=[6*86400+sum(int(v)*m for v,m in zip(r['DrawTime'].split(':'),(3600,60,1))) for r in RULES['DrawConfig']]


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_blessing_players(
        week INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        PRIMARY KEY(week,cid))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_blessing_tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,week INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,slot INTEGER NOT NULL, UNIQUE(week,cid,kind,slot))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_blessing_rounds(
        week INTEGER NOT NULL,round_no INTEGER NOT NULL,due INTEGER NOT NULL,result TEXT,
        PRIMARY KEY(week,round_no))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_blessing_online_minutes(
        week INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        last_minute INTEGER NOT NULL,PRIMARY KEY(week,cid))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_blessing_due ON native_blessing_rounds(due) WHERE result IS NULL')


def period(stamp):
    return FIRST_MONDAY+(stamp-FIRST_MONDAY)//WEEK*WEEK


def enroll(db,cid,stamp):
    monday=period(stamp)
    if not START.timestamp()<=stamp<monday+ROUND_TIMES[0] or grade(db,cid)<LIMIT:
        return False
    if db.execute('INSERT OR IGNORE INTO native_blessing_players VALUES(?,?)',(monday,cid)).rowcount:
        db.executemany('INSERT OR IGNORE INTO native_blessing_rounds VALUES(?,?,?,NULL)',
                       [(monday,n,monday+dt) for n,dt in enumerate(ROUND_TIMES,1)])
    return True


def gift_ticket(db,cid,index,stamp):
    if not enroll(db,cid,stamp):
        raise ValueError('流年特惠限80级起；本周奖券在周日20点开奖前发售。')
    db.execute("INSERT INTO native_blessing_tickets(week,cid,kind,slot) VALUES(?,?,'gift',?)",
               (period(stamp),cid,index))


def experience(db,cid,monday,stamp):
    from native946_liveness import score,total
    cutoff=min(int(stamp)+1,monday+ROUND_TIMES[0])
    start=max(monday,int(START.timestamp()))
    counts={}
    if start<cutoff:
        for row in db.execute('''SELECT (settled_at-?)/86400 AS day,
                substr(battle_id,1,instr(battle_id,':')-1) AS kind,count(*) AS amount
                FROM battle_results WHERE character_id=? AND victory=1 AND settled_at>=? AND settled_at<?
                GROUP BY day,kind''',(monday,cid,start,cutoff)):
            counts[row['day'],row['kind']]=row['amount']
    totals=[0]*7
    today_index=min(6,max(0,(int(stamp)-monday)//86400))
    today=[0]*7
    for i in range(today_index+1):
        day=monday+i*86400
        if not start<=day<cutoff:continue
        live=total(score(db,cid,datetime.fromtimestamp(day,TZ),until=cutoff))
        raw=[live,*[counts.get((i,key),0) for key,_ in TASKS]]
        daily=[min(value*r['Score'],r['DayScoreLimit']) for value,r in zip(raw,RULES['TaskConfig'])]
        for n,v in enumerate(daily):
            totals[n]=min(totals[n]+v,RULES['TaskConfig'][n]['WeekScoreLimit'])
        if i==today_index:today=daily
    earned=sum(totals)
    level=0
    while level<5 and earned>=RULES['ExpConfig'][str(level)]['NeedExp']:
        earned-=RULES['ExpConfig'][str(level)]['NeedExp']
        level+=1
    return level,earned,[[n+1,v,today[n]] for n,v in enumerate(totals)]


def update_tickets(db,cid,monday,stamp):
    level,xp,detail=experience(db,cid,monday,stamp)
    owned={r[0] for r in db.execute("SELECT slot FROM native_blessing_tickets WHERE week=? AND cid=? AND kind='grade'",(monday,cid))}
    db.executemany("INSERT INTO native_blessing_tickets(week,cid,kind,slot) VALUES(?,?,'grade',?)",
                   [(monday,cid,i) for i in range(1,level+1) if i not in owned])
    return level,xp,detail


def settle(db,stamp):
    from native946_reward_mail import issue
    due=db.execute('SELECT * FROM native_blessing_rounds WHERE result IS NULL AND due<=? ORDER BY week,round_no',(stamp,)).fetchall()
    prepared=set()
    for event in due:
        week=event['week']
        if week not in prepared:
            participants=db.execute('SELECT cid FROM native_blessing_players WHERE week=?',(week,)).fetchall()
            for row in participants:update_tickets(db,row[0],week,week+ROUND_TIMES[0])
            prepared.add(week)
        tickets=list(db.execute('''SELECT t.id,t.cid,t.kind,c.name FROM native_blessing_tickets t JOIN characters c ON c.id=t.cid
                                    WHERE t.week=? ORDER BY t.id''',(week,)))
        rank=event['round_no']
        award=RULES['DrawConfig'][rank-1]
        winners=[]
        while tickets and len(winners)<award['Number']:
            weights=[WEIGHT if t['kind']=='gift' else 1 for t in tickets]
            pick=randbelow(sum(weights))
            for t,w in zip(tickets,weights):
                if pick<w:break
                pick-=w
            winners.append(dict(ticket=t['id'],cid=t['cid'],name=t['name']))
            tickets=[x for x in tickets if x['cid']!=t['cid']]
            mail=RULES['mail']
            issue(db,t['cid'],f'weekly-blessing:{week}:{rank}',mail['template'],rank,stamp,mail['lifetime'],
                  dict(ItemType=award['ItemType'],Amount=1),0)
        db.execute('UPDATE native_blessing_rounds SET result=? WHERE week=? AND round_no=?',
                   (json.dumps(winners,ensure_ascii=False),week,rank))


def maintain(game,stamp=None):
    from native946_storage import StorageBusy
    stamp=int(time() if stamp is None else stamp)
    if stamp<getattr(game,'_weekly_blessing_next',0):return
    p=game.progression
    monday=period(stamp)
    try:
        with p.transaction(write=False) as db:
            due=db.execute('SELECT 1 FROM native_blessing_rounds WHERE result IS NULL AND due<=? LIMIT 1',(stamp,)).fetchone()
            joined=db.execute('SELECT 1 FROM native_blessing_players WHERE week=? AND cid=?',(monday,p.cid)).fetchone()
            needs=not joined and START.timestamp()<=stamp<monday+ROUND_TIMES[0] and grade(db,p.cid)>=LIMIT
        if needs or due:
            with p.transaction() as db:
                if needs:enroll(db,p.cid,stamp)
                if due:settle(db,stamp)
    except StorageBusy:return
    game._weekly_blessing_next=stamp-stamp%60+60


def online_bonus(game,stamp=None):
    from native946_storage import StorageBusy
    stamp=int(time() if stamp is None else stamp)
    week=period(stamp)
    opening=week+ROUND_TIMES[0]
    close=opening+2*3600
    previous=getattr(game,'_blessing_online_from',None)
    if stamp<max(opening,int(START.timestamp())) or stamp>close+5:
        game._blessing_online_from=None
        return ()
    if previous is None or previous<opening or previous>stamp:
        game._blessing_online_from=stamp
        return ()
    elapsed=min(stamp,close)-previous
    if elapsed<60:return ()
    if game.party_service.online(game.progression.cid) is not game:
        game._blessing_online_from=None
        return ()
    if elapsed>125:
        game._blessing_online_from=stamp
        return ()
    p=game.progression
    paid=0
    try:
        with p.transaction() as db:
            if grade(db,p.cid)>=LIMIT:
                for n in range(1,elapsed//60+1):
                    minute=(previous+n*60-opening)//60
                    changed=db.execute('''INSERT INTO native_blessing_online_minutes VALUES(?,?,?)
                        ON CONFLICT(week,cid) DO UPDATE SET last_minute=excluded.last_minute
                        WHERE last_minute<excluded.last_minute''',(week,p.cid,minute)).rowcount
                    if not changed:continue
                    level=db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
                    amount=level*RULES['realm_online_xp_per_level']
                    db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(amount,p.cid))
                    paid+=amount
                    if p.auto_level():game.summons.reconcile_levels()
    except StorageBusy:return ()
    game._blessing_online_from=previous+(elapsed//60)*60
    if not paid:return ()
    game.character.update(p.snapshot(fields=('level','experience')))
    return (*p.attribute_packets(),text_notice(f'流年·天降鸿福：获得{paid}点在线人物经验。'))


def receive(game,mid,r):
    r.finish()
    stamp=int(time())
    monday=period(stamp)
    p=game.progression
    if stamp<START.timestamp():raise ValueError('流年天降鸿福尚未开始。')
    with p.transaction() as db:
        if grade(db,p.cid)<LIMIT:raise ValueError('80级起可参与天降鸿福。')
        joined=enroll(db,p.cid,stamp) or db.execute('SELECT 1 FROM native_blessing_players WHERE week=? AND cid=?',(monday,p.cid)).fetchone()
        settle(db,stamp)
        level,xp,detail=update_tickets(db,p.cid,monday,stamp) if joined else (0,0,[[i,0,0] for i in range(1,8)])
        if mid==5369:
            return packet(5366,['string'],[table_wire(detail)]),text_notice('本服战斗经验栏依次结算：'+ '、'.join(label for _,label in TASKS)+'。')
        own=db.execute('SELECT id,kind FROM native_blessing_tickets WHERE week=? AND cid=? ORDER BY id',(monday,p.cid)).fetchall()
        results={row['round_no']:json.loads(row['result']) for row in db.execute(
            'SELECT round_no,result FROM native_blessing_rounds WHERE week=? AND result IS NOT NULL ORDER BY round_no',(monday,))}
        if mid==5370:
            last=results.get(max(results,default=0),[])
            return packet(5367,['number','string','number','number'],[0,table_wire([row['id'] for row in own]),stamp,last[0]['ticket'] if last else 0])
        regular=[row['id'] for row in own if row['kind']=='grade']
        special=[row['id'] for row in own if row['kind']=='gift']
        names={i:[w['name'] for w in winners] for i,winners in results.items()}
        return packet(5368,['number','number',('array','number'),('array','number'),'string','number','number'],
                      [level,xp,regular,special,table_wire(names),monday+ROUND_TIMES[0],0])
