"""The 946 Changxin escort routes, with a local tariff and protected passengers."""
from datetime import timedelta
from secrets import token_hex
from time import time

from native946_daily_contracts import (
    choose_money, detail, encounter, entry, has_item, issue, location, menu,
    money_choice, near, progress_packet, remove,
)
from native946_liveness import SYSTEM as LIVENESS, balances, day_start
from native946_role_systems import day, save, state

KEY = 'escort_daily'
GIVER = (2001,1047)
QID = 94001047
LIMIT = 20
CARGO = 8126
# Number of rounds, deposit, payout, vitality, and two historical destinations.
TIERS = {
    40: (1200,1800,5,(2007,1303),(2007,1314)),
    80: (2400,3600,8,(2006,2507),(2008,2004)),
    120: (4000,6000,12,(2017,2992),(2064,1294)),
}
SCENES = frozenset(place[0] for row in TIERS.values() for place in row[3:])
PRIZE_EVERY = 10
LOCAL_MILESTONE_ITEM = 6029


def progress(db,cid):
    today=day()
    saved=state(db,cid,KEY,{})
    if saved.get('day')!=today:
        return dict(day=today,taken=0,finished=0,stale=saved.get('task'))
    return saved


def active(saved):
    task=saved.get('task')
    return task if task and task['expires']>time() else None


def details(saved):
    if not saved or saved.get('day')!=day() or not (task:=active(saved)):
        return None
    point=location(tuple(task['place']))
    title='保镖·护送行客' if task['passenger'] else '保镖·押运镖银'
    if task['defended']:
        text=f'劫镖强盗已击退，请向{point[4]}交付。'
    else:
        text=f'前往{point[4]}所在场景，途中击退劫镖强盗。'
    return detail(title,text,'半小时内将护送对象交到收货人处。成功退还押金并发放酬金。',point)


def look(game,npc):
    where=npc['scene_id'],npc['npc_id']
    if where!=GIVER and where[0] not in SCENES:
        return None
    p=game.progression
    with p.transaction(write=False) as db:
        saved=progress(db,p.cid)
        task=active(saved)
        if where==GIVER:
            today=balances(db,p.cid)
            selected=money_choice(db,p.cid)
    if where==GIVER:
        if task:
            return menu(game,npc['npc_id'],KEY,details(saved)['text'],
                        [entry('前往交镖地点','trace'),entry('放弃保镖','cancel')])
        choices=[]
        if selected!='trade' and saved['taken'] < LIMIT+today['escort']:
            for tier,(deposit,payout,energy,*_) in TIERS.items():
                choices.append(entry(f'{tier}级保镖（押金{deposit}两，活力{energy}，酬金{payout}两）',
                                     'take',tier=tier))
        text=f'今日已领{saved["taken"]}/{LIMIT+today["escort"]}次，完成{saved["finished"]}次。'
        text += ('今天已选择跑商。' if selected=='trade' else
                 '领取即选择今天的保镖路线。半小时内交镖，失败或放弃损失押金。')
        return menu(game,npc['npc_id'],KEY,text,choices)
    if task and tuple(task['place'])==where:
        op='claim' if task['defended'] else 'fight'
        label='交付保镖并领取酬金' if task['defended'] else '抵挡劫镖强盗'
        return menu(game,npc['npc_id'],KEY,details(saved)['text'],[entry(label,op)])
    return None


def cleanup(db,cid,saved):
    for key in ('task','stale'):
        task=saved.pop(key,None)
        if task:
            remove(db,cid,task)


def execute(services,nid,action):
    from native946_inventory_features import give
    from native946_player_market import cash

    game,p=services.g,services.p
    where=services.validate(nid)['scene_id'],nid
    op=action['op']
    with p.transaction() as db:
        saved=progress(db,p.cid)
        task=active(saved)
        group=game.party_service.team(p.cid,db)
        if group and group['leader_id']!=p.cid:
            raise ValueError('队伍保镖由接镖的队长办理。')
        if op=='take':
            tier=action['tier']
            if where!=GIVER or tier not in TIERS or task:
                raise ValueError('请向赛天威领取新的保镖。')
            level=db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            meter=balances(db,p.cid)
            deposit,payout,energy,*targets=TIERS[tier]
            if level<tier or saved['taken']>=LIMIT+meter['escort'] or meter['energy']<energy:
                raise ValueError('等级、活力或今日剩余保镖次数不足。')
            choose_money(db,p.cid,'escort')
            cleanup(db,p.cid,saved)
            cash(db,p.cid,-deposit)
            meter['energy']-=energy
            save(db,p.cid,LIVENESS,meter)
            midnight=int((day_start()+timedelta(days=1)).timestamp())
            passenger=bool(saved['taken']%2)
            task=dict(token=token_hex(12),expires=min(int(time())+1800,midnight),tier=tier,
                      deposit=deposit,payout=payout,place=list(targets[saved['taken']%len(targets)]),
                      passenger=passenger,defended=False)
            if not passenger:
                task['item']=issue(db,p,CARGO,task['expires'])
            saved['task']=task
            saved['taken']+=1
        elif not task:
            raise ValueError('没有有效的保镖任务。')
        elif op=='trace' and where==GIVER:
            return progress_packet(game,location(tuple(task['place'])))
        elif op=='fight' and where==tuple(task['place']) and not task['defended']:
            return start(game,task)
        elif op=='claim' and where==tuple(task['place']) and task['defended']:
            if not task['passenger'] and not has_item(db,p.cid,task):
                raise ValueError('请把本次镖银带在可用背包中。')
            cash(db,p.cid,task['deposit']+task['payout'])
            cleanup(db,p.cid,saved)
            saved['finished']+=1
            if saved['finished']%PRIZE_EVERY==0:
                give(db,p,LOCAL_MILESTONE_ITEM)
        elif op=='cancel' and where==GIVER:
            cleanup(db,p.cid,saved)
        else:
            raise ValueError('当前环节不能办理此项保镖操作。')
        save(db,p.cid,KEY,saved)
    if op=='take':
        message='已领保镖，请前往交镖地点，途中防备劫镖。'
        return progress_packet(game,location(tuple(task['place'])),message,close=True)
    message=(f'交镖成功，退还{task["deposit"]}两押金，获得{task["payout"]}两酬金。'
             if op=='claim' else '已放弃本次保镖。')
    return progress_packet(game,text=message,removed=QID,close=True)


def start(game,task):
    games=game.party_service.participants(game)
    if not games or game.battle:
        raise ValueError('队长须到场且当前不能处于战斗中。')
    def finish(db,victory):
        cid=game.progression.cid
        saved=progress(db,cid)
        current=active(saved)
        if current is None or current['token']!=task['token']:
            return '本次保镖已超时或失效。'
        if victory:
            current['defended']=True
        else:
            cleanup(db,cid,saved)
        save(db,cid,KEY,saved)
        return '强盗已击退，请向收货人交镖。' if victory else '护送失败，押金不退。'
    return encounter(game,games,'劫镖强盗',task['tier'],[(3148,'劫镖强盗',0),(3129,'劫镖头目',0)],
                     finish,protected=(2403,'待护送行客') if task['passenger'] else None)


def moved(game,before,after):
    if after[0] not in SCENES or before==after:
        return None
    with game.progression.transaction(write=False) as db:
        task=active(progress(db,game.progression.cid))
    if not task or task['defended'] or not near(game,location(tuple(task['place'])),24):
        return None
    if not game.party_service.participants(game):
        return None
    return start(game,task)


def fail_on_defeat(db,game):
    cid=game.progression.cid
    saved=progress(db,cid)
    if active(saved):
        cleanup(db,cid,saved)
        save(db,cid,KEY,saved)
        return True
    return False


def require_flight_available(game):
    with game.progression.transaction(write=False) as db:
        if active(progress(db,game.progression.cid)):
            raise ValueError('保镖途中不能使用飞行，请沿道路前往交镖地点。')


def cancel(game):
    p=game.progression
    if game.battle:
        raise ValueError('请先结束当前劫镖战斗。')
    with p.transaction() as db:
        saved=progress(db,p.cid)
        if not (saved.get('task') or saved.get('stale')):
            raise ValueError('当前没有可放弃的保镖。')
        cleanup(db,p.cid,saved)
        save(db,p.cid,KEY,saved)
    return progress_packet(game,text='已放弃保镖，押金不退。',removed=QID)
