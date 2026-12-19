"""Classic growth guide scores derived from a character's saved training, equipment and companions."""
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
from time import time

from native946_codec import packet,text_notice
from native946_role_systems import state,save
from native946_story_comments import table_wire

RULES=json.loads(Path(__file__).with_name('native946_growth_assessment_data.json').read_text('utf8'))
REQUESTS={5116,5117,5119,5122,5123,5124,5127}
WRITES={5122}
KEY='growth_guide_946'
ATTR={'attack':'AttAll','hpmax':'HpMax','mpmax':'MpMax','initiative':'DodAll','defense':'DefAll',
      'strength':'Str','mag':'Mag','cor':'Cor','speed':'Spe','气血':'HpMax','法力':'MpMax','最大气血':'HpMax','最大法力':'MpMax'}


def modules(db,cid,info):
    from native946_role_growth import gold,talents
    from native946_role_artifacts import ACTIVE_PAGE, ACTIVE_GRIDS
    from native946_hero_titles import effects
    rule=RULES['realm']
    skill=db.execute('SELECT coalesce(sum(rank),0) FROM learned_skills WHERE character_id=?',(cid,)).fetchone()[0]
    race=db.execute('SELECT tier FROM native_race_fabao WHERE character_id=?',(cid,)).fetchone()
    artifacts=db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND page=? AND slot BETWEEN ? AND ?',
                         (cid,ACTIVE_PAGE,min(ACTIVE_GRIDS),max(ACTIVE_GRIDS))).fetchone()[0]
    kids=[json.loads(r[0]) for r in db.execute('SELECT value FROM native_babies WHERE character_id=?',(cid,))]
    return {
        'XiuLianScore':{'GoldBody':sum(gold(db,cid)['ranks']), 'Talent':sum(talents(db,cid)['levels'].values())},
        'SkillScore':{'SchoolSkill':skill*rule['school_skill_points_per_rank'],'Resistant':info['uscore']},
        'SummonScore':{'SummonBase':info['summon_score']},
        'FabaoScore':{'Fabao':artifacts*rule['equipped_artifact_points'],'RaceFabao':race[0]*rule['ancestor_tier_points'] if race else 0},
        'BabyScore':{'Wuxing':max((v.get('wuxing',0) for v in kids),default=0),
                     'BabySkill':max((sum(v.get('skills',{}).values()) for v in kids),default=0)},
        'ExtraScore':{'Guanzhi':state(db,cid,'official').get('level',0),'Title':sum(abs(v) for v in effects(db,cid).values() if isinstance(v,(int,float)))},
        'LinShiScore':{}
    }


def read_equipment(db,cid):
    from native946_equipment import ALIASES, records
    from native946_equipment_atlas import CATALOG
    from native946_equipment_score import PROPERTY_NAMES,RULES as scores
    from native946_gear_sockets import worn_properties
    from native946_inventory import active_page
    from native946_progression import GEAR
    page=active_page(db,cid)
    gems=worn_properties(db,cid,page)
    found=records(db,cid)
    result={}
    for item in db.execute('SELECT id,type,slot FROM inventory WHERE character_id=? AND page=? AND slot BETWEEN 1 AND 10',(cid,page)):
        i=item['id'];base=found.get(i);starter=GEAR.get(item['type'])
        if not base and not starter:continue
        forge=db.execute('SELECT traits FROM native_refinement WHERE item_id=? AND character_id=? AND (expires=0 OR expires>?)',
                         (i,cid,int(time()))).fetchone()
        traits=json.loads(forge[0]) if forge else ()
        sections={'MakeTrait':(base['properties'] if base else starter[1]).items(),
                  'GemTrait':gems.get(i,{}).items(),'ForgeTrait':[v[:2] for v in traits]}
        details={}
        for key,pairs in sections.items():
            parts=defaultdict(float)
            for prop,value in pairs:
                prop=ALIASES.get(prop,prop)
                label,percent=CATALOG['labels'].get(prop,[prop,False])
                native=ATTR.get(prop) or ATTR.get(PROPERTY_NAMES.get(prop)) or label.removeprefix('Duds')
                parts[native]+=value*(10 if percent else 1)
            details[key]=dict(parts)
        result[item['slot']]=(base['grade'] if base else scores['starter_grade'],details)
    return result


def plan_equipment(equipment,plan):
    from native946_equipment_score import RULES as local
    cfg=RULES['PlanConfig'][plan-1]
    weight_names={native:key for key,native in ATTR.items() if key.isascii()}
    aggregate={'MakeTrait':0,'GemTrait':0,'ForgeTrait':0}
    visible={}
    for slot,(quality,sections) in equipment.items():
        parts={};slot_score=0
        for section,attrs in sections.items():
            allowed=RULES['EquipAttrConfig'][cfg[section+'PlanIndex']-1].get('Slot'+str(slot),[])
            selected={k:v for k,v in attrs.items() if k in allowed}
            # Native base stat units vary. The guide uses the realm's item-score weights.
            points=sum(Decimal(str(max(0,v)))*Decimal(local['property_weights'].get(weight_names.get(k,k),local['default_property_weight'])) for k,v in selected.items())
            points=int(points)+(quality*local['points_per_grade'] if section=='MakeTrait' else 0)
            aggregate[section]+=points
            slot_score+=points
            if selected:parts[section]=selected
        parts['TotalScore']=slot_score
        visible[str(slot)]=parts
    return aggregate,visible


def activity(db,cid):
    now=int(time())
    counts=dict(db.execute("""SELECT substr(battle_id,1,instr(battle_id,':')-1),count(*) FROM battle_results
        WHERE character_id=? AND victory=1 AND settled_at BETWEEN ? AND ? GROUP BY 1""",(cid,now-30*86400,now)))
    return {row['Key']:counts.get(source,0) for row,(source,_) in zip(RULES['GameplayConfig'],RULES['realm']['task_sources'])}


def assess(db,p,info,plans,current,stamp):
    if info['flyreigrade']<RULES['GradeLimit']:raise ValueError('成长评估须达到飞升140级。')
    if not plans:raise ValueError('该角色尚无对应的主修方向。')
    if current and stamp-current.get('stamp',0)<RULES['EvaluateCd']:raise ValueError('两次实力评估需间隔十分钟。')
    equip=read_equipment(db,p.cid)
    base=modules(db,p.cid,info)
    directions={}
    for plan in plans:
        score,items=plan_equipment(equip,plan)
        groups=dict(base,EquipScore=score)
        total=int(sum(sum(v.values()) for v in groups.values()))
        directions[str(plan)]={'groups':dict(groups,TotalScore=total),'slots':items}
    new={'stamp':stamp,'plans':directions}
    save(db,p.cid,KEY,new)
    return new


def eligible_plans(info):
    from native946_local_queries import GUIDE_PLANS
    return GUIDE_PLANS.get(f"{info['race']}/{info['sex']}/{info['school']}",[])


def hidden(db,cid):
    return state(db,cid,'native_panel_settings').get('guide_rank_hidden',0)


def records(db,plan):
    rows=[]
    for r in db.execute('SELECT s.character_id,c.name,s.value FROM native_role_system_state s JOIN characters c ON c.id=s.character_id WHERE s.system=?',(KEY,)):
        data=json.loads(r['value']);entry=data['plans'].get(str(plan))
        if entry:rows.append((r['character_id'],r['name'],data['stamp'],entry))
    rows.sort(key=lambda r:(-r[3]['groups']['TotalScore'],r[2],r[0]))
    return rows


def merge_max(target,source):
    for k,v in source.items():
        if isinstance(v,dict):merge_max(target.setdefault(k,{}),v)
        elif isinstance(v,(float,int)):target[k]=max(target.get(k,v),v)


def rank_line(db,viewer,idx,row):
    from native946_nice_ids import identity
    cid,name,stamp,entry=row
    mask=hidden(db,cid)
    expose=not mask or cid==viewer
    return [idx,cid if expose else 0,identity(db,cid)['showid'] if expose else 0,name if expose else '******',0,
            '本机接入' if expose else '******',entry['groups']['TotalScore'],mask]


def main(game,db,info,plan,own):
    selected=own.get('plans',{})
    if plan==-1 and selected:plan=int(max(selected,key=lambda k:selected[k]['groups']['TotalScore']))
    game._guide_plan=plan
    entry=selected.get(str(plan))
    if not entry:return packet(5121,['profile_info','number','number',*['string']*4],[info,plan,0,'{}','{}','{}','{}'])
    maxima={}
    for row in records(db,plan):
        for values in row[3]['groups'].values():
            if isinstance(values,dict):merge_max(maxima,values)
    return packet(5121,['profile_info','number','number',*['string']*4],
                  [info,plan,own['stamp'],table_wire(entry['groups']),table_wire(maxima),'{}','{}'])


def receive(game,mid,r):
    from native946_observed_requests import profile_details
    from native946_mail import blocked
    p=game.progression
    plan=r.integer() if mid not in (5122,5123) else getattr(game,'_guide_plan',-1)
    use_personal_plans=mid==5119 and plan==-1
    span=(r.integer(),r.integer()) if mid==5116 else ()
    target,host=(r.integer(),r.integer()) if mid==5119 else (0,0)
    r.finish()
    if plan!=-1 and not 1<=plan<=len(RULES['PlanConfig']):raise ValueError('成长方案编号无效。')
    info=profile_details(game,0,p.cid,include_equipment=False)[0]
    plans=eligible_plans(info)
    with p.transaction(write=mid==5122) as db:
        own=state(db,p.cid,KEY)
        if mid in (5124,5122):
            if plan!=-1 and plan not in plans:raise ValueError('该主修方向不适合当前角色。')
            if mid==5122:
                own=assess(db,p,info,plans,own,int(time()))
                plan=-1
            return main(game,db,info,plan,own)
        if info['flyreigrade']<RULES['GradeLimit']:raise ValueError('成长指引综合实力功能须达到飞升140级。')
        if plan==-1:
            selected=own.get('plans',{})
            plan=int(max(selected,key=lambda k:selected[k]['groups']['TotalScore'])) if selected else next(iter(plans),1)
        allrows=records(db,plan)
        if mid==5116:
            start,end=span
            if start<1 or end<start or end-start>=10 or end>RULES['RankClientLimit']:raise ValueError('成长榜分页无效。')
            found=[table_wire(rank_line(db,p.cid,i,v)) for i,v in enumerate(allrows[start-1:end],start)]
            return packet(5114,['number','number','number','number',('array','string')],[plan,start,end,min(len(allrows),RULES['RankClientLimit']),found])
        mine=next(((idx,row) for idx,row in enumerate(allrows,1) if row[0]==p.cid),None)
        if mid==5117:
            line=rank_line(db,p.cid,*mine) if mine else [0,p.cid,info['showid'],info['name'],0,'本机接入',0,hidden(db,p.cid)]
            return packet(5115,['number','string'],[plan,table_wire(line)])
        if mid==5127:
            if plan not in plans:raise ValueError('该主修方向不适合当前角色。')
            _,slots=plan_equipment(read_equipment(db,p.cid),plan);top={}
            for row in allrows:merge_max(top,row[3]['slots'])
            return packet(5128,['number','string','string'],[plan,table_wire({int(k):v for k,v in slots.items()}),table_wire({int(k):v for k,v in top.items()})])
        if mid==5123:
            metrics=activity(db,p.cid);others=[v for v in allrows if v[0]!=p.cid]
            nearest=min(others,key=lambda v:abs(v[3]['groups']['TotalScore']-mine[1][3]['groups']['TotalScore'])) if mine and others else None
            return packet(5120,['string','string'],[table_wire(metrics),table_wire(activity(db,nearest[0]) if nearest else {})]),text_notice('本服六栏依次采用近三十天实际通关或获胜次数：'+'、'.join(name for _,name in RULES['realm']['task_sources'])+'。')
        if host or target==p.cid or hidden(db,target) or blocked(db,p.cid,target) or blocked(db,target,p.cid):
            raise ValueError('该角色的综合实力资料不可对比。')
        other_plan=plan
        if use_personal_plans:
            target_plans=state(db,target,KEY).get('plans',{})
            if target_plans:other_plan=int(max(target_plans,key=lambda k:target_plans[k]['groups']['TotalScore']))
        counterparts=allrows if other_plan==plan else records(db,other_plan)
        other=next(((idx,row) for idx,row in enumerate(counterparts,1) if row[0]==target),None)
        if not mine or not other:raise ValueError('双方需先完成对应主修方向的实力评估。')
        opponent=profile_details(game,0,target,include_equipment=False)[0]
        def side(profile,ranked,which):
            idx,row=ranked
            return dict(name=profile['name'],icon=profile['icon'],icon_frame=profile['icon_frame'],id=profile['id'],planindex=which,
                        rank=idx,plandata=table_wire(row[3]['groups']))
        return packet(5118,['guide_system_player_tbl']*2,[side(info,mine,plan),side(opponent,other,other_plan)])
