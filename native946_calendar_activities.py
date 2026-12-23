"""周一至周日限时活动：原版领取人 → 活动场景 → 阶段战斗 → 结算。

资料与边界（详见 analysis/calendar-20261222/查证记录.md）：
  领取人/时段/门槛/流程原文  946 客户端 info_controller + 任务提示表（已由
                            native946_activity_entrances 校验并显示）
  活动场景                  946 info_scene 的场景表；传送落点取场景中心的可走格
  阵容、场次、经验与现金     官方未下发活动结算，按本机规则（经验=等级×20、
                            现金=等级×3），与副本本机口径一致，数据见
                            native946_calendar_activity_plan.json
本模块不改动原版台词、门槛和排期；缺场景或非战斗玩法的活动保持入口层说明。
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from random import Random
from secrets import token_hex
from time import time

from native946_codec import packet, text_notice
from native946_dungeon_route_plan import castable
from native946_map import load_map
from native946_role_systems import save, state
from native946_wilderness import WildBattle

ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / 'native946_calendar_activity_plan.json').read_text('utf8'))
PLANS = DATA['activities']
POLICY = DATA['policy']
KEY = 'calendar_activity_runs'
HK = timezone(timedelta(hours=8))
GUIDE_BASE = 983000
GUIDE = {name: GUIDE_BASE + index for index, name in enumerate(sorted(PLANS), 1)}
GUIDE_BY_NPC = {nid: name for name, nid in GUIDE.items()}
SCENE_ACTIVITIES = {}
for _name, _plan in PLANS.items():
    if _plan['teleport']:
        SCENE_ACTIVITIES.setdefault(int(_plan['scene']), []).append(_name)


def clock():
    """当前时间：与入口层共用同一个时区入口，便于统一替换。"""
    from native946_activity_entrances import timezone_now

    return timezone_now()


def day(now=None):
    return (now or clock()).date().isoformat()


def plan(name):
    return PLANS.get(name)


def is_supported(name):
    return name in PLANS


def entry_row(name):
    from native946_activity_entrances import entry as entrance_entry

    return entrance_entry(name)


def giver(name):
    row = entry_row(name)
    return row['givers'][0] if row and row['givers'] else None


def _scene_row(scene):
    from native946_world import INSTANCE_SCENES

    row = INSTANCE_SCENES.get(int(scene))
    if row:
        return row
    from native946_world import world

    return world().scenes.get(int(scene)) or {}


def scene_name(scene):
    return _scene_row(scene).get('scene_name') or f'场景{scene}'


def arrival(scene):
    row = _scene_row(scene)
    point = row.get('arrival')
    if point:
        return tuple(int(value) for value in point)
    width, height = int(row.get('width') or 0), int(row.get('height') or 0)
    if not width or not height:
        raise ValueError('活动场景落点缺失，暂时不能传送。')
    return load_map(int(scene)).nearest_walkable(max(1, width // 40), max(1, height // 40))


def guide_display(name):
    """场内主持 NPC 的名字/称号/造型：取计划里的同场景官方 NPC，缺省回退活动执事。"""
    row = PLANS[name].get('guide_npc')
    if not row:
        return '活动执事', '', 2052
    return row.get('name') or '活动执事', row.get('title') or '', int(row.get('shape') or 2052)


def guide_label(name):
    return guide_display(name)[0]


def guide_point(name):
    """场内主持站在副本落点旁的可走格；每个活动一人。"""
    row = PLANS[name]
    grid = load_map(int(row['scene']))
    return grid.nearest_walkable(*arrival(row['scene']))


def _defaults(now=None):
    return dict(day=day(now), runs={})


def progress(db, cid, name, now=None):
    saved = state(db, cid, KEY, {}) or {}
    if saved.get('day') != day(now):
        return None
    run = (saved.get('runs') or {}).get(name)
    if not run:
        return None
    return dict(run, activity=name)


def write_progress(db, cid, name, run, now=None):
    saved = state(db, cid, KEY, {}) or {}
    if saved.get('day') != day(now):
        saved = _defaults(now)
    runs = dict(saved.get('runs') or {})
    runs[name] = run
    save(db, cid, KEY, dict(saved, day=day(now), runs=runs))


def clear_progress(db, cid, name, now=None):
    saved = state(db, cid, KEY, {}) or {}
    runs = dict(saved.get('runs') or {})
    runs.pop(name, None)
    save(db, cid, KEY, dict(saved, day=day(now), runs=runs))


def _notice(game, text):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return text_notice(text)


def _close(game):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return game.close_npc_dialogue()


def original_text(name):
    from native946_activity_entrances import clean, schedule_text

    row = entry_row(name)
    text = clean(row['content'] or '') if row else ''
    period = schedule_text(row) if row else ''
    return '#r'.join(part for part in (name, text, period) if part)


FENGHUO_DIALOGUE = ('飞羽大人近日因为云中殿事务缠身，无暇全力应对天庭来犯之敌，'
                    '如果英雄有意前来相助，击退天庭指日可待。')


def _fenghuo_menu(game, npc, run=None):
    from native946_activity_entrances import schedule_text

    row = entry_row('烽火连城')
    text = FENGHUO_DIALOGUE
    if row:
        text += '#r' + schedule_text(row)
    if run and run.get('state') == 'entered':
        text += '#r#r当前进度：已进入英雄海，可继续前往对抗天庭来敌。'
    choices = [
        ('继续前往对抗天庭来敌' if run and run.get('state') == 'entered'
         else '请送我前往对抗天庭来敌', dict(op='join')),
        ('请送我前往对抗天庭来敌（简单难度）', dict(op='simple')),
        ('查看我的技能组合', dict(op='skills')),
        ('我想了解一下烽火连城活动', dict(op='rules', page=0)),
        ('查询队友任务完成情况', dict(op='team')),
        ('我要查看战绩排行和精彩录像', dict(op='rank')),
        ('离开', dict(op='close')),
    ]
    game.dialog_actions = [dict(kind='calendar_activity', name='烽火连城', **action)
                           for _, action in choices]
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


def menu(game, npc, name):
    from native946_activity_entrances import tracked as tracked_activities

    row = entry_row(name)
    with game.progression.transaction(write=False) as db:
        run = progress(db, game.progression.cid, name)
        tracked_now = name in tracked_activities(db, game.progression.cid)
    if name == '烽火连城':
        return _fenghuo_menu(game, npc, run)
    if run and run['state'] == 'entered' and not PLANS[name]['teleport']:
        # 没有独立场景的活动：进行中的进度直接在领取人处继续。
        return stage_menu(game, npc['npc_id'], name)
    text = original_text(name) if row else name
    choices = []
    if run and run['state'] == 'entered':
        label = '继续活动' if PLANS[name]['teleport'] else '继续本阶段'
        choices.append((label, dict(op='join')))
    else:
        choices.append(('参加活动', dict(op='join')))
    choices.extend([('了解玩法详情', dict(op='rules', page=0)),
                    ('取消跟踪' if tracked_now else '跟踪这个活动',
                     dict(op='untrack' if tracked_now else 'track')),
                    ('离开', dict(op='close'))])
    game.dialog_actions = [dict(kind='calendar_activity', name=name, **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


def stage_menu(game, nid, name):
    """活动场景执事或（无独立场景的）领取人处的阶段菜单。"""
    row = PLANS[name]
    waves = len(row['waves'])
    with game.progression.transaction(write=False) as db:
        run = progress(db, game.progression.cid, name)
    if run is None:
        return _notice(game, f'当前没有进行中的{name}，请回领取人处参加。')
    stage = int(run.get('stage') or 0)
    text = name
    choices = []
    if run['state'] == 'completed':
        text += '#r今日已完成，奖励已经领取。'
    elif stage >= waves:
        text += f'#r{stage}/{waves} 场已全部完成，可以领取活动奖励。'
        choices.append(('领取活动奖励', dict(op='claim', instance=run['instance'])))
    else:
        text += f'#r第 {stage + 1}/{waves} 场：{row["waves"][stage][0]}。'
        choices.append(('开始本阶段战斗', dict(op='fight', instance=run['instance'], stage=stage)))
    if row['teleport']:
        choices.append(('返回领取人', dict(op='leave')))
    if run['state'] == 'entered':
        choices.append(('放弃本次活动（今日不能再次参加）', dict(op='abandon', instance=run['instance'])))
    choices.append(('关闭', dict(op='close')))
    game.dialog_actions = [dict(kind='calendar_activity', name=name, **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], nid, speaker=nid)


def _teleport(game, scene):
    point = arrival(scene)
    return game.change_scene(dict(to=scene, arrival=point, id=-scene), ('calendar-activity', scene))


def begin(game, name):
    """参加或继续：校验后在活动场景生成阶段进度并传送。"""
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    row = entry_row(name)
    from native946_activity_entrances import is_open, requirement_failures

    if not is_open(row, clock()):
        from native946_activity_entrances import schedule_text

        return _notice(game, f'{name}当前未开放（{schedule_text(row)}）。')
    # 组队条件按本机规则放宽：原版要求 ≥N 人组队的活动，本机允许单人挑战，
    # 等级、帮派与时段仍按原版校验（见 analysis/calendar-20261222/查证记录.md）。
    failures = [value for value in requirement_failures(game, row)
                if '组队' not in value and value != '需单人参加']
    if failures:
        return _notice(game, f'还不能参加{name}：#r' + '#r'.join(failures))
    if game.party_service.team(game.progression.cid) is not None:
        return _notice(game, '请先退出队伍后参加。')
    snapshot = game.progression.snapshot()
    if snapshot['hp'] <= 0:
        return _notice(game, '请先恢复气血后再参加活动。')
    with game.progression.transaction() as db:
        run = progress(db, game.progression.cid, name)
        if run is None:
            run = dict(instance=token_hex(8), stage=0, state='entered', started=int(time()))
            write_progress(db, game.progression.cid, name, run)
        elif run['state'] == 'completed':
            return _notice(game, f'今日{name}已经完成并领取奖励，明天再来。')
    if PLANS[name]['teleport']:
        return _teleport(game, int(PLANS[name]['scene']))
    return game.defer_packets(lambda: stage_menu(game, game.dialog_npc, name))


def fight(game, nid, name, instance, stage):
    if game.battle or game.party_service.battles.get(game.progression.cid):
        raise ValueError('当前不能开始一场新的活动战斗。')
    row = PLANS[name]
    with game.progression.transaction(write=False) as db:
        run = progress(db, game.progression.cid, name)
        if run is None or run['instance'] != instance or int(run['stage']) != int(stage):
            raise ValueError('活动进度已经变化，请重新查看。')
        if run['state'] != 'entered':
            raise ValueError('当前进度不能开始战斗。')
        if stage >= len(row['waves']):
            raise ValueError('所有场次已经完成，请领取活动奖励。')
        hero = game.progression._snapshot(db)
    saved = {field: getattr(game, field) for field in ('battle', 'dialog_open', 'dialog_actions', 'dialog_npc')}
    from copy import deepcopy

    saved = deepcopy(saved)
    try:
        battle = CalendarActivityBattle(game, run, hero)
        replies = battle.entry(game)
    except BaseException:
        game.party_service.battles.pop(game.progression.cid, None)
        game._wild_battle = None
        for field, value in saved.items():
            setattr(game, field, value)
        raise
    game.party_service.enqueue(game, *replies)
    return ()


def _drop_roll(cid, name):
    """活动额外掉落：按配置的概率与权重，同一天同一角色结果固定。"""
    drop = PLANS[name].get('drops')
    if not drop:
        return None
    rng = Random(f'drops:{cid}:{name}:{day()}')
    if rng.randrange(100) >= int(drop['chance']):
        return None
    pool = [(int(kind), int(weight)) for kind, weight in drop['pool']]
    point = rng.randrange(sum(weight for _, weight in pool))
    for kind, weight in pool:
        if point < weight:
            return kind
        point -= weight
    return pool[-1][0]


def _drop_name(kind):
    from native946_constellations import SIGILS
    from native946_activities import RULES

    sigil = SIGILS.get(str(kind))
    if sigil:
        return (sigil.get('item') or {}).get('name') or sigil.get('name') or f'道具 {kind}'
    return RULES['item_metadata'].get(str(kind), {}).get('name') or f'道具 {kind}'


def claim(game, nid, name, instance):
    row = PLANS[name]
    waves = len(row['waves'])
    with game.progression.transaction() as db:
        run = progress(db, game.progression.cid, name)
        if run is None or run['instance'] != instance:
            raise ValueError('活动进度已经变化，请重新查看。')
        if run['state'] != 'entered' or int(run['stage']) < waves:
            raise ValueError('本活动还没有完成全部场次。')
        game.characters.settle_battle(game.character['owner'], game.progression.cid,
                                      'calendar:' + run['instance'], True,
                                      experience=row['experience'], gold=row['gold'],
                                      advance_quest=False)
        drop = _drop_roll(game.progression.cid, name)
        if drop is not None:
            from native946_temp_inventory import award

            award(db, game.progression, 'calendar-drop:' + run['instance'], {drop: 1})
        write_progress(db, game.progression.cid, name, dict(run, state='completed', claimed=int(time())))
    game.progression._cached_snapshot = None
    text = f'{name}全部{waves}场已完成：经验+{row["experience"]}、现金+{row["gold"]}。'
    if drop is not None:
        text += f'#r额外获得{_drop_name(drop)}×1。'
    if row['teleport']:
        return game.defer_packets(lambda: (_notice(game, text), *game.sync_progression(),
                                           *_return_packets(game, name)))
    return game.defer_packets(lambda: (_notice(game, text), *game.progression.item_packets(),
                                       *game.sync_progression()))


def _return_packets(game, name):
    target = giver(name)
    if target is None:
        return ()
    point = load_map(target['scene']).nearest_walkable(target['x'], target['y'])
    return game.change_scene(dict(to=target['scene'], arrival=point, id=-target['scene']),
                             ('calendar-activity-return', target['scene']))


def abandon(game, nid, name, instance):
    with game.progression.transaction() as db:
        run = progress(db, game.progression.cid, name)
        if run is None or run['instance'] != instance:
            raise ValueError('活动进度已经变化，请重新查看。')
        if run['state'] != 'entered':
            raise ValueError('当前没有可放弃的活动进度。')
        clear_progress(db, game.progression.cid, name)
        game.dialog_open = False
        game.dialog_actions = []
        game.dialog_npc = None
    text = text_notice(f'已放弃{name}，今日不能再次参加。')
    if PLANS[name]['teleport']:
        return (*_return_packets(game, name), text)
    return text


def execute(game, nid, action):
    name = action['name']
    if name not in PLANS:
        raise ValueError('这项活动没有接通本机战斗流程。')
    op = action.get('op')
    if op == 'close':
        return _close(game)
    if op == 'rules':
        return (_close(game), packet(3993, ['string'], ['dlg_newtask_panel']))
    if op == 'menu':
        return menu(game, dict(scene_id=game.character['map_id'], npc_id=nid), name)
    if op in ('track', 'untrack'):
        from native946_activity_entrances import track as track_activity
        from native946_activity_entrances import untrack as untrack_activity

        if op == 'track':
            track_activity(game, name)
        else:
            untrack_activity(game, name)
        text = f'已跟踪{name}，任务追踪会显示领取人位置。' if op == 'track' else f'已取消跟踪{name}。'
        return (_notice(game, text), *game.progression.task_packets())
    if op == 'join':
        return begin(game, name)
    if op == 'stage':
        return stage_menu(game, nid, name)
    if op == 'fight':
        return fight(game, nid, name, action.get('instance'), action.get('stage'))
    if op == 'claim':
        return claim(game, nid, name, action.get('instance'))
    if op == 'abandon':
        return abandon(game, nid, name, action.get('instance'))
    if op == 'leave':
        if not PLANS[name]['teleport']:
            raise ValueError('本活动没有独立场景。')
        return _return_packets(game, name)
    if name == '烽火连城':
        if op == 'simple':
            return _notice(game, '简单难度规则尚未查证，暂未接通，请选择常规难度。')
        if op == 'skills':
            return _notice(game, '技能组合查看功能尚未接通。')
        if op == 'team':
            return _notice(game, '队友任务完成情况查询尚未接通。')
        if op == 'rank':
            return _notice(game, '战绩排行和精彩录像尚未接通。')
    raise ValueError('这项活动暂时无法处理这个操作。')


def guide_look(game, nid):
    """活动执事的对话入口：只在对应活动场景、且进度未完成时响应。"""
    name = GUIDE_BY_NPC.get(nid)
    if name is None or not PLANS[name]['teleport']:
        return None
    scene = game.character['map_id']
    if int(PLANS[name]['scene']) != scene:
        return None
    with game.progression.transaction(write=False) as db:
        run = progress(db, game.progression.cid, name)
    if run is None:
        return None
    x, y = guide_point(name)
    if max(abs(game.character['x'] - x), abs(game.character['y'] - y)) > 12:
        raise ValueError(f'请靠近{guide_label(name)}。')
    return stage_menu(game, nid, name)


def scene_guides(game):
    """活动场景里为进行中的活动放置同场景官方主持 NPC（与副本执事同一套 1589 包）。"""
    names = SCENE_ACTIVITIES.get(game.character['map_id'])
    if not names:
        return ()
    replies = []
    with game.progression.transaction(write=False) as db:
        for name in names:
            run = progress(db, game.progression.cid, name)
            if run is None:
                continue
            x, y = guide_point(name)
            npc_name, title, shape = guide_display(name)
            replies.append(packet(1589, ['oci_npc'], [dict(
                id=GUIDE[name], name=npc_name, title=title, type=shape,
                class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)]))
    return tuple(replies)


class CalendarActivityBattle(WildBattle):
    """一场活动战斗：胜利后推进场次，全部打完后等领奖。"""

    def __init__(self, game, run, hero):
        self.run = dict(run)
        name = run['activity']
        row = PLANS[name]
        stage = int(run['stage'])
        label, units, interval = row['waves'][stage]
        templates = []
        for index, unit in enumerate(units):
            uname, shape, blows, credit = unit[:4]
            skills = unit[4] if len(unit) > 4 else ()
            attack = max(1, hero['hpmax'] // (32 if index == 0 else 48))
            stats = dict(hpmax=max(15, hero['attack'] * blows), attack=attack, defense=0,
                         mpmax=160, initiative=max(1, hero['initiative'] * 2 // 3),
                         bell_reward=credit)
            usable = castable(skills)
            if usable:
                stats.update(skills={sid: 1 for sid in usable},
                             enemy_spell_percent=60 if index == 0 else 15,
                             enemy_spell_interval=interval or 2, local_spell_damage=attack)
            elif index == 0 and interval:
                stats.update(skills={53: 1}, enemy_spell_percent=100,
                             enemy_spell_interval=interval, local_spell_damage=attack * 2)
            templates.append(dict(type=shape, name=uname, guardian_type=0,
                                  combat_stats=dict(stats)))
        zone = dict(scene_name=scene_name(row['scene']), levels=[row['level']] * 2,
                    enemies=templates, fixed_roster=True,
                    entry_notice=f'{name} 第{stage + 1}场：{label}。',
                    # 活动奖励统一在领取时发放，战斗本身不再另算野外经验。
                    level_rewards=dict(policy='限时活动结算（经验与现金在领取时一次发放）',
                                       hero=dict(level=100, experience=0),
                                       guardian=dict(level=100, experience=0),
                                       team_experience_percent_per_member=0,
                                       guardian_stunt_experience=0, school_practice=0),
                    calendar=dict(name=name, stage=stage))
        super().__init__(game, [game], zone)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        if not victory:
            self.state['calendar'] = dict(advanced=False)
            return
        cid = self.leader
        name = self.run['activity']
        run = progress(db, cid, name)
        if run is None or run['instance'] != self.run['instance']:
            self.state['calendar'] = dict(advanced=False)
            return
        if int(run['stage']) == int(self.run['stage']):
            write_progress(db, cid, name, dict(run, stage=int(self.run['stage']) + 1))
        self.state['calendar'] = dict(advanced=True, stage=int(self.run['stage']) + 1)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        info = self.state.get('calendar') or {}
        name = self.run['activity']
        waves = len(PLANS[name]['waves'])
        if not victory:
            replies.append(text_notice(f'本场没有通过，进度保留，可以再向{guide_label(name)}挑战。'))
        elif not info.get('advanced'):
            replies.append(text_notice(f'本次进度已变化，请重新与{guide_label(name)}交谈。'))
        elif info.get('stage', 0) >= waves:
            replies.append(text_notice(f'{name}全部{waves}场已通过，请领取活动奖励。'))
        else:
            replies.append(text_notice(f'第{info["stage"]}场完成，请与{guide_label(name)}交谈继续。'))
        return tuple(replies)
