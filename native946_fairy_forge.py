"""Cui Wumian's Classic 946 rank-six forge and same-tier fairy recast."""
from random import choice
from time import monotonic
from native946_codec import packet,text_notice
from native946_fairy_catalog import ITEMS,creation
from native946_mall_uses import consume
from native946_refinement import debit,state

RECUT={6183,6700,45857}
CRYSTAL_COST=500000
RECAST_FEE=100000
GRADE6_FEE=500000

def candidates(source,grade,same_name):
    family=ITEMS[str(source)]
    return [int(key) for key,r in ITEMS.items()
            if r['grade']==grade and r['slot']==family['slot'] and
            ((r['role']==family['role'] and r['meta']['name']==family['meta']['name']) if same_name else True)
            and int(key)!=source]

def clean(db,cid,item,*,sacrifice=False):
    from native946_gear_sockets import existing
    saved=state(db,cid,item['id'])
    if saved['pending'] or existing(db,item['id']) or db.execute(
            'SELECT 1 FROM native_equipment_attribute_sets WHERE item_id=?',(item['id'],)).fetchone():
        raise ValueError('请先处理待确认属性、备用属性及镶嵌，再交付仙器。')
    if sacrifice and saved['traits']:
        raise ValueError('副材料仙器带有炼化，请选用没有炼化的副材料。')

def gear(db,service,item,instances,grade=None):
    entry=instances.get(item['id'])
    catalog=ITEMS.get(str(item['type']))
    if not entry or not catalog or item['amount']!=1 or entry['requirements'].get('kind')!='仙器' or (
            entry['grade'],entry['slot'])!=(catalog['grade'],catalog['slot']):
        raise ValueError('请选择背包中带实际属性的仙器。')
    if grade and entry['grade']!=grade:raise ValueError('六阶合成的两件装备均须为五阶仙器。')
    return entry

def replace(db,service,item,old,target,inherited_binding):
    from native946_equipment import persist
    profile,props=creation(target)
    db.execute('UPDATE inventory SET type=? WHERE id=? AND character_id=?',(target,item['id'],service.p.cid))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?',(item['id'],service.p.cid))
    persist(db,service.p.cid,item['id'],profile,props)
    db.execute('UPDATE native_equipment SET durability=min(?,max_durability) WHERE item_id=?',(old['durability'],item['id']))
    if inherited_binding:
        db.execute('INSERT INTO cosmetic_expiry VALUES(?,-1) ON CONFLICT(item_id) DO UPDATE SET expires=-1',(item['id'],))

def validate_inputs(service,db,ids):
    if len(set(ids))!=len(ids):raise ValueError('合成或重洗的各栏须选择不同物品。')
    items=[service.item(db,i) for i in ids]
    if any(r['expires']>0 for r in items):raise ValueError('限时物品不能用于永久仙器打造。')
    return items

def recast(service,mid,main_id,stone_id,session):
    from native946_equipment import records
    p=service.p
    with p.transaction(write=mid==288) as db:
        item,stone=validate_inputs(service,db,[main_id,stone_id])
        old=gear(db,service,item,records(db,p.cid))
        if stone['type'] not in RECUT:raise ValueError('重洗需要悔梦石、超级悔梦石或洗心石。')
        clean(db,p.cid,item)
        retain=stone['type']==45857
        pool=candidates(item['type'],old['grade'],retain)
        if retain:
            from native946_equipment import FAIRY_PROFILES
            pool=[k for k in pool if FAIRY_PROFILES[str(k)]['properties']!=old['properties']]
        if not pool:raise ValueError('该种仙器没有可换得不同基础属性的同阶变体。')
        signature=(main_id,stone_id,item['type'],stone['type'])
        if mid==287:
            session['fairy_quote']=(signature,monotonic()+120)
            return packet(229,['number','number'],[4,RECAST_FEE])
        previous,until=session.get('fairy_quote',(None,0))
        if previous!=signature or until<monotonic():raise ValueError('请重新放入仙器和灵石，确认当前报价。')
        target=choice(pool)
        debit(db,p.cid,RECAST_FEE)
        consume(db,stone)
        if not retain:db.execute('DELETE FROM native_refinement WHERE character_id=? AND item_id=?',(p.cid,main_id))
        replace(db,service,item,old,target,stone['expires']<0 or stone['type']==6700)
    session.pop('fairy_quote',None)
    return service.game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),p.item_description(main_id),text_notice('本服仙器重洗完成。')))

def grade_six(service,reader):
    from native946_equipment import records
    code,main_id=reader.integer(),reader.integer()
    count=reader.take(1)[0]
    if code!=5 or count!=3:raise ValueError('六阶仙器打造需要四个材料栏。')
    ids=[main_id]+[reader.integer() for _ in range(count)]
    reader.finish()
    if service.gear_session('xianqi').get('preview')!='fairy_six':raise ValueError('请先在崔无眠处打开六阶合成窗口。')
    p=service.p
    with p.transaction() as db:
        item,second,essence,crystal=validate_inputs(service,db,ids)
        stored=records(db,p.cid)
        old=gear(db,service,item,stored,5)
        gear(db,service,second,stored,5)
        if (essence['type'],crystal['type'])!=(46544,46844):raise ValueError('第三、四栏分别需要仙器精魂和旷世晶石。')
        clean(db,p.cid,item)
        clean(db,p.cid,second,sacrifice=True)
        pool=candidates(item['type'],6,True)
        if not pool:
            pool=[k for k in candidates(item['type'],6,False) if ITEMS[str(k)]['role']==ITEMS[str(item['type'])]['role']]
        if not pool:raise ValueError('主仙器尚无可用的同角色、同部位六阶成品。')
        target=choice(pool)
        debit(db,p.cid,GRADE6_FEE)
        for material in (second,essence,crystal):consume(db,material)
        replace(db,service,item,old,target,any(r['expires']<0 for r in (second,essence,crystal)))
    return service.game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),p.item_description(main_id),
                                      text_notice('六阶仙器合成成功，主仙器的炼化、绑定和剩余耐久已保留。')))

def supply(service):
    from native946_inventory_features import give
    p=service.p
    with p.transaction() as db:
        debit(db,p.cid,CRYSTAL_COST)
        give(db,p,46844,bound=True)
    return service.game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),text_notice('已购得一枚绑定的旷世晶石。')))
