"""946 modern artifact casts and round events; unexported coefficients use realm rules."""
import json
from pathlib import Path

BOOK=json.loads(Path(__file__).with_name('native946_role_artifacts_data.json').read_text('utf8'))
ARTIFACTS={v['battle']['skill']:v for v in BOOK['artifacts'].values()}
ITEM_SKILLS={int(k):v['battle']['skill'] for k,v in BOOK['artifacts'].items()}
PASSIVES={sid for sid,v in ARTIFACTS.items() if not v['battle']['active']}
SELF={143,147,4709}
FRIENDLY=SELF|{4710}


def rank(actor,sid):
    return max(0,int(actor.get('role_artifacts',{}).get(ARTIFACTS[sid]['name'],0)))


def values(sid,grade):
    hit=min(90,50+grade//4)
    weaken=min(30,10+grade//10)
    chance=min(50,15+grade//5)
    power=100+grade*12
    return {139:(1,2,hit),140:(4,hit,weaken,2),141:(1,hit,weaken,4),142:(4,hit,weaken,2),
            143:(6,power,4,2),144:(7,hit,2),145:(7,power),146:(1,min(35,15+grade//8),2,5),
            147:(100+grade//2,2),148:(chance,1,power),149:(chance,1,power),
            150:(chance,grade+40),151:(chance,1,grade+40),4710:(hit,)}[sid]


def description(sid,grade):
    return '本服：'+(ARTIFACTS[sid]['battle']['template'] % values(sid,grade))


def profiles():
    return {str(sid):dict(name=r['name'],family='artifact_friend' if sid in FRIENDLY else 'artifact_foe',
                race=0,group=False,tier=1,source='artifact',anger=0,cast_id=sid,icon=r['battle']['icon'],
                level=1,mana=0,desc=r['battle']['description'],wrath=200)
            for sid,r in ARTIFACTS.items() if sid not in PASSIVES and sid!=4709}


def known(db,cid):
    rows=db.execute('SELECT id,type FROM inventory WHERE character_id=? AND page=34 AND slot BETWEEN 4 AND 6 ORDER BY slot',(cid,)).fetchall()
    if not rows:return {},{}
    from native946_role_systems import state
    progress=state(db,cid,'artifacts').get('item_progress',{})
    grades={}
    traits={}
    for row in rows:
        sid=ITEM_SKILLS.get(row['type'])
        if sid:
            stats=progress.get(str(row['id']),{})
            grades[ARTIFACTS[sid]['name']]=max(1,int(stats.get('grade',1)))
            traits[str(sid)]=stats.get('refinements',[])
    return grades,traits


def aptitude(actor,sid,key):
    return key in actor.get('role_artifact_traits',{}).get(str(sid),[])


RULES = BOOK['refinement_rules']


def ignores_human_control(actor, skill):
    return skill in (4709, 4710) and bool(rank(actor, skill)) and aptitude(actor, skill, 38)


def cost(actor, sid, base=0):
    if sid in ARTIFACTS:
        if sid==4709 or sid in PASSIVES:return 0
        base=100 if aptitude(actor,sid,12) else 200
    return base + actor.get('artifact_wrath_surcharge',0) if base else 0


def success_bonus(actor,sid):
    stat=sum(max(0,actor.get(key,0)) for trait,key in ((1,'mag'),(2,'strength')) if aptitude(actor,sid,trait))
    return min(RULES['stat_chance_cap'],stat//RULES['stat_per_chance_point'])


def healing(actor,sid,amount):
    from native946_book_combat import value
    if aptitude(actor,sid,4):
        amount+=amount*max(0,value(actor,'XQAddCureHpP'))//1000
    return amount


def shield_hp(runtime,target,key,amount,rounds):
    target.setdefault('role_absorb_hp',{})[key]=max(1,amount)
    target.setdefault('role_absorb_hp_until',{})[key]=runtime.round+rounds-1


def prohibit_revive(runtime,target):
    until=runtime.round+1
    if target.get('no_revive_until',0)<until:
        target['artifact_previous_no_revive']=target.get('no_revive_until',0)
        target['artifact_no_revive']=target['no_revive_until']=until


def affected(target):
    return (target.get('artifact_puppet') or target.get('artifact_idle') or target.get('artifact_no_revive')
            or any(key in target.get('controls',{}) for key in ('jin_gu','entangle'))
            or any(info.get('artifact') for info in target.get('role_control_info',{}).values())
            or any(row['source'] in (128,139,140,141,142) or str(row['source']).startswith('artifact_debuff_')
                   for row in target.get('role_buffs',[])))


def trait_effects(runtime,actor,sid,primary,*,cast_event=True,trigger=True):
    from native946_role_battle import nums
    traits=actor.get('role_artifact_traits',{}).get(str(sid),())
    if not traits or actor['hp']<=0:return
    rounds=RULES['duration_rounds']
    allies=runtime.allies(actor)
    enemies=runtime.enemies(actor)
    def proc():return runtime.rng.randrange(100)<RULES['chance_percent']
    def weakest(group):return min(group,key=lambda t:(t['hp']/max(1,t['hpmax']),t['id']))
    def buff(target,trait,key,amount,negative=True):
        source=('artifact_debuff_' if negative else 'artifact_buff_')+str(trait)
        runtime.buff(target,key,amount,rounds,source)
    def attack_dispel():
        for target in enemies:
            sources={b['source'] for b in target['role_buffs'] if b['key']=='role_attack_buff' and not b['locked']}
            runtime.remove_buffs(target,lambda b:b['source'] in sources)
    def regenerate(target,trait):
        target.setdefault('artifact_regeneration',{})[trait]=dict(source=actor['id'],skill=sid,until=runtime.round+rounds-1)
    def slow(target,trait):
        base=target['initiative']-sum(b['amount'] for b in target['role_buffs'] if b['key']=='initiative')
        buff(target,trait,'initiative',-max(1,base*RULES['speed_percent']//100))
    for trait in sorted(traits):
        if trigger:
            if trait==3 and proc():
                candidates=[t for t in allies if affected(t)]
                if candidates:clean(runtime,weakest(candidates))
            elif trait in (5,29) and proc():attack_dispel()
            elif trait==6:
                for t in enemies:slow(t,trait)
            elif trait==7:
                for t in enemies:
                    if actor['hp']<=0:break
                    runtime.damage(actor,t,max(1,actor['attack']*RULES['attack_damage_percent']//100),'artifact',active=False,fixed_power=True)
            elif trait==27 and proc():clean(runtime,actor)
            elif trait==28 and proc():
                for t in sorted(runtime.allies(actor,True),key=lambda t:t['id']):
                    if runtime.revive(actor,t,max(1,t['hpmax']*RULES['revive_percent']//100)):
                        runtime.requeue_revived(t)
                        break
            elif trait==30 and proc() and allies:regenerate(weakest(allies),trait)
        if not cast_event or actor['hp']<=0:continue
        if trait==23:runtime.heal(actor,actor,healing(actor,sid,max(1,actor['hpmax']*RULES['self_heal_percent']//100)))
        elif trait==24:shield_hp(runtime,actor,-24,actor['hpmax']*RULES['shield_percent']//100,rounds)
        elif trait in (33,35):
            buff(primary,trait,'artifact_incoming_percent',RULES['damage_percent']*(1 if trait==35 else -1),trait==35)
        elif trait==34:regenerate(primary,trait)
        elif trait==36:buff(primary,trait,'role_control_resist',-RULES['human_resist_points'])
        elif trait==37:prohibit_revive(runtime,primary)
        elif primary['camp']!=actor['camp'] and primary['hp']>0 and trait in (15,16,17,18,19,20,21,22,25) and proc():
            if trait==15:slow(primary,trait)
            elif trait==16:buff(primary,trait,'role_heal_reduce',RULES['heal_penalty_per_mille'])
            elif trait==17:buff(primary,trait,'artifact_wrath_surcharge',RULES['wrath_surcharge'])
            elif trait==18:buff(primary,trait,'artifact_wuli_percent',RULES['damage_percent'])
            elif trait==19:runtime.damage(actor,primary,max(1,actor['attack']*RULES['attack_damage_percent']//100),'artifact',active=False,fixed_power=True)
            elif trait==20:buff(primary,trait,'role_control_resist',-RULES['human_resist_points'])
            elif trait==21:buff(primary,trait,'AttValue',-RULES['hit_points'])
            elif trait==22 and primary['controls'].get('soul_seal',0)<runtime.round+rounds-1:
                primary['controls']['soul_seal']=runtime.round+rounds-1
                primary.setdefault('role_control_info',{})['soul_seal']={'artifact':sid}
                runtime.out.append(nums(2130,primary['id'],198,0))
            elif trait==25:
                primary['role_wrath']=max(0,primary['role_wrath']-RULES['wrath_loss'])
                runtime.bars(primary)


def roll(runtime,actor,target,chance):
    resist=max(0,target.get('cultivation',{}).get('FBResist',0)) if target['camp']!=actor['camp'] else 0
    return runtime.rng.randrange(1000)<max(0,min(1000,10*chance-resist))


def clean(runtime,target):
    target.pop('artifact_puppet',None)
    target.pop('artifact_idle',None)
    runtime.remove_buffs(target,lambda entry:entry['source'] in (128,139,140,141,142) or str(entry['source']).startswith('artifact_debuff_'))
    runtime.cleanse(target,target,('jin_gu','entangle'))
    for key in ('seal','soul_seal'):
        if target.get('role_control_info',{}).get(key,{}).get('artifact'):
            runtime.cleanse(target,target,(key,))
    if target.get('artifact_no_revive')==target.get('no_revive_until') and 'artifact_no_revive' in target:
        target['no_revive_until']=target.get('artifact_previous_no_revive',0)
    target.pop('artifact_no_revive',None)
    target.pop('artifact_previous_no_revive',None)


def cast(runtime,actor,sid,target):
    grade=rank(actor,sid)
    expense=cost(actor,sid)
    if (not grade or actor['role_wrath']<expense or actor['hp']<=0 or
        max(actor.get('role_no_artifact_until',0),actor['controls'].get('seal_artifact',0))>=runtime.round):return
    selected=runtime.fighters.get(target)
    if not selected or selected['hp']<=0 or selected.get('removed'):return
    if (sid in SELF and selected is not actor) or ((sid in FRIENDLY)!=(selected['camp']==actor['camp'])):return
    if sid not in FRIENDLY and (selected.get('invisible') and not actor.get('role_reveal')):return
    peers=runtime.allies(actor) if sid in FRIENDLY else [t for t in runtime.enemies(actor) if not t.get('invisible') or actor.get('role_reveal')]
    runtime.summary.count(actor,'Weapon')
    actor['role_wrath']-=expense
    runtime.bars(actor)
    repeats=1+int(aptitude(actor,sid,10) and runtime.rng.randrange(100)<30)
    for _ in range(repeats):
        if actor['hp']<=0 or selected['hp']<=0:break
        resolve_cast(runtime,actor,sid,grade,selected,peers)


def resolve_cast(runtime,actor,sid,grade,selected,peers):
    from native946_role_battle import nums
    params=values(sid,grade)
    duration=int(aptitude(actor,sid,8))
    extra=int(aptitude(actor,sid,9) and runtime.rng.randrange(100)<50)
    targets=([selected]+[t for t in peers if t is not selected and t['hp']>0])[:(4 if sid in (140,142) else 1)+extra] if sid!=143 else [actor]
    if sid in (144,145):
        pool=[t for t in (runtime.living() if sid==144 else peers) if t is not actor and
              (not t.get('invisible') or t['camp']==actor['camp'] or actor.get('role_reveal'))]
        if not pool:return
        targets=[runtime.rng.choice(pool) for _ in range(7)]
    applied=False
    if sid in (144,145):
        opened=False
        for t in targets:
            if actor['hp']<=0:break
            if t['hp']<=0:continue
            if opened:runtime.end()
            runtime.group(actor,[t],sid)
            opened=True
            if sid==145:
                stat=sum(actor.get(key,0) for trait,key in ((31,'strength'),(32,'mag')) if aptitude(actor,sid,trait))
                runtime.damage(actor,t,params[1]+stat*RULES['sword_stat_percent']//100,'artifact',fixed_power=True)
                applied=True
            elif roll(runtime,actor,t,params[1]+success_bonus(actor,sid)):
                applied=True
                if t['controls'].get('seal',0)<runtime.round+1+duration:
                    runtime.summary.control(actor,t)
                    t['controls']['seal']=runtime.round+1+duration
                    t.setdefault('role_control_info',{})['seal']={'artifact':144}
                runtime.out.append(nums(2130,t['id'],38,0))
            else:runtime.out.append(nums(2144,t['id']))
        if opened:
            trait_effects(runtime,actor,sid,selected,trigger=applied)
            runtime.end()
        return
    runtime.group(actor,targets,sid)
    for t in targets:
        if sid==139:
            applied=True
            t['artifact_puppet']=dict(start=runtime.round+1,until=runtime.round+2,chance=max(0,params[2]-max(0,t.get('cultivation',{}).get('FBResist',0))//10))
        elif sid in (140,141,142):
            if roll(runtime,actor,t,params[1]+success_bonus(actor,sid)):
                applied=True
                key={140:'RoleHealingBonus',141:'RoleLineupSpell',142:'RoleLineupPhysical'}[sid]
                runtime.buff(t,key,-10*params[2],params[3],sid,stack=True)
            else:runtime.out.append(nums(2144,t['id']))
        elif sid==143:
            applied=True
            actor['artifact_wuxiang']=dict(until=runtime.round+3,block=runtime.round+1-int(aptitude(actor,sid,11)),power=params[1],targets=6+extra)
        elif sid==146:
            applied=True
            ratio=params[1]+10*int(aptitude(actor,sid,26))
            runtime.damage(actor,t,max(1,t['hpmax']*ratio//100),'artifact',fixed_power=True)
            prohibit_revive(runtime,t)
            if t['hp']>0:runtime.heal(actor,t,t['hpmax']*params[3]//100)
        elif sid==147:
            applied=True
            loss=actor['hp']//2
            actor['hp']-=loss
            runtime.summary.health(actor,actor,-loss)
            if loss:runtime.out.append(nums(2164,actor['id'],-loss,1,0))
            actor.setdefault('role_absorb_hp',{})[sid]=loss*params[0]//100
            actor.setdefault('role_absorb_hp_until',{})[sid]=runtime.round+params[1]+duration-1
            runtime.bars(actor)
        elif sid==4710:
            if roll(runtime,actor,t,params[0]+success_bonus(actor,sid)):
                clean(runtime,t)
                applied=True
            else:runtime.out.append(nums(2144,t['id']))
    trait_effects(runtime,actor,sid,selected,trigger=applied)
    runtime.end()


def begin(runtime,actor):
    puppet=actor.get('artifact_puppet')
    if puppet:
        if puppet['until']<runtime.round:actor.pop('artifact_puppet')
        elif puppet['start']<=runtime.round and runtime.rng.randrange(100)<puppet['chance']:
            actor['artifact_idle']=runtime.round
    for sid in sorted(PASSIVES):
        grade=rank(actor,sid)
        if not grade:continue
        chance,*p=values(sid,grade)
        if runtime.rng.randrange(100)>=chance+success_bonus(actor,sid):continue
        if sid==148:
            injured=[t for t in runtime.allies(actor) if t['hp']<t.get('hp_limit',t['hpmax'])]
            if not injured:continue
            target=min(injured,key=lambda t:(t['hp'],t['id']))
        elif sid==150:target=actor
        else:
            enemies=[t for t in runtime.enemies(actor) if not t.get('invisible') or actor.get('role_reveal')]
            if not enemies:continue
            target=runtime.rng.choice(enemies)
        runtime.group(actor,[target],sid)
        if sid==148:runtime.heal(actor,target,healing(actor,sid,p[-1]))
        elif sid==149:runtime.damage(actor,target,p[-1],'artifact',active=False,fixed_power=True)
        elif sid==150:runtime.restore_wrath(actor,p[-1]);runtime.bars(actor)
        else:
            target['role_wrath']=max(0,target['role_wrath']-p[-1])
            runtime.bars(target)
        trait_effects(runtime,actor,sid,target)
        runtime.end()
        if actor['hp']<=0:break


def end_round(runtime,actor):
    for trait,status in list(actor.get('artifact_regeneration',{}).items()):
        if actor['hp']<=0 or status['until']<runtime.round:
            del actor['artifact_regeneration'][trait]
            continue
        source=runtime.fighters.get(status['source'],actor)
        runtime.group(source,[actor],status['skill'])
        runtime.heal(source,actor,healing(source,status['skill'],max(1,actor['hpmax']*RULES['regeneration_percent']//100)))
        runtime.end()
    ongoing=actor.get('artifact_wuxiang')
    if not ongoing:return
    if actor['hp']<=0 or ongoing['until']<runtime.round:
        actor.pop('artifact_wuxiang',None)
        return
    allies=sorted(runtime.allies(actor),key=lambda t:(t['hp']/max(1,t['hpmax']),t['id']))[:ongoing.get('targets',6)]
    if allies:
        runtime.group(actor,allies,143)
        for t in allies:runtime.heal(actor,t,healing(actor,143,ongoing['power']))
        trait_effects(runtime,actor,143,actor,cast_event=False)
        runtime.end()
