"""Realm card gifts, score milestones and the native three-hour experience boost."""
from bisect import bisect_right
from datetime import datetime,timedelta,timezone
from time import time

from native946_codec import packet,text_notice
from native946_inventory_features import give

REQUESTS={2404,2405,2429,2430}
WRITES={2404,2429,2430}
SCORE_MIN=(1,3000,7000,17000,35000,60000)
MONTHLY_ITEMS=(53001,47020,6015)
MILESTONE_ITEM=47921
ZONE=timezone(timedelta(hours=8))


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_membership_gifts(
        owner TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE, group_name TEXT NOT NULL,
        period INTEGER NOT NULL, rank INTEGER NOT NULL, PRIMARY KEY(owner,group_name,period))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_membership_boosts(
        owner TEXT PRIMARY KEY REFERENCES accounts(username) ON DELETE CASCADE, recipient INTEGER NOT NULL,
        day INTEGER NOT NULL, expires INTEGER NOT NULL, percent INTEGER NOT NULL)''')


def gift_rank(db,owner,group,period):
    found=db.execute('SELECT rank FROM native_membership_gifts WHERE owner=? AND group_name=? AND period=?',
                     (owner,group,period)).fetchone()
    return found[0] if found else 0


def store(db,owner,group,period,rank):
    db.execute('INSERT INTO native_membership_gifts VALUES(?,?,?,?) ON CONFLICT(owner,group_name,period) DO UPDATE SET rank=excluded.rank',
               (owner,group,period,rank))


def monthly(game,db,mid,row,now):
    from native946_realm_membership import YEAR,MONTH
    p=game.progression
    today=datetime.fromtimestamp(now,ZONE)
    period=today.year*12+today.month-1
    rank={YEAR:2,MONTH:1}.get(row['card'],0) if row['expires']>now else 0
    taken=gift_rank(db,p.owner,'month',period)
    kind=MONTHLY_ITEMS[period%len(MONTHLY_ITEMS)]
    rewards=[dict(type=MONTHLY_ITEMS[(period+i)%len(MONTHLY_ITEMS)],amount=max(1,rank)) for i in range(3)]
    def panel():
        return packet(2403,['number','number',('array','item_amount')],[rank,int(taken<rank),rewards])
    if mid==2405:return panel()
    if rank<=taken:raise ValueError('本月没有尚可领取的月卡或年卡礼包。')
    give(db,p,kind,rank-taken)
    store(db,p.owner,'month',period,rank)
    taken=rank
    reply=panel()
    return game.defer_packets(lambda:(*p.item_packets(),reply,text_notice('本月会员奖励已放入背包。')),fallback=reply)


def bonus(db,cid,owner,experience,now):
    if experience<=0:return 0
    row=db.execute('SELECT percent FROM native_membership_boosts WHERE owner=? AND recipient=? AND expires>?',
                   (owner,cid,now)).fetchone()
    return experience*row[0]//100 if row else 0


def receive(game,mid,reader):
    from native946_realm_membership import account
    reader.finish()
    p=game.progression
    now=int(time())
    with p.transaction(write=mid in WRITES) as db:
        row=account(db,p.owner)
        if mid in (2404,2405):return monthly(game,db,mid,row,now)
        score=row['spent']
        rank=bisect_right(SCORE_MIN,score)
        if not rank:raise ValueError('先积累本服会员积分才可领取。')
        if mid==2429:
            previous=gift_rank(db,p.owner,'score',0)
            if previous>=rank:raise ValueError('本账号已领取当前积分档奖励。')
            count=sum(range(previous+1,rank+1))
            give(db,p,MILESTONE_ITEM,count)
            store(db,p.owner,'score',0,rank)
            reply=text_notice(f'本服会员积分档位奖励已领取，获得{count}本修炼心得。')
            return game.defer_packets(lambda:(*p.item_packets(),reply),fallback=reply)
        day=(now+8*3600)//86400
        existing=db.execute('SELECT day,expires FROM native_membership_boosts WHERE owner=?',(p.owner,)).fetchone()
        if existing and (existing['day']==day or existing['expires']>now):
            raise ValueError('本账号今日已领取升级助益，或上次助益尚未结束。')
        percent=rank+2
        db.execute('INSERT INTO native_membership_boosts VALUES(?,?,?,?,?) ON CONFLICT(owner) DO UPDATE SET '
                   'recipient=excluded.recipient,day=excluded.day,expires=excluded.expires,percent=excluded.percent',
                   (p.owner,p.cid,day,now+3*3600,percent))
        return text_notice(f'升级助益已开启，三小时内本角色战斗胜利的人物基础经验增加{percent}%。')
