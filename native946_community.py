"""946 human-realm neighbourhood, land deeds and the native 60-plot cadastral map."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
from secrets import randbelow
from time import time
import json
from native946_codec import packet,text_notice

DATA=json.loads(Path(__file__).with_name('native946_community_data.json').read_text('utf8'))
LOTS=DATA['lots'];DEED=45170
DISTRICT=1
SCENE=2233
CITY=2223
CLERK=4761
GUIDE=4762
MERCHANT=4765
GATE=(254,135)
ARRIVAL=(275,139)
PRICE=100
FENG=next(i for i,lot in enumerate(LOTS,1) if lot['lev'])
SIGN_BASE=913000
BID_START=10000
DAY=86400
RESERVE=2*DAY
RESELECT_FEE=50000
LABEL='襄阳人间家园'
REQUESTS={736,1740,1742,1744,1745,1746,1755,1757,1759,1760,1761}
WRITES={1740,1742,1757,1761}

def schema(db):
    from native946_garden import schema as garden_schema
    garden_schema(db)
    upgrading=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_housing_lots'").fetchone() and not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_housing_history'").fetchone()
    db.execute('''CREATE TABLE IF NOT EXISTS native_housing_history(
        owner INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_housing_lots(
        land INTEGER PRIMARY KEY,owner INTEGER NOT NULL UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        expires INTEGER NOT NULL,occupied INTEGER NOT NULL DEFAULT 0,deposit INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE TABLE IF NOT EXISTS native_housing_cooldowns(land INTEGER PRIMARY KEY,reopen INTEGER NOT NULL)')
    from native946_house_furniture import schema as furniture_schema
    furniture_schema(db)
    from native946_house_notes import schema as note_schema
    note_schema(db)
    if upgrading:
        db.execute('UPDATE native_housing_lots SET expires=expires+? WHERE occupied=0',(DAY,))
        db.execute('INSERT OR IGNORE INTO native_housing_history SELECT owner FROM native_housing_lots')
    db.execute('''CREATE TABLE IF NOT EXISTS native_housing_bids(
        land INTEGER PRIMARY KEY,bidder INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        amount INTEGER NOT NULL,close INTEGER NOT NULL)''')

def owned(db,cid):
    return db.execute('SELECT land FROM native_housing_lots WHERE owner=? AND occupied=1',(cid,)).fetchone()

def delay_reissue(db,land,recovered):
    # Classic 3.0.200 specifies the 6-to-24-hour window. This realm uses uniform whole seconds.
    reopen=recovered+6*3600+randbelow(18*3600+1)
    db.execute('INSERT OR REPLACE INTO native_housing_cooldowns VALUES(?,?)',(land,reopen))

def available(db,land,stamp):
    if db.execute('SELECT 1 FROM native_housing_cooldowns WHERE land=? AND reopen>?',(land,stamp)).fetchone():
        raise ValueError('该地块正在重新投放，请另选住址。')

def expire(db,stamp):
    db.execute('DELETE FROM native_housing_cooldowns WHERE reopen<=?',(stamp,))
    for row in db.execute('SELECT land,owner,deposit,expires FROM native_housing_lots WHERE occupied=0 AND expires<=?',(stamp,)).fetchall():
        delay_reissue(db,row['land'],row['expires'])
        if row['deposit']:db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(row['deposit'],row['owner']))
    db.execute('DELETE FROM native_housing_lots WHERE occupied=0 AND expires<=?',(stamp,))
    auction=db.execute('SELECT * FROM native_housing_bids WHERE close<=?',(stamp,)).fetchone()
    if not auction:return
    db.execute('DELETE FROM native_housing_bids WHERE land=?',(auction['land'],))
    if auction['close']+RESERVE>stamp:
        db.execute('INSERT INTO native_housing_lots(land,owner,expires,deposit) VALUES(?,?,?,?)',
                   (auction['land'],auction['bidder'],auction['close']+RESERVE,auction['amount']))
        db.execute('INSERT OR IGNORE INTO native_housing_history VALUES(?)',(auction['bidder'],))
    else:
        delay_reissue(db,auction['land'],auction['close']+RESERVE)
        # No player had the opportunity to collect while this realm was offline.
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(auction['amount'],auction['bidder']))

def houses(db,stamp):
    return db.execute('SELECT h.*,c.name FROM native_housing_lots h JOIN characters c ON c.id=h.owner WHERE occupied=1 OR expires>? ORDER BY land',(stamp,)).fetchall()

def list_panel(db,mid,cid=0,description=''):
    lots=houses(db,int(time()))
    occupied=sum(row['occupied'] for row in lots)
    special=sum(1 for r in lots if r['land']==FENG and r['occupied'])
    info=dict(curnum=occupied,maxnum=len(LOTS),id=DISTRICT,fscur=special,fsmax=1,name=LABEL,desc='襄阳人间家园，共六十处住址。')
    entries=[info] if not cid or any(r['owner']==cid and r['occupied'] for r in lots) else []
    kinds=['number',('array','shequ'),'number','number'];values=[DISTRICT,entries,1,1]
    if mid==1724:kinds+=['number','string'];values+=[cid,description]
    return packet(mid,kinds,values)

def land_panel(db,mid,cid):
    from native946_garden import active,public_event,event
    from native946_dating import blocked
    stamp=int(time());lands=[]
    for r in houses(db,int(time())):
        date=datetime.fromtimestamp(r['expires'],timezone(timedelta(hours=8))).strftime('%m月%d日%H时') if not r['occupied'] else ''
        first=None
        if mid==1736 and r['occupied'] and not blocked(db,cid,r['owner']):
            first=next(((x['category'],ev) for x in active(db,r['owner'],stamp)
                        if (ev:=(event(x,stamp) if cid==r['owner'] else public_event(x,stamp)))),None)
        category,ev=first or (0,0)
        lands.append(dict(id=r['land'],ownerid=r['owner'],house_level=r['occupied'],name_desc=r['name'],creature_type=category,creature_eventid=ev,
                          time_out=('保留至'+date) if date else '已入住'))
    for land,reopen in db.execute('SELECT land,reopen FROM native_housing_cooldowns WHERE reopen>? ORDER BY land',(stamp,)):
        lands.append(dict(id=land,name_desc='待投放',time_out='重新投放前不可选址'))
    kinds=[('array','land'),'number','string','string'];values=[lands,DISTRICT,LABEL,'人间住址']
    if mid==1725:kinds.append('number');values.append(1)
    return packet(mid,kinds,values)

def deed(db,p):
    from native946_mall_bags import pages
    bags=pages(db,p.cid)
    items=db.execute("""SELECT i.id,i.page FROM inventory i
        LEFT JOIN native_object_locks l ON l.kind='item' AND l.object_id=i.id
        LEFT JOIN native_market_holds h ON h.kind=1 AND h.asset=i.id
        LEFT JOIN cosmetic_expiry e ON e.item_id=i.id
        WHERE i.character_id=? AND i.type IN (?,6102) AND l.object_id IS NULL AND h.asset IS NULL
        AND (coalesce(e.expires,0)<=0 OR e.expires>?) ORDER BY i.type=? DESC,i.id""",(p.cid,DEED,int(time()),DEED))
    return next((r['id'] for r in items if r['page'] in bags),None)

def require_deed(db,p):
    from native946_role_systems import grade
    if grade(db,p.cid)<65:raise ValueError('本服凭房契入住需人物达到65级。')
    item=deed(db,p)
    if not item:raise ValueError('请把未锁定的人间或海底房契放在随身背包中。')
    return item

def clerk(game,nid=CLERK):
    from native946_npc_services import NpcServices
    if NpcServices(game).validate(nid)['scene_id']!=CITY:raise ValueError('请先到襄阳对应的办事人处。')

def housing_menu(game,npc):
    nid=npc['npc_id']
    if npc['scene_id']!=CITY or nid not in (CLERK,GUIDE):return None
    choices=([('选择家园住址','choose'),('房屋搬迁并入住','move'),('竞拍四十一号风水宝地','bid'),('回自己的庭院','yard')]
             if nid==CLERK else [('查找社区并进入','search'),('回自己的庭院','yard')])
    game.dialog_actions=[dict(kind='housing',op=op) for _,op in choices]
    return game.menu('持人间或海底房契，人物65级可搬迁入住。普通住址初次选址免费，再次选址五万两。保留48小时，请在到期前搬迁。风水宝地首次出价后24小时结标，竞价先扣现金，被超价时归还。',[label for label,_ in choices],nid)

def move(game,db):
    from native946_inventory_features import consume
    cid=game.progression.cid
    r=db.execute('SELECT * FROM native_housing_lots WHERE owner=?',(cid,)).fetchone()
    if not r or r['occupied']:raise ValueError('请先选定一个尚未入住的住址。')
    iid=require_deed(db,game.progression)
    consume(db,cid,iid)
    db.execute('UPDATE native_housing_lots SET occupied=1,expires=0,deposit=0 WHERE owner=?',(cid,))
    def publish():
        refresh_community(game)
        return *game.progression.item_packets(),text_notice(f"已经迁入{LABEL}{r['land']}号。")
    return game.defer_packets(publish)

def bidding(db):
    available(db,FENG,int(time()))
    if db.execute('SELECT 1 FROM native_housing_lots WHERE land=?',(FENG,)).fetchone():raise ValueError('风水宝地已经有人预留或入住。')
    row=db.execute('SELECT * FROM native_housing_bids WHERE land=?',(FENG,)).fetchone()
    return packet(1722,['number','string','string','number','number','number','string'],
                  [DISTRICT,LABEL,str(FENG),BID_START,row['amount'] if row else BID_START-1,row['bidder'] if row else 0,'本服竞拍以成交额计价，起价一万两，结标后48小时内凭房契入住。'])

def buy_land(game,db,land,price,stamp):
    p=game.progression
    available(db,land,stamp)
    if land!=FENG or not BID_START<=price<=1_000_000_000:raise ValueError('竞拍的住址或出价无效。')
    if db.execute('SELECT 1 FROM native_housing_lots WHERE land=? OR owner=?',(land,p.cid)).fetchone():raise ValueError('已有住址或该地块已被使用。')
    prev=db.execute('SELECT * FROM native_housing_bids WHERE land=?',(land,)).fetchone()
    if prev and price<=prev['amount']:raise ValueError('出价须高于当前最高价。')
    cost=price-(prev['amount'] if prev and prev['bidder']==p.cid else 0)
    if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(cost,p.cid,cost)).rowcount:raise ValueError('现金不足。')
    if prev and prev['bidder']!=p.cid:
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(prev['amount'],prev['bidder']))
    db.execute('INSERT INTO native_housing_bids VALUES(?,?,?,?) ON CONFLICT(land) DO UPDATE SET bidder=excluded.bidder,amount=excluded.amount',
               (land,p.cid,price,prev['close'] if prev else stamp+DAY))
    def balances():
        if prev and prev['bidder']!=p.cid:
            other=game.party_service.online(prev['bidder'])
            if other:
                other.progression._cached_snapshot=None
                game.party_service.enqueue(other,*other.progression.attribute_packets(),text_notice('风水宝地竞价已被超过，原出价已退还。'))
        p._cached_snapshot=None
        return *p.attribute_packets(),text_notice(f'现以{price}两领价。')
    return game.defer_packets(balances)

def yard(game,db):
    if not owned(db,game.progression.cid):raise ValueError('请先凭房契迁入人间家园。')
    from native946_mount_spaces import transfer
    return transfer(game,'home')

def reserve(game,db,land,stamp):
    available(db,land,stamp)
    p=game.progression
    if land==FENG or db.execute('SELECT 1 FROM native_housing_lots WHERE land=? OR owner=?',(land,p.cid)).fetchone():
        raise ValueError('该地址或本人已有有效登记，请重新查看。')
    if db.execute('SELECT 1 FROM native_housing_bids WHERE bidder=?',(p.cid,)).fetchone():
        raise ValueError('请先完成进行中的风水宝地竞价。')
    repeated=db.execute('SELECT 1 FROM native_housing_history WHERE owner=?',(p.cid,)).fetchone()
    if repeated and not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(RESELECT_FEE,p.cid,RESELECT_FEE)).rowcount:
        raise ValueError('重新选择住址需五万两现金。')
    db.execute('INSERT OR IGNORE INTO native_housing_history VALUES(?)',(p.cid,))
    db.execute('INSERT INTO native_housing_lots(land,owner,expires) VALUES(?,?,?)',(land,p.cid,stamp+RESERVE))
    notice=text_notice(f'已保留{land}号48小时，请凭房契办理房屋搬迁。')
    def publish():
        p._cached_snapshot=None
        refresh_community(game)
        return *p.attribute_packets(),*p.item_packets(),notice
    return game.defer_packets(publish) if repeated else notice

def vacate(db,p,row):
    if row['occupied']:
        from native946_house_furniture import contents
        if contents(db,p.cid):raise ValueError('请先收起室内家具再办理退房。')
        from native946_inventory_features import give
        give(db,p,DEED)
        from native946_garden import clear_home
        clear_home(db,p.cid)
    elif row['deposit']:
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(row['deposit'],p.cid))
    db.execute('DELETE FROM native_housing_lots WHERE owner=?',(p.cid,))
    delay_reissue(db,row['land'],int(time()))

def action(game,nid,op,land=None,previous=None):
    if SIGN_BASE<nid<=SIGN_BASE+len(LOTS):
        check_sign(game,nid)
        if op in ('notes','write_note'):
            from native946_house_notes import open_board
            return open_board(game,nid,op)
        with game.progression.transaction() as db:
            home=owned(db,game.progression.cid)
            if op=='visit':
                row=db.execute('SELECT owner FROM native_housing_lots WHERE land=? AND occupied=1',(nid-SIGN_BASE,)).fetchone()
                if not row:raise ValueError('该住址已经变更。')
                from native946_mount_spaces import transfer
                return transfer(game,'home',visit_owner=row['owner'])
            if op!='yard' or not home or home['land']!=nid-SIGN_BASE:raise ValueError('这不是你的住址。')
            return yard(game,db)
    if nid not in (GUIDE,CLERK,MERCHANT):raise ValueError('家园服务人不匹配。')
    clerk(game,nid)
    stamp=int(time());p=game.progression
    with p.transaction() as db:
        expire(db,stamp)
        if nid==MERCHANT and op=='deed':
            from native946_daily_content import spend,TOKEN_TYPE,balance_packet
            from native946_inventory_features import give
            balance=spend(db,p.cid,TOKEN_TYPE,PRICE);give(db,p,DEED)
            return game.defer_packets(lambda:(*p.item_packets(),balance_packet(nid,balance),text_notice('已兑换一份人间房契。')))
        if op=='events' and nid==GUIDE:
            from native946_garden import events_panel
            return events_panel(game,db,stamp,1,1)
        if op=='friend_events' and nid==GUIDE:
            from native946_garden import friend_events
            return friend_events(game,db,stamp)
        if op=='choose' and nid==CLERK:return list_panel(db,1723)
        if op=='search' and nid==GUIDE:return list_panel(db,1724)
        if op=='move' and nid==CLERK:return move(game,db)
        if op=='bid' and nid==CLERK:return bidding(db)
        if op=='yard' and nid in (CLERK,GUIDE):return yard(game,db)
        if op in ('abandon','relocate') and nid==CLERK:
            row=db.execute('SELECT * FROM native_housing_lots WHERE owner=? AND land=?',(p.cid,previous if op=='relocate' else land)).fetchone()
            if not row:raise ValueError('住址状态已变化。')
            vacate(db,p,row)
            if op=='relocate':
                return reserve(game,db,land,stamp)
            def publish():
                refresh_community(game);p._cached_snapshot=None
                return *p.item_packets(),*p.attribute_packets(),text_notice('已交还住址。')
            return game.defer_packets(publish)
        raise ValueError('这项家园业务不能在这里办理。')

def go(game,land=None):
    from native946_world import world,INSTANCE_SCENES
    from native946_mount_spaces import space_kind
    current=game.character['map_id']
    if (current not in world().scenes and space_kind(current)!='home') or current in INSTANCE_SCENES or game.party_service.team(game.progression.cid):
        raise ValueError('请先离开副本或队伍，再传送到社区。')
    point=ARRIVAL
    if land:
        point=sign_point(land)
    return game.change_scene(dict(to=SCENE,arrival=point,id='housing_visit'),(SCENE,land,'community'))

def travel_with_token(game,db,land,iid=None):
    from native946_inventory_features import consume
    from native946_mall_bags import pages
    p=game.progression
    if game.character['map_id']==SCENE and (game.character['x'],game.character['y'])==sign_point(land):
        return text_notice('已经在该住址门前。')
    if iid is None:
        rows=db.execute("""SELECT i.id,i.page FROM inventory i LEFT JOIN native_market_holds h ON h.kind=1 AND h.asset=i.id
                           LEFT JOIN native_object_locks l ON l.kind='item' AND l.object_id=i.id
                           LEFT JOIN cosmetic_expiry e ON e.item_id=i.id
                           WHERE i.character_id=? AND i.type=45219 AND l.object_id IS NULL AND h.asset IS NULL
                           AND (coalesce(e.expires,0)<=0 OR e.expires>?) ORDER BY i.id""",(p.cid,int(time())))
        bags=pages(db,p.cid);iid=next((r['id'] for r in rows if r['page'] in bags),None)
    if iid is None:raise ValueError('传到门前需要一份乾坤借法，可从社区入口步行前往。')
    taken=consume(db,p.cid,iid)
    if taken['type']!=45219:raise ValueError('请选择乾坤借法。')
    return go(game,land),game.defer_packets(lambda:p.item_packets())

def token_home(game,iid):
    with game.progression.transaction() as db:
        home=owned(db,game.progression.cid)
        if not home:raise ValueError('请先入住人间家园。')
        return travel_with_token(game,db,home['land'],iid)

def refresh_community(game):
    for visitor in tuple(game.party_service.games.values()):
        if visitor.character['map_id']==SCENE:
            game.party_service.enqueue(visitor,*visitor.travel_scene_packets(reposition=False))

def maintain(game):
    from native946_storage import StorageBusy
    stamp=int(time())
    if stamp<getattr(game,'_housing_check_after',0):return
    try:
        with game.progression.transaction(write=False) as db:
            due=db.execute('SELECT 1 FROM native_housing_bids WHERE close<=? UNION ALL SELECT 1 FROM native_housing_lots WHERE occupied=0 AND expires<=? LIMIT 1',(stamp,stamp)).fetchone()
        if due:
            with game.progression.transaction() as db:expire(db,stamp)
    except StorageBusy:return
    game._housing_check_after=(stamp//60+1)*60

def sign_point(land):
    from native946_map import load_map
    block=LOTS[land-1]
    return load_map(SCENE).nearest_walkable(block['X']//20,block['Y']//20+2)

def check_sign(game,nid):
    land=nid-SIGN_BASE
    if game.battle or game.character['map_id']!=SCENE or land not in range(1,len(LOTS)+1):
        raise ValueError('请到对应社区查看门牌。')
    x,y=sign_point(land)
    if max(abs(game.character['x']-x),abs(game.character['y']-y))>12:raise ValueError('请走近门牌。')

def look_sign(game,nid):
    check_sign(game,nid)
    with game.progression.transaction(write=False) as db:
        row=db.execute('SELECT c.name,h.owner FROM native_housing_lots h JOIN characters c ON h.owner=c.id WHERE land=? AND occupied=1',(nid-SIGN_BASE,)).fetchone()
        from native946_garden import can_visit,friends
        visit=row and can_visit(db,game.progression.cid,row['owner'],int(time()))
        is_friend=row and friends(db,game.progression.cid,row['owner'])
    if not row:raise ValueError('该门牌尚未入住。')
    mine=row['owner']==game.progression.cid
    game.dialog_actions=[dict(kind='housing',op='yard' if mine else 'visit')] if visit else []
    options=['进入自己的庭院' if mine else '进好友庭院帮忙照料' if is_friend else '进庭院帮忙处理社区事件'] if visit else []
    if is_friend:
        options.extend(['查看门牌留言簿','写门牌留言'])
        game.dialog_actions.extend([dict(kind='housing',op='notes'),dict(kind='housing',op='write_note')])
    return game.menu(f"{LABEL}{nid-SIGN_BASE}号，住户{row['name']}。",options,nid)

def scene_objects(game):
    if game.character['map_id']!=SCENE:return ()
    with game.progression.transaction(write=False) as db:
        packets=[]
        for row in houses(db,int(time())):
            if not row['occupied']:continue
            land=row['land'];x,y=sign_point(land)
            packets.append(packet(1719,['oci_house'],[dict(id=700000+land,type=4437,land_id=land)]))
            packets.append(packet(1589,['oci_npc'],[dict(id=SIGN_BASE+land,name=f'{land}号门牌',title=row['name'],type=2630,
                                                       class_type=1,x=x*20,y=y*20,dir=4,layer=1,member_click=1)]))
        return tuple(packets)

def friend_home(game,db,key):
    from native946_friends import Friends
    from native946_dating import blocked
    target=Friends(game).target(db,key,search=True)
    if blocked(db,game.progression.cid,target['id']):raise ValueError('当前无法查看该角色的房屋。')
    return target,owned(db,target['id'])

def home_info(game,db,key):
    role,home=friend_home(game,db,key)
    from native946_garden import active,grade,profile
    animals=plants=plant_grade=animal_grade=0
    furnace_name=''
    if home:
        categories={row['category'] for row in active(db,role['id'],int(time()))}
        plants=int(1 in categories);animals=int(2 in categories)
        s=profile(db,role['id']);plant_grade=grade(s,1);animal_grade=grade(s,2)
        from native946_home_furnace import NAMES, profile as furnace_profile
        level=furnace_profile(db,role['id'])['grade']
        if 1<=level<=len(NAMES):
            furnace_name=NAMES[level-1]
    return packet(691,['number','string','number','string','number','number','string','string','string','number','number','string'],
                 [role['id'],LABEL if home else '',home['land'] if home else 0,'人间一级房屋' if home else '无',
                  animals,plants,'未登记','','前往家园' if home else '',plant_grade,animal_grade,furnace_name])

def receive(game,mid,r):
    p=game.progression;stamp=int(time())
    if mid==1755 and game.character['map_id']!=SCENE:raise ValueError('请在社区内打开小地图。')
    if mid in (1742,1744,1759,1761):clerk(game)
    with p.transaction(write=mid in WRITES) as db:
        if mid in WRITES:expire(db,stamp)
        if mid==736:
            key=r.integer();r.finish();return home_info(game,db,key)
        if mid in (1759,1760):
            page=r.integer();r.finish()
            if page!=1:raise ValueError('本服目前开放一个社区。')
            if mid==1759:return list_panel(db,1723)
            search=getattr(game,'_housing_search',0)
            return list_panel(db,1724,search)
        if mid==1745:r.finish();game._housing_search=0;return list_panel(db,1724)
        if mid==1746:
            key=r.integer();r.finish();target,home=friend_home(game,db,key)
            game._housing_search=target['id']
            return list_panel(db,1724,target['id'],f"{target['name']}住在{LABEL}{home['land']}号。" if home else '该角色尚未入住本服社区。')
        if mid==1755:r.finish();return land_panel(db,1736,p.cid)
        district=r.integer()
        if district!=DISTRICT:raise ValueError('本服没有这个社区。')
        if mid==1744:r.finish();return land_panel(db,1725,p.cid)
        if mid==1740:r.finish();return go(game)
        land=r.integer()
        if land not in range(1,len(LOTS)+1):raise ValueError('门牌号不在这个社区。')
        if mid==1761:
            price=r.integer();r.finish();return buy_land(game,db,land,price,stamp)
        r.finish()
        if mid==1757:
            occupant=db.execute('SELECT owner FROM native_housing_lots WHERE land=? AND occupied=1',(land,)).fetchone()
            from native946_dating import blocked
            if not occupant or blocked(db,p.cid,occupant['owner']):raise ValueError('无法前往该住址。')
            return travel_with_token(game,db,land)
        row=db.execute('SELECT * FROM native_housing_lots WHERE land=? OR owner=? ORDER BY owner=? DESC',(land,p.cid,p.cid)).fetchone()
        if row:
            if row['owner']==p.cid and row['land']==land:
                game.dialog_actions=[dict(kind='close_dialogue'),dict(kind='housing',op='abandon',land=land)]
                return game.menu('要交还这个住址吗？已入住的房屋退还人间房契。',['取消','确认交还住址'],CLERK)
            if row['owner']==p.cid and land!=FENG and not db.execute('SELECT 1 FROM native_housing_lots WHERE land=?',(land,)).fetchone():
                game.dialog_actions=[dict(kind='close_dialogue'),dict(kind='housing',op='relocate',land=land,previous=row['land'])]
                return game.menu(f"交还{row['land']}号并支付五万两改选{land}号？已入住的人间房屋将制成人间房契。",
                                 ['取消','确认付费换址'],CLERK)
            raise ValueError('所选住址或本人已经有有效登记。')
        if land==FENG:return bidding(db)
        return reserve(game,db,land,stamp)
