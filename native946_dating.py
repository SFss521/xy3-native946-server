"""946 matchmaker registration, local flower gifts, and the five-entry native browser."""
from datetime import datetime,timedelta
from time import monotonic
from native946_codec import packet,text_notice
from native946_friends import Friends
from native946_lua_values import table
from native946_server_benefits import TZ
from native946_story_comments import table_wire
from native946_tasks import grade_number

NPC=(2081,1043)
PRICE=1
WEDDING_XP=100
TAGS=('Popularity','FlyReiGrade','Unmarried','Photo','House')
PAGE=5

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_dating_profiles(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        age INTEGER NOT NULL, province INTEGER NOT NULL,district TEXT NOT NULL,
        choices TEXT NOT NULL,words TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_dating_flowers(
        day TEXT NOT NULL, sender INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        target INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        amount INTEGER NOT NULL, free INTEGER NOT NULL, married INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(day,sender,target))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_dating_months(start TEXT PRIMARY KEY,settled INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_dating_wedding_xp(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        pending INTEGER NOT NULL DEFAULT 0)''')

def now():
    return datetime.now(TZ)

def day(stamp):
    return (stamp-timedelta(hours=6)).date().isoformat()

def month_start(stamp):
    business=stamp-timedelta(hours=6,minutes=30)
    return business.replace(day=1).date().isoformat()

def next_month(start):
    return (start.replace(day=28)+timedelta(days=4)).replace(day=1)

def settle(db,stamp):
    from native946_hero_titles import grant_temporary
    limit=month_start(stamp)
    for month, in db.execute('SELECT start FROM native_dating_months WHERE start<? AND settled=0 ORDER BY start',(limit,)).fetchall():
        start=datetime.fromisoformat(month).replace(tzinfo=TZ,hour=6,minute=30)
        end=next_month(start)
        bounds=(month,end.date().isoformat())
        expiry=int(next_month(end).timestamp())
        for title,who,sex in [('红娘人气公子','target',1),('红娘人气淑女','target',2),('红娘一掷千金','sender',0)]:
            query='SELECT f.'+who+' AS cid,sum(amount) AS n FROM native_dating_flowers f JOIN characters c ON c.id=f.'+who+' WHERE day>=? AND day<? AND (?=0 OR c.sex=?) GROUP BY f.'+who+' ORDER BY n DESC,cid LIMIT 1'
            winner=db.execute(query,(*bounds,sex,sex)).fetchone()
            if winner and expiry>stamp.timestamp():
                grant_temporary(db,winner['cid'],title,expiry,month[:7]+'本服红娘月榜称谓')
        db.execute('UPDATE native_dating_months SET settled=1 WHERE start=?',(month,))

def maintain(game,stamp=None):
    from native946_storage import StorageBusy
    stamp=stamp or now()
    if stamp.timestamp()<getattr(game,'_dating_check_after',0):return
    try:
        with game.progression.transaction(write=False) as db:
            due=db.execute('SELECT 1 FROM native_dating_months WHERE settled=0 AND start<? LIMIT 1',(month_start(stamp),)).fetchone()
        if due:
            with game.progression.transaction() as db:settle(db,stamp)
    except StorageBusy:return
    game._dating_check_after=(int(stamp.timestamp())//60+1)*60

def clean(raw,limit):
    value=raw.decode('gb18030').strip()
    if not value or len(value.encode('gb18030'))>limit or any(c=='#' or not c.isprintable() for c in value):
        raise ValueError('请填写有效的交友资料。')
    return value

def questionnaire(raw):
    answers=table(raw.decode('gb18030'),limit=4096,nodes=128)
    if set(answers)!={1,2,3,4}:raise ValueError('请完成四组交友问答。')
    result=[]
    for i,(length,maximum) in enumerate(((12,5),(16,5),(12,4),(12,5)),1):
        options=answers[i]
        if not isinstance(options,dict) or not 1<=len(options)<=maximum or set(options)!=set(range(1,len(options)+1)):
            raise ValueError('所选问答数量不符合原版表单。')
        keys=list(options.values())
        if any(type(k)!=int or not 1<=k<=length for k in keys) or len(set(keys))!=len(keys):
            raise ValueError('交友问答选项无效。')
        result.append(keys)
    return table_wire(result)

def blocked(db,a,b):
    return db.execute('SELECT 1 FROM native_contacts WHERE group_id=2 AND ((character_id=? AND target_id=?) OR (character_id=? AND target_id=?))',(a,b,b,a)).fetchone() is not None

def public_role(game,db,role):
    data=Friends(game).record(db,role)
    grade=grade_number(data['level'],data['rei'],data['fly'],data['feng'])
    return dict(id=role['id'],niceid=data['showid'],name=role['name'],race=role['race'],sex=role['sex'],
                fly_rei_grade=grade,jing=data['jing'],icon=data['icon'])

def form(game,db):
    cid=game.progression.cid
    role=public_role(game,db,db.execute('SELECT * FROM characters WHERE id=?',(cid,)).fetchone())
    profile=db.execute('SELECT * FROM native_dating_profiles WHERE cid=?',(cid,)).fetchone()
    values=[role[k] for k in ('name','id','niceid','race','sex','fly_rei_grade','jing')]
    values.extend([profile[k] for k in ('age','province','district','choices','words')] if profile else [0,0,'','{}',''])
    return packet(933,['string']+['number']*8+['string']*3,values)

def target(game,db,sex,cid):
    row=Friends(game).target(db,cid,search=True)
    if row['sex']!=sex or blocked(db,game.progression.cid,row['id']) or not db.execute('SELECT 1 FROM native_dating_profiles WHERE cid=?',(row['id'],)).fetchone():
        raise ValueError('该角色当前没有可查看的交友登记。')
    return row

def received(db,cid,start):
    return db.execute('SELECT coalesce(sum(amount),0) FROM native_dating_flowers WHERE target=? AND day>=?',(cid,start)).fetchone()[0]

def candidate(game,db,role,start):
    basic=public_role(game,db,role)
    prof=db.execute('SELECT * FROM native_dating_profiles WHERE cid=?',(role['id'],)).fetchone()
    return dict(**basic,real_age=prof['age'],province=prof['province'],district=prof['district'],character_tbl=prof['choices'],
                love_announce=prof['words'],popularity=received(db,role['id'],start),
                is_married=int(bool(db.execute('SELECT 1 FROM native_afei_marriage WHERE character_id=?',(role['id'],)).fetchone())))

def slice_page(rows,page):
    maximum=max(1,(len(rows)+PAGE-1)//PAGE)
    if not 1<=page<=maximum:raise ValueError('交友榜页码超出范围。')
    return rows[(page-1)*PAGE:page*PAGE],maximum

def browse(game,db,sex,tag,page,search=None):
    if sex not in (1,2) or (search is None and tag not in TAGS):raise ValueError('无效的交友筛选条件。')
    start=month_start(now())
    if search is not None:
        listing=[candidate(game,db,target(game,db,sex,search),start)]
    elif tag=='Photo':
        listing=[]
    else:
        roles=db.execute('SELECT c.* FROM characters c JOIN native_dating_profiles d ON d.cid=c.id WHERE c.sex=?',(sex,))
        listing=[candidate(game,db,r,start) for r in roles if not blocked(db,game.progression.cid,r['id'])]
        if tag=='Unmarried':listing=[r for r in listing if not r['is_married']]
        if tag=='House':
            from native946_community import owned
            listing=[r for r in listing if owned(db,r['id'])]
        key='fly_rei_grade' if tag=='FlyReiGrade' else 'popularity'
        listing.sort(key=lambda r:(-r[key],r['id']))
    page_rows,maximum=slice_page(listing,page)
    return packet(932,[('array','mf_rank_info'),'string','number','number','number'],[page_rows,tag,sex,page,maximum])

def rich(game,db,stamp,recipient=None):
    sql='SELECT sender,sum(amount) AS gifts FROM native_dating_flowers WHERE day>=?'
    args=[month_start(stamp)]
    if recipient is not None:
        sql+=' AND target=?';args.append(recipient)
    scores=db.execute(sql+' GROUP BY sender ORDER BY gifts DESC,sender',args)
    rows=[]
    for cid,count in scores:
        if blocked(db,game.progression.cid,cid):continue
        role=db.execute('SELECT * FROM characters WHERE id=?',(cid,)).fetchone()
        rows.append(dict(**public_role(game,db,role),count=count))
    return rows

def quota(game,db,stamp):
    cid=game.progression.cid
    stage=db.execute('SELECT sanctification FROM cultivation_state WHERE character_id=?',(cid,)).fetchone()
    if not stage or not stage[0]:return 0
    used=db.execute('SELECT coalesce(sum(free),0) FROM native_dating_flowers WHERE sender=? AND day=?',(cid,day(stamp))).fetchone()[0]
    return max(0,3-used)

def flowers_panel(game,db,role,stamp):
    cid=role['id']
    basic=public_role(game,db,role)
    senders=rich(game,db,stamp,cid)
    lines=[f"{s['name']}本月送来{s['count']}朵爱情花。" for s in senders[:5]]
    game._dating_offer=(cid,day(stamp),monotonic()+120)
    return packet(935,['string','number','number','number','number',('array','string'),('array','mf_richranking_info'),'number','number','number'],
                  [role['name'],cid,basic['niceid'],received(db,cid,month_start(stamp)),basic['icon'],lines,senders[:5],quota(game,db,stamp),PRICE,role['sex']])

def celebrate(db,recipients):
    for cid in recipients:
        gifts=db.execute('SELECT sender,sum(amount-married) FROM native_dating_flowers WHERE target=? AND amount>married GROUP BY sender',(cid,)).fetchall()
        for sender,count in gifts:
            db.execute('INSERT INTO native_dating_wedding_xp VALUES(?,?) ON CONFLICT(cid) DO UPDATE SET pending=pending+excluded.pending',(sender,count*WEDDING_XP))
        db.execute('UPDATE native_dating_flowers SET married=amount WHERE target=? AND married<amount',(cid,))

def npc(game,nid,op):
    from native946_npc_services import NpcServices
    if (NpcServices(game).validate(nid)['scene_id'],nid)!=NPC:raise ValueError('请在月老祠找红娘。')
    p=game.progression
    with p.transaction(write=op=='claim') as db:
        if op=='register':return form(game,db)
        if op in ('men','women'):return browse(game,db,1 if op=='men' else 2,'Popularity',1)
        if op=='rich':
            rows,maximum=slice_page(rich(game,db,now()),1)
            return packet(934,[('array','mf_richranking_info'),'number','number'],[rows,1,maximum])
        if op=='claim':
            pending=db.execute('SELECT pending FROM native_dating_wedding_xp WHERE cid=?',(p.cid,)).fetchone()
            current=db.execute('SELECT experience FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            grant=max(0,min(pending[0] if pending else 0,(1<<40)-1-current))
            if not grant:raise ValueError('当前没有可领取的送花喜庆经验。')
            db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(grant,p.cid))
            db.execute('UPDATE native_dating_wedding_xp SET pending=pending-? WHERE cid=?',(grant,p.cid))
            def updated():
                p._cached_snapshot=None
                return *p.attribute_packets(),text_notice(f'已领取喜庆经验{grant}。')
            return game.defer_packets(updated)
        raise ValueError('交友服务选择无效。')

def receive(game,mid,r):
    p=game.progression;stamp=now()
    with p.transaction(write=mid in (936,938)) as db:
        if mid==936:
            age,province=r.integer(),r.integer()
            district=clean(r.string(),20);choices=questionnaire(r.string());words=clean(r.string(),100);r.finish()
            if not 1<=age<=99 or not 1<=province<=34:raise ValueError('请核对年龄和地区。')
            db.execute('INSERT INTO native_dating_profiles VALUES(?,?,?,?,?,?) ON CONFLICT(cid) DO UPDATE SET age=excluded.age,province=excluded.province,district=excluded.district,choices=excluded.choices,words=excluded.words',
                       (p.cid,age,province,district,choices,words))
            return text_notice('红娘已登记你的交友资料。')
        if mid==940:
            page=r.integer();r.finish()
            rows,maximum=slice_page(rich(game,db,stamp),page)
            return packet(934,[('array','mf_richranking_info'),'number','number'],[rows,page,maximum])
        sex=r.integer()
        if mid==939:
            tag=r.string().decode('gb18030');page=r.integer();r.finish()
            panel=browse(game,db,sex,tag,page)
            if tag=='Photo':return panel,text_notice('本服真人照审核与下载尚未开放。')
            return panel
        key=r.integer()
        if mid==937:
            r.finish();return browse(game,db,sex,'Search',1,key)
        role=target(game,db,sex,key)
        if mid==941:
            r.finish();return flowers_panel(game,db,role,stamp)
        count=r.integer();r.finish()
        offer=getattr(game,'_dating_offer',None)
        if not offer or offer[:2]!=(role['id'],day(stamp)) or offer[2]<monotonic():raise ValueError('请先从红娘的交友名册打开送花窗口。')
        if role['id']==p.cid or not 1<=count<=99999:raise ValueError('请选择其他角色并填写有效送花数量。')
        if stamp.day==1 and stamp.hour==6 and stamp.minute<30:raise ValueError('本月正在结算送花排行，请在六点半后再来。')
        free=min(quota(game,db,stamp),count)
        if count>free:
            from native946_cosmetics import spend_currency
            spend_currency(db,p.owner,'yubo',(count-free)*PRICE,cid=p.cid)
        db.execute('INSERT INTO native_dating_flowers(day,sender,target,amount,free) VALUES(?,?,?,?,?) ON CONFLICT(day,sender,target) DO UPDATE SET amount=amount+excluded.amount,free=free+excluded.free',
                   (day(stamp),p.cid,role['id'],count,free))
        db.execute('INSERT OR IGNORE INTO native_dating_months(start) VALUES(?)',(month_start(stamp),))
        game._dating_offer=None
        from native946_cosmetics import Cosmetics
        return game.defer_packets(lambda:(*Cosmetics(game).currency_packets(),text_notice(f"已给{role['name']}送出{count}朵爱情花。")))
