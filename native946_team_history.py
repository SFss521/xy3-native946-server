"""The 946 member-history tab and reports retain the actual party relationship."""
from time import time
from native946_codec import packet
from native946_role_systems import grade,save,state
from native946_story_comments import table_wire

KEY='recent_team_members'

def joined(db,team,cid):
    now=int(time())
    previous=[m['character_id'] for m in team['members']]
    for owner,peers in [(cid,previous),*((other,[cid]) for other in previous)]:
        history=state(db,owner,KEY,{'peers':[]})['peers']
        fresh=[dict(cid=other,team=team['id'],at=now) for other in peers]
        save(db,owner,KEY,dict(peers=(fresh+[r for r in history if r['cid'] not in peers])[:20]))

def panel(db,cid):
    from native946_mall_portraits import current
    rows=[]
    for r in state(db,cid,KEY,{'peers':[]})['peers']:
        other=r['cid']
        role=db.execute('SELECT name,role_id FROM characters WHERE id=?',(other,)).fetchone()
        if role:
            rows.append(dict(Id=other,Name=role[0],Icon=current(db,other) or role[1],Grade=grade(db,other),
                             HostName='本服',Time=r['at'],Report=int(r.get('reported',False))))
    return packet(4419,['string'],[table_wire(rows)])

def report(game,reader):
    target,reason=reader.integer(),reader.integer()
    msg=reader.string().decode('gb18030').strip()
    reader.finish()
    if reason not in range(1,5) or len(msg)>50 or any(not ch.isprintable() for ch in msg):
        raise ValueError('请在四种举报类型中选择，说明最多50个字。')
    p=game.progression
    with p.transaction() as db:
        history=state(db,p.cid,KEY,{'peers':[]})
        record=next((row for row in history['peers'] if row['cid']==target),None)
        if record is None:raise ValueError('只可举报最近实际组队的队友。')
        if not record.get('reported'):
            db.execute('''CREATE TABLE IF NOT EXISTS native_team_reports(
                         reporter INTEGER NOT NULL,target INTEGER NOT NULL,team_id INTEGER NOT NULL,
                         reason INTEGER NOT NULL,content TEXT NOT NULL,created INTEGER NOT NULL,
                         PRIMARY KEY(reporter,target,team_id))''')
            db.execute('INSERT OR IGNORE INTO native_team_reports VALUES(?,?,?,?,?,?)',
                       (p.cid,target,record['team'],reason,msg,int(time())))
            record['reported']=True
            save(db,p.cid,KEY,history)
        return panel(db,p.cid)
