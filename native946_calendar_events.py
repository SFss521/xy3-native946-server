"""四个特殊活动的本机接入：科举乡试、神魔画像、天宝宝图、夺镖开箱。

资料与边界（详见 analysis/calendar-20261222/查证记录.md）：
  科举      报名官员、乡试考官、省试官员、放榜官员的 NPC 与场景取自 946 世界表；
            题目与分数线为本机题库（官方题库未下发）。
  神魔轶事录 画卷名称与文案取自 946 客户端英雄卡 INFO_YINGXIAO201508_CARD；
            官方卡片道具编号未下发，本机只做收藏册记录。
  物华天宝  领取人花十娘取自 946 活动控制器；宝图点位与奖励权重为本机规则。
  夺镖      三大镖局 NPC 取自 946 世界表；镖路轮换、护卫阵容与开箱奖励为本机规则。
"""

import json
from datetime import timedelta, timezone
from math import ceil
from pathlib import Path
from random import Random
from time import time

from native946_codec import packet, text_notice
from native946_calendar_activities import day, entry_row, scene_name, arrival
from native946_map import load_map
from native946_role_systems import save, state
from native946_wilderness import WildBattle

ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / 'native946_calendar_events_data.json').read_text('utf8'))
EXAM = DATA['exam']
PORTRAITS = DATA['portraits']
TREASURE = DATA['treasure']
ESCORT = DATA['escort']
EXAM_STATE = 'calendar_exam'
EXAM_BANK_PATH = Path(__file__).with_name('native946_exam_bank_official.json')
PORTRAIT_DAY = 'calendar_portrait_day'
PORTRAIT_BOOK = 'calendar_portrait_book'
TREASURE_STATE = 'calendar_treasure'
ESCORT_STATE = 'calendar_escort'
ESCORT_BOX = 'calendar_escort_box'
HK = timezone(timedelta(hours=8))
NAMES = ('御前文举', '神魔轶事录', '物华天宝', '夺镖')
EXAM_GIVERS = {tuple(row) for row in EXAM['givers']}
EXAM_INVIGILATORS = {tuple(row) for row in EXAM['invigilators']}
EXAM_OFFICERS = [tuple(row) for row in EXAM['invigilators']]
PROVINCIAL = tuple(EXAM['provincial'])
BOARD = tuple(EXAM['board'])
PALACE = tuple(EXAM['palace'])
PORTRAIT_GIVER = tuple(PORTRAITS['giver'])
TREASURE_GIVER = tuple(TREASURE['giver'])
ESCORT_GIVERS = {tuple(ESCORT['giver']), *(tuple(row) for row in ESCORT['masters'])}
SPOT_NPC = int(TREASURE['spot_npc'])
SQUAD_NPC = int(ESCORT['squad_npc'])


def clock():
    """与限时活动共用一个时间入口，测试与热更只改一处。"""
    from native946_calendar_activities import clock as now

    return now()


def wanted(name):
    return name in NAMES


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


def _actions(game, kind, name, choices):
    game.dialog_actions = [dict(kind='calendar_event', name=name, event=kind, **action)
                           for _, action in choices]
    return [label for label, _ in choices]


def _requirements(game, name):
    from native946_activity_entrances import requirement_failures

    row = entry_row(name)
    if row is None:
        return []
    # 组队条件沿用限时活动的本机放宽口径，等级与其他条件仍按原版。
    return [value for value in requirement_failures(game, row)
            if '组队' not in value and value != '需单人参加']


def _open(name):
    from native946_activity_entrances import is_open

    row = entry_row(name)
    return bool(row) and is_open(row, clock())


def _schedule(name):
    from native946_activity_entrances import schedule_text, status_text

    row = entry_row(name)
    if row is None:
        return ''
    return f'原版排期：{schedule_text(row)}#r今日状态：{status_text(row, clock())}'


def _reward_name(kind):
    from native946_activities import RULES
    from native946_progression import DATA

    name = RULES['item_metadata'].get(str(kind), {}).get('name')
    if name:
        return name
    return (DATA['items'].get(str(kind)) or {}).get('name') or f'道具 {kind}'


def _roll(pool, seed):
    total = sum(row[2] for row in pool)
    point = Random(seed).randrange(total)
    for kind, amount, weight in pool:
        if point < weight:
            return int(kind), int(amount)
        point -= weight
    return int(pool[-1][0]), int(pool[-1][1])


def _grant(db, game, origin, experience, gold, drops=None):
    game.characters.settle_battle(game.character['owner'], game.progression.cid, origin, True,
                                  experience=experience, gold=gold, advance_quest=False)
    if drops:
        from native946_temp_inventory import award

        award(db, game.progression, origin, drops)


def _record(db, cid, key, value):
    save(db, cid, key, value)


def _read(db, cid, key):
    return state(db, cid, key, {}) or {}


def _today(db, cid, key):
    value = _read(db, cid, key)
    return value if value.get('day') == day() else {}


# ---------------------------------------------------------------- 科举（御前文举）

def _exam_state(db, cid):
    return _today(db, cid, EXAM_STATE)


def _validate_exam_rows(rows):
    """校验外部题库行：类别必须属于官方 14 类，选项与答案下标必须有效。"""
    valid = []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        category = row.get('category')
        text = row.get('text')
        options = row.get('options')
        answer = row.get('answer')
        if category not in EXAM['categories'] or not isinstance(text, str) or not text.strip():
            continue
        if not isinstance(options, list) or len(options) < 2 or \
                not all(isinstance(option, str) and option for option in options) or \
                len(set(options)) != len(options):
            continue
        if type(answer) is not int or not 0 <= answer < len(options):
            continue
        valid.append(dict(category=category, text=text, options=list(options), answer=answer,
                          source=str(row.get('source') or '官方题库')))
    return valid


EXAM_BANK_STATUS = {'loaded': 0, 'error': '', 'skipped': 0}


def _exam_bank_status_text():
    rows = _exam_questions()
    status = EXAM_BANK_STATUS
    if status['error']:
        return f'官方题库文件加载失败（{status["error"]}），暂用内置 {len(EXAM["questions"])} 题'
    if status['loaded'] or status['skipped']:
        skipped = f'（忽略无效或重复 {status["skipped"]} 题）' if status['skipped'] else ''
        return f'已并入官方题库 {status["loaded"]} 题{skipped}，当前共 {len(rows)} 题'
    return f'未启用外挂题库，内置 {len(EXAM["questions"])} 题'


def _exam_bank():
    """内置题库 + 可选官方题库文件（存在即并入，重复题按类别+题干去重）。"""
    rows = list(EXAM['questions'])
    EXAM_BANK_STATUS.update(loaded=0, error='', skipped=0)
    if EXAM_BANK_PATH.exists():
        try:
            extra = json.loads(EXAM_BANK_PATH.read_text('utf8'))
            if not isinstance(extra, list):
                raise ValueError('题库文件根节点必须是数组')
        except (ValueError, OSError) as exc:
            EXAM_BANK_STATUS['error'] = str(exc)[:60] or '格式错误'
            return rows
        seen = {(row['category'], row['text']) for row in rows}
        added = []
        for row in _validate_exam_rows(extra):
            key = (row['category'], row['text'])
            if key in seen:
                continue
            seen.add(key)
            added.append(row)
        EXAM_BANK_STATUS['loaded'] = len(added)
        EXAM_BANK_STATUS['skipped'] = len(extra) - len(added)
        rows += added
    return rows


def _exam_questions():
    return _exam_bank()


def _exam_categories():
    return list(EXAM['categories'])


def _exam_pool(category):
    return [index for index, row in enumerate(_exam_questions()) if row['category'] == category]


def presented(index, seed=''):
    """一道题在对话里的选项顺序：按“题目 + 本次考试”打乱，换一次考试顺序就不同。"""
    row = _exam_questions()[index]
    options = list(row['options'])
    order = list(range(len(options)))
    Random(f'exam-{seed}-{index}' if seed else f'exam-{index}').shuffle(order)
    shown = [options[position] for position in order]
    return row['text'], shown, order.index(int(row['answer']))


def _exam_seed(value):
    """同一次考试内选项顺序稳定，不同难度/次数/阶段/考官彼此不同。"""
    return (f'{value.get("difficulty")}:{len(value.get("used") or [])}:{value.get("stage")}:'
            f'{value.get("officer")}:{value.get("category")}')


def _exam_pick_question(category, slot):
    pool = _exam_pool(category)
    return pool[Random(f'exam-q:{category}:{slot}').randrange(len(pool))]


def _exam_officer_index(scene, nid):
    """乡试考官在 946 世界表里的序号（0 起），非考官返回 None。"""
    key = (scene, nid)
    for index, row in enumerate(EXAM_OFFICERS):
        if row == key:
            return index
    return None


def _exam_officer_count():
    return int(EXAM.get('officer_questions') or 6)


def _exam_town_question(value):
    """乡试某位考官的 6 道题：按考官与所选题类抽取，同一次考试内固定。"""
    officer = int(value.get('officer') or 0)
    category = value.get('category')
    pool = _exam_pool(category)
    count = min(_exam_officer_count(), len(pool))
    picks = Random(f'exam-town:{value.get("cid")}:{day()}:{officer}:{category}').sample(pool, count)
    return picks[min(int(value.get('index') or 0), count - 1)]


def _exam_town_required(difficulty):
    """乡试过关题数：十位考官总题数 × 难度比例，向上取整（比例为本机规则）。"""
    total = len(EXAM_OFFICERS) * _exam_officer_count()
    ratio = float(EXAM.get('town_pass_ratio', {}).get(difficulty) or 1)
    return min(total, max(1, int(ceil(total * ratio))))


def _exam_palace_picks(cid):
    """殿试 30 道（官方公告）：按当天从整份题库抽取，同场互不重复。"""
    total = int(EXAM['palace_questions'])
    bank = _exam_questions()
    rng = Random(f'exam-palace:{cid}:{day()}')
    return rng.sample(range(len(bank)), min(total, len(bank)))


def _exam_palace_question(cid, slot):
    picks = _exam_palace_picks(cid)
    return picks[min(int(slot), len(picks) - 1)]


def _exam_provincial_count(category):
    """省试：官方为“所选类别全部题目”，本机按该类别题库题量出题。"""
    return max(1, len(_exam_pool(category)))


def _exam_province_picks(value):
    """省试题目：该类别全部题目按当天打乱顺序出现，同场不重复。"""
    category = value['category']
    pool = _exam_pool(category)
    rng = Random(f'exam-province:{value.get("cid")}:{day()}:{category}')
    return rng.sample(pool, len(pool))


def _exam_provincial_title(category):
    return (EXAM.get('province_titles') or {}).get(category) or '省试全对'


def _exam_plan(cid, difficulty):
    town = int(EXAM['difficulty'][difficulty]['categories'])
    categories = _exam_categories()
    rng = Random(f'exam-cats:{cid}:{day()}:{difficulty}')
    return rng.sample(categories, town), rng.sample(categories, int(EXAM['province_pick']))


def _exam_now(db, cid):
    value = _exam_state(db, cid)
    return value or None


def _exam_active(value):
    return value.get('stage') in ('town_pick', 'town', 'province_pick', 'province', 'palace')


def _exam_question_of(value):
    stage = value.get('stage')
    index = int(value.get('index') or 0)
    if stage == 'town':
        if value.get('officer') is None and value.get('cats'):
            # 旧存档：按难度抽 2/3/4 类，每类一题。
            return _exam_pick_question(value['cats'][index], index)
        return _exam_town_question(value)
    if stage == 'province':
        picks = _exam_province_picks(value)
        return picks[min(index, len(picks) - 1)]
    if stage == 'palace':
        return _exam_palace_question(value.get('cid'), index)
    return None


def _exam_palace_open():
    now = clock()
    return 21 * 60 <= now.hour * 60 + now.minute < 22 * 60


def _exam_claim_open():
    now = clock()
    return now.hour >= 22 or now.hour < 10


def _exam_titles(score):
    """单机没有全服排名，按殿试错题数折算名次（本机规则）。"""
    wrong = max(0, _exam_palace_total() - int(score))
    return ('新科状元', '新科榜眼', '新科探花')[wrong] if wrong < 3 else '新科进士'


def _exam_palace_total():
    return int(EXAM['palace_questions'])


def _exam_town_menu(game, nid, value, name):
    """乡试：10 位考官，每位 3 类考题、6 道题，答完一位换下一位。"""
    scene = game.character['map_id']
    officer = _exam_officer_index(scene, nid)
    done = [int(index) for index in value.get('officers') or ()]
    total = len(EXAM_OFFICERS)
    count = _exam_officer_count()
    score = int(value.get('town_score') or 0)
    if officer is None:
        choices = [('离开', dict(op='close'))]
        return game.menu(f'科举·乡试#r请到乡试考官处答题（大唐东、长安、皇城共 {total} 位考官）。'
                         f'#r已考 {len(done)}/{total} 位，答对 {score} 题。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    current = value.get('officer')
    if current is not None and int(current) != officer:
        choices = [('离开', dict(op='close'))]
        return game.menu(f'科举·乡试#r请先答完第 {int(current) + 1} 位考官的 {count} 道题。'
                         f'#r已考 {len(done)}/{total} 位，答对 {score} 题。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    if officer in done:
        choices = [('离开', dict(op='close'))]
        return game.menu(f'科举·乡试#r这位考官已经考过，请前往其他考官。'
                         f'#r已考 {len(done)}/{total} 位，答对 {score} 题。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    if value.get('stage') == 'town_pick':
        categories = EXAM['officer_categories'][officer]
        choices = [(f'{category}类', dict(op='exam_officer_pick', category=category))
                   for category in categories]
        choices += [('放弃本次科举', dict(op='exam_quit')), ('离开', dict(op='close'))]
        return game.menu(f'科举·乡试#r第 {officer + 1}/{total} 位考官：'
                         f'请从 {len(categories)} 类考题中选一类作答（每类 {count} 道题）。'
                         f'#r已考 {len(done)}/{total} 位，答对 {score} 题。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    return None


def _exam_menu(game, nid):
    scene = game.character['map_id']
    with game.progression.transaction(write=False) as db:
        value = _exam_now(db, game.progression.cid)
    name = '御前文举'
    stage = (value or {}).get('stage')
    if stage == 'done':
        return _notice(game, '今日科举已经放榜领奖，明天再来。')
    if not value or stage in ('failed', None):
        used = list((value or {}).get('used') or [])
        left = int(EXAM['attempts']) - len(used)
        total = len(EXAM_OFFICERS) * _exam_officer_count()
        text = ('科举报名#r' + _schedule(name) +
                f'#r每天 {int(EXAM["attempts"])} 次科举机会，已用 {len(used)} 次，剩余 {left} 次。'
                f'#r官方流程：乡试共 {len(EXAM_OFFICERS)} 位考官，每位有 3 类考题、'
                f'{_exam_officer_count()} 道考题（共 {total} 题），答完一位考官再换下一位。'
                f'#r难度只决定乡试过关题数；重复选择已答过的难度需交 {int(EXAM["retry_fee"])} 两。'
                '#r流程：乡试 → 省试（自选一类，答完该类全部题目）→ 殿试（21:00-22:00 于宫城李世民处）'
                f'→ 22:00 后放榜领奖。殿试共 {_exam_palace_total()} 道题。'
                '#r官方规则：省试全对得对应称谓并直通殿试；未全对按答对与用时排名，共 800 名进殿试'
                '（单机不设名额限制）。'
                '#r本机说明：题目为本机题库；乡试过关题数、省试未全对的录取线与殿试名次折算为本机规则'
                '（殿试错 0 题状元、错 1 题榜眼、错 2 题探花、其余进士）。'
                f'#r题库状态：{_exam_bank_status_text()}')
        choices = []
        if left > 0:
            for difficulty in EXAM['difficulty']:
                fee = int(EXAM['retry_fee']) if difficulty in used else 0
                choices.append((f'{difficulty}（乡试 {total} 题，答对 {_exam_town_required(difficulty)} 题过关'
                                + (f'，需 {fee} 两）' if fee else '）'),
                                dict(op='exam_register', difficulty=difficulty)))
        else:
            text += '#r今日科举次数已用完。'
        choices += [('了解科举流程', dict(op='exam_help')), ('离开', dict(op='close'))]
        return game.menu(text, _actions(game, 'exam', name, choices), nid, speaker=nid)
    if stage == 'done':
        return _notice(game, '今日科举已经放榜领奖，明天再来。')
    if stage == 'failed':
        return _notice(game, f'本次科举已落榜（答对{value.get("score", 0)}题）。'
                             f'#r今日剩余机会 {int(EXAM["attempts"]) - len(value.get("used") or [])} 次。')
    if stage == 'passed':
        title = value.get('title') or '新科进士'
        choices = [('查看放榜', dict(op='exam_board')), ('离开', dict(op='close'))]
        extra = f'（省试称谓：{value["province_title"]}）' if value.get('province_title') else ''
        return game.menu(f'科举#r殿试结果：{title}{extra}。'
                         '22:00 至次日 10:00 到长安找放榜官员方邦领奖。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    if stage == 'palace':
        if (scene, nid) != PALACE:
            choices = [('离开', dict(op='close'))]
            return game.menu('科举#r殿试需到宫城（188,74）找李世民。',
                             _actions(game, 'exam', name, choices), nid, speaker=nid)
        if not _exam_palace_open():
            return _notice(game, '殿试时间为每天 21:00-22:00，请按时到宫城参加。')
    elif stage in ('town_pick', 'town'):
        replied = _exam_town_menu(game, nid, value, name)
        if replied is not None:
            return replied
    elif stage in ('province_pick', 'province') and (scene, nid) != PROVINCIAL:
        choices = [('离开', dict(op='close'))]
        return game.menu('科举#r乡试已经通过，请到皇城找省试官员虞世南参加省试。',
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    if stage == 'province_pick':
        choices = [(f'{category}类', dict(op='exam_pick', category=category))
                   for category in value['province']]
        choices.append(('离开', dict(op='close')))
        return game.menu('科举·省试#r省试共十四类考题，本次随机出现八类，请选择一类的题目作答'
                         '（答完该类全部题目；全部答对可获得对应称谓并直通殿试）：'
                         '#r' + '、'.join(value['province']),
                         _actions(game, 'exam', name, choices), nid, speaker=nid)
    question = _exam_question_of(value)
    title, options, _ = presented(question, _exam_seed(value))
    row = _exam_questions()[question]
    if stage == 'town':
        officer = int(value.get('officer') or 0)
        if value.get('officer') is None:
            label = f'乡试·{row["category"]}（第{int(value["index"]) + 1}题）'
        else:
            label = (f'乡试·{row["category"]}（第{officer + 1}/{len(EXAM_OFFICERS)}位考官，'
                     f'第{int(value["index"]) + 1}/{_exam_officer_count()}题）')
    elif stage == 'province':
        count = _exam_provincial_count(value['category'])
        label = f'省试·{row["category"]}（第{int(value["index"]) + 1}/{count}题）'
    else:
        label = f'殿试（第{int(value["index"]) + 1}/{_exam_palace_total()}题）'
    text = (f'科举·{label}#r{title}#r已答对{value.get("score", 0)}题。')
    choices = [(option, dict(op='exam_answer', question=question, choice=position))
               for position, option in enumerate(options)]
    choices.append(('放弃本次科举', dict(op='exam_quit')))
    return game.menu(text, _actions(game, 'exam', name, choices), nid, speaker=nid)


def _exam_register(game, nid, difficulty=None):
    name = '御前文举'
    difficulty = difficulty if difficulty in EXAM['difficulty'] else next(iter(EXAM['difficulty']))
    if not _open(name):
        return _notice(game, f'科举目前未开放。#r{_schedule(name)}')
    failures = _requirements(game, name)
    if failures:
        return _notice(game, '还不能报名科举：#r' + '#r'.join(failures))
    if game.party_service.team(game.progression.cid) is not None:
        return _notice(game, '本机科举为单人流程，请先退出队伍。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        value = _exam_now(db, cid) or {}
        if value.get('stage') in ('town_pick', 'town', 'province_pick', 'province', 'palace', 'passed'):
            return _notice(game, '当前还有未完成的科举，请先考完或放弃。')
        used = list(value.get('used') or [])
        if len(used) >= int(EXAM['attempts']):
            return _notice(game, '今日科举次数已用完，明天再来。')
        fee = int(EXAM['retry_fee']) if difficulty in used else 0
        if fee:
            gold = int(db.execute('SELECT gold FROM characters WHERE id=?', (cid,)).fetchone()[0])
            if gold < fee:
                return _notice(game, f'重复选择「{difficulty}」难度需要 {fee} 两，金钱不足。')
            db.execute('UPDATE characters SET gold=gold-? WHERE id=?', (fee, cid))
        cats, province = _exam_plan(cid, difficulty)
        _record(db, cid, EXAM_STATE, dict(day=day(), stage='town_pick', index=0, score=0,
                                          difficulty=difficulty, cats=cats, province=province,
                                          officer=None, officers=[], category='',
                                          used=[*used, difficulty], cid=cid,
                                          started=int(time())))
    game.progression._cached_snapshot = None
    game.dialog_open = False
    game.dialog_actions = []
    extra = f'，扣除 {fee} 两' if fee else ''
    return (text_notice(f'已报名「{difficulty}」难度科举{extra}。'
                        f'请到大唐东、长安、皇城的 {len(EXAM_OFFICERS)} 位乡试考官处答题，'
                        f'每位考官有 3 类考题、{_exam_officer_count()} 道题。'),
            ) + tuple(game.progression.task_packets())


def _exam_pick(game, nid, category):
    with game.progression.transaction() as db:
        value = _exam_now(db, game.progression.cid)
        if not value or value.get('stage') != 'province_pick':
            raise ValueError('当前不能选择省试类别。')
        if category not in value['province']:
            raise ValueError('本次省试没有这一类题目。')
        _record(db, game.progression.cid, EXAM_STATE,
                dict(value, stage='province', category=category, index=0))
    return _exam_menu(game, nid)


def _exam_officer_pick(game, nid, category):
    """乡试选类：每位考官提供 3 类考题，选定后答满 6 道再换下一位考官。"""
    officer = _exam_officer_index(game.character['map_id'], nid)
    with game.progression.transaction() as db:
        value = _exam_now(db, game.progression.cid)
        if not value or value.get('stage') != 'town_pick' or officer is None:
            raise ValueError('当前不能选择乡试类别。')
        if officer in [int(index) for index in value.get('officers') or ()]:
            raise ValueError('这位考官已经考过。')
        current = value.get('officer')
        if current is not None and int(current) != officer:
            raise ValueError('请先答完当前考官的题目。')
        if category not in EXAM['officer_categories'][officer]:
            raise ValueError('这位考官没有这一类题目。')
        _record(db, game.progression.cid, EXAM_STATE,
                dict(value, stage='town', officer=officer, category=category, index=0))
    return _exam_menu(game, nid)


def _exam_answer(game, nid, question, choice):
    scene = game.character['map_id']
    with game.progression.transaction() as db:
        value = _exam_now(db, game.progression.cid)
        if not value or value.get('stage') not in ('town', 'province', 'palace'):
            raise ValueError('当前没有进行中的科举。')
        index = int(value.get('index') or 0)
        expected = _exam_question_of(value)
        if expected is None or int(question) != int(expected):
            raise ValueError('题目已经变化，请重新与考官交谈。')
        stage = value['stage']
        placed = (scene, nid) in EXAM_INVIGILATORS if stage == 'town' else             ((scene, nid) == PROVINCIAL if stage == 'province' else (scene, nid) == PALACE)
        if not placed:
            raise ValueError('请到对应的考官处答题。')
        if stage == 'town' and value.get('officer') is not None and \
                _exam_officer_index(scene, nid) != int(value['officer']):
            raise ValueError('请到当前考官处答题。')
        if stage == 'palace' and not _exam_palace_open():
            raise ValueError('殿试时间为 21:00-22:00。')
        _, options, answer = presented(int(question), _exam_seed(value))
        if type(choice) is not int or not 0 <= choice < len(options):
            raise ValueError('答案无效。')
        score = int(value.get('score') or 0) + (1 if choice == answer else 0)
        index += 1
        title = value.get('title') or ''
        town_score = int(value.get('town_score') or 0)
        province_score = int(value.get('province_score') or 0)
        palace_score = int(value.get('palace_score') or 0)
        hit = 1 if choice == answer else 0
        streak = int(value.get('streak') or 0) + 1 if hit else 0
        officer = value.get('officer')
        officers = [int(row) for row in value.get('officers') or ()]
        category = value.get('category') or ''
        province_title = value.get('province_title') or ''
        if stage == 'town' and hit and streak >= 2:
            # 官网：乡试连续答对可获得额外经验（数值为本机规则）
            bonus = int(EXAM.get('streak_experience') or 0) * (streak - 1)
            if bonus:
                _grant(db, game, f'exam-streak:{day()}:{officer}:{index}', bonus, 0)
        if stage == 'town':
            town_score += hit
            if officer is None and value.get('cats'):
                # 旧存档：按难度抽 2/3/4 类，每类一题。
                need = int(EXAM['difficulty'][value['difficulty']]['pass'])
                if index >= len(value['cats']):
                    stage = 'province_pick' if town_score >= need else 'failed'
            elif index >= _exam_officer_count():
                officers.append(int(officer or 0))
                officer = None
                category = ''
                index = 0
                if len(officers) >= len(EXAM_OFFICERS):
                    need = _exam_town_required(value['difficulty'])
                    stage = 'province_pick' if town_score >= need else 'failed'
                else:
                    stage = 'town_pick'
        elif stage == 'province':
            province_score += hit
            count = _exam_provincial_count(value['category'])
            if index >= count:
                # 官网：答对所选类别全部题目给特殊称谓并直通殿试；未全对按名次
                # （单机没有全服排名，沿用“最多错 1 题仍可进殿试”的本机规则）。
                stage = 'palace' if province_score >= count - 1 else 'failed'
                if stage == 'palace':
                    index = 0
                    if province_score >= count:
                        province_title = _exam_provincial_title(value['category'])
        else:
            palace_score += hit
            if index >= _exam_palace_total():
                title = _exam_titles(palace_score)
                stage = 'passed'
        _record(db, game.progression.cid, EXAM_STATE,
                dict(value, stage=stage, index=index, score=score, title=title, streak=streak,
                     officer=officer, officers=officers, category=category,
                     province_title=province_title,
                     town_score=town_score, province_score=province_score, palace_score=palace_score))
    return _exam_menu(game, nid)


def _exam_board(game, nid):
    if (game.character['map_id'], nid) != BOARD:
        return _notice(game, '请到长安找放榜官员方邦查看放榜。')
    with game.progression.transaction() as db:
        value = _exam_now(db, game.progression.cid)
        if not value or value.get('stage') != 'passed':
            return _notice(game, '今日没有可放榜的科举成绩。')
        if not _exam_claim_open():
            return _notice(game, '放榜领奖时间为 22:00 至次日 10:00，请到时间再来。')
        title = value.get('title') or '新科进士'
        experience = int(EXAM['experience'])
        gold = int(EXAM['gold'])
        drops = {int(EXAM['palace_reward']): 1} if title == '新科状元' else {}
        _grant(db, game, 'exam:' + day(), experience, gold, drops or None)
        _record(db, game.progression.cid, EXAM_STATE,
                dict(value, stage='done', claimed=int(time())))
    game.progression._cached_snapshot = None
    started = int(value.get('started') or time())
    spend = max(0, int(time()) - started)
    text = (f'科举放榜：{title}！经验+{experience}、现金+{gold}'
            f'（本场用时 {spend // 60} 分 {spend % 60} 秒，官方按答对多且耗时短排名）')
    if drops:
        text += f'，并获御赐{_reward_name(int(EXAM["palace_reward"]))}×1'
    return (_notice(game, text + '。'), *game.progression.item_packets(), *game.sync_progression())


def _exam_quit(game, nid):
    with game.progression.transaction() as db:
        value = _exam_now(db, game.progression.cid)
        if value:
            _record(db, game.progression.cid, EXAM_STATE,
                    dict(value, stage='failed'))
    left = max(0, int(EXAM['attempts']) - len(value.get('used') or [])) if value else 0
    return _notice(game, f'已放弃本次科举，今日还可报名 {left} 次。')


# ------------------------------------------------------------ 神魔轶事录（画像）

def _portrait_book(db, cid):
    value = _read(db, cid, PORTRAIT_BOOK)
    return [name for name in value.get('collected') or ()]


def _portrait_cards():
    return [row for row in PORTRAITS['cards']]


def _portrait_menu(game, nid):
    name = '神魔轶事录'
    with game.progression.transaction(write=False) as db:
        drawn = _today(db, game.progression.cid, PORTRAIT_DAY)
        book = _portrait_book(db, game.progression.cid)
    total = len(_portrait_cards())
    text = ('神魔轶事录#r' + _schedule(name) +
            f'#r已收录画像 {len(book)}/{total}。' +
            ('#r今日已领取画像。' if drawn else '#r今日还没有领取画像。') +
            '#r本机说明：画像名称与文案取自 946 客户端英雄卡；官方卡片道具编号未下发，'
            '本机只做收藏册记录，不发放道具。')
    choices = []
    if not drawn:
        choices.append(('领取今日画像', dict(op='portrait_draw')))
    else:
        choices.append(('欣赏今日画像', dict(op='portrait_show')))
    choices.extend([('查看收藏册', dict(op='portrait_book')),
                    ('离开', dict(op='close'))])
    return game.menu(text, _actions(game, 'portrait', name, choices), nid, speaker=nid)


def _portrait_draw(game, nid):
    name = '神魔轶事录'
    if not _open(name):
        return _notice(game, f'神魔轶事录目前未开放。#r{_schedule(name)}')
    failures = _requirements(game, name)
    if failures:
        return _notice(game, '还不能参加神魔轶事录：#r' + '#r'.join(failures))
    cid = game.progression.cid
    with game.progression.transaction() as db:
        drawn = _today(db, cid, PORTRAIT_DAY)
        if drawn:
            return _notice(game, '今日的画像已经领取。')
        book = _portrait_book(db, cid)
        pool = [row['name'] for row in _portrait_cards() if row['name'] not in book]
        if not pool:
            return _notice(game, '收藏册已经集齐全部画像。')
        pick = Random(f'portrait:{cid}:{day()}').choice(sorted(pool))
        card = next(row for row in _portrait_cards() if row['name'] == pick)
        _record(db, cid, PORTRAIT_BOOK, dict(collected=[*book, pick]))
        _record(db, cid, PORTRAIT_DAY, dict(day=day(), name=pick, drawn=int(time())))
        experience = int(PORTRAITS['experience_per_card'])
        _grant(db, game, f'portrait:{day()}:{pick}', experience, 0)
        card_kind = int(card.get('kind') or 0)
        if card_kind:
            _grant(db, game, f'portrait-card:{day()}:{pick}', 0, 0, {card_kind: 1})
    game.progression._cached_snapshot = None
    extra = f'，获得画像道具×1' if int(card.get('kind') or 0) else ''
    return (_notice(game, f'获得画像【{pick}】{extra}，经验+{experience}。\n{card["desc"]}'),
            *game.progression.item_packets(), *game.sync_progression())


def _portrait_show(game, nid):
    with game.progression.transaction(write=False) as db:
        drawn = _today(db, game.progression.cid, PORTRAIT_DAY)
    if not drawn:
        return _notice(game, '今日还没有领取画像。')
    card = next((row for row in _portrait_cards() if row['name'] == drawn['name']), None)
    if card is None:
        return _notice(game, '画像记录缺失。')
    return (_notice(game, f'【{card["name"]}】\n{card["desc"]}'),)


def _portrait_book_show(game, nid):
    with game.progression.transaction(write=False) as db:
        book = _portrait_book(db, game.progression.cid)
    total = len(_portrait_cards())
    if not book:
        return _notice(game, f'收藏册还是空的（0/{total}）。')
    lines = [f'· {name}' for name in book]
    return (_notice(game, f'神魔轶事录收藏册（{len(book)}/{total}）#r' + '#r'.join(lines)),)


# ------------------------------------------------- 夺镖（官网规则版，覆盖上方旧实现）

def _bag_count(db, cid, kind):
    row = db.execute('SELECT COALESCE(SUM(amount), 0) FROM inventory WHERE character_id=? AND type=?',
                     (cid, int(kind))).fetchone()
    return int(row[0] or 0)


def _bag_take(db, cid, kind, amount=1):
    need = int(amount)
    rows = db.execute('SELECT page, slot, amount FROM inventory WHERE character_id=? AND type=? AND amount>0',
                      (cid, int(kind))).fetchall()
    for page, slot, have in rows:
        if need <= 0:
            break
        used = min(int(have), need)
        if used >= int(have):
            db.execute('DELETE FROM inventory WHERE character_id=? AND type=? AND page=? AND slot=?',
                       (cid, int(kind), page, slot))
        else:
            db.execute('UPDATE inventory SET amount=amount-? WHERE character_id=? AND type=? AND page=? AND slot=?',
                       (used, cid, int(kind), page, slot))
        need -= used
    return need <= 0


def _escort_scene(rebirth):
    table = ESCORT['rebirth_scene']
    return int(table.get(str(min(int(rebirth), 2))) or table['0'])


def _escort_name(scene):
    return ESCORT['scene_names'].get(str(scene)) or scene_name(scene)


def _escort_rebirth(game):
    return int(game.progression.snapshot().get('rebirth') or 0)


def _escort_windows():
    return [(int(row[0]), int(row[1])) for row in ESCORT['official_windows']]


def _escort_open():
    now = clock()
    if now.isoweekday() != int(ESCORT['weekday']):
        return False
    minutes = now.hour * 60 + now.minute
    return any(start <= minutes < end for start, end in _escort_windows())


def _escort_window_text():
    parts = [f'{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}'
             for start, end in _escort_windows()]
    return '每周一 ' + '、'.join(parts)


def _escort_box_state(db, cid):
    return _today(db, cid, ESCORT_BOX)


def _escort_steps(buried):
    step = int(ESCORT['box_step_minutes']) * 60
    return max(0, min(6, (int(clock().timestamp()) - int(buried)) // step))


def _escort_menu(game, nid):
    name = '夺镖'
    cid = game.progression.cid
    scene = _escort_scene(_escort_rebirth(game))
    with game.progression.transaction(write=False) as db:
        value = _escort_state(db, cid)
        buried = _escort_box_state(db, cid)
        boxes = _bag_count(db, cid, int(ESCORT['box_kind']))
        compass = _bag_count(db, cid, int(ESCORT['compass_kind']))
    text = (f'夺镖#r开放时间：{_escort_window_text()}（{int(ESCORT["level"])} 级）。'
            f'#r今日护送：{ESCORT["scene_factions"][str(scene)]}的镖队经过{_escort_name(scene)}。'
            f'#r官方规则：每胜利 {int(ESCORT["wins_per_box"])} 场固定获得五龙箱；'
            f'五龙箱可埋入大唐东，每 {int(ESCORT["box_step_minutes"])} 分钟提升一档、最多 6 档'
            f'（满档共 {int(ESCORT["box_max_gold"])} 金钱）；直接打开只有少量经验；'
            f'埋藏上限 {int(ESCORT["box_keep_minutes"]) // 60} 小时。'
            f'#r本机说明：镖队护卫阵容、挖取经验与箱内物品池为本机规则；'
            f'寻龙符为道具 {int(ESCORT["compass_kind"])}。')
    if value:
        wins = int(value.get('wins') or 0)
        left = int(ESCORT['wins_per_box']) - wins % int(ESCORT['wins_per_box'])
        text += (f'#r今日已胜 {wins} 场，再胜 {left} 场可得一个五龙箱'
                 f'（每日上限 {int(ESCORT["daily_wins_cap"])} 场）。')
    if boxes > 0:
        text += f'#r持有五龙箱：{boxes} 个；寻龙符：{compass} 个。'
    if buried:
        text += (f'#r大唐东已埋箱：已吸收 {_escort_steps(buried["buried"])}/6 档灵气。')
    choices = [('前往截镖', dict(op='escort_accept'))]
    if value:
        choices.append(('继续截镖', dict(op='escort_travel')))
    if boxes > 0:
        choices.append(('埋入五龙箱（大唐东）', dict(op='escort_bury')))
        choices.append(('直接打开五龙箱', dict(op='escort_open_box')))
    if buried:
        choices.append(('挖取埋下的五龙箱', dict(op='escort_box')))
    choices.append(('离开', dict(op='close')))
    return game.menu(text, _actions(game, 'escort', name, choices), nid, speaker=nid)


def _escort_accept(game, nid):
    if game.battle:
        raise ValueError('请先结束当前战斗。')
    if not _escort_open():
        return _notice(game, f'夺镖目前未开放。#r开放时间：{_escort_window_text()}')
    if int(game.progression.snapshot()['hp']) <= 0:
        return _notice(game, '请先恢复气血后再去截镖。')
    cid = game.progression.cid
    scene = _escort_scene(_escort_rebirth(game))
    with game.progression.transaction() as db:
        value = _escort_state(db, cid)
        if value and int(value.get('wins') or 0) >= int(ESCORT['daily_wins_cap']):
            return _notice(game, '今日截镖次数已达上限，明天再来。')
        if not value:
            value = dict(day=day(), scene=scene, wins=0, started=int(time()))
            _record(db, cid, ESCORT_STATE, value)
        elif int(value.get('scene') or 0) != scene:
            value = dict(value, scene=scene)
            _record(db, cid, ESCORT_STATE, value)
    return game.change_scene(dict(to=scene, arrival=arrival(scene), id=-scene),
                             ('calendar-escort', scene))


def _escort_travel(game, nid):
    with game.progression.transaction(write=False) as db:
        value = _escort_state(db, game.progression.cid)
    if not value:
        raise ValueError('今日还没有接镖，请先与镖局老板交谈。')
    scene = int(value['scene'])
    return game.change_scene(dict(to=scene, arrival=arrival(scene), id=-scene),
                             ('calendar-escort', scene))


def _escort_squad_menu(game, nid):
    if not _escort_open():
        return _notice(game, f'夺镖目前未开放。#r开放时间：{_escort_window_text()}')
    from native946_activity_entrances import grade_number

    if grade_number(game) < int(ESCORT['level']):
        return _notice(game, f'夺镖需要{int(ESCORT["level"])}级以上。')
    scene = int(game.character['map_id'])
    cid = game.progression.cid
    with game.progression.transaction(write=False) as db:
        value = _escort_state(db, cid)
    wins = int((value or {}).get('wins') or 0)
    if wins >= int(ESCORT['daily_wins_cap']):
        choices = [('返回镖局', dict(op='escort_back')), ('离开', dict(op='close'))]
        return game.menu('镖队#r今日奖励次数已满，回镖局找老板处理五龙箱。',
                         _actions(game, 'escort', '夺镖', choices), nid, speaker=nid)
    choices = [(f'截镖（今日第{wins + 1}场）', dict(op='escort_fight')),
               ('返回镖局', dict(op='escort_back')), ('离开', dict(op='close'))]
    return game.menu(f'镖队#r{_escort_name(scene)}上的{ESCORT["scene_factions"][str(scene)]}镖队正在赶路。'
                     f'#r每胜 {int(ESCORT["wins_per_box"])} 场可得一个五龙箱。',
                     _actions(game, 'escort', '夺镖', choices), nid, speaker=nid)


def _escort_bury(game, nid):
    cid = game.progression.cid
    kind_box = int(ESCORT['box_kind'])
    scene = int(ESCORT['box_scene'])
    with game.progression.transaction() as db:
        if _escort_box_state(db, cid):
            raise ValueError('大唐东已经埋着一个五龙箱了。')
        if not _bag_take(db, cid, kind_box, 1):
            raise ValueError('当前没有五龙箱。')
        _record(db, cid, ESCORT_BOX, dict(day=day(), scene=scene, buried=int(clock().timestamp())))
    return (_notice(game, f'把五龙箱埋入{scene_name(scene)}。'
                          f'每 {int(ESCORT["box_step_minutes"])} 分钟吸收一档灵气，'
                          f'满 6 档后挖取可得 {int(ESCORT["box_max_gold"])} 金钱。'),
            *game.sync_progression())


def _escort_open_box(game, nid):
    cid = game.progression.cid
    kind_box = int(ESCORT['box_kind'])
    experience = int(ESCORT['box_open_experience'])
    with game.progression.transaction() as db:
        if not _bag_take(db, cid, kind_box, 1):
            raise ValueError('当前没有五龙箱。')
        _grant(db, game, f'escort-open:{cid}:{day()}:{int(time())}', experience, 0)
    game.progression._cached_snapshot = None
    return (_notice(game, f'直接打开五龙箱，只有少量经验+{experience}（官方规则：无道具与金钱）。'),)


def _escort_state(db, cid):
    return _today(db, cid, ESCORT_STATE)


def _escort_back(game, nid):
    from native946_world import world

    target = tuple(ESCORT['giver'])
    npc = world().npc(*target)
    if npc is None:
        raise ValueError('镖局老板暂时不在。')
    point = load_map(target[0]).nearest_walkable(npc['x'] // 20, npc['y'] // 20)
    return game.change_scene(dict(to=target[0], arrival=point, id=-target[0]),
                             ('calendar-escort-back', target[0]))


def _escort_fight(game, nid):
    if game.battle or game.party_service.battles.get(game.progression.cid):
        raise ValueError('当前不能开始一场新的截镖战斗。')
    if not _escort_open():
        return _notice(game, f'夺镖目前未开放。#r开放时间：{_escort_window_text()}')
    scene = int(game.character['map_id'])
    with game.progression.transaction() as db:
        value = _escort_state(db, game.progression.cid)
        if not value:
            value = dict(day=day(), scene=scene, wins=0, started=int(time()))
            _record(db, game.progression.cid, ESCORT_STATE, value)
        if int(value.get('wins') or 0) >= int(ESCORT['daily_wins_cap']):
            raise ValueError('今日没有可截的镖队。')
        route_scenes = {int(value) for value in ESCORT['rebirth_scene'].values()}
        if scene not in route_scenes:
            raise ValueError('请先前往今日镖路。')
        if scene != int(value.get('scene') or 0):
            value = dict(value, scene=scene)
            _record(db, game.progression.cid, ESCORT_STATE, value)
        hero = game.progression._snapshot(db)
    from copy import deepcopy

    saved = deepcopy({field: getattr(game, field)
                      for field in ('battle', 'dialog_open', 'dialog_actions', 'dialog_npc')})
    try:
        battle = EscortBattle(game, value, hero)
        replies = battle.entry(game)
    except BaseException:
        game.party_service.battles.pop(game.progression.cid, None)
        game._wild_battle = None
        for field, payload in saved.items():
            setattr(game, field, payload)
        raise
    game.party_service.enqueue(game, *replies)
    return ()


def _escort_box(game, nid):
    """挖取埋在 大唐东 的五龙箱：按已吸收档位结算，满 6 档才给道具。"""
    cid = game.progression.cid
    scene = int(ESCORT['box_scene'])
    with game.progression.transaction() as db:
        buried = _escort_box_state(db, cid)
        if not buried:
            raise ValueError('今天没有埋下五龙箱。')
        if int(clock().timestamp()) - int(buried['buried']) > int(ESCORT['box_keep_minutes']) * 60:
            _record(db, cid, ESCORT_BOX, {})
            raise ValueError('五龙箱埋藏超过 3 小时，已被系统回收。')
        steps = _escort_steps(int(buried['buried']))
        gold = int(ESCORT['box_max_gold']) // 6 * steps
        experience = int(ESCORT['box_dig_experience_per_step']) * steps
        drops = {}
        if steps >= 6:
            kind, amount = _roll(ESCORT['box_rewards'], f'escort-box:{cid}:{day()}')
            drops = {kind: amount}
        _record(db, cid, ESCORT_BOX, {})
        _grant(db, game, f'escort-dig:{cid}:{day()}', experience, gold, drops or None)
    game.progression._cached_snapshot = None
    text = f'挖出五龙箱（{steps}/6 档灵气）：经验+{experience}、现金+{gold}'
    if drops:
        kind = next(iter(drops))
        text += f'，并得到{_reward_name(kind)}×{drops[kind]}'
    return (_notice(game, text + '。'),
            *game.progression.item_packets(), *game.sync_progression())


class EscortBattle(WildBattle):
    """截镖战斗：每胜一场累计 1 次战绩，每 5 胜固定得到一个五龙箱。"""

    def __init__(self, game, value, hero):
        self.value = dict(value)
        stage = int(value.get('wins') or 0) % len(ESCORT['waves'])
        label, units, interval = ESCORT['waves'][stage]
        templates = []
        for index, unit in enumerate(units):
            uname, shape, blows, credit = unit[:4]
            attack = max(1, hero['hpmax'] // (32 if index == 0 else 48))
            templates.append(dict(type=shape, name=uname, guardian_type=0, combat_stats=dict(
                hpmax=max(15, hero['attack'] * blows), attack=attack, defense=0, mpmax=160,
                initiative=max(1, hero['initiative'] * 2 // 3), bell_reward=credit)))
        zone = dict(scene_name=_escort_name(int(value['scene'])), levels=[100, 100],
                    enemies=templates, fixed_roster=True,
                    entry_notice=f'截镖：{label}（本机战斗规则）。',
                    level_rewards=dict(policy='截镖本机结算（奖励在每场胜利时发放）',
                                       hero=dict(level=100, experience=0),
                                       guardian=dict(level=100, experience=0),
                                       team_experience_percent_per_member=0,
                                       guardian_stunt_experience=0, school_practice=0),
                    escort=dict(wins=int(value.get('wins') or 0)))
        super().__init__(game, [game], zone)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        super().settle(db, victory)
        cid = self.leader
        value = _escort_state(db, cid)
        if not victory or not value or int(value.get('wins') or 0) != int(self.value.get('wins') or 0):
            self.state['escort'] = dict(advanced=False)
            return
        wins = int(value['wins']) + 1
        drops = {}
        if wins % int(ESCORT['wins_per_box']) == 0:
            drops[int(ESCORT['box_kind'])] = 1
        _grant(db, self.games[cid], f'escort:{day()}:{wins}', int(ESCORT['experience']),
               int(ESCORT['gold']), drops or None)
        text = f'截镖得手：经验+{ESCORT["experience"]}、现金+{ESCORT["gold"]}'
        if drops:
            text += '，得到五龙箱×1'
        _record(db, cid, ESCORT_STATE, dict(value, wins=wins))
        self.state['escort'] = dict(advanced=True, wins=wins, text=text)

    def finish_messages(self, cid, victory):
        replies = list(super().finish_messages(cid, victory))
        info = self.state.get('escort') or {}
        if not victory:
            replies.append(text_notice('截镖失败，可以再找镖队。'))
        elif not info.get('advanced'):
            replies.append(text_notice('本次截镖进度已变化，请重新查看。'))
        elif info.get('text'):
            replies.append(text_notice(info['text']))
        else:
            replies.append(text_notice('镖队被击退，继续追截。'))
        return tuple(replies)



def _treasure_state(db, cid):
    return _today(db, cid, TREASURE_STATE)


def _treasure_point(scene, cid):
    """按官方“天宝图提示藏宝地点”的规则，在场景内随机取一个可走坐标。"""
    grid = load_map(int(scene))
    rng = Random(f'treasure-point:{cid}:{day()}:{scene}')
    for _ in range(40):
        x = rng.randrange(2, max(3, int(getattr(grid, 'width', 8)) - 2))
        y = rng.randrange(2, max(3, int(getattr(grid, 'height', 8)) - 2))
        point = grid.nearest_walkable(x, y)
        if point:
            return int(point[0]), int(point[1])
    return arrival(scene)


def _treasure_menu(game, nid):
    name = '物华天宝'
    with game.progression.transaction(write=False) as db:
        value = _treasure_state(db, game.progression.cid)
    text = ('物华天宝#r' + _schedule(name) +
            '#r花十娘发放藏宝图与三把物华之钥，按图开启天宝图获知藏宝地点后前往寻宝，'
            '寻宝越快奖励越多。'
            f'#r官方奖励池（946 已有的 {len(TREASURE["rewards"])} 种）：' +
            '、'.join(_reward_name(int(row[0])) for row in TREASURE['rewards'][:10]) + ' 等。'
            '#r本机说明：领取人与时段取自 946 活动控制器；'
            '藏宝地点按官方“天宝图提示”随机落在三界场景内，分档权重为本机规则。')
    choices = []
    if not value:
        choices.append(('领取今日天宝图', dict(op='treasure_draw')))
    elif value.get('dug'):
        text += '#r今日宝图已经挖完，明天再来。'
    else:
        text += (f'#r今日宝图指向{scene_name(value["scene"])}（{value["x"]},{value["y"]}），'
                 '到点位后点击藏宝点挖掘。')
    choices.append(('离开', dict(op='close')))
    return game.menu(text, _actions(game, 'treasure', name, choices), nid, speaker=nid)


def _treasure_draw(game, nid):
    name = '物华天宝'
    if not _open(name):
        return _notice(game, f'物华天宝目前未开放。#r{_schedule(name)}')
    failures = _requirements(game, name)
    if failures:
        return _notice(game, '还不能参加物华天宝：#r' + '#r'.join(failures))
    cid = game.progression.cid
    with game.progression.transaction() as db:
        value = _treasure_state(db, cid)
        if value:
            return _notice(game, '今日的天宝图已经领取。')
        scene = int(Random(f'treasure:{cid}:{day()}').choice(list(TREASURE['scenes'])))
        x, y = _treasure_point(scene, cid)
        _record(db, cid, TREASURE_STATE,
                dict(day=day(), scene=scene, x=x, y=y, dug=False, drawn=int(time())))
    game.dialog_open = False
    game.dialog_actions = []
    return (text_notice(f'天宝图指向{scene_name(scene)}（{x},{y}）。到点位后点击藏宝点挖掘。'),
            *game.scene_objects())


def _treasure_look(game, nid):
    if nid != SPOT_NPC:
        return None
    cid = game.progression.cid
    with game.progression.transaction(write=False) as db:
        value = _treasure_state(db, cid)
    if not value or value.get('dug'):
        return None
    if game.character['map_id'] != int(value['scene']):
        return None
    if max(abs(game.character['x'] - int(value['x'])), abs(game.character['y'] - int(value['y']))) > 4:
        raise ValueError('请靠近藏宝点。')
    choices = [('挖掘宝图', dict(op='treasure_dig')), ('离开', dict(op='close'))]
    return game.menu('天宝图·藏宝点#r沙土松动，似乎埋着东西。',
                     _actions(game, 'treasure', '物华天宝', choices), nid, speaker=nid)


def _treasure_dig(game, nid):
    cid = game.progression.cid
    with game.progression.transaction() as db:
        value = _treasure_state(db, cid)
        if not value or value.get('dug'):
            raise ValueError('当前没有可挖掘的藏宝点。')
        kind, amount = _roll(TREASURE['rewards'], f'treasure:{cid}:{day()}')
        experience = int(TREASURE['experience'])
        _grant(db, game, f'treasure:{day()}', experience, 0, {kind: amount})
        _record(db, cid, TREASURE_STATE, dict(value, dug=True, item=kind, dug_at=int(time())))
    game.progression._cached_snapshot = None
    text = (f'挖出{_reward_name(kind)}×{amount}，经验+{experience}。')
    return (_notice(game, text), *game.progression.item_packets(), *game.sync_progression())




# ------------------------------------------------------------------ 场景与对话入口

def scene_objects(game):
    """藏宝点与镖队：只在对应进度存在时出现在活动场景。"""
    replies = []
    scene = game.character['map_id']
    with game.progression.transaction(write=False) as db:
        treasure = _treasure_state(db, game.progression.cid)
        escort = _escort_state(db, game.progression.cid)
    if treasure and not treasure.get('dug') and int(treasure['scene']) == scene:
        x, y = int(treasure['x']), int(treasure['y'])
        replies.append(packet(1589, ['oci_npc'], [dict(
            id=SPOT_NPC, name='天宝图·藏宝点', title='物华天宝', type=5059,
            class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)]))
    route_scenes = {int(value) for value in ESCORT['rebirth_scene'].values()}
    if scene in route_scenes and _escort_open():
        x, y = arrival(scene)
        faction = ESCORT['scene_factions'].get(str(scene)) or '镖局'
        replies.append(packet(1589, ['oci_npc'], [dict(
            id=SQUAD_NPC, name='镖队', title=faction, type=2079,
            class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)]))
    return tuple(replies)


def look(game, nid):
    """四个活动的 NPC 入口：报名官员、考官、省试/放榜、魏征、花十娘、镖局、藏宝点、镖队。"""
    key = (game.character['map_id'], nid)
    if nid == SPOT_NPC:
        return _treasure_look(game, nid)
    if nid == SQUAD_NPC:
        return _escort_squad_menu(game, nid)
    if key in EXAM_GIVERS or key in EXAM_INVIGILATORS or key in (PROVINCIAL, BOARD, PALACE):
        return _exam_menu(game, nid)
    if key in ESCORT_GIVERS:
        return _escort_menu(game, nid)
    return None


def menu(game, npc, name):
    """活动日历入口（御前文举/神魔轶事录/物华天宝）转到这里。"""
    if name == '御前文举':
        return _exam_menu(game, npc['npc_id'])
    if name == '神魔轶事录':
        return _portrait_menu(game, npc['npc_id'])
    if name == '物华天宝':
        return _treasure_menu(game, npc['npc_id'])
    if name == '夺镖':
        return _escort_menu(game, npc['npc_id'])
    raise ValueError('这项活动没有本机流程。')


def execute(game, nid, action):
    name = action['name']
    op = action.get('op')
    if op == 'close':
        return _close(game)
    if name == '御前文举':
        if op == 'exam_register':
            return _exam_register(game, nid, action.get('difficulty'))
        if op == 'exam_help':
            choices = [('返回', dict(op='event_menu')), ('离开', dict(op='close'))]
            return game.menu('科举流程#r' + '\n'.join([
                '一、在孔庙找科举报名官员报名（金邦、庄员均可）；',
                f'二、到大唐东、长安、皇城的 {len(EXAM_OFFICERS)} 位乡试考官处答题，'
                f'每位考官有 3 类考题、{_exam_officer_count()} 道题，连续答对可获得额外经验；',
                '三、到皇城找省试官员虞世南，自选一类答完该类全部题目；全对可得对应称谓并直通殿试；',
                f'四、21:00-22:00 到宫城李世民处参加殿试，共 {_exam_palace_total()} 道题；',
                '五、到长安找放榜官员方邦查看放榜并领取奖励。',
                '本机说明：NPC 位置来自 946 世界表；题目为本机题库，省试未全对的录取线与名次折算为本机规则。']),
                _actions(game, 'exam', name, choices), nid, speaker=nid)
        if op == 'exam_officer_pick':
            return _exam_officer_pick(game, nid, action.get('category'))
        if op == 'exam_pick':
            return _exam_pick(game, nid, action.get('category'))
        if op == 'exam_answer':
            return _exam_answer(game, nid, action.get('question'), action.get('choice'))
        if op == 'exam_board':
            return _exam_board(game, nid)
        if op == 'exam_quit':
            return _exam_quit(game, nid)
    if name == '神魔轶事录':
        if op == 'portrait_draw':
            return _portrait_draw(game, nid)
        if op == 'portrait_show':
            return _portrait_show(game, nid)
        if op == 'portrait_book':
            return _portrait_book_show(game, nid)
    if name == '物华天宝':
        if op == 'treasure_draw':
            return _treasure_draw(game, nid)
        if op == 'treasure_dig':
            return _treasure_dig(game, nid)
    if name == '夺镖':
        if op == 'escort_accept':
            return _escort_accept(game, nid)
        if op == 'escort_travel':
            return _escort_travel(game, nid)
        if op == 'escort_fight':
            return _escort_fight(game, nid)
        if op == 'escort_bury':
            return _escort_bury(game, nid)
        if op == 'escort_open_box':
            return _escort_open_box(game, nid)
        if op == 'escort_box':
            return _escort_box(game, nid)
        if op == 'escort_back':
            return _escort_back(game, nid)
    if op == 'event_menu':
        return menu(game, dict(scene_id=game.character['map_id'], npc_id=nid), name)
    raise ValueError('这项活动暂时无法处理这个操作。')
