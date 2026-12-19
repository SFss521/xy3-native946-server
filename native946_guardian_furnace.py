"""The 946 guardian artifact furnace at the Lotus Cave, independent of the hero furnace."""
from time import time
from secrets import randbelow
from native946_codec import packet,text_notice
from native946_story_comments import table_wire
from native946_role_systems import state,save,require
from native946_artifact_training import POWDERS

SCENE,NPC=2221,4544
PAGE=7241
KEY='guardian_furnace'
PERIOD=360
GAIN=100
LIMIT=9000
PER_RANK=1000
DAY=86400


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_furnace_experience(
        item INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        experience INTEGER NOT NULL CHECK(experience BETWEEN 0 AND 9000))''')


def eligible(kind):
    from native946_guardian_equipment import ITEMS
    row=ITEMS.get(str(kind))
    return bool(row and not row.get('summon'))


def experience(db,iid):
    r=db.execute('SELECT experience FROM native_guardian_furnace_experience WHERE item=?',(iid,)).fetchone()
    return r[0] if r else 0


def advance(db,iid,amount):
    db.execute('''INSERT INTO native_guardian_furnace_experience VALUES(?,min(?,?))
        ON CONFLICT(item) DO UPDATE SET experience=min(?,experience+excluded.experience)''',(iid,LIMIT,amount,LIMIT))


def read(db,cid):
    return state(db,cid,KEY,dict(item=0,stock={},credit=0,due=0,day=-1,count=0))


def item(db,cid,s):
    if not s['item']:return None
    row=db.execute('SELECT id,type FROM inventory WHERE character_id=? AND id=? AND page=?',(cid,s['item'],PAGE)).fetchone()
    require(row is not None,'炉中法宝实例异常，请保留炉位并检查该物品。')
    return row


def update(db,cid,s,now):
    if not s['due'] or now<s['due']:return
    r=item(db,cid,s);start=s['due'];xp=experience(db,r['id'])
    fuel=next(iter(s['stock'].values()),{})
    batches=min(s['credit']+fuel.get('count',0)*fuel.get('cycles',0),1+(now-start)//PERIOD)
    deluxe=db.execute('SELECT deluxe_since,expires FROM native_trial_gifts WHERE recipient=? AND tier=2',(cid,)).fetchone()
    # At most ninety credited six-minute intervals per item, including offline updates.
    runs=0;gained=0
    while runs<batches and xp+gained<LIMIT:
        stamp=start+runs*PERIOD
        gained+=GAIN+(GAIN//2 if deluxe and deluxe[0]<=stamp<deluxe[1] else 0)
        runs+=1
    if gained:advance(db,r['id'],gained)
    spent=max(0,runs-s['credit']);s['credit']=max(0,s['credit']-runs)
    if spent:
        count=(spent+fuel['cycles']-1)//fuel['cycles']
        for stack in s['stock'].values():stack['count']-=count
        s['credit']+=count*fuel['cycles']-spent
        if not fuel['count']:s['stock']={}
    s['due']=start+runs*PERIOD if (s['credit'] or s['stock']) and xp+gained<LIMIT else 0


def frame(db,cid,s):
    gear=item(db,cid,s)
    amounts={int(k):v['count'] for k,v in s['stock'].items()}
    return packet(308,['number','number','byte','string'],[gear['id'] if gear else 0,gear['type'] if gear else 0,int(bool(s['due'])),table_wire(amounts)])


def nearby(game):
    from native946_world import world
    c=game.character;n=world().npc(SCENE,NPC)
    require(not game.battle and c['map_id']==SCENE and max(abs(c['x']-n['x']//20),abs(c['y']-n['y']//20))<=12,'请到莲花洞精细鬼的炼宝炉旁操作。')


def open_furnace(game):
    nearby(game);p=game.progression
    with p.transaction() as db:
        s=read(db,p.cid);update(db,p.cid,s,int(time()));save(db,p.cid,KEY,s)
        level=experience(db,s['item'])
        return (frame(db,p.cid,s),text_notice(f'本服五种五行粉每样一份为一组，每六分钟获得100道行，超级粉可用五轮。每1000道行提高一段，最多十段，每段增加2%法宝基础数值。当前{level}道行。'))


def load_fuel(db,p,s,group):
    from native946_mall_bags import pages
    from native946_inventory_features import consume
    from native946_inventory_locks import records
    require(group in (1,2),'请选择普通或超级五行粉。')
    kinds=list(range(6010,6015)) if group==1 else list(range(6421,6426))
    require(set(map(int,s['stock'])).issubset(kinds),'请先取出原来的五行粉再更换种类。')
    held=records(db,p.cid);allowed=set(pages(db,p.cid));chosen=[]
    for k in kinds:
        stock=s['stock'].get(str(k));row=next((r for r in db.execute(
            '''SELECT i.*,coalesce(e.expires,0) bound FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id
               WHERE i.character_id=? AND i.type=? AND coalesce(e.expires,0)<=0
               AND NOT EXISTS(SELECT 1 FROM native_market_holds h WHERE h.kind=1 AND h.asset=i.id)
               ORDER BY i.page,i.slot''',(p.cid,k)) if r['page'] in allowed and r['id'] not in held and (not stock or stock['bound']==(r['bound']<0))),None)
        require(row is not None and (not stock or stock['count']<99),'须同时有五种可用的同档材料，绑定状态须与炉中物品一致，每栏上限99。')
        chosen.append(row)
    for row in chosen:
        k=row['type'];consume(db,p.cid,row['id'])
        fuel=s['stock'].setdefault(str(k),dict(count=0,cycles=POWDERS[k][1],bound=row['bound']<0));fuel['count']+=1


def companion(game,db,s,sid,now):
    from native946_canjun_roster import bound
    from native946_inventory_locks import records
    p=game.progression;pet=game.summons._owned(db,sid)
    require(s['item'] and not s['due'] and experience(db,s['item'])<LIMIT,'请先在炉内放入尚可培养的法宝并停止培养。')
    require(pet['grant_key'].startswith('capture:') and pet['level']>=20,'只能投入已捕获的20级以上野生守护。')
    from native946_player_market import is_held
    require(not is_held(db,2,sid),'请先撤销守护的交易登记。')
    require(not pet['fight'] and not pet['show'] and not bound(db,sid) and sid not in records(db,p.cid,'summon'),'请先收回出战、展示、参军或加锁的守护。')
    require(not db.execute('SELECT 1 FROM native_guardian_equipment WHERE summon_id=? UNION ALL SELECT 1 FROM native_guardian_jade WHERE summon_id=?',(sid,sid)).fetchone(),'请先卸下该守护的装备与宝玉。')
    day=(now+28800)//DAY
    require(s['day']!=day or s['count']<20,'今日已投入二十只野生守护。')
    return pet,day


def confirm(game,sid,iid,nonce):
    from native946_trial_gift import boost
    nearby(game);p=game.progression;now=int(time())
    require(getattr(game,'_furnace_pet',None)==(sid,iid,nonce),'请重新选择要投入的野生守护。')
    with p.transaction() as db:
        s=read(db,p.cid);require(s['item']==iid,'炉中法宝已经变更，请重新选择。')
        pet,day=companion(game,db,s,sid,now)
        value=pet['level']*10
        record=game.summons.release(sid)
        advance(db,iid,value+boost(db,p.cid,value,'SummonEquipExpEff',now))
        s['count']=(s['count'] if s['day']==day else 0)+1;s['day']=day
        save(db,p.cid,KEY,s);game._furnace_pet=None;game.dialog_open=False
        reply=frame(db,p.cid,s)
        from native946_guardian_score import highest_score
        from native946_progression import DATA
        score=highest_score(db,p.cid)
        return game.defer_packets(lambda:(packet(714,['summon_list','number'],[record,2]),packet(695,['number','number'],[int(DATA['attributes']['SummonScore']),score]),reply,text_notice('野生守护已助炼，道行记入炉中法宝。')))


def receive(game,mid,r):
    from native946_inventory_features import owned,give
    first=r.integer() if mid in (316,320) else r.take(1)[0] if mid in (317,321) else None
    r.finish();nearby(game);p=game.progression;now=int(time())
    with p.transaction() as db:
        s=read(db,p.cid);update(db,p.cid,s,now)
        if mid!=321:require(not s['due'],'请先停止炼宝炉培养。')
        if mid==316:
            require(not s['item'],'请先取出炉中法宝。')
            gear=owned(db,p.cid,first)
            require(eligible(gear['type']) and gear['amount']==1 and not db.execute('SELECT 1 FROM native_guardian_equipment WHERE item_id=?',(first,)).fetchone(),'请选择背包中已卸下的守护法宝。')
            require(not db.execute('SELECT 1 FROM cosmetic_expiry WHERE item_id=? AND expires>0',(first,)).fetchone(),'限时法宝不能入炉。')
            db.execute('UPDATE inventory SET page=?,slot=1 WHERE id=?',(PAGE,first));s['item']=first
        elif mid==317:load_fuel(db,p,s,first)
        elif mid==318:
            gear=item(db,p.cid,s);require(gear is not None,'炉内没有守护法宝。')
            page,slot=p.free_bag_slot()
            db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?',(page,slot,gear['id']));s['item']=0
        elif mid==319:
            require(bool(s['stock']),'炉中没有可取出的完整五行粉。')
            for k,v in s['stock'].items():give(db,p,int(k),v['count'],bound=v['bound'])
            s['stock']={}
        elif mid==320:
            pet,_=companion(game,db,s,first,now)
            token=randbelow(95000000)+30000000;game._furnace_pet=(first,s['item'],token)
            game.dialog_actions=[dict(kind='guardian_furnace_consume',sid=first,item=s['item'])]
            save(db,p.cid,KEY,s)
            return game.menu(f'将永久投入{pet["name"]}（{pet["level"]}级），按本服规则增加等级×10道行，豪华试玩期间再加50%。',['确认投入这只野生守护'],token)
        elif first==1:
            require(not s['due'] and s['item'] and (s['credit'] or s['stock']) and experience(db,s['item'])<LIMIT,'开始培养需要法宝和五行材料，且尚未达到满段。')
            s['due']=now+PERIOD
        elif first==2:s['due']=0
        else:raise ValueError('炼宝炉状态无效。')
        save(db,p.cid,KEY,s);out=frame(db,p.cid,s)
        return game.defer_packets(lambda:(out,*p.item_packets()))
