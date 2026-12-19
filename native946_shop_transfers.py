"""Whole-shop offers from Zhang Jia, including counter inventory and operating cash."""
from time import time

from native946_afei_society import CLOSE, OPEN_LEVEL, PRICE_STEPS
from native946_codec import packet, text_notice
from native946_counter_pages import VENUES, PROSPERITY, pages, check
from native946_role_systems import save, state

LABEL = {1: '物品商铺', 2: '守护商铺'}
OFFER = 'SELECT * FROM native_counter_transfers WHERE owner=? AND venue=? AND status=0'


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_counter_transfers(
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        venue INTEGER NOT NULL CHECK(venue IN (1,2)), price INTEGER NOT NULL CHECK(price>0),
        opened INTEGER NOT NULL, posted INTEGER NOT NULL, status INTEGER NOT NULL DEFAULT 0,
        buyer INTEGER, completed INTEGER, funds INTEGER, lots INTEGER)''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_counter_one_transfer ON native_counter_transfers(owner,venue) WHERE status=0')


def listed(db, owner, venue):
    return db.execute(OFFER, (owner, venue)).fetchone()


def editable(db, owner, venue):
    if listed(db, owner, venue):
        raise ValueError('整店正在转让，请先到章嘉处撤回挂牌。')


def details(db, owner, venue):
    from native946_item_chamber import info
    from native946_guardian_chamber import shop_name
    if venue == 1:
        return info(db, owner)
    row = db.execute('SELECT s.*,c.name AS player FROM native_guardian_shops s JOIN characters c ON c.id=s.owner WHERE s.owner=?', (owner,)).fetchone()
    if row is None:
        raise ValueError('这间守护商铺尚未开设。')
    return dict(row, counters=pages(db, owner, venue), name=shop_name(db, owner, row['player']),
                description=state(db, owner, 'guardian_shop_description').get('text',''))


def catalog(db, game, session, venue, page):
    if venue not in VENUES or page < 1:
        raise ValueError('转让商铺类别或页码无效。')
    args = (venue, game.progression.cid)
    predicate = ' FROM native_counter_transfers WHERE status=0 AND venue=? AND owner<>?'
    size = 10
    total = db.execute('SELECT count(*)' + predicate, args).fetchone()[0]
    last = max(1,(total+size-1)//size)
    page = min(page,last)
    offers = db.execute('SELECT owner,id,posted' + predicate + ' ORDER BY id LIMIT ? OFFSET ?', (*args,size,(page-1)*size))
    records, quotes = [], {}
    for owner, offer, stamp in offers:
        shop = details(db,owner,venue)
        count = len(shop['counters'])
        records.append(dict(id=owner,type=venue,name=shop['name'],owner_name=shop['player'],
                            date=stamp,valid_count=count,total_count=count))
        quotes[owner] = offer
    session.update(venue=venue,listed=quotes,sale_quote=None)
    return packet(1812,['number']*5+[('array','shop_info')],[PROSPERITY,1,venue,page,last,records])


def dialogue(chamber, action):
    from native946_item_chamber import new_session
    game=chamber.g
    if game.battle:
        raise ValueError('请在战斗结束后与章嘉交谈。')
    p=game.progression
    owner=p.cid
    op=action['op']
    venue=action.get('venue')
    with p.transaction(write=op in ('business_post','business_cancel')) as db:
        if op=='business_root':
            choices=[('选购物品商铺',dict(op='business_list',venue=1)),('选购守护商铺',dict(op='business_list',venue=2))]
            for v,(table,_) in VENUES.items():
                if db.execute(f'SELECT 1 FROM {table} WHERE owner=?',(owner,)).fetchone():
                    offer=listed(db,owner,v)
                    if offer:
                        choices.append(('撤回'+LABEL[v]+'挂牌',dict(op='business_cancel',venue=v,offer=offer['id'])))
                    else:
                        choices.append(('转让我的'+LABEL[v],dict(op='business_price',venue=v)))
            choices.append(('返回商会',dict(op='root')))
            return chamber.menu('整店转让包括所有柜台、货品和运营资金。挂牌期间暂停营业，成交价全额存入原店主钱庄。',choices)
        if venue not in VENUES:
            raise ValueError('请选择商铺类别。')
        if op=='business_list':
            session=new_session(game,'business')
            return CLOSE,catalog(db,game,session,venue,1)
        shop=details(db,owner,venue)
        shops,goods=VENUES[venue]
        if op=='business_cancel':
            offer=listed(db,owner,venue)
            if not offer or offer['id']!=action['offer']:
                raise ValueError('该笔挂牌已变更。')
            db.execute('UPDATE native_counter_transfers SET status=2,completed=? WHERE id=?',(int(time()),offer['id']))
            db.execute(f'UPDATE {shops} SET open=? WHERE owner=?',(offer['opened'],owner))
            return CLOSE,text_notice('已撤回转让，商铺恢复挂牌前的营业状态。')
        editable(db,owner,venue)
        if op=='business_price':
            return chamber.menu('选择整店转让总价。已有柜台、货品和运营资金随店交割。',[
                (f'{price} 两',dict(op='business_confirm',venue=venue,price=price)) for price in PRICE_STEPS])
        price=action['price']
        if price not in PRICE_STEPS:
            raise ValueError('请选择有效的整店转让价。')
        count=db.execute(f'SELECT count(*) FROM {goods} WHERE owner=?',(owner,)).fetchone()[0]
        contents=(shop['name'],shop['description'],tuple(shop['counters']),shop['proceeds'],
                  tuple(tuple(row) for row in db.execute(f'SELECT * FROM {goods} WHERE owner=? ORDER BY id',(owner,))))
        if op=='business_confirm':
            return chamber.menu(f"{shop['name']}共有{len(shop['counters'])}个柜台、{count}格货品和{shop['proceeds']}两运营资金，买家将全部接手。",[
                (f'确认挂牌 {price} 两',dict(op='business_post',venue=venue,price=price,contents=contents)),('取消',dict(op='business_root'))])
        if op!='business_post' or action.get('contents')!=contents:
            raise ValueError('请重新确认整店转让内容。')
        db.execute('INSERT INTO native_counter_transfers(owner,venue,price,opened,posted) VALUES(?,?,?,?,?)',
                   (owner,venue,price,shop['open'],int(time())))
        db.execute(f'UPDATE {shops} SET open=0 WHERE owner=?',(owner,))
        return CLOSE,text_notice('已挂牌，全店暂停营业。可在章嘉处撤回。')


def move_contents(db,game,owner,venue,shop):
    from native946_guardian_chamber import validate_stock, reassign_attachments
    from native946_growth import species
    from native946_summons import guardian_level_cap
    from native946_trade import move_guardians
    from native946_wilderness import carry_rank
    buyer=game.progression.cid
    shops,goods=VENUES[venue]
    if venue==2:
        pets=list(db.execute('SELECT p.* FROM native_guardian_shop_stock s JOIN summons p ON p.id=s.summon_id AND p.character_id=s.owner '
                             'WHERE s.owner=? ORDER BY s.id',(owner,)))
        if len(pets)!=db.execute('SELECT count(*) FROM native_guardian_shop_stock WHERE owner=?',(owner,)).fetchone()[0]:
            raise ValueError('守护柜台存货与归属不符。')
        hero=game.progression._snapshot(db)
        for pet in pets:
            if carry_rank(hero)<species(pet['type'])['take_grade_num'] or pet['level']>guardian_level_cap(hero['level'],pet):
                raise ValueError('未达到店中守护的携带要求。')
            bundle=validate_stock(db,owner,pet)
            for item in bundle:
                if db.execute('SELECT 1 FROM inventory WHERE character_id=? AND page=? AND slot=?',(buyer,item['page'],item['slot'])).fetchone():
                    raise ValueError('随店守护装备格与现有装备冲突。')
            reassign_attachments(db,owner,buyer,bundle)
        move_guardians(db,owner,buyer,{owner:pets,buyer:[]})
    db.execute(f'INSERT INTO {shops}(owner,open,proceeds) VALUES(?,1,?)',(buyer,shop['proceeds']))
    count=db.execute(f'UPDATE {goods} SET owner=? WHERE owner=?',(buyer,owner)).rowcount
    db.execute('UPDATE native_counter_extra_pages SET owner=? WHERE owner=? AND venue=?',(buyer,owner,venue))
    db.execute(f'DELETE FROM {shops} WHERE owner=?',(owner,))
    settings={'item_shop_settings':dict(name=shop['name'],description=shop['description'])} if venue==1 else {
        'guardian_shop_name':dict(text=shop['name']), 'guardian_shop_description':dict(text=shop['description'])}
    for key,value in settings.items():
        save(db,buyer,key,value)
        db.execute('DELETE FROM native_role_system_state WHERE character_id=? AND system=?',(owner,key))
    return count


def receive(game,mid,r,session):
    from native946_item_chamber import counter,new_session
    from native946_player_market import cash
    from native946_trade import MAX_CASH
    if game.battle or session.get('remote_chamber') or session.get('item_window')!='business':
        raise ValueError('请在章嘉处选购整店。')
    p=game.progression
    venue=session['venue']
    with p.transaction(write=mid==1840) as db:
        if mid==1849:
            v,page=r.integer(),r.integer()
            r.finish()
            return catalog(db,game,session,v,page)
        owner=r.integer()
        offer=listed(db,owner,venue)
        if not offer or session['listed'].get(owner)!=offer['id'] or owner==p.cid:
            raise ValueError('卖家已撤单或商铺挂牌发生变化，请重看转让列表。')
        shop=details(db,owner,venue)
        if shop['open']:
            raise ValueError('该转让商铺已经恢复营业。')
        if mid==1844:
            r.finish()
            return packet(1807,['number','string'],[owner,shop['description']])
        if mid==1845:
            flag=r.integer()
            r.finish()
            if flag!=1:
                raise ValueError('请选择整店挂牌。')
            session['sale_quote']=offer['id']
            header=dict(id=owner,type=venue,name=shop['name'],owner_name=shop['player'],date=offer['posted'],owner_id=owner,showid=owner)
            return packet(1816,['shop_buy','number','number',('array','number')],[header,shop['proceeds'],offer['price'],shop['counters']])
        if session.get('sale_quote')!=offer['id']:
            raise ValueError('请先查阅这间店的最新报价。')
        if mid==1841:
            page=r.integer()
            r.finish()
            check(db,owner,venue,page)
            if venue==1:
                return counter(db,{},owner,True,page)
            stock=db.execute('SELECT p.id,p.name,l.price FROM native_guardian_shop_stock l JOIN summons p ON p.id=l.summon_id AND p.character_id=l.owner '
                             'WHERE l.owner=? AND l.counter=? ORDER BY l.id',(owner,page))
            return packet(1819,['number','number',('array','price_summon')],[owner,page,[dict(x) for x in stock]])
        if mid!=1840:
            raise ValueError('整店转让窗口只接受看店和买店操作。')
        r.finish()
        shops,_=VENUES[venue]
        if p._snapshot(db)['level']<OPEN_LEVEL or db.execute(f'SELECT 1 FROM {shops} WHERE owner=?',(p.cid,)).fetchone():
            raise ValueError(f'接手商店须满{OPEN_LEVEL}级，并且尚未拥有同类商店。')
        balance=db.execute('SELECT balance FROM npc_bank_accounts WHERE character_id=?',(owner,)).fetchone()
        if (balance[0] if balance else 0)+offer['price']>MAX_CASH:
            raise ValueError('店主的钱庄存款已达上限。')
        cash(db,p.cid,-offer['price'])
        count=move_contents(db,game,owner,venue,shop)
        db.execute('INSERT INTO npc_bank_accounts(character_id,balance) VALUES(?,?) ON CONFLICT(character_id) DO UPDATE SET balance=balance+excluded.balance',(owner,offer['price']))
        db.execute('UPDATE native_counter_transfers SET status=1,buyer=?,completed=?,funds=?,lots=? WHERE id=?',
                   (p.cid,int(time()),shop['proceeds'],count,offer['id']))
    session['sale_quote']=None
    def finished():
        peer=game.party_service.online(owner)
        if peer:
            msg=[text_notice(f"{shop['name']}已成交，{offer['price']}两已存入钱庄。")]
            if venue==2:
                msg.extend(peer.progression.item_packets())
                msg.extend(peer.summons.sync())
            game.party_service.enqueue(peer,*msg)
        p._cached_snapshot=None
        result=[*p.attribute_packets(),text_notice('已接手全店，货品、柜台和运营资金已交割。')]
        if venue==2:
            result.extend(p.item_packets())
            result.extend(game.summons.sync())
        fresh=new_session(game,'business')
        with p.transaction(write=False) as db:
            result.append(catalog(db,game,fresh,venue,1))
        return result
    return game.defer_packets(finished)
