"""The 946 trial gift sold by the Aolai envoy. A purchase belongs to one account."""
import json
from pathlib import Path
from secrets import choice
from time import time
from native946_codec import packet,text_notice
from native946_role_systems import grade
from native946_story_comments import table_wire

DATA=json.loads(Path(__file__).with_name('native946_trial_gift_data.json').read_text('utf8'))
BOOK=DATA['book']
BASE=BOOK['BaseConfig']
NPC=8011
SCENE=2008
DAY=86400
SUITS=('长夜无明','渡星河','龙章凤瑑')


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_trial_gifts(
        owner TEXT PRIMARY KEY,tier INTEGER NOT NULL CHECK(tier IN (1,2)),
        recipient INTEGER REFERENCES characters(id) ON DELETE SET NULL,purchased INTEGER NOT NULL,
        expires INTEGER NOT NULL DEFAULT 0,last_day INTEGER NOT NULL DEFAULT -1,
        daily INTEGER NOT NULL DEFAULT 0,claims INTEGER NOT NULL DEFAULT 0)""")
    if 'deluxe_since' not in {r[1] for r in db.execute('PRAGMA table_info(native_trial_gifts)')}:
        db.execute('ALTER TABLE native_trial_gifts ADD COLUMN deluxe_since INTEGER NOT NULL DEFAULT 0')
        db.execute('UPDATE native_trial_gifts SET deluxe_since=? WHERE tier=2 AND recipient IS NOT NULL',(int(time()),))
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_trial_gift_recipient ON native_trial_gifts(recipient)')


def selling(now):
    from native946_server_benefits import day_number
    return 1<=day_number(now)<=28


def record(db,p):
    return db.execute('SELECT * FROM native_trial_gifts WHERE owner=?',(p.owner,)).fetchone()


def boost(db,cid,amount,field,now=None):
    if amount<=0:return 0
    now=int(time()) if now is None else now
    row=db.execute('SELECT tier FROM native_trial_gifts WHERE recipient=? AND expires>?',(cid,now)).fetchone()
    return amount*BASE[field][row[0]-1]//100 if row else 0


def require_recipient(row,cid):
    if not row or row['recipient']!=cid:raise ValueError('请先由本角色在试玩特权大使处领取账号礼包。')


def near(game):
    from native946_world import world
    c=game.character
    n=world().npc(SCENE,NPC)
    if game.battle or c['map_id']!=SCENE or max(abs(c['x']-n['x']//20),abs(c['y']-n['y']//20))>12:
        raise ValueError('请到傲来国试玩特权大使旁操作。')


def daily(row,cid,now):
    live=row and row['recipient']==cid and now<row['expires'] and row['daily']<BASE['GiftEffectTime']
    opened=bool(live and row['last_day']!=(now+28800)//DAY)
    return packet(4079,['number']*3,[int(opened),row['tier'] if live else 0,row['expires'] if live else 0])


def login(db,game):
    row=record(db,game.progression)
    now=int(time())
    game._trial_next_refresh=next_refresh(row,game.progression.cid,now)
    if not row or row['recipient']!=game.progression.cid:return ()
    return (daily(row,game.progression.cid,now),)


def next_refresh(row,cid,now):
    if not row or row['recipient']!=cid or now>=row['expires']:return 0
    return min(((now+28800)//DAY+1)*DAY-28800,row['expires'])


def tick(game):
    stamp=getattr(game,'_trial_next_refresh',0)
    if not stamp or time()<stamp:return ()
    with game.progression.transaction(write=False) as db:return login(db,game)


def grade_panel(row):
    flags={i:1 for i in range(1,len(BOOK['GradeRewardConfig'])+1) if row['claims'] & 1<<(i-1)}
    return packet(4075,['string'],[table_wire(flags)])


def menu(game):
    near(game)
    game.dialog_actions=[dict(kind='trial_gift',op=op) for op in ('buy','activate','upgrade','grade','daily')]
    return game.menu('本服开服首28天售卖，特惠688、豪华8888流光声望，升级补8200。购买后选一个角色领取。经验及每日礼包持续30天，升级保留原到期日。人物与参战守护享受胜场经验加成。豪华另加战斗凝气经验，可领成长奖并选择三款霓裳之一。本服不设排队。豪华档生效期间，莲花洞炼宝炉培养及野生守护助炼道行另加50%。',[
        BASE['NpcBuyGiftMsg'],BASE['NpcGetGiftMsg'],BASE['NpcUpdateMsg'],'领取豪华成长奖励','领取今日试玩奖励'],NPC)


def cosmetics(db,cid,tier):
    title=BASE['TitleList'][tier-1]
    db.execute('INSERT OR IGNORE INTO native_hero_titles(character_id,name,description) VALUES(?,?,?)',(cid,title,'试玩专属称谓'))
    db.execute("INSERT OR IGNORE INTO cosmetic_features(character_id,key,value,expires) VALUES(?,?,?,0)",(cid,'iconframe:'+str(DATA['frames'][title]),DATA['frames'][title]))


def sync(game,row,now,message,*frames):
    from native946_fashion_shop import FashionShop
    p=game.progression
    icon=daily(row,p.cid,now)
    game._trial_next_refresh=next_refresh(row,p.cid,now)
    return game.defer_packets(lambda:(*frames,*p.item_packets(),*FashionShop(game).frame_packets(),icon,text_notice(message)))


def action(game,op):
    from native946_inventory_features import give
    near(game);p=game.progression;now=int(time())
    if op=='menu':return menu(game)
    with p.transaction(write=op in ('activate','daily')) as db:
        row=record(db,p)
        if op=='buy':
            allowed=not row and selling(now)
            game._trial_offer=('buy',now+180) if allowed else None
            return packet(4074,['number'],[int(allowed)])
        if op=='upgrade':
            allowed=row and row['tier']==1 and row['recipient']==p.cid and now<row['expires']
            game._trial_offer=('upgrade',now+180) if allowed else None
            return packet(4076,['number'],[int(bool(allowed))])
        if op=='activate':
            if not row:raise ValueError('该账号尚未开通试玩礼包。')
            if row['expires']:raise ValueError('该账号已经有角色领取过试玩礼包。')
            if row['tier']==2:
                for kind in (47746,47747):give(db,p,kind,1,bound=True)
            cosmetics(db,p.cid,row['tier'])
            db.execute('UPDATE native_trial_gifts SET recipient=?,expires=?,deluxe_since=? WHERE owner=?',(p.cid,now+BASE['GiftEffectTime']*DAY,now if row['tier']==2 else 0,p.owner))
            return sync(game,record(db,p),now,'本角色已领取试玩特权、头像框及专属称谓。')
        require_recipient(row,p.cid)
        if op=='grade':
            if row['tier']!=2:raise ValueError('成长礼包需要豪华档。')
            return grade_panel(row)
        if op=='daily':return claim_daily(game,db,row,now)
        raise ValueError('未知试玩礼包操作。')


def claim_daily(game,db,row,now):
    from native946_server_benefits import award
    p=game.progression;require_recipient(row,p.cid)
    if row['expires']<=now or row['daily']>=BASE['GiftEffectTime']:raise ValueError('试玩每日礼包已经到期。')
    day=(now+28800)//DAY
    if row['last_day']==day:raise ValueError('今日已经领取过试玩奖励。')
    award(db,p,BASE['DayRewardItems'+str(row['tier'])])
    db.execute('UPDATE native_trial_gifts SET daily=daily+1,last_day=? WHERE owner=?',(day,p.owner))
    return sync(game,record(db,p),now,'已领取今日试玩登录奖励。')


def level_award(db,p,rows):
    from native946_fairy_catalog import ITEMS,creation
    from native946_inventory_features import give
    from native946_equipment import persist
    for kind,count,bound in rows:
        if kind!=47578:
            give(db,p,kind,count,bound=bool(bound))
            continue
        # This entry is a display placeholder. Its original tooltip promises actual unbound gear.
        for _ in range(count):
            target=choice([int(k) for k,v in ITEMS.items() if v['grade']==2])
            give(db,p,target)
            iid=db.execute('SELECT id FROM inventory WHERE character_id=? AND type=? ORDER BY id DESC LIMIT 1',(p.cid,target)).fetchone()[0]
            persist(db,p.cid,iid,*creation(target))


def receive(game,mid,r):
    from native946_shops import change_liuguang,liuguang_balance,liuguang_packets
    from native946_inventory_features import give
    arg=r.integer() if mid in (4077,4081) else None
    r.finish()
    if game.battle:raise ValueError('请在战斗结束后操作试玩礼包。')
    p=game.progression;now=int(time())
    with p.transaction() as db:
        row=record(db,p)
        if mid in (4077,4078):
            near(game)
            op='buy' if mid==4077 else 'upgrade'
            offer=getattr(game,'_trial_offer',None)
            if not offer or offer[0]!=op or now>=offer[1]:raise ValueError('请先与大使交谈并查看当前价格。')
            if op=='buy':
                if arg not in (1,2) or row or not selling(now):raise ValueError('礼包档位、账号购买资格或售卖时间不符。')
                cost=BASE['NeedTimeCredit'][arg-1]
                change_liuguang(db,p.cid,-cost)
                db.execute('INSERT INTO native_trial_gifts(owner,tier,purchased) VALUES(?,?,?)',(p.owner,arg,now))
                message='已购买试玩礼包，请选定一个角色到大使处领取。'
            else:
                require_recipient(row,p.cid)
                if row['tier']!=1 or row['expires']<=now:raise ValueError('仅生效中的特惠档可升级。')
                change_liuguang(db,p.cid,BASE['NeedTimeCredit'][0]-BASE['NeedTimeCredit'][1])
                for kind in (47746,47747):give(db,p,kind,1,bound=True)
                cosmetics(db,p.cid,2)
                db.execute('UPDATE native_trial_gifts SET tier=2,deluxe_since=? WHERE owner=?',(now,p.owner))
                message='已升级豪华礼包，原到期日与已领记录已保留。'
            game._trial_offer=None
            frames=liuguang_packets(liuguang_balance(db,p.cid))
            return sync(game,record(db,p),now,message,packet(4074 if op=='buy' else 4076,['number'],[0]),*frames)
        require_recipient(row,p.cid)
        if mid==4080:return claim_daily(game,db,row,now)
        if row['tier']!=2 or not 1<=arg<=len(BOOK['GradeRewardConfig']):raise ValueError('仅豪华档可领取指定档成长奖励。')
        mask=1<<(arg-1)
        if row['claims']&mask:raise ValueError('该档成长奖已经领取。')
        tier=BOOK['GradeRewardConfig'][arg-1]
        if grade(db,p.cid)<tier['NeedGrade']:raise ValueError('角色等级不足。')
        level_award(db,p,tier['RewardItems'])
        db.execute('UPDATE native_trial_gifts SET claims=claims|? WHERE owner=?',(mask,p.owner))
        row=record(db,p)
        return sync(game,row,now,'已领取本档成长奖励。',grade_panel(row))


def growth_item(game,iid):
    from native946_inventory_features import owned
    p=game.progression
    with p.transaction(write=False) as db:
        if owned(db,p.cid,iid)['type']!=47746:raise ValueError('请选择成长礼包。')
        row=record(db,p)
        require_recipient(row,p.cid)
        if row['tier']!=2:raise ValueError('成长礼包需要豪华档。')
        return grade_panel(row)


def attire(game,iid,selected=None):
    from native946_cosmetics import DATA as fashion
    from native946_inventory_features import consume,give,owned
    p=game.progression
    if game.battle:raise ValueError('请在战斗后打开霓裳礼包。')
    with p.transaction(write=selected is not None) as db:
        if owned(db,p.cid,iid)['type']!=47747:raise ValueError('请选择本人背包中的精选霓裳礼包。')
        options=[]
        for name in SUITS:
            candidates=[(int(k),parts) for k,parts in fashion['sets'].items() if fashion['items'].get(k,{}).get('name')=='霓裳·'+name and fashion['wearables'][str(parts[0])]['sex']==game.character['sex']]
            if candidates:options.append((name,min(candidates)[1]))
        if selected is None:
            game.dialog_actions=[dict(kind='trial_attire',item=iid,name=name) for name,_ in options]
            return game.menu('本服发放所选霓裳原色的头饰、衣服和肩饰，均为本人绑定，可按部位穿戴。',[name for name,_ in options],NPC)
        pieces=dict(options).get(selected)
        if not pieces:raise ValueError('请选择当前角色可用的霓裳。')
        consume(db,p.cid,iid)
        for k in pieces:give(db,p,k,1,bound=True)
        return game.defer_packets(lambda:(*p.item_packets(),text_notice('已获得'+selected+'三件绑定霓裳。')))
