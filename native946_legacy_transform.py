"""Stock 946 single-skill transformation album and physical transformation cards."""
import json
from pathlib import Path
from time import time

from native946_codec import packet, text_notice
from native946_role_systems import save, state
from native946_training import grade_number, state as cultivation

DATA = json.loads(Path(__file__).with_name('native946_legacy_transform_data.json').read_text('utf8'))
RULES = DATA['local_rules']
CARDS = {int(k):v for k,v in DATA['cards'].items()}
ITEMS = {str(k):v['item'] for k,v in CARDS.items()}
REQUESTS = set(range(2077,2091)) | {3142}
WRITES = {2078,2081,2082,2083,2085,2087,2088,2090}
PAIRS = ('array','pair_number')
SYSTEM = 'legacy_transform'


def album(db,cid):
    return state(db,cid,SYSTEM,dict(level=0,stock={},learned={}))


def stamina(record, now):
    maximum,period = RULES['stamina_max'],RULES['stamina_seconds']
    elapsed=max(0,now-record.get('spent_at',now))
    return min(maximum,record.get('stamina',maximum)+elapsed//period)


def pairs(mapping):
    return [dict(key=int(key),value=value) for key,value in sorted(mapping.items(),key=lambda part:int(part[0])) if value]


def allowed(record,card):
    row=CARDS[card]
    return record['level']>=row['skill'] and (row['kind']==1 or record['learned'].get(str(row['skill']))==card)


def hero_grade(db,p):
    row=db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()
    return grade_number(row,cultivation(db,p.cid))


def apply_shape(db,p,card,now):
    shape=CARDS[card]
    if hero_grade(db,p)<shape['level']:
        raise ValueError('未达到此卡的使用等级。')
    active=db.execute('SELECT shape,expires FROM native_transform_state WHERE character_id=?',(p.cid,)).fetchone()
    if active and active[0]==shape['shape'] and active[1]>now:
        raise ValueError('这一造型正在生效。')
    db.execute('INSERT INTO native_transform_state VALUES(?,?,?) ON CONFLICT(character_id) DO UPDATE SET '
               'shape=excluded.shape,expires=excluded.expires',(p.cid,shape['shape'],now+RULES['seconds']))


def use_item(game,target,iid,card):
    from native946_inventory_features import consume, owned
    from native946_cosmetics import Cosmetics
    p=game.progression
    if game.battle or target not in (0,p.cid):
        raise ValueError('请在战斗外由人物使用变身卡。')
    with p.transaction() as db:
        if owned(db,p.cid,iid)['type']!=card:
            raise ValueError('选中的变身卡已经变化。')
        apply_shape(db,p,card,int(time()))
        consume(db,p.cid,iid)
    p._cached_snapshot=None
    return game.defer_packets(lambda:(*p.item_packets(),*Cosmetics(game).visual_packets()))


def receive(game,mid,r):
    from native946_inventory_features import give
    from native946_cosmetics import Cosmetics
    p=game.progression
    value=None if mid in (2080,2084,2089) else r.integer()
    count=r.integer() if mid in (2082,2083,2087,2088) else 1
    r.finish()
    if (value is not None and mid!=2081 and value not in CARDS) or not 1<=count<=99:
        raise ValueError('卡片编号或数量无效。')
    if mid in WRITES and game.battle:
        raise ValueError('请在战斗外操作七十二变。')
    now=int(time())
    with p.transaction(write=mid in WRITES) as db:
        record=album(db,p.cid)
        level,stock,learned=record['level'],record['stock'],record['learned']
        if mid in (2084,2089):
            # Both the current and the older shortcut send 2089. The 946 suite uses the 80-card panel.
            return packet(2070,['number',PAIRS,PAIRS,('array','number')],[level,pairs(stock),pairs(learned),[]])
        if mid in (2080,2081):
            want=level+1
            fee=want*RULES['upgrade_cash_per_level']
            if mid==2080:
                return packet(2072,['number']*4,[level,want,fee,0])
            if value!=want or want>RULES['max_level'] or hero_grade(db,p)<want:
                raise ValueError('目标等级或人物等级不符合升级条件。')
            if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(fee,p.cid,fee)).rowcount:
                raise ValueError('学习变化术的现金不足。')
            record['level']=want
            save(db,p.cid,SYSTEM,record)
            reply=packet(2071,['number'],[want])
            p._cached_snapshot=None
            return game.defer_packets(lambda:(reply,*p.attribute_packets()))
        card=value
        info=CARDS[card]
        key=str(card)
        quantity=stock.get(key,0)
        desc=info['item']['desc']+f"#r本服制作每张消耗{RULES['make_stamina']}体力，变身消耗一张，持续一小时。"
        if mid in (2077,2079,2086,3142):
            if mid==2079:
                return packet(2069,['number','string'],[card,desc])
            game._legacy_card_selection=card
            if mid==3142:
                return packet(3141,['number','string','number','number','number'],[card,desc,0,RULES['make_stamina'],quantity])
            current=packet(2068,['number','string','number','number'],[card,desc,0,RULES['make_stamina']])
            if mid==2086:
                return current,packet(2075,['number','string','number','number','number'],[card,desc,0,0,RULES['make_stamina']])
            return current
        if mid==2078:
            band=str(info['skill'])
            if info['kind']!=2 or level<info['skill'] or learned.get(band,card)!=card:
                raise ValueError('该档神秘卡尚未解锁或已经选定。')
            learned[band]=card
            save(db,p.cid,SYSTEM,record)
            return packet(2073,[PAIRS],[pairs(learned)])
        if getattr(game,'_legacy_card_selection',None)!=card:
            raise ValueError('请重新点选卡片，再确认本次操作。')
        if mid in (2082,2087):
            remaining=stamina(record,now)
            cost=count*RULES['make_stamina']
            if not allowed(record,card) or remaining<cost or quantity+count>9999:
                raise ValueError('制作条件、体力或卡册容量不足。')
            period=RULES['stamina_seconds']
            stamp=now if remaining==RULES['stamina_max'] else now-(now-record.get('spent_at',now))%period
            record.update(stamina=remaining-cost,spent_at=stamp)
            delta=count
        else:
            if quantity<count:
                raise ValueError('卡册中的数量不足。')
            if mid in (2083,2088):
                give(db,p,card,count)
            else:
                apply_shape(db,p,card,now)
            delta=-count
        stock[key]=quantity+delta
        if not stock[key]:
            del stock[key]
        save(db,p.cid,SYSTEM,record)
    game._legacy_card_selection=None
    p._cached_snapshot=None
    def render():
        result=[packet(i,['number','number'],[card,delta]) for i in (2067,2074)]
        if mid in (2083,2088):
            result.extend(p.item_packets())
        elif mid in (2085,2090):
            result.extend(Cosmetics(game).visual_packets())
        else:
            result.extend(p.attribute_packets())
        return tuple(result)
    return game.defer_packets(render)
