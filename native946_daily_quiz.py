"""The 946 daily quiz button and examination panel with a local daily question set."""
from random import Random
from secrets import randbelow
from time import monotonic

from native946_codec import packet, text_notice
from native946_role_systems import day, save, state

NPC = (2001, 4214)
KEY = 'daily_dali_quiz'
OPEN, ANSWER = 1381, 301
LIMIT = 10
RESULT_DELAY = 1.0
# Local reward tariff. The NPC description shows both values before entry.
EXPERIENCE_PER_LEVEL = 100
PERFECT_BONUS_PER_LEVEL = 300

# All answers refer to the running 946 client and the local daily task rules.
# The pictured item uses its real 946 type, and the first answer is correct.
QUESTIONS = (
    (6020, '从哪位接引人处领取普通藏宝图任务？', ('陈小知', '宋寒', '吕毅', '钟馗')),
    (6022, '换一张高级藏宝图需要几本见闻录？', ('3本', '5本', '10本', '15本')),
    (6022, '换一张超级藏宝图需要几本见闻录？', ('15本', '3本', '5本', '10本')),
    (6021, '哪位 NPC 可以办理见闻录兑换？', ('江湖百晓生', '陈小知', '马元帅', '吕丰')),
    (6029, '三界令任务在长安找谁领取？', ('宋寒', '吕毅', '陈小知', '清玄童子')),
    (6029, '花果山天庭任务由谁发放？', ('马元帅', '宋寒', '清玄童子', '精细鬼')),
    (6025, '合成的神兽丹使用对象是谁？', ('守护', '人物', '坐骑', '子女')),
    (6023, '一枚灵兽丹可给守护增加多少经验？', ('1万', '20万', '100万', '500万')),
    (47100, '一枚兽元丹可给守护增加多少经验？', ('20万', '1万', '100万', '500万')),
    (6024, '圣气丹提供哪种经验？', ('守护内丹经验', '人物经验', '坐骑经验', '帮派经验')),
    (6029, '幽冥地府的鬼王任务找谁领取？', ('钟馗', '陈小知', '清玄童子', '宋寒')),
    (6029, '两仪幻境的接引人是谁？', ('清玄童子', '宋寒', '精细鬼', '吕毅')),
)


def progress(db, cid):
    today = day()
    saved = state(db, cid, KEY)
    return saved if saved.get('day') == today else dict(day=today, answered=0, correct=0, streak=0)


def menu(services, nid):
    with services.p.transaction(write=False) as db:
        saved = progress(db, services.p.cid)
    return services._menu(nid,
        f'本服每日可答{LIMIT}题，每答对一题按人物等级×{EXPERIENCE_PER_LEVEL}发经验，'
        f'全对额外发等级×{PERFECT_BONUS_PER_LEVEL}。今日已答{saved["answered"]}题。',
        [('参加大理寺每日答题', dict(kind=KEY)), ('离开', dict(kind='close_dialogue'))], speaker=nid)


def question(game, saved):
    number = saved['answered']
    rng = Random(f'{KEY}:{game.progression.cid}:{saved["day"]}')
    kind, prompt, choices = rng.sample(QUESTIONS, LIMIT)[number]
    order = list(range(len(choices)))
    Random(f'{KEY}:{game.progression.cid}:{saved["day"]}:{number}').shuffle(order)
    session_id = randbelow(0x3fffffff)+1
    game._daily_quiz = dict(day=saved['day'], number=number, id=session_id, right=order.index(0)+1)
    return packet(294, ['number','string','string','number',('array','string'),'byte','number','number','number'],
                  [session_id,'大理寺每日答题',prompt,kind,[choices[i] for i in order],0,saved['streak'],number+1,LIMIT])


def open_quiz(game):
    if game.battle:
        raise ValueError('请先完成当前战斗。')
    with game.progression.transaction(write=False) as db:
        saved = progress(db, game.progression.cid)
    if saved['answered'] >= LIMIT:
        raise ValueError('今日大理寺答题已结束。')
    return question(game, saved)


def receive(game, mid, reader):
    if mid == OPEN:
        reader.finish()
        return open_quiz(game)
    answer, session_id = reader.take(1)[0], reader.integer()
    reader.finish()
    session = getattr(game, '_daily_quiz', None)
    if not session or session.get('id') != session_id:
        raise ValueError('本题已结束，请打开当前题目。')
    if answer == 100:  # Original close button; leave the daily progress intact.
        game._daily_quiz = None
        return packet(290, [], [])
    if 'next_at' in session:
        raise ValueError('本题已结束，请打开当前题目。')
    if answer not in range(1,5) or game.battle:
        raise ValueError('当前不能提交这个答题选项。')
    p = game.progression
    with p.transaction() as db:
        saved = progress(db, p.cid)
        if saved['answered'] != session['number'] or saved['day'] != session['day']:
            raise ValueError('题目已变化，请重新打开每日答题。')
        correct = answer == session['right']
        saved['answered'] += 1
        saved['correct'] += int(correct)
        saved['streak'] = saved['streak']+1 if correct else 0
        experience = 0
        if correct:
            level = db.execute('SELECT level FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
            experience = level * EXPERIENCE_PER_LEVEL
            if saved['correct'] == LIMIT:
                experience += level * PERFECT_BONUS_PER_LEVEL
            db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(experience,p.cid))
        save(db,p.cid,KEY,saved)
    game._daily_quiz = dict(day=saved['day'], id=session_id, next_at=monotonic()+RESULT_DELAY)
    feedback = packet(292, ['byte','byte'], [int(correct),session['right']])
    if not experience:
        return feedback

    def rewards():
        game.auto_level()
        game.character.update(p.snapshot(fields=('level','experience')))
        return feedback,*p.attribute_packets(),text_notice(f'答题获得{experience}点人物经验。')

    return game.defer_packets(rewards, fallback=(feedback,text_notice(f'答题获得{experience}点人物经验。')))


def tick(game):
    session = getattr(game, '_daily_quiz', None)
    if not session:
        return ()
    if game.battle or session['day'] != day():
        game._daily_quiz = None
        return (packet(290, [], []),)
    if 'next_at' not in session or monotonic() < session['next_at']:
        return ()
    with game.progression.transaction(write=False) as db:
        saved = progress(db, game.progression.cid)
    if saved['answered'] < LIMIT:
        return (question(game, saved),)
    game._daily_quiz = None
    return (packet(290, [], []),text_notice(f'今日答题完成，答对{saved["correct"]}/{LIMIT}题。'))
