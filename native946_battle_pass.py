"""Seasonal Shanhe scrolls from both classic 946 client reward tables."""
from collections import Counter,defaultdict
import json
from pathlib import Path
from time import time
from native946_codec import packet,text_notice
from native946_role_systems import state,save
from native946_story_comments import table_wire

DATA=json.loads(Path(__file__).with_name('native946_battle_pass_data.json').read_text('utf8'))
BOOKS=DATA['books']
REQUESTS={3934,3936,3937,4095,4097,4098,4209,4210}
WRITES={3934,4095,4209,4210}
NEW={4095,4097,4098,4210}
ICONS={'normal':102,'new':109}
TRACKS=('LowConfig','HighConfig')
REWARDS=('NormalReward','HighReward')
SEASON_SECONDS=28*86400


def season(now):
    from native946_server_benefits import START
    delta=now-int(START.timestamp())
    if delta<0:return None
    index=delta//SEASON_SECONDS
    mode='new' if index<BOOKS['new']['BaseConfig']['MaxPeriod'] else 'normal'
    start=int(START.timestamp())+index*SEASON_SECONDS
    return mode,index,start,start+SEASON_SECONDS


def check(game,expected=None):
    window=season(int(time()))
    if not window or (expected and window[0]!=expected):raise ValueError('当前不是该版山河绘卷的开放期。')
    if game.battle:raise ValueError('请在战斗结束后操作绘卷。')
    return window


def progress(db,cid,start,stop):
    from native946_liveness import ACTIVITY_POINTS
    by_day=defaultdict(Counter);counts=Counter()
    rows=db.execute("""SELECT (b.settled_at+28800)/86400 day,q.kind,count(*) n,sum(m.ring=10) rounds
        FROM battle_results b JOIN native_npc_quest_rewards r ON r.character_id=b.character_id AND r.task_id=CAST(substr(b.battle_id,10) AS INTEGER)
        JOIN native_npc_quests q ON q.id=r.task_id
        JOIN native_npc_quest_members m ON m.task_id=q.id AND m.character_id=b.character_id
        WHERE b.character_id=? AND b.victory=1 AND b.settled_at BETWEEN ? AND ?
          AND b.battle_id='npcquest:'||r.task_id||':'||r.character_id
        GROUP BY day,q.kind""",(cid,start,stop))
    for row in rows:
        kind=row['kind'];n=row['n']
        if kind in ACTIVITY_POINTS:by_day[row['day']][kind]+=n
        task={'school':5,'lotus':6,'ghost':8,'king':33,'heaven':42,'sanjie':54}.get(kind)
        if task:counts[task]+=row['rounds'] if task in (5,54) else n
    counts[1]=sum(sum(min(n*ACTIVITY_POINTS[k][0],ACTIVITY_POINTS[k][1]) for k,n in per.items())>=240 for per in by_day.values())
    # Liangyi pays positive experience only for first/weekly or high daily clears.
    counts[7]=db.execute("SELECT count(*) FROM battle_results WHERE character_id=? AND battle_id LIKE 'liangyi:%' AND victory=1 AND experience>0 AND settled_at BETWEEN ? AND ?",(cid,start,stop)).fetchone()[0]
    counts[34]=db.execute("""SELECT count(*) FROM native_encounter_rewards e JOIN battle_results b
        ON b.character_id=e.character_id AND b.battle_id=e.battle_id||':'||e.character_id
        WHERE e.character_id=? AND e.battle_id LIKE 'star:%' AND b.victory=1 AND b.settled_at BETWEEN ? AND ?""",(cid,start,stop)).fetchone()[0]
    return counts


def current(game,db,window):
    mode,index,start,end=window;book=BOOKS[mode];p=game.progression
    key='shanhe_scroll_'+str(index)
    profile=state(db,p.cid,key,dict(unlock={},claimed=[[],[],[],[]]))
    totals=[0,0]
    counts=progress(db,p.cid,start,min(end-1,int(time())))
    for id,n in counts.items():
        rule=book['ScoreConfig'].get(str(id),{})
        for i,tag in enumerate(('Low','High')):
            totals[i]+=min(n,rule.get(tag+'MaxCount',0))*rule.get(tag+'Score',0)
    return key,profile,counts,totals


def totals(mode,profile,raw):
    base=BOOKS[mode]['BaseConfig'];out=list(raw)
    for track,previous in profile['unlock'].items():
        i=int(track)-1;tag=('Low','High')[i]
        out[i]+=base.get('Unlock'+tag+'Score',0)+max(0,raw[i]-previous)*base.get('Unlock'+tag+'Rate',0)//1000
    return out


def award_rows(mode,profile,scores,number,index):
    if not 1<=number<=4 or not 1<=index<=20:return []
    which,level=divmod(number-1,2)
    row=BOOKS[mode][TRACKS[which]][index-1]
    if (number!=1 and str(which+1) not in profile['unlock'] or scores[which]<row['NeedScore']
            or index in profile['claimed'][number-1]):return []
    return row.get(REWARDS[level],[])


def panel(window,profile,raw):
    mode=window[0];scores=totals(mode,profile,raw)
    mask=sum(1<<i for i in range(2) if any(award_rows(mode,profile,scores,i*2+n,k)
             for n in (1,2) for k in range(1,21)))
    def flags(n):return {j:True for j in profile['claimed'][n]}
    payload=[*scores,table_wire([flags(0),flags(1)]),table_wire([flags(2),flags(3)]),
             table_wire({int(k):True for k in profile['unlock']}),window[3]-1,mask]
    return packet(4090 if mode=='new' else 3929,['number']*2+['string']*3+['number']*2,payload)


def open_panel(game,mode):
    window=check(game,mode)
    with game.progression.transaction(write=False) as db:
        _,profile,_,raw=current(game,db,window)
        return panel(window,profile,raw)


def confirm(game,which,index,nonce):
    from native946_cosmetics import Cosmetics,spend_currency
    window=check(game);mode=window[0]
    if window[1]!=index or getattr(game,'_scroll_offer',None)!=(which,index,nonce):raise ValueError('绘卷期次已经更换，请重新查看。')
    p=game.progression;base=BOOKS[mode]['BaseConfig']
    with p.transaction() as db:
        key,profile,_,raw=current(game,db,window)
        if db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]<base['GradeLimit'] or str(which) in profile['unlock']:raise ValueError('等级或当前解锁状态不符。')
        price=base[('LowNeedYubo','HighNeedYubo')[which-1]]
        spend_currency(db,p.owner,'yubo',price,cid=p.cid)
        profile['unlock'][str(which)]=raw[which-1]
        save(db,p.cid,key,profile)
        game._scroll_offer=None;game.dialog_open=False
        frames=(packet(4093 if mode=='new' else 3932,['number'],[which]),panel(window,profile,raw))
        return game.defer_packets(lambda:(*frames,*Cosmetics(game).currency_packets(),text_notice('本期绘卷已解锁。')))


def receive(game,mid,r):
    from native946_inventory_features import give
    first=r.integer() if mid not in (3936,4097) else None
    level=r.integer() if mid in (3934,4095) else None
    r.finish()
    mode='new' if mid in NEW else 'normal';window=check(game,mode);p=game.progression
    with p.transaction(write=mid in WRITES) as db:
        key,profile,counts,raw=current(game,db,window)
        base=BOOKS[mode]['BaseConfig'];scores=totals(mode,profile,raw)
        if mid in (3936,4097):
            return packet(4092 if mode=='new' else 3931,['string'],[table_wire({k:v for k,v in counts.items() if str(k) in BOOKS[mode]['ScoreConfig']})])
        if db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]<base['GradeLimit']:raise ValueError('山河绘卷需要角色等级达到80级。')
        if mid in (3937,4098):
            if first not in (1,2) or str(first) in profile['unlock']:raise ValueError('此卷已购或卷别无效。')
            price=base[('LowNeedYubo','HighNeedYubo')[first-1]]
            from secrets import randbelow
            token=randbelow(95000000)+30000000
            game._scroll_offer=(first,window[1],token)
            game.dialog_actions=[dict(kind='shanhe_unlock',track=first,period=window[1])]
            term='本期另赠5000分，之后本卷任务积分加三成。' if mode=='normal' else ''
            return game.menu(f'本服绘卷收取{price}本服玉帛，开启本卷高级奖励。{term}本期计分使用实结任务和每日活跃。额外药物次数及秘境自动任务尚未开放。',['确认解锁本期绘卷'],token)
        if mid in (4209,4210):
            if first not in (1,2):raise ValueError('请选择地卷或天卷。')
            asked=[(track,k) for track in (2*first-1,2*first) for k in range(1,21)]
        else:asked=[(first,level)]
        grants=Counter();picked=[]
        for track,k in asked:
            rows=award_rows(mode,profile,scores,track,k)
            if not rows:continue
            picked.append((track,k))
            for obj,num,bind in rows:grants[obj,bool(bind)]+=num
        if not picked:raise ValueError('当前没有可领取的绘卷奖励，请核对解锁、进度与已领记录。')
        for (kind,bind),num in grants.items():give(db,p,kind,num,bound=bind)
        for track,k in picked:profile['claimed'][track-1].append(k)
        save(db,p.cid,key,profile)
        frame=panel(window,profile,raw)
        receipts=[packet(4089 if mode=='new' else 3928,['number','number'],[track,k]) for track,k in picked]
        return game.defer_packets(lambda:(*receipts,frame,*p.item_packets(),text_notice(f'已领取{len(picked)}档绘卷奖励。')))
