"""The original Classic forum panels backed by realm posts, funds and weekly votes."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import time

from native946_codec import packet, text_notice
from native946_friends import clean_text

RULES=json.loads(Path(__file__).with_name('native946_forum_rules.json').read_text('utf8'))
TZ=timezone(timedelta(hours=RULES['timezone_hours']))
REQUESTS=frozenset(range(566,582))
WRITES={567,568,569,570,571,577,578,579,581}
LIST_TYPES=['string','string','number','number','number']
SPEC={566:'n',567:'ss',568:'s',569:'nns',570:'nns',571:'nns',572:'nn',573:'n',574:'n',575:'n',
      576:'n',577:'n',578:'ns',579:'s',580:'n',581:'n'}
LIMITS={567:(30,400),568:(200,),569:(100,),570:(100,),571:(400,),578:(400,),579:(100,)}

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_forum_posts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, author INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        title TEXT NOT NULL, body TEXT NOT NULL, born INTEGER NOT NULL, edited INTEGER NOT NULL DEFAULT 0,
        deleted TEXT NOT NULL DEFAULT '', visits INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_forum_replies(
        post INTEGER NOT NULL REFERENCES native_forum_posts(id) ON DELETE CASCADE, floor INTEGER NOT NULL,
        author INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, body TEXT NOT NULL,
        born INTEGER NOT NULL, edited INTEGER NOT NULL DEFAULT 0, deleted TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(post,floor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_forum_support(
        post INTEGER NOT NULL REFERENCES native_forum_posts(id) ON DELETE CASCADE, donor INTEGER NOT NULL REFERENCES characters(id),
        day INTEGER NOT NULL, amount INTEGER NOT NULL CHECK(amount>0), body TEXT NOT NULL, sent INTEGER NOT NULL,
        PRIMARY KEY(post,donor,day,amount,body))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_forum_candidates(
        week INTEGER NOT NULL, cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        body TEXT NOT NULL, born INTEGER NOT NULL, PRIMARY KEY(week,cid))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_forum_votes(
        week INTEGER NOT NULL, owner TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE, candidate INTEGER NOT NULL,
        PRIMARY KEY(week,owner), FOREIGN KEY(week,candidate) REFERENCES native_forum_candidates(week,cid) ON DELETE CASCADE)""")
    db.execute('CREATE TABLE IF NOT EXISTS native_forum_notice(singleton INTEGER PRIMARY KEY CHECK(singleton=1), body TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS native_forum_post_author ON native_forum_posts(author,born)')
    db.execute('CREATE INDEX IF NOT EXISTS native_forum_reply_author ON native_forum_replies(author,born)')

def stamp(ts):
    return datetime.fromtimestamp(ts,TZ).strftime('%m-%d %H:%M')

def periods(ts):
    local=datetime.fromtimestamp(ts,TZ)
    day=int(local.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
    return day,day-local.weekday()*86400

def candidates(db,week):
    return db.execute("""SELECT fc.cid AS userid,c.name AS username,fc.cid AS showid,fc.body,
                count(v.owner) AS votecount FROM native_forum_candidates fc JOIN characters c ON c.id=fc.cid
                LEFT JOIN native_forum_votes v ON v.week=fc.week AND v.candidate=fc.cid WHERE fc.week=?
                GROUP BY fc.cid ORDER BY votecount DESC,fc.born,fc.cid LIMIT 100""",(week,)).fetchall()

def moderator(db,week):
    ranked=candidates(db,week-7*86400)
    return (ranked[0]['userid'],ranked[0]['username']) if ranked and ranked[0]['votecount'] else (0,'暂无版主')

def vote_panel(db,week):
    return packet(564,[('array','forum_vote_info')],[[dict(r) for r in candidates(db,week)]])

def pages(count,request,per):
    total=max(1,(count+per-1)//per)
    page=max(1,min(total,request))
    return page,total,(page-1)*per

def listing(db,cid,week,mode,requested):
    admin,name=moderator(db,week)
    notice=db.execute('SELECT body FROM native_forum_notice WHERE singleton=1').fetchone()
    personal=mode==575
    where='p.deleted=\'\''+(' AND p.author=?' if personal else '')
    args=(cid,) if personal else ()
    count=db.execute('SELECT count(*) FROM native_forum_posts p WHERE '+where,args).fetchone()[0]
    page,total,offset=pages(count,requested,RULES['list_size'])
    order='p.visits DESC, donated DESC, p.id DESC' if mode==574 else 'p.id DESC'
    query="""SELECT p.*,c.name,(SELECT coalesce(sum(amount),0) FROM native_forum_support s WHERE s.post=p.id) donated
        FROM native_forum_posts p JOIN characters c ON c.id=p.author WHERE """
    rows=db.execute(query+where+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,RULES['list_size'],offset))
    items=[dict(id=r['id'],title=r['title'],time=stamp(r['born']),auther=r['name'],top=0,
                access=str(r['visits']),money=r['donated']) for r in rows]
    return packet({574:558,575:559,580:563}[mode],LIST_TYPES+[('array','my_thread_list' if personal else 'thread_list'),'number'],
                  [notice[0] if notice else RULES['notice'],name,0,page,total,items,int(admin==cid)])

def post(db,ident):
    row=db.execute("""SELECT p.*,c.name FROM native_forum_posts p JOIN characters c ON c.id=p.author
                      WHERE p.id=? AND p.deleted=''""",(ident,)).fetchone()
    if row is None:raise ValueError('这个主题已移除或不存在。')
    return row

def replies(db,ident,requested):
    count=db.execute('SELECT count(*) FROM native_forum_replies WHERE post=?',(ident,)).fetchone()[0]
    page,total,offset=pages(count,requested,RULES['reply_size'])
    data=db.execute("""SELECT r.*,c.name FROM native_forum_replies r JOIN characters c ON c.id=r.author
        WHERE post=? ORDER BY floor LIMIT ? OFFSET ?""",(ident,RULES['reply_size'],offset))
    records=[dict(autherid=r['author'],index=r['floor'],time=stamp(r['born']),authername=r['name'],
                content='' if r['deleted'] else r['body'],editinfo=r['deleted'] or (stamp(r['edited'])+' 已编辑' if r['edited'] else '')) for r in data]
    return packet(561,['number','number',('array','reply_info')],[total,page,records])

def details(db,row,cid,week,page=1):
    donated=db.execute('SELECT coalesce(sum(amount),0) FROM native_forum_support WHERE post=?',(row['id'],)).fetchone()[0]
    supporters=db.execute("""SELECT s.*,c.name FROM native_forum_support s JOIN characters c ON c.id=s.donor
                             WHERE s.post=? ORDER BY s.sent DESC,s.rowid DESC LIMIT 30""",(row['id'],))
    awards=[dict(id=r['donor'],name=r['name'],time=stamp(r['sent']),amount=r['amount'],msg=r['body']) for r in supporters]
    return (packet(562,['number','string','number','string','string','number','string','string','string',('array','donateinfo'),'number'],
        [row['id'],row['title'],row['author'],row['name'],stamp(row['born']),donated,str(row['visits']),row['body'],
         stamp(row['edited'])+' 已编辑' if row['edited'] else '',awards,int(moderator(db,week)[0]==cid)]),replies(db,row['id'],page))

def menu(game):
    choices=[('浏览本服论坛','list'),('发表主题','publish'),('报名本周版主','campaign'),('查看候选人并投票','vote')]
    game.dialog_actions=[dict(kind='forum',op=op) for _,op in choices]
    return game.menu(RULES['notice'],[name for name,_ in choices],game.character['id'])

def choice(game,op):
    if op=='campaign':return packet(560,[],[])
    if op=='publish':return compose()
    _,week=periods(int(time()))
    with game.progression.transaction(write=False) as db:
        return vote_panel(db,week) if op=='vote' else listing(db,game.character['id'],week,580,1)

def compose(row=None):
    return packet(555,['number','string','number','string','string','string','string',('array','donateinfo')],
        [row['id'],row['title'],row['author'],row['name'],stamp(row['born']),row['body'],'',[]] if row else [0,'',0,'','','','',[]])

def receive(game,mid,r):
    limits=iter(LIMITS.get(mid,()))
    args=[r.integer() if t=='n' else clean_text(r.string(),next(limits)) for t in SPEC[mid]]
    r.finish()
    p=game.progression;cid=p.cid;ts=int(time());day,week=periods(ts)
    with p.transaction(write=mid in WRITES) as db:
        if mid in (574,575,580):return listing(db,cid,week,mid,args[0])
        if mid==566 and not args[0]:return compose()
        if mid==567:
            title,body=args
            old=db.execute('SELECT id FROM native_forum_posts WHERE author=? AND title=? AND body=? AND born>=? ORDER BY id DESC LIMIT 1',
                           (cid,title,body,ts-RULES['retry_seconds'])).fetchone()
            if not old:
                if db.execute('SELECT count(*) FROM native_forum_posts WHERE author=? AND born>=?',(cid,day)).fetchone()[0]>=RULES['max_daily_threads']:
                    raise ValueError('今日发布主题数已满。')
                ident=db.execute('INSERT INTO native_forum_posts(author,title,body,born) VALUES(?,?,?,?)',(cid,title,body,ts)).lastrowid
            else:ident=old[0]
            return details(db,post(db,ident),cid,week)
        if mid==568:
            if moderator(db,week)[0]!=cid:raise ValueError('只有本周当选版主能修改公告。')
            db.execute('INSERT INTO native_forum_notice VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET body=excluded.body',(args[0],))
            return listing(db,cid,week,580,1)
        if mid in (573,579,581):
            if mid==573:
                candidate=db.execute('SELECT body FROM native_forum_candidates WHERE week=? AND cid=?',(week,args[0])).fetchone()
                if not candidate:raise ValueError('该角色尚未报名本周选举。')
                return packet(565,['string'],[candidate[0]])
            if mid==579:
                if (not db.execute('SELECT 1 FROM native_forum_candidates WHERE week=? AND cid=?',(week,cid)).fetchone()
                        and db.execute('SELECT count(*) FROM native_forum_candidates WHERE week=?',(week,)).fetchone()[0]>=100):
                    raise ValueError('本周候选名额已满。')
                db.execute('INSERT INTO native_forum_candidates VALUES(?,?,?,?) ON CONFLICT(week,cid) DO UPDATE SET body=excluded.body',
                           (week,cid,args[0],ts))
            else:
                candidate=db.execute('SELECT c.owner FROM native_forum_candidates f JOIN characters c ON c.id=f.cid WHERE week=? AND cid=?',
                                     (week,args[0])).fetchone()
                if not candidate or candidate[0]==p.owner:raise ValueError('请选择其他账号已报名的候选人。')
                db.execute('INSERT INTO native_forum_votes VALUES(?,?,?) ON CONFLICT(week,owner) DO NOTHING',(week,p.owner,args[0]))
            return vote_panel(db,week)
        ident=args[0];row=post(db,ident)
        if mid==566:return compose(row)
        if mid==572:return replies(db,ident,args[1])
        if mid==577:
            if getattr(game,'_forum_last_read',None)!=ident:
                db.execute('UPDATE native_forum_posts SET visits=visits+1 WHERE id=?',(ident,))
                game._forum_last_read=ident
            return details(db,post(db,ident),cid,week)
        if mid==576:
            return (*details(db,row,cid,week),text_notice('在主题里点击捐款，款项直接交给作者。'))
        if mid==570:
            from native946_player_market import cash
            _,amount,body=args
            if row['author']==cid or not 1<=amount<=RULES['donation_limit']:
                raise ValueError('仅可向其他作者捐款，每笔1至100万两。')
            inserted=db.execute('INSERT OR IGNORE INTO native_forum_support VALUES(?,?,?,?,?,?)',(ident,cid,day,amount,body,ts))
            if inserted.rowcount:
                cash(db,cid,-amount)
                cash(db,row['author'],amount)
            view=details(db,row,cid,week)
            def updated():
                peer=game.party_service.online(row['author'])
                if peer and inserted.rowcount:
                    peer.progression._cached_snapshot=None
                    for frame in (*peer.progression.attribute_packets(),text_notice('本服论坛有一笔新的捐款到账。')):
                        game.party_service.enqueue(peer,frame)
                p._cached_snapshot=None
                return (*view,*p.attribute_packets())
            return game.defer_packets(updated)
        if mid==578:
            old=db.execute('SELECT floor FROM native_forum_replies WHERE post=? AND author=? AND body=? AND born>=? ORDER BY floor DESC LIMIT 1',
                           (ident,cid,args[1],ts-RULES['retry_seconds'])).fetchone()
            if not old:
                if db.execute('SELECT count(*) FROM native_forum_replies WHERE author=? AND born>=?',(cid,day)).fetchone()[0]>=RULES['max_daily_replies']:
                    raise ValueError('今日回复次数已满。')
                floor=db.execute('SELECT coalesce(max(floor),0)+1 FROM native_forum_replies WHERE post=?',(ident,)).fetchone()[0]
                db.execute('INSERT INTO native_forum_replies(post,floor,author,body,born) VALUES(?,?,?,?,?)',(ident,floor,cid,args[1],ts))
            else:floor=old[0]
            return details(db,row,cid,week,1+(floor-1)//RULES['reply_size'])
        _,floor,body=args
        target=db.execute('SELECT author,deleted FROM native_forum_replies WHERE post=? AND floor=?',(ident,floor)).fetchone() if floor else row
        if target is None or target['deleted'] or (target['author']!=cid and not (mid==569 and moderator(db,week)[0]==cid)):
            raise ValueError('没有编辑或删除此楼层的权限。')
        if floor:
            if mid==569:db.execute('UPDATE native_forum_replies SET deleted=? WHERE post=? AND floor=?',(body,ident,floor))
            else:db.execute('UPDATE native_forum_replies SET body=?,edited=? WHERE post=? AND floor=?',(body,ts,ident,floor))
            return details(db,row,cid,week,1+(floor-1)//RULES['reply_size'])
        if mid==569:
            db.execute('UPDATE native_forum_posts SET deleted=? WHERE id=?',(body,ident))
            return listing(db,cid,week,580,1)
        db.execute('UPDATE native_forum_posts SET body=?,edited=? WHERE id=?',(body,ts,ident))
        return details(db,post(db,ident),cid,week)
