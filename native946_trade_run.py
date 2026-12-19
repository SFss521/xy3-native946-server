"""Daily seven-city merchant route using the 946 NPCs and a separate note balance."""
from random import Random
from secrets import randbelow
from time import time

from native946_codec import packet, text_notice
from native946_liveness import day_start, score, total
from native946_map import load_map
from native946_navigation import npc_auto_trace, task_trace_title
from native946_role_systems import day, save, state
from native946_world import world

KEY = 'trade_run_daily'
QID = 94008271
GIVER = (2001,8271)
# The 946 NPC roster identifies the seven locations. Merchandise and prices
# below are local rules, as are the opening note balance and cash reward.
MARKETS = {
    GIVER: ('长安织锦',500), (2007,8272): ('大唐陶器',460),
    (2006,8273): ('阳关铁器',560), (2027,8274): ('大唐东茶叶',510),
    (2419,8275): ('南海贝饰',420), (2041,8276): ('宝象国香料',550),
    (2017,8277): ('广寒桂酿',480),
}
LOCATIONS = tuple(MARKETS)
START_NOTES, GOAL_NOTES, REWARD_CASH = 10_000,16_000,5_000
REQUIRED_LIVENESS = 240
REQUIRED_GRADE = 10140
MARKET_STOCK = 20
PACKS = (1,5,10)


def progress(db,cid):
    today = day()
    saved = state(db,cid,KEY,{})
    return saved if saved.get('day') == today else dict(day=today,status='available')


def details(saved):
    if not saved or saved['status'] != 'active' or saved['day'] != day():
        return None
    scene,nid = GIVER
    npc = world().npc(scene,nid)
    x,y = load_map(scene).nearest_walkable(npc['x']//20,npc['y']//20)
    text = (f'银票已达到{GOAL_NOTES}，请回钱多多处领奖。' if saved['notes'] >= GOAL_NOTES else
            f'银票{saved["notes"]}/{GOAL_NOTES}，在七城商人处买卖货物。')
    return dict(title='跑商任务',text=text,description='在七城交易，达到银票目标后回钱多多处结算。',
                scene=scene,x=x,y=y,npc=nid)


def append_records(saved,trace,listing):
    if row := details(saved):
        title = task_trace_title('日常',row['title'])
        trace.append(dict(id=QID,title=title,txt=row['text'],scene=row['scene'],x=row['x'],y=row['y'],tracetime=0))
        listing['其他'][QID] = dict(n=title,t=row['text'],d=row['description'],tr=1,scene_id=row['scene'],
                                  x=row['x'],y=row['y'],npc_id=row['npc'],auto_path=1)


def rumor(window):
    rng = Random(f'946-trade-rumor:{window//6}')
    if rng.randrange(3):
        return None
    market, item = rng.sample(range(len(LOCATIONS)),2)
    return market,item,rng.choice((50,150))


def prices(saved,market,item,window):
    _,base = MARKETS[LOCATIONS[item]]
    spread = Random(f'946-trade-price:{window}:{market}:{item}').randint(-20,20)
    buy = base + spread
    sell = (base*16)//10 + spread
    effect = rumor(window)
    if effect and effect[:2] == (market,item) and saved.get('rumor_window') != window//6:
        sell = sell*effect[2]//100
    return buy,sell


def button(label,op,**values):
    return label,dict(kind=KEY,op=op,**values)


def dialog(services,nid,text,choices):
    game = services.g
    game.dialog_actions = [dict(action,nid=nid) for _,action in choices]
    return game.menu(text,[label for label,_ in choices],0x61400000+randbelow(0x100000),speaker=nid)


def board(services,nid,where,saved):
    if saved['status'] != 'active':
        from native946_daily_contracts import money_choice
        with services.p.transaction(write=False) as db:
            escorted=money_choice(db,services.p.cid)=='escort'
        if escorted:
            return dialog(services,nid,'今天已选择保镖，明天可重新选择。',[button('查看七城商人','routes')])
        choices = ([button('领取跑商任务','take')] if where == GIVER and saved['status']=='available' else [])
        text = ('今日跑商奖励已结算。' if saved['status']=='completed' else
                '钱多多办理跑商。单人飞升140级且今日活跃度达到240可领取。')
        return dialog(services,nid,text,[*choices,button('查看七城商人','routes')])
    window = int(time())//300
    market = LOCATIONS.index(where)
    notes = saved['notes']
    specialty,_ = MARKETS[where]
    used = saved['purchases'].get(str(market),0) if saved.get('window')==window else 0
    stock = MARKET_STOCK-used
    buy,_ = prices(saved,market,market,window)
    choices = [button(f'购入{specialty}×{size}（{buy*size}银票）','buy',item=market,size=size,window=window)
               for size in PACKS if size <= stock and size*buy <= notes]
    held = []
    for item,quantity in saved['goods'].items():
        item = int(item)
        if not quantity:
            continue
        name,_ = MARKETS[LOCATIONS[item]]
        held.append(f'{name}×{quantity}')
        if item != market:
            _,sell = prices(saved,market,item,window)
            choices.append(button(f'卖出{name}×{quantity}（每份{sell}银票）',
                                  'sell',item=item,size=quantity,window=window))
    choices.append(button('查看七城商人','routes'))
    if where == GIVER:
        if notes >= GOAL_NOTES:
            choices.append(button(f'完成跑商并领取{REWARD_CASH}两','claim'))
        choices.append(button('放弃本次跑商','cancel'))
    text = (f'银票{notes}/{GOAL_NOTES}，携带{"、".join(held) or "无"}。'
            f'#r{specialty}库存{stock}，每份{buy}银票，每五分钟刷新。')
    effect = rumor(window)
    if effect and effect[0]==market and saved.get('rumor_window') != window//6:
        affected = MARKETS[LOCATIONS[effect[1]]][0]
        text += f'#r市井传言影响{affected}售价，本半小时仅第一次成交按传言报价。'
    return dialog(services,nid,text,choices)


def menu(services,npc):
    where = npc['scene_id'],npc['npc_id']
    if where not in MARKETS:
        return None
    with services.p.transaction(write=False) as db:
        saved = progress(db,services.p.cid)
    return board(services,npc['npc_id'],where,saved)


def execute(services,nid,action):
    from native946_training import grade_number, state as cultivation

    game,p = services.g,services.p
    where = services.validate(nid)['scene_id'],nid
    if where not in MARKETS:
        raise ValueError('请向跑商商人办理。')
    op = action['op']
    if op == 'routes':
        choices = [(button(f'{world().scene(scene)["scene_name"]}·{world().npc(scene,shop)["name"]}',
                           'trace',place=(scene,shop))) for scene,shop in LOCATIONS]
        return dialog(services,nid,'选择下一站商人。',choices)
    if op == 'trace':
        scene,shop = action['place']
        if (scene,shop) not in MARKETS:
            raise ValueError('未找到跑商商人。')
        npc = world().npc(scene,shop)
        x,y = load_map(scene).nearest_walkable(npc['x']//20,npc['y']//20)
        return packet(1183,['string'],['dlg_npc_chat']),npc_auto_trace(scene,x,y,shop,npc['name'])
    with p.transaction() as db:
        if game.party_service.team(p.cid,db):
            raise ValueError('跑商请以单人办理。')
        saved = progress(db,p.cid)
        if op == 'take':
            level = db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            if (where != GIVER or saved['status'] != 'available'
                    or grade_number({'level':level},cultivation(db,p.cid)) < REQUIRED_GRADE
                    or total(score(db,p.cid,day_start())) < REQUIRED_LIVENESS):
                raise ValueError('跑商需要飞升140级、当日240活跃度，且今日尚未完成。')
            from native946_daily_contracts import choose_money
            choose_money(db,p.cid,'trade')
            saved.update(status='active',notes=START_NOTES,goods={},purchases={})
        elif saved['status'] != 'active':
            raise ValueError('当前没有未完成的跑商任务。')
        elif op in ('buy','sell'):
            trade(saved, LOCATIONS.index(where), action)
        elif where == GIVER and op == 'claim' and saved['notes'] >= GOAL_NOTES:
            db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(REWARD_CASH,p.cid))
            saved = dict(day=saved['day'],status='completed')
        elif where == GIVER and op == 'cancel':
            from native946_daily_contracts import choose_money
            choose_money(db,p.cid,'trade')
            saved = dict(day=saved['day'],status='available')
        else:
            raise ValueError('当前阶段不能办理这项跑商操作。')
        save(db,p.cid,KEY,saved)
    if op == 'claim':
        notice = text_notice(f'跑商已完成，获得{REWARD_CASH}两现金。')
        return game.defer_packets(lambda:(packet(1183,['string'],['dlg_npc_chat']),
            packet(1966,['number'],[QID]),*p.task_packets(),*p.attribute_packets(),notice))
    next_board = board(services,nid,where,saved)
    if op == 'cancel':
        return game.defer_packets(lambda:(packet(1966,['number'],[QID]),*p.task_packets(),next_board))
    return game.defer_packets(lambda:(*p.task_packets(),next_board))


def cancel(game):
    p = game.progression
    if game.battle:
        raise ValueError('请先结束战斗再放弃跑商。')
    with p.transaction() as db:
        saved = progress(db,p.cid)
        if saved['status'] != 'active':
            raise ValueError('当前没有可放弃的跑商任务。')
        save(db,p.cid,KEY,dict(day=saved['day'],status='available'))
    return game.defer_packets(lambda:(packet(1966,['number'],[QID]),*p.task_packets()))


def trade(saved,market,action):
    item,size = action['item'],action['size']
    window = int(time())//300
    if action['window'] != window:
        raise ValueError('商人价格已刷新，请重新交谈查看报价。')
    if not 0 <= item < len(LOCATIONS) or size <= 0:
        raise ValueError('跑商商品或数量无效。')
    if saved.get('window') != window:
        saved.update(window=window,purchases={})
    key = str(item)
    buy,sell = prices(saved,market,item,window)
    if action['op'] == 'buy':
        used = saved['purchases'].get(key,0)
        if item != market or size not in PACKS or used+size > MARKET_STOCK or saved['notes'] < size*buy:
            raise ValueError('银票、库存或购入数量不符合当前报价。')
        saved['notes'] -= size*buy
        saved['purchases'][key] = used+size
        saved['goods'][key] = saved['goods'].get(key,0)+size
    else:
        if item == market or saved['goods'].get(key,0) < size:
            raise ValueError('此处不收这项本地货物，或随身货量不足。')
        saved['notes'] += size*sell
        saved['goods'][key] -= size
        effect = rumor(window)
        if effect and effect[:2]==(market,item):
            saved['rumor_window'] = window//6
