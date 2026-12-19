"""Native modern artifact upgrade and dismantling. Experience uses twelve periods per day."""
from bisect import bisect_right
from secrets import SystemRandom
from native946_role_systems import notice, require, save, take, wire

REQUESTS = {2986,2987,2988,2989,3008,3009,3010,3013,3116}
RNG = SystemRandom()
REFINE_COST = 1000
FUSION_STONE = 46873
ELIXIR = 46669
CRYSTAL = 46808
ELIXIR_EXP = 610 * 4248
MAX_GRADE = 150
# The 946 item specifies 610 years and level 56 starting from zero.
# Intermediate thresholds and the level cap use this realm's progression.
THRESHOLDS = tuple(g**3 * ELIXIR_EXP // 56**3 for g in range(MAX_GRADE+1))


def total_exp(progress):
    grade = max(0,min(MAX_GRADE,int(progress.get('grade',1))))
    return min(THRESHOLDS[-1], THRESHOLDS[grade] + max(0,int(progress.get('exp',0))))


def level_data(total):
    grade = min(MAX_GRADE,bisect_right(THRESHOLDS,total)-1)
    at = THRESHOLDS[grade]
    return dict(grade=grade,exp=total-at,exp_next=(THRESHOLDS[grade+1]-at if grade<MAX_GRADE else 0))


def effects(kind, grade):
    from native946_role_artifacts import LAMP_ITEM, LEGACY_ARTIFACTS
    if kind in LEGACY_ARTIFACTS:
        return LEGACY_ARTIFACTS[kind]['desc']+'#r本服：此实例可在法宝物品栏融合，天地人位置提供阴阳和实例的基本属性。'
    from native946_role_battle import LIULI_LAMP, description
    if kind == LAMP_ITEM:
        return description(LIULI_LAMP, {'role_artifacts': {'琉璃灯':grade}})
    from native946_artifact_combat import ITEM_SKILLS,description as effect_text
    return effect_text(ITEM_SKILLS[kind],grade)


def inputs(db, cid, iid, *, storage_only=False, fusion=False):
    from native946_role_artifacts import ACTIVE_PAGE, STORAGE_PAGE, ALL_ARTIFACTS, MODERN_ARTIFACTS
    from native946_inventory_locks import require_unlocked
    row=db.execute('SELECT type,page,amount FROM inventory WHERE character_id=? AND id=?',(cid,iid)).fetchone()
    require(row and row['type'] in (ALL_ARTIFACTS if fusion else MODERN_ARTIFACTS) and row['amount']==1, '请选择本人的一件人物法宝。')
    require(row['page'] in ((STORAGE_PAGE,) if storage_only else (STORAGE_PAGE,ACTIVE_PAGE)), '请先将法宝放入法宝物品栏。')
    require_unlocked(db,cid,iid)
    return row['type']


def trait_text(traits):
    from native946_role_artifacts import BOX_DATA
    return '#r'.join(BOX_DATA['refinements'][str(k)]+':'+BOX_DATA['trait_descriptions'][str(k)] for k in traits)


def refine(db, cid, kind, iid, mid, args, saved):
    from native946_role_artifacts import MODERN_ARTIFACTS, detail_packet
    from native946_role_systems import pay
    progress=saved.setdefault('item_progress',{}).setdefault(str(iid),{})
    old=progress.get('refinements',[])
    if mid==2989 and 'pending_refinements' not in progress:
        other=[key for key in MODERN_ARTIFACTS[kind]['refine'] if key not in old]
        require(other,'可选精炼属性已经全部拥有。')
        take(db,cid,CRYSTAL,1)
        pay(db,cid,cash=REFINE_COST)
        traits=list(old)
        new=RNG.choice(other)
        if traits:traits[RNG.randrange(len(traits))]=new
        else:traits.append(new)
        progress['pending_refinements']=traits
        save(db,cid,'artifacts',saved)
    if mid==2986:
        require(args[1] in (1,2),'请选择保留或替换精炼结果。')
        require('pending_refinements' in progress,'当前没有待选精炼结果。')
        new=progress.pop('pending_refinements')
        if args[1]==2:progress['refinements']=new
        save(db,cid,'artifacts',saved)
        old=progress.get('refinements',[])
    panel=wire(2985,iid,trait_text(old),trait_text(progress.get('pending_refinements',[])),1,REFINE_COST)
    return [panel,detail_packet(db,cid,iid,kind,progress)] if mid==2986 else [panel]


def fuse(game, db, mid, args, saved):
    from native946_role_artifacts import ALL_ARTIFACTS, LEGACY_ARTIFACTS, MODERN_ARTIFACTS, BOX_DATA, STORAGE_PAGE, detail_packet
    from native946_artifact_plans import generation_of,native_base,extra_candidates
    from native946_role_systems import count
    cid=game.progression.cid
    main,second=args[:2]
    require(main!=second,'请放入两件不同的法宝。')
    kind=inputs(db,cid,main,storage_only=True,fusion=True)
    second_kind=inputs(db,cid,second,storage_only=True,fusion=True)
    entries=saved.setdefault('item_progress',{})
    first=entries.get(str(main),{})
    other=entries.get(str(second),{})
    require(not any('pending_refinements' in x for x in (first,other)),'请先选择待定的精炼结果。')
    a,b=generation_of(kind,first),generation_of(second_kind,other)
    require(1<=a<=9 and 1<=b<=9 and (a,b)!=(9,9),'相同九代法宝已达融合上限。')
    text=('本服同代必升一代，异代等概率保留较高代或降一代。两件一代同种保持种类，异种从图鉴首批十三种新法宝均匀抽取。其他配对保留主位种类，保留主位道行。本服可能追加基本属性，最多三条；'
          '本服普通融合随机得到零至可选上限条精炼。使用一枚灵蕴魔晶，至少保留双方法宝中较多的条数，受新代数上限限制。')
    if mid==3116:
        return [wire(3115,FUSION_STONE,1,count(db,cid,FUSION_STONE),text)]
    require(args[2] in (0,1),'魔晶选项无效。')
    if args[2]:take(db,cid,FUSION_STONE,1)
    generation=a+1 if a==b else max(a,b)-RNG.randrange(2)
    rules=BOX_DATA['fusion_rules']
    if a==b==1 and kind!=second_kind:
        kind=RNG.choice(rules['legacy_pair_pool'])
    shape=db.execute('SELECT role_id FROM characters WHERE id=?',(cid,)).fetchone()[0]
    candidates=extra_candidates(kind,generation,shape)
    maximum=min(len(candidates),rules['base_cap']-int(bool(native_base(kind,generation,shape))))
    extra=RNG.sample(sorted(candidates),RNG.randint(0,maximum))
    pool=MODERN_ARTIFACTS[kind]['refine'] if kind not in LEGACY_ARTIFACTS else []
    limit=min(len(pool),generation-1)
    minimum=min(limit,max(len(x.get('refinements',[])) for x in (first,other))) if args[2] else 0
    traits=RNG.sample(pool,RNG.randint(minimum,limit))
    slot=db.execute('SELECT slot FROM inventory WHERE id=?',(main,)).fetchone()[0]
    terms=[row[0] for row in db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id IN (?,?)',(main,second))]
    expiry=min((v for v in terms if v>0),default=(-1 if any(v<0 for v in terms) else 0))
    db.execute('DELETE FROM inventory WHERE character_id=? AND id IN (?,?)',(cid,main,second))
    iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',(cid,kind,STORAGE_PAGE,slot)).lastrowid
    if expiry:db.execute('INSERT INTO cosmetic_expiry(item_id,expires) VALUES(?,?)',(iid,expiry))
    entries.pop(str(main),None)
    entries.pop(str(second),None)
    new=dict(first,generation=generation,refinements=traits,extra_bases=extra)
    entries[str(iid)]=new
    save(db,cid,'artifacts',saved)
    return [detail_packet(db,cid,iid,kind,new),notice(f'融合完成，获得{generation}代{ALL_ARTIFACTS[kind]["name"]}。')]


def receive(game, db, mid, args, saved):
    from native946_role_artifacts import detail_packet
    from native946_progression import lua_data
    cid=game.progression.cid
    if mid in (2987,3116):
        return fuse(game,db,mid,args,saved)
    iid=args[0]
    kind=inputs(db,cid,iid,storage_only=mid in (2988,3010))
    progress=saved.get('item_progress',{}).get(str(iid),{})
    if mid in (2986,2989,3013):
        return refine(db,cid,kind,iid,mid,args,saved)
    total=total_exp(progress)
    if mid in (3008,3009):
        amount=args[1]
        require(0<=amount<=9999,'请输入有效的玉脂琼浆数量。')
        maximum=(THRESHOLDS[-1]-total+ELIXIR_EXP-1)//ELIXIR_EXP
        new_total=min(THRESHOLDS[-1],total+ELIXIR_EXP*amount)
        current=level_data(total)
        new=level_data(new_total)
        quote=(iid,kind,total,amount)
        if mid==3009:
            game._artifact_upgrade_quote=quote
            text=f'每份610年，本次从{current["grade"]}级升至{new["grade"]}级。上限{MAX_GRADE}级。'
            if amount>maximum:text=f'当前最多可用{maximum}份。'
            return [wire(3005,iid,text,effects(kind,current['grade']),effects(kind,new['grade']))]
        require(amount>0 and amount<=maximum,'数量超过当前等级所需，材料未扣除。')
        require(getattr(game,'_artifact_upgrade_quote',None)==quote,'请在升级窗口重新确认数量。')
        take(db,cid,ELIXIR,amount)
        progress=saved.setdefault('item_progress',{}).setdefault(str(iid),{})
        progress.update(new)
        save(db,cid,'artifacts',saved)
        return [detail_packet(db,cid,iid,kind,progress),notice(f'消耗{amount}份玉脂琼浆，法宝达到{new["grade"]}级。')]

    # A dismantle never returns more elixir than the artifact plus half its accumulated training.
    rewards={ELIXIR:1+total//(2*ELIXIR_EXP)}
    if n:=len(progress.get('refinements',[])):
        rewards[CRYSTAL]=n
    if mid==3010:
        return [wire(3006,iid,lua_data(rewards))]
    require('pending_refinements' not in progress,'请先选择待定的精炼结果。')
    bound = bool(db.execute('SELECT 1 FROM cosmetic_expiry WHERE item_id=? AND expires<>0',(iid,)).fetchone())
    db.execute('DELETE FROM inventory WHERE id=? AND character_id=?',(iid,cid))
    saved.get('item_progress',{}).pop(str(iid),None)
    from native946_inventory_features import give
    for item,amount in rewards.items():give(db,game.progression,item,amount,bound=bound)
    save(db,cid,'artifacts',saved)
    return [notice('法宝已分解，预览中的材料已放入背包。')]
