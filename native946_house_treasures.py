"""The original Xiangyang forge for eight first-grade house treasures."""
import json
from pathlib import Path
from time import time
from native946_codec import packet,text_notice
from native946_role_systems import save,state

CATALOG=json.loads(Path(__file__).with_name('native946_house_treasures_data.json').read_text('utf8'))
PAIRS={int(k):v for k,v in CATALOG['recipes'].items()}
FIRST=sorted(PAIRS)
RULE=CATALOG['local']
NPC=6137
SCENE=2223
KEY='xiangyang_treasure_forge'


def nearby(game):
    from native946_world import world
    c=game.character
    npc=world().npc(c['map_id'],NPC)
    if game.battle or c['map_id']!=SCENE or not npc or max(abs(c['x']-npc['x']//20),abs(c['y']-npc['y']//20))>12:
        raise ValueError('请到襄阳铸宝浮龙炉旁炼制镇宅。')


def view(job,now,fire=False):
    duration=RULE['duration_minutes']
    remaining=min(duration,max(0,(job['ready']-now+59)//60))
    args=[job['type'],duration-remaining,duration]
    if fire and remaining:
        args.append(RULE['fuel'][job['fuel_step']%len(RULE['fuel'])])
        return packet(1338,['number']*4,args)
    return packet(1340,['number']*3,args)


def menu(game):
    nearby(game)
    game.dialog_actions=[dict(kind='treasure_forge',op=op) for op in ('open','feed','catalog')]
    return game.menu('八个一级镇宅可以炼成一个真镇宅。乾、坤两位须同种，其余六位任选。本服炼一炉五万两，耗时两小时，每次固火缩短半小时。',['炼制或查看进度','查看固火所需物品','购买一级镇宅'],NPC)


def action(game,op,value=0):
    from native946_inventory_features import give
    from native946_player_market import cash
    nearby(game)
    p=game.progression
    if op=='catalog':
        labels=['第%d页'%(i+1) for i in range((len(FIRST)+8)//9)]
        game.dialog_actions=[dict(kind='treasure_forge',op='page',value=i) for i in range(len(labels))]
        return game.menu('每件一级镇宅两万两，交付本人绑定物品。',labels,NPC)
    if op=='page':
        kinds=FIRST[value*9:(value+1)*9]
        game.dialog_actions=[dict(kind='treasure_forge',op='buy',value=k) for k in kinds]
        return game.menu('选择要购买的一件一级镇宅，每件两万两。',[CATALOG['items'][str(k)]['name'] for k in kinds],NPC)
    with p.transaction(write=op=='buy') as db:
        if op=='buy' and value in PAIRS:
            cash(db,p.cid,-RULE['source_price']);give(db,p,value,1,bound=True)
            return game.defer_packets(lambda:(*p.attribute_packets(),*p.item_packets(),text_notice('已购买一件一级镇宅。')))
        job=state(db,p.cid,KEY)
        if job:return view(job,int(time()),fire=op=='feed')
        if op=='open':return packet(1339,['number'],[RULE['price']])
        raise ValueError('目前没有在炼的镇宅。')


def receive(game,mid,r):
    from native946_inventory_features import owned,consume,give
    from native946_player_market import cash
    first=r.integer() if mid in (1506,1507) else None
    if mid==1507:
        second=r.integer()
        if r.take(1)[0]!=6:raise ValueError('除乾坤之外，还需要六个一级镇宅。')
        slots=[first,second,*[r.integer() for _ in range(6)]]
    r.finish();nearby(game)
    p=game.progression;now=int(time())
    with p.transaction() as db:
        job=state(db,p.cid,KEY)
        if mid==1507:
            if job:raise ValueError('请先完成并取回当前镇宅。')
            if len(set(slots))!=8:raise ValueError('八个卦位须分别使用八个镇宅物品。')
            kinds=[owned(db,p.cid,i)['type'] for i in slots]
            if not all(k in PAIRS for k in kinds) or kinds[0]!=kinds[1]:raise ValueError('乾坤位须为相同的一级镇宅，六个辅位均须为一级镇宅。')
            cash(db,p.cid,-RULE['price'])
            for item in slots:consume(db,p.cid,item)
            job=dict(type=PAIRS[kinds[0]],ready=now+60*RULE['duration_minutes'],fuel_step=0)
            reply=view(job,now)
        elif not job:raise ValueError('目前没有可操作的镇宅。')
        elif mid==1506:
            if now>=job['ready']:raise ValueError('已完成炼制，请取出镇宅。')
            fuel=RULE['fuel'][job['fuel_step']%len(RULE['fuel'])]
            if owned(db,p.cid,first)['type']!=fuel:raise ValueError('这不是本次固火要求的物品。')
            consume(db,p.cid,first)
            job['ready']=max(now,job['ready']-60*RULE['fuel_minutes'])
            job['fuel_step']+=1
            reply=view(job,now,fire=True)
        else:
            if now<job['ready']:raise ValueError('炼制尚未完成。')
            give(db,p,job['type'],bound=True)
            reply=text_notice('已取出'+CATALOG['items'][str(job['type'])]['name']+'。')
            job={}
        save(db,p.cid,KEY,job)
        return game.defer_packets(lambda:(reply,*p.attribute_packets(),*p.item_packets()))
