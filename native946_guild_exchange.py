"""Classic exchange/donation and local guild material market for native 946 panels."""
import json
from pathlib import Path
from secrets import token_hex
from time import monotonic, time

from native946_codec import packet, text_notice
from native946_guilds import _membership
from native946_inventory_features import consume, give, owned

DATA=json.loads(Path(__file__).with_name('native946_guild_exchange_data.json').read_text('utf8'))
RULES=DATA['local_rules']
WEIGHTS={s:{int(k):v for k,v in DATA[f'style{s}'].items()} for s in (1,2)}
PRICES={int(k):v for k,v in RULES['trade_prices'].items()}
REQUESTS={1127,1128,3163,3164}
WRITES=REQUESTS-{3164}

def schema(db):
    from native946_guild_warehouse import schema as warehouse_schema
    warehouse_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_daily_science(
        guild_id INTEGER REFERENCES native_guilds(id) ON DELETE CASCADE,day INTEGER,
        amount INTEGER NOT NULL CHECK(amount BETWEEN 0 AND 2000),PRIMARY KEY(guild_id,day))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_donation_credit(
        cid INTEGER REFERENCES native_guild_members(character_id) ON DELETE CASCADE,day INTEGER,
        credit INTEGER NOT NULL CHECK(credit>0),PRIMARY KEY(cid,day))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_exchange_receipts(
        cid INTEGER PRIMARY KEY REFERENCES native_guild_members(character_id) ON DELETE CASCADE,
        ticket TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_spent_tickets(
        token TEXT PRIMARY KEY,cid INTEGER REFERENCES native_guild_members(character_id) ON DELETE CASCADE,
        expires INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS guild_ticket_expiry ON native_guild_spent_tickets(expires)')
    db.execute('INSERT OR IGNORE INTO native_guild_spent_tickets SELECT ticket,cid,? FROM native_guild_exchange_receipts',(int(time())+300,))
    db.execute('DELETE FROM native_guild_exchange_receipts')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_goods(
        guild_id INTEGER REFERENCES native_guilds(id) ON DELETE CASCADE,kind INTEGER,
        amount INTEGER NOT NULL CHECK(amount>=0),PRIMARY KEY(guild_id,kind))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_market_stock(
        kind INTEGER PRIMARY KEY,day INTEGER NOT NULL,amount INTEGER NOT NULL CHECK(amount>=0))''')

def day_number():return (int(time())+8*3600)//86400

def credits(db,cid,day=None):
    today=day_number() if day is None else day
    monday=today-(today+3)%7
    return tuple(db.execute('SELECT coalesce(sum(credit),0),coalesce(sum(CASE WHEN day>=? THEN credit END),0) '
                            'FROM native_guild_donation_credit WHERE cid=?',(monday,cid)).fetchone())

def roster_credits(db,guild):
    today=day_number()
    monday=today-(today+3)%7
    return {r[0]:(r[1],r[2]) for r in db.execute('''SELECT d.cid,sum(d.credit),
        sum(CASE WHEN d.day>=? THEN d.credit ELSE 0 END) FROM native_guild_donation_credit d
        JOIN native_guild_members m ON m.character_id=d.cid WHERE m.guild_id=? GROUP BY d.cid''',(monday,guild))}

def science(db,guild,day):
    row=db.execute('SELECT amount FROM native_guild_daily_science WHERE guild_id=? AND day=?',(guild,day)).fetchone()
    return row[0] if row else 0

def membership(game,db):
    member=_membership(db,game.progression.cid)
    if not member:raise ValueError('请先加入帮派。')
    if game.battle is not None:raise ValueError('请先结束战斗。')
    return member

def draft(game,guild,operation):
    game._guild_exchange=(guild,operation,day_number(),monotonic()+300,token_hex(16))

def claim(game,db,guild,operation):
    record=getattr(game,'_guild_exchange',None)
    if not record or record[:3]!=(guild,operation,day_number()) or record[3]<monotonic():
        raise ValueError('请重新打开对应的帮派窗口。')
    spend_ticket(db,game.progression.cid,record[4])

def spend_ticket(db,cid,token):
    stamp=int(time())
    db.execute('DELETE FROM native_guild_spent_tickets WHERE expires<?',(stamp,))
    if not db.execute('INSERT OR IGNORE INTO native_guild_spent_tickets VALUES(?,?,?)',(token,cid,stamp+600)).rowcount:
        raise ValueError('这次操作已办理，请重新打开窗口。')

def pairs(reader):
    result=[(reader.integer(),reader.integer()) for _ in range(reader.take(1)[0])]
    if not result or any(k<=0 or n<=0 for k,n in result) or len(dict(result))!=len(result):
        raise ValueError('请选择有效的数量，每项只提交一次。')
    return result

def item_panel(db,guild,style,day):
    return packet(3165,['number','number'],[science(db,guild,day),style])

def donate(game,db,guild,style,items,day):
    p=game.progression
    amount=0
    for iid,n in items:
        item=owned(db,p.cid,iid)
        weight=WEIGHTS[style].get(item['type'])
        if not weight or n>item['amount']:raise ValueError('所选物品或数量不符合当前兑换表。')
        amount+=weight*n
    if style==1:
        if amount%5:raise ValueError('请将本次武侯图折算数量凑成五的倍数。')
        count=amount//5
        notice=text_notice(f'兑换获得上古药经残卷{count}本。')
    else:
        gained=amount*RULES['science_per_weight']
        if science(db,guild,day)+gained>RULES['daily_science_per_guild']:
            raise ValueError('本次捐献将超出全帮今日科技上限，请减少材料。')
        credit=amount*20
        db.execute('INSERT OR IGNORE INTO native_guild_resources(guild_id) VALUES(?)',(guild,))
        db.execute('UPDATE native_guild_resources SET science=science+? WHERE guild_id=?',(gained,guild))
        db.execute('''INSERT INTO native_guild_daily_science VALUES(?,?,?)
            ON CONFLICT(guild_id,day) DO UPDATE SET amount=amount+excluded.amount''',(guild,day,gained))
        db.execute('''INSERT INTO native_guild_donation_credit VALUES(?,?,?)
            ON CONFLICT(cid,day) DO UPDATE SET credit=credit+excluded.credit''',(p.cid,day,credit))
        notice=text_notice(f'捐献获得{credit}帮贡，本帮科技增加{gained}。')
    for iid,n in items:consume(db,p.cid,iid,n)
    if style==1:give(db,p,46981,count)
    close=packet(1183,['string'],['dlg_org_exchange_panel'])
    return game.defer_packets(lambda:(close,*p.item_packets(),notice),fallback=(close,notice))

def held(db,guild):
    from native946_guild_construction import resources
    base=resources(db,guild)
    goods=dict(db.execute('SELECT kind,amount FROM native_guild_goods WHERE guild_id=?',(guild,)))
    return {**goods,1:base['wood'],2:base['stone'],3:base['rice']}

def resource_rows(db,guild):
    stock=held(db,guild)
    return [dict(var_name=name,now_num=stock.get(k,0),max_num=RULES['guild_material_capacity'])
            for k,name in [(1,'木材'),(2,'石料'),(3,'粮食')]]

def market_stock(db,day):
    saved=dict(db.execute('SELECT kind,amount FROM native_guild_market_stock WHERE day=?',(day,)))
    return {k:saved.get(k,RULES['daily_market_stock_per_type']) for k in PRICES}

def price(kind,buy):
    return PRICES[kind] if buy else PRICES[kind]*RULES['sale_percent']//100

def fund_ceiling(db,guild):
    from native946_guild_construction import _buildings,fund_limit
    return max(RULES['founding_fund_limit'],fund_limit(_buildings(db,guild),int(time())))

def at_npc(game,action):
    from native946_guilds import _near_recruiter,RECRUITER
    from native946_npc_services import NpcServices
    from native946_refinement import debit
    _near_recruiter(game)
    with game.progression.transaction(write=action=='confirm_deposit') as db:
        member=membership(game,db);guild=member['guild_id'];p=game.progression
        if action=='deposit':
            draft(game,guild,'deposit')
            return NpcServices(game)._menu(RECRUITER[1],f"将本人现金{RULES['deposit']}两存入帮派资金？",
                [('确认捐资',dict(kind='guild_intro',op='confirm_deposit')),('取消',dict(kind='close_dialogue'))])
        if action=='confirm_deposit':
            claim(game,db,guild,'deposit')
            total=RULES['deposit']
            db.execute('INSERT OR IGNORE INTO native_guild_resources(guild_id) VALUES(?)',(guild,))
            if not db.execute('UPDATE native_guild_resources SET fund=fund+? WHERE guild_id=? AND fund+?<=?',
                              (total,guild,total,fund_ceiling(db,guild))).rowcount:raise ValueError('帮派金库容量不足。')
            debit(db,p.cid,total)
            notice=text_notice(f'已向帮派金库存入{total}两。')
            return game.defer_packets(lambda:(*p.attribute_packets(),notice),fallback=(notice,))
        if action not in ('buy_goods','sell_goods') or member['master']!=p.cid:
            raise ValueError('只有帮主可买卖帮派物资。')
        buy=action=='buy_goods';draft(game,guild,1127 if buy else 1128)
        stock=market_stock(db,day_number()) if buy else held(db,guild)
        return packet(1080 if buy else 1081,[('array','org_material')],
                      [[dict(id=k,total=stock.get(k,0),price=price(k,buy)) for k in PRICES]])

def trade(game,db,guild,mid,items,day):
    from native946_guilds import _near_recruiter
    from native946_guild_construction import resources
    _near_recruiter(game)
    buy=mid==1127;stock=held(db,guild);market=market_stock(db,day)
    if any(k not in PRICES for k,_ in items):raise ValueError('物资编号未列入集市。')
    total=sum(price(k,buy)*n for k,n in items)
    fund=resources(db,guild)['fund']+(-total if buy else total)
    if fund<0 or (not buy and fund>fund_ceiling(db,guild)):raise ValueError('帮派资金不足或金库容量不足。')
    for kind,quantity in items:
        change=quantity if buy else -quantity
        current=stock.get(kind,0)+change
        market[kind]-=change
        if current<0 or market[kind]<0 or (buy and current>RULES['guild_material_capacity']):
            raise ValueError('库存不足或已超出本帮的储存上限。')
        stock[kind]=current
    db.execute('INSERT OR IGNORE INTO native_guild_resources(guild_id) VALUES(?)',(guild,))
    db.execute('UPDATE native_guild_resources SET fund=?,wood=?,stone=? WHERE guild_id=?',
               (fund,stock[1],stock[2],guild))
    db.executemany('''INSERT INTO native_guild_goods VALUES(?,?,?) ON CONFLICT(guild_id,kind)
        DO UPDATE SET amount=excluded.amount''',[(guild,k,stock[k]) for k,n in items if k not in (1,2)])
    db.executemany('''INSERT INTO native_guild_market_stock VALUES(?,?,?) ON CONFLICT(kind)
        DO UPDATE SET day=excluded.day,amount=excluded.amount''',[(k,day,market[k]) for k,n in items])
    return text_notice(f'帮派物资交易完成，成交{total}两，金库现有{fund}两。')

def receive(game,mid,reader):
    items=None if mid==3164 else pairs(reader)
    style=reader.integer() if mid in (3163,3164) else None
    reader.finish()
    day=day_number()
    with game.progression.transaction(write=mid in WRITES) as db:
        member=membership(game,db);guild=member['guild_id']
        if mid in (3163,3164):
            if style not in WEIGHTS:raise ValueError('帮派兑换类型无效。')
            if mid==3164:
                draft(game,guild,style)
                return item_panel(db,guild,style,day)
            claim(game,db,guild,style)
            return donate(game,db,guild,style,items,day)
        if member['master']!=game.progression.cid:raise ValueError('只有帮主可买卖帮派物资。')
        claim(game,db,guild,mid)
        return trade(game,db,guild,mid,items,day)
