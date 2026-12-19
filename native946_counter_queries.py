"""Native counter search, hourly prices and dated sale receipts for Zhang Jia."""
from time import time

from native946_codec import packet
from native946_story_comments import table_wire

REQUESTS={1838,1848,1850,3490,4024,4026}
# IDs come from 946 common_const. The tree shows the inventory classes sold by these counters.
CATALOG={
    100:('装备',{101:'头饰',102:'项链',103:'服饰',104:'武器',105:'鞋子',106:'腰带',107:'护心镜',108:'左手镯',109:'右手镯',110:'护身符'}),
    200:('守护用品',{201:'技能书',202:'内丹',203:'经验丹',204:'灵石',205:'守护装备',206:'千回百转丹',207:'其他守护用品'}),
    600:('常用物品',{601:'宝石',602:'未鉴定宝石',603:'暗器',604:'秘籍',605:'药品食品',606:'养育物品',607:'宝图',608:'任务链道具',609:'临时符'}),
    700:('作坊物品',{701:'材料',702:'作坊成品',703:'鱼类'}),800:('其他物品',{}),900:('守护',{})}
TREE={group:dict(Name=name,Order=group,Sub={k:dict(Name=v,Order=k,CanCheckRole=int(group==100)) for k,v in subs.items()})
      for group,(name,subs) in CATALOG.items()}
EQUIP={v:k for k,v in CATALOG[100][1].items()}

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_counter_receipts(id INTEGER PRIMARY KEY,owner INTEGER NOT NULL,
        shop_type INTEGER NOT NULL,goods TEXT NOT NULL,qty INTEGER NOT NULL,buyer TEXT NOT NULL,cash INTEGER NOT NULL,stamp INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_counter_sales_by_shop ON native_counter_receipts(owner,shop_type,id)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_counter_price_times(id INTEGER PRIMARY KEY,lot INTEGER NOT NULL,
        owner INTEGER NOT NULL,kind INTEGER NOT NULL,unit INTEGER NOT NULL,started INTEGER NOT NULL,ended INTEGER)''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_counter_one_price ON native_counter_price_times(lot) WHERE ended IS NULL')
    db.execute('CREATE INDEX IF NOT EXISTS native_counter_hourly ON native_counter_price_times(kind,started,ended)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='native_counter_price_new'").fetchone():return
    source=('SELECT g.id,g.owner,g.kind,g.price/g.quantity,unixepoch() FROM native_afei_shop_goods g '
            'JOIN native_afei_shops s ON g.owner=s.owner WHERE s.open=1 AND g.price%g.quantity=0')
    add='INSERT INTO native_counter_price_times(lot,owner,kind,unit,started) '+source
    end='UPDATE native_counter_price_times SET ended=unixepoch() WHERE ended IS NULL AND '
    db.execute(add)
    db.execute('CREATE TRIGGER native_counter_price_new AFTER INSERT ON native_afei_shop_goods BEGIN '+add+' AND g.id=NEW.id; END')
    db.execute('CREATE TRIGGER native_counter_price_removed BEFORE DELETE ON native_afei_shop_goods BEGIN '+end+'lot=OLD.id; END')
    db.execute('CREATE TRIGGER native_counter_price_changed AFTER UPDATE OF price,quantity,owner,kind ON native_afei_shop_goods BEGIN '
               +end+'lot=OLD.id; '+add+' AND g.id=NEW.id; END')
    db.execute('CREATE TRIGGER native_counter_price_open AFTER UPDATE OF open ON native_afei_shops WHEN NEW.open<>OLD.open BEGIN '
               +end+'owner=OLD.owner; '+add+' AND g.owner=NEW.owner; END')

def record_sale(db,owner,shop_type,kind,qty,buyer,paid):
    from native946_growth import species
    from native946_progression import DATA
    name=(DATA['items'][str(kind)] if shop_type==1 else species(kind))['name']
    buyer_name=db.execute('SELECT name FROM characters WHERE id=?',(buyer,)).fetchone()[0]
    db.execute('INSERT INTO native_counter_receipts(owner,shop_type,goods,qty,buyer,cash,stamp) VALUES(?,?,?,?,?,?,?)',
               (owner,shop_type,name,qty,buyer_name,paid,int(time())))

def category(kind):
    from native946_chamber_market import DATA
    from native946_progression import DATA as inventory
    typ=DATA['trade'].get(str(kind),[''])[0];name=inventory['items'][str(kind)]['name']
    if typ in EQUIP:return EQUIP[typ]
    if kind==6052:return 202
    if typ in ('食品','药品','茶','酒','宝象药'):return 605
    if typ=='暗器':return 603
    for word,group in [('千回百转丹',206),('技能书',201),('经验丹',203),('灵石',204),('守护装备',205),('守护',207),
            ('未鉴定宝石',602),('宝石',601),('秘籍',604),('养育',606),('宝图',607),('临时符',609),
            ('鱼类',703),('矿物',701),('材料',701),('皮革',701)]:
        if word in name or word in typ:return group
    return 800

def stock(db,game,venue,kinds,cat,usable):
    from native946_chamber_market import DATA
    from native946_guardian_chamber import OPEN_LEVEL,shop_name
    from native946_item_chamber import info
    from native946_growth import species
    from native946_wilderness import carry_rank
    from native946_summons import guardian_level_cap
    from native946_characters import ROLES
    from native946_progression import DATA as item_data
    p=game.progression
    hero=p._snapshot(db) if usable else {}
    if venue==1:
        sql=('SELECT g.id,g.owner,g.kind type,c.name owner_name,g.quantity amount,g.counter shelf,g.price/g.quantity price '
             'FROM native_afei_shop_goods g JOIN native_afei_shops s ON s.owner=g.owner JOIN characters c ON c.id=s.owner '
             'WHERE s.open=1 AND g.owner<>? AND g.price%g.quantity=0')
        if kinds:sql+=' AND g.kind IN ('+','.join('?' for _ in kinds)+')'
    else:
        sql=('SELECT g.id listing,p.*,g.owner,c.name owner_name,g.price,g.counter shelf,1 amount FROM native_guardian_shop_stock g '
             'JOIN native_guardian_shops s ON s.owner=g.owner JOIN summons p ON p.id=g.summon_id AND p.character_id=g.owner '
             'JOIN characters c ON c.id=s.owner WHERE s.open=1 AND g.owner<>?')
        if kinds:sql+=' AND p.type IN ('+','.join('?' for _ in kinds)+')'
    offers={};results=[];names={}
    for r in db.execute(sql+' ORDER BY price,1',(p.cid,*kinds)):
        kind=r['type'];owner=r['owner']
        if venue==1:
            group=category(kind)
            if cat not in (-1,0,group,group//100*100):continue
            grade=DATA['trade'].get(str(kind),['',0])[1]
            if usable:
                if grade>hero['level']:continue
                desc=item_data['items'][str(kind)]['desc'].split('【装备角色】',1)
                if len(desc)==2:
                    roles=desc[1].split('#',1)[0].strip()
                    role=ROLES[game.character['role_id']]
                    if roles and not any(x in roles for x in ('全部','通用',role.get('name','不适用'),'男' if role.get('sex')==1 else '女')):continue
            quote=(r['price'],r['amount'])
            if owner not in names:names[owner]=info(db,owner)['name']
        else:
            if cat not in (-1,0,900):continue
            if usable and (hero['level']<OPEN_LEVEL or carry_rank(hero)<species(kind)['take_grade_num'] or
                           r['level']>guardian_level_cap(hero['level'],r)):continue
            grade=r['level'];quote=(r['listing'],r['price'])
            if owner not in names:names[owner]=shop_name(db,owner,r['owner_name'])
        results.append(dict(type=kind,id=r['id'],grade=grade,shop_owner=r['owner_name'],amount=r['amount'],
                            price=r['price'],shop_id=owner,shop_type=venue,shop_name=names[owner]))
        offers[(owner,r['id'])]=(venue,quote,r['shelf'])
        if len(results)==254:break
    return results,offers

def select_offer(game,session,reader):
    from native946_login import MessageReader
    probe=MessageReader(reader.data[reader.offset:])
    owner,asset=probe.integer(),probe.integer()
    offer=session.get('counter_search_quotes',{}).pop((owner,asset),None)
    if offer:
        venue,quote,page=offer
        session['counter_page']=page
        session['shop']=owner
        session['quotes']={asset:quote}
        session['edit_description']=False
        if venue==1:session['item_window']='browse'
        else:session.pop('item_window',None)

def receive(game,mid,r,session):
    from native946_afei_society import CHAMBER,Chamber
    from native946_item_chamber import enter
    from native946_guardian_chamber import GuardianChamber
    p=game.progression
    if mid==1848:
        r.finish();return packet(1805,['string'],[table_wire(TREE)])
    with p.transaction(write=False) as db:
        if mid==4024:
            r.finish()
            if session.get('remote_chamber'):raise ValueError('请到章嘉处管理自己的商铺。')
            has_item=db.execute('SELECT 1 FROM native_afei_shops WHERE owner=?',(p.cid,)).fetchone()
            has_pet=db.execute('SELECT 1 FROM native_guardian_shops WHERE owner=?',(p.cid,)).fetchone()
            if has_item and has_pet:
                return Chamber(game).menu('选择需要管理的商铺。',[('我的物品商铺',dict(op='native_item_owner')),('我的守护商铺',dict(op='guardian_owner'))])
            if has_pet:return GuardianChamber(game).execute(CHAMBER[1],dict(op='native_description'))
            return enter(game,'native_item_owner' if has_item else 'native_item_open')
        if mid==3490:
            owner=r.integer();r.finish()
            if not session.get('edit_description') or session.get('shop')!=owner or owner!=p.cid:raise ValueError('请在自己的柜台查看成交历史。')
            kind=1 if session.get('item_window')=='owner' else 2
            history=db.execute('SELECT qty num,stamp time,buyer buyer_name,goods goods_name,cash FROM native_counter_receipts WHERE owner=? AND shop_type=? ORDER BY id DESC LIMIT 120',(owner,kind))
            return packet(3489,['number','number',('array','shop_history')],[owner,kind,[dict(x) for x in reversed(history.fetchall())]])
        if mid==4026:
            kind=r.integer();r.finish()
            if not session.get('edit_description') or session.get('item_window')!='owner':raise ValueError('请先打开本人的物品柜台。')
            hour=int(time())//3600*3600
            price=db.execute('SELECT min(unit) FROM native_counter_price_times WHERE kind=? AND started<? AND (ended IS NULL OR ended>?)',(kind,hour,hour-3600)).fetchone()[0]
            return packet(4025,['number','number'],[kind,price or 0])
        first=r.integer();kinds={r.integer() for _ in range(r.take(1)[0])}
        if mid==1838:
            cat=first;usable=r.integer();venue=r.integer()
        else:cat,usable,venue=-1,0,first
        r.finish()
        if venue not in (1,2) or usable not in (0,1) or (mid==1850 and not kinds):
            raise ValueError('请选择有效的货品或守护查询。')
        result,quotes=stock(db,game,venue,kinds,cat,usable)
        session['counter_search_quotes']=quotes
        session.pop('last_purchase',None)
        if mid==1838:return packet(1801,[('array','shop_advsearch_obj')],[result])
        return packet(1799 if venue==1 else 1800,[('array','search_item' if venue==1 else 'search_summon')],[result])
