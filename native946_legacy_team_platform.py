"""The original 18-task recruiting board, separate from the newer 4422 matcher."""
from dataclasses import dataclass
from time import monotonic,time
from native946_codec import number,packet,text_notice
from native946_login import MessageReader
from native946_role_systems import grade
from native946_story_comments import table_wire

# configs.wdf, info/info_team_platform_2_task_info.lua, in the shipped order.
TASKS={i:(name,level) for i,(name,level) in enumerate((
    ('全部任务',30),('星宿挑战',100),('降魔挑战',100),('天竺突围战',50),('节日活动',50),
    ('周末活动',50),('晚间活动',50),('海底镇魂',100),('强袭七星宫',100),('辟邪仪式',120),
    ('女儿国任务',130),('神器试炼',110),('秘境玩法',50),('大圣齐天路',120),('三界令',30),
    ('捉鬼玩法',90),('天庭任务',70),('探秘水帘洞',45)),1)}

@dataclass(frozen=True)
class Ad:
    cid:int
    team:int
    task:int
    minimum:int
    equipment:int
    expires:float

def board(service):
    if not hasattr(service,'legacy_team_ads'):
        service.legacy_team_ads={}
        service.legacy_team_waiters={}
    return service.legacy_team_ads,service.legacy_team_waiters

def registered(service,cid):
    ads,waiting=board(service)
    return bool((cid in ads and current(service,ads[cid])) or
                (cid in waiting and waiting[cid][2]>monotonic() and not service.team(cid)))

def check_task(db,cid,task):
    if task not in TASKS or grade(db,cid)<TASKS[task][1]:
        raise ValueError('请选择达到开放等级的组队目标。')

def current(service,ad):
    lead=service.online(ad.cid)
    team=service.team(ad.cid) if lead and ad.expires>monotonic() else None
    if not team or team['id']!=ad.team or team['leader_id']!=ad.cid or len(team['members'])>=5:
        service.legacy_team_ads.pop(ad.cid,None)
        return None
    return team

def underway(db,cid):
    return bool(db.execute("SELECT 1 FROM native_dungeon_runs WHERE character_id=? AND state='entered' AND reset_at>? LIMIT 1",(cid,int(time()))).fetchone())

def eligible(db,game,ad):
    from native946_fixed_recruit import blocked
    p=game.progression
    if blocked(db,p.cid,ad.cid) or grade(db,p.cid)<max(TASKS[ad.task][1],ad.minimum):return False
    if ad.equipment:
        from native946_equipment_score import equipped_total
        from native946_progression import GEAR
        return equipped_total(db,p.cid,p._snapshot(db),GEAR)>=ad.equipment
    return True

def panel(service,game,task,page):
    ads,waiting=board(service)
    cid=game.progression.cid
    if page<1:raise ValueError('队伍列表页码无效。')
    with game.progression.transaction(write=False) as db:
        check_task(db,cid,task)
        rows=[]
        for ad in sorted(ads.values(),key=lambda row:row.team):
            team=current(service,ad)
            if not team or task not in (1,ad.task):continue
            leader=service.online(ad.cid)
            from native946_mall_portraits import current as portrait
            rows.append(dict(Icon=portrait(db,ad.cid) or leader.character['role_id'],Grade=grade(db,ad.cid),
                LeaderName=leader.character['name'],TaskType=ad.task,TeamNum=len(team['members']),
                PlatformIdx=ad.team,IsHalfTeam=int(underway(db,ad.cid))))
    maximum=max(1,(len(rows)+4)//5)
    page=min(maximum,page)
    selected=rows[(page-1)*5:page*5]
    game.legacy_team_view={row['PlatformIdx'] for row in selected}
    return packet(3220,['number']*3+['string','number'],[task,page,maximum,table_wire(selected),
                  int(cid in ads or (cid in waiting and waiting[cid][2]>monotonic()))])

def match(service):
    ads,waiting=board(service)
    for who,(task,half,expiry) in list(waiting.items()):
        game=service.online(who)
        if not game or expiry<=monotonic() or service.team(who):
            waiting.pop(who,None)
            continue
        if game.battle:continue
        for ad in list(ads.values()):
            team=current(service,ad)
            if not team or task not in (1,ad.task) or any(service.battles.get(m['character_id']) for m in team['members']):continue
            with game.progression.transaction() as db:
                if not eligible(db,game,ad) or (not half and underway(db,ad.cid)):continue
                try:updated=service._join(db,team,who)
                except ValueError:continue
            waiting.pop(who,None)
            service.applications.pop((ad.cid,who),None)
            service.invitations.pop((ad.cid,who),None)
            full=len(updated['members'])==5
            if full:ads.pop(ad.cid,None)
            end=packet(3219,[],[])
            service.enqueue(game,end)
            if full:service.enqueue(service.online(ad.cid),end)
            service.publish(updated,extras=(packet(2026,['number','number'],[ad.cid,who]),))
            break

def shout(service,game):
    from native946_fixed_recruit import blocked
    from native946_guild_redpacks import CHAT_TYPES
    from native946_nice_ids import identity
    from native946_mall_portraits import current as portrait
    p=game.progression;cid=p.cid;team=service.team(cid);ads,_=board(service)
    if not team or team['leader_id']!=cid or len(team['members'])>=5:raise ValueError('请由未满员队伍的队长喊话。')
    if getattr(game,'legacy_team_shout_after',0)>monotonic():raise ValueError('请稍候再发送招募喊话。')
    ad=ads.get(cid)
    task=TASKS[ad.task][0] if ad and current(service,ad) else '本服组队'
    with p.transaction(write=False) as db:
        showid=identity(db,cid)['showid']
        msg=f'{task}招募队友，当前{len(team["members"])}/5人，队长{game.character["name"]}。'
        response=packet(95,CHAT_TYPES,[7,cid,game.character['name'],msg,'',int(time()),0,0,showid,
                   int(showid!=cid),0,0,0,0,portrait(db,cid) or game.character['role_id'],0,'','本服',0,'{}'])
        targets=[peer for who,peer in list(service.games.items()) if service.online(who) and not blocked(db,cid,who)]
    for peer in targets:service.enqueue(peer,response)
    game.legacy_team_shout_after=monotonic()+30
    return ()

def receive(service,game,mid,reader):
    ads,waiting=board(service);p=game.progression;cid=p.cid
    widths={3221:0,3222:0,3223:3,3224:2,3225:1,3226:3,3227:2,3229:0}
    args=[reader.integer() for _ in range(widths[mid])]
    reader.finish()
    if mid==3224:return panel(service,game,*args)
    if mid==3229:return shout(service,game)
    if mid in (3221,3222):
        removed=(ads if mid==3221 else waiting).pop(cid,None)
        if mid==3221 and removed and (team:=service.team(cid)):service.publish(team)
        return packet(3219,[],[])
    if game.battle:raise ValueError('请先结束战斗再操作组队平台。')
    team=service.team(cid)
    if mid==3225:
        ad=next((item for item in ads.values() if item.team==args[0]),None)
        if not ad or not current(service,ad) or args[0] not in getattr(game,'legacy_team_view',set()):
            raise ValueError('该队伍已变化，请刷新列表。')
        with p.transaction(write=False) as db:
            if not eligible(db,game,ad):raise ValueError('未达到该队伍的招募条件。')
        return service.receive(game,2042,MessageReader(number(ad.cid)))
    if cid in getattr(service,'match_entries',{}):raise ValueError('请先结束组队集结的匹配。')
    task=args[0]
    with p.transaction(write=False) as db:check_task(db,cid,task)
    if mid==3227:
        if team or args[1] not in (0,1):raise ValueError('请先以单人身份选择是否接受半路队。')
        waiting[cid]=(task,bool(args[1]),monotonic()+3600)
        service.enqueue(game,packet(3218,[],[]))
        match(service)
        return ()
    _,minimum,equipment=args
    if not 0<=minimum<=185 or not 0<=equipment<=99999999:raise ValueError('队员等级或装备分条件无效。')
    if team and team['leader_id']!=cid:raise ValueError('请由队长登记队伍。')
    if mid==3223 and (cid not in ads or not current(service,ads[cid])):raise ValueError('请先登记招募。')
    created=team is None
    if created:
        with p.transaction() as db:team=service._create(db,cid)
    service.stable(team)
    if len(team['members'])>=5:raise ValueError('队伍已满。')
    waiting.pop(cid,None)
    ads[cid]=Ad(cid,team['id'],task,minimum,equipment,monotonic()+3600)
    service.publish(team,extras=(packet(2025,['number'],[cid]),) if created else ())
    service.enqueue(game,packet(3218,[],[]))
    match(service)
    return ()
