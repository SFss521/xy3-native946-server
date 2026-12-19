"""Realm seasons for the 946 new-server and featured-server reward windows."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from time import monotonic,time

from native946_codec import packet
from native946_role_systems import grade,save,state
from native946_story_comments import table_wire

BOOKS=json.loads(Path(__file__).with_name('native946_server_benefits_data.json').read_text('utf8'))['books']
TZ=timezone(timedelta(hours=8))
START=datetime(2026,12,1,tzinfo=TZ)
KEY='dec2026_server_benefits'
DIRECT={3909:('new',2),3911:('new',1),4281:('new',3),5384:('featured',2)}
MUTATIONS={3908,3912,3913,4280,4382,4384,4385,4386,5381,5382,5383,5388,5389,5390,5391}
WRITES=MUTATIONS|{3920,5387,3927,5385}
REQUESTS=WRITES|set(DIRECT)|{3916,3919,3920,5380,5386,5387,5392,5397}
TABS={'new':(1,2,3,4,5,0),'featured':(1,2,3,4,5,0)}

def day_number(ts):
    return (datetime.fromtimestamp(ts,TZ).date()-START.date()).days+1

def days(realm,tag):
    book=BOOKS[realm]
    if tag==0:
        from native946_benefit_ranks import PERIODS,CLAIM_DAYS
        return PERIODS[realm][-1]+CLAIM_DAYS
    if tag==5:return book['BaseSignInConfig']['RunningDay']
    if tag==2:return len(book['GiftConfig'])*7-START.weekday() if realm=='featured' else len(book['GiftConfig'])
    return book['BaseFundConfig']['RunningDay']

def active_tabs(realm,stamp):
    day=day_number(stamp)
    return [t for t in TABS[realm] if 1<=day<=days(realm,t)]


def menu_icons(stamp):
    if stamp<START.timestamp():return ()
    from native946_battle_pass import ICONS,season
    window=season(int(stamp))
    return (*([100] if active_tabs('new',stamp) else []),151,*([152] if active_tabs('featured',stamp) else []),ICONS[window[0]])


def main(realm,initial=1):
    visible={t:1 for t in active_tabs(realm,time())}
    if not visible:raise ValueError('本期新服福利已结束或尚未开始。')
    if initial not in visible:initial=next(iter(visible))
    if realm=='new':return packet(3917,['string'],[table_wire(visible)])
    return packet(5375,['string','number'],[table_wire(visible),initial])

def attendance(db,cid,day):
    record=state(db,cid,KEY,{'days':[]})
    if 1<=day<=30 and day not in record['days']:
        record['days'].append(day)
        save(db,cid,KEY,record)
    return record['days']

def on_login(game):
    day=day_number(time())
    if not 1<=day<=30:return
    p=game.progression
    with p.transaction(write=False) as db:
        if day in state(db,p.cid,KEY,{'days':[]})['days']:return
    with p.transaction() as db:attendance(db,p.cid,day)

def role(db,cid,realm):
    return state(db,cid,KEY+'_'+realm,{'funds':{},'sale':{},'once':{},'level':{},'sign':{'free':{},'paid':{},'makeup':[],'unlock':0}})

def indexed(mapping):
    return {int(k):v for k,v in mapping.items()}

def fund_book(book,realm,tag):
    return book['FundConfig' if realm=='new' else 'Fund1Config' if tag==1 else 'Fund2Config']

def fund_state(data,tag):
    return data['funds'].setdefault(str(tag),{'unlock':0,'claims':{}})

def fund_number(tag):
    return 1 if tag==1 else 2

def sale_round(realm,day):
    return (day-1+START.weekday())//7+1 if realm=='featured' else day

def sign_view(db,p,data,realm,day,ts):
    from native946_liveness import score,total
    today=START+timedelta(days=day-1)
    live=total(score(db,p.cid,today))
    present=state(db,p.cid,KEY,{'days':[]})['days']
    earned=len([d for d in present if 1<=d<=day])+len(data['makeup'])
    earned=min(earned,len(BOOKS[realm]['SignInConfig']))
    can=earned<min(day,len(BOOKS[realm]['SignInConfig'])) and day not in data['makeup']
    return earned,live,can

def panel(db,p,realm,tag,data,day,ts):
    book=BOOKS[realm]
    if tag==1 or realm=='featured' and tag==3:
        f=fund_state(data,tag);info=indexed(f['claims']);info['Lock']=f['unlock']
        if realm=='new':return packet(3910,['string'],[table_wire(info)])
        return packet(5372,['number','string'],[fund_number(tag),table_wire(info)])
    if tag==2:
        period=min(max(1,sale_round(realm,day)),len(book['GiftConfig']))
        counts=data['sale'].get(str(period),{})
        return packet(3907 if realm=='new' else 5373,['number','string'],[period,table_wire(indexed(counts))])
    if tag==3:return packet(4279,['string'],[table_wire(indexed(data['once']))])
    if tag==4:return packet(4381 if realm=='new' else 5379,['string'],[table_wire(indexed(data['level']))])
    sign=data['sign'];achieved,live,can=sign_view(db,p,sign,realm,day,ts)
    return packet(4383 if realm=='new' else 5378,['number','string','string','number','number','number','number'],
                  [sign['unlock'],table_wire(indexed(sign['free'])),table_wire(indexed(sign['paid'])),live,achieved,int(can),day])

def award(db,p,items):
    from native946_inventory_features import give
    for kind,count,bound in items:give(db,p,kind,count,bound=bool(bound))

def spend(db,p,cost):
    from native946_cosmetics import spend_currency
    if cost:spend_currency(db,p.owner,'yubo',cost,cid=p.cid)

def claim_fund(db,p,realm,tag,index,data):
    book=BOOKS[realm];f=fund_state(data,tag)
    entries=fund_book(book,realm,tag);config=book['BaseFundConfig']
    if index is None:
        if f['unlock']:return
        minimum=config['GradeLimit'] if tag==1 else entries[0]['Grade']
        if grade(db,p.cid)<minimum:raise ValueError('角色尚未达到购买该期基金的等级。')
        spend(db,p,config['NeedCost' if tag==1 else 'NeedCost2']);f['unlock']=1
        return
    if not 1<=index<=len(entries):raise ValueError('基金档位无效。')
    row=entries[index-1]
    if grade(db,p.cid)<row['Grade']:raise ValueError('角色尚未达到这档奖励要求。')
    claim=f['claims'].setdefault(str(index),{})
    if not claim.get('Item'):
        award(db,p,row['ItemTbl']);claim['Item']=1
    if f['unlock'] and not claim.get('Yubo'):
        award(db,p,row['ExtraItemTbl']);claim['Yubo']=1

def claim_sign(db,p,realm,mid,index,data,day,ts):
    book=BOOKS[realm];config=book['BaseSignInConfig'];record=data['sign']
    if grade(db,p.cid)<config['GradeLimit']:raise ValueError('角色尚未达到签到活动的开放等级。')
    if mid in (4386,5390):
        if not record['unlock']:
            spend(db,p,config['UnlockPrice'])
            record['unlock']=1
        return
    earned,live,can=sign_view(db,p,record,realm,day,ts)
    if mid in (4384,5389):
        if not can or live<config['SupSignLiveness']:raise ValueError('补签需有漏签档位，并达到当日240点活跃。')
        record['makeup'].append(day)
        return
    if not 1<=index<=earned:raise ValueError('尚未累计登录到该档位。')
    row=book['SignInConfig'][index-1];key=str(index)
    for group,column in (('free','FreeItems'),('paid','PayItems')):
        if group=='paid' and not record['unlock']:continue
        if key not in record[group]:
            award(db,p,row[column]);record[group][key]=1

def purchase(db,p,realm,tag,index,data,day,ts):
    book=BOOKS[realm];key=str(index)
    if tag==2:
        period=sale_round(realm,day)
        if not 1<=index<=3:raise ValueError('特惠礼包无效。')
        row=book['GiftConfig'][period-1];prefix='Gift'+key;counter=data['sale'].setdefault(str(period),{})
        items,price,limit=row[prefix+'Items'],row[prefix+'Cost'],row[prefix+'Limit']
    elif tag==3:
        if not 1<=index<=len(book['OnceGiftConfig']):raise ValueError('豪华礼包无效。')
        row=book['OnceGiftConfig'][index-1];counter=data['once']
        items,price,limit=row['GiftItems'],row['GiftCost'],1
    else:
        if not 1<=index<=len(book['UpgradeGiftConfig']):raise ValueError('等级礼包无效。')
        row=book['UpgradeGiftConfig'][index-1];counter=data['level']
        if grade(db,p.cid)<row['GradeLimit']:raise ValueError('未达到等级礼包的领取要求。')
        items,price,limit=row['Items'],row['Price'],1
    if counter.get(key,0)>=limit:return
    if tag==2 and realm=='featured':
        from native946_weekly_blessing import gift_ticket
        gift_ticket(db,p.cid,index,ts)
    spend(db,p,price);award(db,p,items);counter[key]=counter.get(key,0)+1

def receive(game,mid,r):
    p=game.progression;ts=int(time());day=day_number(ts)
    realm='featured' if mid>=5300 else 'new'
    if mid in (3916,3927,5385,5392):
        r.finish()
        from native946_benefit_ranks import receive as rank_receive
        return rank_receive(game,realm,mid,ts)
    if mid==5397:
        initial=r.integer();r.finish();return main(realm,initial)
    tag=1;index=None
    if mid in (3919,3920,5386,5387):
        tag=r.integer()
    elif mid in DIRECT:
        realm,tag=DIRECT[mid]
    elif mid in (5380,5381,5382):
        fund=r.integer()
        if fund not in (1,2):raise ValueError('基金编号无效。')
        tag=1 if fund==1 else 3
        if mid==5381:index=r.integer()
    elif mid in (3908,3912,4280,4382,5383,5391):
        tag={3908:2,3912:1,4280:3,4382:4,5383:2,5391:4}[mid];index=r.integer()
    elif mid in (4384,4385,4386,5388,5389,5390):
        tag=5
        if mid in (4385,5388):index=r.integer()
    r.finish()
    if tag not in TABS[realm]:raise ValueError('本期尚未开放该活动标签。')
    duration=days(realm,tag)
    if mid in (3919,5386):
        return packet(3918 if realm=='new' else 5377,['number','number'],[tag,int((START+timedelta(days=duration)).timestamp())])
    if not 1<=day<=duration:raise ValueError('本期活动尚未开放或已经结束。')
    if tag==0:
        from native946_benefit_ranks import receive as rank_receive
        return rank_receive(game,realm,mid,ts)
    if tag==5:on_login(game)
    if mid not in MUTATIONS:
        with p.transaction(write=False) as db:return panel(db,p,realm,tag,role(db,p.cid,realm),day,ts)
    signature=(mid,tag,index,day);last=getattr(game,'last_server_benefit',None)
    with p.transaction() as db:
        data=role(db,p.cid,realm)
        if not last or last[0]!=signature or last[1]<=monotonic():
            if mid in (3912,3913,5381,5382):claim_fund(db,p,realm,tag,index,data)
            elif tag==5:claim_sign(db,p,realm,mid,index,data,day,ts)
            else:purchase(db,p,realm,tag,index,data,day,ts)
            save(db,p.cid,KEY+'_'+realm,data)
        replies=[]
        if mid==3908:
            count=data['sale'][str(sale_round(realm,day))][str(index)]
            replies.append(packet(3906,['number','number'],[count,index]))
        elif mid==4280:
            replies.append(packet(4278,['number','number'],[data['once'][str(index)],index]))
        replies.append(panel(db,p,realm,tag,data,day,ts))
    game.last_server_benefit=(signature,monotonic()+1)
    from native946_cosmetics import Cosmetics
    return game.defer_packets(lambda:(*Cosmetics(game).currency_packets(),*p.item_packets(),*replies))
