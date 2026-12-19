"""Classic counters backed by the same stock and cash ledger as the chamber NPC."""
from secrets import token_hex
from time import monotonic

from native946_afei_society import CHAMBER,CLOSE,OPEN_CASH,OPEN_LEVEL,Chamber,spend_cash
from native946_counter_pages import PROSPERITY,check,pages,stats
from native946_codec import packet
from native946_role_systems import save,state

ITEM=1
GUARDIAN=2
LIMIT=12

def meta(db,cid):
    return state(db,cid,'item_shop_settings',dict(name='',description=''))

def info(db,owner):
    row=db.execute('SELECT s.*,c.name AS player FROM native_afei_shops s JOIN characters c ON c.id=s.owner WHERE s.owner=?',(owner,)).fetchone()
    if row is None:raise ValueError('这间物品商铺尚未开设。')
    from native946_shop_transfers import listed
    settings=meta(db,owner)
    return dict(row,on_sale=int(bool(listed(db,owner,1))),counters=pages(db,owner,ITEM),name=settings['name'] or row['player']+'的物品商铺',description=settings['description'])

def new_session(game,kind,shop=None):
    game.npc_service_session=dict(kind='guardian_shop_window',scene=game.character['map_id'],npc=CHAMBER[1],
        expires=monotonic()+300,shop=shop,quotes={},item_window=kind,edit_description=kind=='owner',
        remote_chamber=Chamber(game).is_remote(),transfer_window=token_hex(12))
    return game.npc_service_session

def header(shop):
    return packet(1818,['shop_setting',('array','counter_stat')],[dict(id=shop['owner'],type=ITEM,
        name=shop['name'],money=shop['proceeds'],point=PROSPERITY,desc=shop['description'],on_sale=shop['on_sale']),stats(shop['counters'])])

def enter(game,action):
    p=game.progression
    if action=='native_item_open':
        new_session(game,'open')
        return CLOSE,packet(1814,['number','number','string'],[CHAMBER[1],OPEN_CASH,f'{OPEN_LEVEL}级可以开店。'])
    if action=='native_item_browse':
        new_session(game,'browse')
        with p.transaction(write=False) as db:return CLOSE,catalog(db,p.cid,1)
    with p.transaction(write=False) as db:shop=info(db,p.cid)
    new_session(game,'owner',p.cid)['shown_counters']=shop['counters']
    return CLOSE,header(shop)

def catalog(db,cid,page):
    if page<1:raise ValueError('页码无效。')
    rows=db.execute('SELECT s.owner FROM native_afei_shops s WHERE s.open=1 AND s.owner<>? AND EXISTS '
       '(SELECT 1 FROM native_afei_shop_goods g WHERE g.owner=s.owner AND g.price%g.quantity=0) ORDER BY s.owner',(cid,)).fetchall()
    maximum=max(1,(len(rows)+9)//10)
    page=min(page,maximum)
    shops=[info(db,r['owner']) for r in rows[(page-1)*10:page*10]]
    records=[dict(id=s['owner'],type=ITEM,name=s['name'],valid_count=len(s['counters']),total_count=len(s['counters']),owner_name=s['player']) for s in shops]
    return packet(1812,['number']*5+[('array','shop_info')],[PROSPERITY,0,ITEM,page,maximum,records])

def counter(db,session,owner,own,page=1):
    check(db,owner,ITEM,page)
    if own:session['shown_counters']=pages(db,owner,ITEM)
    from native946_progression import DATA
    # Old NPC prices are totals per lot. Keep non-divisible lots available at
    # their exact original price through that NPC and visible to their owner.
    goods=[]
    quotes={}
    for row in db.execute('SELECT * FROM native_afei_shop_goods WHERE owner=? AND counter=? ORDER BY id',(owner,page)):
        price,rest=divmod(row['price'],row['quantity'])
        if rest and not own:continue
        price=0 if rest else price
        goods.append(dict(id=row['id'],type=row['kind'],name=DATA['items'][str(row['kind'])]['name'],
                          page=page,grid=len(goods)+1,amount=row['quantity'],price=price,usable=1))
        quotes[row['id']]=(price,row['quantity'])
    session.update(shop=owner,quotes=quotes,counter_page=page)
    return packet(1811,['number','number',('array','shop_item')],[owner,page,goods])

def refreshed(game,*replies):
    p=game.progression
    p._cached_snapshot=None
    return game.defer_packets(lambda:(*replies,*p.item_packets(),*p.attribute_packets()))

def stock_item(db,owner,iid,unit,page):
    from native946_inventory_features import consume,owned
    from native946_trade import INSTANCE_TYPES,Trade
    item=owned(db,owner,iid)
    Trade.validate(db,owner,0,[item])
    if item['type'] in INSTANCE_TYPES or db.execute('SELECT 1 FROM native_equipment WHERE item_id=?',(iid,)).fetchone():
        raise ValueError('有独立属性或已被占用的物品无法存入普通物品柜台。')
    if db.execute('SELECT count(*) FROM native_afei_shop_goods WHERE owner=? AND counter=?',(owner,page)).fetchone()[0]>=LIMIT:
        raise ValueError('物品柜台已满。')
    total=unit*item['amount']
    if total>1_000_000_000:raise ValueError('整格商品总价过高。')
    fee=min(total//20,1000)
    if not db.execute('UPDATE native_afei_shops SET proceeds=proceeds-? WHERE owner=? AND proceeds>=?',(fee,owner,fee)).rowcount:
        raise ValueError('请先存入足够的运营资金以支付保管费。')
    consume(db,owner,iid,item['amount'])
    db.execute('INSERT INTO native_afei_shop_goods(owner,kind,quantity,price,counter) VALUES(?,?,?,?,?)',(owner,item['type'],item['amount'],total,page))

def place_goods(db,p,row,n):
    from native946_temp_inventory import place,bag_capacity
    if place(db,p,row['kind'],n,bag_capacity(db,p.cid)):raise ValueError('背包空间不足。')

def transfer(db,session,shop,mid,amount):
    owner=shop['owner']; funds=shop['proceeds']
    last=state(db,owner,'item_shop_transfer')
    common=dict(window=session['transfer_window'],op=mid,amount=amount)
    if last==dict(common,balance=funds):return funds
    if mid==1842:
        spend_cash(db,owner,amount)
        funds+=amount
    elif funds>=amount:
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(amount,owner))
        funds-=amount
    else:raise ValueError('运营资金不足。')
    db.execute('UPDATE native_afei_shops SET proceeds=? WHERE owner=?',(funds,owner))
    save(db,owner,'item_shop_transfer',dict(common,balance=funds))
    return funds

def receive(game,mid,reader,session):
    from native946_friends import clean_text
    p=game.progression; cid=p.cid
    if session['item_window']=='open':
        if mid!=1847 or session.get('remote_chamber'):raise ValueError('请先打开商会开店窗口。')
        kind,name=reader.integer(),clean_text(reader.string(),24)
        reader.finish()
        if kind not in (ITEM,GUARDIAN):raise ValueError('商铺类别无效。')
        table='native_afei_shops' if kind==ITEM else 'native_guardian_shops'
        with p.transaction() as db:
            if db.execute('SELECT level FROM characters WHERE id=?',(cid,)).fetchone()[0]<OPEN_LEVEL or db.execute('SELECT 1 FROM '+table+' WHERE owner=?',(cid,)).fetchone():
                raise ValueError('等级不足或已经开设该类商铺。')
            spend_cash(db,cid,OPEN_CASH)
            db.execute('INSERT INTO '+table+'(owner,open) VALUES(?,1)',(cid,))
            if kind==ITEM:
                save(db,cid,'item_shop_settings',dict(name=name,description=''))
                result=header(info(db,cid))
                new_session(game,'owner',cid)['shown_counters']=pages(db,cid,ITEM)
            else:
                from native946_guardian_chamber import GuardianChamber
                save(db,cid,'guardian_shop_name',dict(text=name))
                result=GuardianChamber(game).execute(CHAMBER[1],dict(op='native_description'))
        return refreshed(game,result)
    if mid==1849:
        kind,page=reader.integer(),reader.integer()
        reader.finish()
        if kind==GUARDIAN:
            from native946_guardian_chamber import GuardianChamber
            result=GuardianChamber(game).native_catalog(kind,page)
            session.pop('item_window');session.update(edit_description=False,shop=None,quotes={})
            return result
        if kind!=ITEM:raise ValueError('物品商铺类别无效。')
        with p.transaction(write=False) as db:return catalog(db,cid,page)
    owner=reader.integer()
    own=session['item_window']=='owner'
    if own and (owner!=cid or session.get('remote_chamber')):raise ValueError('只能管理自己的物品柜台。')
    with p.transaction(write=mid in (1839,1842,1843,1846,1851,1853,1854)) as db:
        shop=info(db,owner)
        if not own and (not shop['open'] or owner==cid):raise ValueError('商铺正在歇业或属于自己。')
        if mid==1844:
            reader.finish()
            return packet(1807,['number','string'],[owner,shop['description']])
        if mid==1845 and not own:
            if reader.integer()!=0:raise ValueError('物品商店操作无效。')
            reader.finish()
            session.pop('last_purchase',None)
            return packet(1810,['shop_buy',('array','number')],[dict(id=owner,type=ITEM,name=shop['name'],owner_name=shop['player'],owner_id=owner,showid=owner),shop['counters']]),counter(db,session,owner,False)
        if owner!=session.get('shop'):raise ValueError('请先打开这个物品柜台。')
        if mid==1841:
            page=reader.integer();reader.finish()
            return counter(db,session,owner,own,page)
        if mid==1839 and not own:
            iid,qty,unit=reader.integer(),reader.integer(),reader.integer()
            reader.finish()
            quote=session['quotes'].get(iid)
            row=db.execute('SELECT * FROM native_afei_shop_goods WHERE id=? AND owner=?',(iid,owner)).fetchone()
            if not row or quote!=(unit,row['quantity']) or not 1<=qty<=row['quantity'] or unit<=0 or row['price']!=unit*row['quantity']:
                raise ValueError('商品、数量或单价已变，请刷新柜台。')
            if (iid,qty,unit)==session.get('last_purchase'):
                raise ValueError('本次购买已完成；继续购买请重新打开柜台。')
            spend_cash(db,cid,qty*unit)
            place_goods(db,p,row,qty)
            if row['quantity']==qty:db.execute('DELETE FROM native_afei_shop_goods WHERE id=?',(iid,))
            else:db.execute('UPDATE native_afei_shop_goods SET quantity=quantity-?,price=price-? WHERE id=?',(qty,qty*unit,iid))
            db.execute('UPDATE native_afei_shops SET proceeds=proceeds+? WHERE owner=?',(qty*unit,owner))
            from native946_counter_queries import record_sale
            record_sale(db,owner,1,row['kind'],qty,cid,qty*unit)
            session['last_purchase']=(iid,qty,unit)
            return refreshed(game,packet(1809,['number','number'],[iid,row['quantity']-qty]),counter(db,session,owner,False,row['counter']))
        if not own:raise ValueError('此操作需要店主在章嘉处办理。')
        if mid in (1846,1851):
            val=clean_text(reader.string(),24 if mid==1846 else 512,allow_empty=mid==1851)
            reader.finish()
            settings=meta(db,owner)
            settings['name' if mid==1846 else 'description']=val
            save(db,owner,'item_shop_settings',settings)
            return packet(1813 if mid==1846 else 1807,['number','string'],[owner,val])
        if mid in (1842,1854):
            amount=reader.integer()
            overdue=reader.integer() if mid==1854 else 0
            reader.finish()
            if not 1<=amount<=1_000_000_000 or overdue:raise ValueError('存取款金额或账期无效。')
            return refreshed(game,packet(1803,['number','number'],[owner,transfer(db,session,shop,mid,amount)]))
        if mid not in (1843,1853):raise ValueError('当前物品柜台操作无效。')
        page,iid,value=reader.integer(),reader.integer(),reader.integer()
        reader.finish()
        check(db,owner,ITEM,page)
        if mid==1853:
            if not 1<=value<=1_000_000_000:raise ValueError('物品单价无效。')
            stock_item(db,owner,iid,value,page)
        else:
            row=db.execute('SELECT * FROM native_afei_shop_goods WHERE id=? AND owner=?',(iid,owner)).fetchone()
            if value or not row or row['counter']!=page or iid not in session['quotes']:raise ValueError('商品已撤下、售出或不在当前柜台。')
            place_goods(db,p,row,row['quantity'])
            db.execute('DELETE FROM native_afei_shop_goods WHERE id=?',(iid,))
        funds=db.execute('SELECT proceeds FROM native_afei_shops WHERE owner=?',(owner,)).fetchone()[0]
        return refreshed(game,counter(db,session,owner,True,page),packet(1803,['number','number'],[owner,funds]))
