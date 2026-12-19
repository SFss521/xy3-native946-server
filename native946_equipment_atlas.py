"""Read-only 946 workshop and fairy panels, sourced from the realm's actual equipment profiles."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path

from native946_characters import ROLES
from native946_codec import packet,text_notice
from native946_equipment import (ALIASES,CBG_GEAR,COMPLETION,CRAFTING_F1,CRAFTING_SAMPLES,CRAFTING_WITCH,
    DATA,FAIRY_PROFILES,PERCENT)
from native946_story_comments import table_wire
from native946_workshops import DATA as SHOPS

CATALOG=json.loads(Path(__file__).with_name('native946_equipment_atlas_data.json').read_text('utf8'))
ROLES_BY_NAME={r['name']:r['race'] for r in ROLES.values()}
DIRECTIONS={'通用':'None','均衡':'None','力量':'Str','灵性':'Mag','根骨':'Cor','敏捷':'Spe'}
RACES=(0,1,2,3,7)
VISIBLE=(11,12,13,14,15,1001,1002,1003,1004)

def races(role):
    named={ROLES_BY_NAME[n] for n in role.replace('、',',').split(',') if n in ROLES_BY_NAME}
    if named:return named
    return {rid for name,rid in (('人',1),('妖',2),('仙',3),('巫',7)) if name in role and '全部' not in role}

def key_and_scale(label,percent):
    # The stock formatter divides known percentage fields by ten. Keep explicit
    # units for labels whose local display convention differs from the client.
    label=label.removeprefix('增加') if label in ('增加攻击','增加气血','增加法力','增加速度') else label
    preferred=CATALOG['labels'].get(label)
    if preferred and preferred[1]==percent:return preferred[0],10 if percent else 1
    return label+('（%）' if percent else ''),1

def candidates(i):
    key=str(i)
    sample=CRAFTING_SAMPLES['profiles'].get(key)
    sample_dir=DATA['crafting']['medicine_attributes'].get(str(sample['medicine']),'均衡') if sample else None
    def uses_sample(direction,role):
        return sample and sample_dir==direction and (not sample.get('match_source_role') or sample['role']==role)
    if key in COMPLETION['accessories']:
        accessory=COMPLETION['accessories'][key]
        if not uses_sample('通用',accessory['role']):yield '通用',races(accessory['role']),accessory['rows'],True,{}
    elif key in CRAFTING_WITCH['recipes']:
        rule=CRAFTING_WITCH['recipes'][key]
        for direction,rows in CRAFTING_WITCH['templates'][rule['template']].items():
            if not uses_sample(direction,rule['role']):yield direction,{7},rows,True,{}
    elif key in CRAFTING_F1['recipes']:
        for role,group in CRAFTING_F1['recipes'][key]['roles'].items():
            for direction,profile in group['directions'].items():
                if uses_sample(direction,role):continue
                yield direction,{group['native_race']} if group['native_race'] else races(role),profile['rows'],True,{}
    else:
        for direction,group in DATA['crafting']['profiles'].get(key,{}).items():
            for p in group if isinstance(group,list) else [group]:
                if uses_sample(direction,p.get('role','')):continue
                allowed={p['native_race']} if p.get('native_race') else races(p.get('role',''))
                yield direction,allowed,p.get('rows',[]),False,{}
    if sample:
        yield sample_dir,races(sample['role']),[],True,sample['properties']

@lru_cache(maxsize=512)
def workshop(wid,grade,race,name):
    groups=defaultdict(dict)
    for i,recipe in enumerate(SHOPS['recipes']):
        if (recipe['result_name'],recipe['equip_grade'])!=(name,grade) or wid not in (0,recipe['zuofang_id']):continue
        for direction,race_ids,rows,explicit,props in candidates(i):
            if direction not in DIRECTIONS or (race and race_ids and race not in race_ids):continue
            dest=groups[DIRECTIONS[direction]]
            for choices in rows:
                for item in choices:
                    label=item['name'];divisor=item.get('divisor',1)
                    is_percent=divisor==10 if explicit else ALIASES.get(label,label) in PERCENT
                    key,scale=key_and_scale(label,is_percent)
                    low,high=item['low']*scale/divisor,item['high']*scale/divisor
                    old=dest.get(key,(low,high));dest[key]=(min(old[0],low),max(old[1],high))
            for label,value in props.items():
                key,scale=key_and_scale(label,label=='加强震慑')
                val=value*scale;old=dest.get(key,(val,val));dest[key]=(min(val,old[0]),max(val,old[1]))
    return {direction:[dict(n=k,min=lo,max=hi,fixed=int(lo==hi)) for k,(lo,hi) in attrs.items()]
            for direction,attrs in groups.items() if attrs}

@lru_cache(maxsize=512)
def fairy(name,race,grade):
    missing=0;types=[];known=set()
    for kind,(label,tier,allowed) in CATALOG['fairy'].items():
        if (label,tier)!=(name,grade) or (race and allowed and race not in allowed):continue
        p=FAIRY_PROFILES.get(kind)
        if not p:
            missing+=1
            continue
        percent=p.get('percent',[])
        line=[]
        for stat,value in p['properties'].items():
            key,scale=key_and_scale(stat,stat in percent)
            line.append((key,value*scale))
        signature=tuple(sorted(line))
        if signature and signature not in known:
            types.append({'Attr':[{'n':key,'v':v} for key,v in line]})
            known.add(signature)
    return types,missing

def receive(mid,r):
    if mid==5469:
        wid,grade,race=r.integer(),r.integer(),r.integer()
        name=r.string().decode('gb18030');r.finish()
        if wid not in range(8) or race not in RACES or grade not in VISIBLE or not 1<=len(name)<=50:raise ValueError('装备图鉴的作坊、等级、名称或种族无效。')
        result=workshop(wid,grade,race,name)
        frame=packet(5470,['number']*3+['string'],[wid,grade,race,table_wire(result)])
        if not result:return frame,text_notice('本服暂无该作坊、种族与装备档位的成品属性。')
        return frame
    name=r.string().decode('gb18030');race,grade=r.integer(),r.integer();r.finish()
    if grade not in range(1,7) or race not in RACES or not 1<=len(name)<=50:raise ValueError('仙器图鉴的阶数、名称或种族无效。')
    result,missing=fairy(name,race,grade)
    frame=packet(5499,['string','number','number','string'],[name,race,grade,table_wire(result)])
    if missing:return frame,text_notice(f'本服有{len(result)}种已核属性组合，另有{missing}个客户端物品编号缺本服基础属性。')
    if not result:return frame,text_notice('该阶数和种族没有对应的本服仙器。')
    if any(FAIRY_PROFILES[k].get('realm') for k,(label,tier,roles) in CATALOG['fairy'].items()
           if (label,tier)==(name,grade) and (not race or not roles or race in roles)):
        return frame,text_notice('本页含按本服规则打造的仙器，展示值与本服成品一致。')
    return frame
