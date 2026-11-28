# -*- coding: utf-8 -*-
"""三界令·御前比武真服战斗流程验证（离线，不连服务端、不碰其他游戏）。
运行：python -B -X utf8 verify_sanjie_duel.py
覆盖：红字任务名、点档位直接开打、五关阵容、第2回合增援、战后台词、下一环自动推进。"""
import ast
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

src = (ROOT / 'native946_npc_quests.py').read_text('utf8')
ast.parse(src)
data = Q.DUEL

print('\n===== [D] 静态源码与真服数据 =====')
ok('D1 目标追踪使用 #R 红字', "'：与#R'+row['name']+'#n对话。" in src)
ok('D2 点档位 op=sanjie_stage 存在', "if op=='sanjie_stage':" in src)
ok('D3 对话三行全是可点选项（正文留空，不重复文案）',
   "[('任务： ['+name+']'" in src
   and "'<我找你有其他事>'" in src and "('离开'" in src)
ok('D3b 第一行任务项绑 sanjie_stage（进战斗），第二行其他事绑 sanjie_other（不战斗）',
   "('任务： ['+name+']',dict(kind='npc_quest',op='sanjie_stage'" in src
   and "('<我找你有其他事>',dict(kind='npc_quest',op='sanjie_other'" in src)
ok('D4 点「御前比武」这一项直接进入战斗',
   "op='sanjie_stage',task=row['id']" in src
   and "self.g.last_event=dict(action='sanjie_target_engaged'" in src
   and src.split("if op=='sanjie_stage':")[1].split("if op=='sanjie_other':")[0]
       .strip().endswith("return self.start(row)"))
ok('D5 回合增援钩子已挂接', 'def after_round(self, runtime):' in src)
ok('D6 战后自动推进已挂接', 'replies=advance_sanjie(g,self.task)' in src)
ok('D7 战后对话窗口已挂接', "g.dialog_actions=[dict(kind='npc_quest',op='close')]" in src)
ok('D8 阵容按 duel 数据 party 逐关生成',
   "party=duel_script(task['npc']).get('party')" in src)
ok('D8b 清掉参考怪模型，避免地府墓碑造型', "base.pop('reference_monster',None)" in src)
ok('D8c 场景覆盖包不携带 effect', "member_click=1)\n            overrides.append" in src)
ok('D9 真服御前比武五环顺序（其余四档见 verify_sanjie_tiers.py）',
   [str(n['npc_id']) for n in Q.ACTIVITIES['sanjie']['tiers'][0]['opponents']]
   == ['4103', '4108', '4111', '2150', '2156'],
   [str(n['npc_id']) for n in Q.ACTIVITIES['sanjie']['tiers'][0]['opponents']])
ok('D10 南宫不忧挑衅台词逐字', data['opponents']['4111']['challenge'] ==
   '能打败我大唐东西两路大军的精英，你已经很不错了！但是，你的好运气就到此为止了！')
ok('D11 南宫不忧战败台词逐字', data['opponents']['4111']['defeat'] ==
   '好久没有试过失败的滋味了……没想到，还是这样的苦呀！')
ok('D12 李天佑召唤台词逐字', data['opponents']['2150']['summon']['notice'] ==
   '李天佑一声令下，禁卫军如潮水般涌来！')
ok('D13 李天佑战败台词逐字', data['opponents']['2150']['defeat'] ==
   '果然好本事！如此高手若能为我大唐效力，必将无往不利！相信尉迟老将军也会同意我的吧！')
ok('D14 尉迟敬德为单人关，不召唤小兵', not data['opponents']['2156'].get('summon'))
ok('D15 召唤小兵按流程表配到具体关卡（御前两关 + 长安驱邪/捉拿刺客/扬威西域）',
   sorted(n for n, o in data['opponents'].items() if o.get('summon'))
   == sorted(['2150', '4111', '4118', '4119', '4120', '4121', '4123', '4124', '4134', '4135']),
   sorted(n for n, o in data['opponents'].items() if o.get('summon')))
ok('D17b 李天佑召唤挂在「玩家动作结束」时机',
   data['opponents']['2150']['summon'].get('trigger') == 'party')
ok('D15b 猛虎张涛/武大智/尉迟敬德不召唤',
   not any(data['opponents'][n].get('summon') for n in ('4103', '4108', '2156')))
ok('D16 每关出场人数：张涛5、武大智3、南宫2、李天佑1、尉迟敬德1',
   [len(data['opponents'][n]['party']) for n in ('4103', '4108', '4111', '2150', '2156')]
   == [5, 3, 2, 1, 1],
   {n: len(data['opponents'][n]['party']) for n in ('4103', '4108', '4111', '2150', '2156')})
ok('D17 南宫不忧第2回合召唤、李天佑第1回合召唤',
   int(data['opponents']['4111']['summon']['round']) == 2
   and int(data['opponents']['2150']['summon']['round']) == 1)

print('\n===== [P] 目标阶段存取 =====')
db = sqlite3.connect(':memory:')
db.row_factory = sqlite3.Row
db.executescript('CREATE TABLE characters(id INTEGER PRIMARY KEY); INSERT INTO characters VALUES(1);')
Q.schema(db)
ok('P1 新阶段表已建立', db.execute(
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_sanjie_target_phase'").fetchone() is not None)
ok('P2 默认阶段为准备态', Q.target_phase(db, 1, 1) == 'ready')
Q.set_target_phase(db, 1, 1, 'engaged')
ok('P3 选任务后进入战斗态', Q.target_phase(db, 1, 1) == 'engaged')
Q.set_target_phase(db, 1, 1, 'ready')
ok('P4 阶段可复位', Q.target_phase(db, 1, 1) == 'ready')
# 在线老库缺表时：只读路径按准备态兜底，写入路径自愈建表
legacy = sqlite3.connect(':memory:')
legacy.row_factory = sqlite3.Row
Q.set_target_phase(legacy, 1, 1, 'engaged')
ok('P5 缺表时写入路径自愈建表', legacy.execute(
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_sanjie_target_phase'").fetchone() is not None)
ok('P6 缺表时读取按准备态兜底',
   Q.target_phase(sqlite3.connect(':memory:'), 1, 1) == 'ready')
# 历史脏行：旧 INSERT 把 kind/branch 写反（kind='0'、branch='sanjie'），读取时必须自愈
now = int(__import__('time').time())
db.execute("INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic)"
           " VALUES('dirty1','0','sanjie',1,?,?,2003,101,131,4111,'南宫不忧',2078,0)", (now, now + 999999))
dirty_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
db.execute("INSERT INTO native_npc_quest_members(task_id,character_id,ring,state) VALUES(?,?,3,'active')",
           (dirty_id, 1))
db.execute("INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic)"
           " VALUES('dirty2','zzz','qqq',1,?,?,2003,101,131,4111,'南宫不忧',2078,0)", (now, now + 999999))
junk_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
db.execute("INSERT INTO native_npc_quest_members(task_id,character_id,ring,state) VALUES(?,?,1,'active')",
           (junk_id, 1))
db.commit()
rows = Q.active_records(db, 1)
fixed = [r for r in rows if r['id'] == dirty_id]
ok('P7 写反的 kind/branch 读取时自动纠正',
   bool(fixed) and fixed[0]['kind'] == 'sanjie' and fixed[0]['branch'] == 0, fixed[0] if fixed else None)
ok('P8 无法识别的脏行读取时被跳过', not [r for r in rows if r['id'] == junk_id])
ok('P9 纠正后的行能正常生成追踪包',
   bool(fixed) and Q.task_details(fixed[0])['title'].startswith('【三界令】'),
   Q.task_details(fixed[0]) if fixed else None)


class FakeProgression:
    cid = 1

    def __init__(self, db):
        self.db = db
        self._cached_snapshot = None

    @contextmanager
    def transaction(self, write=True):
        yield self.db

    def task_packets(self):
        return ('TASK',)


class FakeGame:
    def __init__(self, db):
        self.progression = FakeProgression(db)
        self.character = {'map_id': 2003, 'x': 61, 'y': 164, 'id': 1}
        self.dialog_actions = []
        self.dialog_open = False
        self.dialog_npc = None
        self.battle = None
        self.last_event = None
        self._quest_visible = set()
        self.menu_calls = []

    def menu(self, text, options=(), npc_id=None, *, speaker=0):
        self.menu_calls.append((text, list(options), npc_id))
        self.dialog_open = bool(options)
        self.dialog_npc = npc_id
        return ('MENU', text, tuple(options))

    def defer_packets(self, fn, *, fallback=None):
        return fn()

    def fighter(self, fid, role, name, camp, warrior_type, slot=1, level=1, *, mid=2147):
        return ('FIGHTER', fid, name, slot, mid)


ROW = dict(id=1, kind='sanjie', branch=0, ring=3, npc=4111, name='南宫不忧', shape=2078,
           scene=2003, x=101, y=131, dynamic=0, school_objective=None, expires=9999999999)


def quests(game):
    q = Q.Quests.__new__(Q.Quests)
    q.g = game
    q.p = game.progression
    q.active = lambda kind=None: [ROW]
    q.target = lambda row: None
    return q


print('\n===== [L] 一次对话、点档位直接开打 =====')
game = FakeGame(db)
q = quests(game)
started = []
q.start = lambda row: (started.append(row['id']) or ('BATTLE', row['id']))
first = q.look(4111)
ok('L1 正文留空（三行全部由选项渲染，避免多一行点不动的标题）',
   first[1] == '', first)
ok('L2 三行依次：任务：[御前比武] / <我找你有其他事> / 离开',
   tuple(first[2]) == ('任务： [御前比武]', '<我找你有其他事>', '离开'), first[2])
ok('L2b 第一行写档位名，第二行仍是常规入口',
   '御前比武' in first[2][0] and '我找你有其他事' in first[2][1], first[2])
menus_before = len(game.menu_calls)
staged = q.execute(4111, dict(kind='npc_quest', op='sanjie_stage', task=1))
ok('L3 点档位后阶段变战斗态', Q.target_phase(db, 1, 1) == 'engaged')
ok('L4 点档位即直接进入战斗（无需第二段对话）',
   started == [1] and staged == ('BATTLE', 1), (started, staged))
ok('L5 点档位后不再弹任何对话窗口，直接交给战斗',
   staged == ('BATTLE', 1) and len(game.menu_calls) == menus_before,
   (staged, len(game.menu_calls), menus_before))
again = q.look(4111)
ok('L6 再次点击仍是同一档位入口，不会出现第二段挑衅窗',
   again[1] == first[1] and tuple(again[2]) == tuple(first[2]), again)
Q.set_target_phase(db, 1, 1, 'ready')
ok('L7 阶段复位后仍是准备态', Q.target_phase(db, 1, 1) == 'ready')

# 第二行「<我找你有其他事>」不得触发战斗
other_game = FakeGame(db)
other_q = quests(other_game)
other_started = []
other_q.start = lambda row: (other_started.append(row['id']) or ('BATTLE', row['id']))
notice = other_q.execute(4111, dict(kind='npc_quest', op='sanjie_other', task=1))
ok('L8 点「<我找你有其他事>」不进入战斗', other_started == [] and notice[0] == 98, notice)
ok('L9 点「<我找你有其他事>」不改目标阶段', Q.target_phase(db, 1, 1) == 'ready')

print('\n===== [M] 任务目标场景覆盖包 =====')
captured = []
original_packet = Q.packet
Q.packet = lambda mid, types, values: (captured.append((mid, values[0])) or 'PACKET')
Q.set_target_phase(db, 1, 1, 'ready')
q.scene_packets(force=True)
ready_effect = [v.get('effect') for mid, v in captured if mid == 1589]
ok('M1 覆盖包不再下发 effect（避免 NPC 头顶怪光效）', ready_effect == [None], ready_effect)
captured.clear()
Q.set_target_phase(db, 1, 1, 'engaged')
q.scene_packets(force=True)
engaged_effect = [v.get('effect') for mid, v in captured if mid == 1589]
ok('M2 阶段切换不影响覆盖包字段', engaged_effect == [None], engaged_effect)
ok('M3 覆盖包保留真服 NPC 名与目标造型',
   captured and captured[-1][1]['id'] == 4111 and captured[-1][1]['name'] == '南宫不忧'
   and captured[-1][1]['type'] == 2078, captured[-1] if captured else None)
ok('M4 静态目标不进动态删除集合', 4111 not in game._quest_visible, game._quest_visible)
Q.packet = original_packet

print('\n===== [N] 场景 NPC 包已回滚 =====')
npc_cap = []
import native946_codec as _C
_packet_orig = _C.packet
_C.packet = lambda mid, types, values: (npc_cap.append(values[0]) or 'P')
world = Q.world()
world._npc_packets.clear()
world.npc_packet(2001, 4102)   # 宋寒
world.npc_packet(2001, 1001)   # 老白
world.npc_packet(2001, 4200)   # 吴轩
_C.packet = _packet_orig
ok('N1 场景 NPC 包不再携带 effect 字段', bool(npc_cap) and all('effect' not in v for v in npc_cap),
   [sorted(v) for v in npc_cap][:1])
ok('N2 名字/造型字段保持不变',
   {v['id']: v['type'] for v in npc_cap} == {4102: 2421, 1001: 2436, 4200: 2433},
   {v['id']: v['type'] for v in npc_cap})
world._npc_packets.clear()

print('\n===== [R] 回合增援 =====')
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
    def __init__(self, game):
        self.task = dict(ROW)
        self.state = {'fighters': {2001: dict(id=2001, kind='enemy', camp=3, slot=1, hp=100, hpmax=100,
                                              name='南宫不忧', attack=50, initiative=100, level=50,
                                              removed=False)},
                      'sanjie_reinforced': set()}
        self.games = {1: game}
        self.leader = 1

    def enemies(self):
        return [f for f in self.state['fighters'].values()
                if f['kind'] == 'enemy' and f['hp'] > 0 and not f.get('removed')]

    # 借用真实战斗类里的召唤实现（_summon / _summon_script）
    _summon = Q.QuestBattle._summon
    _summon_script = Q.QuestBattle._summon_script
    on_round_start = Q.QuestBattle.on_round_start


battle = FakeBattle(game)
runtime = FakeRuntime(battle.state['fighters'], game)
runtime.round = 1
Q.QuestBattle.after_round(battle, runtime)
ok('R0 南宫不忧第1回合不召唤（要两人没死撑到第2回合）',
   [f['name'] for f in battle.enemies()] == ['南宫不忧'], [f['name'] for f in battle.enemies()])
runtime.round = 2
Q.QuestBattle.after_round(battle, runtime)
names = [f['name'] for f in battle.enemies()]
ok('R1 南宫不忧召唤 2 酒鬼 + 1 赌鬼',
   names.count('酒鬼') == 2 and names.count('赌鬼') == 1, names)
ok('R2 增援单位已建模', all(f.get('prepared') for f in battle.state['fighters'].values() if f['id'] > 2001))
ok('R3 增援单位下发建模包与血条',
   any(p[0] == 'FIGHTER' and p[4] == 2128 for p in runtime.out)
   and any(p[0] == 'BARS' and p[2] for p in runtime.out), runtime.out)
_notice = data['opponents']['4111']['summon']['notice'].encode('gbk')
ok('R4 召唤台词进入战斗播报',
   any(isinstance(p, bytes) and _notice in p for p in runtime.out), runtime.out)
before = len(battle.enemies())
Q.QuestBattle.after_round(battle, runtime)
ok('R5 增援只触发一次', len(battle.enemies()) == before)

# 李天佑：玩家/宠物动作一结束就召唤，不等回合末
li = dict(ROW, npc=2150, name='李天佑', shape=2078)
li_battle = FakeBattle(game)
li_battle.task = dict(li)
li_runtime = FakeRuntime(li_battle.state['fighters'], game)
li_runtime.round = 1
Q.QuestBattle.on_round_start(li_battle, li_runtime)
ok('R6 李天佑在回合开始（指令提交后、法术结算前）立刻召唤 9 禁卫军',
   [f['name'] for f in li_battle.enemies()].count('禁卫军') == 9,
   [f['name'] for f in li_battle.enemies()])
ok('R7 李天佑召唤不再重复走回合末',
   (Q.QuestBattle.after_round(li_battle, li_runtime) is None)
   and [f['name'] for f in li_battle.enemies()].count('禁卫军') == 9)
ok('R8 召唤造型用真服怪物编号（酒鬼 3153 / 赌鬼 3154）',
   [u['shape'] for u in data['opponents']['4111']['summon']['units']] == [3153, 3154])
slots=sorted(f['slot'] for f in li_battle.enemies())
ok('R9 李天佑保持默认站位（1 号位，不强行挪到 8 号），9 名禁卫军填满 2~10',
   slots == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], slots)
ok('R9b 主将仍占 1 号位（不再被强行挪到 8 号）',
   sorted((f['slot'], f['name'] != '禁卫军') for f in li_battle.enemies())[0] == (1, True),
   [(f['name'], f['slot']) for f in li_battle.enemies()])
ok('R10 禁卫军造型与武大智一致（2582）',
   all(f['type'] == 2582 for f in li_battle.enemies() if f['name'] == '禁卫军'))

print('\n===== [A] 战后自动推进与台词 =====')
class StubQuests:
    def __init__(self, game):
        pass

    def scene_packets(self):
        return ('SCENE',)


original_quests_class = Q.Quests
Q.Quests = StubQuests
db2 = sqlite3.connect(':memory:')
db2.row_factory = sqlite3.Row
db2.executescript('CREATE TABLE characters(id INTEGER PRIMARY KEY); INSERT INTO characters VALUES(1);')
Q.schema(db2)
db2.execute("INSERT INTO native_sanjie_branch_progress(character_id,branch,day,accepted,completed,next_ring) "
            "VALUES(1,0,'2026-11-27',1,1,2)")
db2.execute('INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic) '
            "VALUES('old','sanjie',0,1,0,9999999999,2003,101,131,4111,'南宫不忧',2078,0)")
db2.execute("INSERT INTO native_npc_quest_members VALUES(1,1,3,'completed')")
game2 = FakeGame(db2)
replies = Q.advance_sanjie(game2, dict(ROW, id=1))
ok('A1 战后下发任务与场景刷新包', 'TASK' in replies and 'SCENE' in replies, replies)
row = db2.execute('SELECT * FROM native_npc_quests WHERE id<>1').fetchone()
ok('A2 下一环任务已自动建立', row is not None and row['npc'] == 4108 and row['name'] == '武大智',
   tuple(row) if row else None)
ok('A2b 新任务 kind/branch 未错位', row is not None and row['kind'] == 'sanjie' and row['branch'] == 0,
   (row['kind'], row['branch'], type(row['branch']).__name__) if row else None)
member = db2.execute('SELECT * FROM native_npc_quest_members WHERE task_id=?', (row['id'],)).fetchone()
ok('A3 下一环编号为 2 且准备态', member['ring'] == 2 and member['state'] == 'active', tuple(member))
ok('A4 阶段表默认绿色准备态', Q.target_phase(db2, row['id'], 1) == 'ready')
ok('A5 推进事件已记录', game2.last_event and game2.last_event['action'] == 'sanjie_ring_advanced',
   game2.last_event)
try:
    detail_row = dict(row)
    detail_row['ring'] = 2
    detail = Q.task_details(detail_row)
    ok('A5b 新任务可正常生成追踪包（不再 KeyError）', detail.get('title', '').startswith('【三界令】'), detail)
except Exception as exc:
    ok('A5b 新任务可正常生成追踪包（不再 KeyError）', False, repr(exc))
before_final = db2.execute('SELECT count(*) FROM native_npc_quests').fetchone()[0]
final_task = dict(ROW, ring=Q.quest_rings('sanjie', 0))
ok('A6 最后一环打完不自动重开新一轮',
   Q.advance_sanjie(game2, final_task) == ()
   and db2.execute('SELECT count(*) FROM native_npc_quests').fetchone()[0] == before_final)
Q.Quests = original_quests_class

print('\n===== [S] 三界令属性保持与战后输出 =====')
base = dict(hpmax=15000, mpmax=15000, attack=400, defense=700)
ok('S1 不再按角色属性缩放怪物气血/攻击（保持参考原值）',
   'scale_sanjie_stats' not in src and 'combat_stats=dict(base)' in src
   and 'base.pop' in src)
import inspect
import native946_gameplay as _G
ok('S2 战后对话菜单按 menu() 真实签名调用（不再 TypeError）',
   'npc_id' in inspect.signature(_G.NativeGameplay.menu).parameters
   and "g.menu(dialogue,['离开'],npc_id=self.task['npc'])" in src,
   list(inspect.signature(_G.NativeGameplay.menu).parameters))
ok('S4 结算对话只留台词，经验/现金/三界令走即时飘字',
   'dialogue=reply' in src and 'sanjie_reward_text' in src
   and "dialogue+' 经验'" not in src)
# 奖励：三界令只在最后一环发放
import random as _random
_rng = _random.Random(7)
_rings = Q.quest_rings('sanjie', 0)
_points = [Q.reward('sanjie', 60, r, _rng, 0)['points'] for r in range(1, _rings + 1)]
ok('S5 前面各环不给三界令，只有最后一环结算本轮任务才给',
   all(v == 0 for v in _points[:-1]) and _points[-1] > 0, _points)
ok('S6 每环照常给经验与现金（不是用三界令顶替经验）',
   all(Q.reward('sanjie', 60, r, _rng, 0)['experience'] > 0 and
       Q.reward('sanjie', 60, r, _rng, 0)['gold'] > 0 for r in range(1, _rings + 1)))
ok('S7 飘字文案是「枚三界令」，不再出现「三界令积分」',
   "'#n枚三界令'" in src and '三界令积分' not in src)
ok('S3 非三界令战斗不进增援逻辑',
   "if self.task['kind']!='sanjie':return" in src and "int(runtime.round)!=int(summon.get('round',1))" in src)

print('\n===== [S2] 流程表新增关卡的增援（复用同一套 _summon 代码） =====')


def summon_case(npc, name, shape, want_round, want_names):
    """跑到指定回合末，返回场上敌人名。"""
    fake = FakeBattle(game)
    fake.task = dict(ROW, npc=npc, name=name, shape=shape)
    runtime = FakeRuntime(fake.state['fighters'], game)
    for round_no in range(1, want_round + 1):
        runtime.round = round_no
        Q.QuestBattle.after_round(fake, runtime)
    return [f['name'] for f in fake.enemies()]


names = summon_case(4123, '何老实', 2082, 1, [])
ok('X1 何老实第1回合不召唤（要到第2回合）', names.count('小鬼') == 0 and len(names) == 1, names)
names = summon_case(4123, '何老实', 2082, 2, [])
ok('X2 何老实第2回合召唤 9 个小鬼', names.count('小鬼') == 9, names)
names = summon_case(4124, '赵铁汉', 2082, 1, [])
ok('X3 赵铁汉开场即 9 个小怪', names.count('小鬼') == 9, names)
names = summon_case(4121, '李二', 2378, 1, [])
ok('X4 李二带 3 个小鬼', names.count('小鬼') == 3, names)
names = summon_case(4118, '曾无名', 2424, 2, [])
ok('X5 曾无名第2回合分身 2 个', names.count('曾无名的分身') == 2, names)
names = summon_case(4135, '阿提娜', 2006, 2, [])
ok('X6 阿提娜第2回合分身 2 个', names.count('阿提娜的分身') == 2, names)
names = summon_case(4134, '骨铎路', 2005, 1, [])
ok('X7 骨铎路带 3 名突厥散兵', names.count('突厥散兵') == 3, names)
ok('X8 王麻子开战即 6 人（含 5 鬼打手）',
   len(data['opponents']['4122']['party']) == 6, len(data['opponents']['4122']['party']))


print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
