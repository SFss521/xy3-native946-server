"""Player mentorship at 皇城国子监 and the 946 mentorship panels."""
import json
from time import time
from native946_codec import packet,text_notice
from native946_role_systems import grade,save,state

NPC=(2002,3405)
CAP=3
PAGE=5
SYSTEM='mentor_tuition'
# The old native mentorship UI resolves these IDs in INFO_ACHIEVE.
# Local pages use a category number followed by a two-digit slot.
CATEGORIES=['初入江湖','一转成长','二转成长','七十二变入门','七十二变进阶']
GROUPS=([1110101,1110301,1110302,1110303],list(range(1110304,1110309)),list(range(1110309,1110314)),
        list(range(2449801,2449806)),list(range(2449806,2449810)))
BOOK={aid:str(group*100+slot) for group,ids in enumerate(GROUPS,1) for slot,aid in enumerate(ids,1)}

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_mentor_registry(
        teacher INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,intro TEXT NOT NULL,
        active INTEGER NOT NULL,stamp INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_mentor_applications(
        student INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        teacher INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,stamp INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_mentorships(
        student INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        teacher INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        joined INTEGER NOT NULL,graduated INTEGER NOT NULL DEFAULT 0,paid INTEGER NOT NULL DEFAULT 0,
        baseline TEXT NOT NULL,awarded TEXT NOT NULL DEFAULT '[]',milestones TEXT NOT NULL DEFAULT '[]',
        updated INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_mentor_rewards(student INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        aid INTEGER NOT NULL,PRIMARY KEY(student,aid))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_mentorships_teacher ON native_mentorships(teacher,graduated)')
    db.execute('CREATE INDEX IF NOT EXISTS native_mentor_applications_teacher ON native_mentor_applications(teacher,stamp)')

def qualified(db,cid):
    row=db.execute('SELECT level,rebirth,ascension,sanctification FROM characters c JOIN cultivation_state s ON s.character_id=c.id WHERE c.id=?',(cid,)).fetchone()
    if not row:raise ValueError('角色不存在。')
    lv,rb,asc,holy=row
    teacher=bool(holy or asc>1 or asc==1 and lv>=120)
    student=not holy and not asc and (rb<2 or rb==2 and lv<140)
    return teacher,student

def basic(db,cid):
    from native946_role_growth import jing
    from native946_mall_portraits import current
    c=db.execute('SELECT name,role_id FROM characters WHERE id=?',(cid,)).fetchone()
    return dict(id=cid,name=c['name'],icon=current(db,cid,c['role_id']) or c['role_id'],
                flyreigrade=grade(db,cid),jing=jing(db,cid)['level'])

def stamps(db,cid):
    from native946_achievements import progress_profile
    view,claimed,ready=progress_profile(db,cid)
    return view['achieve_value'],sorted(BOOK.keys() & (claimed|ready))

def credit(db,cid,amount):
    wallet=state(db,cid,SYSTEM,dict(points=0,lifetime=0))
    wallet['points']+=amount;wallet['lifetime']+=amount;save(db,cid,SYSTEM,wallet)
    return wallet['points']

def share_win(db,battle,cid):
    if len(battle.games)<2 or battle.sparring:return
    matched=db.execute('SELECT student FROM native_mentorships WHERE teacher=? AND graduated=0',(cid,))
    if any(s[0] in battle.games for s in matched):credit(db,cid,1)

def refresh(db,cid):
    now=int(time())
    pairs=db.execute('SELECT * FROM native_mentorships WHERE graduated=0 AND (student=? OR teacher=?)',(cid,cid)).fetchall()
    for row in pairs:
        student=row['student'];prior=json.loads(row['milestones'])
        _,earned=stamps(db,student);earned=sorted(set(prior)|set(earned))
        graduate=not qualified(db,student)[1]
        if prior!=earned or graduate:
            db.execute('UPDATE native_mentorships SET milestones=?,graduated=?,updated=? WHERE student=?',
                       (json.dumps(earned),now if graduate else 0,max(now,row['updated']+1),student))

def enrolled(db,student):
    return db.execute('SELECT * FROM native_mentorships WHERE student=?',(student,)).fetchone()

def list_students(db,teacher):
    return db.execute('SELECT * FROM native_mentorships WHERE teacher=? ORDER BY graduated,joined,student',(teacher,)).fetchall()

def awards(pair):
    achieved=set(json.loads(pair['milestones']))
    booked=set(json.loads(pair['baseline']))|set(json.loads(pair['awarded']))
    return [dict(id=aid,status=2 if aid in booked else 1 if aid in achieved else 0,pos=pos) for aid,pos in BOOK.items()]

def disciple(db,pair):
    sid=pair['student'];data=basic(db,sid)
    cells=awards(pair)
    done=[c['id'] for c in cells if c['status']]
    from native946_achievements import progress_profile
    acm=progress_profile(db,sid)[0]['achieve_value']
    from native946_inventory import active_page
    gear=db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND page=?',(sid,active_page(db,sid))).fetchone()[0]
    data.update(init_time=pair['joined'],last_acm_time=pair['updated'],acm_point=acm,char_eval=data['flyreigrade'],equip_eval=gear,
                complete_ratio=100*len(done)//len(BOOK),last_acm_id=done[-1] if done else 0)
    return data,cells

def teacher_merits(graduates,excellent,wallet):
    rows=[(1150101,True)]
    title=''
    for aid,count,goal,name in (
        (1150201,graduates,1,'国子监先生'),(1150202,graduates,10,'国子监助教'),
        (1150203,graduates,20,'国子监教授'),(1150204,graduates,50,'国子监博士'),
        (1150301,excellent,3,'国子监学官'),(1150302,excellent,10,'国子监学政'),(1150303,excellent,30,'国子监司业')):
        rows.append((aid,count>=goal))
        if count>=goal:title=name
    rows.extend((1150401+i,wallet.get('lifetime',0)>=value) for i,value in enumerate((10000,100000,1000000)))
    return title,[dict(id=aid,pos=str(100*(1+i//5)+(i%5+1)),status=2 if done else 0) for i,(aid,done) in enumerate(rows)]

def overview(db,cid):
    pair=enrolled(db,cid)
    if pair and not pair['graduated']:
        row,cells=disciple(db,pair)
        master=basic(db,pair['teacher'])
        return packet(1770,['number','string',('array','shitu_achievement_info'),'shitu_disciple_detail',('array','shitu_achievement_info'),('array','string'),'byte'],
                      [master['id'],master['name'],cells[:6],row,cells,CATEGORIES,1])
    pairs=list_students(db,cid)
    registered=db.execute('SELECT active FROM native_mentor_registry WHERE teacher=?',(cid,)).fetchone()
    is_teacher=qualified(db,cid)[0]
    if not pairs:
        return (packet(1777,['byte','byte'],[1 if is_teacher else 2,1]),
                packet(1774,['byte'],[int(bool(registered and registered[0]))])) if is_teacher else packet(1777,['byte','byte'],[2,1])
    live=[disciple(db,p)[0] for p in pairs if not p['graduated']]
    graduated=sum(bool(p['graduated']) for p in pairs)
    excellent=sum(len(json.loads(p['awarded']))>=5 for p in pairs if p['graduated'])
    wallet=state(db,cid,SYSTEM)
    title,merits=teacher_merits(graduated,excellent,wallet)
    return (packet(1773,['string',*['number']*4,('array','shitu_achievement_info'),('array','shitu_disciple_info'),'byte'],
                   [title,wallet.get('points',0),len(live),graduated,excellent,merits,live,1]),
            packet(1774,['byte'],[int(bool(registered and registered[0]))]))

def pages(number,rows,limit):
    total=max(1,(len(rows)+limit-1)//limit)
    if not 1<=number<=total:raise ValueError('页码超出范围。')
    return total,rows[(number-1)*limit:number*limit]

def registry(db,game,number,*,recommended):
    cid=game.progression.cid
    records=db.execute('''SELECT r.*,count(CASE WHEN m.graduated=0 THEN 1 END) AS active_students,
                count(CASE WHEN m.graduated>0 THEN 1 END) AS graduates
                FROM native_mentor_registry r JOIN characters c ON c.id=r.teacher LEFT JOIN native_mentorships m ON m.teacher=r.teacher
                WHERE r.active=1 AND c.owner<>? GROUP BY r.teacher HAVING active_students<? ORDER BY active_students,r.stamp DESC,r.teacher''',
                (game.progression.owner,CAP))
    candidates=[r for r in records if qualified(db,r['teacher'])[0]]
    if recommended:total,rows=1,candidates[:4]
    else:total,rows=pages(number,candidates,8)
    items=[dict(basic(db,r['teacher']),info=r['intro'],graduate_num=r['graduates'],
                last_game_time=int(time()) if game.party_service.online(r['teacher']) else r['stamp']) for r in rows]
    if recommended:return packet(1775,[('array','shitu_master_info')],[items])
    return packet(1776,['number','number',('array','shitu_master_info')],[number,total,items])

def can_bind(db,student,teacher):
    if not qualified(db,teacher)[0] or not qualified(db,student)[1]:raise ValueError('师父需达到一飞120级，弟子需低于二转140级。')
    owners=db.execute('SELECT DISTINCT owner FROM characters WHERE id IN (?,?)',(student,teacher)).fetchall()
    if len(owners)!=2:raise ValueError('师徒须为两个不同账号的角色。')
    if enrolled(db,student):raise ValueError('该角色已有师承。')
    if len([p for p in list_students(db,teacher) if not p['graduated']])>=CAP:raise ValueError('该师父已有三名在修弟子。')

def apply(db,student,teacher,*,listed):
    can_bind(db,student,teacher)
    if listed and not db.execute('SELECT 1 FROM native_mentor_registry WHERE teacher=? AND active=1',(teacher,)).fetchone():
        raise ValueError('这位玩家当前没有登记收徒。')
    stamp=int(time())
    db.execute('INSERT INTO native_mentor_applications VALUES(?,?,?) ON CONFLICT(student) DO UPDATE SET teacher=excluded.teacher,stamp=excluded.stamp',
               (student,teacher,stamp))
    return text_notice('拜师申请已登记。对方可在皇城国子监祭酒处确认收徒。')

def at_registrar(game,nid,action):
    from native946_npc_services import NpcServices
    svc=NpcServices(game)
    if (svc.validate(nid)['scene_id'],nid)!=NPC:raise ValueError('请前往皇城国子监祭酒处。')
    cid=game.progression.cid;op=action.get('op')
    with game.progression.transaction() as db:
        refresh(db,cid)
        if op=='overview':return overview(db,cid)
        if op=='apply':
            leader=game.party_service.online(action['teacher'])
            team=game.party_service.team(cid,db)
            if not leader or not team or team['leader_id']!=action['teacher'] or game not in game.party_service.participants(leader):
                raise ValueError('请与师父组队前来。')
            return apply(db,cid,action['teacher'],listed=False)
        if op in ('accept','decline'):
            student=action['student']
            row=db.execute('SELECT stamp FROM native_mentor_applications WHERE student=? AND teacher=?',(student,cid)).fetchone()
            if not row or row['stamp']!=action['stamp'] or row['stamp']<int(time())-7*86400:raise ValueError('申请已失效。')
            if op=='decline':
                db.execute('DELETE FROM native_mentor_applications WHERE teacher=? AND student=?',(cid,student))
                return text_notice('已谢绝这次拜师申请。')
            can_bind(db,student,cid)
            now=int(time());_,earned=stamps(db,student)
            past={r[0] for r in db.execute('SELECT aid FROM native_mentor_rewards WHERE student=?',(student,))}
            before=json.dumps(sorted(set(earned)|past))
            db.execute('INSERT INTO native_mentorships(student,teacher,joined,baseline,milestones,updated) VALUES(?,?,?,?,?,?)',
                       (student,cid,now,before,before,now))
            db.execute('DELETE FROM native_mentor_applications WHERE student=?',(student,))
            return text_notice('已在国子监登记师徒关系。')
        if op=='redeem':
            wallet=state(db,cid,SYSTEM)
            if wallet.get('points',0)<10:raise ValueError('至少需要10师德。')
            if wallet['points']!=action.get('balance'):raise ValueError('师德余额已变，请重新查看。')
            wallet['points']-=10;save(db,cid,SYSTEM,wallet)
            db.execute('UPDATE characters SET experience=experience+1000 WHERE id=?',(cid,))
            return (*game.progression.attribute_packets(),text_notice('已用10师德兑换1000人物经验。'))
        choices=[('查看我的师徒名册',dict(kind='mentorship',op='overview'))]
        if qualified(db,cid)[0]:
            choices.append(('用10师德兑换1000人物经验',dict(kind='mentorship',op='redeem',balance=state(db,cid,SYSTEM).get('points',0))))
            pending=db.execute('''SELECT a.student,a.stamp,c.name FROM native_mentor_applications a JOIN characters c ON c.id=a.student
                WHERE a.teacher=? AND stamp>=? ORDER BY stamp,student LIMIT 8''',(cid,int(time())-7*86400))
            for r in pending:
                for label,decision in [('接纳弟子 ','accept'),('谢绝申请 ','decline')]:
                    choices.append((label+r['name'],dict(kind='mentorship',op=decision,student=r['student'],stamp=r['stamp'])))
        else:
            team=game.party_service.team(cid,db)
            if team and team['leader_id']!=cid and qualified(db,team['leader_id'])[0]:
                choices.append(('向当前队长拜师',dict(kind='mentorship',op='apply',teacher=team['leader_id'])))
        return svc._menu(nid,'本服师徒名册。师父最多收三名在修弟子，弟子达到二转140级后出师。师徒同队练功取胜得1师德，培养殊勋按殊勋值计，出师再奖50师德。',choices)

def receive(game,mid,r):
    p=game.progression;student=master=aid=mode=page=0;intro=''
    if mid==1780:master=r.integer()
    elif mid==1781:student,master,mode=r.integer(),r.integer(),r.take(1)[0]
    elif mid in (1782,1783):student,aid=r.integer(),r.integer()
    elif mid==1784:student=r.integer()
    elif mid in (1785,1788):page=r.integer()
    elif mid==1786:mode,intro=r.take(1)[0],r.string().decode('gb18030')
    r.finish()
    if game.battle:raise ValueError('请在战斗结束后办理师徒事务。')
    cid=p.cid
    with p.transaction() as db:
        refresh(db,cid)
        if mid==1779:return overview(db,cid)
        if mid in (1787,1788):return registry(db,game,page,recommended=mid==1787)
        if mid==1786:
            if mode not in (0,1) or not qualified(db,cid)[0]:raise ValueError('一飞120级可登记收徒。')
            if len(intro.encode('gb18030'))>50 or any(ord(c)<32 or c=='#' for c in intro):raise ValueError('介绍最多25个汉字，请使用普通文本。')
            db.execute('INSERT INTO native_mentor_registry VALUES(?,?,?,?) ON CONFLICT(teacher) DO UPDATE SET intro=excluded.intro,active=excluded.active,stamp=excluded.stamp',(cid,intro,int(mode),int(time())))
            return packet(1774,['byte'],[mode])
        if mid==1780:return apply(db,cid,master,listed=True)
        if mid==1785:
            pairs=[x for x in reversed(list_students(db,cid)) if x['graduated']]
            total,rows=pages(page,pairs,PAGE)
            def graduate(x):
                return dict(basic(db,x['student']),eval=2 if len(json.loads(x['awarded']))>=5 else 1,award_shide=0 if x['paid'] else 50)
            return packet(1772,['number','number','number',('array','shitu_graduate_info')],[page,total,len(pairs),[graduate(x) for x in rows]])
        pair=enrolled(db,student)
        if mid==1781:
            if not pair or pair['teacher']!=master or pair['graduated'] or {1:master,2:student}.get(mode)!=cid:
                raise ValueError('只能解除自己的在修师徒关系。')
            db.execute('DELETE FROM native_mentorships WHERE student=?',(student,))
            panel=overview(db,cid)
            return (text_notice('师徒关系已解除。'),*(panel if isinstance(panel,tuple) else (panel,)))
        if not pair or pair['teacher']!=cid:raise ValueError('请先选择本人的弟子。')
        if mid==1783:
            data,cells=disciple(db,pair)
            return packet(1769,['number','shitu_disciple_detail',('array','shitu_achievement_info'),('array','string')],[student,data,cells,CATEGORIES])
        if mid==1784:
            if not pair['graduated'] or pair['paid']:raise ValueError('该弟子的出师奖励尚未解锁或已经领取。')
            db.execute('UPDATE native_mentorships SET paid=1 WHERE student=?',(student,))
            credit(db,cid,50)
            return packet(1771,['number','number'],[student,0]),text_notice('出师奖励50师德已到账。')
        if not any(c['id']==aid and c['status']==1 for c in awards(pair)):raise ValueError('该殊勋奖励尚未解锁或已经领取。')
        from native946_achievements import REWARDS
        if not db.execute('INSERT OR IGNORE INTO native_mentor_rewards VALUES(?,?)',(student,aid)).rowcount:
            raise ValueError('该弟子的这一项师德已经发放。')
        received=json.loads(pair['awarded']);received.append(aid)
        db.execute('UPDATE native_mentorships SET awarded=?,updated=max(updated+1,?) WHERE student=?',(json.dumps(received),int(time()),student))
        credit(db,cid,max(1,REWARDS[aid]['achieve_value']))
        return packet(1768,['number','number'],[student,aid]),text_notice('培育弟子的殊勋师德已到账。')
