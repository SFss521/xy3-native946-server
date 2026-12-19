"""Featured realm sign-in. Only the server can complete a tier or credit a reward."""
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from secrets import randbelow
from time import time
import json

from native946_codec import packet,text_notice
from native946_role_systems import save,state
from native946_story_comments import table_wire

CONFIG=json.loads(Path(__file__).with_name('native946_signin_data.json').read_text('utf8'))
REQUESTS={5505,5506,5507,5508}
HK=timezone(timedelta(hours=8))
START=date.fromisoformat(CONFIG['first_day'])
KEY='featured_signin_946'
ROCK_EVENT=47

def now():return int(time())

def day_number(ts):
    return (datetime.fromtimestamp(ts,HK).date()-START).days+1

def load(db,cid):
    return state(db,cid,KEY,dict(completed=0,last=0,credits=[],used=0,annual=False,boosted=[]))

def dated_items(db,cid,kind,amount,expires,cap):
    from native946_player_market import bag_slot
    while amount:
        page,slot=bag_slot(db,cid)
        count=min(amount,cap)
        iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                       (cid,kind,page,slot,count)).lastrowid
        db.execute('INSERT INTO cosmetic_expiry VALUES(?,?)',(iid,expires))
        amount-=count

def mark_annual(db,cid,data,ts):
    from native946_reward_mail import issue
    if data['annual']:return
    for index,tier in enumerate(CONFIG['tiers'][:data['completed']],1):
        if tier['multiplier']==1 or index in data['boosted']:continue
        for kind,count,_ in tier['items']:
            issue(db,cid,f'signin946-{START}-{index}-{kind}',CONFIG['subsidy_template'],index,ts,7*86400,
                  dict(ItemType=kind,Amount=count,NoTrade=1),180)
        data['boosted'].append(index)
    data['annual']=True

def annual_purchase(db,owner,ts):
    if not 1<=day_number(ts)<=CONFIG['days']:return
    for row in db.execute("""SELECT c.id,s.value FROM characters c JOIN native_role_system_state s
                        ON s.character_id=c.id WHERE c.owner=? AND s.system=?""",(owner,KEY)):
        data=json.loads(row['value'])
        if not data['annual']:
            mark_annual(db,row['id'],data,ts)
            save(db,row['id'],KEY,data)

def prepare(game,db,ts):
    from native946_liveness import score,total
    from native946_realm_membership import account,YEAR
    cid=game.progression.cid;day=day_number(ts)
    if not 1<=day<=CONFIG['days']:raise ValueError('本期画魂签到已结束或尚未开始。')
    if db.execute('SELECT level FROM characters WHERE id=?',(cid,)).fetchone()['level']<CONFIG['grade']:
        raise ValueError('画魂戏局需要80级。')
    data=load(db,cid)
    card=account(db,game.progression.owner)
    if card['card']==YEAR and card['expires']>ts:mark_annual(db,cid,data,ts)
    for index in range(data.get('checked',0)+1,day+1):
        if index not in data['credits']:
            when=datetime.combine(START+timedelta(days=index-1),datetime.min.time(),tzinfo=HK)
            if total(score(db,cid,when))>=CONFIG['liveness']:data['credits'].append(index)
    data['checked']=day-1
    return day,data

def allowance(day,data):
    skipped=max(0,day-data['completed']-int(data['last']!=day))
    return min(skipped,len(data['credits'])-data['used'])

def panel(day,data):
    return packet(5509,['number']*4,[day,data['completed'],data['last'],allowance(day,data)])

def grant(game,db,data,day,ts,makeup):
    from native946_player_market import cash
    p=game.progression
    if data['completed']>=day:raise ValueError('今天可获得的签到档位已全部领取。')
    if makeup:
        if not allowance(day,data):raise ValueError('没有可补签的日期或活跃度补签机会。')
        cash(db,p.cid,-CONFIG['cost'])
        data['used']+=1
    elif data['last']==day:
        raise ValueError('今日已经完成签到。')
    tier=CONFIG['tiers'][data['completed']]
    boost=data['annual'] and tier['multiplier']!=1
    for kind,count,_ in tier['items']:
        dated_items(db,p.cid,kind,count*(2 if boost else 1),ts+180*86400,CONFIG['items'][str(kind)]['max_stack'])
    if not makeup:data['last']=day
    data['completed']+=1
    if boost:data['boosted'].append(data['completed'])
    data.pop('challenge',None)
    reserve=state(db,p.cid,'activity_reserve_exp',dict(user_exp=0,summon_exp=0))
    reserve['user_exp']+=CONFIG['user_exp']
    save(db,p.cid,'activity_reserve_exp',reserve)
    save(db,p.cid,KEY,data)
    p._cached_snapshot=None
    return game.defer_packets(lambda:(panel(day,data),packet(3269,['number','number'],[reserve['user_exp'],reserve['summon_exp']]),
        *p.item_packets(),*p.attribute_packets(),text_notice('画魂签到奖励已发放，已增加10万人物盈福经验。')))

def bonus(db,cid,experience):
    if experience<7:return 0
    row=db.execute("SELECT value FROM native_role_system_state WHERE character_id=? AND system='activity_reserve_exp'",(cid,)).fetchone()
    if not row:return 0
    reserve=json.loads(row[0])
    available=reserve.get('user_exp')
    if type(available) is not int or available<=0:return 0
    extra=min(available,experience*15//100)
    reserve['user_exp']-=extra
    save(db,cid,'activity_reserve_exp',reserve)
    return extra

def draw():return 1+randbelow(10)

def challenge(ts,day):
    game_type=1+randbelow(3)
    ch=dict(id=1+randbelow(1<<28),game=game_type,day=day,until=ts+CONFIG['timeout'])
    if game_type==1:ch['opponent']=1+randbelow(3)
    elif game_type==2:ch.update(hand=[draw(),draw()],dealer=[draw(),draw()],turn=0)
    else:
        left,right=draw()+4,draw()
        correct=left+right
        answers=[correct-1,correct,correct+1]
        offset=randbelow(3)
        ch.update(left=left,right=right,answers=answers[offset:]+answers[:offset])
    return ch

def game_ui(game,ch):
    kind=ch['game']
    if kind==1:return packet(1326,['number','string'],[ROCK_EVENT,table_wire([ch['id'],1,313])])
    if kind==2:
        message='画魂邀你博戏，目标为二十一点。你的手牌：'+ '、'.join(map(str,ch['hand']))+f"。庄家明牌：{ch['dealer'][0]}。"
        options=[('再取一张',1),('停牌',2)]
    else:
        message=f"画魂请你算筹：{ch['left']}加{ch['right']}是多少？"
        options=[(str(value),value) for value in ch['answers']]
    game.dialog_actions=[dict(kind='featured_sign',session=ch['id'],move=m,turn=ch.get('turn',0)) for _,m in options]
    return game.menu(message,[s for s,_ in options],ch['id'])

def resolve(game,db,data,day,ts,session,kind,action,turn=0):
    ch=data.get('challenge',{})
    if not ch or ch['id']!=session or ch['day']!=day or ch['game']!=kind or ts>=ch['until']:
        raise ValueError('请重新打开画魂戏局开始本次签到。')
    if game.battle:raise ValueError('请先结束战斗。')
    if kind==1:
        if action not in (1,2,3):raise ValueError('猜拳手势无效。')
        other=ch['opponent']
        result=1 if action==other else 2 if (other-action)%3==1 else 0
        outcome=packet(1326,['number','string'],[ROCK_EVENT,table_wire([session,2,other,result])])
        win=result==2
    elif kind==2:
        if turn!=ch['turn'] or action not in (1,2):raise ValueError('牌局状态已经更新。')
        if action==1:
            ch['hand'].append(draw());ch['turn']+=1
            if sum(ch['hand'])<21:
                save(db,game.progression.cid,KEY,data)
                return game_ui(game,ch)
        while sum(ch['dealer'])<17:ch['dealer'].append(draw())
        player,house=sum(ch['hand']),sum(ch['dealer'])
        win=player<=21 and (house>21 or player>house)
        outcome=text_notice(f'博戏结算，你有{player}点，庄家{house}点。')
    else:
        if action not in ch['answers']:raise ValueError('请选择算筹题已列出的答案。')
        win=action==ch['left']+ch['right']
        outcome=text_notice('画魂已核对算筹答案。')
    if win:return outcome,grant(game,db,data,day,ts,False)
    data.pop('challenge',None)
    save(db,game.progression.cid,KEY,data)
    return outcome,panel(day,data),text_notice('本局未胜，可再次签到比试。')

def menu_move(game,action):
    ts=now()
    with game.progression.transaction() as db:
        day,data=prepare(game,db,ts)
        return resolve(game,db,data,day,ts,action['session'],data.get('challenge',{}).get('game'),action['move'],action['turn'])

def receive(game,mid,reader):
    if mid==5507:
        session,kind,_result,extra=reader.integer(),reader.integer(),reader.integer(),reader.string()
    elif mid==1495:
        if reader.integer()!=ROCK_EVENT:raise ValueError('猜拳事件不匹配。')
        raw=reader.string().split(b',')
        if len(raw)!=2 or not all(s.isdigit() and 1<=len(s)<=10 for s in raw):raise ValueError('猜拳选择无效。')
        session,move=map(int,raw)
    reader.finish()
    ts=now();p=game.progression
    with p.transaction() as db:
        day,data=prepare(game,db,ts)
        if mid==1495:return resolve(game,db,data,day,ts,session,1,move)
        if mid==5507:
            moves=extra.split(b',')
            if len(moves)!=(2 if kind==2 else 1) or not all(v.isdigit() and 1<=len(v)<=10 for v in moves):
                raise ValueError('本服只接受本局的具体出招。')
            turn=int(moves[0]) if kind==2 else 0
            return resolve(game,db,data,day,ts,session,kind,int(moves[-1]),turn)
        if mid==5508:
            if getattr(game,'_featured_makeup_ticket',None)!=(day,data['completed'],data['used']):
                raise ValueError('请重新打开画魂签到面板后补签。')
            result=grant(game,db,data,day,ts,True)
            game._featured_makeup_ticket=None
            return result
        if mid==5506:
            if game.battle or data['last']==day or data['completed']>=day:raise ValueError('请在战斗外进行今日尚未完成的签到。')
            ch=data.get('challenge')
            if not ch or ch['until']<=ts or ch['day']!=day:ch=data['challenge']=challenge(ts,day)
            save(db,p.cid,KEY,data)
            return game_ui(game,ch)
        save(db,p.cid,KEY,data)
        game._featured_makeup_ticket=(day,data['completed'],data['used'])
        return panel(day,data)
