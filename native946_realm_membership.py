"""Account-owned play points and month cards for the local Classic realm."""
import json
from pathlib import Path
from time import time

from native946_codec import packet, text_notice

RULES = json.loads(Path(__file__).with_suffix('.json').read_text('utf8'))
PRICES = RULES['prices']
PERIOD = RULES['period_days'] * 86400
MONTH, YEAR, MINI, UPGRADE = 3, 4, 5, 6
PRODUCTS = {MONTH:'month_card', YEAR:'year_card', MINI:'mini_month_card', UPGRADE:'mini_month_card_up'}
REQUESTS = {1347, 1370, 1482, 2431, 4308}
WRITES = {1347, 1370, 1482}


def schema(db):
    from native946_membership_rewards import schema as reward_schema
    reward_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_realm_memberships (
        owner TEXT PRIMARY KEY REFERENCES accounts(username) ON DELETE CASCADE,
        spent INTEGER NOT NULL DEFAULT 0 CHECK(spent>=0), card INTEGER NOT NULL DEFAULT 0,
        expires INTEGER NOT NULL DEFAULT 0, auto INTEGER NOT NULL DEFAULT 0 CHECK(auto IN (0,1)))''')


def account(db, owner):
    row = db.execute('SELECT * FROM native_realm_memberships WHERE owner=?',(owner,)).fetchone()
    return dict(row) if row else dict(owner=owner,spent=0,card=0,expires=0,auto=0)


def balance(db, row):
    owner = row['owner']
    wins = db.execute('SELECT count(*) FROM battle_results WHERE owner=? AND victory=1 AND experience>0',(owner,)).fetchone()[0]
    chapters = db.execute("""SELECT count(*) FROM native_campaign_runs r JOIN characters c ON c.id=r.character_id
        WHERE r.state='completed' AND c.owner=?""",(owner,)).fetchone()[0]
    return max(0, wins*RULES['win_points'] + chapters*RULES['chapter_points'] - row['spent'])


def store(db, row):
    db.execute('''INSERT INTO native_realm_memberships(owner,spent,card,expires,auto)
        VALUES(:owner,:spent,:card,:expires,:auto) ON CONFLICT(owner) DO UPDATE SET
        spent=excluded.spent,card=excluded.card,expires=excluded.expires,auto=excluded.auto''',row)


def convert(db, row, kind, now, points):
    if kind not in PRODUCTS:
        raise ValueError('月卡种类无效。')
    active = row['expires'] > now
    if kind == UPGRADE:
        if not active or row['card'] != MINI:
            raise ValueError('需要有效的小月卡才可升级。')
    elif active:
        raise ValueError('本账号已有有效月卡或年卡。')
    prefix = PRODUCTS[kind]
    cost, gift = PRICES[prefix+'_price'], PRICES[prefix+'_gift']
    if points < cost:
        raise ValueError('本服游戏点不足，可通过战斗获胜和剧情通关积累。')
    if kind != UPGRADE:
        row['expires'] = now + PERIOD * (RULES['year_periods'] if kind == YEAR else 1)
    row.update(card=MONTH if kind == UPGRADE else kind, spent=row['spent']+cost)
    store(db,row)
    if kind==YEAR:
        from native946_featured_signin import annual_purchase
        annual_purchase(db,row['owner'],now)
    db.execute('''INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,?)
        ON CONFLICT(owner) DO UPDATE SET yubo=yubo+excluded.yubo''',(row['owner'],gift))
    return cost


def renew(db,row,now,points):
    if row['auto'] and row['expires']<=now and points>=PRICES['month_card_price']:
        return convert(db,row,MONTH,now,points)
    return 0


def on_login(game):
    p = game.progression
    with p.transaction(write=False) as db:
        owner = account(db,p.owner)
    now = int(time())
    if owner['auto'] and owner['expires'] <= now:
        with p.transaction() as db:
            row = account(db,p.owner)
            renew(db,row,now,balance(db,row))


def receive(game,mid,reader):
    value = reader.take(1)[0] if mid==1482 else reader.integer() if mid in (1347,1370) else None
    reader.finish()
    p = game.progression
    now = int(time())
    with p.transaction(write=mid in WRITES) as db:
        row = account(db,p.owner)
        if mid==2431:
            return packet(2428,['number'],[row['spent']])
        if mid==4308:
            return packet(4307,['number'],[int(row['card']==YEAR and row['expires']>now)])
        points = balance(db,row)
        index = value if mid==1482 else 1
        if mid==1482:
            points -= renew(db,row,now,points)
        elif mid==1370:
            points -= convert(db,row,value,now,points)
        else:
            if value not in (0,1):
                raise ValueError('自动续费开关无效。')
            if value and row['expires']<=now:
                points -= convert(db,row,MONTH,now,points)
            row['auto'] = value
            store(db,row)
        result = packet(1308,['byte','month_card_price_info','number','number','number'],
                        [index,PRICES,points,row['auto'],int(row['card']==MINI and row['expires']>now)])
        msg = '本服月卡使用游戏点兑换，战斗胜利及剧情通关可得游戏点。'
        if mid!=1482:
            from native946_cosmetics import wallet_balance
            return result, packet(814,['number'],[wallet_balance(db,p.owner)[0]]), text_notice(msg)
        return result, text_notice(msg)
