"""Zhang Jia's native consignment market with persistent item escrow and bank settlements."""
import json
from pathlib import Path
from secrets import token_hex
from time import monotonic,time

from native946_codec import packet,text_notice
from native946_login import MessageReader
from native946_player_market import bag_slot,cash,transfer_item
from native946_trade import MAX_CASH,Trade,TRADE_ITEM_TYPES

DATA=json.loads(Path(__file__).with_name('native946_chamber_market_data.json').read_text('utf8'))
REQUESTS=set(range(1824,1837))-{1831}
WRITES={1824,1825,1826,1832,1836}
PAGE=6100
TERM=3*86400
GROUP_TYPES={'变身卡':1,'宝象药':2,'食品':3,'药品':3,'酒':3,'茶':3,'天机工坊':4,'武侯天演图':5,'内丹':7,'灵石':8,
             '守护法宝':9,'千回百转丹':10,'家具':11,'镇宅之宝':12,'子女':14,'矿物':17,'猎物':16,'药引':19,
             '神兵':20,'仙器':21,'境装备':22,'首饰':23,'境宝石':24,'星符':25,'心情天使':26,'暗器':31}
GEAR_TAGS=('根骨','灵性','力量','敏捷')
DEPENDENTS=('native_equipment','cosmetic_item_carvings','native_glyph_item_levels','native_temporary_glyphs',
            'native_refinement','native_fashion_strength','native_equipment_attribute_sets','native_equipment_active_attributes')

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_chamber_listings(
        asset INTEGER PRIMARY KEY REFERENCES inventory(id),sid TEXT NOT NULL UNIQUE,owner INTEGER NOT NULL,
        price INTEGER NOT NULL,expires INTEGER NOT NULL,gross INTEGER NOT NULL DEFAULT 0, facts TEXT NOT NULL,
        tooltip BLOB NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_chamber_list_owner ON native_chamber_listings(owner)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_chamber_sales(id INTEGER PRIMARY KEY,
        owner INTEGER NOT NULL,kind INTEGER NOT NULL,qty INTEGER NOT NULL,buyer TEXT NOT NULL,
        net INTEGER NOT NULL,stamp INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_chamber_sale_owner ON native_chamber_sales(owner,id)')
    for action in ('DELETE','UPDATE'):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS chamber_escrow_{action} BEFORE {action} ON inventory
            WHEN EXISTS(SELECT 1 FROM native_chamber_listings WHERE asset=OLD.id)
            BEGIN SELECT RAISE(ABORT,'请先在商会寄售窗口取回物品。'); END''')

def open_window(game,portable):
    from native946_afei_society import Chamber,CHAMBER
    Chamber(game).validate_access(game.progression.cid if portable else CHAMBER[1],'newshop',{'newshop'})
    game.chamber_market=dict(remote=bool(portable),scene=game.character['map_id'],until=monotonic()+600)
    return packet(1796,['byte'],[int(portable)])

def access(game,write=False):
    from native946_afei_society import Chamber,CHAMBER
    s=getattr(game,'chamber_market',None)
    if not s or s['scene']!=game.character['map_id'] or s['until']<monotonic():raise ValueError('请重新打开章嘉的商会寄售窗口。')
    if s['remote']!=Chamber(game).is_remote():raise ValueError('商会窗口已经切换，请重新打开。')
    Chamber(game).validate_access(game.progression.cid if s['remote'] else CHAMBER[1],'newshop',{'newshop'})
    if write and s['remote']:raise ValueError('随身商会可搜索购买，请到章嘉处办理上架或取回。')
    return s['remote']

def category(kind,meta,instance):
    typ=DATA['trade'][str(kind)][0]
    if instance:
        what=instance['requirements'].get('kind',typ)
        return 20 if what in ('神兵','圣武') else 21 if what=='仙器' else 23 if instance['slot']>=6 else 22
    if kind==6052:return 7
    if kind in (6106,6107,6108,6109,6122,46544,46545,46844):return 24
    if typ in ('头饰','项链','服饰','武器','鞋子'):return 22
    if typ in ('腰带','护心镜','左手镯','右手镯','护身符','披风','戒指','玉佩','秘宝'):return 23
    if typ in GROUP_TYPES:return GROUP_TYPES[typ]
    label=meta['name']
    for part,group in [('变身卡',1),('武侯',5),('内丹',7),('千回百转丹',10),('作坊秘籍',18),('画像',29),('太一玄文',30),('守护',32)]:
        if part in label or part in typ:return group
    return 33

def details(game,db,item):
    from native946_equipment import records
    from native946_inventory_locks import require_unlocked
    from native946_mall_bags import pages
    from native946_progression import DATA as inventory
    from native946_characters import ROLES
    from native946_neidan_legacy import item_metadata
    p=game.progression;kind=item['type'];key=str(kind)
    if item['page'] not in pages(db,p.cid) or key not in DATA['trade']:
        raise ValueError('请选择普通背包内本版允许交易的货品。')
    require_unlocked(db,p.cid,item['id'])
    if db.execute('SELECT 1 FROM cosmetic_expiry WHERE item_id=? AND expires<>0',(item['id'],)).fetchone():
        raise ValueError('限时或绑定物品不能寄售。')
    if db.execute('SELECT 1 FROM nice_id_leases WHERE item_id=?',(item['id'],)).fetchone():
        raise ValueError('角色靓号凭证不可寄售。')
    instance=records(db,p.cid).get(item['id'])
    if instance:
        if item['amount']!=1 or db.execute("SELECT 1 FROM native_refinement WHERE item_id=? AND pending<>'{}'",(item['id'],)).fetchone():
            raise ValueError('请确认装备炼化结果后再寄售单件装备。')
    elif kind in TRADE_ITEM_TYPES:
        Trade.validate(db,p.cid,0,[item],realm=True)
    elif kind==6052:
        if not item_metadata(db,item['id']) or item['amount']!=1:raise ValueError('缺少可交割的内丹实例。')
    elif DATA['trade'][key][3] or item['amount']>max(1,DATA['trade'][key][4]):
        raise ValueError('本服尚未开放该类独立实例寄售。')
    group=category(kind,inventory['items'][key],instance)
    facts=dict(category=group,level=DATA['trade'][key][1] or -1,rank=0,part=0,limit=0,sex=[],race=[],levelseq=0,skill=0)
    if instance:
        req=instance['requirements']
        tags=instance['role'].replace('、',',').split(',')
        allowed=[r for r in ROLES.values() if any(t in ('','全部','通用',r['name'],'男' if r['sex']==1 else '女',
                     {1:'人族',2:'妖族',3:'仙族',7:'巫族'}.get(r['race'])) for t in tags)]
        facts.update(rank=instance['grade'],part=instance['slot'],level=req.get('level',0)+1000*req.get('rebirth',0),
                     limit=sum(1<<i for i,k in enumerate(GEAR_TAGS) if req.get(k)),sex=sorted({r['sex'] for r in allowed}),
                     race=[req['native_race']] if req.get('native_race') else sorted({r['race'] for r in allowed}))
    elif kind==6052:
        n=db.execute('SELECT level,rebirth,kind FROM legacy_neidan_items WHERE item_id=?',(item['id'],)).fetchone()
        if n:facts.update(rank=n[0],level=n[0]+1000*n[1],levelseq=n[1]+1,skill=n[2])
    # Reuse the character's own full tooltip including carved text, gems and refinement.
    frame=p.item_description(item['id'])
    r=MessageReader(frame[3:]);r.integer();desc=r.string().decode('gb18030');rec,score,qi=r.integer(),r.integer(),r.integer()
    r.integer();r.take(1);r.string()
    header=packet(1791,['string','number','number','number'],[desc,rec,score,qi])[3:]
    return facts,header+r.take(len(r.data)-r.offset)

def price_ok(price):
    if not 1<=price<=999999999:raise ValueError('寄售单价须在1至999999999两之间。')

def line(row,now):
    return dict(time=(row['expires']-now+59)//60 if row['expires']>now else -1,item_type=row['type'],
                item_sid=row['sid'],amount=row['amount'],price=row['price'])

JOIN='SELECT l.*,i.type,i.amount,c.name AS seller FROM native_chamber_listings l JOIN inventory i ON l.asset=i.id AND i.character_id=l.owner JOIN characters c ON c.id=l.owner '

def read_sid(reader):
    raw=reader.string()
    if len(raw)!=24 or any(v not in b'0123456789abcdef' for v in raw):raise ValueError('寄售商品编号无效。')
    return raw.decode('ascii')

def list_owner(db,cid,now):
    rows=db.execute(JOIN+'WHERE l.owner=? ORDER BY l.asset',(cid,))
    return packet(1793,[('array','newshop_onsell_item')],[[line(row,now) for row in rows]])

def search(db,cid,reader,mid,now):
    cat=reader.integer()
    kinds={reader.integer() for _ in range(reader.take(1)[0])}
    page=reader.integer();order,seq=reader.take(2)
    filters={}
    if mid==1834:
        from native946_codec import SCHEMAS
        filters={k:reader.take(1)[0] for k,_ in SCHEMAS['adv_search_opt']}
    elif mid==1835:
        for _ in range(reader.take(1)[0]):
            key=reader.string().decode('ascii');value=reader.integer()
            if key not in ('part','sex','race','level','limit','levelseq','skill') or key in filters or value<0:
                raise ValueError('未知或重复的高级搜索条件。')
            filters[key]=value
    reader.finish()
    if cat not in range(-1,34) or order not in (1,2) or seq not in (1,2) or not 1<=page<=100000:
        raise ValueError('商会搜索分类、排序或页码无效。')
    found=[]
    condition='WHERE l.expires>? AND l.owner<>?'
    if kinds:condition+=' AND i.type IN ('+','.join('?' for _ in kinds)+')'
    for row in db.execute(JOIN+condition,(now,cid,*kinds)):
        facts=json.loads(row['facts'])
        if cat>0 and facts['category']!=cat:continue
        def accepts(key,wanted):
            if not wanted:return True
            if key in ('race','sex'):return wanted in facts[key]
            if key=='level':return facts['rank']==wanted
            if key=='limit':return facts['limit']==(0 if wanted==16 else wanted)
            return facts.get(key)==wanted
        if not all(accepts(k,v) for k,v in filters.items()):continue
        found.append(dict(item_sid=row['sid'],item_type=row['type'],amount=row['amount'],seller=row['seller'],
                          level=facts['level'],price=row['price']))
    field='price' if order==1 else 'level'
    found.sort(key=lambda r:(r[field] if seq==1 else -r[field],r['item_sid']))
    return packet(1798,[('array','newshop_search_result'),'number','number'],[found[(page-1)*24:page*24],page,len(found)])

def receive(game,mid,r):
    remote=access(game,write=mid in {1825,1826,1832,1836})
    p=game.progression;cid=p.cid;now=int(time())
    peer=None
    with p.transaction(write=mid in WRITES) as db:
        if mid in (1833,1834,1835):return search(db,cid,r,mid,now)
        if mid==1830:
            r.finish();return list_owner(db,cid,now)
        if mid==1827:
            r.finish()
            history=db.execute('SELECT kind item_type,qty item_num,buyer buyer_name,net cash,stamp time FROM native_chamber_sales WHERE owner=? ORDER BY id DESC LIMIT 120',(cid,))
            return packet(1790,[('array','newshop_history')],[[dict(x) for x in history]])
        if mid==1829:
            kind=r.integer();r.finish()
            amount=db.execute('SELECT min(l.price) FROM native_chamber_listings l JOIN inventory i ON i.id=l.asset WHERE i.type=? AND l.expires>?',(kind,now)).fetchone()[0]
            return packet(1792,['number','number'],[kind,amount or 0])
        if mid==1836:
            iid,price=r.integer(),r.integer();r.finish();price_ok(price)
            item=db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',(iid,cid)).fetchone()
            if not item:raise ValueError('寄售物品不存在。')
            facts,tips=details(game,db,item)
            count=db.execute('SELECT count(*) FROM native_chamber_listings WHERE owner=?',(cid,)).fetchone()[0]
            if count>=120:raise ValueError('寄售货架已满。')
            cash(db,cid,-DATA['fees'][count])
            # Item ownership and all sidecar records survive escrow and server restarts.
            db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?',(PAGE,iid,iid))
            db.execute('INSERT INTO native_chamber_listings(asset,sid,owner,price,expires,facts,tooltip) VALUES(?,?,?,?,?,?,?)',
                       (iid,token_hex(12),cid,price,now+TERM,json.dumps(facts,separators=(',',':')),tips))
            row=db.execute(JOIN+'WHERE l.asset=?',(iid,)).fetchone()
            refresh=packet(1794,['newshop_onsell_item'],[line(row,now)])
        else:
            sid=read_sid(r)
            row=db.execute(JOIN+'WHERE l.sid=?',(sid,)).fetchone()
            if not row:raise ValueError('该商品已变更，请重新查询。')
            if mid==1828:
                r.finish()
                if row['expires']<=now and row['owner']!=cid:raise ValueError('寄售已过期。')
                return packet(1791,['string'],[sid])+row['tooltip']
            if mid==1824:
                qty,price,flag=r.integer(),r.integer(),r.take(1)[0];r.finish()
                if flag!=int(remote) or row['owner']==cid or row['expires']<=now or row['price']!=price or not 1<=qty<=row['amount']:
                    raise ValueError('价格、余量或购买入口已变更。')
                paid=qty*price
                tax=(row['gross']+paid)//200-row['gross']//200
                net=paid-tax
                old=db.execute('SELECT balance FROM npc_bank_accounts WHERE character_id=?',(row['owner'],)).fetchone()
                if (old[0] if old else 0)+net>MAX_CASH:raise ValueError('店主的钱庄存款已达上限。')
                cash(db,cid,-paid)
                db.execute('INSERT INTO npc_bank_accounts(character_id,balance) VALUES(?,?) ON CONFLICT(character_id) DO UPDATE SET balance=balance+excluded.balance',(row['owner'],net))
                db.execute('DELETE FROM native_chamber_listings WHERE sid=?',(sid,))
                given=transfer_item(db,dict(id=row['asset'],amount=row['amount'],type=row['type']),cid,qty)
                if qty<row['amount']:
                    db.execute('INSERT INTO native_chamber_listings(asset,sid,owner,price,expires,gross,facts,tooltip) VALUES(?,?,?,?,?,?,?,?)',
                               (row['asset'],token_hex(12),row['owner'],price,row['expires'],row['gross']+paid,row['facts'],row['tooltip']))
                else:
                    for table in DEPENDENTS:
                        db.execute(f'UPDATE {table} SET character_id=? WHERE item_id=? AND character_id=?',(cid,given,row['owner']))
                buyer=db.execute('SELECT name FROM characters WHERE id=?',(cid,)).fetchone()[0]
                db.execute('INSERT INTO native_chamber_sales(owner,kind,qty,buyer,net,stamp) VALUES(?,?,?,?,?,?)',
                           (row['owner'],row['type'],qty,buyer,net,now))
                peer=row['owner']
                refresh=packet(1797,[],[])
            else:
                if row['owner']!=cid:raise ValueError('只可管理本人的寄售货品。')
                if mid==1826:
                    r.finish();page,slot=bag_slot(db,cid)
                    db.execute('DELETE FROM native_chamber_listings WHERE sid=?',(sid,))
                    db.execute('UPDATE inventory SET page=?,slot=? WHERE id=? AND character_id=?',(page,slot,row['asset'],cid))
                    refresh=packet(1795,['string'],[sid])
                else:
                    price=r.integer();r.finish();price_ok(price)
                    if (mid==1832)!=(row['expires']<=now):raise ValueError('请根据本件商品是否过期选择改价或重新上架。')
                    if mid==1832:
                        count=db.execute('SELECT count(*) FROM native_chamber_listings WHERE owner=?',(cid,)).fetchone()[0]
                        cash(db,cid,-DATA['fees'][count-1])
                    db.execute('UPDATE native_chamber_listings SET price=?,expires=?,sid=? WHERE sid=?',
                               (price,now+TERM if mid==1832 else row['expires'],token_hex(12),sid))
                    refresh=list_owner(db,cid,now)
    def finish():
        if peer:
            other=game.party_service.online(peer)
            if other:
                other.progression._cached_snapshot=None
                notices=[*other.progression.attribute_packets(),text_notice('商会寄售已成交，扣除手续费后的款项已存入钱庄。')]
                if getattr(other,'chamber_market',{}).get('until',0)>monotonic():
                    with other.progression.transaction(write=False) as db:
                        notices.append(list_owner(db,peer,int(time())))
                game.party_service.enqueue(other,*notices)
        return (*p.attribute_packets(),*p.item_packets(),refresh)
    return game.defer_packets(finish)
