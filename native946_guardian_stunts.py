"""Native 946 staged guardian active skills with explicit local balance."""
import json
from native946_mount_synergy import bonus as mount_bonus
from pathlib import Path


DATA = json.loads(Path(__file__).with_name('native946_guardian_stunts_data.json').read_text('utf-8'))
DEFAULTS = DATA['local_defaults']
RULES = {int(key): value for key, value in DATA['skills'].items()}
HUMAN = ('ReSeal', 'ReDisorder', 'ReFaint')
ELEMENT = ('ReFire', 'ReWater', 'ReThunder', 'ReWind')
# The original 946 INFO_WAR_LAST_STATUS entries for these combat states.
STATUS = {'jin_gu': 53, 'entangle': 52, 'no_heal': 43, 'no_mana': 44, 'seal_card': 250, 'seal_child': 251,
          'seal_artifact': 252, 'medicine_reversal': 5802, 'split_guardians': 220}

# 分身术(4150)变身造型：小宝/崩将军/马元帅/焰冥猿/美猴王 用守护物种模型，
# 圣冥猿用骑宠造型 4546。每次施放随机选一种，随 1598 c_fighter_sync_int
# （key=1 即 mSYNC_SHAPE）下发给客户端换模型；2130 状态 220 第四参数固定 0。
SPLIT_SHAPES = (3166, 2059, 2058, 3261, 3292, 4546)


def active_rule(pet, skill):
    rule = RULES.get(skill)
    if rule is None or not any(row['stunt_id'] == skill for row in pet.get('innate_skills', ())):
        return None
    from native946_guardian_magic import InsufficientGuardianMana
    mana = rule.get('mana', DEFAULTS['mana'])
    if minimum := rule.get('all_mana_min_percent'):
        mana = pet['mp']
        if not mana or mana * 100 < pet['mpmax'] * minimum:
            raise InsufficientGuardianMana()
    if pet['mp'] < mana:
        raise InsufficientGuardianMana()
    hp = pet['hpmax'] * rule.get('hp_cost_per_mille', 0) // 1000
    if hp and pet['hp'] <= hp:
        raise ValueError('守护气血不足，无法施放该特技。')
    return dict(rule, mana=mana, hp=hp, element='support', target_side=rule.get('side', 'enemy'))


def cost_text(pet, rule):
    if rule.get('all_mana_min_percent'):
        return '当前所有法力'
    if hp := rule.get('hp_cost_per_mille'):
        return f'气血：{pet["hpmax"] * hp // 1000}'
    return f'法力：{rule.get("mana", DEFAULTS["mana"])}'


ELEMENT_TEXT = {'thunder': '雷法', 'fire': '火法', 'wind': '风法', 'water': '水法', 'poison': '毒法'}
CONTROL_TEXT = {'seal': '封印', 'faint': '昏睡', 'disorder': '混乱', 'entangle': '缠绕', 'jin_gu': '禁锢'}
DISPEL_TEXT = {'all': '移除目标身上全部增益', 'defense': '移除目标的防御与物理吸收增益',
               'attack_speed': '移除目标的攻击与速度增益', 'one_positive': '随机移除目标一个可驱散的正面效果'}
CLEANSE_TEXT = {'all': '解除目标身上的控制、毒伤与蛊术', 'seal': '解除目标身上的封印'}
PILLS_TEXT = {211: '火焰', 212: '霹雳', 213: '水淹', 214: '风卷', 231: '地裂'}


def description(pet, skill):
    from native946_guardian_innate import NATIVE_SKILLS
    from native946_innate_effects import target_growth, target_growth_text

    rule = RULES[skill]
    label = NATIVE_SKILLS[skill]['intro'].rstrip('。')
    side = rule.get('side', 'enemy')
    count = rule['targets'] + (target_growth(pet, skill) if rule['targets'] >= 2 else 0)
    if rule.get('transform') == 'split_guardians':
        # 官方说明：己方 5 个守护集体变身后各自向敌人发起进攻（施法者 + 最多 4 只
        # 其它在场存活守护，共 5 个）。
        scope = '对敌人发起进攻'
    elif side == 'self':
        scope = '对自身施放'
    elif side == 'ally':
        scope = f'最多作用{count}个友方单位'
    elif side == 'any':
        scope = f'可指定敌我任一目标，最多作用{count}个'
    else:
        scope = f'最多作用{count}名敌人'
    parts = [f'{label}。{scope}']
    if scale := rule.get('physical_scale_per_mille'):
        hit = f'按本机普通攻击的{scale / 10:g}%结算物理伤害'
        if hits := rule.get('hits', 1):
            if hits > 1:
                hit += f'，连击{hits}次'
        if rule.get('accuracy'):
            hit += f'，命中提高{rule["accuracy"]}点'
        if flat := rule.get('flat_damage'):
            hit += f'，每段追加{flat}点固定伤害'
        if rule.get('divided'):
            hit += '，施放时临时把力量×3计入攻击，伤害由被命中的敌人平摊'
        parts.append(hit)
    elif rule.get('physical') and not rule.get('random_chain'):
        parts.append('按本机普通攻击结算物理伤害')
    if spell := rule.get('spell'):
        family = '、'.join(ELEMENT_TEXT[element] for element in spell.split('_'))
        magic = f'基础为{family}法术伤害'
        if scale := rule.get('spell_scale_per_mille'):
            magic += f'，法术倍率{scale / 10:g}%'
        if rule.get('damage_scales_with_mana') or rule.get('fireball'):
            magic += '，并按自身最大法力的10%加伤'
        if rule.get('fireball'):
            magic += '，伤害在1至8倍间浮动'
        if rule.get('mana_drain'):
            magic += '，命中后按伤害的10%扣减目标法力'
        if rate := rule.get('crit_per_mille'):
            magic += f'，狂暴率{rate / 10:g}%'
        if rule.get('no_critical'):
            magic += '，该伤害不会狂暴'
        parts.append(magic)
    if rule.get('repeat_fire'):
        parts.append(f'有20%几率追加{rule["repeat_fire"]}段火法')
    if control := rule.get('control'):
        chance = rule.get('control_chance', DEFAULTS['control_chance']) / 10
        parts.append(f'{chance:g}%几率使目标{CONTROL_TEXT.get(control, control)}')
    if rule.get('shock'):
        parts.append('命中后按目标当前气血与法力追加震慑，受抗震慑影响')
    if rule.get('heal'):
        if rule['heal'] == 'flat':
            parts.append('治疗量随守护等级与灵性提高')
        else:
            parts.append(f'治疗量为目标最大气血的{rule.get("recovery_per_mille", DEFAULTS["recovery_per_mille"]) / 10:g}%')
        if rule.get('revive'):
            parts.append('可复活倒地的目标')
    if rule.get('hp_regen'):
        parts.append(f'并给目标附加每回合回复{rule["hp_regen"]}点气血的状态')
    if rule.get('transfer_hp'):
        parts.append('把自身当前气血转给队友，自身等量扣血')
    if rule.get('physical_shield'):
        parts.append(f'有{DEFAULTS["chance"] / 10:g}%几率附加免疫物理伤害的护盾')
    if convert := rule.get('convert_resist'):
        target_family = '人法' if convert.endswith('human') else '仙法'
        if convert.startswith('to'):
            parts.append(f'把目标的人法/仙法抗性统一提升到与防御同档，持续{rule.get("rounds", DEFAULTS["rounds"])}回合')
        else:
            parts.append(f'把目标防御提升到其余{target_family}抗性的最高项，持续{rule.get("rounds", DEFAULTS["rounds"])}回合')
    if heal := rule.get('medicine_per_mille'):
        if heal < 0:
            parts.append(f'使目标受到的治疗降低{abs(heal) / 10:g}%')
        else:
            parts.append(f'使目标受到的治疗提高{heal / 10:g}%')
    if rule.get('speed'):
        parts.append('降低目标速度' if rule['speed'] < 0 else '提高目标速度')
    if rule.get('defense_down'):
        parts.append(f'降低目标防御{DEFAULTS["flat_defense_down"]}点')
    if rule.get('human_resist_down'):
        parts.append(f'降低目标人法抗性{DEFAULTS["human_resist_down"]}点')
    if rule.get('no_heal'):
        parts.append('使目标无法恢复气血')
    if rule.get('wrath_down'):
        parts.append(f'降低目标{rule["wrath_down"]}点怨气')
    for key, text in (('seal_card', '无法使用灵佑卡'), ('seal_child', '无法召唤小孩'),
                      ('seal_artifact', '无法使用人物法宝')):
        if rule.get(key):
            parts.append(f'使目标{text}')
    if mode := rule.get('dispel'):
        parts.append(DISPEL_TEXT.get(mode, '驱散目标增益'))
    if mode := rule.get('cleanse'):
        parts.append(CLEANSE_TEXT.get(mode, '解除目标异常状态'))
    if rule.get('mana_targets'):
        parts.append('法力达到%s时作用目标各+1' % '、'.join(str(v) for v in rule['mana_targets']))
    if percent := rule.get('mana_damage_per_mille'):
        parts.append(f'另按自身最大法力的{percent / 10:g}%造成牺牲伤害')
        if rule.get('anti_disintegrate'):
            parts.append('该伤害受目标抗解体减免')
        if rule.get('drain_hp'):
            parts.append('有40%几率把其中四分之一转为自身气血')
    if limit := rule.get('execute_below_percent'):
        parts.append(f'目标气血低于{limit}%时直接击杀（对首领无效）')
    if rule.get('pure_poison'):
        parts.append('另按自身气血与法力之和的10%造成纯毒伤害，并附加持续毒伤')
    if (transform := rule.get('transform')) == 'fire_bull':
        parts.append('变身为火牛，持续2回合')
    elif transform == 'split_guardians':
        # 分身术描述只走原生 des 模板（40%/150% 那两句已在模板里），
        # 变身造型、每个守护各自结算等机制说明不写进技能描述。
        pass
    if rule.get('random_chain'):
        parts.append(f'对目标连续攻击，命中后有70%几率转向另一个敌人，最多{rule["targets"]}次')
    if rule.get('scales_with_health'):
        parts.append('成功率随守护气血提高')
    if rule.get('heal_allies'):
        parts.append(f'施放后额外治疗本方气血比例最低的{rule["heal_allies"]}个单位')
    if pills := rule.get('pills'):
        parts.append('命中后触发内丹：%s' % '、'.join(PILLS_TEXT.get(kind, str(kind)) for kind in pills))
    if minimum := rule.get('all_mana_min_percent'):
        parts.append(f'至少保有{minimum}%法力才可施放')
    if rule.get('side') == 'ally' and rule.get('rounds'):
        parts.append(f'持续{rule["rounds"]}回合')
    if rule.get('chance') and not rule.get('control'):
        parts.append(f'触发几率{rule["chance"] / 10:g}%')
    text = '，'.join(parts) + '。'
    growth = target_growth_text(pet, skill, rule)
    return text + growth



def combat_skills(pet):
    from native946_guardian_native_text import native_guard_text

    # 特技卡直接显示 stunt_info.desc：文字用原端 des 模板、数字用本机结算值；
    # 命中率一类的数值按技能等级成长，所以要带上 innate_skills 里的 grade。
    grades = {row['stunt_id']: (row.get('grade', 0), row.get('rei', 0), row.get('fly', 0))
              for row in pet.get('innate_skills', ())}
    from native946_guardian_native_text import GUARD_VALUES

    rows=[]
    for skill in dict.fromkeys(row['stunt_id'] for row in pet.get('innate_skills', ())):
        if skill not in RULES and skill not in GUARD_VALUES:
            continue
        grade, rei, fly = grades.get(skill, (0, 0, 0))
        text=native_guard_text(pet, skill, grade=grade, rei=rei, fly=fly)
        if text:
            des=text
        elif skill in RULES and skill not in GUARD_VALUES:
            des=description(pet, skill)
        else:
            des=''
        rows.append(dict(skill_id=skill,
                         cost=cost_text(pet, RULES[skill]) if skill in RULES else '',
                         des=des))
    return rows


def apply_status(runtime, target, key, duration, param=0):
    from native946_role_battle import nums
    previous = target['controls'].get(key, 0)
    target['controls'][key] = max(previous, runtime.round + duration - 1)
    if key in STATUS and previous < runtime.round:
        # 第四参数是 2130 的 param：分身术(220)用它把变身造型带给客户端，
        # 客户端补丁（bin_script.wdf 0x01446D53 path(71) 注入）收到 220 时
        # 调 change_shape(param)。
        runtime.out.append(nums(2130, target['id'], STATUS[key], int(param)))


def cast_targets(runtime, pet, target_id, skill, rule):
    from native946_innate_effects import has, target_growth
    side = rule['target_side']
    count = rule['targets']
    if count >= 2:
        count += target_growth(pet, skill)
    if side == 'self':
        return [pet]
    if side == 'ally':
        candidates = runtime.allies(pet)
        if rule.get('transfer_hp'):
            candidates = [unit for unit in candidates if unit is not pet]
        if rule.get('revive'):
            dead = runtime.allies(pet, dead=True)
            if skill == 4030:
                candidates = dead
            elif skill == 4049 or any(unit['id'] == target_id for unit in dead):
                candidates += dead
    else:
        selected = runtime.fighters.get(target_id)
        if side == 'any' and selected and selected['camp'] == pet['camp']:
            candidates = runtime.allies(pet)
        else:
            candidates = runtime.enemies(pet)
            if source := runtime.misdirection_source(pet):
                candidates = [source, *(unit for unit in candidates if unit is not source)]
                target_id = source['id']
        if rule.get('mana_targets'):
            count += sum(pet['mpmax'] >= threshold for threshold in rule['mana_targets'])
        if skill == 4769:
            conversions = pet.get('role_lotus_conversions', 0) if has(pet, 4768) else 0
            count += int(conversions >= 2) + int(conversions >= 5)
    return sorted(candidates, key=lambda unit: (unit['id'] != target_id, unit['id']))[:count]


def strike(runtime, pet, target, rule, count, *, lead=None):
    from native946_book_combat import roll
    from native946_role_battle import nums
    scale = rule.get('physical_scale_per_mille', DEFAULTS['physical_scale_per_mille'])
    # `lead` 只用于命中/伤害判定：分身术要把己方守护的攻击力合算进这一次普攻，
    # 而仇恨、气血结算仍记在真正出手的守护（pet）身上。
    lead = pet if lead is None else lead
    if rule.get('accuracy'):
        lead = dict(lead, AttValue=lead.get('AttValue', 0) + rule['accuracy'])
    if rule.get('divided'):
        lead = dict(lead, attack=lead['attack'] + lead.get('strength', 0) * 3)
        scale = scale // max(1, count)
        if runtime.pvp(pet, target) and target.get('role_4814_hit_round') == runtime.round:
            scale //= 2
    landed = 0
    for _ in range(rule.get('hits', 1)):
        if target['hp'] <= 0 or pet['hp'] <= 0:
            break
        hit = roll(lead, target, runtime.rng)
        if hit['miss']:
            runtime.out.append(nums(2144, target['id']))
            continue
        if hit['effect']:
            runtime.out.append(nums(2162, target['id'], hit['effect']))
        amount = hit['damage'] * scale // 1000 + rule.get('flat_damage', 0)
        if runtime.damage(pet, target, amount, 'physical', preserve_numbers=True):
            landed += 1
    if landed and rule.get('divided'):
        target['role_4814_hit_round'] = runtime.round
    return landed


def recovery(pet, target, rule):
    if rule['heal'] == 'flat':
        return 200 + 20 * pet.get('level', 1) + pet.get('mag', 0) * 2
    return target['hpmax'] * rule.get('recovery_per_mille', DEFAULTS['recovery_per_mille']) // 1000


def ally_effect(runtime, pet, target, skill, rule, primary):
    from native946_book_combat import value
    rounds = rule.get('rounds', DEFAULTS['rounds'])
    if rule.get('heal'):
        amount = recovery(pet, target, rule)
        if skill in (333, 399):
            amount += target['hpmax'] * mount_bonus(pet, skill, 100) // 10000
        if target['hp'] <= 0 and rule.get('revive') and (primary or not rule.get('primary_revive')):
            revived=runtime.revive(pet, target, min(amount, rule.get('revive_cap', amount)))
            if revived and skill==4560:runtime.requeue_revived(target)
        elif target['hp'] > 0 and skill != 4030:
            runtime.heal(pet, target, amount, max_recovery=rule.get('heal_cap'))
    if rule.get('transfer_hp'):
        runtime.heal(pet, target, rule['hp'] * 2 + mount_bonus(pet, skill))
    if rule.get('hp_regen'):
        runtime.buff(target, 'role_hp_regen', rule['hp_regen'] + pet.get('level', 1) + mount_bonus(pet, skill), rounds, skill)
    if rule.get('physical_shield') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
        runtime.grant_timed_shield(target, 'physical', rounds)
    if convert := rule.get('convert_resist'):
        family = HUMAN if convert.endswith('human') else ELEMENT
        if convert.startswith('to'):
            key = family[runtime.rng.randrange(len(family))]
            runtime.buff(target, key, target['defense'] - value(target, key), rounds, skill)
        else:
            power = max(value(target, key) for key in family)
            runtime.buff(target, 'defense', power - target['defense'], rounds, skill)


def modify_target(runtime, pet, target, skill, rule, primary):
    chance = rule.get('chance', DEFAULTS['chance'])
    if skill in (360,362):
        chance += mount_bonus(pet, skill, 10)
    if skill == 360 and chance < 1000:
        if runtime.rng.randrange(1000) >= chance:
            return
        chance = 1000
    if rule.get('scales_with_health'):
        chance = min(950, chance + pet['hpmax'] // 1000)
    duration = rule.get('rounds', DEFAULTS['rounds'])
    def procs():
        return chance >= 1000 or runtime.rng.randrange(1000) < chance

    if control := rule.get('control'):
        if control in ('jin_gu','entangle'):
            if runtime.rng.randrange(1000) < rule['control_chance']:
                apply_status(runtime, target, control, duration)
        else:
            runtime.control(pet, target, control, base=rule.get('control_chance', DEFAULTS['control_chance']),
                            duration=duration, primary=primary, chance_cap=rule.get('control_cap'))
    if heal := rule.get('medicine_per_mille'):
        if heal < 0:
            apply_status(runtime, target, 'medicine_reversal', duration)
            runtime.buff(target, 'role_medicine_reverse', -heal, duration, skill)
        else:runtime.buff(target, 'role_medicine_percent', heal + mount_bonus(pet, skill, 10), duration, skill)
    if rule.get('speed') and (not rule.get('chance') or procs()):
        amount = target['initiative'] * DEFAULTS['speed_per_mille'] // 1000
        runtime.buff(target, 'initiative', rule['speed'] * amount, duration, skill)
    if rule.get('defense_down'):
        runtime.buff(target, 'defense', -DEFAULTS['flat_defense_down'], duration, skill)
    if rule.get('human_resist_down') and (not rule.get('chance') or procs()):
        for key in HUMAN:
            runtime.buff(target, key, -DEFAULTS['human_resist_down'], duration, skill)
    if rule.get('no_heal') and procs():
        apply_status(runtime, target, 'no_heal', duration)
    if rule.get('wrath_down'):
        target['role_wrath'] = max(0, target['role_wrath'] - rule['wrath_down'])
        runtime.bars(target)
    for key in ('seal_card','seal_child','seal_artifact'):
        if rule.get(key):
            conversions = pet.get('role_lotus_conversions', 0)
            guaranteed = key == 'seal_artifact' and (conversions >= 5 or primary and conversions >= 2)
            if guaranteed or procs():
                apply_status(runtime, target, key, duration)
    if mode := rule.get('dispel'):
        if procs():
            if mode == 'all':
                runtime.remove_buffs(target, lambda buff: True)
            elif mode == 'one_positive':
                buffs = [buff for buff in target['role_buffs'] if buff['amount'] > 0 and not buff.get('locked')]
                if buffs:
                    chosen = buffs[runtime.rng.randrange(len(buffs))]
                    runtime.remove_buffs(target, lambda buff: buff is chosen)
            else:
                keys = ('attack', 'initiative', 'role_attack_buff') if mode == 'attack_speed' else ('defense', 'PhyAbsorbDegree')
                runtime.remove_buffs(target, lambda buff: buff['key'] in keys and buff['amount'] > 0)
    if mode := rule.get('cleanse'):
        if mode == 'all' or procs():
            runtime.cleanse(pet, target, (*target['controls'], 'poison', 'gushu') if mode == 'all' else ('seal',))


def cast(runtime, pet, target_id, skill):
    rule = active_rule(pet, skill)
    if rule is None:
        return False
    from native946_book_combat import value
    from native946_codec import packet
    from native946_innate_effects import elemental, elemental_base, soul_cast
    from native946_role_battle import nums
    targets = cast_targets(runtime, pet, target_id, skill, rule)
    if not targets:
        raise ValueError('当前没有可以施法的目标。')
    soul_cast(runtime, pet)
    pet['mp'] -= rule['mana']
    pet['hp'] -= rule['hp']
    runtime.bars(pet)
    transform = rule.get('transform')
    split = None
    if transform == 'split_guardians':
        # 官方分身术：己方 5 个守护（施法者 + 最多 4 只其它在场存活守护）
        # 集体变身、攻击力提高 24% 三回合，并各自向一个敌人发起进攻
        # （每个被攻击目标独立判定 40% 概率额外 150% 物理伤害）。
        # 变身包(1598)在施法动作窗口 2126(1) 之前单独下发：客户端 do_set_actor
        # 会把本窗口内攒下的 sync_int 留到施法动画/伤害数字播完之后才调
        # do_subcmds 执行，所以放在窗口里会“先出伤害才变身”；窗口外裸发的
        # sub_cmd 会被客户端 insert_cmd 包成独立的 do_round_effect 指令按队列
        # 先执行，模型在 4150 施法动画开始前就已变身。
        # 己方守护：普通守护 kind='pet'，以及助战守护（战斗内 kind='companion'
        # 且带 help_slot / help_summon_id；两仪助战魔神同为 companion 但没有
        # help_slot，不是守护，不能算进来）。
        def is_guardian(unit):
            return unit['kind'] == 'pet' or (unit['kind'] == 'companion' and unit.get('help_slot'))
        squad = [pet] + [unit for unit in runtime.allies(pet)
                         if is_guardian(unit) and unit['id'] != pet['id'] and unit['hp'] > 0][:4]
        # 集体变身为同一种随机造型；避开队内已有造型，否则该守护
        # 收到和自己原造型相同的 shape 时客户端 change_shape 直接 return，
        # 看不到任何变化（如宠物本身就是美猴王 3292 又随机到 3292）。
        existing = {unit.get('type') for unit in squad if unit.get('type') is not None}
        choices = [candidate for candidate in SPLIT_SHAPES if candidate not in existing] or list(SPLIT_SHAPES)
        shape = choices[runtime.rng.randrange(len(choices))]
        originals = {}
        for unit in squad:
            original = unit.get('type')
            if original:
                originals[unit['id']] = original
            runtime.out.append(packet(1598, ['number'] * 3, [unit['id'], 1, shape]))
        split = (squad, originals)
    runtime.group(pet, targets, skill)
    targets = [unit for unit in targets if unit['camp'] == pet['camp'] or not runtime.misdirection_blocks(pet, unit)]
    if transform == 'fire_bull':
        pet['role_fire_bull_until'] = runtime.round + 2
    elif transform == 'split_guardians':
        squad, originals = split
        for unit in squad:
            # 2130 第四参数保持 0（原端状态参数），分身特效照旧；
            # 换模型走客户端原生 1598 c_fighter_sync_int（key=1 即 mSYNC_SHAPE）。
            apply_status(runtime, unit, 'split_guardians', 2)
            runtime.buff(unit, 'attack', max(1, unit['attack'] * 24 // 100), 3, skill)
        enemies = [unit for unit in runtime.enemies(pet)
                   if unit['hp'] > 0 and unit['camp'] != pet['camp']
                   and not runtime.misdirection_blocks(pet, unit)]
        if enemies:
            primary = targets[0] if targets and targets[0] in enemies else enemies[0]
            enemies = [primary] + [unit for unit in enemies if unit is not primary]
            for index, unit in enumerate(squad):
                if unit['hp'] <= 0:
                    continue
                enemy = enemies[index % len(enemies)]
                strike(runtime, unit, enemy, rule, len(targets))
                if enemy['hp'] > 0 and runtime.rng.randrange(1000) < 400:
                    strike(runtime, unit, enemy,
                           dict(rule, physical_scale_per_mille=1500), len(targets))
    if rule.get('random_chain') and targets:
        target = targets[0]
        for _ in range(rule['targets']):
            if pet['hp'] <= 0:break
            strike(runtime, pet, target, rule, 1)
            others = [unit for unit in runtime.enemies(pet) if unit is not target]
            if not others or runtime.rng.randrange(1000) >= 700:break
            target = others[runtime.rng.randrange(len(others))]
    pending_pills = []
    if rule.get('physical') and not rule.get('random_chain'):
        for target in targets:
            hits = strike(runtime, pet, target, rule, len(targets))
            if rule.get('pills'):
                pending_pills.extend([target] * hits)
    if spell := rule.get('spell'):
        base = elemental_base(pet, skill) * rule.get('spell_scale_per_mille', DEFAULTS['spell_scale_per_mille']) // 1000
        if rule.get('damage_scales_with_mana') or rule.get('fireball'):
            base += pet['mpmax'] // 10
        if rule.get('fireball'):
            roll = runtime.rng.randrange(100)
            base *= 1 if roll < 25 else 2 if roll < 60 else 4 if roll < 88 else 8
        elemental(runtime, pet, targets, skill, spell, base_damage=base, allow_critical=not rule.get('no_critical'),
                  critical_rate=rule.get('crit_per_mille',0), mana_drain_percent=10 if rule.get('mana_drain') else 0)
        if rule.get('repeat_fire') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
            elemental(runtime, pet, targets, skill, 'fire', hits=rule['repeat_fire'], preserve_numbers=True)
    for index, target in enumerate(targets):
        if skill==4153 and index==0:
            from native946_guardian_reactions import purifying_heal
            purifying_heal(runtime,pet,target)
        if target['hp'] > 0 and target['camp'] != pet['camp']:
            if rule.get('shock'):
                runtime.shock(pet, target, primary=index == 0)
            if percent := rule.get('mana_damage_per_mille'):
                damage = pet['mpmax'] * (percent * 10 + mount_bonus(pet, skill, 100)) // 10000
                if rule.get('anti_disintegrate'):
                    damage = max(0, damage - value(target, 'ReJieti'))
                actual = runtime.damage(pet, target, damage, 'sacrifice', primary=index == 0)
                if rule.get('drain_hp') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
                    runtime.heal(pet, pet, actual // 4)
            if limit := rule.get('execute_below_percent'):
                if not target.get('boss') and target['hp'] * 100 < target['hpmax'] * limit:
                    runtime.damage(pet, target, target['hp'], 'execute', primary=index == 0)
            if rule.get('pure_poison'):
                amount = (pet['hpmax'] + pet['mpmax']) // 10
                runtime.damage(pet, target, amount, 'pure_poison', primary=index == 0)
                if target['hp'] > 0:
                    runtime.add_poison_dot(target, pet['id'], skill, amount,
                                           runtime.round + rule['rounds'] - 1, 'pure_poison')
        if target['camp'] == pet['camp']:
            ally_effect(runtime, pet, target, skill, rule, index == 0)
        if target['hp'] > 0:
            modify_target(runtime, pet, target, skill, rule, index == 0)
    if count := rule.get('heal_allies'):
        allies = sorted(runtime.allies(pet), key=lambda unit: (unit['hp'] / max(1,unit['hpmax']), unit['id']))[:count]
        for ally in allies:
            runtime.heal(pet, ally, recovery(pet,ally,dict(rule,heal='flat')))
    runtime.end()
    if split is not None:
        # 变身只是本次施法的临时演出：2126(2) 闭合施法窗口后紧跟一组 1598
        # 恢复包（此时 active_host_cmd 已清空，客户端会再建一条独立的
        # do_round_effect 指令排在施法动画之后执行）。施法动画和伤害结算
        # 一播完就变回原形，随后才轮到其他守护本回合自己的出手窗口。
        squad, originals = split
        runtime.out.extend(packet(1598, ['number'] * 3, [unit['id'], 1, original])
                           for unit in squad
                           if (original := originals.get(unit['id'])) is not None)
    for target in pending_pills:
        runtime.pet_passives(pet, target, kinds=rule['pills'])
    return True
