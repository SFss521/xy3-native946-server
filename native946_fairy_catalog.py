"""Classic fairy item families. Realm bases fill item IDs without verified base attributes."""
from collections import defaultdict
from pathlib import Path
import json

CATALOG=json.loads(Path(__file__).with_name('native946_fairy_item_catalog.json').read_text('utf8'))
ITEMS=CATALOG['items']
MATERIALS=CATALOG['materials']
# Each tier adds these flat values. The three secondary choices keep split item IDs distinct.
SLOT_RULES={
    1:({'防御':100},('根骨','灵性','力量')),
    2:({'最大法力':150},('灵性','根骨','敏捷')),
    3:({'防御':140,'最大气血':100},('根骨','力量','灵性')),
    4:({'攻击':180},('力量','灵性','敏捷')),
    5:({'速度':15},('敏捷','力量','根骨')),
    8:({'最大气血':110,'防御':35},('根骨','力量','灵性')),
    9:({'最大法力':110,'攻击':35},('灵性','敏捷','力量')),
}

def bases(verified,market,rare):
    with Path(__file__).with_name('native946_refinement_data.json').open(encoding='utf8') as file:
        upgrades=json.load(file)['fairy_upgrades']
    profiles={**market,**verified}
    for row in (*upgrades.values(),*rare.values()):
        key=str(row.get('native_type',row.get('id')))
        if key not in ITEMS or key in profiles:continue
        properties=row.get('fixed_properties') or row.get('properties')
        if properties:
            profiles[key]=dict(grade=ITEMS[key]['grade'],slot=ITEMS[key]['slot'],properties=properties,
                               percent=[],source='本服原有仙器合成或升阶成品')
    anchors=defaultdict(list)
    for key in sorted(profiles,key=int):
        if key in ITEMS:
            r=ITEMS[key]
            anchors[(r['meta']['name'],r['grade'],r['slot'])].append((key,profiles[key]))
    missing=defaultdict(int)
    for key in sorted(ITEMS,key=int):
        if key in profiles:continue
        r=ITEMS[key];grade=r['grade'];slot=r['slot'];family=(r['meta']['name'],grade,slot)
        idx=missing[family];missing[family]+=1
        if anchors[family]:
            match,p=anchors[family][idx%len(anchors[family])]
            properties=p['properties'].copy()
            percent=list(p.get('percent',[]))
            source='本服同名、同阶、同部位属性 '+match
        else:
            base,choices=SLOT_RULES[slot]
            properties={name:amount*grade for name,amount in base.items()}
            properties[choices[idx%len(choices)]]=8*grade
            percent=[]
            source='本服分部位阶数公式'
        profiles[key]=dict(grade=grade,slot=slot,properties=properties,percent=percent,source=source,realm=True)
    return profiles

def creation(kind):
    from native946_equipment import FAIRY_PROFILES,DATA
    key=str(kind)
    r=ITEMS[key];base=FAIRY_PROFILES[key];grade=r['grade']
    profile=dict(reference_id=-kind,native_type=kind,grade=grade,slot=r['slot'],role=r['role'],need={},
                 kind='仙器',level=(50,70,100,120,140,160)[grade-1],rebirth=0,durability=5000+500*grade,
                 rule_version='946本服仙器图鉴',level_exempt=r['exempt'])
    for existing in DATA['rare_equipment'].values():
        if existing.get('kind')=='仙器' and existing.get('native_type')==kind and existing['grade']==grade:
            profile.update(existing)
            break
    profile['realm_fairy_type']=kind
    return profile,base['properties'].copy()
