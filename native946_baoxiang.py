"""宝象国降妖：原生领取对话、轮次战斗、阶段奖励与排行。

数据来源（详见 analysis/baoxiang-20261221/查证记录.md）：
  领取人/菜单/门槛  info_bxg_xiangyao.lua BaseConfig（946 原生）
  阶段奖励          StageRewardConfig（946 原生固定条目）
  排名奖励          RankRewardConfig + BaseConfig.TitleTime（946 原生）
  协议              c_baoxiang_game_open_reward_panel(3704) 2 字段、
                    c_baoxiang_game_open_rank_panel(3706) 4 字段、
                    s_baoxiang_game_get_stage_reward(3705) 1 参数、
                    s_baoxiang_game_get_rank_reward(3707) 无参数，
                    客户端处理原型在 bin_script@@88SO36lD proto[318]/[319]。
  战斗阵容          946 物种表里宝象国练功区的旧世妖兽（3153/3154/3155/3156/3158），
                    官方没有公布降妖的具体阵容与经验数值，按本机规则组阵与结算。
"""
from datetime import datetime, time, timedelta
from secrets import randbelow
from time import time as stamp

from native946_activities import ACTIVITY_TIMEZONE, RULES
from native946_codec import message_id, number, packet, screen_notice, text_notice
from native946_role_systems import save, state
from native946_wilderness import WildBattle, enter_shared_battle

NAME = '宝象国降妖'
GIVER = (2041, 7777)
SPECIAL = RULES['special'][NAME]
BASE = SPECIAL['BaseConfig']
STAGES = SPECIAL['StageRewardConfig']
RANK_CONFIG = SPECIAL['RankRewardConfig']
KEY = 'baoxiang_jiangyao'
ROW_TABLE = 'native_baoxiang_rounds'
OPEN_DAYS = (1, 4)
OPEN_START = time(20, 0)
OPEN_END = time(22, 0)
GRADE = int(BASE['GradeLimit'])
TEAM = int(BASE['TeamLimit'])
NEED_CD = int(BASE['NeedCD'])
DOUBLE_ROUNDS = int(BASE['DoubleRound'])
MAX_ROUNDS = int(BASE['MaxRewardCount'])
TITLE_TIME = int(BASE['TitleTime'])
SCHEDULE_TEXT = '每周一、周四 20:00-22:00'
# 946 物种表：宝象国练功区的旧世妖兽。
ENEMIES = (('熊罴', 3155), ('酒鬼', 3153), ('鸟精', 3156), ('骷髅怪', 3158), ('赌鬼', 3154))
LEVELS = [110, 140]
# 本机轮次经验：沿用野外每级 250（人物）/ 270（守护）的口径，前 DoubleRound 轮双倍。
HERO_PER_LEVEL = 250
GUARDIAN_PER_LEVEL = 270
BODY_PER_LEVEL = 250


def _reward_experience(level, per_level, doubled):
    return level * per_level * (2 if doubled else 1)


def cycle_start(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    monday = now.date() - timedelta(days=now.isoweekday() - 1)
    start = datetime.combine(monday, time(0, 0), ACTIVITY_TIMEZONE)
    thursday = start + timedelta(days=3)
    return thursday if now >= thursday else start


def cycle_key(now=None):
    return cycle_start(now).date().isoformat()


def is_open(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    return now.isoweekday() in OPEN_DAYS and OPEN_START <= now.time() < OPEN_END


def status_text(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    if is_open(now):
        return f'正在进行，{OPEN_END:%H:%M}结束。'
    return f'{SCHEDULE_TEXT}开放，本机已完成轮次与奖励在每周一、周四00:00清空。'


def _defaults():
    return dict(cycle='', rounds=0, claimed=[], rank_claimed=0, last=0, battles=[])


def progress(db, cid, now=None):
    saved = dict(_defaults())
    saved.update(state(db, cid, KEY, {}) or {})
    if saved.get('cycle') != cycle_key(now):
        fresh = _defaults()
        fresh['cycle'] = cycle_key(now)
        return fresh
    saved['claimed'] = [int(value) for value in saved.get('claimed') or ()]
    return saved


def _write(db, cid, value):
    save(db, cid, KEY, value)


def _weather(now=None):
    return now or datetime.now(ACTIVITY_TIMEZONE)


def grade_number(game):
    from native946_training import state as training_state

    snapshot = game.progression.snapshot()
    with game.progression.transaction(write=False) as db:
        stage = training_state(db, game.progression.cid)
    return (snapshot['level'] + 1000 * stage['rebirth'] + 10000 * stage['ascension']
            + 100000 * stage['sanctification'])


def team_readiness(game):
    """Return (games, problems) for a party that may start a round."""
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
    return games, problems


def begin(game):
    """「前往降妖」：校验后进入一轮降妖战斗。"""
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    games, problems = team_readiness(game)
    if problems:
        game.dialog_open = False
        game.dialog_actions = []
        game.dialog_npc = None
        return screen_notice('#r'.join(problems))
    leader = game.progression.cid
    team = game.party_service.team(leader)
    if not team or team['leader_id'] != leader:
        game.dialog_open = False
        game.dialog_actions = []
        game.dialog_npc = None
        return screen_notice('降妖队伍由队长向宝象国国师领取，请队长前来。')
    now = stamp()
    with game.progression.transaction(write=False) as db:
        values = progress(db, leader)
        last = int(values.get('last', 0) or 0)
        rounds = int(values.get('rounds', 0) or 0)
    if rounds >= MAX_ROUNDS:
        return _close_notice(game, f'本次活动已完成{rounds}轮，达到原版上限{MAX_ROUNDS}轮。')
    if last and now - last < NEED_CD:
        return _close_notice(game, f'两轮降妖之间需要间隔{NEED_CD}秒，请稍后再来。')
    with game.progression.transaction() as db:
        for member in games:
            cid = member.progression.cid
            value = progress(db, cid)
            value['last'] = now
            _write(db, cid, value)
    zone = battle_zone(games)
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return game.defer_packets(lambda: enter_shared_battle(
        games, lambda: BaoxiangBattle(game, games, zone)))


def _close_notice(game, text):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return text_notice(text)


def battle_zone(games):
    doubled = any(rounds_of(g) < DOUBLE_ROUNDS for g in games)
    factor = 2 if doubled else 1
    policy = '宝象国降妖本机轮次奖励（官方未公布数值，按野外每级经验口径%s）' % (
        '，前%d轮双倍' % DOUBLE_ROUNDS if doubled else '')
    return dict(
        scene_name='宝象国野外', battle_title=NAME,
        entry_notice='宝象国周边妖兽出没，降妖之战开始！',
        levels=list(LEVELS),
        enemies=[dict(name=name, type=kind, guardian_type=0) for name, kind in ENEMIES],
        fixed_roster=True,
        level_rewards=dict(
            policy=policy,
            hero=dict(level=100, experience=HERO_PER_LEVEL * 100 * factor),
            guardian=dict(level=100, experience=GUARDIAN_PER_LEVEL * 100 * factor),
            team_experience_percent_per_member=5,
            guardian_stunt_experience=GUARDIAN_PER_LEVEL * 20 * factor,
            school_practice=0,
        ),
        doubled=doubled,
    )


def rounds_of(game):
    with game.progression.transaction(write=False) as db:
        return int(progress(db, game.progression.cid).get('rounds', 0) or 0)


def _schema(db):
    db.execute(f'''CREATE TABLE IF NOT EXISTS {ROW_TABLE} (
      cycle TEXT NOT NULL,
      character_id INTEGER NOT NULL,
      name TEXT NOT NULL,
      rounds INTEGER NOT NULL DEFAULT 0,
      updated INTEGER NOT NULL,
      PRIMARY KEY(cycle, character_id))''')


def _record_rounds(db, battle, victory):
    now = stamp()
    _schema(db)
    messages = {}
    for cid, game in battle.games.items():
        value = progress(db, cid)
        if victory:
            value['rounds'] = int(value.get('rounds', 0) or 0) + 1
            rounds = value['rounds']
            db.execute(f'''INSERT INTO {ROW_TABLE}(cycle,character_id,name,rounds,updated)
                           VALUES(?,?,?,?,?) ON CONFLICT(cycle,character_id) DO UPDATE SET
                           name=excluded.name,rounds=excluded.rounds,updated=excluded.updated''',
                       (cycle_key(), cid, game.character['name'], rounds, now))
            doubled = rounds <= DOUBLE_ROUNDS
            body = _reward_experience(game.progression.snapshot()['level'], BODY_PER_LEVEL, doubled)
            _add_body_experience(db, cid, body)
            messages[cid] = (f'完成第#G{rounds}#n轮宝象国降妖，金身经验+#G{body}#n'
                             + ('（前%d轮双倍）' % DOUBLE_ROUNDS if doubled else ''))
        _write(db, cid, value)
    return dict(messages=messages, victory=bool(victory))


def _add_body_experience(db, cid, amount):
    from native946_role_growth import gold as gold_state

    if amount <= 0:
        return
    value = gold_state(db, cid)
    value['exp'] = int(value.get('exp', 0) or 0) + int(amount)
    save(db, cid, 'goldbody', value)


class BaoxiangBattle(WildBattle):
    """一轮降妖：胜利后按参战角色累加轮次并写入本次活动的排行。"""

    def school_practice_reward(self, db, cid, amount):
        return super().school_practice_reward(db, cid, amount) if amount > 0 else None

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        self.state['baoxiang'] = _record_rounds(db, self, victory)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        message = (self.state.get('baoxiang') or {}).get('messages', {}).get(cid)
        if message:
            replies.append(text_notice(message))
        return tuple(replies)


def _stage_rows():
    return [int(stage['RoundRequire']) for stage in STAGES]


def reward_packet(rounds, claimed):
    """c_baoxiang_game_open_reward_panel：完成轮次 + 已领取档位（下标→1）。"""
    pairs = [(int(index), 1) for index in sorted(set(claimed)) if 1 <= int(index) <= len(STAGES)]
    body = number(int(rounds)) + bytes([len(pairs)]) + b''.join(
        number(index) + number(flag) for index, flag in pairs)
    return message_id(3704) + body


def panel_packets(game):
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    return (packet(1183, ['string'], ['dlg_npc_chat']),
            reward_packet(value['rounds'], value['claimed']))


def rewards_panel(game):
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return (*panel_packets(game),)


def claim_stage(game, index):
    if type(index) is not int or not 1 <= index <= len(STAGES):
        raise ValueError('阶段奖励编号无效。')
    stage = STAGES[index - 1]
    require = int(stage['RoundRequire'])
    with game.progression.transaction() as db:
        value = progress(db, game.progression.cid)
        if index in value['claimed']:
            raise ValueError('该档降妖奖励已经领取。')
        if int(value['rounds']) < require:
            raise ValueError(f'完成{require}轮宝象国降妖后才可领取这一档奖励（当前{value["rounds"]}轮）。')
        amounts = {}
        for kind, amount, *_ in stage['Reward']:
            amounts[int(kind)] = amounts.get(int(kind), 0) + int(amount)
        from native946_temp_inventory import award

        award(db, game.progression, f'baoxiang-stage:{cycle_key()}:{game.progression.cid}:{index}', amounts)
        value['claimed'] = sorted({*value['claimed'], index})
        _write(db, game.progression.cid, value)
    goods = '、'.join(rules_name(kind) + '×' + str(amount) for kind, amount in amounts.items())
    return (*panel_packets(game), *game.progression.item_packets(),
            screen_notice(f'领取第{require}轮降妖奖励：{goods}'))


def rules_name(kind):
    return RULES['item_metadata'].get(str(kind), {}).get('name') or f'奖励编号 {kind}'


def rank_rows(db):
    _schema(db)
    return [dict(row) for row in db.execute(
        f'SELECT character_id,name,rounds FROM {ROW_TABLE} WHERE cycle=? '
        'ORDER BY rounds DESC, updated ASC', (cycle_key(),))]


def my_rank(db, cid):
    for index, row in enumerate(rank_rows(db), 1):
        if row['character_id'] == cid:
            return index, int(row['rounds'])
    return 0, 0


def rank_tier(place):
    for row in RANK_CONFIG:
        if 1 <= place <= int(row['Rank']):
            return row
    return None


def title_name(row):
    from native946_activity_entrances import clean
    import re

    text = clean(row['Desc'])
    found = re.search(r'【(.+?)】', text)
    return found.group(1) if found else text


def lua_rank_table(rows):
    def escape(value):
        return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'

    return '{' + ','.join('{Name=%s,UserId=%d,Value=%d}'
                          % (escape(row['name']), row['character_id'], int(row['rounds']))
                          for row in rows) + '}'


def ranks_panel(game):
    with game.progression.transaction(write=False) as db:
        rows = rank_rows(db)
        place, rounds = my_rank(db, game.progression.cid)
        value = progress(db, game.progression.cid)
        claimed = int(value.get('rank_claimed') or 0)
    can_claim = 1 if place and rank_tier(place) and not claimed else 0
    game.dialog_open = False
    game.dialog_actions = []
    game.dialog_npc = None
    return (packet(1183, ['string'], ['dlg_npc_chat']),
            packet(3706, ['number', 'number', 'number', 'string'],
                   [place, rounds, can_claim, lua_rank_table(rows[:15])]))


def claim_rank(game):
    with game.progression.transaction() as db:
        rows = rank_rows(db)
        place, rounds = my_rank(db, game.progression.cid)
        value = progress(db, game.progression.cid)
        if value.get('rank_claimed'):
            raise ValueError('本次活动的排名奖励已经领取。')
        tier = rank_tier(place) if place else None
        if tier is None:
            raise ValueError('完成轮次未进入前15名，没有可领取的排名奖励。')
        from native946_hero_titles import grant_temporary, schema as titles_schema

        titles_schema(db)
        name = title_name(tier)
        expires = stamp() + TITLE_TIME
        grant_temporary(db, game.progression.cid, name,
                        expires, '宝象国降妖排名奖励（限时%d天）。' % (TITLE_TIME // 86400))
        value['rank_claimed'] = 1
        _write(db, game.progression.cid, value)
    return (*ranks_panel(game), screen_notice(
        f'第{place}名，获得限时称谓【{name}】。'))


def help_pages():
    pages = []
    from native946_activity_entrances import clean

    head = clean(BASE.get('SignNpcHelp'))
    if head:
        pages.append(head)
    say = clean(BASE.get('NpcSayStageReward'))
    if say:
        pages.append(say)
    lines = []
    for index, stage in enumerate(STAGES, 1):
        goods = '、'.join(rules_name(kind) + '×' + str(amount) for kind, amount, *_ in stage['Reward'])
        lines.append(f'第{stage["RoundRequire"]}轮：{goods}')
    pages.append('原版固定阶段奖励#r' + '#r'.join(lines))
    ranks = [f'第{row["Rank"]}名：{clean(row["Desc"])}' for row in RANK_CONFIG]
    pages.append('原版排名奖励#r' + '#r'.join(ranks))
    return pages


def menu(game, npc):
    choices = [(BASE['SignNpcMenu1'], dict(op='fight')),
               (BASE['SignNpcMenu2'], dict(op='rewards')),
               (BASE['SignNpcMenu3'], dict(op='ranks')),
               (BASE['SignNpcMenu4'], dict(op='help', page=0)),
               ('离开', dict(op='close'))]
    game.dialog_actions = [dict(kind='baoxiang', **action) for _, action in choices]
    return game.menu(BASE['SignNpcHeadMsg'], [label for label, _ in choices],
                     npc['npc_id'], speaker=npc['npc_id'])


def execute(game, nid, action):
    op = action['op']
    if op == 'close':
        return game.close_npc_dialogue()
    if op == 'fight':
        return begin(game)
    if op == 'rewards':
        return rewards_panel(game)
    if op == 'ranks':
        return ranks_panel(game)
    if op == 'claim_stage':
        return claim_stage(game, action.get('index'))
    if op == 'claim_rank':
        return claim_rank(game)
    if op == 'help':
        pages = help_pages()
        page = action.get('page', 0)
        if type(page) is not int or not 0 <= page < len(pages):
            raise ValueError('活动说明页码无效。')
        choices = [('下一页', dict(op='help', page=page + 1))] if page + 1 < len(pages) else []
        choices.append(('返回', dict(op='menu')))
        game.dialog_actions = [dict(kind='baoxiang', **value) for _, value in choices]
        return game.menu(f'{NAME}：原版说明 {page + 1}/{len(pages)}#r' + pages[page],
                         [label for label, _ in choices], nid, speaker=nid)
    if op == 'menu':
        return menu(game, dict(scene_id=game.character['map_id'], npc_id=nid))
    raise ValueError('宝象国降妖暂时无法处理这个操作。')
