"""Classic wedding carriage tickets and the four enabled destinations in 946."""
from copy import deepcopy
from time import time
from native946_codec import packet,text_notice

GIFT=46119
SIMPLE,ELEGANT,GRAND=46120,55414,55415
# Stock shapes d99b32ec and ticket descriptions 505d8e68. Simple bride uses the local sedan model.
ROUTES={1:(2001,1152),2:(2027,1111),3:(2007,1247),4:(2236,5434)}
MINUTES={SIMPLE:10,ELEGANT:15,GRAND:20}
ATTENDANTS={SIMPLE:((2512,'唢呐乐手'),), ELEGANT:((5032,'飞花伶人'),(2512,'唢呐乐手')),
            GRAND:((2447,'红娘'),(2464,'舞姬'),(5032,'飞花伶人'),(2512,'唢呐乐手'))}
ENTITY_BASE=850000000


def now():
    return int(time())


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_wedding_first_gift(
        bride INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_wedding_parades(
        id INTEGER PRIMARY KEY AUTOINCREMENT, groom INTEGER NOT NULL REFERENCES native_afei_marriage(character_id) ON DELETE CASCADE,
        bride INTEGER NOT NULL REFERENCES native_afei_marriage(character_id) ON DELETE CASCADE,
        kind INTEGER NOT NULL, scene INTEGER NOT NULL, expires INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_parade_scene ON native_wedding_parades(scene,expires)')


def claim(game):
    from native946_afei_society import spouse
    from native946_inventory_features import give
    from native946_wedding import near,MATCHMAKER
    near(game,MATCHMAKER)
    p=game.progression
    with p.transaction() as db:
        if game.character['sex']!=2 or not spouse(db,p.cid):raise ValueError('请由已婚女方领取月老礼盒。')
        if not db.execute('INSERT OR IGNORE INTO native_wedding_first_gift VALUES(?)',(p.cid,)).rowcount:
            raise ValueError('本服每位新娘仅可领取一次月老礼盒。')
        give(db,p,GIFT,1,bound=True)
    return game.defer_packets(lambda:(*p.item_packets(),text_notice('已领取月老礼盒。')))


def shop(game,index):
    from native946_afei_society import spouse
    from native946_cosmetics import Cosmetics
    from native946_wedding import near,MATCHMAKER
    near(game,MATCHMAKER)
    p=game.progression
    with p.transaction(write=False) as db:
        if not spouse(db,p.cid) or index not in (1,2):raise ValueError('请选择新婚指南中的花车券。')
    return Cosmetics(game).single_buy_offer((ELEGANT,GRAND)[index-1],1)


def married_team(game,db):
    from native946_afei_society import Marriage,spouse
    from native946_player_market import stall_open
    rel=spouse(db,game.progression.cid)
    if not rel or game.character['sex']!=2 or game.battle:raise ValueError('游行券仅限已婚新娘在战斗外使用。')
    groom=Marriage(game).pair(rel['partner'])
    Marriage(game).validate_pair(db,game.progression.cid,groom.progression.cid,'agree')
    if max(abs(game.character[k]-groom.character[k]) for k in ('x','y'))>12 or any(stall_open(g) for g in (game,groom)):
        raise ValueError('请夫妻两人收摊，在同一地点组队出发。')
    return groom


def owned_ticket(db,game,iid):
    from native946_inventory_features import owned
    item=owned(db,game.progression.cid,iid)
    expiry=db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?',(iid,)).fetchone()
    if item['type'] not in MINUTES or (expiry and 0<expiry[0]<=now()):raise ValueError('游行券已到期或不在背包中。')
    return item


def open_item(game,iid,target):
    from native946_inventory_features import owned,give,consume
    if target not in (0,1,game.progression.cid) or game.battle:raise ValueError('请在战斗外使用自己的婚礼物品。')
    p=game.progression
    with p.transaction() as db:
        item=owned(db,p.cid,iid)
        if item['type']==GIFT:
            consume(db,p.cid,iid)
            give(db,p,SIMPLE,1,bound=True)
            from native946_cosmetics import Cosmetics
            cosmetics=Cosmetics(game)
            for kind,amount in ((45850,300),(3312,1)):
                grant=cosmetics._add(db,kind,amount,backpack=True)
                db.execute('UPDATE cosmetic_expiry SET expires=-1 WHERE item_id=?',(grant,))
            return game.defer_packets(lambda:(*p.item_packets(),text_notice('获得纯爱花车券、300颗福豆和花好月圆灯。')))
        owned_ticket(db,game,iid)
        married_team(game,db)
        game._wedding_ticket=(iid,now()+120)
        return packet(2347,[],[])


def appearance(db,cid,values):
    row=db.execute('''SELECT p.* FROM native_wedding_parades p JOIN characters c ON c.id=?
        WHERE (p.bride=c.id OR p.groom=c.id) AND p.scene=c.map_id AND p.expires>? ORDER BY p.id DESC LIMIT 1''',(cid,now())).fetchone()
    if not row:return
    if cid==row['groom']:shape=2511 if row['kind']==SIMPLE else 2600
    else:shape=5033 if row['kind']==GRAND else 2513
    values.update(shape=shape,weapon_idx=0,weapon_color=0,color1=0,color2=0,color3=0,hat_id=0,suit_id=0,cloak_id=0)
    values.pop('mount_shape',None)


def select(game,index):
    from native946_inventory_features import consume
    from native946_map import load_map
    from native946_world import world
    if index not in ROUTES:raise ValueError('946仅开放长安、大唐东、大唐南和西梁女国四条路线。')
    session=getattr(game,'_wedding_ticket',None)
    if not session or session[1]<now():raise ValueError('请先打开有效游行券。')
    p=game.progression
    scene,npc=ROUTES[index]
    point=world().npc(scene,npc)
    x,y=load_map(scene).nearest_walkable(point['x']//20,point['y']//20+1)
    with p.transaction() as db:
        groom=married_team(game,db)
        other=groom.progression.cid
        item=owned_ticket(db,game,session[0])
        kind=item['type']
        if db.execute('SELECT 1 FROM native_wedding_parades WHERE (groom=? OR bride=?) AND expires>?',(other,p.cid,now())).fetchone():
            raise ValueError('本场婚庆游行尚未结束。')
        db.execute('DELETE FROM native_wedding_parades WHERE (groom=? OR bride=?) AND expires<=?',(other,p.cid,now()))
        db.execute('INSERT INTO native_wedding_parades(groom,bride,kind,scene,expires) VALUES(?,?,?,?,?)',(other,p.cid,kind,scene,now()+MINUTES[kind]*60))
        consume(db,p.cid,item['id'])
        old=deepcopy(groom.character)
        team=game.party_service.team(p.cid,db)
        bride_leads=team['leader_id']==p.cid
        scene_result=game.change_scene(dict(id='wedding_parade',to=scene,arrival=(x,y)),('wedding_parade',item['id'],scene))
        if bride_leads:
            follow_updates=game.party_service.stage_follow(team,previous_scene=old['map_id'])
        else:
            groom.characters.pin_position(db,old)
            rev=groom.characters.change_scene(old['owner'],other,old['map_id'],scene,x,y,old.get('position_revision',0))
        game._wedding_ticket=None
    def publish():
        from native946_cosmetics import Cosmetics
        if bride_leads:
            game._flight_follow_updates=follow_updates
        else:
            groom.character.update(map_id=scene,x=x,y=y,position_revision=rev)
            groom.grid=load_map(scene);groom.npc_position=groom.practice_npc_position()
            groom.last_path={(x,y)};groom._arrival_guard=(x,y);groom._last_transition=None
            groom._world_visible=set();groom._world_bucket=None;groom._shown_summon_id=None
            groom.dialog_open=False;groom.dialog_actions=[];groom.dialog_npc=None;groom.npc_service_session=None
            groom.progression._cached_snapshot=None
            game.party_service.enqueue(groom,*groom.travel_scene_packets(),*Cosmetics(groom).visual_packets(recreate=True))
            game.party_service.publish_relocation(groom,(old['map_id'],old['x'],old['y']))
        return (*scene_result,*p.item_packets(),*Cosmetics(game).visual_packets(recreate=True),
                text_notice(f'婚庆游行已开始，时长{MINUTES[kind]}分钟。'))
    return game.defer_packets(publish)


def tick(game):
    from native946_cosmetics import Cosmetics
    at=now()
    c=game.character
    scene=c['map_id']
    before=getattr(game,'_wedding_entourage',{})
    previous=getattr(game,'_wedding_own_show',0)
    if not before and not previous and scene not in {point[0] for point in ROUTES.values()}:return ()
    if at<getattr(game,'_wedding_parade_check',0) and scene==getattr(game,'_wedding_view_scene',None):return ()
    game._wedding_parade_check=at+2
    old_scene=getattr(game,'_wedding_view_scene',None)
    game._wedding_view_scene=scene
    if old_scene!=scene:before={}
    visible={}
    own=0
    out=[]
    with game.progression.transaction(write=False) as db:
        active=db.execute('SELECT * FROM native_wedding_parades WHERE scene=? AND expires>?',(scene,at)).fetchall()
    for row in active:
        if game.progression.cid in (row['bride'],row['groom']):own=row['id']
        actor=game.party_service.online(row['bride'])
        if not actor or actor.battle or actor.character['map_id']!=scene:continue
        pos=actor.character
        if max(abs(c[k]-pos[k]) for k in ('x','y'))>80:continue
        anchor=row['bride']
        for i,(shape,name) in enumerate(ATTENDANTS[row['kind']]):
            nid=ENTITY_BASE+row['id']*8+i
            visible[nid]=anchor
            if nid not in before:
                out.append(packet(1589,['oci_npc'],[dict(id=nid,name=name,title='婚庆游行',type=shape,class_type=1,layer=1,x=pos['x']*20,y=pos['y']*20,dir=4)]))
                out.append(packet(1605,['number']*3,[nid,anchor,60]))
            anchor=nid
    out.extend(packet(1604,['number'],[nid]) for nid in before.keys()-visible.keys())
    game._wedding_entourage=visible
    game._wedding_own_show=own
    if own!=previous:out.extend(Cosmetics(game).visual_packets(recreate=True))
    return tuple(out)
