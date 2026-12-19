"""流年妖塔. The native 946 season, floor and item tables govern the local five-role battle."""
import json
from datetime import datetime
from pathlib import Path
from time import time

from native946_codec import packet,text_notice
from native946_role_systems import grade,save,state
from native946_server_benefits import day_number,TZ
from native946_story_comments import table_wire
from native946_wilderness import WildBattle

DATA=json.loads(Path(__file__).with_name('native946_liunian_tower_data.json').read_text('utf8'))
BASE=DATA['BaseConfig']
KEY='liunian_tower_dec2026'
NPC=8_950_004

def profile(db,cid,stamp):
    record=state(db,cid,KEY,dict(floor=0,first_time=0,claimed=[],day=0,spent=0))
    today=day_number(stamp)
    if record['day']!=today:record.update(day=today,spent=0)
    return record

def active(stamp):
    return 1<=day_number(stamp)<=BASE['OpenDay']

def nearby(game,radius):
    c=game.character
    x,y=BASE['EntryNpcPos']
    return c['map_id']==BASE['CitySceneId'] and max(abs(c['x']-x),abs(c['y']-y))<=radius

def scene_packets(game,force=False):
    visible=nearby(game,72) and active(time()) and not getattr(game.characters,'trial_server',False)
    old=getattr(game,'_lnyt_visible',False)
    game._lnyt_visible=visible
    if visible and (force or not old):
        x,y=BASE['EntryNpcPos']
        return (packet(1589,['oci_npc'],[dict(id=NPC,name=BASE['EntryNpcName'],title=BASE['EntryNpcTitle'],
            type=BASE['EntryNpcType'],class_type=1,x=x*20,y=y*20,dir=BASE['EntryNpcDirection'],layer=1,member_click=1)]),)
    return (packet(1604,['number'],[NPC]),) if old and not visible and not force else ()

def menu(game,action=None):
    from native946_npc_services import NpcServices
    if game.battle or not nearby(game,12) or not active(time()):raise ValueError('请在开放时间内到长安找妖塔守卫。')
    if action=='enter':
        with game.progression.transaction(write=False) as db:
            return packet(1183,['string'],['dlg_npc_chat']),main(game,db,int(time()),quote=True)
    return NpcServices(game)._menu(NPC,BASE['Rule'] if action=='rules' else BASE['NpcHeadMsg'],[
        (BASE['NpcMenu1'],dict(kind='liunian_tower',op='enter')),
        (BASE['NpcMenu2'],dict(kind='liunian_tower',op='rules')),
        (BASE['NpcMenu3'],dict(kind='close_dialogue'))])

def members(db,game):
    cid=game.progression.cid
    team=game.party_service.team(cid,db)
    return [m['character_id'] for m in team['members'] if not m['away']] if team and any(
        m['character_id']==cid and not m['away'] for m in team['members']) else [cid]

def live_points(db,cid,stamp):
    from native946_liveness import score,total
    start=datetime.fromtimestamp(stamp,TZ).replace(hour=0,minute=0,second=0,microsecond=0)
    return total(score(db,cid,start))

def main(game,db,stamp,*,quote=False):
    from native946_mall_portraits import current as portrait
    p=game.progression
    rows=[]
    for cid in members(db,game):
        c=db.execute('SELECT name,role_id FROM characters WHERE id=?',(cid,)).fetchone()
        record=profile(db,cid,stamp)
        rows.append(dict(UserId=cid,Icon=portrait(db,cid) or c['role_id'],Name=c['name'],PersonalLevel=record['floor'],DailyExpCount=record['spent']))
    data=profile(db,p.cid,stamp)
    if quote:game._lnyt_quote=(data['day'],data['floor'],data['spent'])
    return packet(5401,['string','string','number'],[table_wire(rows),table_wire(data['claimed']),live_points(db,p.cid,stamp)])

def ranks(db,cid):
    records=db.execute("""SELECT s.character_id,c.name, json_extract(value,'$.floor') AS floor,
        json_extract(value,'$.first_time') AS stamp FROM native_role_system_state s JOIN characters c ON c.id=s.character_id
        WHERE system=? AND json_extract(value,'$.floor')>0 ORDER BY floor DESC,stamp,s.character_id""",(KEY,))
    own={};top=[]
    for rank,row in enumerate(records,1):
        entry=dict(rank=rank,user_name=row['name'],pass_count=row['floor'],first_pass_time=row['stamp'])
        if rank<=BASE['RankMaxCount']:top.append(entry)
        if row['character_id']==cid:own=entry
        if rank>=BASE['RankMaxCount'] and own:break
    return packet(5406,['string','string'],list(map(table_wire,[own,top])))

def gains(level,first):
    # Combat currency values are server-side. Repeated clears and sweeps pay 10%.
    factor=10 if first else 1
    return dict(experience=100*level*factor,gold=10*level*factor,tongbao=level*factor)

def progress(game,db,data,level,stamp,*,sweep=False):
    cid=game.progression.cid
    first=level>data['floor']
    rewards=gains(level,first)
    if first:data.update(floor=level,first_time=stamp)
    data['spent']+=1
    save(db,cid,KEY,data)
    db.execute('UPDATE cultivation_state SET tongbao=tongbao+? WHERE character_id=?',(rewards['tongbao'],cid))
    if sweep:
        db.execute('UPDATE characters SET experience=experience+?,gold=gold+? WHERE id=?',
                   (rewards['experience'],rewards['gold'],cid))
    return rewards

def receipt_text(reward):
    return f"经验{reward['experience']}、现金{reward['gold']}、通宝{reward['tongbao']}"

class TowerBattle(WildBattle):
    def __init__(self,game,games,level):
        self.tower_floor=level
        npc=DATA['NpcConfig'][level-1]
        enemies=[dict(type=npc['Type'],name=npc['Name'],guardian_type=0)]
        # The displayed guardian name and shape are native. Strength uses local combat coefficients.
        super().__init__(game,games,dict(scene_name='流年妖塔',levels=[100+level]*2,
            enemies=enemies,fixed_roster=True,immediate_defeat=True,entry_notice=npc['Title']))

    def settle(self,db,victory):
        if self.state['settled']:return
        stamp=int(time())
        for cid,game in self.games.items():
            data=profile(db,cid,stamp)
            first=self.tower_floor>data['floor']
            reward=gains(self.tower_floor,first)
            received=game.characters.settle_battle(game.progression.owner,cid,f'lnyt:{self.id}:{cid}',victory,
                experience=reward['experience'],gold=reward['gold'],advance_quest=False)
            if received and victory:
                self.state.setdefault('rewards',{})[cid]=progress(game,db,data,self.tower_floor,stamp)
            for pet in self.state['participants'][cid].values():
                game.summons.settle(pet['id'],self.id,pet['hp'],pet['mp'],victory,experience=0)
        self.state['settled']=True

    def finish_messages(self,cid,victory):
        reward=self.state.get('rewards',{}).get(cid)
        if not reward:return (text_notice('此次未通关，挑战次数已保留。'),)
        with self.games[cid].progression.transaction(write=False) as db:
            panel=main(self.games[cid],db,int(time()),quote=True)
        return text_notice(f'流年妖塔第{self.tower_floor}关胜利，获得'+receipt_text(reward)+'。'),panel

def fight(game,level,db,stamp):
    if not active(stamp):raise ValueError('流年妖塔本期挑战已结束。')
    if not nearby(game,12):raise ValueError('请由队长在长安妖塔守卫附近发起挑战。')
    svc=game.party_service
    team=svc.team(game.progression.cid,db)
    if not team or team['leader_id']!=game.progression.cid:raise ValueError('请由五人队伍的队长选择关卡。')
    games=svc.participants(game)
    if len(games)!=BASE['TeamNumLimit']:raise ValueError(BASE['TeamNumLimitHint'])
    maximum=DATA['LevelSchedule'][day_number(stamp)-1]['MaxLevel']
    for g in games:
        cid=g.progression.cid
        if grade(db,cid)<BASE['GradeLimit']:raise ValueError(BASE['GradeLimitHint']%g.character['name'])
        record=profile(db,cid,stamp)
        if record['spent']>=BASE['DailyExpLimit']:raise ValueError(g.character['name']+'今日挑战次数已用完。')
        maximum=min(maximum,record['floor']+1)
    if not 1<=level<=maximum:raise ValueError('关卡超出队内最低进度或本日开放上限。')
    saved=[(g,g.battle,g.dialog_open,g.dialog_npc,g.dialog_actions,getattr(g,'_wild_battle',None)) for g in games]
    try:
        battle=TowerBattle(game,games,level)
        replies=[(g,battle.entry(g)) for g in games]
    except BaseException:
        for g,old,opened,nid,actions,wild in saved:
            svc.battles.pop(g.progression.cid,None)
            g.battle,g.dialog_open,g.dialog_npc,g.dialog_actions,g._wild_battle=old,opened,nid,actions,wild
        raise
    for g,frames in replies:svc.enqueue(g,*frames)
    return ()

def receive(game,mid,r):
    level=r.integer() if mid in (5403,5404) else None
    r.finish()
    if game.battle:raise ValueError('请先结束当前战斗。')
    p=game.progression;stamp=int(time())
    with p.transaction(write=mid in (5403,5404,5510)) as db:
        if mid==5402:return main(game,db,stamp,quote=True)
        if mid==5405:return ranks(db,p.cid)
        if mid==5403:return fight(game,level,db,stamp)
        data=profile(db,p.cid,stamp)
        if mid==5404:
            if not 1<=level<=data['floor'] or level in data['claimed']:raise ValueError('该关首通奖励尚未解锁或已经领取。')
            from native946_inventory_features import give
            kind,count,bound=DATA['LevelConfig'][level-1]['RewardItem']
            give(db,p,kind,count,bound=bool(bound))
            data['claimed'].append(level);save(db,p.cid,KEY,data)
            note=f"已领取第{level}关首通奖励：{DATA['Items'][str(kind)]['name']}×{count}。"
        else:
            if not active(stamp) or not data['floor'] or data['spent']>=BASE['DailyExpLimit']:raise ValueError('今日无可用扫荡次数或尚未通关。')
            if live_points(db,p.cid,stamp)<BASE['SweepLivenessRequire']:raise ValueError(BASE['SweepLivenessTips'])
            if getattr(game,'_lnyt_quote',None)!=(data['day'],data['floor'],data['spent']):raise ValueError('请重新打开关卡页后确认扫荡。')
            reward=progress(game,db,data,data['floor'],stamp,sweep=True)
            note='已扫荡个人最高关卡，获得'+receipt_text(reward)+'。再次扫荡请重开关卡页。'
        panel=main(game,db,stamp)
    return game.defer_packets(lambda:(*p.attribute_packets(),*p.item_packets(),text_notice(note),panel))
