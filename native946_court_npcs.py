"""皇城钦天监、太史局与廪牺令三个 NPC 的本机功能入口。

官方功能（163 维护公告与官方攻略核实）：
  袁天罡（皇城 543,1640）天劫（飞升前置九重考验）、祈福祭天、守护合成
  李淳风（皇城 720,1620）守护境技能开启、境技能重悟、超级守护化魂
  袁客师（皇城 460,1720）珍稀守护炼技

本机口径：材料数量、概率和产出在本地实现，与官方不同的地方在对话里写明「本机」。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from random import Random
from secrets import token_hex
from time import time

from native946_codec import screen_notice, text_notice
from native946_role_systems import save, state
from native946_wilderness import WildBattle

ACTION = 'court_npc'
YUAN_TIANGANG = (2002, 1201)
LI_CHUNFENG = (2002, 1388)
YUAN_KESHI = (2002, 1389)
NPCS = {YUAN_TIANGANG, LI_CHUNFENG, YUAN_KESHI}

ITEM_MIDIAN = 47630      # 武侯秘典：开启境技能的材料
ITEM_HUNSHI = 47821      # 超级守护魂石：化魂产出，也是境技能重悟的材料
ITEM_NEIDAN_BOX = 48135  # 高级守护内丹宝箱
ITEM_WUHOU_SELECT = 48025  # 精选武侯图礼包
ITEM_WUHOU_PREMIUM = 47811  # 精品武侯自选礼包
ITEM_NAMES = {ITEM_MIDIAN: '武侯秘典', ITEM_HUNSHI: '超级守护魂石',
              ITEM_NEIDAN_BOX: '高级守护内丹宝箱',
              ITEM_WUHOU_SELECT: '精选武侯图礼包', ITEM_WUHOU_PREMIUM: '精品武侯自选礼包'}
# 境技能的两档开销走客户端面板同源数值（BaseDataConfig.ActivateNeedCash / CastNeedCash）。
JING_ACTIVATE_CASH = 5000000
JING_RECAST_CASH = 2500000
# 客户端把 wire position 13 映射成守护技能面板第一行最后一格，就是那个写着「境」的格子。
JING_POSITION = 13
# 祈福祭天与天劫发放的都是「武侯天演图」系列（每本一个编号，不是叠放道具）。
WUHOU_POOL = tuple(sorted((*range(6214, 6234), *range(6599, 6606), 47099,
                           *range(47589, 47595))))
JING_BOOKS = (46584, 46585, 46586, 46587, 47589, 47590, 47591, 47592, 47593, 47594)

TIANJIE_SYSTEM = 'tianjie'
TIANJIE_DEFAULTS = dict(stage=0, done=0, accepted=0)
TIANJIE_LEVEL = 140
STAGES = [
    dict(title='一重天', name='雷公', shape=2032, minion='雷部先锋', minion_shape=2068),
    dict(title='二重天', name='电母', shape=4647, minion='雷电唤灵者', minion_shape=4647),
    dict(title='三重天', name='风伯', shape=2087, minion='天庭天兵', minion_shape=2067),
    dict(title='四重天', name='雨师', shape=4013, minion='天庭天兵', minion_shape=2067),
    dict(title='五重天', name='金吒', shape=2106, minion='佛前护法', minion_shape=2067),
    dict(title='六重天', name='木吒', shape=2063, minion='惠岸行者', minion_shape=2067),
    dict(title='七重天', name='哪吒', shape=2065, minion='三坛天兵', minion_shape=2068),
    dict(title='八重天', name='托塔天王李靖', shape=2064, minion='托塔天兵', minion_shape=2068),
    dict(title='九重天', name='二郎神杨戬', shape=2095, minion='二郎天兵', minion_shape=2068),
]

QIFU_SYSTEM = 'qifu'
QIFU_DEFAULTS = dict(stage=0, free=0, draws=0, fortune='', fortune_day='')
QIFU_COST = 3
QIFU_STAGES = ('初出茅庐', '锋芒毕露', '炉火纯青', '登峰造极', '撼天动地')
QIFU_WEIGHTS = ((45, 30, 15, 8, 2), (35, 30, 20, 11, 4), (25, 28, 24, 16, 7),
                (18, 25, 25, 20, 12), (10, 20, 28, 24, 18))
QIFU_REWARDS = {1: [('wuhou', 1)], 2: [('wuhou', 2)], 3: [(ITEM_MIDIAN, 1)],
                4: [(ITEM_WUHOU_SELECT, 1)], 5: [(ITEM_WUHOU_PREMIUM, 1)]}
QIFU_TIER_TEXT = ('普通武侯图一份', '武侯图两份', '武侯秘典一本',
                  '精选武侯图礼包', '精品武侯自选礼包')
GUA = ('乾', '坤', '震', '巽', '坎', '离', '艮', '兑')
GUA_TEXT = {
    '乾': '乾为天：刚健中正，宜进不宜退。',
    '坤': '坤为地：厚德载物，宜守不宜攻。',
    '震': '震为雷：动而有声，先难后易。',
    '巽': '巽为风：随风而入，小事可成。',
    '坎': '坎为水：重险之象，慎行无咎。',
    '离': '离为火：明两作离，求财有望。',
    '艮': '艮为山：止其所止，静待时机。',
    '兑': '兑为泽：和悦相交，有朋自远方来。',
}

GRADE_LABELS = {1: '珍稀', 2: '超级', 3: '高级', 4: '普通'}
GRADE_ORDER = ('珍稀', '超级', '高级', '普通')


def _menu(game, nid, text, choices):
    from native946_npc_services import NpcServices

    return NpcServices(game)._menu(nid, text, choices)


def _back(op='root', **extra):
    action = dict(kind=ACTION, op=op)
    action.update(extra)
    return action


def _close():
    return dict(kind='close_dialogue')


def _native_done(game, message):
    """原生面板动作的收尾：同步背包与守护，并把结果写进系统频道。"""
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       screen_notice(message)))


def _read(game, system, defaults):
    with game.progression.transaction(write=False) as db:
        return state(db, game.progression.cid, system, defaults)


# ---------------------------------------------------------------- 物品与守护


def _table(db, name):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                           (name,)).fetchone())


def _item_rows(db, cid, item_type):
    from native946_mall_bags import pages as bag_pages

    if not _table(db, 'inventory'):
        return []
    normal = bag_pages(db, cid)
    rows = db.execute('SELECT i.*,coalesce(e.expires,0) expires FROM inventory i '
                      'LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
                      'WHERE i.character_id=? AND i.type=? ORDER BY i.id', (cid, item_type)).fetchall()
    return [row for row in rows
            if row['page'] in normal and not (row['expires'] and row['expires'] <= time())]


def item_count(db, cid, item_type):
    return sum(int(row['amount']) for row in _item_rows(db, cid, item_type))


def consume_items(db, cid, item_type, count):
    from native946_inventory_locks import require_unlocked
    from native946_mall_uses import consume

    rows = _item_rows(db, cid, item_type)
    available = []
    for row in rows:
        try:
            require_unlocked(db, cid, row['id'])
        except ValueError:
            continue
        available.append(row)
    if sum(int(row['amount']) for row in available) < count:
        name = ITEM_NAMES.get(item_type, '材料')
        raise ValueError('需要 ' + str(count) + ' 个未锁定的' + name + '；物品未消耗。')
    remaining = count
    for row in available:
        take = min(remaining, int(row['amount']))
        consume(db, row, take)
        remaining -= take
        if not remaining:
            break


def _pay_cash(db, cid, cost):
    if db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',
                  (cost, cid, cost)).rowcount != 1:
        raise ValueError('随身现金不足，本次未扣款。')


def _fodder_pool():
    from native946_progression import DATA

    return tuple(kind for kind in WUHOU_POOL if str(kind) in DATA['items'])


def item_name(item_type):
    if item_type in ITEM_NAMES:
        return ITEM_NAMES[item_type]
    from native946_progression import DATA

    return DATA['items'].get(str(item_type), {}).get('name', str(item_type))


def fodder_count(db, cid):
    return sum(item_count(db, cid, kind) for kind in _fodder_pool())


def consume_fodder(db, cid, count):
    pool = _fodder_pool()
    if sum(item_count(db, cid, kind) for kind in pool) < count:
        raise ValueError('需要 ' + str(count) + ' 张武侯天演图；物品未消耗。')
    remaining = count
    for kind in pool:
        have = item_count(db, cid, kind)
        if not have:
            continue
        take = min(remaining, have)
        consume_items(db, cid, kind, take)
        remaining -= take
        if not remaining:
            break


def wuhou_drops(count, rng):
    pool = _fodder_pool()
    drops = {}
    for _ in range(count):
        kind = rng.choice(pool)
        drops[kind] = drops.get(kind, 0) + 1
    return drops


@lru_cache(maxsize=1)
def _grade_table():
    data = json.loads(Path(__file__).with_name('native946_guardian_lottery_data.json').read_text('utf8'))
    rows = data['native']['SummonScoreLevel']
    return {int(key): GRADE_LABELS.get(int(row.get('Level', 4)), '普通')
            for key, row in rows.items()}


def guardian_grade(kind):
    return _grade_table().get(int(kind), '普通')


@lru_cache(maxsize=1)
def _species_types():
    from native946_growth import DATA

    return tuple(sorted(int(key) for key in DATA['summon_species']))


def species_name(kind):
    from native946_growth import species

    return species(kind)['name']


def _pet_line(pet):
    return (pet['name'] + '（' + str(pet['level']) + '级·' + guardian_grade(pet['type']) + '）')


def _locked_summons(db, cid):
    from native946_inventory_locks import records

    return records(db, cid, 'summon')


# ---------------------------------------------------------------- 天劫


class TianjieBattle(WildBattle):
    """天劫九重天：固定阵容单场战斗，胜利后推进天劫进度。"""

    def __init__(self, leader, games, stage):
        self.stage = max(0, min(int(stage), len(STAGES) - 1))
        conf = STAGES[self.stage]
        level = max(30, max(g.progression.snapshot()['level'] for g in games))
        power = 1.0 + self.stage * 0.35
        roster = [(conf['name'], conf['shape'])]
        roster += [(conf['minion'], conf['minion_shape'])] * min(self.stage, 6)
        template = []
        for index, (name, shape) in enumerate(roster):
            stats = dict(hpmax=int((60 + level * 30) * power),
                         mpmax=120 + level * 2,
                         attack=int((2 + level * 2) * power),
                         initiative=int((1 + level * 2) * power),
                         defense=max(0, int(level * power // 6)),
                         resist=self.stage * 6, enemy_index=index)
            template.append(dict(type=shape, name=name, guardian_type=0, name_color=0,
                                 combat_stats=stats))
        zone = dict(scene_name='天劫·' + conf['title'], levels=[level, level],
                    enemies=template, fixed_roster=True, immediate_defeat=True,
                    entry_notice='天劫' + conf['title'] + '·' + conf['name'] + ' 战斗开始。')
        super().__init__(leader, games, zone)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        from native946_temp_inventory import award

        now = int(time())
        for cid, game in self.games.items():
            if not db.execute('INSERT OR IGNORE INTO native_role_system_events VALUES(?,?,?,?)',
                              (cid, TIANJIE_SYSTEM, self.id, now)).rowcount:
                continue
            value = state(db, cid, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
            stage = int(value.get('stage', 0))
            if victory and stage == self.stage:
                stage += 1
                if stage >= len(STAGES):
                    value['done'] = int(value.get('done', 0)) + 1
                value['stage'] = min(stage, len(STAGES))
                save(db, cid, TIANJIE_SYSTEM, value)
            level = game.progression.snapshot()['level']
            experience = int(level * level * 4 * (1 + self.stage * 0.5)) if victory else 0
            gold = int(level * 4 * (1 + self.stage * 0.5)) if victory else 0
            drops = wuhou_drops(1 + self.stage // 3, Random(self.id + ':' + str(cid))) if victory else {}
            game.characters.settle_battle(game.character['owner'], cid,
                                          'tianjie:%s:%s' % (self.id, cid), bool(victory),
                                          experience=experience, gold=gold, advance_quest=False)
            game.auto_level()
            if drops:
                award(db, game.progression, 'tianjie:%s:%s' % (self.id, cid), drops)
            self.state.setdefault('rewards', {})[cid] = dict(experience=experience,
                                                             gold=gold, drops=drops)
        self.state['settled'] = True

    def finish_messages(self, cid, victory):
        game = self.games[cid]
        value = self.state.get('rewards', {}).get(cid, {})
        if not victory:
            return (text_notice('天劫' + STAGES[self.stage]['title'] + '未通过，可养精蓄锐后再来。'),)
        packets = [screen_notice('天劫' + STAGES[self.stage]['title'] + '已破，获得#'
                                 + str(value.get('experience', 0)) + '经验、#'
                                 + str(value.get('gold', 0)) + '现金。')]
        sn = _read(game, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
        stage = int(sn.get('stage', 0))
        if stage >= len(STAGES):
            packets.append(text_notice('九重天考验已全部通过，回皇城向袁天罡复命可继续飞升。'))
        else:
            packets.append(text_notice('下一重天为' + STAGES[stage]['title'] + '·'
                                       + STAGES[stage]['name'] + '。'))
        return tuple(packets)


def tianjie_menu(game, text=None):
    value = _read(game, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
    stage = int(value.get('stage', 0))
    done = int(value.get('done', 0))
    accepted = bool(value.get('accepted'))
    body = (text or '') + ('#R天劫#n乃大唐命脉所系。经夜观星象推演，此劫不可避，唯以身为大唐应劫。'
                           '#r九重天依次为雷公、电母、风伯、雨师、金吒、木吒、哪吒、托塔天王、二郎真君。'
                           '#r#Y条件：二转' + str(TIANJIE_LEVEL) + '级以上，单人迎战。#n')
    if not accepted:
        body += '#r#R尚未领取天劫任务。#n先在此处应下天劫，再逐重天迎战。'
        choices = [('领取天劫（应下九重天考验）', _back('tianjie_accept')),
                   ('返回', _back('root')), ('离开', _close())]
        return _menu(game, YUAN_TIANGANG[1], body, choices)
    body += '#r当前进度：' + ('九重天已全部通过' if stage >= len(STAGES)
                              else STAGES[stage]['title'] + '·' + STAGES[stage]['name'])
    if done:
        body += '（已完成' + str(done) + '次）'
    choices = []
    if stage < len(STAGES):
        choices.append(('迎战' + STAGES[stage]['title'] + '·' + STAGES[stage]['name'],
                        _back('tianjie_fight')))
    else:
        choices.append(('重演天劫（从一重天再战）', _back('tianjie_reset')))
    choices.append(('返回', _back('root')))
    choices.append(('离开', _close()))
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def tianjie_accept(game):
    snapshot = game.progression.snapshot()
    if snapshot['rebirth'] < 2 or snapshot['level'] < TIANJIE_LEVEL:
        raise ValueError('天劫需二转' + str(TIANJIE_LEVEL) + '级以上方可领取。')
    with game.progression.transaction() as db:
        value = state(db, game.progression.cid, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
        value['accepted'] = 1
        save(db, game.progression.cid, TIANJIE_SYSTEM, value)
    return tianjie_menu(game, '天劫任务已领。九重天须逐重迎战，'
                              '每重天须先破当前守将才能进下一重。')


def tianjie_start(game):
    snapshot = game.progression.snapshot()
    if snapshot['rebirth'] < 2 or snapshot['level'] < TIANJIE_LEVEL:
        raise ValueError('天劫需二转' + str(TIANJIE_LEVEL) + '级以上方可迎战。')
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    value = _read(game, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
    if not value.get('accepted'):
        raise ValueError('请先在袁天罡处领取天劫任务。')
    stage = int(value.get('stage', 0))
    if stage >= len(STAGES):
        raise ValueError('九重天考验已全部通过，请选择重演天劫。')
    from native946_npc_quests import enter_quest_battle

    games = [game]
    return enter_quest_battle(game, games, lambda: TianjieBattle(game, games, stage))


def tianjie_reset(game):
    with game.progression.transaction() as db:
        value = state(db, game.progression.cid, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
        value['stage'] = 0
        save(db, game.progression.cid, TIANJIE_SYSTEM, value)
    return tianjie_menu(game)


# ---------------------------------------------------------------- 祈福祭天


def qifu_menu(game, text=None):
    value = _read(game, QIFU_SYSTEM, QIFU_DEFAULTS)
    stage = max(0, min(int(value.get('stage', 0)), len(QIFU_STAGES) - 1))
    with game.progression.transaction(write=False) as db:
        held = fodder_count(db, game.progression.cid)
    body = (text or '') + ('#R祈福祭天#n：以八卦法阵献祭武侯图，沟通天意。'
                           '#r法阵状态：#G' + QIFU_STAGES[stage] + '#n（越高越易得上赏）'
                           '#r本机每次消耗#Y' + str(QIFU_COST) + '张武侯天演图#n，'
                           '当前持有#G' + str(held) + '#n张。')
    if int(value.get('free', 0)):
        body += '#r#Y另有' + str(value['free']) + '次免费祈天次数。#n'
    if value.get('fortune'):
        body += '#r上次卦象：' + value['fortune']
    choices = [('占卜（免费）', _back('qifu_divine')),
               ('祈天（消耗' + str(QIFU_COST) + '张武侯天演图）', _back('qifu_pray')),
               ('法阵与奖励说明', _back('qifu_rules')),
               ('返回', _back('root')), ('离开', _close())]
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def qifu_divine(game):
    rng = Random(token_hex(8))
    gua = rng.choice(GUA)
    lucky = rng.randint(1, 100)
    luck_text = '大吉' if lucky > 85 else '吉' if lucky > 60 else '平' if lucky > 25 else '小凶'
    fortune = '#R' + gua + '#n卦（' + luck_text + '）：' + GUA_TEXT[gua]
    with game.progression.transaction() as db:
        value = state(db, game.progression.cid, QIFU_SYSTEM, QIFU_DEFAULTS)
        value['fortune'] = fortune
        save(db, game.progression.cid, QIFU_SYSTEM, value)
    return qifu_menu(game, '龟甲既焚，得#R' + gua + '#n卦，' + luck_text + '。'
                            '#r' + GUA_TEXT[gua] + '#r')


def qifu_pray(game):
    cid = game.progression.cid
    rng = Random(token_hex(16))
    with game.progression.transaction() as db:
        value = state(db, cid, QIFU_SYSTEM, QIFU_DEFAULTS)
        stage = max(0, min(int(value.get('stage', 0)), len(QIFU_STAGES) - 1))
        free = int(value.get('free', 0))
        if free:
            value['free'] = free - 1
        else:
            consume_fodder(db, cid, QIFU_COST)
        weights = QIFU_WEIGHTS[stage]
        roll = rng.randint(1, sum(weights))
        tier = 1
        for index, weight in enumerate(weights, 1):
            if roll <= weight:
                tier = index
                break
            roll -= weight
        value['draws'] = int(value.get('draws', 0)) + 1
        if tier <= 2:
            value['stage'] = min(len(QIFU_STAGES) - 1, stage + 1)
            stage_text = '法阵升为#G' + QIFU_STAGES[value['stage']] + '#n。'
        else:
            value['stage'] = 0
            stage_text = '法阵重置为#G' + QIFU_STAGES[0] + '#n。'
        if rng.randint(1, 100) <= 8 and value['stage'] >= 2:
            value['free'] = int(value.get('free', 0)) + 1
            stage_text += '#r天意垂青，获得一次免费祈天。'
        save(db, cid, QIFU_SYSTEM, value)
        drops = {}
        for kind, amount in QIFU_REWARDS[tier]:
            if kind == 'wuhou':
                for item, count in wuhou_drops(amount, rng).items():
                    drops[item] = drops.get(item, 0) + count
            else:
                drops[kind] = drops.get(kind, 0) + amount
        from native946_temp_inventory import award

        award(db, game.progression, 'qifu:' + token_hex(12), drops)
    goods = '、'.join(item_name(kind) + '×' + str(amount) for kind, amount in drops.items())
    text = '祈天得' + QIFU_TIER_TEXT[tier - 1] + '（' + goods + '）。#r' + stage_text
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       qifu_menu(game, text)))


def qifu_rules(game):
    body = ('#R本机规则#n#r1、每次祈天消耗' + str(QIFU_COST) + '张武侯天演图；'
            '有免费次数时优先消耗次数。'
            '#r2、法阵状态共五档：初出茅庐、锋芒毕露、炉火纯青、登峰造极、撼天动地。'
            '#r3、抽到前两档奖励法阵升一档，抽到后三档奖励法阵重置为初出茅庐。'
            '#r4、炉火纯青以上每次祈天有8%概率额外获得一次免费祈天。'
            '#r5、占卜只给卦象与吉凶提示，不消耗物品也不改变法阵。'
            '#r6、奖励池：武侯天演图、武侯秘典、精选武侯图礼包、精品武侯自选礼包。')
    return _menu(game, YUAN_TIANGANG[1], body,
                 [('返回祈福祭天', _back('qifu')), ('离开', _close())])


# ---------------------------------------------------------------- 守护合成


def _pets(game):
    return game.summons.snapshot()


PAGE_SIZE = 5


def _paged(rows, page):
    total = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(int(page or 0), total - 1))
    return rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE], page, total


def _pet_choices(rows, page, op, *, extra=()):
    chunk, page, total = _paged(rows, page)
    choices = [(_pet_line(pet), _back_pet(op, pet['id'])) for pet in chunk]
    if page:
        choices.append(('上一页', dict(kind=ACTION, op=op, page=page - 1)))
    if page + 1 < total:
        choices.append(('下一页', dict(kind=ACTION, op=op, page=page + 1)))
    choices.extend(extra)
    return choices


def merge_menu(game, text=None, page=0):
    game.court_session = None
    pets = _pets(game)
    body = (text or '') + ('#R守护合成#n：主位置放要保留属性的守护，辅位置放两只#Y同品阶#n守护。'
                           '本机合成后，主位置守护转换为同品阶的随机守护，'
                           '保留#Y等级、经验、亲密、化境与内丹#n，技能回到新守护的初始状态。'
                           '#r品阶按守护天缘分档：珍稀 / 超级 / 高级 / 普通。')
    if not pets:
        return _menu(game, YUAN_TIANGANG[1], '你还没有可以合成的守护。',
                     [('返回', _back('root')), ('离开', _close())])
    choices = _pet_choices(pets, page, 'merge_main',
                           extra=[('返回', _back('root')), ('离开', _close())])
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def _back_pet(op, sid):
    return dict(kind=ACTION, op=op, target=sid)


def merge_main(game, sid):
    pets = {pet['id']: pet for pet in _pets(game)}
    main = pets.get(sid)
    if main is None:
        raise ValueError('请选择自己的守护作为主守护。')
    game.court_session = dict(main=sid)
    counts = {}
    for pet in pets.values():
        if pet['id'] == sid:
            continue
        counts.setdefault(guardian_grade(pet['type']), []).append(pet)
    body = ('主守护：#G' + _pet_line(main) + '#n。'
            '#r请选择两只辅助守护的品阶（该品阶至少要有两只其它守护）。')
    choices = []
    for label in GRADE_ORDER:
        rows = counts.get(label) or []
        if len(rows) >= 2:
            choices.append((label + '（' + str(len(rows)) + '只可选）',
                            dict(kind=ACTION, op='merge_grade', grade=label)))
    choices += [('重选主守护', _back('merge')), ('离开', _close())]
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def _grade_rows(game, grade, exclude=()):
    return [pet for pet in _pets(game)
            if pet['id'] not in exclude and guardian_grade(pet['type']) == grade]


def merge_grade(game, grade, page=0):
    session = getattr(game, 'court_session', None) or {}
    if not session.get('main'):
        raise ValueError('请先选择主守护。')
    if grade not in GRADE_ORDER:
        raise ValueError('辅助守护品阶无效。')
    session['grade'] = grade
    session.pop('a', None)
    game.court_session = session
    rows = _grade_rows(game, grade, {session['main']})
    body = ('请选择第一只' + grade + '辅助守护（共' + str(len(rows)) + '只）。')
    choices = _pet_choices(rows, page, 'merge_first',
                           extra=[('重选主守护', _back('merge_main_again')),
                                  ('离开', _close())])
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def merge_first(game, sid):
    session = getattr(game, 'court_session', None) or {}
    sid = int(sid)
    session['a'] = sid
    game.court_session = session
    rows = _grade_rows(game, session.get('grade', ''), {session.get('main'), sid})
    body = '请选择第二只' + str(session.get('grade')) + '辅助守护（共' + str(len(rows)) + '只）。'
    choices = _pet_choices(rows, 0, 'merge_second',
                           extra=[('重选第一只', _back('merge_grade_again')),
                                  ('离开', _close())])
    return _menu(game, YUAN_TIANGANG[1], body, choices)


def merge_second(game, action):
    session = getattr(game, 'court_session', None) or {}
    target = action.get('target')
    if target is None:
        rows = _grade_rows(game, session.get('grade', ''),
                           {session.get('main'), session.get('a')})
        body = '请选择第二只' + str(session.get('grade')) + '辅助守护。'
        return _menu(game, YUAN_TIANGANG[1], body,
                     _pet_choices(rows, action.get('page', 0), 'merge_second',
                                  extra=[('重选第一只', _back('merge_grade_again')),
                                         ('离开', _close())]))
    sid = int(target)
    session['b'] = sid
    game.court_session = session
    pets = {pet['id']: pet for pet in _pets(game)}
    main = pets.get(session.get('main'))
    first = pets.get(session.get('a'))
    second = pets.get(sid)
    if not (main and first and second):
        raise ValueError('选择已失效，请重新开始守护合成。')
    body = ('#R请确认合成：#n#r主守护：' + _pet_line(main)
            + '#r辅助一：' + _pet_line(first) + '#r辅助二：' + _pet_line(second)
            + '#r#Y合成后三只守护都会消失#n，主位置换得一只' + guardian_grade(first['type'])
            + '品阶的随机守护，保留等级、经验、亲密、化境和内丹，技能按新守护初始化。')
    return _menu(game, YUAN_TIANGANG[1], body,
                 [('确认合成', dict(kind=ACTION, op='merge_confirm')),
                  ('放弃', _back('merge')), ('离开', _close())])


def merge_confirm(game, *, native=False):
    session = getattr(game, 'court_session', None) or {}
    main_id, first_id, second_id = session.get('main'), session.get('a'), session.get('b')
    if not (main_id and first_id and second_id):
        raise ValueError('合成信息已失效，请重新开始。')
    if not (main_id != first_id != second_id != main_id):
        raise ValueError('三只守护不能重复。')
    cid = game.progression.cid
    token = token_hex(12)
    with game.progression.transaction() as db:
        locks = _locked_summons(db, cid)
        if any(sid in locks for sid in (main_id, first_id, second_id)):
            raise ValueError('加锁的守护无法参与合成，请先解锁。')
        main = game.summons._owned(db, main_id)
        first = game.summons._owned(db, first_id)
        second = game.summons._owned(db, second_id)
        grade = guardian_grade(first['type'])
        if guardian_grade(second['type']) != grade:
            raise ValueError('两只辅助守护必须是同一品阶。')
        pool = [kind for kind in _species_types() if guardian_grade(kind) == grade]
        if not pool:
            raise ValueError('该品阶暂无可合成的守护。')
        level = int(main['level'])
        rng = Random(token)
        for pet in (main, first, second):
            game.summons.release(pet['id'])
        kind = rng.choice(pool)
        sid = game.summons.acquire(kind, 'guardian-merge:' + token, level=level)
        db.execute('UPDATE summons SET amity=?,experience=? WHERE id=?',
                   (int(main.get('amity', 0)), int(main.get('experience', 0)), sid))
        # 技能回到新守护的初始状态：旧种类的打造技能、自带技能与境技能全部清掉。
        for table in ('native_guardian_books', 'native_innate_training',
                      'native_guardian_jing_books'):
            if _table(db, table):
                db.execute('DELETE FROM ' + table + ' WHERE summon_id=?', (main_id,))
        if _table(db, 'native_guardian_jing'):
            db.execute('UPDATE native_guardian_jing SET summon_id=? WHERE summon_id=?',
                       (sid, main_id))
        db.execute('UPDATE native_new_neidan SET summon_id=? WHERE summon_id=?', (sid, main_id))
    game.court_session = None
    message = ('合成已成：' + species_name(kind) + '（' + grade + '，'
               + str(level) + '级）。等级、经验、亲密、化境与内丹已转移，技能按新守护初始化。')
    if native:
        return _native_done(game, message)
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       _menu(game, YUAN_TIANGANG[1],
                                             '合成已成：' + species_name(kind) + '（' + grade + '，'
                                             + str(level) + '级）。#r等级、经验、亲密、化境与内丹已转移，'
                                             '技能按新守护初始化。',
                                             [('继续合成', _back('merge')),
                                              ('离开', _close())])))


# ---------------------------------------------------------------- 李淳风：境技能与化魂


def _jing_books(db, sid):
    from native946_innate_training import jing_books

    return jing_books(db, sid)


def lichunfeng_menu(game, text=None):
    body = (text or '') + ('世间万事，风云变幻，苍黄翻覆。纵使波涛云诡，但制心一处，便无事不办。'
                           '天定胜人，人定兮胜天。')
    return _menu(game, LI_CHUNFENG[1], body,
                 [('进行守护化魂', _back('native_panel', key='huahun')),
                  ('开启境技能', _back('native_panel', key='jing')),
                  ('境技能重悟', _back('native_panel', key='jing_confirm')),
                  ('了解守护化魂', _back('huahun_rules')),
                  ('境技能图鉴', _back('native_panel', key='book')),
                  ('移除七色珊瑚', _back('native_panel', key='shanhu')),
                  ('离开', _close())])


def _eligible_jing(pet):
    return int(pet.get('level', 0)) >= 185 or int(pet.get('ascension', 0)) >= 1


def _jing_ready(db, sid):
    """守护是否已经化境。

    客户端「境」技能格只有在守护化境之后才会从「守护化境后才能开启境技能格」
    切到可开启状态，没化境就学到的境技能永远显示不出来，所以开启/重悟都要先
    确认化境进度大于 0。
    """
    from native946_guardian_jing import record as jing_record

    return int(jing_record(db, sid)['steps']) > 0


JING_NEED_HUAJING = '守护需要先化境（守护面板把化境提到 1 境 1 天以上）才能开启境技能格。'


def _jing_pool():
    """可领悟的境特技：只取客户端「境技能图鉴」里的那 30 条。

    清单来自客户端 BaseDataConfig 的 JingStuntConfig（见 native946_court_lists），
    图鉴界面就是 pairs(JingStuntConfig) 铺两页，所以这里必须与它一一对应；
    以前按本机 LEARNABLE 名字挑（4816~4835），客户端根本没这些编号，
    领到的技能在图鉴里查不到、图标也读不到，格子里只剩一片空白。
    固定按编号排序，随机结果才可复现。
    """
    from native946_court_lists import JING_SKILLS

    return sorted(JING_SKILLS)


def jing_skill_name(skill):
    from native946_court_lists import JING_SKILLS

    meta = JING_SKILLS.get(int(skill)) or {}
    return meta.get('name') or ('境技能' + str(skill))


def _install_jing(db, sid, skill):
    """把境特技写进「境」格：jing_books 记来源，innate_training 记等级与格位。

    格位固定 13（客户端第二行第六格），所以它不占普通打造格；base 取 -skill
    表示这是一条独立的境技能，不会隐藏守护原有的普通特技。
    """
    from native946_innate_training import schema as jing_schema

    jing_schema(db)
    for row in db.execute('SELECT skill FROM native_guardian_jing_books WHERE summon_id=?',
                          (sid,)).fetchall():
        db.execute('DELETE FROM native_innate_training WHERE summon_id=? AND skill=?',
                   (sid, row[0]))
    db.execute('DELETE FROM native_guardian_jing_books WHERE summon_id=?', (sid,))
    db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)',
               (sid, -skill, skill, JING_POSITION))
    db.execute('INSERT INTO native_innate_training(summon_id,skill,level,experience,rebirth,'
               'ascension,sanctification,position) VALUES(?,?,?,?,?,?,?,?) '
               'ON CONFLICT(summon_id,skill) DO UPDATE SET position=excluded.position',
               (sid, skill, 1, 0, 0, 0, 0, JING_POSITION))


def _world_broadcast(game, text, *, skip=None):
    """系统频道全服播报：走 c_sys_message(98)，纯文字、不带头像。

    原生客户端里系统播报（截图「【本机】xxx 在……」）就是 c_sys_message，
    聊天窗口只画一行文字，不带头像/头像框/称谓；只有玩家在频道里发言
    （s_public_chat → c_public_chat）才会画带头像的聊天项。之前误把播报
    改成 c_public_chat，结果播报被显示成「当前」频道的带头像消息，已改回。
    """
    from native946_codec import text_notice

    service = getattr(game, 'party_service', None)
    if service is None:
        return None
    try:
        with service.lock:
            targets = list(service.games.values())
        packet = text_notice(text)
        for other in targets:
            if other is skip:
                continue
            service.enqueue(other, packet)
    except (AttributeError, RuntimeError):
        return None
    return packet


def _guardian_label(kind):
    """播报里的守护品阶前缀：超级守护 / 珍稀守护 / 高级守护。"""
    from native946_rare_guardians import species_kind

    return {3: '超级守护', 13: '珍稀守护', 2: '高级守护'}.get(species_kind(kind), '守护')


def _green_pet_name(name):
    """截图口径：播报里的守护名一律绿色，名字后面恢复黄色正文。"""
    return '#G' + str(name) + '#n#Y'


def _original_pet_name(pet):
    """系统播报只说守护本名，玩家给守护改的名字不进全服频道。"""
    return species_name(int(pet['type']))


def _native_jing(game, sid, message):
    """境技能结算收尾：背包、守护列表、技能格面板都要重推，否则「境」格还是空的。

    内丹技能页读的是内丹列表（716）后再补画境技能格，只推 722 那页不会重画，
    所以这里把 714/706（守护列表与信息）和内丹、特技两份清单一起推一遍。
    """
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       game.summons.neidan_packet(sid),
                                       game.summons.stunt_packet(sid),
                                       *game.summons.info_packets(sid),
                                       screen_notice(message)))


def jing_open_menu(game, page=0):
    with game.progression.transaction(write=False) as db:
        rows = [pet for pet in _pets(game)
                if _eligible_jing(pet) and _jing_ready(db, pet['id'])]
    if not rows:
        return _menu(game, LI_CHUNFENG[1],
                     '你还没有已化境的飞升守护。守护要先飞升或升到185级，'
                     '再把化境提到 1 境 1 天以上，才能开启境技能格。',
                     [('返回', _back('li')), ('离开', _close())])
    body = '请选择要开启境技能的守护。当前武侯秘典与现金会在确认后扣除。'
    return _menu(game, LI_CHUNFENG[1], body,
                 _pet_choices(rows, page, 'jing_open_pet',
                              extra=[('返回', _back('li')), ('离开', _close())]))


def jing_open(game, sid, *, native=False):
    """开启境技能：扣 1 本武侯秘典 + 500 万现金，直接领悟到「境」技能格。"""
    cid = game.progression.cid
    token = token_hex(12)
    with game.progression.transaction() as db:
        pet = game.summons._owned(db, sid)
        if not _eligible_jing(pet):
            raise ValueError('守护须已飞升或达到185级才能开启境技能。')
        if not _jing_ready(db, sid):
            raise ValueError(JING_NEED_HUAJING)
        if _jing_books(db, sid):
            raise ValueError('该守护已经有境技能，请使用「境技能重悟」。')
        pool = _jing_pool()
        if not pool:
            raise ValueError('本机还没有可领悟的境特技，请联系维护者补数据。')
        consume_items(db, cid, ITEM_MIDIAN, 1)
        _pay_cash(db, cid, JING_ACTIVATE_CASH)
        skill = Random(token).choice(pool)
        _install_jing(db, sid, skill)
        pet_name = pet['name']
        pet_kind = pet['type']
    # 官方配色（对照客户端截图）：正文黄 #Y、守护名绿 #G、境技能名绿 #G、玩家名青 #c00FFFF。
    message = ('#Y您的守护' + _green_pet_name(pet_name)
               + '开启境技能成功，获得了#G' + jing_skill_name(skill) + '#n')
    # 官方播报：本人看屏幕提示，全服看系统频道（李淳风处开启）。
    # 全服频道只认守护本名，玩家自己改的名字只在本人界面/提示里显示。
    _world_broadcast(game, '#c00FFFF' + str(game.character['name']) + '#n'
                     + '#Y在李淳风处开启境技能时，给'
                     + _guardian_label(pet_kind) + _green_pet_name(_original_pet_name(pet))
                     + '开启了#G' + jing_skill_name(skill) + '#n#Y，真是可喜可贺！#n')
    if native:
        return _native_jing(game, sid, message)
    return _native_jing(game, sid, message)


def jing_reroll_menu(game, page=0):
    with game.progression.transaction(write=False) as db:
        rows = [pet for pet in _pets(game)
                if _jing_books(db, pet['id']) and _jing_ready(db, pet['id'])]
    if not rows:
        return _menu(game, LI_CHUNFENG[1],
                     '你的守护还没有已化境的境技能，无法重悟（未化境时「境」技能格不显示）。',
                     [('返回', _back('li')), ('离开', _close())])
    body = '请选择要重悟境技能的守护。重悟后会显示原技能与新技能，由你决定保留哪一个。'
    return _menu(game, LI_CHUNFENG[1], body,
                 _pet_choices(rows, page, 'jing_reroll_pet',
                              extra=[('返回', _back('li')), ('离开', _close())]))


def _reroll_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_jing_reroll_pending(
        character_id INTEGER PRIMARY KEY,
        summon_id INTEGER NOT NULL,
        old_skill INTEGER NOT NULL,
        new_skill INTEGER NOT NULL)''')


def _reroll_pending(db, cid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                      "AND name='native_jing_reroll_pending'").fetchone():
        return None
    row = db.execute('SELECT * FROM native_jing_reroll_pending WHERE character_id=?',
                     (cid,)).fetchone()
    return dict(row) if row is not None else None


def jing_reroll_start(game, sid, *, native=False):
    """点「重悟」：扣费并随机一个技能，但先弹当前/新技能对比，不直接替换。

    客户端路径：面板按钮 -> 4254(sid,1) -> 4256(sid,old,new,1) 弹结果面板
    -> 玩家点「保留原技能」/「使用新技能」 -> 4257(sid,0/1) 才结算。
    """
    cid = game.progression.cid
    token = token_hex(12)
    with game.progression.transaction() as db:
        pet = game.summons._owned(db, sid)
        if not _jing_ready(db, sid):
            raise ValueError(JING_NEED_HUAJING)
        current = _jing_books(db, sid)
        if not current:
            raise ValueError('该守护没有境技能，请先开启境技能。')
        _reroll_schema(db)
        pending = _reroll_pending(db, cid)
        if pending is not None and int(pending['summon_id']) == int(sid):
            # 上一次对比窗口没有选完（掉线、关窗）时不重复扣费、也不卡死：
            # 直接把原来那组「原技能 / 新技能」重新弹一次。
            old = int(pending['old_skill'])
            skill = int(pending['new_skill'])
            if native:
                from native946_court_native import jing_result_packet

                return (jing_result_packet(int(sid), old, skill),)
            body = ('本次重悟得到#G' + jing_skill_name(skill) + '#n。'
                    '#r请选择保留原来的#G' + jing_skill_name(old) + '#n，或使用新技能。')
            return _menu(game, LI_CHUNFENG[1], body,
                         [('使用新技能', _back('jing_reroll_choose', target=int(sid), choice=1)),
                          ('保留原技能', _back('jing_reroll_choose', target=int(sid), choice=0))])
        if pending is not None:
            # 上一次对比窗挂的是另一只守护：那只守护的机会已经付过费、玩家自己
            # 放弃了。这里丢掉旧记录继续走新的一轮，否则玩家永远卡在「上一次
            # 还没有选择」里，换哪只守护都开不了重悟。
            db.execute('DELETE FROM native_jing_reroll_pending WHERE character_id=?', (cid,))
        old = int(current[0]['skill'])
        pool = [int(skill) for skill in _jing_pool() if int(skill) != old]
        if not pool:
            raise ValueError('本机还没有可领悟的境特技，请联系维护者补数据。')
        consume_items(db, cid, ITEM_HUNSHI, 1)
        _pay_cash(db, cid, JING_RECAST_CASH)
        skill = Random(token).choice(pool)
        db.execute('INSERT INTO native_jing_reroll_pending VALUES(?,?,?,?)',
                   (cid, int(sid), old, skill))
    if native:
        from native946_court_native import jing_result_packet

        return (jing_result_packet(int(sid), old, skill),)
    body = ('本次重悟得到#G' + jing_skill_name(skill) + '#n。'
            '#r请选择保留原来的#G' + jing_skill_name(old) + '#n，或使用新技能。')
    return _menu(game, LI_CHUNFENG[1], body,
                 [('使用新技能', _back('jing_reroll_choose', target=int(sid), choice=1)),
                  ('保留原技能', _back('jing_reroll_choose', target=int(sid), choice=0))])


def jing_reroll_choose(game, sid, choice, *, native=False):
    """4257：玩家在对比窗口做出选择后才落库；0 保留，1 使用新技能。"""
    cid = game.progression.cid
    choice = int(choice)
    if choice not in (0, 1):
        raise ValueError('境技能重悟的选择无效。')
    with game.progression.transaction() as db:
        pet = game.summons._owned(db, sid)
        pending = _reroll_pending(db, cid)
        if pending is None or int(pending['summon_id']) != int(sid):
            raise ValueError('请先重新选择守护进行境技能重悟。')
        old = int(pending['old_skill'])
        skill = int(pending['new_skill'])
        if choice:
            _install_jing(db, sid, skill)
        db.execute('DELETE FROM native_jing_reroll_pending WHERE character_id=?', (cid,))
        pet_name, pet_kind = pet['name'], pet['type']
    if choice:
        message = ('#Y您的守护' + _green_pet_name(pet_name) + '境技能重悟成功，获得了#G'
                   + jing_skill_name(skill) + '#n')
        _world_broadcast(game, '#c00FFFF' + str(game.character['name']) + '#n'
                         + '#Y在李淳风处进行境技能重悟时，给'
                         + _guardian_label(pet_kind) + _green_pet_name(_original_pet_name(pet))
                         + '重悟了#G' + jing_skill_name(skill) + '#n#Y，真是可喜可贺！#n')
    else:
        message = ('#Y您的守护' + _green_pet_name(pet_name) + '保留了原来的'
                   + '#G' + jing_skill_name(old) + '#n。')
    return _native_jing(game, sid, message)


def jing_reroll(game, sid, *, native=False):
    """兼容原菜单入口：点重悟先进入保留/使用选择。"""
    return jing_reroll_start(game, sid, native=native)


def huahun_menu(game, page=0):
    rows = [pet for pet in _pets(game) if guardian_grade(pet['type']) == '超级']
    if not rows:
        return _menu(game, LI_CHUNFENG[1], '你还没有超级守护可以化魂。',
                     [('返回', _back('li')), ('离开', _close())])
    body = '#R超级守护化魂#n：化魂成功后该守护永久消失，获得5个超级守护魂石。'
    return _menu(game, LI_CHUNFENG[1], body,
                 _pet_choices(rows, page, 'huahun_pet',
                              extra=[('返回', _back('li')), ('离开', _close())]))


def huahun(game, sid, *, native=False):
    cid = game.progression.cid
    token = token_hex(12)
    with game.progression.transaction() as db:
        pet = game.summons._owned(db, sid)
        if guardian_grade(pet['type']) != '超级':
            raise ValueError('只有超级守护可以化魂。')
        if sid in _locked_summons(db, cid):
            raise ValueError('加锁的守护无法化魂，请先解锁。')
        name = pet['name']
        game.summons.release(sid)
        from native946_temp_inventory import award

        award(db, game.progression, 'huahun:' + token, {ITEM_HUNSHI: 5})
    message = name + '已化魂，获得超级守护魂石×5。'
    if native:
        return _native_done(game, message)
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       lichunfeng_menu(game, message)))


def choose_egg_summon(game, values):
    """2797 s_eggexc_choose_summon → 2796 c_eggexc_choose_summon。

    客户端「放入」输入框点确认后发 (sid, idx, kind)；服务端校验品阶/格位后
    原样回三位 number，客户端 handler 调 dlg_summon_egg:set_summon 把守护画进
    idx 号格。回包少了或字段不对，格子就一直空着。
    """
    from native946_court_lists import EGG_SACRIFICE, YUANSHEN_SACRIFICE

    if len(values) < 2:
        raise ValueError('请先在面板里选出要放入的守护。')
    sid = int(values[0] or 0)
    idx = int(values[1] or 0)
    kind = int(values[2]) if len(values) > 2 else 3
    if kind == 3:
        slots, grade, label = EGG_SACRIFICE, '超级', '神兽'
    elif kind == 2:
        slots, grade, label = YUANSHEN_SACRIFICE, '高级', '高守'
    else:
        raise ValueError('兑换面板类型无效，请重新打开面板。')
    # 高守面板只有一个格子，但客户端把它摆在中间 box2，idx 发的是 2；
    # 所以格位只校验 1..3，真正要收几只由兑换时的 slots 决定。
    if not 1 <= idx <= 3:
        raise ValueError('祭品格位无效，请重新打开面板。')
    with game.progression.transaction(write=False) as db:
        pet = game.summons._owned(db, sid)
    if pet is None:
        raise ValueError('祭品守护不存在，请重新打开面板。')
    if guardian_grade(pet['type']) != grade:
        raise ValueError('这只守护不是%s，不能放进%s格。' % (grade, label))
    from native946_court_native import EGG_REPLY
    from native946_codec import packet

    return packet(EGG_REPLY, ['number'] * 3, [sid, idx, kind])


def exchange_egg(game, ids, kind, *, native=True):
    """神兽蛋兑换 / 高级守护元神兑换（2800 面板的「兑换」按钮，2798 结算）。

    客户端把选中的祭品守护 id 一起传上来：
      kind=3 神兽蛋兑换      3 只超级守护 + 2000000 现金 → 1 个超级守护蛋（46525）
      kind=2 高级守护元神兑换 1 只高级守护 + 300000 现金 → 1 个高级守护元神（46882）
    按原生存放产出：兑换只给道具，守护由玩家自己右键/集齐 8 个开启，不再直接建守护。
    """
    from native946_court_lists import EGG_CASH, EGG_SACRIFICE, YUANSHEN_CASH, YUANSHEN_SACRIFICE

    cid = game.progression.cid
    kind = int(kind)
    if kind == 3:
        need, grade, cost, product, item_type = (EGG_SACRIFICE, '超级', EGG_CASH,
                                                 '神兽蛋', 46525)
    elif kind == 2:
        need, grade, cost, product, item_type = (YUANSHEN_SACRIFICE, '高级', YUANSHEN_CASH,
                                                 '高级守护元神', 46882)
    else:
        raise ValueError('兑换面板类型无效，请重新打开面板。')
    chosen = [int(value) for value in ids if int(value or 0)]
    if len(chosen) != need or len(set(chosen)) != need:
        raise ValueError('请先在面板里放满祭品守护。')
    token = token_hex(12)
    del token
    with game.progression.transaction() as db:
        pets = {pet['id']: pet for pet in _pets(game)}
        for sid in chosen:
            pet = pets.get(sid)
            if pet is None:
                raise ValueError('祭品守护不存在，请重新打开面板。')
            if guardian_grade(pet['type']) != grade:
                raise ValueError('祭品守护品阶不对，请重新打开面板。')
        if set(chosen) & set(_locked_summons(db, cid)):
            raise ValueError('加锁的守护不能当祭品，请先解锁。')
        _pay_cash(db, cid, cost)
        names = [pets[sid]['name'] for sid in chosen]
        for sid in chosen:
            game.summons.release(sid)
        from native946_guardian_acquisition import ITEMS as ACQ_ITEMS, GuardianAcquisition

        GuardianAcquisition(game)._give_item(db, item_type)
        label = ACQ_ITEMS[str(item_type)]['name']
    tip = '（右键使用可开启）' if kind == 3 else '（集齐8个右键使用可开启）'
    message = ('已用%s兑换%s，获得#G%s#n×1%s。'
               % ('、'.join(names), product, label, tip))
    if native:
        return _native_done(game, message)
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       screen_notice(message)))


# ---------------------------------------------------------------- 袁客师：炼技


def _book_rows(db, sid):
    from native946_skillbooks import raw_list

    return raw_list(db, sid)


def keshi_menu(game, text=None):
    body = (text or '') + ('学问之道，莫若勤奋。勤奋之道，莫若诚实。')
    return _menu(game, YUAN_KESHI[1], body,
                 [('珍稀守护进阶', _back('native_panel', key='upgrade')),
                  ('珍稀守护重置', _back('native_panel', key='reset')),
                  ('珍稀守护炼技', _back('native_panel', key='change')),
                  ('随便看看，你忙吧。', _close())])


def liangji_menu(game, page=0):
    rows = [pet for pet in _pets(game) if guardian_grade(pet['type']) == '珍稀']
    if not rows:
        return _menu(game, YUAN_KESHI[1], '你还没有珍稀守护，无法炼技。',
                     [('返回', _back('keshi')), ('离开', _close())])
    body = '请选择主位珍稀守护。'
    return _menu(game, YUAN_KESHI[1], body,
                 _pet_choices(rows, page, 'liangji_main',
                              extra=[('返回', _back('keshi')), ('离开', _close())]))


def liangji_main(game, sid):
    game.court_session = dict(main=int(sid))
    return liangji_second_menu(game, 0)


def liangji_second_menu(game, page=0):
    session = getattr(game, 'court_session', None) or {}
    main_id = session.get('main')
    if not main_id:
        raise ValueError('请先选择主位守护。')
    rows = [pet for pet in _pets(game) if pet['id'] != main_id
            and guardian_grade(pet['type']) == '超级']
    if not rows:
        return _menu(game, YUAN_KESHI[1], '没有可用于炼技的超级守护。',
                     [('返回', _back('keshi')), ('离开', _close())])
    body = '请选择副位超级守护（炼技后消失）。'
    return _menu(game, YUAN_KESHI[1], body,
                 _pet_choices(rows, page, 'liangji_second',
                              extra=[('重选主位', _back('liangji')), ('离开', _close())]))


def liangji_second_pick(game, sid):
    session = getattr(game, 'court_session', None) or {}
    main_id = session.get('main')
    if not main_id:
        raise ValueError('请先选择主位守护。')
    cid = game.progression.cid
    with game.progression.transaction(write=False) as db:
        main_books = _book_rows(db, main_id)
        second_books = _book_rows(db, sid)
    if not main_books:
        return _menu(game, YUAN_KESHI[1], '主位守护没有可被覆盖的打造技能格。',
                     [('返回', _back('liangji')), ('离开', _close())])
    if not second_books:
        return _menu(game, YUAN_KESHI[1], '副位守护没有可以转移的打造技能。',
                     [('返回', _back('liangji')), ('离开', _close())])
    session['second'] = int(sid)
    game.court_session = session
    body = ('主位技能格：' + '、'.join(str(row['skill']) + '（' + str(row['level']) + '级）'
                                    for row in main_books)
            + '#r副位技能：' + '、'.join(str(row['skill']) + '（' + str(row['level']) + '级）'
                                       for row in second_books)
            + '#r#Y确认后副守护消失，主位第一个技能格改为副位第一个技能。#n')
    return _menu(game, YUAN_KESHI[1], body,
                 [('确认炼技', dict(kind=ACTION, op='liangji_confirm')),
                  ('放弃', _back('liangji')), ('离开', _close())])


def liangji_confirm(game, *, native=False):
    session = getattr(game, 'court_session', None) or {}
    main_id, second_id = session.get('main'), session.get('second')
    if not (main_id and second_id):
        raise ValueError('炼技信息已失效，请重新开始。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        if main_id in _locked_summons(db, cid) or second_id in _locked_summons(db, cid):
            raise ValueError('加锁的守护无法炼技，请先解锁。')
        main = game.summons._owned(db, main_id)
        second = game.summons._owned(db, second_id)
        if guardian_grade(main['type']) != '珍稀' or guardian_grade(second['type']) != '超级':
            raise ValueError('炼技需要珍稀守护与超级守护。')
        main_books = _book_rows(db, main_id)
        second_books = _book_rows(db, second_id)
        if not main_books or not second_books:
            raise ValueError('双方都要有打造技能才能炼技。')
        taken_skill = {row['skill'] for row in main_books}
        taken_position = {row['position'] for row in main_books}
        source = next((row for row in second_books
                       if row['skill'] not in taken_skill
                       and row['position'] not in taken_position), None)
        if source is None:
            raise ValueError('副守护的技能与主守护的技能格全部冲突，请换一只副守护。')
        db.execute('INSERT INTO native_guardian_books(summon_id,skill,position,level,rebirth,'
                   'experience,expnext,tier,ascension,sanctification) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (main_id, source['skill'], source['position'], source['level'],
                    source['rebirth'], source['experience'], source['expnext'],
                    source['tier'], source['ascension'], source['sanctification']))
        name = second['name']
        game.summons.release(second_id)
    game.court_session = None
    message = ('炼技已成：' + name + '的' + str(source['skill'])
               + '号技能已转移到主位守护的技能格，副守护已消失。')
    if native:
        return _native_done(game, message)
    return game.defer_packets(lambda: (*game.progression.item_packets(),
                                       *game.summons.sync(),
                                       _menu(game, YUAN_KESHI[1],
                                             '炼技已成：' + name + '的' + str(source['skill'])
                                             + '号技能已转移到主位守护的技能格，副守护已消失。',
                                             [('继续炼技', _back('liangji')),
                                              ('离开', _close())])))


# ---------------------------------------------------------------- 入口


def menu(game, npc):
    """在 NpcServices.menu 里调用；只处理这三个 NPC，其它 NPC 返回 None。"""
    key = (npc['scene_id'], npc['npc_id'])
    if key == YUAN_TIANGANG:
        value = _read(game, TIANJIE_SYSTEM, TIANJIE_DEFAULTS)
        stage = int(value.get('stage', 0))
        progress = ('未领取' if not value.get('accepted') else
                    '九重天已过' if stage >= len(STAGES) else STAGES[stage]['title'])
        return _menu(game, npc['npc_id'],
                     '传说这大唐国土上，散落着一些有灵性的宝珠。宝珠分为青龙、朱雀、白虎、'
                     '玄武四类，若你有幸能收集到一种或几种，我可以引天地之灵气为你还原宝珠本来的模样，'
                     '你可有宝珠啊？',
                     [('我有宝珠，请你帮我还原', _back('native_panel', key='shengzhu')),
                      ('宝珠是啥？', _back('pearl_rules')),
                      ('我来祈福祭天', _back('native_panel', key='qitian')),
                      ('我来转换守护', _back('native_merge')),
                      ('兑换超级守护蛋', _back('native_panel', key='egg')),
                      ('兑换高级守护元神', _back('native_panel', key='shzl')),
                      ('离开', _close())])
    if key == LI_CHUNFENG:
        return lichunfeng_menu(game)
    if key == YUAN_KESHI:
        return keshi_menu(game)
    return None


def execute(game, nid, action):
    op = action.get('op')
    if op == 'root':
        return menu(game, dict(scene_id=YUAN_TIANGANG[0], npc_id=YUAN_TIANGANG[1]))
    if op == 'native_panel':
        from native946_court_native import open_panel

        return open_panel(action.get('key') or int(action.get('mid', 0)))
    if op == 'pearl':
        return _menu(game, YUAN_TIANGANG[1],
                     '圣珠还原需要先把宝珠交给本官，眼下本机还没有接通这道工序，'
                     '宝珠可先留着，等还原台修好再来。',
                     [('返回', _back('root')), ('离开', _close())])
    if op == 'pearl_rules':
        return _menu(game, YUAN_TIANGANG[1],
                     '宝珠分为青龙、朱雀、白虎、玄武四类，另有超级守护、高级守护、神兵石、'
                     '悔梦石、百花戏月镯碎片等物。收集到之后，本官可引天地之灵为你还原宝珠本来的模样。',
                     [('返回', _back('root')), ('离开', _close())])
    if op == 'huahun_rules':
        return _menu(game, LI_CHUNFENG[1],
                     '1、守护化魂需要使用一只守护超级守护进行；'
                     '#r2、化魂成功后用于化魂的超级守护将永久消失；'
                     '#r3、每次化魂可以获得3个高级守护内丹宝箱；'
                     '#r4、化魂获得的超级守护魂石可用境技能重悟。',
                     [('返回', _back('li')), ('离开', _close())])
    if op == 'native_merge':
        from native946_court_native import merge_panel

        return merge_panel()
    if op in ('native_upgrade', 'native_reset', 'native_trans'):
        from native946_court_native import open_panel

        return open_panel(op.split('_', 1)[1])
    if op == 'tianjie':
        return tianjie_menu(game)
    if op == 'tianjie_accept':
        return tianjie_accept(game)
    if op == 'tianjie_fight':
        return tianjie_start(game)
    if op == 'tianjie_reset':
        return tianjie_reset(game)
    if op == 'qifu':
        return qifu_menu(game)
    if op == 'qifu_divine':
        return qifu_divine(game)
    if op == 'qifu_pray':
        return qifu_pray(game)
    if op == 'qifu_rules':
        return qifu_rules(game)
    if op == 'merge':
        return merge_menu(game, page=action.get('page', 0))
    if op == 'merge_main':
        return merge_main(game, action['target'])
    if op == 'merge_grade':
        return merge_grade(game, action['grade'], action.get('page', 0))
    if op == 'merge_first':
        return merge_first(game, action['target'])
    if op == 'merge_second':
        return merge_second(game, action)
    if op == 'merge_confirm':
        return merge_confirm(game)
    if op == 'merge_main_again':
        session = getattr(game, 'court_session', None) or {}
        return merge_main(game, session['main'])
    if op == 'merge_grade_again':
        session = getattr(game, 'court_session', None) or {}
        return merge_grade(game, session['grade'])
    if op == 'li':
        return lichunfeng_menu(game)
    if op == 'jing_open':
        return jing_open_menu(game, action.get('page', 0))
    if op == 'jing_open_pet':
        if action.get('target') is None:
            return jing_open_menu(game, action.get('page', 0))
        return jing_open(game, action['target'])
    if op == 'jing_reroll':
        return jing_reroll_menu(game, action.get('page', 0))
    if op == 'jing_reroll_pet':
        if action.get('target') is None:
            return jing_reroll_menu(game, action.get('page', 0))
        return jing_reroll(game, action['target'])
    if op == 'jing_reroll_choose':
        return jing_reroll_choose(game, action['target'], action.get('choice', 0))
    if op == 'huahun':
        return huahun_menu(game, action.get('page', 0))
    if op == 'huahun_pet':
        if action.get('target') is None:
            return huahun_menu(game, action.get('page', 0))
        return huahun(game, action['target'])
    if op == 'keshi':
        return keshi_menu(game)
    if op == 'liangji':
        return liangji_menu(game, action.get('page', 0))
    if op == 'liangji_main':
        return liangji_main(game, action['target'])
    if op == 'liangji_second':
        if action.get('target') is None:
            return liangji_second_menu(game, action.get('page', 0))
        return liangji_second_pick(game, action['target'])
    if op == 'liangji_confirm':
        return liangji_confirm(game)
    raise ValueError('这个选项暂时不可用。')
