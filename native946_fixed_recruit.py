"""Realm-local recruitment for the two independent 946 native platform modes."""
import json
from time import time

from native946_codec import packet,text_notice
from native946_friends import Friends,clean_text
from native946_story_comments import table_wire

REQUESTS=set(range(4933,4943))|{4944}
WRITES={4934,4941,4942}
WEEK=7*86400
FORM=['byte','byte','string',*['number']*4,('array','number'),'string']

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_fixed_ads (
        mode INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        kind INTEGER NOT NULL,body TEXT NOT NULL,expires INTEGER NOT NULL,PRIMARY KEY(mode,cid))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_fixed_ads_active ON native_fixed_ads(mode,kind,expires)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_fixed_groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,mode INTEGER NOT NULL,leader INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        UNIQUE(mode,leader))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_fixed_members (
        mode INTEGER NOT NULL,cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        team INTEGER NOT NULL REFERENCES native_fixed_groups(id) ON DELETE CASCADE, PRIMARY KEY(mode,cid))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_fixed_roster ON native_fixed_members(team,cid)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_fixed_pending (
        team INTEGER NOT NULL REFERENCES native_fixed_groups(id) ON DELETE CASCADE,
        player INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, kind INTEGER NOT NULL,
        intro TEXT NOT NULL,expires INTEGER NOT NULL, PRIMARY KEY(team,player,kind))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_fixed_chat (
        id INTEGER PRIMARY KEY AUTOINCREMENT, team INTEGER NOT NULL REFERENCES native_fixed_groups(id) ON DELETE CASCADE,
        sender INTEGER NOT NULL REFERENCES characters(id), stamp INTEGER NOT NULL, body TEXT NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_fixed_chat_team ON native_fixed_chat(team,id)')

def group(db,mode,cid):
    return db.execute('SELECT t.* FROM native_fixed_members m JOIN native_fixed_groups t ON t.id=m.team WHERE m.mode=? AND m.cid=?',(mode,cid)).fetchone()

def roster(db,team):
    return [r[0] for r in db.execute('SELECT cid FROM native_fixed_members WHERE team=? ORDER BY (cid=?) DESC,cid',(team['id'],team['leader']))]

def read_ad(db,mode,cid):
    row=db.execute('SELECT * FROM native_fixed_ads WHERE mode=? AND cid=?',(mode,cid)).fetchone()
    return dict(row,body=json.loads(row['body'])) if row else None

def positions(reader):
    n=reader.take(1)[0]
    values=[reader.integer() for _ in range(n)]
    if n>8 or len(set(values))!=n or any(v not in range(1,9) for v in values):raise ValueError('招募位置无效。')
    return values

def person(game,db,cid,ad=None):
    from native946_cosmetics import appearance
    from native946_fashion import score
    from native946_tasks import grade_number
    friends=Friends(game)
    r=friends.record(db,friends.target(db,cid))
    look=appearance(db,cid)
    result=dict(look,id=cid,showid=r['showid'],icon=r['icon'],name=r['name'],school=r['school'],race=r['race'],
        shape=look.get('shape') or r['shape'],flyreigrade=grade_number(r['level'],r['rei'],r['fly'],r['feng']),
        jing=r['jing'],server_id=0,server_name='本机接入',fashion_score=score(db,cid),
        zsgscore=0,starlevel=0,taglist='{}',extra='{}',need_poslist='{}',intro='',title='')
    if ad:
        title,zsg,star,pref,online,pos,intro=ad['body']
        result.update(title=title,need_zsgscore=zsg,need_starlevel=star,preference=pref,online_time=online,
                      need_poslist=table_wire(pos),intro=intro)
    return result

def detail(game,db,mode,kind,who):
    me=game.progression.cid
    who=who or me
    team=group(db,mode,who)
    ids=roster(db,team) if team and kind==2 else [who]
    leader=ids[0]
    ad=read_ad(db,mode,leader)
    if ad and ad['kind']!=kind:ad=None
    if not ad and who!=me and not team:raise ValueError('此角色尚未公开该招募。')
    active=int(bool(ad and ad['expires']>int(time()) and (kind!=2 or len(ids)<5)))
    users=[person(game,db,cid,ad if cid==leader else None) for cid in ids]
    return packet(4931,['byte','byte','number',('array','fixed_team_platform_user'),'byte','number'],
        [mode,kind,who,users,active,ad['expires'] if active else 0])

def page_args(reader):
    start,end=reader.integer(),reader.integer()
    if start<1 or end<start or end-start>=100:raise ValueError('招募页码无效。')
    return start,end

def page_packet(mid,mode,start,end,items,record,kind=None):
    page=items[start-1:end]
    prefix=['byte'] if kind is None else ['byte','byte']
    first=[mode] if kind is None else [mode,kind]
    return packet(mid,[*prefix,'number','number','number',('array',record)],
                  [*first,start,min(end,len(items)),len(items),page])

def blocked(db,one,two):
    return db.execute('SELECT 1 FROM native_contacts WHERE group_id=2 AND ((character_id=? AND target_id=?) OR (character_id=? AND target_id=?))',(one,two,two,one)).fetchone()

def leader_only(team,cid):
    if not team or team['leader']!=cid:raise ValueError('此操作需要固定队队长。')

def deliver(game,ids,reply,own):
    def send():
        for cid in ids:
            peer=game.party_service.online(cid)
            if peer:game.party_service.enqueue(peer,reply)
        return own
    return game.defer_packets(send)

def publish(game,db,mode,r,ts):
    cid=game.progression.cid
    kind=r.take(1)[0]
    title=clean_text(r.string(),60)
    zsg,star,pref,online=[r.integer() for _ in range(4)]
    pos=positions(r)
    intro=clean_text(r.string(),240,allow_empty=True)
    r.finish()
    if kind not in (1,2) or not pos or not 0<=zsg<=100000 or not 0<=star<=100 or not (0<=pref<=4 and 0<=online<=4):
        raise ValueError('请检查招募类型、位置和筛选条件。')
    team=group(db,mode,cid)
    if kind==2:
        if team:leader_only(team,cid)
        else:
            key=db.execute('INSERT INTO native_fixed_groups(mode,leader) VALUES(?,?)',(mode,cid)).lastrowid
            db.execute('INSERT INTO native_fixed_members VALUES(?,?,?)',(mode,cid,key))
            db.execute('DELETE FROM native_fixed_pending WHERE player=? AND team IN (SELECT id FROM native_fixed_groups WHERE mode=?)',(cid,mode))
    elif team:raise ValueError('已有固定队的角色请先离队。')
    body=json.dumps([title,zsg,star,pref,online,pos,intro],ensure_ascii=False)
    db.execute('INSERT INTO native_fixed_ads VALUES(?,?,?,?,?) ON CONFLICT(mode,cid) DO UPDATE SET kind=excluded.kind,body=excluded.body,expires=excluded.expires',
               (mode,cid,kind,body,ts+WEEK))
    return detail(game,db,mode,kind,cid)

def operate(game,db,mode,r,ts):
    cid=game.progression.cid;op=r.take(1)[0];target=r.integer()
    intro=clean_text(r.string(),240,allow_empty=True);r.finish()
    team=group(db,mode,cid)
    if op in (11,12):
        ad=read_ad(db,mode,cid)
        if not ad or ad['kind']!=target:raise ValueError('请先发布对应招募。')
        if target==2:leader_only(team,cid)
        db.execute('UPDATE native_fixed_ads SET expires=? WHERE mode=? AND cid=?',(ts+WEEK if op==11 else 0,mode,cid))
        return detail(game,db,mode,target,cid)
    if op in (9,10):
        if not team:raise ValueError('当前没有固定队。')
        if op==9:
            leader_only(team,cid)
            if target==cid or target not in roster(db,team):raise ValueError('只能移除本队其他成员。')
        elif target!=cid:raise ValueError('只能退出自己的固定队。')
        before=roster(db,team)
        if team['leader']==target:
            db.execute('DELETE FROM native_fixed_groups WHERE id=?',(team['id'],))
            db.execute('DELETE FROM native_fixed_ads WHERE mode=? AND cid=?',(mode,cid))
        else:db.execute('DELETE FROM native_fixed_members WHERE team=? AND cid=?',(team['id'],target))
        notice=text_notice('固定队名单已更新。')
        return deliver(game,[i for i in before if i!=cid],notice,notice)
    if op not in (1,2,3,4,5,6,7,8,13) or target<=0 or target==cid or blocked(db,cid,target):
        raise ValueError('固定队对象或操作无效。')
    # Applications flow player -> leader, invitations flow leader -> player.
    sent_by_leader=op in (2,3,5,8,13)
    player=target if sent_by_leader else cid
    leader=cid if sent_by_leader else target
    team=group(db,mode,leader)
    leader_only(team,leader)
    if not db.execute('SELECT 1 FROM characters WHERE id=?',(player,)).fetchone():raise ValueError('未找到本服角色。')
    key=team['id'];kind=1 if op in (1,2,3,4) else 2
    if op in (1,5,13):
        ad=read_ad(db,mode,leader if op==1 else player)
        if op==13:
            if not db.execute('SELECT 1 FROM native_contacts WHERE character_id=? AND target_id=? AND group_id NOT IN (2,3)',(leader,player)).fetchone() or not game.party_service.online(player):
                raise ValueError('请从在线好友名单选择队员。')
        elif not ad or ad['expires']<=ts or ad['kind']!=(2 if op==1 else 1):raise ValueError('该招募已经关闭。')
        if group(db,mode,player) or len(roster(db,team))>=5:raise ValueError('对方已有固定队或队伍人数已满。')
        pending=db.execute('SELECT expires FROM native_fixed_pending WHERE team=? AND player=? AND kind=?',(key,player,kind)).fetchone()
        if pending and pending[0]>ts:return text_notice('已经提交，请等待对方处理。')
        db.execute('INSERT OR REPLACE INTO native_fixed_pending VALUES(?,?,?,?,?)',(key,player,kind,intro,ts+WEEK))
        who=game.character['name']
        msg=packet(4932,['byte','byte','number','string'],[mode,13,leader,who+'邀请你加入固定队。']) if op==13 else text_notice(who+'发来固定队申请或邀请。')
        return deliver(game,[target],msg,text_notice('已提交固定队申请或邀请。'))
    deleted=db.execute('DELETE FROM native_fixed_pending WHERE team=? AND player=? AND kind=? AND expires>?',(key,player,kind,ts)).rowcount
    if not deleted:raise ValueError('此申请或邀请已结束。')
    if op in (2,6):
        if group(db,mode,player) or len(roster(db,team))>=5:raise ValueError('队伍已满或角色已经入队。')
        db.execute('INSERT INTO native_fixed_members VALUES(?,?,?)',(mode,player,key))
        db.execute('DELETE FROM native_fixed_ads WHERE mode=? AND cid=?',(mode,player))
        db.execute('DELETE FROM native_fixed_pending WHERE player=? AND team IN (SELECT id FROM native_fixed_groups WHERE mode=?)',(player,mode))
        msg=text_notice('固定队申请已通过。')
        return deliver(game,[target],msg,detail(game,db,mode,2,cid))
    msg=text_notice('申请或邀请已撤回或拒绝。')
    return deliver(game,[target],msg,msg)

def receive(game,mid,r):
    mode=r.take(1)[0]
    if mode not in (1,2):raise ValueError('固定队平台类型无效。')
    cid=game.progression.cid;ts=int(time())
    with game.progression.transaction(write=mid in WRITES) as db:
        team=group(db,mode,cid)
        if mid==4933:
            kind,action=r.take(1)[0],r.take(1)[0];r.finish()
            if kind not in (1,2) or action not in (1,2):raise ValueError('招募窗口类型无效。')
            if team and (kind==1 or team['leader']!=cid):raise ValueError('当前成员不能创建新的招募。')
            ad=read_ad(db,mode,cid)
            values=ad['body'] if ad and ad['kind']==kind else ['',0,0,0,0,[],'']
            return packet(4925,FORM,[mode,kind,*values])
        if mid==4934:return publish(game,db,mode,r,ts)
        if mid==4941:return operate(game,db,mode,r,ts)
        if mid==4938:
            index=r.take(1)[0];who=r.integer() or cid;r.finish()
            if index not in (1,2) or blocked(db,cid,who):raise ValueError('角色资料不可见。')
            return packet(4929,['byte','fixed_team_platform_user'],[mode,person(game,db,who,read_ad(db,mode,who))])
        if mid==4940:
            kind=r.take(1)[0];who=r.integer() or cid;r.finish()
            if kind not in (1,2) or blocked(db,cid,who):raise ValueError('无法查看此招募。')
            return detail(game,db,mode,kind,who)
        if mid in (4935,4936,4937):
            start,end=page_args(r)
            term=clean_text(r.string(),60,allow_empty=True) if mid==4936 else ''
            r.finish()
            if mid==4935:
                leader_only(team,cid)
                rows=db.execute('SELECT player,intro FROM native_fixed_pending WHERE team=? AND kind=1 AND expires>? ORDER BY player',(team['id'],ts))
            elif mid==4937:
                rows=db.execute('SELECT g.leader,p.intro FROM native_fixed_pending p JOIN native_fixed_groups g ON g.id=p.team WHERE g.mode=? AND p.player=? AND p.kind=2 AND p.expires>? ORDER BY g.leader',(mode,cid,ts))
            else:
                leader_only(team,cid)
                rows=db.execute("SELECT f.target_id,'' FROM native_contacts f JOIN characters c ON c.id=f.target_id WHERE f.character_id=? AND f.group_id NOT IN (2,3) AND instr(c.name,?)>0 ORDER BY f.target_id",(cid,term))
            results=[]
            for uid,intro in rows:
                if blocked(db,cid,uid) or (mid==4936 and (group(db,mode,uid) or not game.party_service.online(uid))):continue
                result=person(game,db,uid);result['intro']=intro;results.append(result)
            return page_packet(mid-9,mode,start,end,results,'fixed_team_platform_join')
        if mid==4939:
            search=r.take(1)[0];start,end=page_args(r);zone=r.take(1)[0]
            host,zsg,star,pref,online=[r.integer() for _ in range(5)];pos=positions(r);r.finish()
            if search not in (1,2) or zone not in range(5):raise ValueError('招募筛选类型无效。')
            opened=db.execute('SELECT min(created_at) FROM characters').fetchone()[0] or ts
            age=max(0,ts-opened)//86400
            age_band=2 if age<=365 else 3 if age<=1095 else 4
            found=[]
            for row in db.execute('SELECT cid FROM native_fixed_ads WHERE mode=? AND kind=? AND expires>? ORDER BY expires DESC,cid',(mode,search,ts)):
                uid=row[0]
                if host!=0 or zone not in (0,1,age_band) or blocked(db,cid,uid):continue
                ad=read_ad(db,mode,uid);title,z,s,p,o,seats,_=ad['body']
                if any(x and x!=y for x,y in [(zsg,z),(star,s),(pref,p),(online,o)]) or pos and not set(pos).intersection(seats):continue
                target_team=group(db,mode,uid)
                count=len(roster(db,target_team)) if target_team else 0
                if search==2 and (not target_team or count>=5):continue
                leader=target_team if search==2 else team
                player=cid if search==2 else uid
                clicked=bool(leader and db.execute('SELECT 1 FROM native_fixed_pending WHERE team=? AND player=? AND kind=? AND expires>?',(leader['id'],player,1 if search==2 else 2,ts)).fetchone())
                found.append((uid,ad,count,clicked))
            page=[dict(person(game,db,uid,ad),team_count=count,hasclick=int(clicked)) for uid,ad,count,clicked in found[start-1:end]]
            return packet(4930,['byte','byte','number','number','number',('array','fixed_team_platform_rank')],
                          [mode,search,start,min(end,len(found)),len(found),page])
        if not team:raise ValueError('请先加入本模式的固定队。')
        if mid==4942:
            from native946_mail import message_text
            message=message_text(r.string());r.finish()
            if len(message)>200:raise ValueError('固定队聊天最多200字。')
            previous=db.execute('SELECT stamp,body FROM native_fixed_chat WHERE team=? AND sender=? ORDER BY id DESC LIMIT 1',(team['id'],cid)).fetchone()
            if previous and previous['stamp']>=ts-2 and json.loads(previous['body'])['Msg']==message:return text_notice('这条固定队消息已经发出。')
            data=dict(UserId=cid,Name=game.character['name'],Icon=person(game,db,cid)['icon'],Msg=message,Time=ts,ItemLinks='{}')
            db.execute('INSERT INTO native_fixed_chat(team,sender,stamp,body) VALUES(?,?,?,?)',(team['id'],cid,ts,json.dumps(data,ensure_ascii=False)))
            db.execute('DELETE FROM native_fixed_chat WHERE team=? AND id NOT IN (SELECT id FROM native_fixed_chat WHERE team=? ORDER BY id DESC LIMIT 50)',(team['id'],team['id']))
            reply=packet(4943,['byte','string'],[mode,table_wire(data)])
            return deliver(game,[i for i in roster(db,team) if i!=cid],reply,reply)
        r.finish()
        history=[];size=2
        for row in db.execute('SELECT body FROM native_fixed_chat WHERE team=? ORDER BY id DESC',(team['id'],)):
            entry=table_wire(json.loads(row[0]))
            size+=len(entry)+1
            if size>60000:break
            history.append(entry)
        return packet(4945,['byte','number','string'],[mode,team['id'],'{'+','.join(reversed(history))+'}'])
