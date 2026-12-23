"""云阶秘藏：原生领取对话、三十阶巡逻/首领战斗、固定宝箱与掷骰分宝。

数据来源（详见 analysis/yunjie-20261222/查证记录.md）：
  领取人/菜单/门槛  info 活动专用 BaseConfig（946 原生：NpcMenu1-3、GradeLimit 80、TeamLimit 5、
                    RewardLimit 20、BoxLimit 3、BossLimit 6、RewardLimitHint、BoxLimitHint）
  三十阶与概率      SceneConfig（每阶 SceneId、BoxType、BossIndex/BoxIndex、Desc 概率档）
  宝箱内容          RewardConfig（BoxType 1-4 共 56 档，每档固定道具）
  首领/固定宝箱奖励 BossIndex 61/62/124-127 与 BoxIndex 63-65 指向的表不在客户端配置中，
                    本机按该阶可出现的最高 BoxType 从 RewardConfig 取一件（本机规则）。
  玩法说明          BaseConfig Rule / InfoMsg：第7、14、21阶固定宝箱，第5、10、15、20、25、30阶首领，
                    每队最多20次宝箱奖励，开启宝箱后队员掷骰子点数最大者获得。
  战斗阵容          946 物种表的天兵天将等旧世妖兽；官方未公布云阶守卫/首领阵容，按本机规则组阵。
  场景              8684-8713 与准备场景 8714 不在客户端地图归档中，本机在长安云阶使者处直接挑战。
"""
from random import Random
from datetime import datetime, time, timedelta
from time import time as stamp

from native946_activities import ACTIVITY_TIMEZONE, RULES
from native946_codec import packet, screen_notice, text_notice
from native946_role_systems import save, state
from native946_wilderness import WildBattle, enter_shared_battle
from native946_world import EVENT_ROTATION_START

NAME = '云阶秘藏'
SPECIAL = RULES['special'][NAME]
BASE = SPECIAL['BaseConfig']
SCENES = SPECIAL['SceneConfig']
REWARDS = SPECIAL['RewardConfig']
KEY = 'yunjie_micang'
GIVER = (int(BASE['NpcSceneId']), 8_950_002)
GRADE = int(BASE['GradeLimit'])
TEAM = int(BASE['TeamLimit'])
BOX_LIMIT = int(BASE['RewardLimit'])
FIXED_LIMIT = int(BASE['BoxLimit'])
BOSS_LIMIT = int(BASE['BossLimit'])
MAX_FLOOR = len(SCENES)
BOSS_FLOORS = (5, 10, 15, 20, 25, 30)
FIXED_FLOORS = (7, 14, 21)
OPEN_START = time(14, 30)
OPEN_END = time(16, 30)
SCHEDULE_TEXT = '周日 14:30-16:30（每两周一次）'
# SceneConfig Desc 的概率档（本机规则：官方只给档名，没有百分比）。
BOX_CHANCES = {'一般': 30, '普通': 40, '较高': 50, '高': 60}
# 本机规则：946 物种表里按云阶层级选用的旧世妖兽。
PATROLS = (('天兵', 2067), ('天将', 2068), ('巨灵神', 2066), ('仙鹤', 2052), ('金甲夜叉', 3131))
BOSSES = (('麒麟', 3160), ('凤凰', 3161), ('玄武', 2129), ('灵娲', 3136), ('天狼', 3196), ('青冥妖', 3177))
REWARDS_BY_TYPE = {kind: [row for row in REWARDS if int(row['BoxType']) == kind] for kind in (1, 2, 3, 4)}


def active_sunday(now=None):
    """946 日历把云阶排在每两周一次的周日（与限时入口同一轮换）。"""
    day = (now or datetime.now(ACTIVITY_TIMEZONE)).date()
    for offset in range(14):
        candidate = day - timedelta(days=offset)
        if candidate.isoweekday() == 7 and (candidate - EVENT_ROTATION_START).days % 14 == 8:
            return candidate
    return day


def cycle_start(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    return datetime.combine(active_sunday(now), time(0, 0), ACTIVITY_TIMEZONE)


def cycle_key(now=None):
    return cycle_start(now).date().isoformat()


def is_open(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    return (now.isoweekday() == 7
            and (now.date() - EVENT_ROTATION_START).days % 14 == 8
            and OPEN_START <= now.time() < OPEN_END)


def status_text(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    if is_open(now):
        return f'正在进行，{OPEN_END:%H:%M}结束。'
    if now.isoweekday() == 7 and now.time() < OPEN_START \
            and (now.date() - EVENT_ROTATION_START).days % 14 == 8:
        return f'今日 {OPEN_START:%H:%M} 开放（{SCHEDULE_TEXT}）。'
    return f'{SCHEDULE_TEXT}开放，具体日期以946活动日历为准。'


def _defaults():
    return dict(cycle='', floor=1, boxes=0, boss_wins=0, fixed=[], team=[],
                updated=0, battles=0, completed=0)


def progress(db, cid, now=None):
    saved = dict(_defaults())
    saved.update(state(db, cid, KEY, {}) or {})
    if saved.get('cycle') != cycle_key(now):
        fresh = _defaults()
        fresh['cycle'] = cycle_key(now)
        return fresh
    saved['fixed'] = [int(value) for value in saved.get('fixed') or ()]
    saved['team'] = [int(value) for value in saved.get('team') or ()]
    return saved


def _write(db, cid, value):
    save(db, cid, KEY, value)


def grade_number(game):
    from native946_training import state as training_state

    snapshot = game.progression.snapshot()
    with game.progression.transaction(write=False) as db:
        stage = training_state(db, game.progression.cid)
    return (snapshot['level'] + 1000 * stage['rebirth'] + 10000 * stage['ascension']
            + 100000 * stage['sanctification'])


def floor_config(floor):
    return SCENES[floor - 1]


def is_boss_floor(floor):
    return floor in BOSS_FLOORS


def box_chance(floor):
    desc = floor_config(floor).get('Desc') or ''
    category = desc.rsplit('#G', 1)[-1].split('#')[0].strip()
    return BOX_CHANCES.get(category, 40)


def box_types(floor):
    return [int(value) for value in floor_config(floor).get('BoxType') or (1,)]


def team_readiness(game):
    party = game.party_service
    team = party.team(game.progression.cid)
    games = party.participants(game)
    problems = []
    if not is_open():
        problems.append('当前不在活动时间（' + SCHEDULE_TEXT + '）。')
    if grade_number(game) < GRADE:
        problems.append(f'等级需达到{GRADE}级。')
    members = len(team['members']) if team else 1
    if members < TEAM:
        problems.append(f'至少{TEAM}人组队（当前{members}人）。')
    if len(games) < TEAM:
        problems.append(f'至少{TEAM}名队员在场且在同一位置（当前{len(games)}人）。')
    return games, problems


def _close(game):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None


def _notice(game, text):
    _close(game)
    return text_notice(text)


def _bind_team(value, games):
    cids = sorted(game.progression.cid for game in games)
    if value.get('team'):
        if sorted(int(cid) for cid in value['team']) != cids:
            raise ValueError('本次云阶秘藏已绑定队伍，当日不能调整队员。')
    else:
        value['team'] = cids
    return value


def begin_floor(game):
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    games, problems = team_readiness(game)
    if problems:
        return _notice(game, '#r'.join(problems))
    leader = game.progression.cid
    team = game.party_service.team(leader)
    if not team or team['leader_id'] != leader:
        return _notice(game, '云阶秘藏由队长前往云阶使者处领取并带队攀登。')
    with game.progression.transaction(write=False) as db:
        value = progress(db, leader)
        floor = int(value['floor'])
        mismatched = [member.character['name'] for member in games
                      if int(progress(db, member.progression.cid)['floor']) != floor]
    if mismatched:
        return _notice(game, '队伍成员进度不一致：' + '、'.join(mismatched) +
                       '。本次云阶已绑定队伍，请由队长统一带队。')
    if floor > MAX_FLOOR:
        return _notice(game, '本周云阶三十阶已经登顶。')
    now = stamp()
    with game.progression.transaction() as db:
        for member in games:
            item = progress(db, member.progression.cid)
            _bind_team(item, games)
            item['updated'] = now
            _write(db, member.progression.cid, item)
    zone = floor_zone(games, floor)
    _close(game)
    return game.defer_packets(lambda: enter_shared_battle(
        games, lambda: YunjieBattle(game, games, zone)))


def open_fixed_box(game):
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    games, problems = team_readiness(game)
    if problems:
        return _notice(game, '#r'.join(problems))
    leader = game.progression.cid
    team = game.party_service.team(leader)
    if not team or team['leader_id'] != leader:
        return _notice(game, '固定宝箱同样由队长带队开启。')
    with game.progression.transaction(write=False) as db:
        value = progress(db, leader)
        floor = int(value['floor'])
        boxes = int(value['boxes'])
        opened = list(value['fixed'])
    if floor not in FIXED_FLOORS:
        raise ValueError(f'第{floor}阶没有固定宝箱。')
    if floor in opened:
        raise ValueError('这一阶的固定宝箱已经开启。')
    if boxes >= BOX_LIMIT:
        return _notice(game, BASE['RewardLimitHint'])
    with game.progression.transaction() as db:
        outcome = _open_box(db, games, floor, kind='fixed',
                            rng=Random(f'yunjie-fixed:{cycle_key()}:{leader}:{floor}'))
        for member in games:
            item = progress(db, member.progression.cid)
            if floor not in item['fixed']:
                item['fixed'] = sorted({*item['fixed'], floor})
            item['updated'] = stamp()
            _write(db, member.progression.cid, item)
    _close(game)
    return screen_notice(outcome['message'], optimize_display=True)


def _box_item(rng, floor, kind):
    allowed = box_types(floor)
    box_type = max(allowed) if kind in ('boss', 'fixed') else rng.choice(allowed)
    rows = REWARDS_BY_TYPE.get(box_type) or REWARDS_BY_TYPE[1]
    return int(rng.choice(rows)['ItemType'])


def _open_box(db, games, floor, kind, rng):
    """队伍开启一个宝箱：队员掷骰子，点数最大者获得该阶宝箱道具。"""
    games = list(games)
    by_cid = {game.progression.cid: game for game in games}
    rolls = {cid: rng.randint(1, 100) for cid in sorted(by_cid)}
    winner = max(sorted(rolls), key=lambda cid: rolls[cid])
    item = _box_item(rng, floor, kind)
    leader = min(rolls)
    origin = f'yunjie-box:{cycle_key()}:{leader}:{int(progress(db, leader)["boxes"]) + 1}'
    from native946_temp_inventory import award

    award(db, by_cid[winner].progression, origin, {item: 1})
    for game in games:
        value = progress(db, game.progression.cid)
        value['boxes'] = int(value['boxes']) + 1
        _write(db, game.progression.cid, value)
    parts = '、'.join(f'{by_cid[cid].character["name"]}{rolls[cid]}点' for cid in sorted(rolls))
    winner_name = by_cid[winner].character['name']
    text = (f'开启第{floor}阶宝箱：{parts}。'
            f'#r#G{winner_name}#n点数最高，获得{rules_name(item)}。'
            f'#r本周宝箱奖励{int(progress(db, leader)["boxes"])}/{BOX_LIMIT}。')
    return dict(winner=winner, item=item, rolls=rolls, message=text)


def rules_name(kind):
    return RULES['item_metadata'].get(str(kind), {}).get('name') or f'奖励编号 {kind}'


def _stats(level):
    from native946_wilderness import POLICY

    scale = POLICY['npc_stats']
    return dict(hpmax=scale['hp_base'] + level * scale['hp_per_level'],
                mpmax=scale['mp_base'] + level * scale['mp_per_level'],
                attack=scale['attack_base'] + level * scale['attack_per_level'],
                initiative=scale['speed_base'] + level * scale['speed_per_level'],
                defense=level // 5)


def level_rewards():
    return dict(policy='云阶秘藏本机战斗奖励（官方未公布数值，按野外每级经验口径）',
                hero=dict(level=100, experience=25_000),
                guardian=dict(level=100, experience=27_000),
                team_experience_percent_per_member=5,
                guardian_stunt_experience=5_400, school_practice=0)


def floor_zone(games, floor):
    level = 80 + floor * 3
    if is_boss_floor(floor):
        index = BOSS_FLOORS.index(floor)
        name, kind = BOSSES[index]
        enemies = [dict(name=f'云阶首领·{name}', type=kind, guardian_type=0,
                        combat_stats=_stats(level + 5))]
        enemies.extend(dict(name=name, type=kind, guardian_type=0) for name, kind in PATROLS[:4])
        return dict(scene_name='云阶秘藏', battle_title=f'{NAME} 第{floor}阶首领',
                    entry_notice=f'第{floor}阶云阶首领{name}现身，击败后可获得首领守护的宝箱！',
                    levels=[level + 5, level + 5], enemies=enemies, fixed_roster=True,
                    level_rewards=level_rewards(), yunjie=dict(mode='boss', floor=floor))
    enemies = [dict(name=name, type=kind, guardian_type=0) for name, kind in PATROLS[:4]]
    return dict(scene_name='云阶秘藏', battle_title=f'{NAME} 第{floor}阶',
                entry_notice=f'第{floor}阶巡逻守卫拦住了去路，击败后有概率获得宝箱。',
                levels=[level, level], enemies=enemies, fixed_roster=True,
                level_rewards=level_rewards(), yunjie=dict(mode='patrol', floor=floor))


def _record_floor(db, battle, victory):
    info = battle.zone['yunjie']
    floor = int(info['floor'])
    games = list(battle.games.values())
    leader = battle.leader
    now = stamp()
    messages = {}
    outcome = None
    if victory:
        with_box = info['mode'] == 'boss'
        if not with_box:
            rng = Random(f'{battle.id}:box')
            with_box = rng.randint(1, 100) <= box_chance(floor)
        value = progress(db, leader)
        if with_box and int(value['boxes']) < BOX_LIMIT:
            outcome = _open_box(db, games, floor, kind=info['mode'],
                                rng=Random(f'{battle.id}:roll'))
        elif with_box:
            outcome = dict(message=BASE['RewardLimitHint'])
    for game in games:
        cid = game.progression.cid
        value = progress(db, cid)
        if victory and int(value['floor']) == floor:
            value['floor'] = floor + 1
            if info['mode'] == 'boss':
                value['boss_wins'] = int(value['boss_wins']) + 1
            if value['floor'] > MAX_FLOOR:
                value['completed'] = 1
        value['battles'] = int(value.get('battles') or 0) + 1
        value['updated'] = now
        _write(db, cid, value)
        if victory:
            text = f'通过第{floor}阶，进入第{min(value["floor"], MAX_FLOOR)}阶。'
            if outcome:
                text += '#r' + outcome['message']
            messages[cid] = text
    return dict(messages=messages, victory=bool(victory))


class YunjieBattle(WildBattle):
    """一阶巡逻守卫或首领：胜利后推进阶层并按概率/固定规则开启宝箱。"""

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        self.state['yunjie'] = _record_floor(db, self, victory)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        message = (self.state.get('yunjie') or {}).get('messages', {}).get(cid)
        if message:
            replies.append(text_notice(message))
        return tuple(replies)


def help_pages(game=None):
    from native946_activity_entrances import clean

    pages = []
    for key in ('InfoMsg', 'Rule'):
        text = clean(BASE.get(key))
        if text:
            pages.append(text)
    lines = []
    for floor in (5, 10, 15, 20, 25, 30):
        lines.append(f'第{floor}阶：云阶首领（宝箱类型 {"/".join(map(str, box_types(floor)))}）')
    for floor in FIXED_FLOORS:
        lines.append(f'第{floor}阶：固定宝箱（宝箱类型 {"/".join(map(str, box_types(floor)))}）')
    pages.append('946 原版阶层设置#r' + '#r'.join(lines))
    preview = []
    for kind in (1, 2, 3, 4):
        items = '、'.join(dict.fromkeys(rules_name(row['ItemType']) for row in REWARDS_BY_TYPE[kind]))
        preview.append(f'第{kind}类宝箱：{items}')
    pages.append('946 原版宝箱内容预览#r' + '#r'.join(preview))
    if game is not None:
        with game.progression.transaction(write=False) as db:
            value = progress(db, game.progression.cid)
        pages.append(f'本机进度：#r当前第{min(int(value["floor"]), MAX_FLOOR)}阶，'
                     f'本周宝箱奖励{value["boxes"]}/{BOX_LIMIT}，'
                     f'已开启固定宝箱{len(value["fixed"])}/{FIXED_LIMIT}。')
    pages.append('本机说明：#r8684-8714 场景不在当前客户端地图归档中，本机在长安向云阶使者直接挑战。'
                 '#r首领宝箱与固定宝箱的官方奖励表（BossIndex/BoxIndex）未随客户端下发，'
                 '按该阶可出现的最高宝箱类型从 RewardConfig 取一件。'
                 '#r击败巡逻守卫的宝箱概率按原版档名折算为 '
                 + '/'.join(f'{name}{value}%' for name, value in BOX_CHANCES.items()) + '。')
    return pages


def menu(game, npc):
    choices = [(BASE['NpcMenu1'], dict(op='join')),
               (BASE['NpcMenu2'], dict(op='help', page=0)),
               (BASE['NpcMenu3'], dict(op='close'))]
    game.dialog_actions = [dict(kind='yunjie', **action) for _, action in choices]
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    text = (clean(BASE['NpcHeadMsg']) + '#r' + status_text() +
            f'#r当前第{min(int(value["floor"]), MAX_FLOOR)}阶，'
            f'本周宝箱奖励{value["boxes"]}/{BOX_LIMIT}。')
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


def challenge_menu(game, nid):
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    floor = int(value['floor'])
    if floor > MAX_FLOOR:
        return _notice(game, '本周云阶三十阶已经登顶，' + BASE['EndAnnounce'].replace('#Y', '').replace('#101', ''))
    boss = is_boss_floor(floor)
    text = (f'当前第{floor}阶（{floor_config(floor).get("Name", "")}），'
            f'本周宝箱奖励{value["boxes"]}/{BOX_LIMIT}。'
            f'#r{floor_config(floor).get("Desc", "")}')
    choices = [('挑战本阶云阶首领' if boss else '挑战本阶巡逻守卫', dict(op='fight'))]
    if floor in FIXED_FLOORS and floor not in value['fixed']:
        choices.append(('开启本阶固定宝箱', dict(op='fixed')))
    choices.append(('返回', dict(op='menu')))
    game.dialog_actions = [dict(kind='yunjie', **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], nid, speaker=nid)


def execute(game, nid, action):
    op = action['op']
    if op == 'close':
        return game.close_npc_dialogue()
    if op == 'menu':
        return menu(game, dict(scene_id=game.character['map_id'], npc_id=nid))
    if op == 'join':
        return challenge_menu(game, nid)
    if op == 'fight':
        return begin_floor(game)
    if op == 'fixed':
        return open_fixed_box(game)
    if op == 'help':
        pages = help_pages(game)
        page = action.get('page', 0)
        if type(page) is not int or not 0 <= page < len(pages):
            raise ValueError('活动说明页码无效。')
        choices = [('下一页', dict(op='help', page=page + 1))] if page + 1 < len(pages) else []
        choices.append(('返回', dict(op='menu')))
        game.dialog_actions = [dict(kind='yunjie', **value) for _, value in choices]
        return game.menu(f'{NAME}：原版说明 {page + 1}/{len(pages)}#r' + pages[page],
                         [label for label, _ in choices], nid, speaker=nid)
    raise ValueError('云阶秘藏暂时无法处理这个操作。')


def clean(text):
    from native946_activity_entrances import clean as strip_links

    return strip_links(text)
