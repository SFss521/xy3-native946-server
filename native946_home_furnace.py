"""The four 946 household furnaces, fixed recipes and eight-slot random crucible."""
from collections import Counter
import json
from pathlib import Path
from secrets import choice,randbelow
from time import time
from native946_codec import packet,text_notice
from native946_role_systems import grade,save,state

CATALOG=json.loads(Path(__file__).with_name('native946_home_furnace_data.json').read_text('utf8'))
RULE=CATALOG['local_rules']
RECIPES={r['product_type']:r for r in CATALOG['recipes']}
BOOKS={r['extra_recipe']:r['product_type'] for r in RECIPES.values() if r['extra_recipe']}
SLOTS={int(k):v for k,v in CATALOG['slot_sizes'].items()}
NAMES=('青铜炉','紫金炉','五羊开泰炉','三昧真火炉')
MODELS=(4392,4393,4394,4395)
GEMS=tuple(range(45814,45819))
KEY='home_furnace'
NPC=915003
MUTATIONS={1898,1900,1901,1902}


def profile(db,cid):
    return state(db,cid,KEY,dict(grade=1,practice=0,charge=0,learned=[],job=None))


def spot(game):
    return game.grid.nearest_walkable(46,38)


def entity(game,db,owner):
    x,y=spot(game)
    level=profile(db,owner)['grade']-1
    return packet(1589,['oci_npc'],[dict(id=NPC,name=NAMES[level],type=MODELS[level],x=x*20,y=y*20,
                                        dir=4,layer=1,class_type=1,member_click=1)])


def nearby(game,db):
    from native946_garden import yard_owner
    yard_owner(db,game,mine=True)
    x,y=spot(game)
    if max(abs(x-game.character['x']),abs(y-game.character['y']))>12:
        raise ValueError('请走近自家庭院内的炼丹炉。')


def numbers(mid,*args):
    return packet(mid,['number']*len(args),args)


def menu(game):
    p=game.progression
    with p.transaction(write=False) as db:
        nearby(game,db)
        data=profile(db,p.cid)
        name=NAMES[data['grade']-1]
        game.dialog_actions=[dict(kind='home_furnace',op='open')]
        return game.menu(f'{name}。本服定向炼制每份用三种材料各一件，消耗炉方等级两倍的精力和灵气。甘草一株可补10灵气。固火凝丹每次1000两、5精力、10灵气，最多八个卦位。产物均为绑定。',['开炉炼丹'],NPC)


def command(game,op,charge=None):
    from native946_mount_growth import pay_items
    p=game.progression
    with p.transaction(write=op=='charge') as db:
        nearby(game,db)
        data=profile(db,p.cid)
        if op=='open':
            return (packet(1892,['number','byte'],[data['grade'],1]),)
        if op!='charge' or charge!=data['charge']:
            raise ValueError('炉内灵气已变，请重新查看。')
        if data['charge']>=RULE['max_charge']:
            raise ValueError('炉内灵气已满。')
        pay_items(db,p.cid,[(RULE['fuel'],1)])
        data['charge']=min(RULE['max_charge'],data['charge']+RULE['charge'])
        save(db,p.cid,KEY,data)
        return game.defer_packets(lambda:(*p.item_packets(),numbers(1891,data['charge']),text_notice(f"炉内现有{data['charge']}灵气。")))


def panel(db,p,data,mode,now):
    from native946_role_battle import current_vim
    job=data['job'];level=data['grade']
    if job and job['mode']==mode:
        duration=job['ready']-job['start']
        elapsed=max(0,min(duration,now-job['start']))
        if mode=='fix':
            return packet(1887,['number']*4+['byte'],[level,job['count'],duration,elapsed,int(elapsed==duration)])
        return packet(1888,['number','number','byte'],[duration,elapsed,int(elapsed==duration)])
    if mode=='fix':
        return packet(1889,['number','byte'],[level,int(not job)])
    cash=db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
    vim=current_vim(state(db,p.cid,'tianji'),now)
    return packet(1890,['number']*6+['byte'],[RULE['random_cash'],cash,RULE['random_vim'],vim,RULE['random_charge'],data['charge'],int(not job)])


def recipe(data,kind):
    r=RECIPES.get(kind)
    if not r or r['level']>data['grade'] or (r['extra_recipe'] and kind not in data['learned']):
        raise ValueError('炉等级或已掌握的秘方不满足要求。')
    return r


def learn(game,target,iid):
    from native946_community import owned
    from native946_inventory_features import consume
    p=game.progression
    if target not in (0,p.cid):raise ValueError('秘籍只能本人使用。')
    with p.transaction() as db:
        if not owned(db,p.cid) or grade(db,p.cid)<2120:raise ValueError('炼丹炉秘籍需要二转120级以及已入住的人间房屋。')
        kind=BOOKS[consume(db,p.cid,iid)['type']]
        data=profile(db,p.cid)
        if kind in data['learned']:raise ValueError('已经学过这张丹方。')
        data['learned'].append(kind);save(db,p.cid,KEY,data)
        return game.defer_packets(lambda:(*p.item_packets(),packet(1883,[('array','number')],[data['learned']]),text_notice('已经学会该丹方。')))


def upgrade_cost(level):
    return (level*RULE['upgrade_practice_per_level'],level*RULE['upgrade_cash_per_level']) if level<len(NAMES) else (0,0)


def inspect_slots(db,p,rows):
    from native946_inventory_features import owned
    if len(rows)>8:raise ValueError('炼丹炉最多有八个卦位。')
    counts=Counter()
    points=0
    for count,iid in rows:
        item=owned(db,p.cid,iid)
        size=SLOTS.get(item['type'])
        if size is None or size!=count:raise ValueError('卦位材料或每格数量与原版配方表不符。')
        counts[iid]+=count
        if counts[iid]>item['amount']:raise ValueError('背包中的材料数量不足。')
        points+=max(1,10//size)
    return counts,points


def consume_energy(db,p,data,vim,charge,now):
    from native946_role_battle import current_vim
    energy=state(db,p.cid,'tianji')
    balance=current_vim(energy,now)
    if balance<vim or data['charge']<charge:raise ValueError('炉内灵气或人物精力不足。')
    energy.update(vim=balance-vim,vim_at=now)
    save(db,p.cid,'tianji',energy)
    data['charge']-=charge


def receive(game,mid,r):
    from native946_inventory_features import consume,give
    from native946_mount_growth import pay_items
    from native946_player_market import cash
    from native946_role_battle import current_vim
    p=game.progression;now=int(time())
    kind=r.integer() if mid in (1897,1900) else None
    count=r.integer() if mid==1900 else 1
    slots=[]
    if mid in (1895,1901):
        length=r.take(1)[0]
        if length>8:raise ValueError('炼丹炉最多有八个卦位。')
        slots=[(r.integer(),r.integer()) for _ in range(length)]
    r.finish()
    with p.transaction(write=mid in MUTATIONS) as db:
        nearby(game,db)
        data=profile(db,p.cid);level=data['grade']
        if mid==1894:
            game.dialog_actions=[dict(kind='home_furnace',op='charge',charge=data['charge'])]
            return game.menu(f"用一株甘草补10灵气，当前{data['charge']}/{RULE['max_charge']}。",['投入一株甘草'],NPC)
        if mid==1895:
            _,points=inspect_slots(db,p,slots)
            return numbers(1884,points)
        if mid==1896:
            return panel(db,p,data,'fix',now),packet(1883,[('array','number')],[data['learned']])
        if mid==1899:return panel(db,p,data,'random',now)
        if mid==1897:
            row=recipe(data,kind)
            materials=[dict(type=row[f'material{i}'],count=RULE['fix_per_ingredient']) for i in (1,2,3)]
            return packet(1886,[('fixed_array','pf_item',3)]+['number']*5,
                [materials,kind,row['level']*RULE['fix_charge_per_level'],data['charge'],row['level']*RULE['fix_vim_per_level'],current_vim(state(db,p.cid,'tianji'),now)])
        xp,fee=upgrade_cost(level)
        if mid==1903:
            gold=db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            game._furnace_level=level
            return numbers(1893,level,xp,data['practice'],fee,gold)
        if mid==1902:
            if not xp or data['practice']<xp or getattr(game,'_furnace_level',None)!=level or data['job']:
                raise ValueError('请在空炉时查看升级条件，达到熟练度后再升级。')
            cash(db,p.cid,-fee);data['practice']-=xp;data['grade']+=1
            save(db,p.cid,KEY,data);game._furnace_level=None
            def upgraded():
                with p.transaction(write=False) as rd:obj=entity(game,rd,p.cid)
                updates=(numbers(1604,NPC),obj)
                with game.party_service.lock:
                    for peer in game.party_service.games.values():
                        if peer is not game and peer.character['map_id']==game.character['map_id']:
                            game.party_service.enqueue(peer,*updates)
                return (*p.attribute_packets(),*updates,packet(1892,['number','byte'],[data['grade'],3]))
            return game.defer_packets(upgraded)
        if mid==1898:
            job=data['job']
            if not job or job['ready']>now:raise ValueError('炉中尚无可领取的产物。')
            give(db,p,job['product'],job['count'],bound=True)
            data['practice']+=job['count'];data['job']=None
            save(db,p.cid,KEY,data)
            idle=panel(db,p,data,job['mode'],now)
            return game.defer_packets(lambda:(*p.item_packets(),idle,text_notice(f"已取出{CATALOG['items'][str(job['product'])]['name']}×{job['count']}。")))
        if data['job']:raise ValueError('炉内已有一份炼制，请先取回产物。')
        if mid==1900:
            row=recipe(data,kind)
            if not 1<=count<=RULE['max_batch']:raise ValueError('单炉炼制数量为1到20份。')
            materials=Counter(row[f'material{i}'] for i in (1,2,3))
            pay_items(db,p.cid,[(k,v*count*RULE['fix_per_ingredient']) for k,v in materials.items()])
            scale=row['level']*count
            consume_energy(db,p,data,scale*RULE['fix_vim_per_level'],scale*RULE['fix_charge_per_level'],now)
            mode='fix';duration=RULE['seconds_per_level']*scale
        elif mid==1901:
            counts,points=inspect_slots(db,p,slots)
            if not counts:raise ValueError('请先放入至少一格炼丹材料。')
            for iid,qty in counts.items():consume(db,p.cid,iid,qty)
            cash(db,p.cid,-RULE['random_cash'])
            consume_energy(db,p,data,RULE['random_vim'],RULE['random_charge'],now)
            chance=RULE['random_gem_base_percent']+level*RULE['random_gem_percent_per_grade']+points//RULE['random_gem_points_per_percent']
            kind=choice(GEMS) if randbelow(100)<chance else choice([k for k,v in RECIPES.items() if v['level']==1 and 45000<=k<46000 and not v['extra_recipe']])
            mode='random';duration=RULE['seconds_random']
        else:raise ValueError('未知炼丹操作。')
        data['job']=dict(mode=mode,start=now,ready=now+duration,product=kind,count=count)
        save(db,p.cid,KEY,data)
        busy=panel(db,p,data,mode,now)
        return game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),packet(1885,[],[]),busy))
