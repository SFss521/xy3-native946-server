# -*- coding: utf-8 -*-
"""三界令对话链一比一复刻 离线验证（只读源码/JSON，不连服务端）
运行：runtime\\python.exe -B -X utf8 verify_sjl_dialog.py
覆盖：截图逐字文案、五档（含长安驱邪）、规则说明红字、DB 五档迁移。"""
import ast
import json
import sqlite3
import sys
from pathlib import Path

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


src = (ROOT / 'native946_npc_quests.py').read_text('utf8')
ast.parse(src)
rules = json.loads((ROOT / 'native946_reference_rules.json').read_text('utf8'))
tiers = rules['activities']['sanjie']['tiers']
ok('S1 Python 源码 AST 合法', True)
ok('S2 规则 JSON 合法', True)

print('\n===== [S] 截图逐字对话 =====')
ok('S3 主对话原文', '我是唐王任命的大唐任务发布使，完成我的任务有助于提高你在大唐的地位，你愿意接受这些任务吗？' in src)
ok('S4 首层「好吧，我愿意接受大唐的任务」', "('好吧，我愿意接受大唐的任务',dict(kind='npc_quest',op='sanjie_tiers'" in src)
ok('S5 首层「了解如何做任务」接 sanjie_rules', "('了解如何做任务',dict(kind='npc_quest',op='sanjie_rules'" in src)
ok('S6 首层「查询队员完成三界令任务情况」', "('查询队员完成三界令任务情况'" in src)
ok('S7 首层「我要雇佣侠客帮我完成任务」', "('我要雇佣侠客帮我完成任务'" in src)
ok('S8 首层「算了，让我再考虑一下」', "('算了，让我再考虑一下',dict(kind='npc_quest',op='close')" in src)
ok('S9 二级菜单标题「选择任务：」', "return self._menu(nid,'选择任务：',choices)" in src)
ok('S10 旧文案已清除', all(x not in src for x in
    ['了解如何做该任务', '我要雇佣队友帮我完成任务', '算了，我再考虑一下', '请选择要领取的三界令任务档位。']))

print('\n===== [S] 规则说明（红字按截图） =====')
ok('S11 凡是等级达到或超过40级的玩家每天可以组队（三人或三人以上）', '凡是等级达到或超过40级的玩家每天可以组队（三人或三人以上）在我这领取' in src)
ok('S12 三处红字 #R三界令任务#W / #R每个号#W / #R三界令#W', all(x in src for x in
    ['#R三界令任务#W', '#R每个号#W', '#R三界令#W']))
ok('S13 句尾「兑换到各种强大的装备」', '使用一定数量的三界令，就可以在三界令兑换使那里兑换到各种强大的装备。' in src)
ok('S14 规则说明对话存在 op=sanjie_rules 分支', "if op=='sanjie_rules':" in src)
ok('S15 雇佣侠客未开放文案按截图', '雇佣侠客的功能还没有开放，这些任务你可以自己完成，奖励一样丰厚。' in src)

print('\n===== [S] 七档文案（流程表） =====')
expect = [
    ('御前比武', '御前比武（适合等级：40-49）', 40, 49),
    ('捉拿刺客', '捉拿刺客（适合等级：50-59）', 50, 59),
    ('长安驱邪', '长安驱邪（适合等级：60-69）', 60, 69),
    ('扬威西域', '扬威西域（适合等级：70-79）', 70, 79),
    ('收服叛军', '收服叛军（适合等级：80-89）', 80, 89),
    ('武林盟主', '武林盟主（适合等级：90-99）', 90, 99),
    ('破除邪阵', '破除邪阵（适合等级：100级以上）', 100, None),
]
ok('S16 恰好七档', len(tiers) == 7, len(tiers))
for i, (branch, label, lo, hi) in enumerate(expect):
    t = tiers[i]
    ok('S17.' + str(i + 1) + ' ' + branch + ' 文案/等级区间', t['branch'] == branch and t['task_open'] == label
       and t['level'] == lo and t['level_range'] == [lo, hi],
       (t['branch'], t['task_open'], t['level'], t['level_range']))
ok('S18 七档 targets 齐全', len(rules['activities']['sanjie']['targets']) == 7)

print('\n===== [S] 接取/DB 五档迁移 =====')
ok('S19 建表约束已放宽到 0-6', 'CHECK(branch BETWEEN 0 AND 6)' in src)
ok('S20 旧库迁移逻辑存在', "'BETWEEN 0 AND 6' not in old_sql" in src and 'DROP TABLE native_sanjie_branch_progress' in src)
ok('S21 迁移保留旧记录', "SELECT * FROM native_sanjie_branch_progress" in src and
   'INSERT INTO native_sanjie_branch_progress(character_id,branch,day,accepted,completed,next_ring)' in src)
# 真迁移演练：老表 CHECK(0..3) 带一条记录，跑 schema() 后应变为 CHECK(0..4) 且记录保留
db = sqlite3.connect(':memory:')
db.row_factory = sqlite3.Row
db.executescript('''
  CREATE TABLE characters(id INTEGER PRIMARY KEY);
  INSERT INTO characters VALUES(1);
  CREATE TABLE native_sanjie_branch_progress(
    character_id INTEGER NOT NULL REFERENCES characters(id),branch INTEGER NOT NULL CHECK(branch BETWEEN 0 AND 3),
    day TEXT NOT NULL,accepted INTEGER NOT NULL DEFAULT 0,completed INTEGER NOT NULL DEFAULT 0,
    next_ring INTEGER NOT NULL DEFAULT 1 CHECK(next_ring BETWEEN 1 AND 10),PRIMARY KEY(character_id,branch));
  INSERT INTO native_sanjie_branch_progress VALUES(1,2,'2026-11-27',3,12,4);
''')
# 只抽取 schema() 函数体在本机执行，避免整套 import 依赖
tree = ast.parse(src)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'schema')
mod = ast.Module(body=[fn], type_ignores=[])
ns = {'TASK_LIMIT': 10}
exec(compile(mod, 'schema', 'exec'), ns)
ns['schema'](db)
sql = db.execute("SELECT sql FROM sqlite_master WHERE name='native_sanjie_branch_progress'").fetchone()[0]
rows = [tuple(r) for r in db.execute('SELECT * FROM native_sanjie_branch_progress')]
ok('S22 迁移后表约束 0-6', 'BETWEEN 0 AND 6' in sql, sql)
ok('S23 迁移后旧记录保留', rows == [(1, 2, '2026-11-27', 3, 12, 4)], rows)
db.execute("INSERT INTO native_sanjie_branch_progress VALUES(1,6,'2026-11-27',1,0,1)")
ok('S24 第七档 branch=6 可写入', db.execute('SELECT count(*) FROM native_sanjie_branch_progress WHERE branch=6').fetchone()[0] == 1)

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
