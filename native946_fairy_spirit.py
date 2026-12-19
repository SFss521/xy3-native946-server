"""Native fairy spirit vessels, filled and combined by item instance."""
from random import choice
from time import monotonic
from native946_codec import packet,text_notice
from native946_fairy_catalog import ITEMS
from native946_fairy_forge import clean,gear,replace,validate_inputs
from native946_mall_uses import consume
from native946_refinement import debit

VESSEL=6122
MAXIMUM={1:8,2:8,3:6,4:3}
GEMS={1:6106,2:6107,3:6108,4:45161}
FEES={1:40000,2:80000,3:120000,4:160000}

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_fairy_vessels(
        item_id INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        grade INTEGER NOT NULL CHECK(grade BETWEEN 1 AND 4),charge INTEGER NOT NULL CHECK(charge BETWEEN 1 AND 8))''')

def content(db,item):
    r=db.execute('SELECT grade,charge FROM native_fairy_vessels WHERE item_id=?',(item,)).fetchone()
    return tuple(r) if r else (0,0)

def put(db,iid,grade,charge):
    db.execute('INSERT INTO native_fairy_vessels VALUES(?,?,?) ON CONFLICT(item_id) DO UPDATE SET grade=excluded.grade,charge=excluded.charge',(iid,grade,charge))
    db.execute('INSERT INTO cosmetic_expiry VALUES(?,-1) ON CONFLICT(item_id) DO UPDATE SET expires=-1',(iid,))

def vessel(row):
    if row['type']!=VESSEL or row['amount']!=1:raise ValueError('请放入独立的八荒遗风。')

def parent_key(game):
    s=getattr(game,'npc_service_session',None) or {}
    return tuple(s.get(k) for k in ('kind','scene','npc','expires','preview'))

def material_window(service,r):
    from native946_equipment import COMPLETION,records
    from native946_npc_services import NpcServices
    from native946_shops import DATA
    kind,iid=r.integer(),r.integer()
    r.finish()
    if kind not in (0,VESSEL) or iid<0 or kind and iid:raise ValueError('打造材料目录选择无效。')
    game=service.game
    npc=NpcServices(game)
    bench=None
    for candidate in (1141,4190,1276):
        try:
            npc.validate(candidate)
        except ValueError:
            continue
        bench=candidate
        break
    if bench is None:raise ValueError('请在长安铁铺的仙器或神兵打造台打开材料目录。')
    key='2033:1270' if kind==VESSEL else '2039:1276'
    supplier=int(key.split(':')[1])
    choices=(VESSEL,) if kind else (6106,6107,6108,6109,45161)
    if iid:
        with service.p.transaction(write=False) as db:
            row=service.item(db,iid)
            if row['type']==VESSEL:
                grade,_=content(db,iid)
                choices=(GEMS[grade],) if grade in GEMS else tuple(GEMS.values())
            else:
                old=records(db,service.p.cid).get(iid)
                if not old:raise ValueError('请选择本人的仙器、神兵或八荒遗风。')
                rank=old['grade']
                if old['requirements'].get('kind')=='神兵' and 1<=rank<=4:
                    choices=(COMPLETION['shenbing_cost'][rank-1]['Type'],)
    listings=DATA['merchants'][key]['goods']
    game.fairy_material_shelf=dict(supplier=supplier,key=key,npc=bench,scene=game.character['map_id'],until=monotonic()+120,
                                   choices=choices,parent=parent_key(game))
    return packet(1697,['number','number',('array','seller_item')],[supplier,1,
                  [dict(type=t,price=listings[str(t)]['price']) for t in choices]])

def buy_material(game,shelf,kind,amount):
    from native946_npc_services import NpcServices
    from native946_shops import Shops
    if shelf['scene']!=game.character['map_id'] or shelf['until']<monotonic():raise ValueError('材料购买窗口已过期。')
    NpcServices(game).validate(shelf['npc'])
    if kind not in shelf['choices']:raise ValueError('该商品不在本次打造材料目录。')
    scene,nid=map(int,shelf['key'].split(':'))
    shops=Shops(game)
    with game.progression.transaction() as db:
        shops.purchase_ordinary(db,dict(scene_id=scene,npc_id=nid),'打造材料',kind,amount)
    return game.defer_packets(lambda:(*game.progression.attribute_packets(),*game.progression.item_packets(),text_notice('打造材料已购入背包。')))

def receive(service,mid,op,left,right,session):
    from native946_equipment import records
    p=service.p
    with p.transaction(write=mid==288) as db:
        a,b=validate_inputs(service,db,[left,right])
        price=0
        if op==1:
            item,jar=(a,b) if b['type']==VESSEL else (b,a)
            vessel(jar)
            old=gear(db,service,item,records(db,p.cid))
            clean(db,p.cid,item,sacrifice=True)
            prev,charge=content(db,jar['id']);grade=old['grade']
            if grade not in MAXIMUM or prev not in (0,grade) or charge>=MAXIMUM[grade]:
                raise ValueError('只可灌入一至四阶仙器，同一八荒遗风内须同阶且有剩余空间。')
            total=charge+1
            memory=(prev,charge)
        elif op==2:
            vessel(a);vessel(b)
            grade,qty=content(db,left);other,qty2=content(db,right)
            total=qty+qty2
            if grade not in MAXIMUM or grade!=other or total>MAXIMUM[grade] or min(qty,qty2)<=0:
                raise ValueError('两个八荒遗风均须非空、同阶，灵气合计不可超出容量。')
            jar=b
            memory=(qty,qty2)
        else:
            jar,gem=(a,b) if a['type']==VESSEL else (b,a)
            vessel(jar)
            grade,charge=content(db,jar['id'])
            if grade not in MAXIMUM or charge!=MAXIMUM[grade] or gem['type']!=GEMS[grade]:
                raise ValueError('请放入充满同阶灵气的八荒遗风和本阶对应宝玉。')
            price=FEES[grade]
            memory=(grade,charge)
        signature=(op,left,right,a['type'],b['type'],memory)
        if mid==287:
            session['compose_quote']=(signature,monotonic()+120)
            return packet(229,['number','number'],[op,price])
        previous,until=session.get('compose_quote',(None,0))
        if previous!=signature or until<monotonic():raise ValueError('请重新放入材料，确认当前报价。')
        debit(db,p.cid,price)
        if op in (1,2):
            consume(db,item if op==1 else a)
            put(db,jar['id'],grade,total)
            note=f'{grade}阶八荒遗风已存入{total}/{MAXIMUM[grade]}点灵气。'
        else:
            from native946_gear_services import matches
            pool=[int(k) for k,r in ITEMS.items() if r['grade']==grade+1 and matches(r['role'],service.game.character)]
            if not pool:raise ValueError('当前角色没有可打造的该阶仙器。')
            target=choice(pool)
            consume(db,gem)
            db.execute('DELETE FROM native_fairy_vessels WHERE item_id=?',(jar['id'],))
            # Reuse the paid vessel's inventory position, including when every normal bag is full.
            replace(db,service,jar,{'durability':100000},target,True)
            note=f'本服已合成绑定的{grade+1}阶仙器。'
    session.pop('compose_quote',None)
    return service.game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),p.item_description(jar['id']),text_notice(note)))
