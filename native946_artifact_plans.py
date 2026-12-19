"""Native three-plan loadouts. Only the active plan occupies inventory cells."""
from collections import Counter
from decimal import Decimal
from native946_role_systems import require,save,state,wire
from native946_role_artifacts import ACTIVE_PAGE,STORAGE_PAGE,ALL_ARTIFACTS,LEGACY_ARTIFACTS,BOX_DATA

PLAN_COUNT=3
GRIDS=range(1,7)
TRIGRAM={'111':'ReSeal','000':'ReDisorder','001':'ReThunder','110':'ReWind',
         '100':'ReFaint','011':'RePoison','010':'ReWater','101':'ReFire'}


def generation_of(kind,progress):
    return int(progress.get('generation',1 if kind in LEGACY_ARTIFACTS else 2))


def native_base(kind,generation,shape):
    if kind in LEGACY_ARTIFACTS or generation<2:return ''
    profiles=BOX_DATA['bases'][str(kind)]['profiles']
    profile=next((r for r in profiles if not r['shapes'] or shape in r['shapes']),None)
    return profile['tiers'][max(2,min(9,generation))-2] if profile else ''


def extra_candidates(kind,generation,shape):
    if generation<2:return {}
    own={part.split('+')[0] for part in native_base(kind,generation,shape).split('/')}
    result={}
    for name,source in BOX_DATA['fusion_rules']['base_pool'].items():
        if name not in own:
            options=native_base(int(source),generation,shape).split('/')
            result[name]=next(part for part in options if part.split('+')[0]==name)
    return result


def base_text(kind,generation,shape,extra=()):
    # A native line can contain several linked resistances. The native cap counts lines.
    lines=[v for v in (native_base(kind,generation,shape),) if v]
    if extra:
        candidates=extra_candidates(kind,generation,shape)
        lines.extend(candidates[key] for key in dict.fromkeys(extra) if key in candidates)
    return '#r'.join(lines[:BOX_DATA['fusion_rules']['base_cap']])


def effects(db,cid):
    from native946_equipment import DIRECT,FLAT_SECONDARY,ELEMENT_FLAT_DAMAGE,PERCENT,ACCESSORY_RESISTS
    worn=db.execute('SELECT i.id,i.slot,i.type,c.role_id FROM inventory i JOIN characters c ON c.id=i.character_id '
                    'WHERE c.id=? AND i.page=? AND i.slot BETWEEN 1 AND 3 ORDER BY i.slot',(cid,ACTIVE_PAGE)).fetchall()
    if not worn:return {}
    saved=state(db,cid,'artifacts')
    result=Counter()
    bits=[]
    for row in worn:
        kind=row['type']
        if kind not in ALL_ARTIFACTS:continue
        bits.append(str(LEGACY_ARTIFACTS[kind]['polarity'] if kind in LEGACY_ARTIFACTS else BOX_DATA['bases'][str(kind)]['polarity']))
        progress=saved.get('item_progress',{}).get(str(row['id']),{})
        text=base_text(kind,generation_of(kind,progress),row['role_id'],progress.get('extra_bases',()))
        for part in text.replace('#r','/').split('/'):
            if '+' not in part:continue
            name,raw=part.split('+',1)
            amount=Decimal(raw.rstrip('％%'))
            flat=DIRECT.get(name) or ACCESSORY_RESISTS.get(name) or FLAT_SECONDARY.get(name) or ELEMENT_FLAT_DAMAGE.get(name)
            if flat:
                result[flat]+=int(amount)
            else:
                key=PERCENT.get(name) or {'抗法宝':'FBResist','加强巫力伤害':'AddWuliHurt','抗七杀':'ReQiShaRate'}[name]
                result[key]+=int(amount*(1 if key in ('FBResist','AddWuliHurt') else 10))
    if len(bits)==3:
        key=TRIGRAM[''.join(bits)]
        result[key]+=100 if key in ('ReSeal','ReDisorder','ReFaint','RePoison') else 1000
    return result


def data(db,cid):
    saved=state(db,cid,'artifact_plans',dict(index=1,plans={}))
    rows={r['id']:dict(r) for r in db.execute('SELECT id,type,page,slot FROM inventory WHERE character_id=? AND page IN (?,?)',
                                             (cid,ACTIVE_PAGE,STORAGE_PAGE)) if r['type'] in ALL_ARTIFACTS}
    plans={i:[iid if iid in rows else 0 for iid in saved['plans'].get(str(i),[0]*6)] for i in range(1,PLAN_COUNT+1)}
    active=[0]*6
    for iid,r in rows.items():
        if r['page']==ACTIVE_PAGE and r['slot'] in GRIDS:active[r['slot']-1]=iid
    plans[saved['index']]=active
    return saved['index'],plans,rows


def status(db,cid):
    return wire(4394,state(db,cid,'artifact_plans').get('index',1),PLAN_COUNT)


def place(db,cid,requested,rows):
    from native946_inventory_locks import require_unlocked
    used=[iid for iid in requested if iid]
    require(len(used)==len(set(used)),'同一实例只能占一个位置。')
    targets={iid:(ACTIVE_PAGE,i) for i,iid in enumerate(requested,1) if iid}
    require(all(rows[iid]['type'] not in LEGACY_ARTIFACTS for iid in requested[3:] if iid),'旧法宝使用天、地、人位置。')
    for trio in (requested[:3],requested[3:]):
        kinds=[rows[iid]['type'] for iid in trio if iid]
        require(len(kinds)==len(set(kinds)),'同组三个位置不能重复装备同种法宝。')
    occupied={r['slot'] for r in db.execute('SELECT id,slot FROM inventory WHERE character_id=? AND page=?',(cid,STORAGE_PAGE)) if r['id'] not in targets}
    free=iter(i for i in range(1,25) if i not in occupied)
    for iid,r in rows.items():
        if r['page']==ACTIVE_PAGE and r['slot'] in GRIDS and iid not in targets:
            slot=next(free,None)
            require(slot is not None,'法宝物品栏空间不足，无法切换。')
            targets[iid]=(STORAGE_PAGE,slot)
    changes={iid:dest for iid,dest in targets.items() if (rows[iid]['page'],rows[iid]['slot'])!=dest}
    for iid in changes:require_unlocked(db,cid,iid)
    for iid in changes:
        db.execute('UPDATE inventory SET page=-1,slot=? WHERE id=? AND character_id=?',(-iid-1000,iid,cid))
    for iid,(page,slot) in changes.items():
        db.execute('UPDATE inventory SET page=?,slot=? WHERE id=? AND character_id=?',(page,slot,iid,cid))


def receive(game,db,mid,args):
    from native946_progression import lua_data
    from native946_inventory_locks import require_unlocked
    cid=game.progression.cid
    current,plans,rows=data(db,cid)
    if mid==4396:return [wire(4392,lua_data(plans))]
    index=args[0]
    require(index in plans,'法宝方案编号无效。')
    if mid==4395:
        place(db,cid,plans[index],rows)
        save(db,cid,'artifact_plans',dict(index=index,plans=plans))
        return [wire(4394,index,PLAN_COUNT)]
    _,iid,grid,op=args
    require(grid in GRIDS and op in (0,1),'法宝方案操作无效。')
    target=plans[index]
    if op==1:
        require(iid in rows,'请选择本人法宝物品栏或装备栏中的法宝。')
        require(grid<=3 or rows[iid]['type'] not in LEGACY_ARTIFACTS,'旧法宝使用天、地、人位置。')
        require_unlocked(db,cid,iid)
        require(all(other==0 or j==grid or other!=iid for j,other in enumerate(target,1)), '该法宝已在此方案。')
        group=range(1,4) if grid<=3 else range(4,7)
        require(all(j==grid or not target[j-1] or rows[target[j-1]]['type']!=rows[iid]['type'] for j in group),
                '同组三个位置不能重复装备同种法宝。')
        target[grid-1]=iid
    else:
        require(iid and target[grid-1]==iid,'该位置已变化，请刷新方案。')
        target[grid-1]=0
    if current==index:place(db,cid,target,rows)
    save(db,cid,'artifact_plans',dict(index=current,plans=plans))
    return [wire(4393,index,iid,grid,op)]
