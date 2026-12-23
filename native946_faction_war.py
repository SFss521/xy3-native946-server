"""攻山夺宝（含领地战、阵营首领）与比武大会（战绩、兑奖）的本机接入。

证据与边界（详见 analysis/calendar-20261222/查证记录.md）：
  攻山夺宝  报名人飞羽幻灵（阳关 180,155）、五指山（36,24）大刀帮军师、
            昆仑山（135,420）开明兽、22:00-23:00 领地战、22:30 击杀大刀帮帮主/开明兽
            均取自 946 任务提示表；大刀帮帮主（五指山 30,29）在 946 世界 NPC 表。
  比武大会  任姚显（襄阳 66,56）与兑奖人黎雷（襄阳 80,63）取自 946 世界 NPC 表，
            说明原文“战绩可以兑换装备玉佩及其他奖励”。
  本机规则  阵营任务每一次战斗计 1 次（上限 50），战绩每胜 +10，
            兑奖价目与奖励道具使用 946 已有道具，官方兑换表未下发。
"""

import json
from pathlib import Path

from native946_codec import packet, text_notice
from native946_calendar_activities import arrival, scene_name
from native946_calendar_events import (_close, _grant, _notice, _open, _read, _record,
                                       _requirements, _schedule, _reward_name, clock, day)
from native946_wilderness import WildBattle

DATA = json.loads(Path(__file__).with_name('native946_faction_war_data.json').read_text('utf8'))
ASSAULT = DATA['assault']
DUEL = DATA['duel']
FACTIONS = ASSAULT['factions']
NAMES = ('攻山夺宝', '比武大会')
ASSAULT_STATE = 'faction_assault'
DUEL_STATE = 'arena_duel'
POINTS_STATE = 'arena_points'
TITLE_STATE = 'arena_titles'
JADE_STATE = 'arena_jade'
RACE_KEYS = {1: '人', 2: '妖', 3: '仙', 7: '巫'}
GIVER = tuple(ASSAULT['giver'])
DUEL_GIVER = tuple(DUEL['giver'])
CASHIER = tuple(DUEL['cashier'])
BOSS_NPCS = {int(FACTIONS['blade']['boss_npc']): 'blade', int(FACTIONS['kunlun']['boss_npc']): 'kunlun'}
FACTION_NPCS = {int(FACTIONS['blade']['npc']): 'blade', int(FACTIONS['kunlun']['npc']): 'kunlun'}


def _state(db, cid):
    value = _read(db, cid, ASSAULT_STATE)
    return value if value.get('day') == day() else {}


def _duel_state(db, cid):
    value = _read(db, cid, DUEL_STATE)
    return value if value.get('day') == day() else {}


def _points(db, cid):
    return int((_read(db, cid, POINTS_STATE) or {}).get('points') or 0)


def _minute():
    now = clock()
    return now.hour * 60 + now.minute


def land_open():
    return _open('攻山夺宝') and 22 * 60 <= _minute() < 23 * 60


def land_phase():
    """领地战分阵：22:00 起按数据里的分钟窗口逐阵开放。"""
    if not land_open():
        return None
    offset = _minute() - 22 * 60
    for index, (start, end) in enumerate(ASSAULT['land_windows']):
        if int(start) <= offset < int(end):
            return index
    return None


def boss_open():
    return _open('攻山夺宝') and 22 * 60 + 30 <= _minute() < 23 * 60


def _faction_name(key):
    return FACTIONS[key]['name']


def _war_actions(game, name, choices):
    game.dialog_actions = [dict(kind='faction_war', name=name, **action) for _, action in choices]
    return [label for label, _ in choices]


# ------------------------------------------------------------------ 攻山夺宝

def _assault_menu(game, nid):
    name = '攻山夺宝'
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
    text = ('攻山夺宝#r' + _schedule(name) +
            '#r原版说明：找阳关（180,155）飞羽幻灵报名分配阵营，10:00-22:00 在阵营驻地完成 50 次任务；'
            '22:00-23:00 保卫领地击退来敌，22:30 伺机击杀大刀帮帮主和开明兽。'
            f'#r本机说明：阵营任务每场击退 {int(ASSAULT["task_per_battle"])} 名来敌，'
            f'按 {int(ASSAULT["task_per_battle"])} 次任务折算，上限 {int(ASSAULT["tasks"])} 次；'
            '领地战按 22:00 起每阵开放，阵容与结算为本机规则。')
    choices = []
    if value:
        faction = FACTIONS[value['faction']]
        text += (f'#r当前阵营：{faction["name"]}，阵营任务 {int(value.get("tasks") or 0)}/'
                 f'{int(ASSAULT["tasks"])} 次。')
        done = [int(index) for index in value.get('land_done') or ()]
        waves = len(faction['land_phases'])
        text += '#r领地战：' + ('已完成' if value.get('land') else
                                (f'已守 {len(done)}/{waves} 阵' if land_open()
                                 else '22:00-23:00 开放'))
        text += '#r首领：' + ('已击杀' if value.get('boss') else
                             ('可挑战' if boss_open() else '22:30-23:00 开放'))
        choices.append(('前往阵营驻地', dict(op='assault_travel')))
    else:
        for key, faction in FACTIONS.items():
            choices.append((f'报名{faction["name"]}阵营', dict(op='assault_join', faction=key)))
    choices.extend([('了解玩法', dict(op='assault_help')), ('离开', dict(op='close'))])
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _assault_join(game, nid, faction):
    name = '攻山夺宝'
    if not _open(name):
        return _notice(game, f'攻山夺宝目前未开放。#r{_schedule(name)}')
    if faction not in FACTIONS:
        raise ValueError('阵营无效。')
    if game.party_service.team(game.progression.cid) is not None:
        return _notice(game, '本机攻山夺宝为单人流程，请先退出队伍。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        value = _state(db, cid)
        if value and value.get('faction') != faction:
            return _notice(game, f'今日已加入{_faction_name(value["faction"])}阵营，明天再换。')
        if not value:
            value = dict(day=day(), faction=faction, tasks=0, land=False, land_done=[], boss=False)
            _record(db, cid, ASSAULT_STATE, value)
    scene = int(FACTIONS[faction]['scene'])
    return game.change_scene(dict(to=scene, arrival=arrival(scene), id=-scene),
                             ('faction-war', scene))


def _assault_travel(game, nid):
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
    if not value:
        raise ValueError('今日还没有报名阵营。')
    scene = int(FACTIONS[value['faction']]['scene'])
    return game.change_scene(dict(to=scene, arrival=arrival(scene), id=-scene),
                             ('faction-war', scene))


def _assault_help(game, nid):
    choices = [('返回', dict(op='faction_menu')), ('离开', dict(op='close'))]
    return game.menu('攻山夺宝流程#r' + '\n'.join([
        '一、在阳关找飞羽幻灵报名，选择大刀帮或昆仑山阵营；',
        '二、到本方阵营驻地找军师（大刀帮在五指山 36,24）或开明兽（昆仑山 135,420）完成阵营任务；',
        f'　　每场击退 {int(ASSAULT["task_per_battle"])} 名来敌，按 '
        f'{int(ASSAULT["task_per_battle"])} 次任务折算，累计 {int(ASSAULT["tasks"])} 次；',
        '三、22:00-23:00 分三阵保卫领地，每阵在对应时间窗口各守一次；',
        '四、22:30-23:00 到对方阵营驻地击杀大刀帮帮主或开明兽。',
        '本机说明：NPC 与时段取自 946 任务提示表；任务次数折算按每场击退人数计，'
        '领地战分阵与阵容为本机规则。']),
        _war_actions(game, '攻山夺宝', choices), nid, speaker=nid)


def _task_menu(game, nid, faction, own):
    name = '攻山夺宝'
    plan = FACTIONS[faction]
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
    if not value:
        return _notice(game, '今日还没有报名阵营，请先找阳关的飞羽幻灵。')
    tasks = int(value.get('tasks') or 0)
    limit = int(ASSAULT['tasks'])
    done = [int(index) for index in value.get('land_done') or ()]
    waves = len(plan['land_phases'])
    phase = land_phase()
    text = (f'{plan["npc_name"]}#r阵营任务：{tasks}/{limit} 次'
            f'（每场击退 {int(ASSAULT["task_per_battle"])} 名来敌，折算 '
            f'{int(ASSAULT["task_per_battle"])} 次）。'
            f'#r领地战：{plan["name"]}一方 22:00-23:00 逐阵守卫，已守 {len(done)}/{waves} 阵。'
            f'#r首领：{plan["boss_name"]}在{scene_name(int(plan["boss_scene"]))}，22:30 后可击杀。')
    choices = []
    if own:
        if tasks < limit:
            choices.append((f'执行阵营任务（{tasks}→{min(limit, tasks + int(ASSAULT["task_per_battle"]))}/{limit}）',
                            dict(op='assault_task')))
        if land_open() and not value.get('land') and phase is not None:
            if phase in done:
                text += f'#r当前第{phase + 1}阵已守住，等待下一阵。'
            else:
                choices.append((f'参加领地战（第{phase + 1}/{waves}阵）', dict(op='assault_land')))
    if not own and boss_open() and not value.get('boss'):
        choices.append((f'击杀{plan["boss_name"]}', dict(op='assault_boss')))
    choices.extend([('返回驻地', dict(op='assault_travel')), ('离开', dict(op='close'))])
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _boss_look(game, nid):
    faction = BOSS_NPCS.get(nid)
    if faction is None:
        return None
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
    if not value or value.get('faction') != faction:
        return None
    if game.character['map_id'] != int(FACTIONS[faction]['boss_scene']):
        return None
    plan = FACTIONS[faction]
    if value.get('boss'):
        return _notice(game, f'今日已经击杀{plan["boss_name"]}。')
    if not boss_open():
        return _notice(game, f'{plan["boss_name"]}在 22:30-23:00 才能挑战。')
    choices = [(f'击杀{plan["boss_name"]}', dict(op='assault_boss')),
               ('离开', dict(op='close'))]
    return game.menu(f'{plan["boss_name"]}#r阵营战已开，正是下手的时候。',
                     _war_actions(game, '攻山夺宝', choices), nid, speaker=nid)


def _assault_fight(game, nid, mode):
    if game.battle or game.party_service.battles.get(game.progression.cid):
        raise ValueError('当前不能开始一场新的阵营战斗。')
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
        if not value:
            raise ValueError('今日还没有报名阵营。')
        tasks = int(value.get('tasks') or 0)
        if mode == 'task' and (tasks >= int(ASSAULT['tasks']) or not _open('攻山夺宝')):
            raise ValueError('现在不能执行阵营任务。')
        if mode == 'land':
            phase = land_phase()
            done = [int(index) for index in value.get('land_done') or ()]
            if not land_open() or value.get('land') or phase is None:
                raise ValueError('现在不能参加领地战。')
            if phase in done:
                raise ValueError('当前这一阵已经守住了，等下一阵开放再来。')
            value = dict(value, land_phase=phase)
        if mode == 'boss' and (not boss_open() or value.get('boss')):
            raise ValueError('现在不能挑战阵营首领。')
        hero = game.progression._snapshot(db)
    from copy import deepcopy

    saved = deepcopy({field: getattr(game, field)
                      for field in ('battle', 'dialog_open', 'dialog_actions', 'dialog_npc')})
    try:
        battle = FactionBattle(game, dict(value), hero, mode)
        replies = battle.entry(game)
    except BaseException:
        game.party_service.battles.pop(game.progression.cid, None)
        game._wild_battle = None
        for field, payload in saved.items():
            setattr(game, field, payload)
        raise
    game.party_service.enqueue(game, *replies)
    return ()


# ------------------------------------------------------------------ 比武大会

def _duel_menu(game, nid):
    name = '比武大会'
    with game.progression.transaction(write=False) as db:
        value = _duel_state(db, game.progression.cid)
        points = _points(db, game.progression.cid)
    rounds = int(DUEL['rounds'])
    stage = int(value.get('stage') or 0)
    text = ('三界比武大会#r' + _schedule(name) +
            f'#r原版说明：从长安东车夫到襄阳家园（69,60）找任姚显参加比武，'
            '得到的战绩可以兑换装备玉佩及其他奖励。'
            f'#r本机说明：每日 {rounds} 场，胜利得 {DUEL["points_per_win"]} 点战绩，'
            '战绩在襄阳的兑奖人黎雷处兑换。'
            f'#r当前战绩：{points} 点。')
    choices = []
    if stage < rounds:
        text += f'#r今日进度：第 {stage + 1}/{rounds} 场。'
        choices.append((f'参加比武（第{stage + 1}场）', dict(op='duel_fight')))
    else:
        text += '#r今日比武已结束，明天再来。'
    choices.extend([('查看战绩与兑换', dict(op='duel_points')), ('离开', dict(op='close'))])
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _cashier_menu(game, nid):
    name = '比武大会'
    with game.progression.transaction(write=False) as db:
        points = _points(db, game.progression.cid)
    lines = [f'{price} 战绩：{_reward_name(kind)}×{amount}' for price, kind, amount in DUEL['exchange']]
    example = DUEL.get('experience_exchange') or {}
    text = (f'比武大会兑奖人黎雷#r当前战绩：{points} 点。'
            '#r原版说明：战绩可兑换人物经验、守护经验、坐骑灵符经验、坐骑技能熟练、守护法宝经验，'
            '以及装备玉佩等物品；物品限量并带预订排队。'
            '#r官方价目（摘自官网比武积分兑换表）：'
            '#r' + '#r'.join(lines) +
            (f'#r经验兑换示例：{int(example["points"])} 战绩 + {int(example["potential"])} 潜能'
             f' → {int(example["experience"])} 人物经验（可兑换）。'
             if example else ''))
    choices = [(f'兑换{_reward_name(kind)}（{price} 战绩）', dict(op='duel_exchange', price=price))
               for price, kind, amount in DUEL['exchange'] if points >= price]
    if example and points >= int(example['points']):
        choices.append((f'兑换人物经验（{int(example["points"])} 战绩 + '
                        f'{int(example["potential"])} 潜能）', dict(op='duel_exchange_exp')))
    for kind in DUEL.get('official_menus') or []:
        if example and kind == '兑换' + str(example['kinds'][0]):
            continue
        choices.append((f'{kind}（官方数值未公布）', dict(op='duel_exchange_pending', exchange_kind=kind)))
    if not choices:
        choices.append(('战绩不足，暂无可以兑换的奖励', dict(op='duel_points')))
    choices.append(('领取比武称谓', dict(op='duel_titles')))
    choices.append(('佩戴称谓玉佩', dict(op='duel_jade_menu')))
    choices.append(('离开', dict(op='close')))
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _duel_points(game, nid):
    name = '比武大会'
    with game.progression.transaction(write=False) as db:
        points = _points(db, game.progression.cid)
        value = _duel_state(db, game.progression.cid)
    choices = [('前往兑奖人黎雷处兑换', dict(op='duel_cashier')),
               ('返回', dict(op='duel_menu')), ('离开', dict(op='close'))]
    text = (f'比武战绩：{points} 点。'
            f'#r今日已进行 {int(value.get("stage") or 0)}/{int(DUEL["rounds"])} 场，'
            f'胜利 {int(value.get("wins") or 0)} 场。'
            '#r原版说明：战绩可以兑换装备玉佩及其他奖励。')
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _duel_fight(game, nid):
    if game.battle or game.party_service.battles.get(game.progression.cid):
        raise ValueError('当前不能开始一场新的比武。')
    name = '比武大会'
    if not _open(name):
        return _notice(game, f'比武大会目前未开放。#r{_schedule(name)}')
    with game.progression.transaction(write=False) as db:
        value = _duel_state(db, game.progression.cid)
        stage = int(value.get('stage') or 0)
        if stage >= int(DUEL['rounds']):
            return _notice(game, '今日比武已经打完，明天再来。')
        hero = game.progression._snapshot(db)
    from copy import deepcopy

    saved = deepcopy({field: getattr(game, field)
                      for field in ('battle', 'dialog_open', 'dialog_actions', 'dialog_npc')})
    try:
        battle = DuelBattle(game, value or dict(day=day(), stage=stage, wins=0), hero)
        replies = battle.entry(game)
    except BaseException:
        game.party_service.battles.pop(game.progression.cid, None)
        game._wild_battle = None
        for field, payload in saved.items():
            setattr(game, field, payload)
        raise
    game.party_service.enqueue(game, *replies)
    return ()


def _duel_exchange(game, nid, price):
    with game.progression.transaction() as db:
        points = _points(db, game.progression.cid)
        row = next((item for item in DUEL['exchange'] if int(item[0]) == int(price)), None)
        if row is None:
            raise ValueError('兑换项无效。')
        cost, kind, amount = int(row[0]), int(row[1]), int(row[2])
        if points < cost:
            raise ValueError('战绩不足。')
        _record(db, game.progression.cid, POINTS_STATE, dict(points=points - cost))
        _grant(db, game, f'duel-exchange:{day()}:{cost}', 0, 0, {kind: amount})
    game.progression._cached_snapshot = None
    return (_notice(game, f'用 {cost} 点战绩兑换了{_reward_name(kind)}×{amount}。'),
            *game.progression.item_packets(), *game.sync_progression())


def _duel_titles(game, nid):
    """比武称谓：战绩达到阈值后可领取（阈值为本机规则，称谓名取自官网称号界面）。"""
    name = '比武大会'
    with game.progression.transaction(write=False) as db:
        points = _points(db, game.progression.cid)
        owned = list((_read(db, game.progression.cid, TITLE_STATE) or {}).get('names') or [])
    rows = DUEL.get('titles') or []
    lines = [f'{int(row["points"])} 战绩：{row["name"]}（{row["jade"]}玉佩）' for row in rows]
    text = (f'比武大会称谓#r当前战绩：{points} 点。'
            '#r原版说明：三界比武按战绩获得称号，获得称谓的玩家可在襄阳任姚显处领取对应等级的玉佩，'
            '玉佩降低物理伤害与仙法伤害，受击与死亡会掉耐久。#r'
            + '#r'.join(lines)
            + f'#r本机规则：称谓阈值为本机设定；已获称谓：{"、".join(owned) or "无"}。')
    choices = [(f'领取称谓「{row["name"]}」', dict(op='duel_title', tier=index))
               for index, row in enumerate(rows)
               if points >= int(row['points']) and row['name'] not in owned]
    if not choices:
        choices.append(('暂无可以领取的称谓', dict(op='duel_titles')))
    choices.extend([('返回兑奖', dict(op='duel_cashier')), ('离开', dict(op='close'))])
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _duel_claim_title(game, nid, tier):
    rows = DUEL.get('titles') or []
    row = rows[int(tier)] if 0 <= int(tier) < len(rows) else None
    if row is None:
        raise ValueError('称谓无效。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        points = _points(db, cid)
        if points < int(row['points']):
            raise ValueError('战绩不足，无法领取该称谓。')
        held = list((_read(db, cid, TITLE_STATE) or {}).get('names') or [])
        if row['name'] in held:
            raise ValueError('该称谓已经领取过了。')
        _record(db, cid, TITLE_STATE, dict(names=held + [row['name']]))
    return (_notice(game, f'获得比武称谓「{row["name"]}」，可在称谓页查看，'
                          f'并到任姚显处领取{row["jade"]}玉佩。'), *game.sync_progression())


def _duel_jade_menu(game, nid):
    name = '比武大会'
    cid = game.progression.cid
    with game.progression.transaction(write=False) as db:
        held = list((_read(db, cid, TITLE_STATE) or {}).get('names') or [])
        taken = list((_read(db, cid, JADE_STATE) or {}).get('names') or [])
        race = db.execute('SELECT race FROM characters WHERE id=?', (cid,)).fetchone()[0]
    rows = DUEL.get('titles') or []
    text = ('佩戴玉佩#r原版说明：玉佩由称谓决定等级，降低物理伤害与仙法伤害；'
            '法术受击与死亡会掉耐久，可在铁匠铺补充。'
            f'#r当前种族：{RACE_KEYS.get(int(race), "未知")}；已领玉佩：{"、".join(taken) or "无"}。'
            '#r本机规则：玉佩道具取自 946 物品表的联赛玉佩造型，按种族分款；每级称谓限领一次。')
    choices = [(f'领取「{row["name"]}」{row["jade"]}玉佩',
                dict(op='duel_jade', tier=index))
               for index, row in enumerate(rows)
               if row['name'] in held and row['name'] not in taken]
    if not choices:
        choices.append(('需先领取比武称谓，或对应玉佩已领取', dict(op='duel_jade_menu')))
    choices.extend([('返回兑奖', dict(op='duel_cashier')), ('离开', dict(op='close'))])
    return game.menu(text, _war_actions(game, name, choices), nid, speaker=nid)


def _duel_claim_jade(game, nid, tier):
    rows = DUEL.get('titles') or []
    row = rows[int(tier)] if 0 <= int(tier) < len(rows) else None
    if row is None:
        raise ValueError('玉佩无效。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        held = list((_read(db, cid, TITLE_STATE) or {}).get('names') or [])
        if row['name'] not in held:
            raise ValueError('需要先领取对应的比武称谓。')
        taken = list((_read(db, cid, JADE_STATE) or {}).get('names') or [])
        if row['name'] in taken:
            raise ValueError('该玉佩已经领取过了。')
        race = int(db.execute('SELECT race FROM characters WHERE id=?', (cid,)).fetchone()[0])
        kind = (DUEL.get('jade') or {}).get(row['jade'], {}).get(RACE_KEYS.get(race))
        if not kind:
            raise ValueError(f'{row["jade"]}玉佩暂无该种族款式，暂不可领取。')
        _record(db, cid, JADE_STATE, dict(names=taken + [row['name']]))
        _grant(db, game, f'duel-jade:{cid}:{row["name"]}', 0, 0, {int(kind): 1})
    game.progression._cached_snapshot = None
    return (_notice(game, f'领取{row["jade"]}玉佩×1（{_reward_name(int(kind))}）。'),
            *game.progression.item_packets(), *game.sync_progression())


def _duel_exchange_pending(game, nid, kind):
    raise ValueError(f'{kind}的兑换数值官方尚未公布，暂不可用；战绩与潜能不会扣除。')


def _duel_exchange_exp(game, nid):
    """用战绩与潜能兑换人物经验（官方示例：10000 战绩 + 100 万潜能 → 520 万经验）。"""
    from native946_potential import ensure as ensure_potential, stored as stored_potential

    row = DUEL.get('experience_exchange') or {}
    cost = int(row.get('points') or 0)
    potential = int(row.get('potential') or 0)
    experience = int(row.get('experience') or 0)
    if not (cost and experience):
        raise ValueError('经验兑换暂未开放。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        points = _points(db, cid)
        if points < cost:
            raise ValueError('战绩不足。')
        ensure_potential(db)
        have = stored_potential(db, cid)
        if have < potential:
            raise ValueError(f'潜能不足，需要 {potential} 点。')
        db.execute('UPDATE native_hero_potential SET pote=pote-? WHERE character_id=?',
                   (potential, cid))
        _record(db, game.progression.cid, POINTS_STATE, dict(points=points - cost))
        _grant(db, game, f'duel-experience:{cid}:{points}', experience, 0)
    game.progression._cached_snapshot = None
    return (_notice(game, f'兑换人物经验：-{cost} 战绩、-{potential} 潜能，经验+{experience}。'),
            *game.sync_progression())


# ------------------------------------------------------------------ 战斗

class _WarBattle(WildBattle):
    def __init__(self, game, hero, waves, label, level=100):
        templates = []
        for index, unit in enumerate(waves[1]):
            uname, shape, blows, credit = unit[:4]
            attack = max(1, hero['hpmax'] // (32 if index == 0 else 48))
            templates.append(dict(type=shape, name=uname, guardian_type=0, combat_stats=dict(
                hpmax=max(15, hero['attack'] * blows), attack=attack, defense=0, mpmax=160,
                initiative=max(1, hero['initiative'] * 2 // 3), bell_reward=credit)))
        zone = dict(scene_name=label, levels=[level, level], enemies=templates, fixed_roster=True,
                    entry_notice=f'{label}（本机战斗规则）。',
                    level_rewards=dict(policy='本机结算（奖励在完成后发放）',
                                       hero=dict(level=100, experience=0),
                                       guardian=dict(level=100, experience=0),
                                       team_experience_percent_per_member=0,
                                       guardian_stunt_experience=0, school_practice=0))
        super().__init__(game, [game], zone)


class FactionBattle(_WarBattle):
    def __init__(self, game, value, hero, mode):
        self.value = dict(value)
        self.mode = mode
        faction = FACTIONS[value['faction']]
        if mode == 'task':
            waves = faction['task_waves'][0]
            label = f'{faction["name"]}阵营任务'
        elif mode == 'land':
            phase = int(value.get('land_phase') or 0)
            waves = faction['land_phases'][min(phase, len(faction['land_phases']) - 1)]
            label = f'{faction["name"]}领地战 第{phase + 1}阵'
        else:
            waves = ASSAULT['boss_waves'][0]
            label = f'击杀{faction["boss_name"]}'
        self.label = label
        super().__init__(game, hero, waves, label)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        cid = self.leader
        value = _state(db, cid)
        if not victory or not value or value.get('faction') != self.value.get('faction'):
            self.state['war'] = dict(advanced=False)
            return
        game = self.games[cid]
        tasks = int(value.get('tasks') or 0)
        text = ''
        if self.mode == 'task':
            step = int(ASSAULT['task_per_battle'])
            if tasks < int(ASSAULT['tasks']):
                tasks = min(int(ASSAULT['tasks']), tasks + step)
                _grant(db, game, f'faction-task:{day()}:{tasks}',
                       int(ASSAULT['task_experience']), int(ASSAULT['task_gold']))
                text = (f'阵营任务完成 {tasks}/{int(ASSAULT["tasks"])} 次'
                        f'（本场击退 {step} 名来敌，折算 {step} 次）：'
                        f'经验+{ASSAULT["task_experience"]}、现金+{ASSAULT["task_gold"]}。')
            _record(db, cid, ASSAULT_STATE, dict(value, tasks=tasks))
        elif self.mode == 'land':
            phase = int(self.value.get('land_phase') or 0)
            done = sorted({int(index) for index in value.get('land_done') or ()} | {phase})
            waves = len(FACTIONS[value['faction']]['land_phases'])
            if len(done) >= waves:
                _grant(db, game, f'faction-land:{day()}', int(ASSAULT['land_experience']),
                       int(ASSAULT['land_gold']))
                _record(db, cid, ASSAULT_STATE, dict(value, land=True, land_done=done))
                text = (f'领地守住：经验+{ASSAULT["land_experience"]}、现金+{ASSAULT["land_gold"]}。')
            else:
                _record(db, cid, ASSAULT_STATE, dict(value, land_done=done))
                text = f'领地战第 {phase + 1}/{waves} 阵击退来敌，等待下一阵。'
        else:
            _grant(db, game, f'faction-boss:{day()}', int(ASSAULT['boss_experience']),
                   int(ASSAULT['boss_gold']))
            _record(db, cid, ASSAULT_STATE, dict(value, boss=True))
            text = f'击杀{FACTIONS[value["faction"]]["boss_name"]}：经验+{ASSAULT["boss_experience"]}、' \
                   f'现金+{ASSAULT["boss_gold"]}。'
        self.state['war'] = dict(advanced=True, text=text)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        info = self.state.get('war') or {}
        if not victory:
            replies.append(text_notice(f'{self.label}失败，进度保留，可以再来。'))
        elif info.get('text'):
            replies.append(text_notice(info['text']))
        else:
            replies.append(text_notice('本次进度已变化，请重新查看。'))
        return tuple(replies)


class DuelBattle(_WarBattle):
    def __init__(self, game, value, hero):
        self.value = dict(value)
        stage = int(value.get('stage') or 0)
        waves = DUEL['waves'][min(stage, len(DUEL['waves']) - 1)]
        self.label = waves[0]
        super().__init__(game, hero, waves, waves[0])

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        cid = self.leader
        value = _duel_state(db, cid)
        stage = int((value or self.value).get('stage') or 0)
        wins = int((value or self.value).get('wins') or 0)
        game = self.games[cid]
        text = ''
        if victory:
            wins += 1
            points = _points(db, cid) + int(DUEL['points_per_win'])
            _record(db, cid, POINTS_STATE, dict(points=points))
            _grant(db, game, f'duel:{day()}:{stage + 1}', int(DUEL['round_experience']),
                   int(DUEL['round_gold']))
            text = (f'{self.label}获胜：战绩+{DUEL["points_per_win"]}，'
                    f'经验+{DUEL["round_experience"]}、现金+{DUEL["round_gold"]}。')
        _record(db, cid, DUEL_STATE, dict(value or dict(day=day()), stage=stage + 1, wins=wins))
        self.state['war'] = dict(advanced=True, text=text)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        info = self.state.get('war') or {}
        if not victory:
            replies.append(text_notice(f'{self.label}失利，今日场次已记录。'))
        elif info.get('text'):
            replies.append(text_notice(info['text']))
        return tuple(replies)


# ------------------------------------------------------------------ 场景与对话入口

def scene_objects(game):
    replies = []
    scene = game.character['map_id']
    with game.progression.transaction(write=False) as db:
        value = _state(db, game.progression.cid)
    if not value:
        return ()
    for faction in FACTIONS.values():
        for npc_id, npc_name, npc_scene, point in (
                (int(faction['npc']), faction['npc_name'], int(faction['scene']), faction['point']),
                (int(faction['boss_npc']), faction['boss_name'], int(faction['boss_scene']),
                 faction['boss_point'])):
            if int(npc_id) == 1503 or npc_scene != scene:
                # 大刀帮帮主是 946 世界 NPC，场景里本来就有，不再重复下发。
                continue
            x, y = int(point[0]), int(point[1])
            replies.append(packet(1589, ['oci_npc'], [dict(
                id=npc_id, name=npc_name, title='本机活动流程', type=2052,
                class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)]))
    return tuple(replies)


def look(game, nid):
    if nid == CASHIER[1]:
        return _cashier_menu(game, nid)
    if nid == 1503:  # 大刀帮帮主（946 世界 NPC，五指山）
        return _boss_look(game, nid)
    if nid in FACTION_NPCS:
        faction = FACTION_NPCS[nid]
        with game.progression.transaction(write=False) as db:
            value = _state(db, game.progression.cid)
        if not value:
            return None
        own = value.get('faction') == faction
        return _task_menu(game, nid, faction, own)
    if nid in BOSS_NPCS:
        return _boss_look(game, nid)
    return None


def menu(game, npc, name):
    if name == '攻山夺宝':
        return _assault_menu(game, npc['npc_id'])
    if name == '比武大会':
        return _duel_menu(game, npc['npc_id'])
    raise ValueError('这项活动没有本机流程。')


def execute(game, nid, action):
    name = action['name']
    op = action.get('op')
    if op == 'close':
        return _close(game)
    if name == '攻山夺宝':
        if op == 'assault_join':
            return _assault_join(game, nid, action.get('faction'))
        if op == 'assault_travel':
            return _assault_travel(game, nid)
        if op == 'assault_help':
            return _assault_help(game, nid)
        if op == 'assault_task':
            return _assault_fight(game, nid, 'task')
        if op == 'assault_land':
            return _assault_fight(game, nid, 'land')
        if op == 'assault_boss':
            return _assault_fight(game, nid, 'boss')
    if name == '比武大会':
        if op == 'duel_fight':
            return _duel_fight(game, nid)
        if op == 'duel_points':
            return _duel_points(game, nid)
        if op == 'duel_exchange':
            return _duel_exchange(game, nid, action.get('price'))
        if op == 'duel_exchange_exp':
            return _duel_exchange_exp(game, nid)
        if op == 'duel_exchange_pending':
            return _duel_exchange_pending(game, nid, action.get('exchange_kind'))
        if op == 'duel_titles':
            return _duel_titles(game, nid)
        if op == 'duel_title':
            return _duel_claim_title(game, nid, action.get('tier'))
        if op == 'duel_jade_menu':
            return _duel_jade_menu(game, nid)
        if op == 'duel_jade':
            return _duel_claim_jade(game, nid, action.get('tier'))
        if op == 'duel_cashier':
            return _cashier_menu(game, CASHIER[1])
        if op == 'duel_menu':
            return _duel_menu(game, nid)
    if op == 'faction_menu':
        return _assault_menu(game, nid)
    raise ValueError('这项活动暂时无法处理这个操作。')
