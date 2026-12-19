"""The original twelve-animal picker with a local daily idiom replay."""
from secrets import randbelow
from native946_codec import packet, text_notice
from native946_role_systems import day, grade, save, state

CLERK = (2001, 1064)
STONE = (2009, 2100)
KEY = 'zodiac_idiom_replay'
TIGER = 3190
ANIMALS = '鼠牛虎兔龙蛇马羊猴鸡狗猪'
IDIOMS = tuple(line.split() for line in (
    '鼠目寸光 投鼠忌器 胆小如鼠 抱头鼠窜 鼠肚鸡肠 獐头鼠目',
    '九牛一毛 对牛弹琴 牛刀小试 汗牛充栋 牛郎织女 庖丁解牛',
    '虎虎生威 龙腾虎跃 狐假虎威 如虎添翼 虎口余生 虎视眈眈',
    '守株待兔 狡兔三窟 兔死狐悲 动如脱兔 兔起鹘落 兔走乌飞',
    '画龙点睛 叶公好龙 龙飞凤舞 望子成龙 车水马龙 龙争虎斗',
    '画蛇添足 杯弓蛇影 打草惊蛇 虎头蛇尾 笔走龙蛇 虚与委蛇',
    '马到成功 一马当先 万马奔腾 快马加鞭 老马识途 天马行空',
    '亡羊补牢 顺手牵羊 歧路亡羊 羊肠小道 羊入虎口 羚羊挂角',
    '沐猴而冠 杀鸡儆猴 猴年马月 猿猴取月 尖嘴猴腮 弄鬼掉猴',
    '闻鸡起舞 鹤立鸡群 鸡鸣狗盗 鸡犬升天 呆若木鸡 金鸡独立',
    '犬马之劳 白云苍狗 狗尾续貂 鸡零狗碎 犬牙交错 蜀犬吠日',
    '牧猪奴戏 指猪骂狗 猪突豨勇 肥猪拱门 泥猪瓦狗 亥豕相望',
))


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_zodiac_tiger(
        owner TEXT PRIMARY KEY REFERENCES accounts(username) ON DELETE CASCADE,
        claimed INTEGER NOT NULL DEFAULT 0)""")


def progress(db, cid):
    today = day()
    saved = state(db, cid, KEY)
    if saved.get('day') != today:
        return dict(day=today, rounds=0, active=False, picks=[], previous=[], selected=None)
    return saved


def choices(saved):
    stage = len(saved['picks'])
    return [i for i in range(6) if not saved['previous'] or saved['previous'][stage] != i]


def checked(game, place):
    from native946_npc_services import NpcServices
    if game.character['map_id'] != place[0]:
        raise ValueError('请到对应的生肖贺岁地点办理。')
    NpcServices(game).validate(place[1])


def solo(game, db):
    if grade(db, game.progression.cid) < 50 or game.party_service.team(game.progression.cid, db):
        raise ValueError('生肖贺岁须达到50级并以单人参加。')


def trace(place):
    from native946_navigation import npc_auto_trace
    from native946_world import world
    npc = world().npc(*place)
    return npc_auto_trace(place[0], npc['x']//20, npc['y']//20, place[1], npc['name'])


def option(label, op, **params):
    return label, dict(kind='zodiac_idiom', op=op, **params)


def form(game, saved):
    """Every choice carries the current persisted puzzle revision, including after relog."""
    from native946_npc_services import NpcServices
    stage = len(saved['picks'])
    word = IDIOMS[stage][saved['selected']]
    hole = saved['hole']
    question = f"第{stage+1}位生肖是{ANIMALS[stage]}。请为「{word[:hole]}□{word[hole+1:]}」补上缺字。"
    return NpcServices(game)._menu(STONE[1], question,
        [option(ch, 'solve', ch=ch, sid=saved['sid']) for ch in saved['answers']])


def action(game, nid, cmd):
    from native946_player_market import cash
    from native946_npc_services import NpcServices
    p = game.progression
    place = CLERK if nid == CLERK[1] else STONE
    checked(game, place)
    op = cmd['op']
    with p.transaction() as db:
        solo(game, db)
        saved = progress(db, p.cid)
        if place == CLERK:
            if op == 'entry':
                gift = db.execute('SELECT claimed FROM native_zodiac_tiger WHERE owner=?', (p.owner,)).fetchone()
                buttons = []
                if saved['active']:
                    buttons.append(option('前往地府十二生肖碑', 'trace'))
                elif saved['rounds'] < 2:
                    buttons.append(option('缴888两报名本轮', 'start'))
                if gift and not gift[0]:
                    buttons.append(option('领取异灵虎', 'claim'))
                return NpcServices(game)._menu(nid, f"本服生肖贺岁重温。每天可完成两轮，今日已完成{saved['rounds']}轮。每轮十二生肖，答一道成语补字得1000经验，首次通关每账号可领一只异灵虎。", buttons)
            if op == 'trace' and saved['active']:
                return trace(STONE)
            if op == 'start' and not saved['active'] and saved['rounds'] < 2:
                cash(db, p.cid, -888)
                saved.update(active=True, picks=[], selected=None)
                save(db, p.cid, KEY, saved)
                return game.defer_packets(lambda: (*p.attribute_packets(), text_notice('已缴888两。请前往地府十二生肖碑。'), trace(STONE)))
            if op == 'claim':
                cursor = db.execute('UPDATE native_zodiac_tiger SET claimed=1 WHERE owner=? AND claimed=0', (p.owner,))
                if cursor.rowcount != 1:
                    raise ValueError('本账号没有可领取的异灵虎。')
                sid = game.summons.acquire(TIGER, 'local-zodiac-first-round')
                return game.defer_packets(lambda: (*game.summons.sync(), *game.summons.info_packets(sid), text_notice('异灵虎已加入本人的守护栏。')))
            raise ValueError('本轮报名或奖励状态已更新，请重新与青梧交谈。')
        if not saved['active']:
            if op == 'back':
                return trace(CLERK)
            if op == 'entry':
                return NpcServices(game)._menu(nid, '当前没有进行中的生肖任务。到长安青梧处报名，50级起可单人参加。', [option('前往长安青梧', 'back')])
            raise ValueError('本次生肖答题已结束。')
        if op == 'entry':
            if saved['selected'] is not None:
                return form(game, saved)
            stage = len(saved['picks'])
            sid = randbelow(2**30 - 1) + 1
            saved['sid'] = sid
            save(db, p.cid, KEY, saved)
            words = [IDIOMS[stage][index] for index in choices(saved)]
            return packet(91, ['byte', ('array','string'), 'number'], [stage+1, words, sid])
        if op != 'solve' or saved['selected'] is None or cmd.get('sid') != saved.get('sid'):
            raise ValueError('请重新打开当前生肖题。')
        stage = len(saved['picks'])
        word = IDIOMS[stage][saved['selected']]
        if cmd.get('ch') != word[saved['hole']]:
            return (text_notice('这个字不合题意，再想一想。'), form(game, saved))
        db.execute('UPDATE characters SET experience=experience+1000 WHERE id=?', (p.cid,))
        game.auto_level()
        saved['picks'].append(saved['selected'])
        saved['selected'] = None
        saved.pop('sid', None)
        complete = len(saved['picks']) == 12
        if complete:
            saved.update(active=False, rounds=saved['rounds']+1, previous=list(saved['picks']))
            db.execute('INSERT OR IGNORE INTO native_zodiac_tiger(owner) VALUES(?)', (p.owner,))
        save(db, p.cid, KEY, saved)
        message = '本轮十二生肖已完成，请回长安青梧处。' if complete else f'下一个生肖是{ANIMALS[stage+1]}，请再看生肖碑。'
        return game.defer_packets(lambda: (*p.attribute_packets(), text_notice('成语补字正确，获得1000经验。'+message), *((trace(CLERK),) if complete else ())))


def receive(game, reader):
    answer, sid = reader.take(1)[0], reader.integer()
    reader.finish()
    checked(game, STONE)
    p = game.progression
    with p.transaction() as db:
        solo(game, db)
        saved = progress(db, p.cid)
        if not saved['active'] or saved['selected'] is not None or saved.get('sid') != sid:
            raise ValueError('本次成语选择已经结束。')
        available = choices(saved)
        if not 1 <= answer <= len(available):
            raise ValueError('请选择面板上的成语。')
        stage = len(saved['picks'])
        selected = available[answer-1]
        word = IDIOMS[stage][selected]
        hole = randbelow(len(word))
        correct = word[hole]
        alternatives = list(dict.fromkeys(ch for other in IDIOMS[stage] for ch in other if ch != correct))
        first = alternatives.pop(randbelow(len(alternatives)))
        second = alternatives[randbelow(len(alternatives))]
        answers = [first, second]
        answers.insert(randbelow(3), correct)
        saved.update(selected=selected, hole=hole, answers=answers)
        save(db, p.cid, KEY, saved)
        return form(game, saved)
