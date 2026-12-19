"""Private human-realm courtyard cultivation and native produce exchange."""
import json
from pathlib import Path
from secrets import randbelow
from time import time

from native946_codec import packet,text_notice

DATA=json.loads(Path(__file__).with_name('native946_garden_data.json').read_text('utf8'))
RULE=DATA['local_rules']
SPECIES={int(seed):row for seed,row in DATA['species'].items()}
CROPS={row['crop']:row for row in SPECIES.values()}
ORCHARD=(2223,4671)
PROCESSOR=(2223,5094)
YARD=2225
ENTITY_BASE=12_000_000
KEEPERS={915001:(1,'花非花',55,46),915002:(2,'雾非雾',32,29)}
REQUESTS={1741,1743,1747,1748,1750,1752,1754,1756,1758,3446,3447}
WRITES={1741,1748,1752,1756,1758,3446,3447}
EVENTS={1:('浇水','除草','捉虫','松土'),2:('洗澡','除粪便','驱蚊','喂食')}

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_garden_species(
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        seed INTEGER NOT NULL, category INTEGER NOT NULL, place INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL,
        born INTEGER NOT NULL, mature INTEGER NOT NULL, care_at INTEGER NOT NULL, cares INTEGER NOT NULL DEFAULT 0,
        quality INTEGER NOT NULL DEFAULT 100, fertilizer INTEGER NOT NULL DEFAULT 0, friend_bonus INTEGER NOT NULL DEFAULT 0,
        UNIQUE(owner,category,place))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_garden_store(
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        category INTEGER NOT NULL,crop INTEGER NOT NULL,quality INTEGER NOT NULL, premium INTEGER NOT NULL)""")
    db.execute('CREATE INDEX IF NOT EXISTS garden_store_owner ON native_garden_store(owner,category)')
    db.execute("""CREATE TABLE IF NOT EXISTS native_garden_quality(
        item INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,quality INTEGER NOT NULL,premium INTEGER NOT NULL)""")

def friends(db,cid,owner):
    if cid==owner:return True
    return db.execute("""SELECT count(*) FROM native_contacts WHERE group_id BETWEEN 1 AND 31 AND group_id<>2
        AND ((character_id=? AND target_id=?) OR (character_id=? AND target_id=?))""",(cid,owner,owner,cid)).fetchone()[0]==2

def public_event(r,stamp):
    ev=event(r,stamp)
    return ev if ev!=5 or stamp>=r['mature']+RULE['golden_seconds'] else 0

def can_visit(db,cid,owner,stamp):
    if friends(db,cid,owner):return True
    from native946_dating import blocked
    return not blocked(db,cid,owner) and any(public_event(r,stamp) for r in active(db,owner,stamp))

def property_owner(db,sid):
    from native946_mount_spaces import space_kind
    if space_kind(sid)!='home':return None
    row=db.execute("""SELECT m.owner FROM native_mount_spaces m JOIN native_housing_lots h ON h.owner=m.owner
        WHERE m.scene=? AND m.kind='home' AND h.occupied=1""",(sid,)).fetchone()
    return row[0] if row else None

def yard_owner(db,g,*,mine=False):
    cid=g.progression.cid
    owner=property_owner(db,g.character['map_id'])
    if g.battle or not owner or (owner!=cid and (mine or not can_visit(db,cid,owner,int(time())))):
        raise ValueError('请进入本人的庭院、好友庭院或有可帮忙事件的社区庭院。')
    return owner

def profile(db,cid):
    from native946_role_systems import state
    return state(db,cid,'human_garden')

def experience(s,category):
    return s.get('plant_xp' if category==1 else 'animal_xp',0)

def grade(s,category):
    return min(8,1+experience(s,category)//RULE['skill_xp_level'])

def capacity(s,category):
    return 2*(min(grade(s,category),s.get('tilled',1)) if category==1 else grade(s,category))

def active(db,owner,stamp):
    return db.execute('SELECT * FROM native_garden_species WHERE owner=? AND mature+?>? ORDER BY id',
                      (owner,RULE['effective_seconds'],stamp)).fetchall()

def clear_home(db,owner):
    from native946_role_systems import save
    db.execute('DELETE FROM native_garden_species WHERE owner=?',(owner,))
    p=profile(db,owner)
    if p.pop('tilled',None) is not None:save(db,owner,'human_garden',p)

def stage(r,stamp):
    if stamp>=r['mature']:return 3
    return 1 if stamp<(r['mature']+r['born'])//2 else 2

def event(r,stamp):
    if stamp>=r['mature']:return 5
    return 1+r['cares']%4 if stamp>=r['care_at'] else 0

def keeper_point(g,nid):
    from native946_map import load_map
    _,_,x,y=KEEPERS[nid]
    return load_map(g.character['map_id']).nearest_walkable(x,y)

def entity(g,db,nid,stamp,*,near):
    owner=yard_owner(db,g)
    r=db.execute('SELECT * FROM native_garden_species WHERE owner=? AND id=? AND mature+?>?',
                 (owner,nid-ENTITY_BASE,RULE['effective_seconds'],stamp)).fetchone()
    if not r:raise ValueError('庭院中已无这个动植物。')
    if near and max(abs(g.character['x']-r['x']//20),abs(g.character['y']-r['y']//20))>12:
        raise ValueError('请走近该动植物。')
    return r

def appearance(r,stamp):
    spec=SPECIES[r['seed']];category=spec['category'];s=stage(r,stamp);nid=ENTITY_BASE+r['id']
    names=DATA['items']
    name=names[str(spec['crop'])]['name']
    shape=(4036 if category==1 else spec['shapes'][0]) if s==1 else spec['shapes'][int(s==3)]
    npc=dict(id=nid,type=shape,x=r['x'],y=r['y'],class_type=4+category,name=name,dir=4,layer=1,member_click=1)
    return packet(1589,['oci_npc'],[npc]),packet(1720,['number']*3,[nid,event(r,stamp),category])

def scene_objects(g):
    from native946_mount_spaces import space_kind
    if space_kind(g.character['map_id'])!='home':return ()
    with g.progression.transaction(write=False) as db:
        owner=property_owner(db,g.character['map_id'])
        if not owner or not can_visit(db,g.progression.cid,owner,int(time())):return ()
        from native946_home_furnace import entity as furnace_entity
        from native946_house_furniture import actor,DOOR,YARD_DOOR
        out=[furnace_entity(g,db,owner),actor(g,YARD_DOOR,'房屋正门',2630,DOOR)]
        for nid,(_,name,_,_) in KEEPERS.items():
            x,y=keeper_point(g,nid)
            out.append(packet(1589,['oci_npc'],[dict(id=nid,name=name,type=2630,x=x*20,y=y*20,dir=4,layer=1,class_type=1,member_click=1)]))
        stamp=int(time())
        rows=active(db,owner,stamp)
        g._garden_visible={r['id']:(stage(r,stamp),event(r,stamp)) for r in rows}
        for row in rows:out.extend(appearance(row,stamp))
        return tuple(out)

def fields(db,owner,stamp):
    used={r['place'] for r in active(db,owner,stamp) if r['category']==1}
    return [i for i in range(1,capacity(profile(db,owner),1)+1) if i not in used]

def grid(px,py,corners=None):
    if corners is None:corners=DATA['animal_polygon']
    cross=[(b[0]-a[0])*(py-a[1])-(b[1]-a[1])*(px-a[0]) for a,b in zip(corners,corners[1:]+corners[:1])]
    return min(cross)>=0 or max(cross)<=0

def notify(g,updates,notice,*,change=None):
    def publish():
        g.progression._cached_snapshot=None
        if change:
            rid,signature,owner=change
            with g.progression.transaction(write=False) as db:
                for peer in tuple(g.party_service.games.values()):
                    if peer.character['map_id']!=g.character['map_id']:continue
                    if peer is not g and not can_visit(db,peer.progression.cid,owner,int(time())):continue
                    known=getattr(peer,'_garden_visible',{})
                    if signature is None:known.pop(rid,None)
                    else:known[rid]=signature
                    peer._garden_visible=known
                    if peer is not g:g.party_service.enqueue(peer,*updates)
        return *updates,*g.progression.item_packets(),*g.progression.attribute_packets(),text_notice(notice)
    return g.defer_packets(publish)

def plant(g,place,iid,seed):
    from native946_inventory_features import consume
    from native946_map import load_map
    spec=SPECIES[seed];category=spec['category'];stamp=int(time());p=g.progression
    with p.transaction() as db:
        owner=yard_owner(db,g,mine=True);s=profile(db,owner)
        x,y=g.character['x'],g.character['y']
        nearby=grid(x,y,DATA['plant_polygon']) if category==1 else grid(20*x+10,20*y+10)
        if not nearby:raise ValueError('请走到花非花附近的种植区或雾非雾附近的养殖区。')
        if grade(s,category)<spec['grade']:raise ValueError('当前种植或养殖等级不足。')
        db.execute('DELETE FROM native_garden_species WHERE owner=? AND mature+?<=?',(owner,RULE['effective_seconds'],stamp))
        existing=[r for r in active(db,owner,stamp) if r['category']==category]
        if len(existing)>=capacity(s,category):raise ValueError('庭院本类培养数量已满。')
        if category==1:
            if place not in fields(db,owner,stamp):raise ValueError('请选择当前空闲且已开垦的种植格。')
            px,py=DATA['plants'][place-1]
        else:
            x,y=divmod(place,1000);px,py=x*20+10,y*20+10
            if not grid(px,py) or not load_map(g.character['map_id']).walkable(x,y) or any(r['place']==place for r in existing):
                raise ValueError('请选择养殖区域内空闲可通行的位置。')
        consumed=consume(db,owner,iid)
        if consumed['type']!=seed:raise ValueError('所选种子或幼仔已经变化。')
        rec=db.execute("""INSERT INTO native_garden_species(owner,seed,category,place,x,y,born,mature,care_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",(owner,seed,category,place,px,py,stamp,stamp+2*RULE['stage_seconds'],stamp)).lastrowid
        row=db.execute('SELECT * FROM native_garden_species WHERE id=?',(rec,)).fetchone()
        return notify(g,appearance(row,stamp),'已在庭院开始培养。',change=(rec,(stage(row,stamp),event(row,stamp)),owner))

def tips(r,stamp):
    s=stage(r,stamp);category=r['category'];ev=event(r,stamp)
    stages=('幼苗期' if category==1 else '幼小期','成长期','收获期')
    total=max(1,r['mature']-r['born'])
    remain=max(0,(r['born']+total//2 if s==1 else r['mature'])-stamp)
    name=DATA['items'][str(SPECIES[r['seed']]['crop'])]['name']
    return packet(1721,['number','string','number','string','number','string','number','number','number','string','number','number','number'],
                  [ENTITY_BASE+r['id'],name,s,stages[s-1],ev,'可收获' if ev==5 else EVENTS[category][ev-1] if ev else '健康',
                   int(s<3 and bool(r['fertilizer']&(1<<(s-1)))),min(total,max(0,stamp-r['born'])),total,stages[min(s,2)],remain,
                   max(0,r['mature']+RULE['golden_seconds']-stamp),max(0,r['mature']+RULE['effective_seconds']-stamp)])

def settlement(g,db,r,op,stamp):
    from native946_role_systems import state,save
    from native946_role_battle import current_vim
    cid=g.progression.cid;owner=r['owner'];category=r['category'];nid=ENTITY_BASE+r['id']
    if op==6:
        if cid!=owner:raise ValueError('仅主人可移除动植物。')
        db.execute('DELETE FROM native_garden_species WHERE id=?',(r['id'],))
        return notify(g,(packet(1604,['number'],[nid]),),'已移除。',change=(r['id'],None,owner))
    if not op or op!=event(r,stamp):raise ValueError('现在无需进行该项照料。')
    skill=profile(db,cid);xp=RULE['skill_xp_care']
    if op==5:
        golden=stamp<r['mature']+RULE['golden_seconds']
        if cid!=owner and golden:raise ValueError('黄金收获期内仅主人可收获。')
        if db.execute('SELECT count(*) FROM native_garden_store WHERE owner=? AND category=?',(owner,category)).fetchone()[0]>=240:
            raise ValueError('请先取回庭院临时栏的产物。')
        quality=r['quality'] if golden else 100
        chance=min(100,r['fertilizer'].bit_count()*20+r['friend_bonus'])
        crop=SPECIES[r['seed']]['crop']
        db.execute('INSERT INTO native_garden_store(owner,category,crop,quality,premium) VALUES(?,?,?,?,?)',
                   (owner,category,crop,quality,int(randbelow(100)<chance)))
        db.execute('DELETE FROM native_garden_species WHERE id=?',(r['id'],))
        updates=(packet(1604,['number'],[nid]),);msg=f'收获品质{quality}的产物，已存入主人的庭院临时栏。'
        xp=RULE['skill_xp_harvest']
    else:
        energy=state(db,cid,'tianji');vim=current_vim(energy,stamp)
        if vim<200:raise ValueError('本次照料需要200精力。')
        energy.update(vim=vim-200,vim_at=stamp);save(db,cid,'tianji',energy)
        friend=cid!=owner and friends(db,cid,owner)
        increase=RULE['quality_friend'] if friend else RULE['quality_per_care']
        db.execute("""UPDATE native_garden_species SET cares=cares+1,quality=quality+?,care_at=?,
                   mature=max(?,mature-?),friend_bonus=friend_bonus+? WHERE id=?""",
                   (increase,stamp+RULE['care_interval'],stamp,60 if not friend else 120,RULE['friend_premium_percent'] if friend else 0,r['id']))
        row=db.execute('SELECT * FROM native_garden_species WHERE id=?',(r['id'],)).fetchone()
        updates=(packet(1720,['number']*3,[nid,event(row,stamp),category]),tips(row,stamp))
        msg='照料成功，已消耗200精力。'
    skill_key='plant_xp' if category==1 else 'animal_xp'
    skill[skill_key]=skill.get(skill_key,0)+xp
    if cid!=owner:skill['kindness']=min(100,skill.get('kindness',0)+1)
    save(db,cid,'human_garden',skill)
    if op!=5 or cid!=owner:
        from native946_inventory_features import give
        db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(RULE['exp_per_care'],cid))
        pet=g.summons.active()
        if pet:g.summons.add_experience(db,pet['id'],RULE['exp_per_care'])
        give(db,g.progression,SPECIES[r['seed']]['products'][0])
    signature=None if op==5 else (stage(row,stamp),event(row,stamp))
    return notify(g,updates,msg,change=(r['id'],signature,owner))

def fertilize(g,nid,iid,kind):
    from native946_inventory_features import consume
    stamp=int(time())
    with g.progression.transaction() as db:
        r=entity(g,db,nid,stamp,near=True);s=stage(r,stamp)
        if r['owner']!=g.progression.cid or s>2 or kind!=45190+r['category']:
            raise ValueError('请对本人尚在成长的对应动植物使用。')
        bit=1<<(s-1)
        if r['fertilizer']&bit:raise ValueError('本阶段已经使用过。')
        if consume(db,r['owner'],iid)['type']!=kind:raise ValueError('物品已变化。')
        db.execute('UPDATE native_garden_species SET fertilizer=fertilizer|? WHERE id=?',(bit,r['id']))
        return notify(g,(),'已增加20%优质产物概率。')

def creature_menu(g,nid):
    stamp=int(time())
    with g.progression.transaction(write=False) as db:
        r=entity(g,db,nid,stamp,near=True);op=event(r,stamp)
        choices=[]
        if op:choices.append(('收获' if op==5 else EVENTS[r['category']][op-1],op))
        if r['owner']==g.progression.cid:choices.append(('移除这株植物' if r['category']==1 else '放生这只动物',6))
        g.dialog_actions=[dict(kind='gardening',op='event',item=code) for _,code in choices]
        return g.menu(DATA['items'][str(r['seed'])]['name'],[label for label,_ in choices],nid)

def shortcut(g,seed):
    from native946_role_systems import item_rows
    from native946_map import load_map
    with g.progression.transaction(write=False) as db:
        owner=yard_owner(db,g,mine=True);spec=SPECIES[seed];s=profile(db,owner)
        items=item_rows(db,owner,seed)
        if not items or grade(s,spec['category'])<spec['grade']:
            raise ValueError('请携带对应的种子或幼仔，并达到其培养等级。')
        stamp=int(time())
        if spec['category']==1:
            places=fields(db,owner,stamp)
        else:
            occupants=[r['place'] for r in active(db,owner,stamp) if r['category']==2]
            if len(occupants)>=capacity(s,2):raise ValueError('养殖数量已满。')
            places=[1000*x+y for x,y in ((30,28),(32,30),(28,30),(34,27),(31,29),(29,28),(33,28),(26,29))
                    if 1000*x+y not in occupants and grid(20*x+10,20*y+10) and load_map(g.character['map_id']).walkable(x,y)]
        if not places:raise ValueError('当前没有空位，请在庭院使用背包物品选择位置。')
        g.dialog_actions=[dict(kind='gardening',op='place',item=(items[0]['id'],seed,place)) for place in places]
        return g.menu('选择培养位置。',[f'种植格 {v}' if spec['category']==1 else f'养殖地 ({v//1000},{v%1000})' for v in places],owner)

def tick(g):
    sid=g.character['map_id'];stamp=int(time())
    if getattr(g,'_garden_scene',None)!=sid or stamp<getattr(g,'_garden_check',0):return ()
    from native946_storage import StorageBusy
    try:
        with g.progression.transaction(write=False) as db:
            owner=property_owner(db,sid)
            permitted=owner and can_visit(db,g.progression.cid,owner,stamp)
            rows=active(db,owner,stamp) if permitted else []
        if not permitted:
            from native946_mount_spaces import exit_space
            before=(sid,g.character['x'],g.character['y'])
            result=exit_space(g,(sid,'garden_visit_end'))
            g.party_service.publish_relocation(g,before)
            return result
    except StorageBusy:return ()
    g._garden_check=stamp+10
    before=getattr(g,'_garden_visible',{})
    after={r['id']:(stage(r,stamp),event(r,stamp)) for r in rows}
    out=[packet(1604,['number'],[ENTITY_BASE+i]) for i in before if i not in after]
    for r in rows:
        old=before.get(r['id']);new=after[r['id']]
        if old==new:continue
        if old and old[0]==new[0]:out.append(packet(1720,['number']*3,[ENTITY_BASE+r['id'],new[1],r['category']]))
        else:
            if old:out.append(packet(1604,['number'],[ENTITY_BASE+r['id']]))
            out.extend(appearance(r,stamp))
    g._garden_visible=after
    return tuple(out)

def permits(g,db,nid):
    from native946_npc_services import NpcServices
    if nid in KEEPERS:
        owner=yard_owner(db,g,mine=True);x,y=keeper_point(g,nid)
        if max(abs(g.character['x']-x),abs(g.character['y']-y))>12:raise ValueError('请走近庭院管事。')
        return owner
    npc=NpcServices(g).validate(nid)
    if (npc['scene_id'],nid) not in (ORCHARD,PROCESSOR):raise ValueError('请在襄阳对应NPC处办理。')

def goods(g,nid):
    items=DATA['items'];cost=RULE['unit_price_per_grade']
    sale={kind:row['grade']*cost for kind,row in SPECIES.items()}
    sale.update({k:RULE['fertilizer_price'] for k in (45191,45192)})
    sale[45219]=RULE['travel_token_price']
    g.dialog_actions=[dict(kind='gardening',op='buy',item=k) for k in sale]
    return g.menu('种子和幼仔可在自家庭院培养，每项为本服单件售价。',
                  [f"{items[str(k)]['name']} {v}两" for k,v in sale.items()],nid)

def store_list(db,owner,category):
    rows=[dict(type=r['crop'],amount=1,itemid=r['id']) for r in db.execute(
        'SELECT * FROM native_garden_store WHERE owner=? AND category=? ORDER BY id',(owner,category))]
    return packet(1737,[('array','shequ_store_item'),'number'],[rows,category])

def expanded(db,g):
    p=g.progression;s=profile(db,p.cid);lvl=grade(s,1);opened=capacity(s,1)//2;next_level=min(8,opened+1)
    cash=db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
    fee=next_level*RULE['till_cash_per_grade'];xp=experience(s,1)
    return packet(1735,['number']*11,[opened*2,lvl,xp,RULE['skill_xp_level']*lvl,next_level,fee,cash,0,0,next_level*2,
                                      int(opened<lvl and cash>=fee)])

def keeper_menu(g,nid):
    with g.progression.transaction(write=False) as db:
        permits(g,db,nid);s=profile(db,g.progression.cid)
        category,name,_,_=KEEPERS[nid];choices=[('查看培养产物临时栏','store')]
        if category==1:choices.append(('查看种植数量与开垦','till'))
        g.dialog_actions=[dict(kind='gardening',op=op) for _,op in choices]
        return g.menu(f"{name}：当前{grade(s,category)}级，累计经验{experience(s,category)}，可培养{capacity(s,category)}个。",
                      [label for label,_ in choices],nid)

def npc_action(g,nid,op,item=None):
    from native946_inventory_features import give
    if op=='place' and nid==g.progression.cid:
        iid,seed,place=item
        return plant(g,place,iid,seed)
    with g.progression.transaction(write=op in ('buy','event')) as db:
        if op=='event':
            stamp=int(time());return settlement(g,db,entity(g,db,nid,stamp,near=True),item,stamp)
        permits(g,db,nid)
        if nid==ORCHARD[1]:
            if op=='catalog':return goods(g,nid)
            if op=='buy' and (item in SPECIES or item in (45191,45192,45219)):
                price=SPECIES[item]['grade']*RULE['unit_price_per_grade'] if item in SPECIES else RULE['fertilizer_price']
                if item==45219:price=RULE['travel_token_price']
                if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(price,g.progression.cid,price)).rowcount:
                    raise ValueError('现金不足。')
                give(db,g.progression,item);return notify(g,(),'购买成功。')
        if nid==PROCESSOR[1] and op=='exchange':
            return packet(1733,[('array','number')],[sorted(CROPS)])
        if nid in KEEPERS and op=='store':return store_list(db,g.progression.cid,KEEPERS[nid][0])
        if nid==915001 and op=='till':
            g._garden_till_offer=capacity(profile(db,g.progression.cid),1)//2
            return expanded(db,g)
        raise ValueError('此处不提供该服务。')

def neighbours(g,db,stamp,category):
    from native946_community import LABEL,DISTRICT
    from native946_dating import blocked
    cid=g.progression.cid;result=[]
    lots=db.execute("""SELECT h.land,c.name,c.id FROM native_housing_lots h JOIN characters c ON c.id=h.owner
                      WHERE h.occupied=1 ORDER BY h.land""")
    for lot in lots:
        owner=lot['id']
        if blocked(db,cid,owner) or (category==2 and (owner==cid or not friends(db,cid,owner))):continue
        available=active(db,owner,stamp)
        if not available:continue
        s=profile(db,owner)
        for row in available:
            ev=event(row,stamp) if owner==cid else public_event(row,stamp)
            if ev:
                result.append(dict(username=lot['name'],plant_grade=grade(s,row['category']),creaturetype=row['category'],
                                   shequname=LABEL,eventid=ev,userid=owner,landid=lot['land'],shequid=DISTRICT))
    return result

def friend_events(g,db,stamp):
    from native946_friends import visible
    result=[]
    rows=db.execute('SELECT target_id FROM native_contacts WHERE character_id=? ORDER BY target_id',(g.progression.cid,))
    for (target,) in rows:
        if not friends(db,g.progression.cid,target) or not visible(g.party_service.online(target)):continue
        found=next(((r['category'],public_event(r,stamp)) for r in active(db,target,stamp) if public_event(r,stamp)),(0,0))
        result.append(dict(friendid=target,creaturetype=found[0],event=found[1]))
    return packet(1728,[('array','shequ_friend_event')],[result[:254]])

def events_panel(g,db,stamp,category,page):
    from native946_role_systems import state
    from native946_role_battle import current_vim,vim_limit
    if category not in (1,2) or page<1:raise ValueError('家园事件页码或分类无效。')
    rows=neighbours(g,db,stamp,category);total=max(1,(len(rows)+6)//7);page=min(page,total)
    cid=g.progression.cid;energy=state(db,cid,'tianji')
    hidden=state(db,cid,'native_panel_settings').get('community_icon',0)
    return packet(1732,['number']*5+[('array','shequ_event_item')]+['number']*3,
                  [current_vim(energy,stamp),vim_limit(energy),category,profile(db,cid).get('kindness',0),100,
                   rows[(page-1)*7:page*7],page,total,hidden])

def products(kind,quality,premium):
    options=CROPS[kind]['products'];count=max(1,quality//20)
    return options[-1] if premium else options[0],count

def receive(g,mid,r):
    from native946_inventory_features import give,consume,owned
    from native946_role_systems import save
    stamp=int(time());p=g.progression
    with p.transaction(write=mid in WRITES) as db:
        if mid==1750:r.finish();return friend_events(g,db,stamp)
        if mid==1754:
            category,page=r.integer(),r.integer();r.finish()
            return events_panel(g,db,stamp,category,page)
        if mid==1752:
            r.finish();s=profile(db,p.cid)
            if s.get('kindness',0)<100:raise ValueError('需要累计100点家园好心值。')
            reward=RULE['kindness_rewards'][randbelow(len(RULE['kindness_rewards']))]
            give(db,p,reward);s['kindness']=0;save(db,p.cid,'human_garden',s)
            return packet(1738,['number']*2,[0,100]),notify(g,(),'已领到一份'+DATA['items'][str(reward)]['name']+'。')
        if mid==1747:
            r.finish();return packet(1726,[('array','number')],[fields(db,yard_owner(db,g,mine=True),stamp)])
        if mid in (1741,1743):
            nid=r.integer();op=r.integer() if mid==1741 else None;r.finish()
            row=entity(g,db,nid,stamp,near=mid==1741)
            return settlement(g,db,row,op,stamp) if mid==1741 else tips(row,stamp)
        if mid==1758:
            r.finish();permits(g,db,915001);s=profile(db,p.cid);opened=capacity(s,1)//2
            if getattr(g,'_garden_till_offer',None)!=opened:raise ValueError('请先向花非花确认本次开垦数量与费用。')
            if grade(s,1)<=opened:raise ValueError('种植等级尚未达到下一级的开垦条件。')
            fee=(opened+1)*RULE['till_cash_per_grade']
            if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(fee,p.cid,fee)).rowcount:
                raise ValueError('开垦现金不足。')
            s['tilled']=opened+1;save(db,p.cid,'human_garden',s)
            g._garden_till_offer=None
            return packet(1183,['string'],['dlg_add_plant_count']),notify(g,(),'已开垦两个种植格。')
        if mid==1748:
            iid,op=r.integer(),r.integer();r.finish();permits(g,db,PROCESSOR[1])
            item=owned(db,p.cid,iid);kind=item['type']
            if kind not in CROPS or op not in (0,1):raise ValueError('请选择一件可加工的成株或成年动物。')
            saved=db.execute('SELECT quality,premium FROM native_garden_quality WHERE item=?',(iid,)).fetchone()
            product,count=products(kind,*(saved or (100,0)))
            if op==0:return packet(1727,['number']*4,[product,count,0,0])
            consume(db,p.cid,iid);give(db,p,product,count)
            return notify(g,(),'庭院产物已加工并放入背包。')
        category=r.integer();iid=r.integer() if mid==1756 else None;r.finish()
        if category not in (1,2):raise ValueError('临时栏类别无效。')
        permits(g,db,915000+category)
        query='SELECT * FROM native_garden_store WHERE owner=? AND category=?'
        rows=db.execute(query+(' AND id=?' if iid is not None else '')+' ORDER BY id',
                        (p.cid,category,iid) if iid is not None else (p.cid,category)).fetchall()
        if not rows:raise ValueError('当前没有可取回的产物。')
        for row in rows:
            if mid==3446:
                product,count=products(row['crop'],row['quality'],row['premium']);give(db,p,product,count)
            else:
                give(db,p,row['crop'])
                asset=db.execute('SELECT max(id) FROM inventory WHERE character_id=? AND type=?',(p.cid,row['crop'])).fetchone()[0]
                db.execute('INSERT INTO native_garden_quality VALUES(?,?,?)',(asset,row['quality'],row['premium']))
            db.execute('DELETE FROM native_garden_store WHERE id=?',(row['id'],))
        return notify(g,(),'产物已入包。'),store_list(db,p.cid,category)
