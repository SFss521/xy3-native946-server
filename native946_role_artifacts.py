"""Owned artifacts, native equipment slots and local spirit-box rules."""
import json
from pathlib import Path
from secrets import SystemRandom
from time import time

from native946_role_systems import state,save,wire,require,notice,number
from native946_role_battle import DATA, LIULI_LAMP, description

TYPES={kind:skill for skill,name in ((128,'绝情鞭'),(131,'金箍儿')) for kind in DATA['artifact_items'][name]}
REQUESTS={310,311,312,313,314,315,322,323,324}
ACTIVE_PAGE = 34
ACTIVE_GRIDS = range(4, 7)
STORAGE_PAGE = 1700
STORAGE_GRIDS = range(1, 25)
LAMP_ITEM = 47800
BOX_DATA = json.loads(Path(__file__).with_name('native946_role_artifacts_data.json').read_text('utf8'))
BOX_RULES = {int(kind): row for kind, row in BOX_DATA['boxes'].items()}
MODERN_ARTIFACTS = {int(kind): row for kind, row in BOX_DATA['artifacts'].items()}
REFINE_DATA = json.loads(Path(__file__).with_name('native946_role_artifacts_refine_data.json').read_text('utf8'))
REFINE = {int(key): row for key, row in REFINE_DATA['traits'].items()}
REFINE_MAX_LEVEL = int(REFINE_DATA['max_level'])
WRATH_TRAIT, DURATION_TRAIT, CONTROL_TRAIT, HEAL_TRAIT = 12, 8, 38, 23
LEGACY_ARTIFACTS = {int(kind):row for kind,row in BOX_DATA['legacy_artifacts'].items()}
ALL_ARTIFACTS = {**LEGACY_ARTIFACTS,**MODERN_ARTIFACTS}
REWARD_WEIGHTS = tuple((kind, row['weight']) for kind, row in MODERN_ARTIFACTS.items())
TOTAL_WEIGHT = sum(weight for _, weight in REWARD_WEIGHTS)


def item_progress(saved, item_id):
    # Existing inventory rows predate per-item artifact progress.
    return saved.get('item_progress', {}).get(str(item_id), {})


def lamp_item_progress(db, cid):
    item = db.execute('SELECT id FROM inventory WHERE character_id=? AND type=? AND page=? '
                      'AND slot BETWEEN 4 AND 6 AND amount=1 ORDER BY slot LIMIT 1',
                      (cid, LAMP_ITEM, ACTIVE_PAGE)).fetchone()
    if item is None:
        return 0, {}
    return item['id'], item_progress(state(db, cid, 'artifacts'), item['id'])


def lamp_grade(db, cid):
    item_id, progress = lamp_item_progress(db, cid)
    return max(1, int(progress.get('grade', 1))) if item_id else 0


def lamp_refinements(db, cid):
    return sorted({int(trait) for trait in lamp_item_progress(db, cid)[1].get('refinements', [])
                   if int(trait) in REFINE})


def battle_refinements(actor, skill):
    """已装备主动法宝的已记录精炼条目；旧法宝无法精炼，只有 946 新法宝会带此处数据。"""
    saved = actor.get('role_artifact_refine', {})
    traits = saved.get(skill, saved.get(str(skill), ()))
    return {int(trait) for trait in traits if int(trait) in REFINE}


def refine_wrath_cost(base, traits):
    return max(0, base - REFINE[WRATH_TRAIT]['effect']['value']) if WRATH_TRAIT in set(traits) else base


def refine_duration_bonus(traits):
    return REFINE[DURATION_TRAIT]['effect']['value'] if DURATION_TRAIT in set(traits) else 0


def refine_heal(level, traits):
    # 946 原生帮助只说明“部分精炼随法宝等级增强”，满级 8700 来自 2024-05-22 公告；
    # 等级曲线没有可复查公式，除满级外不结算，避免自编数值。
    row = REFINE[HEAL_TRAIT]
    return row['max_level_value'] if HEAL_TRAIT in set(traits) and level >= REFINE_MAX_LEVEL else 0


def refine_cast_while_controlled(traits):
    return CONTROL_TRAIT in set(traits)


def refine_text(progress):
    lines = []
    for trait in progress.get('refinements', []):
        row = REFINE.get(int(trait))
        if row is None:
            continue
        text = row['desc']
        if row['status'] == 'max_level':
            text += f'（满级{row["max_level_value"]:g}{row["unit"]}，等级公式待核实）'
        elif row['status'] == 'unsupported':
            text += '（对应法宝主动技能未接入）'
        elif row['status'] == 'unverified':
            text += '（触发数值待核实，暂未接入）'
        lines.append(f'{row["name"]}:{text}')
    return '#r'.join(lines)


def active_effect_prompt(game):
    from native946_codec import packet
    with game.progression.transaction(write=False) as db:
        from native946_artifact_combat import known,ARTIFACTS,description as effect_text
        grades,_ = known(db,game.progression.cid)
    text='#r'.join(r['name']+'：'+(description(sid,{'role_artifacts':grades}) if sid==LIULI_LAMP else effect_text(sid,grades[r['name']]))
                   for sid,r in ARTIFACTS.items() if r['name'] in grades)
    return packet(304, ['string'], [text])


def free_storage_grid(db, cid):
    occupied = {r[0] for r in db.execute('SELECT slot FROM inventory WHERE character_id=? AND page=?', (cid, STORAGE_PAGE))}
    grid = next((candidate for candidate in STORAGE_GRIDS if candidate not in occupied), 0)
    require(grid != 0, '法宝物品栏已满，请先整理。')
    return grid


def move_artifact(db, cid, item, page, slot, bags, withdrawal_bags):
    require(item['type'] in ALL_ARTIFACTS and item['amount'] == 1, '此栏位需要单件已接入的法宝。')
    source, source_slot = item['page'], item['slot']
    require(source in (ACTIVE_PAGE, STORAGE_PAGE, *withdrawal_bags), '法宝不在可用物品栏。')
    from native946_inventory_locks import require_unlocked
    require_unlocked(db, cid, item['id'])

    grids = range(1,7) if page == ACTIVE_PAGE else STORAGE_GRIDS
    require(page in (ACTIVE_PAGE, STORAGE_PAGE, *bags), '目标法宝栏位无效。')
    if slot == -1 and page == STORAGE_PAGE:
        slot = free_storage_grid(db, cid)
    require(slot in grids, '目标法宝栏位无效。')
    if (source, source_slot) == (page, slot):
        return
    target = db.execute('SELECT id,type,amount FROM inventory WHERE character_id=? AND page=? AND slot=?',
                        (cid, page, slot)).fetchone()
    if target:
        require(target['type'] in ALL_ARTIFACTS and target['amount'] == 1 and source in (ACTIVE_PAGE, STORAGE_PAGE, *bags),
                '目标位置已有其他道具。')
        require_unlocked(db, cid, target['id'])
    moves=[(item['id'],item['type'],page,slot)]
    if target:moves.append((target['id'],target['type'],source,source_slot))
    for iid,kind,dest,grid in moves:
        if kind in LEGACY_ARTIFACTS:
            require(dest!=ACTIVE_PAGE or grid<=3,'旧法宝使用天、地、人位置。')
            if dest in (ACTIVE_PAGE,STORAGE_PAGE):
                require(iid not in state(db,cid,'artifacts').get('slots',()),'请先从旧炼妖炉卸下此法宝。')
    occupied={r['slot']:r['type'] for r in db.execute('SELECT id,slot,type FROM inventory WHERE character_id=? AND page=?',(cid,ACTIVE_PAGE))
              if all(r['id']!=movement[0] for movement in moves)}
    occupied.update({grid:kind for _,kind,dest,grid in moves if dest==ACTIVE_PAGE})
    for group in (range(1,4),ACTIVE_GRIDS):
        kinds=[occupied[g] for g in group if g in occupied]
        require(len(set(kinds))==len(kinds),'同一法宝不能重复装备。')
    if target:
        db.execute('UPDATE inventory SET page=-1,slot=-1 WHERE id=?', (item['id'],))
        db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?', (source, source_slot, target['id']))
    db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?', (page, slot, item['id']))


def box_description(kind):
    rule = BOX_RULES[kind]
    pool = '、'.join(row['name'] for row in MODERN_ARTIFACTS.values())
    if len(set(weight for _, weight in REWARD_WEIGHTS)) == 1:
        odds = f'每件 {1 / len(REWARD_WEIGHTS):.4%}（1/{len(REWARD_WEIGHTS)}）'
    else:
        odds = '、'.join(f'{MODERN_ARTIFACTS[item]["name"]} {weight / TOTAL_WEIGHT:.4%}'
                        for item, weight in REWARD_WEIGHTS)
    return (f'#r#Y【本机开盒规则】#n 每次独立抽取一件{rule["generation"]}代法宝，'
            f'附带{rule["refine_count"]}条互不重复的精炼属性，无保底。'
            f'#r奖池：{pool}。#r单次概率：{odds}。')


def open_box(game, iid):
    from native946_inventory_features import owned, consume
    from native946_mall_event_boxes import pick

    require(game.battle is None, '请先完成当前战斗。')
    progression = game.progression
    cid = progression.cid
    with progression.transaction() as db:
        item = owned(db, cid, iid)
        rule = BOX_RULES.get(item['type'])
        require(rule is not None, '请选择可开启的灵宝。')
        expiry = db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?', (iid,)).fetchone()
        require(not expiry or not (0 < expiry[0] <= time()), '该灵宝已过期。')
        slot = free_storage_grid(db, cid)
        kind = pick(REWARD_WEIGHTS)
        artifact = MODERN_ARTIFACTS[kind]
        traits = SystemRandom().sample(artifact['refine'], rule['refine_count'])
        consume(db, cid, iid)
        reward_id = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                               (cid, kind, STORAGE_PAGE, slot)).lastrowid
        saved = state(db, cid, 'artifacts')
        owned_ids = {str(r[0]) for r in db.execute('SELECT id FROM inventory WHERE character_id=?', (cid,))}
        progress = {key: value for key, value in saved.get('item_progress', {}).items() if key in owned_ids}
        progress[str(reward_id)] = dict(grade=1, generation=rule['generation'], refinements=traits)
        saved['item_progress'] = progress
        save(db, cid, 'artifacts', saved)

    result = notice(f'开出{rule["generation"]}代法宝「{artifact["name"]}」，已放入法宝物品栏。')
    return game.defer_packets(lambda: (*progression.item_packets(item_ids={iid, reward_id}), result))

def available(db,cid):
    from native946_mall_bags import pages
    usable=pages(db,cid)
    return {r['id']:dict(r,skill=TYPES[r['type']]) for r in db.execute('SELECT * FROM inventory WHERE character_id=?',(cid,)) if r['type'] in TYPES and r['page'] in usable}

def current(db,cid):
    s=state(db,cid,'artifacts',dict(slots=[0,0,0],essence=0));owned=available(db,cid)
    s['slots']=[iid if iid in owned else 0 for iid in s['slots']]
    return s,owned

def active(db,cid):
    s,owned=current(db,cid)
    return {owned[i]['skill'] for i in s['slots'] if i}

def panel(db,cid):
    s,owned=current(db,cid);positions=[owned[i]['skill'] if i else 0 for i in s['slots']]
    return wire(303,*positions,3,sorted({v['skill'] for v in owned.values()}),'本机已接入绝情鞭、金箍儿；选择天、地、人位置后生效。#r本服五种材料每六分钟修炼一次，每件炉中法宝得670道行，每1000升一级，上限十级。每升一级，主动绝情鞭的耗蓝效果和主动金箍儿的基础命中提高2%。超级材料可用五次。道行归人物，离线也按炉内存料结算。')

def detail_packet(db, cid, iid, kind, progress):
    from native946_artifact_plans import base_text,generation_of
    shape=db.execute('SELECT role_id FROM characters WHERE id=?',(cid,)).fetchone()[0]
    from native946_artifact_workbench import effects, level_data, total_exp
    details=level_data(total_exp(progress))
    traits=progress.get('jl_trait','')
    if 'refinements' in progress:
        traits=refine_text(progress)
    generation=generation_of(kind,progress)
    details.update(level=generation,last=progress.get('last',0),last_max=progress.get('last_max',0),
                   jl_trait=traits,base_trait=base_text(kind,generation,shape,progress.get('extra_bases',())),desc=effects(kind,details['grade']))
    return wire(3007,iid,details)


def receive(game,db,mid,a):
    cid=game.progression.cid;s,owned=current(db,cid)
    if mid in (4395,4396,4397):
        from native946_artifact_plans import receive as equipment_plan
        return equipment_plan(game,db,mid,a)
    from native946_artifact_workbench import REQUESTS as MODERN, receive as work
    if mid in MODERN:
        return work(game, db, mid, a, s)
    from native946_artifact_training import REQUESTS as TRAINING, furnace, settle
    if mid in TRAINING:
        from native946_artifact_training import receive as train
        return train(game, db, mid, a, s['slots'], owned)
    training = furnace(db, cid)
    if settle(training, owned, int(time())):
        save(db, cid, 'artifact_furnace', training)
    game._artifact_due = training['next_at']
    if mid==314:return [panel(db,cid)]
    if mid==313:
        iid = a[0]
        from native946_mall_bags import pages
        item = db.execute('SELECT type,page FROM inventory WHERE character_id=? AND id=?', (cid, iid)).fetchone()
        if item and (item['type'] in ALL_ARTIFACTS and item['page'] in (ACTIVE_PAGE,STORAGE_PAGE) or
                     item['type'] in MODERN_ARTIFACTS and item['page'] in pages(db,cid)):
            progress=item_progress(s, iid)
            from native946_artifact_workbench import total_exp
            # The stock upgrade tab starts with one elixir selected.
            game._artifact_upgrade_quote=(iid,item['type'],total_exp(progress),1)
            return [detail_packet(db,cid,iid,item["type"],progress)]
        skill=number(a[0],128,131,'法宝');require(any(v['skill']==skill for v in owned.values()),'尚未拥有该法宝。')
        xp = training['experience'].get(str(skill), 0)
        return [wire(302,dict(fabao_id=skill,grade=1+xp//1000,last=s['essence'],last_max=1000,exp=str(xp%1000),exp_next='0' if xp>=9000 else '1000',desc=DATA['native_skills'][str(skill)]['des']+'#r本机规则：主动施放消耗200怨气、10灵气；子女触发不扣怨气，每次消耗10灵气。'))]
    if mid==310:
        hp=db.execute('SELECT hp FROM progression WHERE character_id=?',(cid,)).fetchone()[0]
        require(hp>100,'补充灵气需100气血，且不可因此倒下。');require(s['essence']<1000,'法宝灵气已满。')
        db.execute('UPDATE progression SET hp=hp-100 WHERE character_id=?',(cid,));s['essence']=min(1000,s['essence']+100);save(db,cid,'artifacts',s)
        return [notice('已消耗100气血，补充100法宝灵气。'),panel(db,cid)]
    ids=a[0];require(len(ids)==3,'请选择天、地、人三个法宝位置。');require(len([k for k in ids if k])==len(set(k for k in ids if k)),'同一法宝不能重复装备。')
    by_skill={v['skill']:iid for iid,v in owned.items()};require(all(not k or k in by_skill for k in ids),'法宝不属于当前人物或不在可用背包。')
    from native946_inventory_locks import require_unlocked
    for key in ids:
        if key:require_unlocked(db,cid,by_skill[key])
    wanted=[by_skill[k] if k else 0 for k in ids]
    require(not training['next_at'] or s['slots']==wanted, '请先停止修炼，再更换炉内法宝。')
    s['slots']=[by_skill[k] if k else 0 for k in ids];save(db,cid,'artifacts',s)
    return [panel(db,cid),notice('法宝位置已保存。')]

def use(game,iid):
    with game.progression.transaction(write=False) as db:
        owned=available(db,game.progression.cid);require(iid in owned,'法宝不在可用背包。');reply=panel(db,game.progression.cid)
    return reply

def spend(db,cid,skill):
    s,owned=current(db,cid)
    require(skill in {owned[i]['skill'] for i in s['slots'] if i},'请先在天、地、人位置装备对应法宝。')
    require(s['essence']>=10,'法宝灵气不足，请在法宝面板补充。');s['essence']-=10;save(db,cid,'artifacts',s)
