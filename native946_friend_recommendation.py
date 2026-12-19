"""Native recommendations and Classic 946 GS referral score redemption on this realm."""
from datetime import datetime,timedelta,timezone
from time import time
from native946_codec import packet,text_notice

NPC=(2008,6712)
SHORTCUT=13
# Local referral account policy and fixed store. The milestone levels are stock item 46019.
STEPS=((10,2),(30,4),(50,6),(80,8),(1100,15),(2120,25))
OFFERS={6015:10,6046:20}
MONTHLY_LIMIT=4
TIMEOUT=60


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_referral_links(
        recruit_owner TEXT PRIMARY KEY, recruit INTEGER NOT NULL UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        sponsor INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,sponsor_owner TEXT NOT NULL,
        joined_month TEXT NOT NULL, milestones INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_referral_sponsors ON native_referral_links(sponsor_owner,joined_month)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_referral_scores(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE, points INTEGER NOT NULL CHECK(points>=0))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_referral_confirmations(
        id INTEGER PRIMARY KEY AUTOINCREMENT,sponsor INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        recruit INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, expires INTEGER NOT NULL, votes INTEGER NOT NULL DEFAULT 0)''')


def nearby(game):
    from native946_npc_services import NpcServices
    if game.character['map_id']!=NPC[0]:raise ValueError('请到傲来国好友推荐人处办理。')
    NpcServices(game).validate(NPC[1])


def candidates(game,db,kind):
    from native946_dating import blocked
    from native946_mentorship import basic
    from native946_role_growth import cfg,school
    from native946_tasks import grade_label
    if kind!=1:raise ValueError('推荐类别无效。')
    p=game.progression
    own=basic(db,p.cid)['flyreigrade']
    contacts={r[0] for r in db.execute('SELECT target_id FROM native_contacts WHERE character_id=?',(p.cid,))}
    choices=[]
    for cid in tuple(game.party_service.games):
        if cid==p.cid or cid in contacts:continue
        peer=game.party_service.online(cid)
        if not peer or peer.progression.owner==p.owner or blocked(db,p.cid,cid):continue
        data=basic(db,cid);rank=data['flyreigrade']
        guild=db.execute('SELECT g.name FROM native_guild_members m JOIN native_guilds g ON g.id=m.guild_id WHERE m.character_id=?',(cid,)).fetchone()
        sect=cfg()['SchoolConfig'].get(str(school(db,cid)),{})
        value=dict(user_id=cid,user_name=data['name'],org_name=guild[0] if guild else '无帮派',
                   reason='本服在线，同阶段优先',school_name=sect.get('Name','无门派'),grade=grade_label(rank),icon=data['icon'])
        choices.append((abs(rank-own),cid,value))
    return packet(595,['number',('array','intro_friend')],[kind,[v for _,_,v in sorted(choices)[:20]]])


def collect(db,cid):
    from native946_role_systems import grade
    total=0
    for row in db.execute('SELECT recruit,milestones FROM native_referral_links WHERE sponsor=?',(cid,)).fetchall():
        level=grade(db,row['recruit'])
        seen=row['milestones'];fresh=seen
        for i,(limit,award) in enumerate(STEPS):
            if level>=limit and not (seen>>i)&1:
                total+=award;fresh|=1<<i
        if fresh!=seen:db.execute('UPDATE native_referral_links SET milestones=? WHERE recruit=?',(fresh,row['recruit']))
    if total:db.execute('INSERT INTO native_referral_scores VALUES(?,?) ON CONFLICT(cid) DO UPDATE SET points=points+excluded.points',(cid,total))
    row=db.execute('SELECT points FROM native_referral_scores WHERE cid=?',(cid,)).fetchone()
    return row[0] if row else 0


def store(db,cid):
    score=collect(db,cid)
    return packet(614,['number',('array','friend_recommend_item')],[score,[dict(type=k,score=cost,amount=1) for k,cost in OFFERS.items()]])


def party(game,db,sponsor=None,recruit=None):
    from native946_dating import blocked
    from native946_role_systems import grade
    team=game.party_service.team(game.progression.cid,db)
    if not team or len(team['members'])!=2 or any(m['away'] for m in team['members']):
        raise ValueError('请推荐人带一位新玩家组成两人队伍。')
    lead=team['leader_id'];other=next(m['character_id'] for m in team['members'] if m['character_id']!=lead)
    a=game.party_service.online(lead);b=game.party_service.online(other)
    if (sponsor,recruit) not in ((None,None),(lead,other)) or not a or not b:raise ValueError('确认期间队伍已改变。')
    nearby(a);nearby(b)
    if a.progression.owner==b.progression.owner or grade(db,lead)<90 or grade(db,other)>19 or blocked(db,lead,other):
        raise ValueError('本服要求推荐人至少90级，与19级以内的新玩家使用不同账号。')
    if db.execute('SELECT 1 FROM native_referral_links WHERE recruit_owner=?',(b.progression.owner,)).fetchone():
        raise ValueError('该账号已登记过推荐关系。')
    month=datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m')
    if db.execute('SELECT count(*) FROM native_referral_links WHERE sponsor_owner=? AND joined_month=?',(a.progression.owner,month)).fetchone()[0]>=MONTHLY_LIMIT:
        raise ValueError('推荐账号本月已登记四人。')
    return a,b,month


def menu(game):
    from native946_npc_services import NpcServices
    nearby(game)
    return NpcServices(game)._menu(NPC[1],'本服好友推荐。推荐人90级起，每账号每月可登记四位19级以内的新玩家。新玩家每账号限登记一次。达到10、30、50、80、一转100及二转120级，推荐人分别得2、4、6、8、15、25分。',
          [(s,dict(kind='refer_friend',op=op)) for s,op in [('推荐等级相近的在线好友','list'),('双方确认登记推荐关系','bind'),('推荐积分兑换奖励','store')]])


def shared(game,other,frames):
    def emit():
        peer=game.party_service.online(other)
        if peer:game.party_service.enqueue(peer,*frames)
        return frames
    return game.defer_packets(emit)


def action(game,op):
    from native946_story_comments import table_wire
    from native946_mentorship import basic
    if op=='entry':return menu(game)
    nearby(game);p=game.progression
    with p.transaction(write=op!='list') as db:
        if op=='list':return candidates(game,db,1)
        if op=='store':
            game._referral_offer=int(time())+120
            return store(db,p.cid)
        if op!='bind':raise ValueError('推荐选项无效。')
        a,b,month=party(game,db)
        sponsor=a.progression.cid;recruit=b.progression.cid
        if p.cid!=sponsor:raise ValueError('请由推荐人带队发起。')
        now=int(time())
        db.execute('DELETE FROM native_referral_confirmations WHERE expires<=?',(now,))
        row=db.execute('SELECT id,expires,votes FROM native_referral_confirmations WHERE sponsor=? AND recruit=?',(sponsor,recruit)).fetchone()
        if row:sid,expires,votes=row
        else:
            votes=0
            expires=now+TIMEOUT
            sid=db.execute('INSERT INTO native_referral_confirmations(sponsor,recruit,expires) VALUES(?,?,?)',(sponsor,recruit,expires)).lastrowid
        members={}
        for cid in (sponsor,recruit):
            data=basic(db,cid)
            members[cid]=dict(Name=data['name'],QIcon=data['icon'],Jing=data['jing'])
        frame=packet(3783,['string','string','number','number','number'],['同意在本服登记为推荐人与新玩家？',table_wire(members),sid,expires-now,0])
        frames=[frame]
        for bit,cid in ((1,sponsor),(2,recruit)):
            if votes&bit:frames.append(packet(3784,['number']*3,[sid,1,cid]))
        return shared(game,recruit,tuple(frames))


def receive(game,mid,reader):
    p=game.progression
    if mid==1405:
        kind=reader.integer();reader.finish()
        with p.transaction(write=False) as db:return candidates(game,db,kind)
    if mid==615:
        kind,count=reader.integer(),reader.integer();reader.finish()
        nearby(game)
        cost=OFFERS.get(kind)
        if not cost or not 1<=count<=99 or getattr(game,'_referral_offer',0)<int(time()):
            raise ValueError('请在当前兑换面板选择商品和数量。')
        from native946_inventory_features import give
        with p.transaction() as db:
            if collect(db,p.cid)<cost*count:raise ValueError('推荐积分不足。')
            give(db,p,kind,count,bound=True)
            db.execute('UPDATE native_referral_scores SET points=points-? WHERE cid=?',(cost*count,p.cid))
            remaining=collect(db,p.cid)
            game._referral_offer=0
        return game.defer_packets(lambda:(*p.item_packets(),packet(1183,['string'],['dlg_gs_exchange_score']),text_notice(f'兑换成功，剩余{remaining}积分。请重新打开兑换窗口办理下一笔。')))
    answer=reader.take(1)[0];sid=reader.integer();reader.finish()
    if answer not in (0,1):raise ValueError('确认选项无效。')
    with p.transaction() as db:
        row=db.execute('SELECT * FROM native_referral_confirmations WHERE id=? AND expires>? AND (sponsor=? OR recruit=?)',(sid,int(time()),p.cid,p.cid)).fetchone()
        if not row:raise ValueError('这份双人确认已结束。')
        sponsor,recruit=row['sponsor'],row['recruit']
        a,b,month=party(game,db,sponsor,recruit)
        result=packet(3784,['number']*3,[sid,answer,p.cid])
        other=recruit if p.cid==sponsor else sponsor
        if answer==0:
            db.execute('DELETE FROM native_referral_confirmations WHERE id=?',(sid,))
            return shared(game,other,(result,packet(3784,['number']*3,[sid,0,-1]),text_notice('推荐登记已取消。')))
        mask=row['votes']|(1 if p.cid==sponsor else 2)
        if mask!=3:
            db.execute('UPDATE native_referral_confirmations SET votes=? WHERE id=?',(mask,sid))
            return shared(game,other,(result,))
        db.execute('INSERT INTO native_referral_links(recruit_owner,recruit,sponsor,sponsor_owner,joined_month) VALUES(?,?,?,?,?)',(b.progression.owner,recruit,sponsor,a.progression.owner,month))
        db.execute('DELETE FROM native_referral_confirmations WHERE sponsor=? OR recruit=?',(sponsor,recruit))
        return shared(game,other,(result,text_notice('双方已登记本服推荐关系。')))
