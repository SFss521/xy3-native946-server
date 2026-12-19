"""The Classic 946 remote guild warehouse, including original Tianji manual conversion."""
from secrets import randbelow,token_hex
from time import monotonic

from native946_codec import packet,text_notice
from native946_guild_exchange import DATA,day_number,membership,spend_ticket
from native946_guilds import CORE_GROUP
from native946_inventory_features import consume,give,owned
from native946_player_market import cash
from native946_trade import MAX_CASH

RULES=DATA['warehouse']
OUTPUTS={int(k):v for k,v in RULES['outputs'].items()}
FIRST=RULES['first_page']
PAGES=range(FIRST,FIRST+RULES['local_pages'])
SLOTS=range(1,RULES['slots_per_page']+1)
REQUESTS={1106,1121,1123,2462,2463,2469}
WRITES={1121,1123}

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_warehouse(
        guild INTEGER PRIMARY KEY REFERENCES native_guilds(id) ON DELETE CASCADE,
        cash INTEGER NOT NULL DEFAULT 0 CHECK(cash>=0),fee INTEGER NOT NULL CHECK(fee BETWEEN 0 AND 10000))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_blueprints(
        id INTEGER PRIMARY KEY AUTOINCREMENT,guild INTEGER NOT NULL REFERENCES native_guilds(id) ON DELETE CASCADE,
        page INTEGER NOT NULL,grid INTEGER NOT NULL,kind INTEGER NOT NULL,amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 99),
        UNIQUE(guild,page,grid))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_blueprint_achievements(
        cid INTEGER PRIMARY KEY REFERENCES native_guild_members(character_id) ON DELETE CASCADE,
        amount INTEGER NOT NULL CHECK(amount>=0))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guild_warehouse_draws(
        guild INTEGER REFERENCES native_guilds(id) ON DELETE CASCADE,
        cid INTEGER REFERENCES characters(id) ON DELETE CASCADE,day INTEGER NOT NULL,
        PRIMARY KEY(guild,cid,day))''')

def settings(db,guild):
    row=db.execute('SELECT cash,fee FROM native_guild_warehouse WHERE guild=?',(guild,)).fetchone()
    return tuple(row) if row else (0,RULES['default_draw_fee'])

def core(member):
    return member['master']==member['character_id'] or member['member_group']==CORE_GROUP

def lots(db,guild):
    return [dict(r) for r in db.execute('SELECT id,kind AS type,page,grid,amount FROM native_guild_blueprints '
                                       'WHERE guild=? ORDER BY page,grid',(guild,))]

def panel(game,db,member,*,open_window=False):
    from native946_guilds import RECRUITER
    guild=member['guild_id'];records=lots(db,guild)
    if open_window:
        game._guild_depot=dict(guild=guild,token=token_hex(16),until=monotonic()+300)
    return packet(1075,['number',('array','org_item_data'),'byte','byte','number'],
                  [RECRUITER[1],records,1 if core(member) else 2,len(PAGES),settings(db,guild)[0]])

def require_window(game,member):
    view=getattr(game,'_guild_depot',None)
    if not view or view['guild']!=member['guild_id'] or view['until']<=monotonic():
        raise ValueError('请从帮派总览重新打开仓库。')
    return view

def achievement(db,cid):
    row=db.execute('SELECT amount FROM native_guild_blueprint_achievements WHERE cid=?',(cid,)).fetchone()
    return row[0] if row else 0

def deposit(game,db,member,item,page,view):
    from native946_role_arts import tianji
    cid=game.progression.cid;guild=member['guild_id']
    obj=owned(db,cid,item)
    if obj['type'] not in OUTPUTS or page not in PAGES:raise ValueError('请选择天机工坊的四种器械或建筑秘籍及有效的仓库页。')
    if db.execute('SELECT 1 FROM cosmetic_expiry WHERE item_id=? AND expires<>0',(item,)).fetchone():
        raise ValueError('绑定或限时秘籍不能捐入公共仓库。')
    kind=OUTPUTS[obj['type']]
    current=lots(db,guild)
    stack=next((r for r in current if r['page']==page and r['type']==kind and r['amount']<99),None)
    if stack is None:
        occupied={r['grid'] for r in current if r['page']==page}
        pos=next((i for i in SLOTS if i not in occupied),None)
        if pos is None:raise ValueError('当前仓库页已满，请选择其他页面。')
        db.execute('INSERT INTO native_guild_blueprints(guild,page,grid,kind,amount) VALUES(?,?,?,?,1)',(guild,page,pos,kind))
    else:
        db.execute('UPDATE native_guild_blueprints SET amount=amount+1 WHERE id=?',(stack['id'],))
    spend_ticket(db,cid,view['token']+'-'+str(item))
    consume(db,cid,item)
    db.execute('''INSERT INTO native_guild_blueprint_achievements VALUES(?,1000)
        ON CONFLICT(cid) DO UPDATE SET amount=amount+1000''',(cid,))
    bonus=417 in tianji(db,cid)['active']
    if bonus:
        db.execute('''INSERT INTO native_guild_donation_credit VALUES(?,?,1000)
            ON CONFLICT(cid,day) DO UPDATE SET credit=credit+1000''',(cid,day_number()))
    return text_notice('秘籍已制成一份图纸，获得1000帮派成就'+('和1000神行帮贡。' if bonus else '。'))

def deliver(game,db,member,row,quantity):
    guild=member['guild_id']
    give(db,game.progression,row['type'],quantity)
    if row['amount']==quantity:
        db.execute('DELETE FROM native_guild_blueprints WHERE id=? AND guild=?',(row['id'],guild))
    else:
        db.execute('UPDATE native_guild_blueprints SET amount=amount-? WHERE id=? AND guild=?',(quantity,row['id'],guild))

def prompt(game,member,action,message,label,quoted):
    token=(1<<30)+randbelow(1<<29)
    game._guild_depot_input=dict(guild=member['guild_id'],token=token,ticket=token_hex(16),action=action,
                                until=monotonic()+180,quoted=quoted)
    return packet(1023,[('array','npc_chat'),('array','string'),('array','number'),'number','number'],
                  [[dict(chat_msg=message,speaker=0)],[label],[0],token,0])

def receive(game,mid,r):
    args=(r.integer(),r.integer()) if mid in (1121,1123) else ()
    r.finish()
    with game.progression.transaction(write=mid in WRITES) as db:
        member=membership(game,db);guild=member['guild_id']
        if mid==1106:return panel(game,db,member,open_window=True)
        view=require_window(game,member)
        balance,fee=settings(db,guild)
        if mid==2463:
            if member['master']!=game.progression.cid:raise ValueError('仅帮主可以设置仓库抽奖费用。')
            return prompt(game,member,mid,f'当前每次{fee}两，可设0至10000两。普通帮众每天可抽一份库存图纸。','每次抽奖费用',fee)
        if mid==2469:
            if not core(member):raise ValueError('仅帮派核心可以提取仓库现金。')
            if not balance:raise ValueError('仓库当前没有可提取的抽奖收入。')
            return prompt(game,member,mid,f'仓库可提取{balance}两，输入要领取的金额。','提取金额',balance)
        if mid==2462:
            if core(member):raise ValueError('核心成员可直接取图。')
            if not lots(db,guild):raise ValueError('仓库目前没有可抽的物品。')
            if db.execute('SELECT 1 FROM native_guild_warehouse_draws WHERE guild=? AND cid=? AND day=?',
                          (guild,game.progression.cid,day_number())).fetchone():raise ValueError('今天已经抽过仓库物品。')
            return prompt(game,member,mid,f'每人每天一次，付{fee}两从实际库存等概率抽取一份。输入此次价格确认。','确认费用',fee)
        if mid==1121:
            notice=deposit(game,db,member,*args,view)
        else:
            if not core(member):raise ValueError('仅帮派核心可以直接取出物品。')
            page,item=args
            row=next((v for v in lots(db,guild) if v['page']==page and v['id']==item),None)
            if row is None:raise ValueError('所选图纸已移动或取出。')
            deliver(game,db,member,row,row['amount'])
            notice=text_notice('已取出所选图纸。')
        updated=panel(game,db,member)
        return game.defer_packets(lambda:(*game.progression.item_packets(),updated,notice),fallback=(updated,notice))

def save_input(game,r):
    count=r.take(1)[0]
    if count not in (0,1):raise ValueError('仓库输入格式无效。')
    value=r.string().decode('ascii') if count else None
    token=r.integer();r.finish()
    session=getattr(game,'_guild_depot_input',None)
    if not session or session['token']!=token or session['until']<=monotonic():raise ValueError('请重新打开仓库操作。')
    if value is None:
        game._guild_depot_input=None
        return packet(1183,['string'],['dlg_npc_chat'])
    if not value.isascii() or not value.isdecimal() or len(value)>13:raise ValueError('请输入有效的整数金额。')
    n=int(value);p=game.progression
    with p.transaction() as db:
        member=membership(game,db);guild=member['guild_id']
        if guild!=session['guild']:raise ValueError('帮派归属已经变化。')
        balance,fee=settings(db,guild)
        spend_ticket(db,p.cid,session['ticket'])
        db.execute('INSERT OR IGNORE INTO native_guild_warehouse(guild,fee) VALUES(?,?)',(guild,fee))
        action=session['action']
        if action==2463:
            if member['master']!=p.cid or n>RULES['max_draw_fee'] or fee!=session['quoted']:
                raise ValueError('帮主权限、原价或设置范围已变化。')
            db.execute('UPDATE native_guild_warehouse SET fee=? WHERE guild=?',(n,guild))
            notice=text_notice(f'每次仓库抽奖已设为{n}两。')
        elif action==2469:
            if not core(member) or not 0<n<=min(balance,session['quoted']):raise ValueError('权限或可提余额不足。')
            cash(db,p.cid,n)
            db.execute('UPDATE native_guild_warehouse SET cash=cash-? WHERE guild=?',(n,guild))
            notice=text_notice(f'已从仓库领取{n}两。')
        else:
            if core(member) or n!=fee or n!=session['quoted'] or balance+n>MAX_CASH:
                raise ValueError('抽奖资格、费用或仓库余额已变化。')
            stock=lots(db,guild);total=sum(row['amount'] for row in stock)
            if not total:raise ValueError('仓库已经抽空。')
            if not db.execute('INSERT OR IGNORE INTO native_guild_warehouse_draws VALUES(?,?,?)',
                              (guild,p.cid,day_number())).rowcount:raise ValueError('今天已经抽过仓库物品。')
            pick=randbelow(total)
            for row in stock:
                if pick<row['amount']:break
                pick-=row['amount']
            cash(db,p.cid,-n);deliver(game,db,member,row,1)
            db.execute('UPDATE native_guild_warehouse SET cash=cash+? WHERE guild=?',(n,guild))
            notice=text_notice(f"仓库抽得{DATA['items'][str(row['type'])]['name']}一份，花费{n}两。")
        result=panel(game,db,member)
        close=packet(1183,['string'],['dlg_npc_chat'])
        return game.defer_packets(lambda:(close,*p.attribute_packets(),*p.item_packets(),result,notice),fallback=(close,result,notice))

def organize(game,asset,nid,direction,page,grid):
    from native946_guilds import RECRUITER
    if nid!=RECRUITER[1] or direction!=2 or page not in PAGES or grid not in SLOTS:
        raise ValueError('仓库整理位置无效。')
    with game.progression.transaction() as db:
        member=membership(game,db);guild=member['guild_id']
        require_window(game,member)
        if not core(member):raise ValueError('仅帮派核心可整理仓库。')
        stock=lots(db,guild)
        row=next((v for v in stock if v['id']==asset),None)
        if not row:raise ValueError('所选物品不在本帮仓库。')
        target=next((v for v in stock if v['page']==page and v['grid']==grid),None)
        if target and target['id']==asset:return None
        if target and target['type']==row['type'] and target['amount']<99:
            count=min(99-target['amount'],row['amount'])
            db.execute('UPDATE native_guild_blueprints SET amount=amount+? WHERE id=?',(count,target['id']))
            if row['amount']==count:db.execute('DELETE FROM native_guild_blueprints WHERE id=?',(asset,))
            else:db.execute('UPDATE native_guild_blueprints SET amount=amount-? WHERE id=?',(count,asset))
        else:
            if target:db.execute('UPDATE native_guild_blueprints SET grid=0 WHERE id=?',(target['id'],))
            db.execute('UPDATE native_guild_blueprints SET page=?,grid=? WHERE id=?',(page,grid,asset))
            if target:db.execute('UPDATE native_guild_blueprints SET page=?,grid=? WHERE id=?',(row['page'],row['grid'],target['id']))
        return None
