"""The original house notice board deletes messages by their displayed Unix time."""
from secrets import randbelow
from time import monotonic,time

from native946_codec import packet

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_housing_notes(
        land INTEGER NOT NULL REFERENCES native_housing_lots(land) ON DELETE CASCADE,
        posted INTEGER NOT NULL,author INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        body TEXT NOT NULL,PRIMARY KEY(land,posted))""")

def host(g,db,land):
    from native946_community import SIGN_BASE,check_sign
    from native946_garden import friends
    check_sign(g,SIGN_BASE+land)
    entry=db.execute('SELECT owner FROM native_housing_lots WHERE land=? AND occupied=1',(land,)).fetchone()
    if not entry or not friends(db,g.progression.cid,entry['owner']):raise ValueError('此门牌留言簿仅供住户和好友查看。')
    return entry['owner']

def board(db,land,owner,cid):
    from native946_community import DISTRICT
    notes=[dict(sender=r['name'],content=r['body'],time=r['posted']) for r in db.execute(
        """SELECT n.posted,n.body,c.name FROM native_housing_notes n JOIN characters c ON c.id=n.author
           WHERE n.land=? ORDER BY n.posted DESC""",(land,))]
    return packet(1729,[('array','shequ_message'),'number','number','number'],[notes,DISTRICT,land,int(owner==cid)])

def open_board(g,nid,op):
    from native946_community import SIGN_BASE
    land=nid-SIGN_BASE
    with g.progression.transaction(write=False) as db:
        owner=host(g,db,land)
        if op=='notes':return board(db,land,owner,g.progression.cid)
    token=(1<<30)+randbelow(1<<29)
    g._house_note_session=dict(token=token,land=land,owner=owner,until=monotonic()+180)
    return packet(1023,[('array','npc_chat'),('array','string'),('array','number'),'number','number'],
                  [[dict(chat_msg='请在门牌留言簿写下最多80字的留言。',speaker=nid)],['留言'],[0],token,0])

def submit(g,r):
    n=r.take(1)[0]
    if n>1:raise ValueError('留言输入格式无效。')
    body=r.string().decode('gb18030').strip() if n else None
    token=r.integer();r.finish();s=getattr(g,'_house_note_session',None)
    if not s or token!=s['token'] or monotonic()>=s['until']:raise ValueError('请重新打开留言窗口。')
    if body is None:
        g._house_note_session=None
        return packet(1183,['string'],['dlg_npc_chat'])
    if not 1<=len(body)<=80 or '#' in body or not body.isprintable():raise ValueError('请输入1至80个普通文字。')
    with g.progression.transaction() as db:
        owner=host(g,db,s['land'])
        if owner!=s['owner']:raise ValueError('该住址的住户已变化。')
        stamp=int(time())
        if db.execute('SELECT 1 FROM native_housing_notes WHERE land=? AND posted=?',(s['land'],stamp)).fetchone():
            raise ValueError('刚刚已有留言，请稍后再写。')
        if db.execute('SELECT count(*) FROM native_housing_notes WHERE land=?',(s['land'],)).fetchone()[0]>=80:
            raise ValueError('留言簿已满，请联系住户清理。')
        db.execute('INSERT INTO native_housing_notes VALUES(?,?,?,?)',(s['land'],stamp,g.progression.cid,body))
        result=board(db,s['land'],owner,g.progression.cid)
        def finish():
            if getattr(g,'_house_note_session',None) is s:g._house_note_session=None
            return result
        return g.defer_packets(finish,fallback=result)

def delete(g,r):
    from native946_community import DISTRICT
    district,land=r.integer(),r.integer()
    times=[r.integer() for _ in range(r.take(1)[0])];r.finish()
    if district!=DISTRICT or not 1<=len(times)<=80:raise ValueError('留言地址或所选留言无效。')
    with g.progression.transaction() as db:
        owner=host(g,db,land)
        if owner!=g.progression.cid:raise ValueError('仅住户可以删除留言。')
        db.executemany('DELETE FROM native_housing_notes WHERE land=? AND posted=?',[(land,t) for t in times])
        return board(db,land,owner,g.progression.cid)
