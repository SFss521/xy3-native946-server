"""Human-realm interiors, 946 scene elements and persistent furniture condition."""
from collections import Counter
import json
from pathlib import Path
from time import time

from native946_codec import packet,text_notice

CATALOG=json.loads(Path(__file__).with_name('native946_human_furniture_data.json').read_text('utf8'))
ITEMS={int(k):v for k,v in CATALOG['items'].items()}
RULE=CATALOG['local']
ROOM=2229
ROOM_OFFSET=17000
DOOR=915004
STEWARD=915005
ENTRY=(25,30)
EXIT=(23,32)
YARD_DOOR=(40,38)
MANAGER=(20,25)
BASE=25_000_000


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_home_furniture(
        item INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        placed INTEGER NOT NULL, x INTEGER NOT NULL,y INTEGER NOT NULL,dir INTEGER NOT NULL,
        endurance INTEGER NOT NULL, since_day INTEGER NOT NULL)""")


def today():
    return (int(time())+8*3600)//86400


def endurance(row):
    return max(0,row['endurance']-(max(0,today()-row['since_day']) if row['placed'] else 0))


def contents(db,owner):
    return db.execute("""SELECT f.*,i.type FROM native_home_furniture f JOIN inventory i ON i.id=f.item
        WHERE i.character_id=? AND f.placed=1 AND i.page=? ORDER BY f.item""",(owner,RULE['page'])).fetchall()


def actor(game,place,name,shape,nid):
    x,y=game.grid.nearest_walkable(*place)
    return packet(1589,['oci_npc'],[dict(id=nid,name=name,type=shape,x=x*20,y=y*20,dir=4,layer=1,class_type=1,member_click=1)])


def check(game,db,mine=False):
    from native946_garden import can_visit
    scene=game.character['map_id']
    row=db.execute("""SELECT m.owner FROM native_mount_spaces m JOIN native_housing_lots l ON l.owner=m.owner AND l.occupied=1
        WHERE m.scene=? AND m.kind='interior'""",(scene,)).fetchone()
    if not row or game.battle or (mine and row[0]!=game.progression.cid) or not can_visit(db,game.progression.cid,row[0],int(time())):
        raise ValueError('请进入获准访问的人间房屋，管理家具须由房主本人办理。')
    return row[0]


def near(game,pos):
    x,y=game.grid.nearest_walkable(*pos)
    if max(abs(game.character['x']-x),abs(game.character['y']-y))>12:raise ValueError('请走近后再操作。')


def enter(game):
    from native946_garden import yard_owner
    from native946_mount_spaces import space_kind
    p=game.progression
    if space_kind(game.character['map_id'])!='home' or game.party_service.team(p.cid):raise ValueError('请单人在庭院正门进入。')
    with p.transaction() as db:
        owner=yard_owner(db,game);near(game,YARD_DOOR)
        target=game.character['map_id']-ROOM_OFFSET
        db.execute("INSERT OR IGNORE INTO native_mount_spaces(scene,kind,owner) VALUES(?,'interior',?)",(target,owner))
        row=db.execute('SELECT owner,kind FROM native_mount_spaces WHERE scene=?',(target,)).fetchone()
        if not row or tuple(row)!=(owner,'interior'):raise ValueError('房屋地址不一致。')
        return game.change_scene(dict(to=target,arrival=ENTRY,id='interior_entry'),('interior_entry',target))


def leave(game):
    from native946_map import load_map
    from native946_mount_spaces import space_kind,return_route
    p=game.progression;scene=game.character['map_id']
    if space_kind(scene)!='interior':raise ValueError('请在室内使用返回入口。')
    with p.transaction(write=False) as db:
        try:check(game,db)
        except ValueError:target,point=return_route(db,p.cid)
        else:
            target=scene+ROOM_OFFSET;point=load_map(target).nearest_walkable(*YARD_DOOR)
    return game.change_scene(dict(to=target,arrival=point,id='interior_exit'),('interior_exit',scene))


def frame(row):
    return packet(617,['oci_furniture'],[dict(id=BASE+row['item'],type=row['type'],x=row['x'],y=row['y'],dir=row['dir'])])


def scene_objects(game):
    from native946_mount_spaces import space_kind
    if space_kind(game.character['map_id'])!='interior':return ()
    with game.progression.transaction(write=False) as db:
        owner=check(game,db)
        return (actor(game,MANAGER,'家园总管',2630,STEWARD),*[frame(r) for r in contents(db,owner)])


def fanout(game,frames):
    from native946_garden import can_visit
    svc=game.party_service
    with svc.lock,game.progression.transaction(write=False) as db:
        for other in tuple(svc.games.values()):
            if (other is not game and other.character['map_id']==game.character['map_id']
                    and can_visit(db,other.progression.cid,game.progression.cid,int(time()))):
                svc.enqueue(other,*frames)


def status(db,owner):
    rows=contents(db,owner);counts=Counter();effective=Counter();broken=Counter();rich=Counter()
    limits=[];maxima=RULE['effective_by_class']
    ordered=sorted(rows,key=lambda r:(-ITEMS[r['type']]['luxury'],r['item']))
    for idx,maximum in enumerate(maxima,1):
        members=[r for r in ordered if ITEMS[r['type']]['furniture_type']==idx]
        good=[r for r in members if endurance(r)>0][:maximum]
        value=sum(ITEMS[r['type']]['luxury'] for r in good)
        limits.append(dict(Index=idx,Cur=len(members),Max=maximum,Rich=value))
        for row in members:
            k=row['type'];counts[k]+=1;broken[k]+=int(endurance(row)==0)
        for row in good:
            k=row['type'];effective[k]+=1;rich[k]+=ITEMS[k]['luxury']
    detail=[dict(Type=k,Count=n,Rich=rich[k],EffCount=effective[k],Break=int(bool(broken[k]))) for k,n in sorted(counts.items())]
    return packet(616,[('array','furniture_limit'),('array','furniture_detail')],[limits,detail])


def place(game,db,owner,values):
    from native946_inventory_features import owned
    iid,x,y,direction,overlay=values
    item=owned(db,owner,iid);meta=ITEMS.get(item['type'])
    if not meta or item['amount']!=1 or str(direction) not in meta['views'] or overlay!=0:
        raise ValueError('请选择可放在人间室内的家具及其有效方向。')
    if not 0<=x<game.grid.width*20 or not 0<=y<game.grid.height*20:raise ValueError('放置坐标越界。')
    rows=contents(db,owner)
    if len(rows)>=RULE['max_furniture']:raise ValueError('本房家具已满。')
    def footprint(k,px,py,d):
        return {(px//20+dx,py//20+dy) for dx,dy in ITEMS[k]['views'][str(d)]}
    cells=footprint(item['type'],x,y,direction)
    if any(not game.grid.walkable(a,b) for a,b in cells) or cells.intersection((ENTRY,EXIT,MANAGER)):
        raise ValueError('该位置在墙体、入口或总管的占用区域。')
    if any(cells & footprint(r['type'],r['x'],r['y'],r['dir']) for r in rows):raise ValueError('家具不能重叠。')
    db.execute('UPDATE inventory SET page=?,slot=? WHERE id=? AND character_id=?',(RULE['page'],iid,iid,owner))
    db.execute("""INSERT INTO native_home_furniture VALUES(?,1,?,?,?,?,?)
        ON CONFLICT(item) DO UPDATE SET placed=1,x=excluded.x,y=excluded.y,dir=excluded.dir,since_day=excluded.since_day""",
        (iid,x,y,direction,RULE['max_durability'],today()))
    return frame(dict(item=iid,x=x,y=y,dir=direction,type=item['type']))


def retrieve(db,p,row):
    from native946_mall_bags import pages
    dest=p._free_bag_slot(db,pages(db,p.cid))
    dur=endurance(row)
    db.execute('UPDATE inventory SET page=?,slot=? WHERE id=? AND character_id=?',(*dest,row['item'],p.cid))
    db.execute('UPDATE native_home_furniture SET placed=0,endurance=?,since_day=? WHERE item=?',(dur,today(),row['item']))


def selected(rows,nid):
    row=next((r for r in rows if BASE+r['item']==nid),None)
    if not row:raise ValueError('找不到属于本房屋的这件家具。')
    return row


def repair(db,p,rows):
    from native946_player_market import cash
    fees=[((RULE['max_durability']-endurance(r))*ITEMS[r['type']]['level'],r['item']) for r in rows if 0<endurance(r)<RULE['max_durability']]
    if not fees:raise ValueError('没有可修理的家具。耐久归零的家具需要替换。')
    cost=sum(f for f,_ in fees)
    cash(db,p.cid,-cost)
    db.executemany('UPDATE native_home_furniture SET endurance=?,since_day=? WHERE item=?',
        [(RULE['max_durability'],today(),i) for _,i in fees])
    return cost


def receive(game,mid,r):
    if mid==620:args=[r.integer() for _ in range(5)]
    elif mid==621:args=[r.integer(),r.integer()]
    elif mid==622:args=[r.integer()]
    else:args=[]
    r.finish()
    return operation(game,mid,args)


def operation(game,mid,args):
    p=game.progression
    with p.transaction(write=mid!=623) as db:
        owner=check(game,db,mine=mid!=623)
        if mid==623:return status(db,owner)
        if mid==620:
            visual=(place(game,db,owner,args),);msg='家具已摆放。'
        elif mid==622:
            row=selected(contents(db,owner),args[0]);retrieve(db,p,row)
            visual=(packet(1596,['number'],[args[0]]),);msg='家具已收回背包。'
        else:
            nid,all_items=args
            if all_items not in (0,1):raise ValueError('修理范围无效。')
            rows=contents(db,owner)
            if all_items and nid not in (0,STEWARD):selected(rows,nid)
            if not all_items:rows=[selected(rows,nid)]
            cost=repair(db,p,rows);visual=();msg=f'家具已修理，共使用{cost}两。'
        def publish():
            fanout(game,visual)
            return (*visual,*p.item_packets(),*p.attribute_packets(),text_notice(msg))
        return game.defer_packets(publish)


def look(game,nid):
    with game.progression.transaction(write=False) as db:
        owner=check(game,db); mine=owner==game.progression.cid
        if nid==STEWARD:
            near(game,MANAGER)
            options=[('查看家具总览','list'),('返回庭院','leave')]
            if mine:options.insert(1,('修理全屋家具','repair_all'))
            game.dialog_actions=[dict(kind='house_furniture',op=op) for _,op in options]
            return game.menu('人间房屋。每过一个本服自然日，已摆家具减一点耐久。每点按家具等级收费；耐久耗尽后可收回更换。',[v for v,_ in options],nid)
        row=selected(contents(db,owner),nid)
        near(game,(row['x']//20,row['y']//20))
        meta=ITEMS[row['type']]
        options=[('收起','take')] if mine else []
        options.append(('退出','close'))
        game.dialog_actions=[dict(kind='house_furniture',op=op) for _,op in options]
        game.dialog_npc=nid;game.dialog_open=True
        return packet(618,['string',('array','string'),'number'],[f"{meta['name']}，等级{meta['level']}，耐久{endurance(row)}。",[label for label,_ in options],nid])


def action(game,nid,op):
    if op=='take':return operation(game,622,[nid])
    if op=='repair_all' and nid==STEWARD:return operation(game,621,[nid,1])
    if op=='list':return operation(game,623,[])
    if op=='leave' and nid==STEWARD:return leave(game)
    return game.close_npc_dialogue()
