# -*- coding: utf-8 -*-
"""三界令三项修复的离线验证（内存库，不碰线上库、不连服务端）。

覆盖：
  1. 道具门槛：长安驱邪要「驱邪水」、破除邪阵要「五行剑」，接取时按场次发放，
     开战消耗一件，没道具时目标处不给开打、宋寒处可补领；
  2. 战斗内喊话走 screen_notice(100) 而不是系统频道 text_notice(98)；
  3. 关闭对话回 dlg_npc_chat(1183)，不再回空正文 1025（那个会多弹一个空白框）。

运行：python -B -X utf8 verify_sanjie_gate.py
"""
import json
from contextlib import contextmanager
from pathlib import Path

from native946_sqlite_runtime import bootstrap

bootstrap(strict=True)
import sqlite3

import native946_npc_quests as Q
import native946_sanjie_items as IT
from native946_world import world
from native946_game_login import message_id

ROOT = Path(__file__).parent
PASS = FAIL = 0


def ok(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS  ' + name)
    else:
        FAIL += 1
        print('FAIL  ' + name + ('  :: ' + str(extra) if extra else ''))


TIERS = Q.ACTIVITIES['sanjie']['tiers']
DRIVER = IT.ITEMS['6901']['name']
SWORD = IT.ITEMS['6902']['name']


def fresh_db():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript(
        'CREATE TABLE characters(id INTEGER PRIMARY KEY,name TEXT);'
        "INSERT INTO characters VALUES(1,'测试号');"
        'CREATE TABLE inventory(id INTEGER PRIMARY KEY AUTOINCREMENT,character_id INTEGER,'
        'type INTEGER,page INTEGER,slot INTEGER,amount INTEGER);')
    Q.schema(db)
    return db


class FakeProgression:
    cid = 1

    def __init__(self, db, level=100):
        self.db = db
        self.level = level
        self._cached_snapshot = None

    def snapshot(self):
        return self._snapshot(self.db)

    def _snapshot(self, db):
        return dict(level=self.level, ascension=0, school='', rebirth=0,
                    sanctification=0, hp=100)

    @contextmanager
    def transaction(self, write=True):
        yield self.db

    def task_packets(self):
        return ()

    def item_packets(self):
        return ('ITEM',)


class FakeParty:
    def team(self, cid):
        return object()

    def participants(self, game):
        return [game]


class FakeGame:
    def __init__(self, db, level=100):
        self.progression = FakeProgression(db, level)
        self.character = dict(id=1, map_id=2001, x=606, y=57, name='测试号')
        self.party_service = FakeParty()
        self.battle = None
        self.dialog_actions = []
        self.dialog_open = False
        self.dialog_npc = None
        self.last_event = None

    def menu(self, text, options=(), npc_id=None, *, speaker=0):
        self.dialog_open = bool(options)
        self.dialog_npc = npc_id
        return ('MENU', text, tuple(options))

    def defer_packets(self, fn, *, fallback=None):
        return fn()


def quests(game):
    return Q.Quests(game)


def active_row(db):
    rows = Q.active_records(db, 1)
    return rows[0] if rows else None


def held(db, kind):
    return IT.count(db, 1, kind)


def text_of(reply):
    raw = reply if isinstance(reply, bytes) else b''.join(x for x in reply if isinstance(x, bytes))
    return raw.decode('gb18030', 'ignore')


print('\n===== [A] 接取时按场次发任务道具 =====')
db = fresh_db()
game = FakeGame(db, level=60)
quests(game).accept('sanjie', 2, giver=4102)
ok('A1 长安驱邪接取后发 4 件驱邪水（4 场）', held(db, '6901') == 4, held(db, '6901'))
ok('A2 道具落在任务道具栏（page=8）',
   db.execute('SELECT count(*) FROM inventory WHERE type=6901 AND page=8').fetchone()[0] == 1)
row = active_row(db)
ok('A3 任务道具不写进任务表，只在背包', row['branch'] == 2 and row['ring'] == 1)
db.close()

db = fresh_db()
game = FakeGame(db, level=100)
quests(game).accept('sanjie', 6, giver=4102)
ok('A4 破除邪阵接取后发 5 件五行剑（5 场）', held(db, '6902') == 5, held(db, '6902'))
ok('A5 五行剑不可叠加（每把一格）',
   db.execute('SELECT max(amount) FROM inventory WHERE type=6902').fetchone()[0] == 1)
db.close()

db = fresh_db()
game = FakeGame(db, level=45)
quests(game).accept('sanjie', 0, giver=4102)
ok('A6 御前比武不用道具，背包里不发东西',
   db.execute('SELECT count(*) FROM inventory').fetchone()[0] == 0)
db.close()

print('\n===== [B] 目标处：没道具不给开打 =====')
db = fresh_db()
game = FakeGame(db, level=60)
q = quests(game)
q.accept('sanjie', 2, giver=4102)
row = active_row(db)
game.character.update(map_id=row['scene'], x=row['x'], y=row['y'])
db.execute('UPDATE inventory SET amount=0 WHERE type=6901')
menu = q.look(row['npc'])
labels = list(menu[2])
ok('B1 缺驱邪水时第一行提示回宋寒补领', labels and '补领' + DRIVER in labels[0], labels)
ok('B2 缺道具时没有开战选项',
   not any(isinstance(a, dict) and a.get('op') == 'sanjie_stage' for a in game.dialog_actions),
   game.dialog_actions)
ok('B3 提示正文点名缺少的道具', DRIVER in menu[1], menu[1])
db.close()

db = fresh_db()
game = FakeGame(db, level=60)
q = quests(game)
q.accept('sanjie', 2, giver=4102)
row = active_row(db)
game.character.update(map_id=row['scene'], x=row['x'], y=row['y'])
menu = q.look(row['npc'])
labels = list(menu[2])
ok('B4 有驱邪水时第一行是「使用驱邪水（任务： [长安驱邪]）」',
   labels[0] == '使用' + DRIVER + '（任务： [长安驱邪]）', labels)
ok('B5 第一行绑定 sanjie_stage（点了就开打）',
   game.dialog_actions[0].get('op') == 'sanjie_stage', game.dialog_actions[0])
db.close()

print('\n===== [C] 开战消耗道具 / 没道具拒绝 =====')
entered = []
real_enter = Q.enter_quest_battle
Q.enter_quest_battle = lambda game, games, build: entered.append(1) or ('BATTLE',)
try:
    db = fresh_db()
    game = FakeGame(db, level=60)
    q = quests(game)
    q.accept('sanjie', 2, giver=4102)
    row = active_row(db)
    game.character.update(map_id=row['scene'], x=row['x'], y=row['y'])
    result = q.start(row)
    ok('C1 有道具时能开战', entered == [1], entered)
    ok('C2 开战消耗 1 件，剩 3 件', held(db, '6901') == 3, held(db, '6901'))
    ok('C3 开战返回里带背包刷新包', isinstance(result, tuple) and result[0] == ('ITEM',), result)
    db.execute('DELETE FROM inventory WHERE type=6901')
    try:
        q.start(active_row(db))
        rejected = False
    except ValueError as error:
        rejected = DRIVER in str(error)
    ok('C4 道具用光后拒绝开战并提示补领', rejected and entered == [1], entered)
    db.close()
finally:
    Q.enter_quest_battle = real_enter

print('\n===== [D] 宋寒处补领 =====')
db = fresh_db()
game = FakeGame(db, level=60)
q = quests(game)
q.accept('sanjie', 2, giver=4102)
row = active_row(db)
game.character.update(x=606, y=57)
giver_menu = q.menu(world().npc(2001, 4102))
ok('D0 宋寒首层出现「补领驱邪水」', '补领' + DRIVER in list(giver_menu[2]), giver_menu[2])
db.execute('DELETE FROM inventory WHERE type=6901')
reply = q.execute(4102, dict(kind='npc_quest', op='sanjie_kit', activity='sanjie'))
ok('D1 补领后补齐本轮剩余 4 场', held(db, '6901') == 4, held(db, '6901'))
ok('D2 补领有提示文案', '补领' in text_of(reply), text_of(reply))
reply = q.execute(4102, dict(kind='npc_quest', op='sanjie_kit', activity='sanjie'))
ok('D3 够用时再点不重复发', held(db, '6901') == 4 and '够打' in text_of(reply), (held(db, '6901'), text_of(reply)))
db.execute('UPDATE native_npc_quest_members SET ring=4 WHERE character_id=1')
db.execute('DELETE FROM inventory WHERE type=6901')
q.execute(4102, dict(kind='npc_quest', op='sanjie_kit', activity='sanjie'))
ok('D4 只剩 1 场时只补 1 件', held(db, '6901') == 1, held(db, '6901'))
db.close()

db = fresh_db()
game = FakeGame(db, level=45)
q = quests(game)
q.accept('sanjie', 0, giver=4102)
try:
    q.execute(4102, dict(kind='npc_quest', op='sanjie_kit', activity='sanjie'))
    rejected = False
except ValueError as error:
    rejected = '不用道具' in str(error)
ok('D5 非道具档点补领会说明不需要道具', rejected)
db.close()

print('\n===== [E] 关闭对话不再弹空白框 =====')
db = fresh_db()
game = FakeGame(db, level=60)
q = quests(game)
q.accept('sanjie', 2, giver=4102)
row = active_row(db)
game.character.update(map_id=row['scene'], x=row['x'], y=row['y'])
q.look(row['npc'])
reply = q.execute(row['npc'], dict(kind='npc_quest', op='close'))
ok('E1 关闭回 dlg_npc_chat（1183）', isinstance(reply, bytes) and reply.startswith(message_id(1183)), reply)
ok('E2 关闭不再回 1025 空对话', not (isinstance(reply, bytes) and reply.startswith(message_id(1025))))
ok('E3 关闭后对话状态清空',
   game.dialog_open is False and game.dialog_actions == [] and game.dialog_npc is None,
   (game.dialog_open, game.dialog_actions, game.dialog_npc))
db.close()

print('\n===== [F] 战斗内喊话走屏幕提示 =====')
class FakeRuntime:
    def __init__(self, fighters, game):
        self.fighters = fighters
        self.round = 1
        self.out = []
        self.game = game

    def prepare(self, f):
        f['prepared'] = True

    def bars(self, f, *, initialize=False):
        self.out.append(('BARS', f['id'], initialize))


class FakeBattle:
    def __init__(self, game, npc=4121, name='李二', shape=2378):
        self.task = dict(id=1, kind='sanjie', branch=2, ring=1, npc=npc, name=name, shape=shape, token='t')
        self.state = {'fighters': {2001: dict(id=2001, kind='enemy', camp=3, slot=1, hp=100, hpmax=100,
                                              name=name, attack=50, initiative=100, level=60, removed=False)},
                      'sanjie_reinforced': set()}
        self.games = {1: game}
        self.leader = 1

    def enemies(self):
        return [f for f in self.state['fighters'].values()
                if f['kind'] == 'enemy' and f['hp'] > 0 and not f.get('removed')]

    _summon = Q.QuestBattle._summon
    _summon_script = Q.QuestBattle._summon_script
    on_round_start = Q.QuestBattle.on_round_start
    after_round = Q.QuestBattle.after_round


class FakeGame2(FakeGame):
    def fighter(self, *args, **kwargs):
        return ('FIGHTER',) + args


db = fresh_db()
game = FakeGame2(db, level=60)
battle = FakeBattle(game)
runtime = FakeRuntime(battle.state['fighters'], game)
Q.QuestBattle.after_round(battle, runtime)
packets = [x for x in runtime.out if isinstance(x, bytes)]
ok('F1 李二第 1 回合后召出 3 个小鬼', [f['name'] for f in battle.enemies()].count('小鬼') == 3,
   [f['name'] for f in battle.enemies()])
ok('F2 喊话发的是屏幕提示 100，不是系统频道 98',
   bool(packets) and all(p.startswith(message_id(100)) for p in packets), packets)
ok('F3 喊话原文仍在', any('青面小鬼' in text_of(p) for p in packets), [text_of(p) for p in packets])
db.close()

print('\n===== [G] 源码口径 =====')
src = (ROOT / 'native946_npc_quests.py').read_text('utf8')
ok('G1 战斗内喊话不再用 text_notice',
   'runtime.out.append(text_notice(' not in src and 'runtime.out.append(screen_notice(' in src)
ok('G2 关闭对话不再构造空菜单', "return self.g.menu('',[],nid)" not in src)
ok('G3 开战前校验道具', '没有'+'了，请回长安找宋寒' in src or '请回长安找宋寒「补领任务道具」' in src)

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
raise SystemExit(1 if FAIL else 0)
