"""Dragon Spring material gathering, with character-owned jobs and per-tool wear."""
from collections import Counter
from pathlib import Path
from secrets import token_hex
from time import time
import json

from native946_codec import packet, text_notice
from native946_role_systems import state, save

RULE=json.loads(Path(__file__).with_name('native946_gathering_data.json').read_text('utf8'))
ITEMS=RULE['items']
TOOLS={6129:1,6130:2,6131:2,6132:3,6133:3}
SKILLS={1:'挖掘',2:'采伐',3:'耕猎'}
MASTER=(2006,2509)
PERIOD=RULE['local_interval']
CLOSE=packet(213,['number'],[0])


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_gather_jobs(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        serial TEXT NOT NULL, iid INTEGER NOT NULL, tool INTEGER NOT NULL, scene INTEGER NOT NULL,
        x INTEGER NOT NULL, y INTEGER NOT NULL, mode TEXT NOT NULL, stamp INTEGER NOT NULL,
        hours INTEGER NOT NULL DEFAULT 0, cycles INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_gather_wear(
        iid INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE, used INTEGER NOT NULL CHECK(used>=0))''')


def levels(profile,skill):
    score=profile.get(str(skill),0)
    limit=9 if profile['major']==skill else 3
    for rank,needed in enumerate(RULE['thresholds'][:limit-1],1):
        if score<needed:return rank,score,needed
        score-=needed
    return limit,0,0


def report(db,cid):
    profile=state(db,cid,'dragon_spring')
    rows=[]
    if profile:
        for skill in SKILLS:
            rank,practice,needed=levels(profile,skill)
            rows.append(dict(Id=skill,Skill=rank,Practice=practice,MaxPractice=needed,Major=int(profile['major']==skill)))
    return packet(230,[('array','zuofang_longquan'),('array','zuofang_business'),('array','zuofang_official')],[rows,[],[]])


def teach(game,nid,action):
    from native946_npc_services import NpcServices
    npc=NpcServices(game).validate(nid)
    if (npc['scene_id'],nid)!=MASTER or game.battle:
        raise ValueError('请到阳关与西门显交谈。')
    if action.get('major') is None:
        return NpcServices(game)._menu(nid,'龙泉坊教授挖掘、采伐和耕猎。选一门主修可到九段，其余可到三段。李拳出售五种工具。每采成一份，消耗1精力和1耐久，增加100熟练。',[
            ('主修'+name,dict(kind='gather_school',major=skill)) for skill,name in SKILLS.items()])
    major=action['major']
    if major not in SKILLS:raise ValueError('请选择龙泉坊手艺。')
    with game.progression.transaction() as db:
        profile=state(db,game.progression.cid,'dragon_spring')
        if profile and profile['major']!=major:raise ValueError('已经选定主修手艺。')
        save(db,game.progression.cid,'dragon_spring',profile or dict(major=major))
        return packet(1183,['string'],['dlg_npc_chat']),report(db,game.progression.cid),text_notice('已入龙泉坊，主修'+SKILLS[major]+'。')


def tool_row(db,cid,kind,iid):
    from native946_inventory_features import owned
    from native946_mall_bags import pages
    if iid is None:
        slots=pages(db,cid)
        for row in db.execute('SELECT id,page FROM inventory WHERE character_id=? AND type=? ORDER BY page,slot',(cid,kind)):
            if row['page'] not in slots:continue
            try:return owned(db,cid,row['id'])
            except ValueError:continue
        raise ValueError('先到长安铁匠铺找李拳购买工具，并放入随身背包。')
    row=owned(db,cid,iid)
    if row['type']!=kind:raise ValueError('使用的采集工具发生变化。')
    return row


def targets(tool,scene,rank):
    return [int(k) for k,v in ITEMS.items() if v['tool']==tool and v['scene']==scene and v['rank']<=rank]


def remaining(db,iid):
    used=db.execute('SELECT used FROM native_gather_wear WHERE iid=?',(iid,)).fetchone()
    return RULE['local_tool_uses']-(used[0] if used else 0)


def start(game,tool,iid=None):
    if game.battle:raise ValueError('战斗中不能采集。')
    if tool in (47450,47453):
        from native946_fishing import Fishing
        return Fishing(game).panel()
    if tool in (45179,47058,47060,47061):
        from native946_garden import shortcut
        from native946_mount_spaces import space_kind
        if space_kind(game.character['map_id'])!='home':
            return packet(227,['string','string'],['庭院种植与养殖','请在本人的人间庭院使用。可在襄阳陆铭购买种子、幼仔和肥料。'])
        return shortcut(game,tool)
    if tool not in TOOLS:raise ValueError('请选择龙泉坊列出的采集工具。')
    p=game.progression
    c=game.character
    now=int(time())
    with p.transaction() as db:
        profile=state(db,p.cid,'dragon_spring')
        if not profile:raise ValueError('先到阳关找西门显加入龙泉坊。')
        item=tool_row(db,p.cid,tool,iid)
        rank=levels(profile,TOOLS[tool])[0]
        products=targets(tool,c['map_id'],rank)
        if not products:
            zones=dict.fromkeys(v['source'] for v in ITEMS.values() if v['tool']==tool and v['rank']<=rank)
            raise ValueError('当前段位和工具可前往'+'、'.join(zones)+'采集。')
        old=db.execute('SELECT * FROM native_gather_jobs WHERE cid=?',(p.cid,)).fetchone()
        if old:
            if old['mode']!='online' or (old['iid'],old['scene'],old['x'],old['y'])!=(item['id'],c['map_id'],c['x'],c['y']):
                raise ValueError('请先取消已有采集安排。')
            now=old['stamp']
        else:
            db.execute("INSERT INTO native_gather_jobs(cid,serial,iid,tool,scene,x,y,mode,stamp) VALUES(?,?,?,?,?,?,?,'online',?)",
                       (p.cid,token_hex(12),item['id'],tool,c['map_id'],c['x'],c['y'],now))
        game._gather_position=(c['map_id'],c['x'],c['y'])
        game._gather_next=now+PERIOD
    meta=ITEMS[str(products[0])]
    return packet(212,['string','number','number','number','string','number'],
                  [meta['source'],c['x'],c['y'],PERIOD*20//40,'、'.join(ITEMS[str(k)]['name'] for k in products),rank])


def harvest(db,game,job,now,*,offline=False):
    from native946_inventory_features import consume
    from native946_realm_membership import account,balance,store
    from native946_role_battle import current_vim
    from native946_temp_inventory import award
    p=game.progression
    limit=max(0,now-job['stamp'])//PERIOD
    if offline:limit=min(limit,job['hours']*3600//PERIOD)
    if not limit:return 0,False
    try:tool_row(db,p.cid,job['tool'],job['iid'])
    except ValueError:return 0,True
    left=remaining(db,job['iid'])
    profile=state(db,p.cid,'dragon_spring')
    if not profile:return 0,True
    skill=TOOLS[job['tool']]
    energy=state(db,p.cid,'tianji')
    vim=current_vim(energy,now)
    amount=min(limit,left,vim//RULE['local_vim_per_harvest'])
    if offline:
        member=account(db,p.owner)
        points=balance(db,member)
        amount=min(amount,points*3600//(PERIOD*RULE['offline_points_per_hour']))
    if not amount:return 0,True
    drops=Counter()
    for step in range(amount):
        rank=levels(profile,skill)[0]
        products=targets(job['tool'],job['scene'],rank)
        if not products:raise ValueError('采集地点与原料不匹配。')
        kind=products[(job['cycles']+step)%len(products)]
        drops[kind]+=1
        if rank<(9 if profile['major']==skill else 3):
            profile[str(skill)]=profile.get(str(skill),0)+RULE['local_practice']
    if offline:
        fee=(amount*PERIOD*RULE['offline_points_per_hour']+3599)//3600
        member['spent']+=fee
        store(db,member)
    if amount==left:
        consume(db,p.cid,job['iid'])
    else:
        db.execute('INSERT INTO native_gather_wear VALUES(?,?) ON CONFLICT(iid) DO UPDATE SET used=used+excluded.used',(job['iid'],amount))
    energy.update(vim=vim-amount*RULE['local_vim_per_harvest'],vim_at=now)
    save(db,p.cid,'tianji',energy)
    save(db,p.cid,'dragon_spring',profile)
    award(db,p,'gather:'+job['serial']+':'+str(job['cycles']),drops,offline=offline)
    db.execute('UPDATE native_gather_jobs SET stamp=stamp+?,cycles=cycles+? WHERE cid=?',(amount*PERIOD,amount,p.cid))
    return amount,amount==left or amount<limit or energy['vim']==0


def cancel(game):
    with game.progression.transaction() as db:
        db.execute('DELETE FROM native_gather_jobs WHERE cid=?',(game.progression.cid,))
    game._gather_next=0
    return CLOSE


def tick(game):
    next_at=getattr(game,'_gather_next',0)
    if not next_at:return ()
    now=int(time())
    c=game.character
    moved=getattr(game,'_gather_position',None)!=(c['map_id'],c['x'],c['y'])
    if now<next_at and not game.battle and not moved:return ()
    from native946_storage import StorageBusy
    p=game.progression
    try:
        with p.transaction() as db:
            job=db.execute("SELECT * FROM native_gather_jobs WHERE cid=?",(p.cid,)).fetchone()
            if not job:
                game._gather_next=0
                return ()
            c=game.character
            if game.battle or moved or job['mode']!='online' or (job['scene'],job['x'],job['y'])!=(c['map_id'],c['x'],c['y']):
                return (cancel(game),)
            amount,done=harvest(db,game,job,now)
            if done:cancel(game)
            else:game._gather_next=job['stamp']+(amount+1)*PERIOD
    except StorageBusy:return ()
    notice=CLOSE if done else packet(213,['number'],[1])
    return (*p.attribute_packets(),*p.item_packets(),notice) if amount else (notice,) if done else ()


def offline_panel(game,mid,r):
    from native946_realm_membership import account,balance
    from native946_role_battle import current_vim
    hours=r.integer() if mid==286 else None
    r.finish()
    p=game.progression
    with p.transaction(write=mid==286) as db:
        job=db.execute('SELECT * FROM native_gather_jobs WHERE cid=?',(p.cid,)).fetchone()
        c=game.character
        if game.battle or not job or job['mode']!='online' or (job['scene'],job['x'],job['y'])!=(c['map_id'],c['x'],c['y']):
            raise ValueError('请先在产地使用采集工具。')
        tool_row(db,p.cid,job['tool'],job['iid'])
        points=balance(db,account(db,p.owner))
        vim=current_vim(state(db,p.cid,'tianji'))
        maximum=min(points//RULE['offline_points_per_hour'],vim*PERIOD//(3600*RULE['local_vim_per_harvest']),
                    remaining(db,job['iid'])*PERIOD//3600)
        if mid==285:
            return packet(228,['number']*4,[points,points,vim,maximum])
        if not 1<=hours<=maximum:
            raise ValueError('离线时长超过游戏点、精力或工具耐久可支持的范围。')
        db.execute("UPDATE native_gather_jobs SET mode='armed',hours=?,stamp=? WHERE cid=?",(hours,int(time()),p.cid))
    game._gather_next=int(time())+300
    return CLOSE,text_notice('离线采集已预约。请在原地五分钟内正常退出角色，回来时按完整采集次数结算。每小时6本服游戏点，提前回来按实际用量向上取整。')


def departing(path,cid):
    from native946_storage import transaction
    with transaction(path) as db:
        if not db.execute('SELECT 1 FROM native_gather_jobs WHERE cid=?',(cid,)).fetchone():return
    with transaction(path,write=True) as db:
        now=int(time())
        db.execute("""DELETE FROM native_gather_jobs WHERE cid=? AND (mode='online' OR
            (mode='armed' AND (stamp+300<=? OR NOT EXISTS (SELECT 1 FROM characters c WHERE c.id=cid
              AND c.map_id=native_gather_jobs.scene AND c.x=native_gather_jobs.x AND c.y=native_gather_jobs.y))))""",(cid,now))
        db.execute("UPDATE native_gather_jobs SET mode='offline',stamp=? WHERE cid=? AND mode='armed'",(now,cid))


def login(game):
    p=game.progression
    with p.transaction(write=False) as db:
        if not db.execute('SELECT 1 FROM native_gather_jobs WHERE cid=?',(p.cid,)).fetchone():return ()
    with p.transaction() as db:
        job=db.execute('SELECT * FROM native_gather_jobs WHERE cid=?',(p.cid,)).fetchone()
        amount=harvest(db,game,job,int(time()),offline=True)[0] if job and job['mode']=='offline' else 0
        db.execute('DELETE FROM native_gather_jobs WHERE cid=?',(p.cid,))
    return (text_notice(f'离线采集已结束，共收获{amount}份原料。'),) if amount else ()
