"""活动日历入口层：指定 NPC、原生对话、原生条件校验和原生任务追踪。

资料全部取自 946 客户端：活动日历选择器（get_festival_info）给出每周在哪天、
几点开放；活动控制器表给出领取人、等级/组队/帮派条件与原文；专用活动配置给出
限时入口 NPC 的场景坐标。日历只说明排期，本模块不发放任何奖励、不改变任务进度，
参与条件不满足时按原版条件逐条说明。
"""
import json
import re
from datetime import datetime, time, timedelta
from pathlib import Path

from native946_codec import packet, text_notice

DATA = json.loads(Path(__file__).with_name('native946_activity_entrances_data.json').read_text('utf8'))
ENTRIES = DATA['entries']
TRACK_KEY = 'activity_tracks'
TRACE_ID_BASE = 940_000
WEEKDAY_NAMES = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
LIMIT_PATTERN = re.compile(r'等级≥(\S*?)(\d+)级')
LINK_PATTERN = re.compile(r'#c\(\d+\)#?(?:R|G)?#?u?')


def _index():
    by_npc = {}
    names_by_npc = {}
    names = sorted(ENTRIES)
    for name in names:
        for giver in ENTRIES[name]['givers']:
            key = (giver['scene'], giver['npc'])
            by_npc.setdefault(key, name)
            bucket = names_by_npc.setdefault(key, [])
            if name not in bucket:
                bucket.append(name)
    return (by_npc, {key: tuple(value) for key, value in names_by_npc.items()},
            {name: TRACE_ID_BASE + index for index, name in enumerate(names, 1)})


BY_NPC, BY_NPC_NAMES, TRACE_IDS = _index()


def entry(name):
    return ENTRIES.get(name)


def giver_of(scene, npc):
    name = BY_NPC.get((scene, npc))
    return entry(name) if name else None


def extra_npcs():
    """Place the activity givers the 946 world table does not carry.

    Only rows whose coordinates come from the client tables are placed; entries
    without coordinate evidence keep an empty giver list and stay offline.
    """
    rows = []
    for name, row in ENTRIES.items():
        for giver in row['givers']:
            if giver['kind'] != 'local':
                continue
            rows.append(dict(scene_id=giver['scene'], npc_id=giver['npc'], name=giver['name'] or name,
                             title=giver['title'] or name, x=giver['x'] * 20, y=giver['y'] * 20,
                             shape=giver['shape'] or 2421, npc_type=giver['npc_type'], head_ani=-1,
                             is_hide=0, is_aviate=0, desc=f'{name}活动入口'))
    return tuple(rows)


def clean(text):
    return LINK_PATTERN.sub('', (text or '').replace('#u', ''))


def parse_limits(limits):
    """Turn the 946 controller LimitDesc column into comparable requirements."""
    text = '；'.join(limits)
    requirement = dict(grade=None, team=None, team_exact=None, solo=False, guild=False)
    found = LIMIT_PATTERN.search(text)
    if found:
        stage, level = found.group(1), int(found.group(2))
        multiplier = {'': 0, '转': 0}.get(stage)
        if stage.endswith('转'):
            rebirth = int(stage[:-1]) if stage[:-1].isdigit() else 0
            requirement['grade'] = level + 1000 * rebirth
        elif stage == '飞升':
            requirement['grade'] = 10000 + level
        elif stage == '封圣':
            requirement['grade'] = 100000 + level
        else:
            requirement['grade'] = level
        requirement['grade_text'] = found.group(0)
    at_least = re.search(r'≥(\d+)人组队', text)
    exact = re.search(r'(\d+)人组队', text)
    if at_least:
        requirement['team'] = int(at_least.group(1))
    elif exact:
        requirement['team_exact'] = int(exact.group(1))
    requirement['solo'] = '单人；' in text and '组队' not in text.replace('单人；', '')
    requirement['guild'] = '加入帮派' in text
    return requirement


def grade_number(game):
    from native946_training import state as training_state

    snapshot = game.progression.snapshot()
    with game.progression.transaction(write=False) as db:
        stage = training_state(db, game.progression.cid)
    return snapshot['level'] + 1000 * stage['rebirth'] + 10000 * stage['ascension'] \
        + 100000 * stage['sanctification']


def requirement_failures(game, row):
    requirement = parse_limits(row['limits'])
    failures = []
    if requirement['grade'] is not None and grade_number(game) < requirement['grade']:
        failures.append(requirement['grade_text'])
    party = game.party_service
    team = party.team(game.progression.cid)
    members = len(team['members']) if team else 1
    if requirement['team'] and members < requirement['team']:
        failures.append(f'至少{requirement["team"]}人组队（当前{members}人）')
    if requirement['team_exact'] and members != requirement['team_exact']:
        failures.append(f'需要{requirement["team_exact"]}人组队（当前{members}人）')
    if requirement['solo'] and team is not None:
        failures.append('需单人参加')
    if requirement['guild']:
        from native946_guild_exchange import _membership

        with game.progression.transaction(write=False) as db:
            if not _membership(db, game.progression.cid):
                failures.append('需先加入帮派')
    return failures


def timezone_now(now=None):
    from native946_activities import ACTIVITY_TIMEZONE

    return datetime.now(ACTIVITY_TIMEZONE) if now is None else now.astimezone(ACTIVITY_TIMEZONE)


def period_windows(row):
    return [(time(minute // 60, minute % 60), time(end // 60, end % 60))
            for minute, end in (tuple(period) for period in row['periods'])]


def is_open(row, now=None):
    now = timezone_now(now)
    if now.isoweekday() not in row['weekdays']:
        return False
    clock = now.time()
    return any(start <= clock < end for start, end in period_windows(row))


def schedule_text(row):
    if row.get('schedule_label'):
        return row['schedule_label']
    days = '、'.join(WEEKDAY_NAMES[day - 1] for day in row['weekdays'])
    periods = '、'.join(f'{start:%H:%M}-{end:%H:%M}' for start, end in period_windows(row))
    return f'{days} {periods}' if days and periods else (days or periods or '原版日历未列时段')


def activity_query_rows(now=None):
    """原生 s_query_activity(4310) 的 c_query_activity(4309) 数据：当日原版活动控制器记录。"""
    weekday = timezone_now(now).isoweekday()
    rows = []
    seen = set()
    for row in ENTRIES.values():
        if weekday not in row['weekdays']:
            continue
        for controller_id in row.get('controller_ids') or ():
            controller_id = int(controller_id)
            if controller_id in seen:
                continue
            seen.add(controller_id)
            rows.append(dict(key=controller_id, value=''))
    return rows


def next_open(row, now=None):
    now = timezone_now(now)
    for offset in range(0, 15):
        day = now + timedelta(days=offset)
        if day.isoweekday() not in row['weekdays']:
            continue
        for start, end in period_windows(row):
            moment = datetime.combine(day.date(), start, now.tzinfo)
            if moment > now:
                return moment
    return None


def status_text(row, now=None):
    now = timezone_now(now)
    if is_open(row, now):
        end = max(end for start, end in period_windows(row) if start <= now.time() < end)
        return f'正在进行，{end:%H:%M}结束。'
    moment = next_open(row, now)
    if moment is None:
        return '原版日历未列下一次开放时间。'
    if moment.date() == now.date():
        return f'今日 {moment:%H:%M} 开放。'
    return f'下一次 {moment:%m-%d %H:%M} 开放。'


def tracked(db, cid):
    from native946_role_systems import day, state

    saved = state(db, cid, TRACK_KEY, {})
    return list(saved.get('names', ())) if saved.get('day') == day() else []


def track(game, name):
    from native946_role_systems import day, save

    with game.progression.transaction() as db:
        names = tracked(db, game.progression.cid)
        names = [value for value in names if value != name]
        if len(names) >= 6:
            raise ValueError('任务追踪最多同时跟踪 6 个活动，请先取消一个。')
        names.append(name)
        save(db, game.progression.cid, TRACK_KEY, dict(day=day(), names=names))


def untrack(game, name):
    from native946_role_systems import day, save

    with game.progression.transaction() as db:
        names = [value for value in tracked(db, game.progression.cid) if value != name]
        save(db, game.progression.cid, TRACK_KEY, dict(day=day(), names=names))


def append_records(progression, snapshot, trace, listing):
    """Task-trace rows for the activities the player chose to follow."""
    with progression.transaction(write=False) as db:
        names = tracked(db, progression.cid)
    for name in names:
        row = entry(name)
        if row is None or not row['givers']:
            continue
        giver = row['givers'][0]
        text = clean(row['trace']) or f'前往寻找{giver["name"] or name}'
        trace.append(dict(id=TRACE_IDS[name], title=name, txt=text, scene=giver['scene'],
                          x=giver['x'], y=giver['y'], tracetime=0))
        listing.setdefault('其他', {})[TRACE_IDS[name]] = dict(
            n=name, t=text, d=f'{name}：{schedule_text(row)}', tr=1, scene_id=giver['scene'],
            x=giver['x'], y=giver['y'], npc_id=giver['npc'], auto_path=1)


def rules_pages(row):
    pages = []
    head = clean(row['content'])
    if head:
        pages.append(head)
    if row['limits']:
        pages.append('#r'.join(row['limits']))
    if schedule_text(row):
        pages.append(schedule_text(row))
    if row['controller_windows']:
        windows = '、'.join(f'{start}-{end}' for start, end in row['controller_windows'])
        pages.append(windows)
    if row['trace']:
        pages.append(clean(row['trace']))
    return pages


TIANZHU_HELP = (
    '帮助灵吉菩萨守卫天竺。#r'
    '★活动时间：每天12:00~14:00和21:00~23:00 每次最多开放2场战斗#r'
    '★等级达到80级，推荐3人组队参与活动#r'
    '★活动流程：来犯的敌人主要分为两类：（1）移动的先锋战队（点击进入战斗）。'
    '（2）固定位置的强袭军（靠近自动触发战斗）。#r'
    '★参与活动击杀不同种类的怪物会消耗不同的高额点数，每日最多可使用200点高额点数、'
    '每周最多可使用1000点高额点数#r'
    '★场景分为上路、中路、下路，在小队最优分路战斗可以获得最高的经验奖励。'
)


def _tianzhu_menu(game, npc):
    row = ENTRIES['天竺突围战']
    text = ('金乌率领天庭大军包围了天竺国，意图阻止无时镜的异像传播开来，城中百姓命悬一线，'
            '情况万分紧急。请少侠助我们守卫天竺，粉碎敌人的攻势！#r'
            + schedule_text(row))
    choices = [
        ('快送我到前方战线吧', dict(op='tianzhu_enter')),
        ('了解一下天竺突围任务的细节', dict(op='tianzhu_help')),
        ('看看队友参与的进度', dict(op='tianzhu_team')),
        ('我想查看本月战绩排行', dict(op='tianzhu_rank')),
        ('点错啦，谢谢', dict(op='close')),
    ]
    game.dialog_actions = [dict(kind='activity_entrance', name='天竺突围战', **action)
                           for _, action in choices]
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


def _tianzhu_action(game, npc, op):
    if op == 'close':
        return game.close_npc_dialogue()
    if op == 'tianzhu_help':
        game.dialog_actions = [dict(kind='activity_entrance', name='天竺突围战',
                                    op='tianzhu_back')]
        return game.menu(TIANZHU_HELP, ['返回'], npc['npc_id'], speaker=npc['npc_id'])
    if op == 'tianzhu_back':
        return _tianzhu_menu(game, npc)
    if op == 'tianzhu_enter':
        return _notice(game, '天竺突围战战场与结算规则尚待查证，目前只开放入口对话与帮助说明。')
    if op == 'tianzhu_team':
        return _notice(game, '队友参与进度尚未接通。')
    if op == 'tianzhu_rank':
        return _notice(game, '本月战绩排行尚未接通。')
    raise ValueError('这项活动暂时无法处理这个操作。')


def menu(game, npc):
    names = BY_NPC_NAMES.get((npc['scene_id'], npc['npc_id']))
    if not names:
        return None
    preferred = [name for name in names if not ENTRIES[name].get('supplemental')]
    if preferred:
        return _menu_for_name(game, npc, preferred[0])
    if len(names) > 1:
        return _choose_menu(game, npc, names)
    return _menu_for_name(game, npc, names[0])


def _choose_menu(game, npc, names):
    """同一静态 NPC 对应多项活动时，先在原生 1025 窗口中列出可选活动。"""
    choices = [(name, dict(op='open', name=name)) for name in names]
    choices.append(('离开', dict(op='close', name=names[0])))
    game.dialog_actions = [dict(kind='activity_entrance', **action)
                           for _, action in choices]
    return game.menu('请选择要查看的活动：', [label for label, _ in choices],
                     npc['npc_id'], speaker=npc['npc_id'])


def _menu_for_name(game, npc, name):
    if name == '天竺突围战':
        return _tianzhu_menu(game, npc)
    if name == '宝象国降妖':
        from native946_baoxiang import menu as baoxiang_menu

        return baoxiang_menu(game, npc)
    if name == '九重幻境':
        from native946_jiuchong import menu as jiuchong_menu

        return jiuchong_menu(game, npc)
    if name == '云阶秘藏':
        from native946_yunjie import menu as yunjie_menu

        return yunjie_menu(game, npc)
    from native946_calendar_events import NAMES as EVENT_NAMES, menu as event_menu

    if name in EVENT_NAMES:
        return event_menu(game, npc, name)
    from native946_faction_war import NAMES as WAR_NAMES, menu as war_menu

    if name in WAR_NAMES:
        return war_menu(game, npc, name)
    from native946_calendar_activities import PLANS as CALENDAR_PLANS, menu as calendar_menu

    if name in CALENDAR_PLANS:
        return calendar_menu(game, npc, name)
    row = ENTRIES[name]
    base = _base_config(name)
    if row.get('supplemental'):
        return _supplemental_menu(game, npc, row, base)
    text = (clean(row['content']) or name) + '#r' + schedule_text(row)
    tracked_now = False
    with game.progression.transaction(write=False) as db:
        tracked_now = name in tracked(db, game.progression.cid)
    join_label = base.get('NpcMenu1') or '我要参加'
    rules_label = base.get('NpcMenu2') or '了解玩法详情'
    choices = [(join_label, dict(op='join')), (rules_label, dict(op='rules', page=0)),
               ('取消跟踪' if tracked_now else '跟踪这个活动', dict(op='untrack' if tracked_now else 'track')),
               ('离开', dict(op='close'))]
    game.dialog_actions = [dict(kind='activity_entrance', name=name, **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


BASE_MENU_PATTERN = re.compile(r'^(?:SignNpcMenu|NpcMenu|EnterNpcMenu)(\d+)$')
BASE_CLOSE_WORDS = ('告辞', '溜了', '暂时', '稍后', '考虑', '谢谢', '离开', '无心')
BASE_HELP_WORDS = ('详情', '了解', '介绍', '说明')


def _base_menu_items(base):
    items = []
    for key, label in base.items():
        found = BASE_MENU_PATTERN.match(key)
        if found and isinstance(label, str) and label.strip():
            items.append((int(found.group(1)), key, label.strip()))
    return [(key, label) for _, key, label in sorted(items)]


def _base_menu_op(index, label):
    if any(word in label for word in BASE_CLOSE_WORDS):
        return 'close'
    if any(word in label for word in BASE_HELP_WORDS):
        return 'rules'
    return 'join' if index == 1 else 'unsupported'


def _base_special_op(name, index, label):
    if any(word in label for word in BASE_CLOSE_WORDS):
        return 'close'
    if any(word in label for word in BASE_HELP_WORDS):
        return 'rules'
    if name == '玄天幻境':
        if label == '进入幻境':
            return 'mijing_readiness'
        if label == '打开积分商店':
            return 'mijing_shop'
    if name == '轮回炼狱' and index == 1:
        return 'tower_readiness'
    return _base_menu_op(index, label)


def _supplemental_menu(game, npc, row, base):
    """950 客户端有 BaseConfig 原文时逐字采用其对话正文、按钮文案与顺序。"""
    name = row['name']
    head = clean(base.get('SignNpcHeadMsg') or '')
    if head:
        text = head
    elif row.get('talk'):
        text = clean(row['talk'])
    else:
        parts = [clean(row.get('content') or name), schedule_text(row)]
        text = '#r'.join(value for value in parts if value)
    items = _base_menu_items(base)
    if items:
        choices = []
        for index, (key, label) in enumerate(items, 1):
            op = _base_special_op(name, index, label)
            if op == 'rules':
                choices.append((label, dict(op='rules', page=0)))
            elif op == 'close':
                choices.append((label, dict(op='close')))
            elif op in ('join', 'mijing_readiness', 'mijing_shop', 'tower_readiness'):
                choices.append((label, dict(op=op)))
            else:
                choices.append((label, dict(op='unsupported', label=label)))
    else:
        tracked_now = False
        with game.progression.transaction(write=False) as db:
            tracked_now = name in tracked(db, game.progression.cid)
        join_label = base.get('NpcMenu1') or '我要参加'
        rules_label = base.get('NpcMenu2') or '了解玩法详情'
        choices = [(join_label, dict(op='join')), (rules_label, dict(op='rules', page=0)),
                   ('取消跟踪' if tracked_now else '跟踪这个活动',
                    dict(op='untrack' if tracked_now else 'track')),
                   ('离开', dict(op='close'))]
    game.dialog_actions = [dict(kind='activity_entrance', name=name, **action)
                           for _, action in choices]
    return game.menu(text, [label for label, _ in choices],
                     npc['npc_id'], speaker=npc['npc_id'])


def _native_notice(game, npc, name, text):
    choices = [('返回', dict(op='menu')), ('离开', dict(op='close'))]
    game.dialog_actions = [dict(kind='activity_entrance', name=name, **action)
                           for _, action in choices]
    return game.menu(text, [label for label, _ in choices],
                     npc['npc_id'], speaker=npc['npc_id'])


def _supplemental_pages(row, base):
    help_text = base.get('SignNpcHelp') or base.get('InfoMsg')
    if isinstance(help_text, str) and help_text.strip():
        return [clean(help_text)]
    return rules_pages(row)


def base_config_menu(game, npc):
    """950 客户端有原生 BaseConfig 对话的活动，在真实接引人处优先显示 950 原生窗口。"""
    for name in BY_NPC_NAMES.get((npc['scene_id'], npc['npc_id']), ()):
        row = ENTRIES.get(name)
        if not row or not row.get('supplemental'):
            continue
        base = _base_config(name)
        if _base_menu_items(base) or clean(base.get('SignNpcHeadMsg') or ''):
            return _supplemental_menu(game, npc, row, base)
    return None


def _base_config(name):
    from native946_activities import RULES

    special = RULES['special'].get(name)
    if isinstance(special, dict) and isinstance(special.get('BaseConfig'), dict):
        return special['BaseConfig']
    return {}


def _giver(row):
    return row['givers'][0] if row['givers'] else None


def _giver_for(row, npc):
    key = (npc['scene_id'], npc['npc_id'])
    for giver in row['givers']:
        if (giver['scene'], giver['npc']) == key:
            return giver
    return None


def _notice(game, text):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return text_notice(text)


def _result_notice(game, npc, row, text):
    if npc is not None and row.get('supplemental'):
        return _native_notice(game, npc, row['name'], text)
    return _notice(game, text)


def execute(game, npc, action):
    row = ENTRIES.get(action['name'])
    if row is None:
        raise ValueError('没有这项活动入口。')
    if row['name'] == '天竺突围战':
        return _tianzhu_action(game, npc, action['op'])
    giver = _giver_for(row, npc) if npc is not None else _giver(row)
    if row['givers'] and giver is None:
        raise ValueError('请找对应的活动领取人办理。')
    op = action['op']
    if op == 'open':
        return _menu_for_name(game, npc, row['name'])
    if op == 'close':
        return game.close_npc_dialogue()
    if op == 'unsupported':
        if row.get('supplemental'):
            return _native_notice(game, npc, row['name'],
                                  f'{action.get("label") or "该操作"}：该活动分支尚未接通，任务与奖励均未改变。')
        raise ValueError('此活动操作尚未接通，任务与奖励均未改变。')
    if op == 'track':
        if not giver:
            raise ValueError('这项活动没有登记领取人，暂不能跟踪。')
        track(game, row['name'])
        return (_result_notice(game, npc, row,
                               f'已跟踪{row["name"]}，任务追踪会显示领取人位置。'),
                *game.progression.task_packets())
    if op == 'untrack':
        untrack(game, row['name'])
        return (_result_notice(game, npc, row, f'已取消跟踪{row["name"]}。'),
                *game.progression.task_packets())
    if op == 'rules':
        base = _base_config(row['name'])
        pages = (_supplemental_pages(row, base) if row.get('supplemental')
                 else rules_pages(row))
        page = action.get('page', 0)
        if type(page) is not int or not 0 <= page < len(pages):
            raise ValueError('活动说明页码无效。')
        choices = [('下一页', dict(op='rules', page=page + 1))] if page + 1 < len(pages) else []
        choices.append(('返回', dict(op='menu')))
        if row.get('supplemental'):
            choices.append(('离开', dict(op='close')))
            heading = '' if len(pages) == 1 else f'{row["name"]}（{page + 1}/{len(pages)}）#r'
            message = heading + pages[page]
        else:
            message = f'{row["name"]}：原版资料 {page + 1}/{len(pages)}#r' + pages[page]
        game.dialog_actions = [dict(kind='activity_entrance', name=row['name'], **value) for _, value in choices]
        return game.menu(message, [label for label, _ in choices],
                         npc['npc_id'] if npc is not None else (giver['npc'] if giver else 0),
                         speaker=npc['npc_id'] if npc is not None else None)
    if op in ('tower_readiness', 'mijing_readiness', 'mijing_shop'):
        from native946_activities import Activities

        service = Activities(game)
        if op == 'tower_readiness' and row['name'] == '轮回炼狱':
            return service.tower_readiness(npc['npc_id'])
        if op == 'mijing_readiness' and row['name'] == '玄天幻境':
            return service.mijing_readiness(npc['npc_id'])
        if op == 'mijing_shop' and row['name'] == '玄天幻境':
            return service.mijing_score_shop()
        raise ValueError('该活动按钮尚未接通。')
    if op == 'menu':
        return menu(game, npc if npc is not None else
                    dict(scene_id=giver['scene'], npc_id=giver['npc']))
    if op == 'join':
        return _join(game, row, npc)
    raise ValueError('此活动操作尚未接通，任务与奖励均未改变。')


def _join(game, row, npc=None):
    name = row['name']
    giver = _giver_for(row, npc) if npc is not None else _giver(row)
    if giver is None:
        return _result_notice(game, npc, row,
                              f'{name}由活动自行刷新，当前没有固定领取人。'
                              f'#r{schedule_text(row)}')
    if not is_open(row):
        return _result_notice(game, npc, row,
                              f'{name}当前未开放（{schedule_text(row)}）。')
    if row.get('supplemental'):
        return _native_notice(game, npc, name,
                              f'{name}活动玩法尚未接通，任务与奖励均未改变。')
    failures = requirement_failures(game, row)
    if failures:
        return _result_notice(game, npc, row,
                              f'还不能参加{name}：#r' + '#r'.join(failures))
    if name == '宝象国降妖':
        from native946_baoxiang import begin

        return begin(game)
    if name == '九重幻境':
        from native946_jiuchong import begin_boss

        return begin_boss(game)
    if name == '云阶秘藏':
        from native946_yunjie import begin_floor

        return begin_floor(game)
    return _result_notice(game, npc, row,
                          f'{name}的参与条件已满足（{schedule_text(row)}）。'
                          f'#r该活动尚未接通，任务与奖励均未改变。')
