"""九重幻境：原生领取对话、分层首领与赐福守卫战斗、积分宝箱和活动排行。

数据来源（详见 analysis/jiuchong-20261222/查证记录.md）：
  领取人/菜单/门槛  info 活动专用 BaseConfig（946 原生，NpcMenu1-5、GradeLimit 80、TeamLimit 5）
  分层与赐福守卫    SceneConfig 九层（BossScore 100、LuckyIndexList 各 5 个守卫下标）
  守卫效果与扣分    MonsterConfig Tips（宫/商/角/徽/羽 各自降低的首领属性、Score 10）
  积分宝箱          ScoreConfig（200/400/600/800 四档固定道具）
  排行奖励          RankConfig 30 档 + RankListMax 50 / RankPerPageCount 20
  协议              c_jchj_open_score_panel(4448) 2 字段、c_jchj_rank_panel(4449) 5 字段、
                    c_jchj_get_rank_reward(4447) 0 字段、
                    s_jchj_get_rank_reward(4452)、s_jchj_get_score_reward(4453)、
                    s_jchj_open_score_panel(4454)、s_jchj_rank_panel(4455, 1 参数)；
                    排行面板字段名取自 bin_script@@4I10OP48 proto[0]（userdata/page/maxpage/pageinfo/is_reward）。
  战斗阵容          946 物种表按层主题选用的旧世妖兽；官方没有公布九重幻境首领阵容与经验数值，
                    首领/守卫等级、属性倍率与巡逻奖励按本机规则组阵与结算。
"""
from datetime import datetime, time, timedelta
from time import time as stamp

from native946_activities import ACTIVITY_TIMEZONE, RULES
from native946_codec import packet, screen_notice, text_notice
from native946_role_systems import save, state
from native946_story_comments import table_wire
from native946_wilderness import POLICY, WildBattle, enter_shared_battle

NAME = '九重幻境'
SPECIAL = RULES['special'][NAME]
BASE = SPECIAL['BaseConfig']
SCENES = SPECIAL['SceneConfig']
MONSTERS = SPECIAL['MonsterConfig']
CHESTS = SPECIAL['ScoreConfig']
RANK_CONFIG = SPECIAL['RankConfig']
KEY = 'jiuchong_huanjing'
ROW_TABLE = 'native_jiuchong_scores'
GIVER = (int(BASE['NpcSceneId']), 8_950_001)
GRADE = int(BASE['GradeLimit'])
TEAM = int(BASE['TeamLimit'])
PATROL_LIMIT = int(BASE['MonsterRewardNums'])
RANK_MAX = int(BASE['RankListMax'])
PAGE_SIZE = int(BASE['RankPerPageCount'])
MAX_LAYER = len(SCENES)
OPEN_START = time(20, 0)
OPEN_END = time(22, 0)
CLAIM_END = time(23, 55)
SCHEDULE_TEXT = '每周四 20:00-22:00'
GUARDIAN_SCORE = 10
PATROL_BODY_BASE = 100
PATROL_BODY_PER_LAYER = 20
# 本机规则：946 只给出九层场景与守卫，没有首领阵容；按层主题从 946 物种表选旧世妖兽。
LAYER_CREATURES = (
    ('蛟龙', 2030, (('虾将', 2625), ('螺妖', 2626), ('蚌妖', 2629), ('龟学士', 2627))),
    ('人参娃娃', 2044, (('仙童', 2614), ('仙鹤', 2052), ('五叶', 2100), ('苇花', 2618))),
    ('避水麒麟', 3138, (('冰雪之灵', 3137), ('冰雪之魂', 3162), ('天使泡泡', 3163), ('恶魔泡泡', 3164))),
    ('黄风怪', 2036, (('虎先锋', 2037), ('蓝骷', 3135), ('骷髅怪', 3158), ('小鬼甲', 2108))),
    ('波斯女贼', 3130, (('波斯女刀客', 3146), ('侠女', 2314), ('女娲后裔', 3159), ('灵娲', 3136))),
    ('金凤', 3139, (('雷鸟', 3132), ('赤琉金', 3180), ('金甲夜叉', 3131), ('猴枪将', 3126))),
    ('护山熊将', 3133, (('熊罴', 3155), ('猴刀将', 3127), ('猴枪兵', 3143), ('天狼', 3196))),
    ('海盗', 3141, (('巡海夜叉', 3150), ('龙虾', 3149), ('虾将', 2625), ('龟丞相', 3151))),
    ('青冥妖', 3177, (('酒魂', 3134), ('赌魂', 2622), ('义贼', 2624), ('灵娲', 3136))),
)


def cycle_start(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    thursday = now.date() - timedelta(days=(now.isoweekday() - 4) % 7)
    return datetime.combine(thursday, time(0, 0), ACTIVITY_TIMEZONE)


def cycle_key(now=None):
    return cycle_start(now).date().isoformat()


def is_open(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    return now.isoweekday() == 4 and OPEN_START <= now.time() < OPEN_END


def is_claim_time(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    return now.isoweekday() == 4 and OPEN_START <= now.time() < CLAIM_END


def rank_ready(now=None):
    """活动结束（周四22:00）后才结算并开放排名奖励领取。"""
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    end = cycle_start(now) + timedelta(hours=22)
    return now >= end


def status_text(now=None):
    now = now or datetime.now(ACTIVITY_TIMEZONE)
    if is_open(now):
        return f'正在进行，{OPEN_END:%H:%M}结束。'
    if now.isoweekday() == 4 and now.time() < OPEN_START:
        return f'今日 {OPEN_START:%H:%M} 开放（{SCHEDULE_TEXT}）。'
    return f'{SCHEDULE_TEXT}开放，当日{CLAIM_END:%H:%M}前可领取积分奖励。'


def _defaults():
    return dict(cycle='', layer=1, score=0, guardians={}, patrol=0, claimed=[],
                rank_claimed=0, team=[], updated=0, battles=0)


def progress(db, cid, now=None):
    saved = dict(_defaults())
    saved.update(state(db, cid, KEY, {}) or {})
    if saved.get('cycle') != cycle_key(now):
        fresh = _defaults()
        fresh['cycle'] = cycle_key(now)
        return fresh
    saved['claimed'] = [int(value) for value in saved.get('claimed') or ()]
    saved['team'] = [int(value) for value in saved.get('team') or ()]
    saved['guardians'] = {str(k): [int(v) for v in values]
                          for k, values in (saved.get('guardians') or {}).items()}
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


def guardian_indexes(layer):
    return [int(value) for value in SCENES[layer - 1]['LuckyIndexList']]


def guardian_entry(index):
    return MONSTERS[index - 1]


def guardian_label(index):
    tips = guardian_entry(index).get('Tips') or ''
    icon = guardian_entry(index).get('NpcIcon') or '守'
    first = tips.split('#r')[0]
    return f'击败赐福守卫·{icon}（{first.split("：", 1)[-1]}）'


def defeated_guardians(value, layer):
    return [int(index) for index in value.get('guardians', {}).get(str(layer), ())]


def boss_score(layer):
    return int(SCENES[layer - 1]['BossScore'])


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
            raise ValueError('本次九重幻境已绑定队伍，当日不能调整队员。')
    else:
        value['team'] = cids
    return value


def begin_boss(game):
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    games, problems = team_readiness(game)
    if problems:
        return _notice(game, '#r'.join(problems))
    leader = game.progression.cid
    team = game.party_service.team(leader)
    if not team or team['leader_id'] != leader:
        return _notice(game, '九重幻境由队长前往涂山宁宁处领取并带队挑战。')
    now = stamp()
    with game.progression.transaction(write=False) as db:
        value = progress(db, leader)
        layer = int(value['layer'])
        weakness = defeated_guardians(value, layer)
        mismatched = [member.character['name'] for member in games
                      if int(progress(db, member.progression.cid)['layer']) != layer]
    if mismatched:
        return _notice(game, '队伍成员进度不一致：' + '、'.join(mismatched) +
                       '。本次幻境已绑定队伍，请由队长统一带队。')
    if layer > MAX_LAYER:
        return _notice(game, f'本周九重幻境九层首领均已击败，累计积分{value["score"]}。')
    with game.progression.transaction() as db:
        for member in games:
            cid = member.progression.cid
            item = progress(db, cid)
            _bind_team(item, games)
            item['updated'] = now
            _write(db, cid, item)
    zone = boss_zone(games, layer, weakness)
    _close(game)
    return game.defer_packets(lambda: enter_shared_battle(
        games, lambda: JiuchongBattle(game, games, zone)))


def begin_guardian(game, index):
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    games, problems = team_readiness(game)
    if problems:
        return _notice(game, '#r'.join(problems))
    leader = game.progression.cid
    team = game.party_service.team(leader)
    if not team or team['leader_id'] != leader:
        return _notice(game, '赐福守卫同样由队长带队挑战。')
    with game.progression.transaction(write=False) as db:
        value = progress(db, leader)
        layer = int(value['layer'])
        mismatched = [member.character['name'] for member in games
                      if int(progress(db, member.progression.cid)['layer']) != layer]
    if mismatched:
        return _notice(game, '队伍成员进度不一致：' + '、'.join(mismatched) +
                       '。本次幻境已绑定队伍，请由队长统一带队。')
    if layer > MAX_LAYER:
        return _notice(game, '九层首领均已击败，当前没有可挑战的赐福守卫。')
    if type(index) is not int or index not in guardian_indexes(layer):
        raise ValueError('该赐福守卫不在当前层。')
    if index in defeated_guardians(value, layer):
        raise ValueError('这一层已经没有这名赐福守卫了。')
    now = stamp()
    with game.progression.transaction() as db:
        for member in games:
            cid = member.progression.cid
            item = progress(db, cid)
            _bind_team(item, games)
            item['updated'] = now
            _write(db, cid, item)
    zone = guardian_zone(games, layer, index)
    _close(game)
    return game.defer_packets(lambda: enter_shared_battle(
        games, lambda: JiuchongBattle(game, games, zone)))


def _stats(level):
    scale = POLICY['npc_stats']
    return dict(hpmax=scale['hp_base'] + level * scale['hp_per_level'],
                mpmax=scale['mp_base'] + level * scale['mp_per_level'],
                attack=scale['attack_base'] + level * scale['attack_per_level'],
                initiative=scale['speed_base'] + level * scale['speed_per_level'],
                defense=level // 5)


def boss_stats(level, layer, weakness=()):
    stats = _stats(level)
    growth = 1 + 0.4 * (layer - 1)
    stats['hpmax'] = int(stats['hpmax'] * growth)
    stats['attack'] = int(stats['attack'] * (1 + 0.15 * (layer - 1)))
    icons = {guardian_entry(index).get('NpcIcon') for index in weakness}
    if '宫' in icons:
        stats['initiative'] = int(stats['initiative'] * 0.9)
    if '商' in icons:
        stats['hpmax'] = int(stats['hpmax'] * 0.85)
    if '角' in icons:
        stats['attack'] = int(stats['attack'] * 0.9)
    if '徽' in icons:
        stats['mpmax'] = int(stats['mpmax'] * 0.85)
    if '羽' in icons:
        stats['attack'] = int(stats['attack'] * 0.95)
    return stats


def level_rewards():
    # 官方未公布九重幻境经验数值，按本机野外每级口径结算。
    return dict(policy='九重幻境本机战斗奖励（官方未公布数值，按野外每级经验口径）',
                hero=dict(level=100, experience=25_000),
                guardian=dict(level=100, experience=27_000),
                team_experience_percent_per_member=5,
                guardian_stunt_experience=5_400, school_practice=0)


def boss_zone(games, layer, weakness=()):
    boss_name, boss_type, minions = LAYER_CREATURES[layer - 1]
    level = 80 + layer * 10
    enemies = [dict(name=boss_name, type=boss_type, guardian_type=0,
                    combat_stats=boss_stats(level, layer, weakness))]
    enemies.extend(dict(name=name, type=kind, guardian_type=0)
                   for name, kind in minions)
    return dict(scene_name='九重幻境', battle_title=f'{NAME} 第{layer}层首领',
                entry_notice=f'第{layer}层首领{boss_name}现身，九重幻境之战开始！',
                levels=[level, level], enemies=enemies, fixed_roster=True,
                level_rewards=level_rewards(),
                jiuchong=dict(mode='boss', layer=layer, weakness=list(weakness)))


def guardian_zone(games, layer, index):
    icon = guardian_entry(index).get('NpcIcon') or '守'
    level = 80 + layer * 10 - 5
    minions = LAYER_CREATURES[layer - 1][2]
    enemies = [dict(name=f'赐福守卫·{icon}', type=minions[index % len(minions)][1], guardian_type=0)]
    enemies.extend(dict(name=name, type=kind, guardian_type=0) for name, kind in minions[:2])
    return dict(scene_name='九重幻境', battle_title=f'{NAME} 赐福守卫·{icon}',
                entry_notice=f'击败赐福守卫·{icon}可降低第{layer}层首领实力，但会减少积分。',
                levels=[level, level], enemies=enemies, fixed_roster=True,
                level_rewards=level_rewards(),
                jiuchong=dict(mode='guardian', layer=layer, index=index))


def _schema(db):
    db.execute(f'''CREATE TABLE IF NOT EXISTS {ROW_TABLE} (
      cycle TEXT NOT NULL,
      character_id INTEGER NOT NULL,
      name TEXT NOT NULL,
      score INTEGER NOT NULL DEFAULT 0,
      layer INTEGER NOT NULL DEFAULT 1,
      updated INTEGER NOT NULL,
      PRIMARY KEY(cycle, character_id))''')


def _upsert_rank(db, cid, name, score, layer, updated):
    _schema(db)
    db.execute(f'''INSERT INTO {ROW_TABLE}(cycle,character_id,name,score,layer,updated)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(cycle,character_id) DO UPDATE SET
                   name=excluded.name,score=excluded.score,layer=excluded.layer,
                   updated=excluded.updated''', (cycle_key(), cid, name, score, layer, updated))


def _add_body_experience(db, cid, amount):
    from native946_role_growth import gold as gold_state

    if amount <= 0:
        return
    value = gold_state(db, cid)
    value['exp'] = int(value.get('exp', 0) or 0) + int(amount)
    save(db, cid, 'goldbody', value)


def _record_outcome(db, battle, victory):
    info = battle.zone['jiuchong']
    layer = int(info['layer'])
    now = stamp()
    messages = {}
    for cid, game in battle.games.items():
        value = progress(db, cid)
        if victory:
            if info['mode'] == 'boss':
                if int(value['layer']) == layer:
                    value['score'] = int(value['score']) + boss_score(layer)
                    value['layer'] = layer + 1
                doubled = f'累计积分#G{value["score"]}#n'
                message = f'击败第{layer}层首领，获得#G{boss_score(layer)}#n积分（{doubled}）。'
                if value['layer'] > MAX_LAYER:
                    message += '#r九层首领全部击败，九重幻境今日已通关。'
            else:
                if int(value['layer']) != layer:
                    continue
                index = int(info['index'])
                defeated = defeated_guardians(value, layer)
                if index not in defeated:
                    defeated.append(index)
                    value['guardians'][str(layer)] = sorted(defeated)
                    value['score'] = max(0, int(value['score']) - GUARDIAN_SCORE)
                message = (f'击败赐福守卫，减少#R{GUARDIAN_SCORE}#n积分，'
                           f'第{layer}层首领实力下降（累计积分#G{value["score"]}#n）。')
            if int(value['patrol']) < PATROL_LIMIT:
                value['patrol'] = int(value['patrol']) + 1
                body = PATROL_BODY_BASE + layer * PATROL_BODY_PER_LAYER
                _add_body_experience(db, cid, body)
                message += f'#r巡逻小怪奖励{value["patrol"]}/{PATROL_LIMIT}，金身经验+#G{body}#n。'
        value['battles'] = int(value.get('battles') or 0) + 1
        value['updated'] = now
        _write(db, cid, value)
        _upsert_rank(db, cid, game.character['name'], value['score'], value['layer'], now)
        if victory:
            messages[cid] = message
    return dict(messages=messages, victory=bool(victory))


class JiuchongBattle(WildBattle):
    """一层首领或一名赐福守卫：胜利后按参战角色记积分、层数与排行。"""

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        self.state['jiuchong'] = _record_outcome(db, self, victory)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        message = (self.state.get('jiuchong') or {}).get('messages', {}).get(cid)
        if message:
            replies.append(text_notice(message))
        return tuple(replies)


def score_packet(score, claimed):
    """c_jchj_open_score_panel：当前积分 + 已领取宝箱档位（下标→1）。"""
    flags = {int(index): 1 for index in sorted(set(claimed)) if 1 <= int(index) <= len(CHESTS)}
    return packet(4448, ['number', 'string'], [int(score), table_wire(flags)])


def panel_packets(game):
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    return (packet(1183, ['string'], ['dlg_npc_chat']),
            score_packet(value['score'], value['claimed']))


def score_panel(game):
    _close(game)
    return (*panel_packets(game),)


def claim_score(game, index):
    if type(index) is not int or not 1 <= index <= len(CHESTS):
        raise ValueError('积分宝箱编号无效。')
    if not is_claim_time():
        raise ValueError('积分奖励在活动当日' + CLAIM_END.strftime('%H:%M') + '前领取。')
    chest = CHESTS[index - 1]
    require = int(chest['Score'])
    with game.progression.transaction() as db:
        value = progress(db, game.progression.cid)
        if index in value['claimed']:
            raise ValueError('这一档积分宝箱已经领取。')
        if int(value['score']) < require:
            raise ValueError(f'累计{require}积分后才能领取这一档宝箱（当前{value["score"]}分）。')
        amounts = {}
        for kind, amount, *_ in chest['Reward']:
            amounts[int(kind)] = amounts.get(int(kind), 0) + int(amount)
        from native946_temp_inventory import award

        award(db, game.progression, f'jiuchong-score:{cycle_key()}:{game.progression.cid}:{index}',
              amounts)
        value['claimed'] = sorted({*value['claimed'], index})
        _write(db, game.progression.cid, value)
    goods = '、'.join(rules_name(kind) + '×' + str(amount) for kind, amount in amounts.items())
    return (*panel_packets(game), *game.progression.item_packets(),
            screen_notice(f'领取{require}积分宝箱：{goods}'))


def rules_name(kind):
    return RULES['item_metadata'].get(str(kind), {}).get('name') or f'奖励编号 {kind}'


def rank_rows(db):
    _schema(db)
    return [dict(row) for row in db.execute(
        f'SELECT character_id,name,score,layer FROM {ROW_TABLE} WHERE cycle=? '
        'ORDER BY score DESC, updated ASC LIMIT ?', (cycle_key(), RANK_MAX))]


def my_rank(db, cid):
    for place, row in enumerate(rank_rows(db), 1):
        if row['character_id'] == cid:
            return place, int(row['score']), int(row['layer'])
    return 0, 0, 0


def rank_tier(place):
    return RANK_CONFIG[place - 1] if 1 <= place <= len(RANK_CONFIG) else None


def rank_payload(rows, page, place, score, layer, can_claim):
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, int(page)), pages)
    window = rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    pageinfo = table_wire([dict(Name=row['name'], UserId=int(row['character_id']),
                                Value=int(row['score'])) for row in window])
    mine = dict(Name='', UserId=0, Value=int(score), Rank=int(place), Layer=int(layer))
    with_me = table_wire(mine) if place else '{}'
    return page, pages, packet(4449, ['string', 'number', 'number', 'string', 'number'],
                               [with_me, page, pages, pageinfo, int(bool(can_claim))])


def ranks_panel(game, page=1):
    with game.progression.transaction(write=False) as db:
        rows = rank_rows(db)
        place, score, layer = my_rank(db, game.progression.cid)
        value = progress(db, game.progression.cid)
    can_claim = bool(rank_ready() and place and rank_tier(place) and not value['rank_claimed'])
    _, _, reply = rank_payload(rows, page, place, score, layer, can_claim)
    _close(game)
    return packet(1183, ['string'], ['dlg_npc_chat']), reply


def claim_rank(game):
    if not rank_ready():
        raise ValueError('活动结束后才结算排名并发放排名奖励。')
    with game.progression.transaction() as db:
        rows = rank_rows(db)
        place, score, layer = my_rank(db, game.progression.cid)
        value = progress(db, game.progression.cid)
        if value['rank_claimed']:
            raise ValueError('本次活动的排名奖励已经领取。')
        tier = rank_tier(place) if place else None
        if tier is None:
            raise ValueError(f'未进入前{len(RANK_CONFIG)}名，没有可领取的排名奖励。')
        kind, amount, *_ = tier['Item']
        from native946_temp_inventory import award

        award(db, game.progression, f'jiuchong-rank:{cycle_key()}:{game.progression.cid}',
              {int(kind): int(amount)})
        value['rank_claimed'] = 1
        _write(db, game.progression.cid, value)
    _, _, reply = rank_payload(rows, 1, place, score, layer, False)
    return (packet(4447, [], []), packet(1183, ['string'], ['dlg_npc_chat']), reply,
            *game.progression.item_packets(),
            screen_notice(f'九重幻境第{place}名：{rules_name(int(kind))}×{amount}'))


def help_pages(game=None):
    from native946_activity_entrances import clean

    pages = []
    for key in ('InfoMsg', 'ScoreTips'):
        text = clean(BASE.get(key))
        if text:
            pages.append(text)
    if game is not None:
        with game.progression.transaction(write=False) as db:
            value = progress(db, game.progression.cid)
        layer = min(int(value['layer']), MAX_LAYER)
        tips = clean(BASE.get('TaskTips'))
        if tips:
            pages.append(tips % (boss_score(layer), int(value['score'])))
    else:
        tips = clean(BASE.get('TaskTips'))
        if tips:
            pages.append(tips.replace('%d', '—'))
    lines = [f'{chest["Score"]}积分：' +
             '、'.join(rules_name(int(v[0])) + '×' + str(v[1]) for v in chest['Reward'])
             for chest in CHESTS]
    pages.append('946 原版积分宝箱（每档每天一次）#r' + '#r'.join(lines))
    ranks = ['第%d名：%s' % (index, row['Tips']) for index, row in enumerate(RANK_CONFIG[:10], 1)]
    pages.append('946 原版排名奖励（前10名预览）#r' + '#r'.join(ranks))
    pages.append('本机说明：#r每层首领与赐福守卫按 946 物种表组阵，官方未公布阵容与经验数值。'
                 '#r击败赐福守卫按 946 守卫说明削弱首领对应属性，并减少#R10分#n。'
                 '#r层场景 8651–8659 不在当前客户端地图归档中，本机在万妖谷向涂山宁宁直接挑战。'
                 f'#r巡逻小怪奖励与战斗共用每周期{PATROL_LIMIT}次上限。')
    return pages


def menu(game, npc):
    choices = [(BASE['NpcMenu1'], dict(op='fight')),
               (BASE['NpcMenu2'], dict(op='help', page=0)),
               (BASE['NpcMenu3'], dict(op='ranks', page=1)),
               (BASE['NpcMenu4'], dict(op='score')),
               (BASE['NpcMenu5'], dict(op='close'))]
    game.dialog_actions = [dict(kind='jiuchong', **action) for _, action in choices]
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    text = (clean(BASE['NpcHeadMsg']) + '#r' + status_text() +
            f'#r当前第{min(int(value["layer"]), MAX_LAYER)}层，累计积分#G{value["score"]}#n。')
    return game.menu(text, [label for label, _ in choices], npc['npc_id'], speaker=npc['npc_id'])


def challenge_menu(game, nid):
    with game.progression.transaction(write=False) as db:
        value = progress(db, game.progression.cid)
    layer = int(value['layer'])
    if layer > MAX_LAYER:
        return _notice(game, f'本周九层首领均已击败，累计积分{value["score"]}。')
    remaining = [index for index in guardian_indexes(layer)
                 if index not in defeated_guardians(value, layer)]
    text = (f'当前第{layer}层：本层可获积分#G{boss_score(layer)}#n，累计#G{value["score"]}#n。'
            f'#r已击败赐福守卫{len(guardian_indexes(layer)) - len(remaining)}/{len(guardian_indexes(layer))}，'
            f'巡逻奖励{value["patrol"]}/{PATROL_LIMIT}。')
    choices = [(f'挑战第{layer}层首领', dict(op='boss'))]
    choices.extend((guardian_label(index), dict(op='guardian', index=index)) for index in remaining)
    choices.append(('返回', dict(op='menu')))
    game.dialog_actions = [dict(kind='jiuchong', **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], nid, speaker=nid)


def execute(game, nid, action):
    op = action['op']
    if op == 'close':
        return game.close_npc_dialogue()
    if op == 'menu':
        return menu(game, dict(scene_id=game.character['map_id'], npc_id=nid))
    if op == 'fight':
        return challenge_menu(game, nid)
    if op == 'boss':
        return begin_boss(game)
    if op == 'guardian':
        return begin_guardian(game, action.get('index'))
    if op == 'score':
        return score_panel(game)
    if op == 'claim_score':
        return claim_score(game, action.get('index'))
    if op == 'ranks':
        return ranks_panel(game, action.get('page', 1))
    if op == 'rank_page':
        return ranks_panel(game, action.get('page', 1))
    if op == 'claim_rank':
        return claim_rank(game)
    if op == 'help':
        pages = help_pages(game)
        page = action.get('page', 0)
        if type(page) is not int or not 0 <= page < len(pages):
            raise ValueError('活动说明页码无效。')
        choices = [('下一页', dict(op='help', page=page + 1))] if page + 1 < len(pages) else []
        choices.append(('返回', dict(op='menu')))
        game.dialog_actions = [dict(kind='jiuchong', **value) for _, value in choices]
        return game.menu(f'{NAME}：原版说明 {page + 1}/{len(pages)}#r' + pages[page],
                         [label for label, _ in choices], nid, speaker=nid)
    raise ValueError('九重幻境暂时无法处理这个操作。')


def clean(text):
    from native946_activity_entrances import clean as strip_links

    return strip_links(text)
