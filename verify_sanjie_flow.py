# -*- coding: utf-8 -*-
"""三界令·七档接取与推进的离线链路验证（内存库，不碰线上库、不连服务端）。

覆盖：
  * 七档都能接（含 branch=6 破除邪阵），DB CHECK(0..6) 通过；
  * 目标取自流程表场次，破除邪阵的护阵使者按流程表覆写名字/造型；
  * 等级不够时按流程表档位门槛拒绝；
  * 打完一场后 advance_sanjie 自动接续下一场；
  * 最后一场结算按档位发 4/4/5/5/6/6/7 枚三界令。

运行：python -B -X utf8 verify_sanjie_flow.py
"""
import json
import sys
from contextlib import contextmanager
from pathlib import Path

from native946_sqlite_runtime import bootstrap

bootstrap(strict=True)
import sqlite3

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


import native946_npc_quests as Q

RULES = json.loads((ROOT / 'native946_reference_rules.json').read_text('utf8'))
TIERS = RULES['activities']['sanjie']['tiers']


def fresh_db():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript('CREATE TABLE characters(id INTEGER PRIMARY KEY,name TEXT);'
                     "INSERT INTO characters VALUES(1,'测试号');"
                     # 三界令道具门槛（驱邪水/五行剑）要写任务道具栏，内存库补一张最小的 inventory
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


class FakeParty:
    def team(self, cid):
        return object()

    def participants(self, game):
        return [game]


class FakeGame:
    def __init__(self, db, level=100):
        self.progression = FakeProgression(db, level)
        self.character = dict(id=1, map_id=2001, x=600, y=60, name='测试号')
        self.party_service = FakeParty()
        self.battle = None
        self.dialog_actions = []
        self.dialog_open = False
        self.dialog_npc = None
        self.last_event = None
        self._quest_visible = set()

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


print('\n===== [A] 七档接取 =====')
for index, tier in enumerate(TIERS):
    db = fresh_db()
    game = FakeGame(db, level=tier['level'])
    q = quests(game)
    q.accept('sanjie', index, giver=4102)
    row = active_row(db)
    node = tier['targets'][0]
    ok('A%d %s 接取后目标为「%s」第1场' % (index, tier['branch'], node['label']),
       row is not None and row['npc'] == node['npc_id'] and row['ring'] == 1
       and row['name'] == node['name'] and row['shape'] == node['shape'],
       row and (row['npc'], row['ring'], row['name'], row['shape']))
    progress = db.execute('SELECT branch,accepted FROM native_sanjie_branch_progress '
                          'WHERE character_id=1 AND branch=?', (index,)).fetchone()
    ok('A%db %s 当日领取次数落库（branch=%d）' % (index, tier['branch'], index),
       progress is not None and progress['accepted'] == 1, progress and dict(progress))
    db.close()

print('\n===== [B] 破除邪阵：护阵使者覆写 =====')
db = fresh_db()
game = FakeGame(db, level=100)
quests(game).accept('sanjie', 6, giver=4102)
row = active_row(db)
ok('B1 第一场落在火焰山的修罗木阵实体上', row['scene'] == 2256 and row['npc'] == 6025,
   (row['scene'], row['npc']))
ok('B2 名字按流程表覆写为「洞渊蛟」', row['name'] == '洞渊蛟', row['name'])
ok('B3 造型按流程表覆写为蛟龙造型（不是阵圈）', row['shape'] == 2030, row['shape'])
details = Q.task_details(row)
ok('B4 追踪面板带场次与打法要点',
   '第1/5场' in details['text'] and '五行木阵' in details['description'],
   (details['text'], details['description']))
db.close()

print('\n===== [C] 等级门槛 =====')
for index, tier in enumerate(TIERS):
    db = fresh_db()
    game = FakeGame(db, level=max(1, tier['level'] - 1))
    failed = False
    try:
        quests(game).accept('sanjie', index, giver=4102)
    except ValueError:
        failed = True
    ok('C%d %s %d 级不能领（门槛 %d）' % (index, tier['branch'], tier['level'] - 1, tier['level']),
       failed)
    db.close()

print('\n===== [D] 场次推进 =====')
db = fresh_db()
game = FakeGame(db, level=65)
q = quests(game)
q.accept('sanjie', 2, giver=4102)          # 长安驱邪
task = active_row(db)
db.execute('UPDATE native_sanjie_branch_progress SET next_ring=2 WHERE character_id=1 AND branch=2')
# 模拟上一场已结算：成员置 completed，advance_sanjie 才会续下一场
db.execute("UPDATE native_npc_quest_members SET state='completed' WHERE task_id=?", (task['id'],))
db.commit()
Q.advance_sanjie(game, task)
rows = Q.active_records(db, 1)
second = [r for r in rows if r['kind'] == 'sanjie']
ok('D1 打完李二后自动接续王麻子',
   len(second) == 1 and second[0]['npc'] == 4122 and second[0]['ring'] == 2,
   [(r['npc'], r['name'], r['ring']) for r in second])
db.close()

print('\n===== [E] 最后一场结算枚数 =====')
for index, tier in enumerate(TIERS):
    total = Q.quest_rings('sanjie', index)
    value = Q.reward('sanjie', 100, total, __import__('random').Random('e%d' % index), index)
    ok('E%d %s 清完 %d 场发 %d 枚' % (index, tier['branch'], total, tier['token_points']),
       int(value['points']) == int(tier['token_points']), value['points'])
    capped = dict(value, points=0, token_capped=True)
    ok('E%db %s 达到每日上限时飘字提示' % (index, tier['branch']),
       '今日三界令已达上限' in Q.sanjie_reward_text(capped))

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
