"""Local realm farm with the Classic 946 field, crop, weather and shop contracts."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import time

from native946_codec import packet, text_notice
from native946_role_systems import state, save
from native946_story_comments import table_wire

DATA=json.loads(Path(__file__).with_name('native946_farm_data.json').read_text('utf8'))
BASE=DATA['BaseConfig']
LOCAL=DATA['local_rules']
SCENE=BASE['FarmSceneId']
EXIT,DOG=980510,980511
REQUESTS=frozenset(range(5243,5258))
WRITES={5243,5245,5246,5247,5248,5251,5257}
HK=timezone(timedelta(hours=8))
WEATHER=[r['Index'] for r in DATA['MutationConfig'] if r['IsWeather']]
QUALITY=[r['Index'] for r in DATA['MutationConfig'] if r['IsMultiply']]
CROP={r['Index']:r for r in DATA['CropConfig']}
SHOP={r['Index']:r for r in DATA['ShopConfig']}
REWARDS={r['Index']:r for r in DATA['RewardConfig']}
SLOTS={r['CropIndex']:k for k,r in SHOP.items() if r['ExchangeType']==1}

def now(): return int(time())

def midnight(stamp):
    return int(datetime.fromtimestamp(stamp,HK).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())

def minutes_open(stamp):
    day=midnight(stamp)
    return day+BASE['OpenHour']*3600 <= stamp < day+BASE['CloseHour']*3600

def active_seconds(start,end):
    if end<=start:return 0
    opening,closing=BASE['OpenHour']*3600,BASE['CloseHour']*3600
    def clock(stamp):
        day=midnight(stamp)
        return ((day+8*3600)//86400)*(closing-opening)+max(0,min(closing-opening,stamp-day-opening))
    return clock(end)-clock(start)

def roll(stamp,salt):
    return int.from_bytes(sha256(f'local-farm-946:{salt}:{stamp}'.encode()).digest()[:8],'big')

def weather(stamp):
    return WEATHER[roll(stamp//LOCAL['weather_steps'],'weather')%len(WEATHER)]

def camp(cid,stamp):
    return 1+(cid+(midnight(stamp)+8*3600)//86400)%2

def field(db,cid,stamp):
    value=state(db,cid,'farm946',{'money':LOCAL['start_credit'],'total':0,'bag':{'2':LOCAL['start_seeds']},
              'crops':{},'claimed':[],'logs':[],'dog_until':0})
    if value.get('day')!=midnight(stamp):
        value.update(day=midnight(stamp),earned=0,bought={},planted=0,visits=[],helped=[])
    return value

def store(db,cid,data):
    from native946_farm_settlement import score
    score(db,cid,data,now())
    save(db,cid,'farm946',data)

def visit(db,cid):
    return state(db,cid,'farm946_visit',dict(owner=cid,pocket=0,ready=0))

def lands(data):
    return max([BASE['InitLandCount']]+[r['LandCount'] for r in DATA['LandExpandConfig'] if data['total']>=r['RequireEssence']])

def deposit(data,points):
    data['money']+=points
    data['total']+=points
    data['earned']+=points

def log(data,kind,stamp,payload):
    data['logs'].append(dict(Type=kind,Time=stamp,Data=payload))
    data['logs']=data['logs'][-BASE['MaxLogCount']:]

def crop_info(slot,plant,stamp):
    kind=plant['id'];rule=CROP[kind];start=plant['at']
    elapsed=active_seconds(start,stamp)
    mature=elapsed>=rule['GrowDuration']
    # The shipped panel derives its end time using the same 10:00-22:00 windows.
    remaining=rule['GrowDuration']; cursor=start; changes={}
    for _ in range(min(elapsed,remaining)//LOCAL['weather_steps']):
        cursor+=LOCAL['weather_steps']
        boundary=midnight(cursor)+BASE['CloseHour']*3600
        if cursor>=boundary:
            cursor+=(24+BASE['OpenHour']-BASE['CloseHour'])*3600
        idx=weather(cursor)
        if len(changes)<BASE['MaxMutationCount']-1:
            changes[idx]=1
    if mature:
        quality=QUALITY[roll(start,f"quality-{kind}-{slot}")%len(QUALITY)]
        changes[quality]=1
    increment=sum((-1 if DATA['MutationConfig'][k-1]['IsNegative'] else 1)*DATA['MutationConfig'][k-1]['Rate']
                  for k in changes if k in WEATHER)
    rate=max(1,1000+increment)
    if mature:rate=rate*DATA['MutationConfig'][quality-1]['Rate']//1000
    return dict(slot_index=int(slot),crop_id=kind,plant_time=start,is_mature=int(mature),
                mutations=table_wire(changes),count=LOCAL['yield_per_plant']-plant.get('taken',0),
                essence=max(1,rule['BaseEssence']*rate//1000),essence_rate=rate)

def crop_packet(data,stamp):
    return [crop_info(slot,plant,stamp) for slot,plant in sorted(data['crops'].items(),key=lambda pair:int(pair[0]))]

def panel(data):
    return packet(5234,['number','string'],[data['total'],table_wire({i:True for i in data['claimed']})])

def shop(data):
    return packet(5241,['number','number','string'],[data['money'],data['total'],table_wire({int(k):v for k,v in data['bought'].items()})])

def bag(data):
    return packet(5231,['number','string'],[data['planted'],table_wire({int(k):v for k,v in data['bag'].items() if v})])

def inside(game):
    if game.character['map_id']!=SCENE:
        raise ValueError('请先进入农场。')

def eligible(db,game,stamp):
    row=db.execute('SELECT level FROM characters WHERE id=?',(game.progression.cid,)).fetchone()
    if row['level']<BASE['GradeLimit']:raise ValueError('农场大作战需要人物达到80级。')
    if game.battle:raise ValueError('请先结束战斗。')

def open_hours(stamp):
    if not minutes_open(stamp):raise ValueError('本服农场每天10时至22时可以种植、采收和拜访。')

def peer_updates(game):
    if game.character['map_id']!=SCENE or game.battle:
        game._farm_peers={}
        return ()
    from native946_party import visible_actor_packets
    owner=getattr(game,'_farm_field',None)
    if owner is None:return ()
    previous=getattr(game,'_farm_peers',{})
    positions={};replies=[]
    with game.party_service.lock:
        for peer in tuple(game.party_service.games.values()):
            c=peer.character
            if (peer is game or not getattr(peer,'_party_connected',False) or peer.battle or c['map_id']!=SCENE
                    or getattr(peer,'_farm_field',None)!=owner):
                continue
            cid=c['id'];xy=(c['x'],c['y'])
            positions[cid]=xy
            if cid not in previous:replies.extend(visible_actor_packets(peer))
            elif xy!=previous[cid]:replies.append(packet(1606,['number','word','word'],[cid,*xy]))
    for departed in previous.keys()-positions.keys():
        replies.append(packet(1604,['number'],[departed]))
    game._farm_peers=positions
    return tuple(replies)

def scene_packets(game):
    if game.character['map_id']!=SCENE:return ()
    p=game.progression; stamp=now()
    with p.transaction(write=False) as db:
        target=visit(db,p.cid)['owner']
        data=field(db,target,stamp)
    game._farm_field=target
    dog=DATA['DogConfig']
    def npc(ident,kind,name,x,y):
        return packet(1589,['oci_npc'],[dict(id=ident,name=name,type=kind,class_type=1,x=x*20,y=y*20,dir=0,layer=1,member_click=1)])
    return (npc(EXIT,BASE['LeaveNpcType'],BASE['LeaveNpcName'],*BASE['LeaveNpcPos']),
            npc(DOG,dog['DogNpcType'] if camp(target,stamp)==1 else dog['Dog2NpcType'],dog['DogNpcName'],dog['DogPosX'],dog['DogPosY']),
            packet(5232,['number','number',('array','farm_crop_info'),'farm_dog_info','number'],
                   [int(target==p.cid),lands(data),crop_packet(data,stamp),dict(dog_id=DOG,end_timestamp=data['dog_until']),data['total']]),*peer_updates(game))

def open_menu(game):
    return panel_at(game),text_notice('本服农场每日10至22时开放，80级可参与。初始有两粒甘草种子和100点采购精华。累计奖励在领取后180天内有效。日榜22时结算，胜方按排名获奖，平局无奖。每14天结算赛季总榜，奖励邮件7天内可领。')

def panel_at(game):
    with game.progression.transaction(write=False) as db:
        return panel(field(db,game.progression.cid,now()))

def reachable(game,nid):
    inside(game)
    dog=DATA['DogConfig']
    x,y=BASE['LeaveNpcPos'] if nid==EXIT else (dog['DogPosX'],dog['DogPosY'])
    if nid not in (EXIT,DOG) or max(abs(game.character['x']-x),abs(game.character['y']-y))>12:
        raise ValueError('请靠近农场联系人。')

def menu(game,nid):
    reachable(game,nid)
    stamp=now();p=game.progression
    with p.transaction(write=False) as db:
        target=visit(db,p.cid)['owner']; data=field(db,target,stamp)
        guests=db.execute("""SELECT c.id,c.name FROM characters c JOIN native_role_system_state s ON s.character_id=c.id
            WHERE c.map_id=? AND s.system='farm946_visit' AND json_extract(s.value,'$.owner')=? AND c.id<>?
            AND json_extract(s.value,'$.pocket')>0 ORDER BY c.id LIMIT 16""",(SCENE,p.cid,p.cid)).fetchall() if nid==EXIT and target==p.cid else ()
    if nid==EXIT:
        choices=[('返回长安',{'op':'leave'}),('返回自己的农场',{'op':'home'})]
        choices.extend(('逮捕'+r['name'],dict(op='arrest',cid=r['id'])) for r in guests)
        msg=BASE['LeaveNpcHeadMsg']
    else:
        choices=[('喂养',dict(op='feed'))]
        msg=f"家园守护剩余 {max(0,data['dog_until']-stamp)//60} 分钟。"
    choices.append(('关闭',dict(op='close')))
    game.dialog_actions=[dict(kind='realm_farm',**action) for _,action in choices]
    return game.menu(msg,[label for label,_ in choices],nid)

def release_pocket(db,cid,travel,data,stamp):
    if travel['pocket']:
        if stamp<travel['ready']:raise ValueError('携带采摘所得时需等待5秒才能安全离开。')
        deposit(data,travel['pocket'])
    save(db,cid,'farm946_visit',dict(owner=cid,pocket=0,ready=0))

def enter(game,db,target,stamp):
    p=game.progression;cid=p.cid
    from native946_world import INSTANCE_SCENES
    from native946_mount_spaces import space_kind
    from native946_player_market import stall_open
    target=cid if target==0 else target
    if (game.character['map_id']!=SCENE and (game.character['map_id'] in INSTANCE_SCENES or space_kind(game.character['map_id']))
            or game.party_service.team(cid,db) or stall_open(game) or cid in getattr(game.party_service,'trades',{})):
        raise ValueError('请先离开其他副本、队伍、交易或摊位。')
    data=field(db,cid,stamp);old=visit(db,cid)
    if game.character['map_id']!=SCENE and old['pocket']:
        original=field(db,old['owner'],stamp)
        deposit(original,old['pocket'])
        store(db,old['owner'],original)
        save(db,cid,'farm946_visit',dict(owner=cid,pocket=0,ready=0))
        old=visit(db,cid)
    if target!=cid:
        existing=db.execute("SELECT 1 FROM native_role_system_state WHERE character_id=? AND system='farm946'",(target,)).fetchone()
        if not existing:raise ValueError('对方尚未开设本服农场。')
        if camp(target,stamp)!=camp(cid,stamp) and target not in data['visits']:
            if len(data['visits'])>=BASE['DailyStealLimit']:raise ValueError('今日敌方拜访次数已满。')
            data['visits'].append(target)
    if old['owner']!=target:
        if game.character['map_id']==SCENE:release_pocket(db,cid,old,data,stamp)
        save(db,cid,'farm946_visit',dict(owner=target,pocket=0,ready=0))
    store(db,cid,data)
    if game.character['map_id']==SCENE:return scene_packets(game)
    pos=(BASE['FarmEnterPosX'],BASE['FarmEnterPosY'])
    return game.change_scene(dict(to=SCENE,arrival=pos,id='farm'),('farm',target))

def arrest(db,game,other,stamp):
    cid=game.progression.cid
    inside(game)
    if other==cid or visit(db,cid)['owner']!=cid:raise ValueError('只能在自己的农场逮捕入侵者。')
    travel=visit(db,other)
    char=db.execute('SELECT map_id,name FROM characters WHERE id=?',(other,)).fetchone()
    if not char or char['map_id']!=SCENE or travel['owner']!=cid or not travel['pocket']:
        raise ValueError('对方没有携带本农场的采摘所得。')
    data=field(db,cid,stamp);quantity=travel['pocket']
    deposit(data,quantity)
    log(data,2,stamp,dict(Name=char['name'],ArrestType=2,Essence=quantity))
    store(db,cid,data);travel.update(pocket=0,ready=0)
    save(db,other,'farm946_visit',travel)
    return text_notice(f'已追回{quantity}点蔬菜精华。')

def choice(game,nid,action):
    reachable(game,nid)
    p=game.progression;stamp=now(); op=action['op']
    if op=='close':return game.close_npc_dialogue()
    with p.transaction() as db:
        if nid==EXIT:
            if op=='home':return enter(game,db,p.cid,stamp)
            if op=='arrest':return arrest(db,game,action['cid'],stamp)
            if op!='leave':raise ValueError('无效的农场选项。')
            data=field(db,p.cid,stamp);release_pocket(db,p.cid,visit(db,p.cid),data,stamp);store(db,p.cid,data)
            from native946_map import load_map
            xy=load_map(2001).nearest_walkable(*BASE['BackPos'])
            return game.change_scene(dict(to=2001,arrival=xy,id='farm-exit'),('farm-exit',p.cid))
        if op!='feed':raise ValueError('无效的农场守卫操作。')
        open_hours(stamp)
        owner=visit(db,p.cid)['owner'];data=field(db,owner,stamp);dog=DATA['DogConfig']
        if owner==p.cid:
            if not data['bag'].get('1',0):raise ValueError('请先去农场商店购买口粮。')
            data['bag']['1']-=1
            seconds=dog['FeedDuration']
        else:
            actor=field(db,p.cid,stamp)
            if camp(owner,stamp)!=camp(p.cid,stamp) or owner in actor['helped'] or len(actor['helped'])>=BASE['DailyAllyLimit']:
                raise ValueError('本次盟友助力条件不符。')
            actor['helped'].append(owner);store(db,p.cid,actor);seconds=dog['AllyDuration']
        data['dog_until']=max(stamp,data['dog_until'])+seconds
        log(data,3,stamp,dict(Name=game.character['name'],AddDuration=seconds))
        store(db,owner,data)
        return scene_packets(game)

def players(db,cid,stamp):
    for row in db.execute("""SELECT c.id,c.name,c.role_id,s.value FROM characters c
        JOIN native_role_system_state s ON s.character_id=c.id WHERE s.system='farm946' ORDER BY c.id"""):
        yield row,json.loads(row['value'])

def ranking(game,db,kind,stamp):
    cid=game.progression.cid; day=midnight(stamp)
    if kind not in (1,2):raise ValueError('农场榜单类别无效。')
    from native946_farm_settlement import season
    start=season(day) if kind==2 else day
    members=[]
    for row in db.execute('''SELECT c.id,c.name,c.role_id,sum(s.points) AS points FROM native_farm_scores s
                JOIN characters c ON c.id=s.cid WHERE s.day BETWEEN ? AND ? GROUP BY c.id''',(start,day)):
        points=row['points']
        if points>0:members.append(dict(Id=row['id'],Name=row['name'],Icon=row['role_id'],Camp=camp(row['id'],stamp),Essence=points))
    members.sort(key=lambda r:(-r['Essence'],r['Id']))
    own=dict(Id=cid,Name=game.character['name'],Icon=game.character['role_id'],Camp=camp(cid,stamp),Essence=0,Rank=0)
    groups=([members] if kind==2 else [[r for r in members if r['Camp']==i] for i in (1,2)])
    for group in groups:
        for i,row in enumerate(group,1):
            row['Rank']=i
            if row['Id']==cid:own=row
    if kind==2:return packet(5239,['string','string'],[table_wire(own),table_wire(members[:BASE['AllRankMax']])])
    return packet(5240,['string','number','number','number','string','string'],[table_wire(own),camp(cid,stamp),
               *(sum(r['Essence'] for r in group) for group in groups),*(table_wire(group[:BASE['DayRankMax']]) for group in groups)])

def exchange(game,db,data,index,count):
    rule=SHOP.get(index)
    if not rule or not 1<=count<=99 or rule['UnlockEssence']>data['total']:
        raise ValueError('该商品尚未解锁或购买数量不符。')
    price=count*rule['EssencePrice']; key=str(index)
    if getattr(game,'_farm_shop_wallet',None)!=(data['money'],data['day']):
        raise ValueError('请重新打开农场商店再购买。')
    if data['money']<price or (rule.get('DailyLimit') and data['bought'].get(key,0)+count>rule['DailyLimit']):
        raise ValueError('采购精华不足或已达到当日限购。')
    data['money']-=price
    data['bought'][key]=data['bought'].get(key,0)+count
    data['bag'][key]=data['bag'].get(key,0)+count
    store(db,game.progression.cid,data)
    game._farm_shop_wallet=None
    return shop(data),text_notice('购买成功，已存入农场背包。')

def receive(game,mid,r):
    arity={5243:1,5245:1,5246:2,5247:1,5248:1,5251:2,5252:1,5253:1,5254:1,5255:1,5257:1}.get(mid,0)
    args=[r.integer() for _ in range(arity)]; r.finish()
    p=game.progression;cid=p.cid;stamp=now()
    with p.transaction(write=mid in WRITES) as db:
        eligible(db,game,stamp); data=field(db,cid,stamp)
        if mid==5250:return panel(data)
        if mid==5244:return bag(data)
        if mid==5256:
            game._farm_shop_wallet=(data['money'],data['day'])
            return shop(data)
        if mid==5246:return exchange(game,db,data,*args)
        if mid==5249:return packet(5233,['string'],[table_wire(data['logs'])])
        if mid==5255:return ranking(game,db,args[0],stamp)
        if mid==5254:
            if args[0]==2:return packet(5237,['number','number'],[weather(stamp),(stamp//300+1)*300])
            if args[0]!=1:raise ValueError('天气请求类型无效。')
            start=midnight(stamp); forecast=[[t,[weather(t)]] for t in range(start,start+2*86400,300)]
            return packet(5238,['string'],[table_wire(forecast)])
        if mid==5253:
            if args[0] not in (1,2):raise ValueError('农场列表类别无效。')
            friends=args[0]==2
            matches=[]
            for row,farm in players(db,cid,stamp):
                if row['id']==cid or (camp(row['id'],stamp)==camp(cid,stamp))!=friends:continue
                ripe=any(c['is_mature'] for c in crop_packet(farm,stamp))
                matches.append(dict(Id=row['id'],Name=row['name'],Icon=row['role_id'],IsMature=ripe))
                if len(matches)>=(BASE['AllyListCount'] if friends else BASE['StealListCount']):break
            return packet(5236,['number','string'],[args[0],table_wire(matches)])
        if mid==5247:
            rule=REWARDS.get(args[0])
            if not rule or rule['RequireEssence']>data['total'] or args[0] in data['claimed']:
                raise ValueError('尚未达到奖励门槛或已经领取。')
            from native946_player_market import bag_slot
            page,position=bag_slot(db,cid)
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                           (cid,rule['ItemType'],page,position,rule['Amount'])).lastrowid
            # A dated, non-transferable stack stays distinct during splits and consolidation.
            db.execute('INSERT INTO cosmetic_expiry VALUES(?,?)',(iid,stamp+LOCAL['reward_days']*86400))
            p._cached_snapshot=None
            data['claimed'].append(args[0]);store(db,cid,data)
            return game.defer_packets(lambda:(panel(data),*p.item_packets(),text_notice(f'农场累计奖励已放入背包，本服活动奖励在{LOCAL["reward_days"]}天内有效。')))
        if mid==5245:
            open_hours(stamp)
            return enter(game,db,args[0],stamp)
        inside(game)
        travel=visit(db,cid);owner=travel['owner']
        target=data if owner==cid else field(db,owner,stamp)
        if mid==5243:return arrest(db,game,args[0],stamp)
        slot=str(args[0])
        if not 1<=args[0]<=lands(target):raise ValueError('地块编号无效或尚未解锁。')
        plant=target['crops'].get(slot)
        if mid==5252:
            if not plant:raise ValueError('该地块尚未种植。')
            return packet(5235,['farm_crop_info'],[crop_info(slot,plant,stamp)])
        open_hours(stamp)
        if mid==5251:
            kind=args[1];seed=str(SLOTS.get(kind))
            if owner!=cid or plant or not data['bag'].get(seed,0) or data['planted']>=BASE['DailyPlantLimit']:
                raise ValueError('请在自己的空地上使用已有种子，并核对每日种植次数。')
            data['bag'][seed]-=1;data['planted']+=1
            data['crops'][slot]=dict(id=kind,at=stamp,taken=0,visitors=[])
        else:
            if not plant:raise ValueError('地块中没有可以采收的作物。')
            current=crop_info(slot,plant,stamp)
            if not current['is_mature']:raise ValueError('作物尚未成熟。')
            if mid==5248:
                if owner!=cid:raise ValueError('只能收获自己农场的作物。')
                points=current['count']*current['essence']
                del data['crops'][slot];deposit(data,points)
            else:
                if (owner==cid or camp(owner,stamp)==camp(cid,stamp) or cid in plant['visitors']
                        or plant['taken']>=LOCAL['yield_per_plant']*4//10):
                    raise ValueError('这株作物不能再次采摘。')
                plant['visitors'].append(cid);plant['taken']+=1;points=current['essence']
                travel['pocket']+=points;travel['ready']=stamp+BASE['LeaveDelay']
                log(target,1,stamp,dict(Name=game.character['name'],CropId=plant['id'],StealEssence=points))
                if target['dog_until']>stamp and roll(plant['at'],f"guard-{cid}-{slot}")%1000<DATA['DogConfig']['ArrestProb']:
                    log(target,2,stamp,dict(Name=game.character['name'],ArrestType=1,Essence=travel['pocket']))
                    deposit(target,travel['pocket']);travel.update(pocket=0,ready=0)
                save(db,cid,'farm946_visit',travel)
        store(db,owner,target)
        message='播种成功。' if mid==5251 else f'已收获{points}点蔬菜精华。' if mid==5248 else ('采摘成功，离开农场后结算。' if travel['pocket'] else '农场守护追回了本次采摘所得。')
        return packet(5242,[('array','farm_crop_info')],[crop_packet(target,stamp)]),text_notice(message)
