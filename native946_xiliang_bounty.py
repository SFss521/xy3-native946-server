"""Team bounty missions at the 946 Xiliang supply officer."""
from datetime import timedelta
from secrets import choice, randbelow, token_hex
from time import time

from native946_codec import packet
from native946_daily_contracts import detail, encounter, entry, location, menu, near, progress_packet
from native946_liveness import balances, day_start
from native946_map import load_map
from native946_role_systems import day, save, state

KEY = 'xiliang_bounty'
GIVER = (2236,5529)
QID = 94005529
BASE = 8995520
CHART = 8713
LIMIT = 10
NAMES = dict(rescue='营救商人',escort='护送商队',fraud='严查假冒',thief='智擒飞贼',lair='雷霆扫穴')
CELLS = ((2235,91,124),(2235,115,120),(2235,138,126))
LAIR = (2238,29,45)
PASSWORDS = ('黄沙尽处见青竹','一轮明月照西梁','清风入帐客方来')
# Local cash and deposit table. The published hidden mission award is 100,000.
DEPOSIT = 5000
REWARDS = dict(rescue=8000,escort=8500,fraud=7000,thief=9000,lair=100000)


def progress(db,cid):
    saved=state(db,cid,KEY,{})
    if saved.get('day')!=day():
        saved.update(day=day(),completed=0)
    return saved


def daily_limit(db,cid):
    return LIMIT+balances(db,cid)['bounty']


def current(db,cid,*,expired=False):
    saved=progress(db,cid)
    if not (link:=saved.get('link')):
        return None
    task=progress(db,link['leader']).get('task')
    if not task or link['token']!=task['token'] or (not expired and task['expires']<=time()):
        return None
    return task


def actor(task,index=0):
    scene,x,y=LAIR if task['branch']=='lair' else CELLS[index]
    x,y=load_map(scene).nearest_walkable(x,y)
    name = (f'路过的商队·{index+1}' if task['branch']=='fraud' else
            dict(rescue='被围困的商人',escort='待护送的商队',thief='西梁飞贼',lair='琵琶洞贼首')[task['branch']])
    return scene,x,y,BASE+index,name


def actors(task):
    if not task or task['phase'] not in ('search','meet'):
        return ()
    return tuple(actor(task,i) for i in range(3 if task['branch']=='fraud' else 1))


def point(task):
    return location(GIVER) if task['phase'] in ('ready','escort') else actor(task)


def details(task):
    if not task or task['expires']<=time():
        return None
    title='西梁赏金·'+NAMES[task['branch']]
    if task['phase']=='ready':
        text='已完成委托，返回西梁物资官领取赏金。'
    elif task['phase']=='escort':
        text=f'护送商队返回物资官。已击退{task["wins"]}/{task["planned"]}次劫道。'
    elif task['branch']=='fraud':
        text='前往西梁野外，核对三支商队的口令，找出假冒商队。'
    else:
        text=f'在时限内前往{actor(task)[4]}所在处。'
    return detail(title,text,'本次赏金仅向领取时的原队成员结算。',point(task))


def members(game,db,task=None):
    from native946_training import grade_number, state as cultivation

    cid=game.progression.cid
    team=game.party_service.team(cid,db)
    if not team or team['leader_id']!=cid or len(team['members'])<3:
        raise ValueError('请由至少三名飞升140级的角色组队，队长办理西梁赏金。')
    roster=[row['character_id'] for row in team['members']]
    if task and (team['id']!=task['team'] or set(roster)!=set(task['members'])):
        raise ValueError('赏金需要原队成员，或由领取队长放弃。')
    games=game.party_service.participants(game)
    if {g.progression.cid for g in games}!=set(roster):
        raise ValueError('西梁赏金需要全队在线并在队长身边。')
    for row in team['members']:
        if grade_number(row,cultivation(db,row['character_id']))<10140:
            raise ValueError('赏金队伍每位成员均须飞升140级。')
    return team,roster,games


def resolve(db,task,success,*,leader_cancel=False):
    from native946_player_market import cash

    for cid in task['members']:
        saved=progress(db,cid)
        if saved.get('link',{}).get('token')!=task['token']:
            continue
        saved.pop('link',None)
        saved.pop('task',None)
        if success or leader_cancel and cid!=task['leader']:
            refund=task['deposit']
            if success:
                refund+=REWARDS[task['branch']]
                saved['completed']+=1
                if task['branch']!='lair':
                    saved['ordinary']=saved.get('ordinary',0)+1
                    if saved['ordinary']%4==0:
                        # Local renewable source for the 946 hidden-mission prerequisite.
                        saved['charts_due']=saved.get('charts_due',0)+1
            if refund:
                cash(db,cid,refund)
        save(db,cid,KEY,saved)


def expire(db,cid):
    task=current(db,cid,expired=True)
    if task and task['expires']<=time():
        resolve(db,task,False,leader_cancel=True)
    return current(db,cid)


def look(game,nid):
    c=game.character
    where=c['map_id'],nid
    if where!=GIVER and not BASE<=nid<BASE+3:
        return None
    p=game.progression
    with p.transaction(write=False) as db:
        saved=progress(db,p.cid)
        task=current(db,p.cid)
        limit=daily_limit(db,p.cid) if where==GIVER else LIMIT
    if where==GIVER:
        seen=saved.get('completed',0)
        if not task:
            choices=[entry('领取西梁赏金','take'),entry('凭琵琶洞机关图领取雷霆扫穴','lair')]
            if saved.get('charts_due',0):
                choices.append(entry('领取琵琶洞机关图','chart'))
            return menu(game,nid,KEY,f'今日已完成{seen}/{limit}次。飞升140级，至少三人，普通赏金每人押金{DEPOSIT}两。',choices)
        if p.cid!=task['leader']:
            return menu(game,nid,KEY,'当前有赏金任务，请原队长办理。',[])
        choices=[entry('前往任务地点','trace'),entry('放弃西梁赏金','cancel')]
        if task['phase']=='ready' or task['phase']=='escort' and task['wins']>=task['planned']:
            choices.insert(0,entry('交付西梁赏金并领奖','claim'))
        elif task['phase']=='escort':
            choices.insert(0,entry('迎击追来的劫道者','fight'))
        return menu(game,nid,KEY,details(task)['text'],choices)
    if not task or p.cid!=task['leader']:
        return None
    entry_point=next((node for node in actors(task) if node[3]==nid and near(game,node)),None)
    if not entry_point:
        return None
    branch=task['branch']
    if branch=='escort':
        return menu(game,nid,KEY,'商队已在此等候。请保护商队回到集市。',[entry('护送商队返回集市','meet')])
    if branch=='fraud':
        index=nid-BASE
        return menu(game,nid,KEY,'商队口令：'+task['answers'][index],[entry('按假冒商队处理','accuse')])
    return menu(game,nid,KEY,NAMES[branch],[entry('迎战','fight')])


def scene_nodes(game):
    if game.character['map_id'] not in (2235,2238):
        return {}
    with game.progression.transaction(write=False) as db:
        task=current(db,game.progression.cid)
    return {nid:dict(id=nid,name=name,title='西梁赏金',type=2403,x=x*20,y=y*20,class_type=1,dir=4,layer=1,member_click=1)
            for scene,x,y,nid,name in actors(task) if game.character['map_id']==scene}


def publish(game,roster,text,*,close=True):
    output=progress_packet(game,text=text,removed=QID,close=close)
    for cid in roster:
        other=game.party_service.online(cid)
        if other and other is not game:
            other.progression._cached_snapshot=None
            game.party_service.enqueue(other,*progress_packet(other,text=text,removed=QID))
    return output


def execute(game,nid,action):
    from native946_inventory_features import owned
    from native946_player_market import cash
    from native946_mall_uses import consume
    from native946_navigation import npc_auto_trace

    p=game.progression
    op=action['op']
    if game.battle:
        raise ValueError('请先结束战斗。')
    at_giver=nid==GIVER[1] and near(game,location(GIVER))
    text=''
    if op=='chart':
        from native946_inventory_features import give
        with p.transaction() as db:
            saved=progress(db,p.cid)
            if not at_giver or not saved.get('charts_due',0):
                raise ValueError('当前没有可领取的琵琶洞机关图。')
            give(db,p,CHART)
            saved['charts_due']-=1
            save(db,p.cid,KEY,saved)
        return progress_packet(game,text='已领取琵琶洞机关图。',close=True)
    with p.transaction() as db:
        task=expire(db,p.cid)
        if op in ('take','lair'):
            if not at_giver or task:
                raise ValueError('请先完成或放弃本队赏金。')
            team,roster,_=members(game,db)
            for cid in roster:
                if expire(db,cid) or progress(db,cid).get('completed',0)>=daily_limit(db,cid):
                    raise ValueError('队伍有人已有任务或达到今日赏金次数。')
            branch='lair' if op=='lair' else choice(tuple(NAMES)[:4])
            deposit=0 if branch=='lair' else DEPOSIT
            if branch=='lair':
                from native946_mall_bags import pages
                chart=next((row for row in db.execute('SELECT id,page FROM inventory WHERE character_id=? AND type=? ORDER BY id',
                                                      (p.cid,CHART)) if row['page'] in pages(db,p.cid)),None)
                if not chart:
                    raise ValueError('队长需要一张琵琶洞机关图。')
                consume(db,owned(db,p.cid,chart['id']))
            expires=min(int(time())+(600 if branch=='rescue' else 1800),
                        int((day_start()+timedelta(days=1)).timestamp()))
            task=dict(leader=p.cid,team=team['id'],members=roster,token=token_hex(12),
                      branch=branch,expires=expires,deposit=deposit,phase='meet' if branch=='escort' else 'search',
                      planned=randbelow(3)+1,wins=0)
            if branch=='fraud':
                index=randbelow(3)
                normal=choice(PASSWORDS)
                task['wrong']=index
                task['answers']=[normal]*3
                task['answers'][index]=choice(tuple(word for word in PASSWORDS if word!=normal))
                text=f'本队口令：{normal}。找出答错口令的商队。'
            link=dict(leader=p.cid,token=task['token'])
            for cid in roster:
                if deposit:
                    cash(db,cid,-deposit)
                saved=progress(db,cid)
                saved['link']=link
                if cid==p.cid:
                    saved['task']=task
                save(db,cid,KEY,saved)
        elif not task or p.cid!=task['leader']:
            raise ValueError('没有本队队长可办理的赏金。')
        elif op=='cancel' and at_giver:
            resolve(db,task,False,leader_cancel=True)
            text='已放弃赏金，队长押金扣除，其他原队成员押金已退。'
        else:
            _,roster,games=members(game,db,task)
            if op=='trace' and at_giver:
                return packet(1183,['string'],['dlg_npc_chat']),npc_auto_trace(*point(task))
            if op=='claim' and at_giver and (task['phase']=='ready' or
                 task['phase']=='escort' and task['wins']>=task['planned']):
                resolve(db,task,True)
                text=f'{NAMES[task["branch"]]}已完成，原队每人获得{REWARDS[task["branch"]]}两赏金。'
            elif op=='meet' and task['branch']=='escort' and task['phase']=='meet' and nid==BASE and near(game,actor(task)):
                task['phase']='escort'
                saved=progress(db,p.cid)
                saved['task']=task
                save(db,p.cid,KEY,saved)
            elif at_giver and op=='fight' and task['phase']=='escort' and task['wins']<task['planned']:
                return start(game,task,games)
            elif op in ('accuse','fight') and any(nid==node[3] and near(game,node) for node in actors(task)):
                if task['branch']=='fraud' and nid-BASE!=task['wrong']:
                    resolve(db,task,False,leader_cancel=True)
                    text='误判了商队，赏金失败。队长损失押金，其余成员押金已退。'
                    op='failed'
                else:
                    return start(game,task,games)
            else:
                raise ValueError('请到赏金所指地点完成当前阶段。')
    for cid in task['members']:
        if other:=game.party_service.online(cid):
            other.progression._cached_snapshot=None
    if op in ('claim','cancel','failed'):
        return game.defer_packets(lambda:publish(game,task['members'],text))
    return game.defer_packets(lambda:publish_active(game,task,text))


def publish_active(game,task,text):
    output=progress_packet(game,point(task),text,close=True)
    for cid in task['members']:
        other=game.party_service.online(cid)
        if other and other is not game:
            game.party_service.enqueue(other,*progress_packet(other,point(task),text))
    return output


def start(game,task,games):
    branch=task['branch']
    protected=(2403,'待护送的商人') if branch in ('rescue','escort') else None
    level=165 if branch=='lair' else 140
    enemies=[(3129,'西梁飞贼' if branch=='thief' else '西梁盗匪头目',0),
             (3148,'拦路盗匪',0),(3128,'盗匪弩手',0)]
    if branch=='lair':
        enemies.extend(((3243,'琵琶洞妖将',0),(3045,'洞中妖兵',0)))
    def finish(db,victory):
        row=current(db,task['leader'],expired=True)
        if row is None or row['token']!=task['token']:
            return '本次赏金已经失效。'
        if not victory or row['expires']<=time():
            resolve(db,row,False,leader_cancel=True)
            return '西梁赏金挑战失败或超时，队长押金扣除，其他原队成员押金已退。'
        if branch=='escort':
            row['wins']+=1
        else:
            row['phase']='ready'
        saved=progress(db,task['leader'])
        saved['task']=row
        save(db,task['leader'],KEY,saved)
        return '阻拦者已击败，请按任务提示继续并回西梁物资官处结算。'
    return encounter(game,games,NAMES[branch],level,enemies,finish,
                     protected=protected,fugitive=branch=='thief')


def cancel(game):
    p=game.progression
    if game.battle:
        raise ValueError('请先结束赏金战斗。')
    with p.transaction() as db:
        task=current(db,p.cid,expired=True)
        if not task or task['leader']!=p.cid:
            raise ValueError('只有本次赏金的领取队长可以放弃。')
        resolve(db,task,False,leader_cancel=True)
    return game.defer_packets(lambda:publish(game,task['members'],'已放弃赏金，其他原队成员的押金已退。'))


def moved(game,before,after):
    if after[0] not in (2235,2236) or before==after:
        return None
    with game.progression.transaction(write=False) as db:
        cid=game.progression.cid
        task=current(db,cid)
        if (not task or cid!=task['leader'] or task['phase']!='escort'
                or task['wins']>=task['planned']):
            return None
        try:
            _,_,games=members(game,db,task)
        except ValueError:
            return None
    marker=(task['token'],task['wins'])
    previous,steps=getattr(game,'_bounty_steps',(None,0))
    steps=(steps if previous==marker else 0)+max(abs(before[i]-after[i]) for i in (1,2))
    game._bounty_steps=marker,steps
    if steps>=8:
        return start(game,task,games)
    return None
