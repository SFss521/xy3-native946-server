# -*- coding: utf-8 -*-
"""三界令·七档结构验证（对照《大话3经典版三界令任务流程表》）。

流程表口径：
  40御前比武(5场/4枚) → 50捉拿刺客(5场/4枚) → 60长安驱邪(4场/5枚) →
  70扬威西域(5场/5枚) → 80收服叛军(4场/6枚) → 90武林盟主(5场/6枚) →
  100破除邪阵(5场/7枚)；一轮为一环，一环内按场次顺序清完才结算三界令。

离线运行，不连服务端、不碰游戏：
  python -B -X utf8 verify_sanjie_tiers.py
"""
import json
import sys
from pathlib import Path

from native946_sqlite_runtime import bootstrap

bootstrap(strict=True)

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
from native946_map import load_map
from native946_world import world

RULES = json.loads((ROOT / 'native946_reference_rules.json').read_text('utf8'))
TIERS = RULES['activities']['sanjie']['tiers']
FLAT = RULES['activities']['sanjie']['targets']
DUEL = json.loads((ROOT / 'native946_sanjie_duel_data.json').read_text('utf8'))
WORLD = json.loads((ROOT / 'native946_world_data.json').read_text('utf8'))

SHAPES = {row.get('shape') for rows in WORLD['npcs'].values() for row in rows}
try:
    WILD = json.loads((ROOT / 'native946_wilderness_data.json').read_text('utf8'))
    SHAPES.update(r.get('type') for r in (WILD.get('species') or {}).values() if r.get('type'))
except FileNotFoundError:
    pass

# 流程表 01「三界令总览」：等级段 / 任务名 / 场次 / 顺序 / 三界令数
TABLE = [
    dict(branch='御前比武', level=40, points=4,
         fights=[('西路军五虎', 4103), ('东路军三杰', 4108), ('大内双龙', 4111),
                 ('李天佑', 2150), ('尉迟敬德', 2156)]),
    dict(branch='捉拿刺客', level=50, points=4,
         fights=[('四大侍卫', 4113), ('侍卫长曹错', 4117), ('刺客曾无名', 4118),
                 ('刺客钱无惧', 4119), ('刺客贺无心', 4120)]),
    dict(branch='长安驱邪', level=60, points=5,
         fights=[('李二', 4121), ('王麻子', 4122), ('何老实', 4123), ('赵铁汉', 4124)]),
    dict(branch='扬威西域', level=70, points=5,
         fights=[('第一刀客屠吐克', 4133), ('第一射手骨铎路', 4134), ('第一刺客阿提娜', 4135),
                 ('第一勇士额哈里', 4136), ('突厥万夫长花查花差', 4137)]),
    dict(branch='收服叛军', level=80, points=6,
         fights=[('邹韦', 4146), ('涂泗', 4150), ('文启', 4155), ('郭兆', 4159)]),
    dict(branch='武林盟主', level=90, points=6,
         fights=[('河朔第一剑客（周威）', 4125), ('妙手', 4126), ('松明道人', 4127),
                 ('绝情仙子', 4128), ('四绝阵', 4129)]),
    dict(branch='破除邪阵', level=100, points=7,
         fights=[('枯木阵护阵使者（洞渊蛟）', 6025), ('息土阵护阵使者（龟丞相）', 6026),
                 ('弱水阵护阵使者（玄武）', 6022), ('业火阵护阵使者（赤风妖）', 6023),
                 ('次金阵护阵使者（恶人虎）', 6024)]),
]
# 表格里的数字，防止拿生成结果自证
EXPECTED = {'御前比武': 5, '捉拿刺客': 5, '长安驱邪': 4, '扬威西域': 5,
            '收服叛军': 4, '武林盟主': 5, '破除邪阵': 5}

def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


print('\n===== [T] 七档与场次顺序 =====')
ok('T1 三界令是七档且顺序按流程表', [t['branch'] for t in TIERS] == [r['branch'] for r in TABLE],
   [t['branch'] for t in TIERS])
ok('T2 档位数量不是旧的五档', len(TIERS) == 7, len(TIERS))
for index, row in enumerate(TABLE):
    tier = TIERS[index]
    nodes = tier.get('targets') or []
    expected_ids = [npc for _, npc in row['fights']]
    ok('T3-%d %s 场次数=%d（流程表）' % (index, row['branch'], EXPECTED[row['branch']]),
       len(nodes) == EXPECTED[row['branch']] == tier.get('rings') == Q.quest_rings('sanjie', index),
       (len(nodes), tier.get('rings'), Q.quest_rings('sanjie', index), EXPECTED[row['branch']]))
    ok('T4-%d %s 目标链顺序与流程表一致' % (index, row['branch']),
       [n['npc_id'] for n in nodes] == expected_ids,
       ([n['npc_id'] for n in nodes], expected_ids))
    ok('T5-%d %s 门槛 %d 级' % (index, row['branch'], row['level']),
       tier['level'] == row['level'], tier['level'])
    ok('T6-%d %s 结算 %d 枚三界令' % (index, row['branch'], row['points']),
       int(tier.get('token_points') or 0) == row['points']
       and int(FLAT[index]['points']) == row['points'], (tier.get('token_points'), FLAT[index]['points']))
    missing = [n['npc_id'] for n in nodes if world().npc(n['scene_id'], n['npc_id']) is None]
    ok('T7-%d %s 目标 NPC 都在对应场景真实存在' % (index, row['branch']), not missing, missing)
    blocked = []
    for node in nodes:
        npc = world().npc(node['scene_id'], node['npc_id'])
        try:
            load_map(node['scene_id']).nearest_walkable(npc['x'] // 20, npc['y'] // 20)
        except Exception:
            blocked.append(node['npc_id'])
    ok('T8-%d %s 目标落点都能走到' % (index, row['branch']), not blocked, blocked)
    ok('T9-%d %s 场次都有标题与打法要点' % (index, row['branch']),
       all(n.get('label') and n.get('note') for n in nodes),
       [(n.get('label'), bool(n.get('note'))) for n in nodes])
    ok('T10-%d %s 掉落装备清单取自流程表' % (index, row['branch']),
       len(tier.get('drops') or []) >= 6, tier.get('drops'))

ok('T11 破除邪阵五关都是流程表的护阵使者名',
   [n['name'] for n in TIERS[6]['targets']] == ['洞渊蛟', '龟丞相', '玄武', '赤风妖', '恶人虎'],
   [n['name'] for n in TIERS[6]['targets']])
ok('T12 破除邪阵落在火焰山的五行阵实体上',
   TIERS[6]['targets'][0]['scene_id'] == 2256
   and [n['npc_id'] for n in TIERS[6]['targets']] == [6025, 6026, 6022, 6023, 6024])
ok('T13 长安驱邪四个目标都是长安城里的"鬼鬼祟祟"NPC',
   all(n['scene_id'] == 2001 and '鬼鬼祟祟' in (world().npc(n['scene_id'], n['npc_id']).get('title') or '')
       for n in TIERS[2]['targets']),
   [world().npc(n['scene_id'], n['npc_id']).get('title') for n in TIERS[2]['targets']])
ok('T14 捉拿刺客前两关是宫城侍卫、后三关是建成余党',
   all(world().npc(n['scene_id'], n['npc_id']).get('title') in ('大内侍卫', '大内侍卫长')
       for n in TIERS[1]['targets'][:2])
   and all(world().npc(n['scene_id'], n['npc_id']).get('title') == '建成余党'
           for n in TIERS[1]['targets'][2:]))
ok('T15 武林盟主压轴是四绝阵四人', len(DUEL['opponents']['4129']['party']) == 4,
   [p['name'] for p in DUEL['opponents']['4129']['party']])

print('\n===== [P] 每场战斗阵容 =====')
for index, row in enumerate(TABLE):
    problems = []
    for node in TIERS[index]['targets']:
        nid = str(node['npc_id'])
        script = DUEL['opponents'].get(nid)
        if not script:
            problems.append((nid, 'missing'))
            continue
        party = script.get('party') or []
        if not party:
            problems.append((nid, 'empty party'))
            continue
        if int(party[0]['shape']) != int(node['shape']):
            problems.append((nid, '主怪造型与目标造型不一致'))
        if script.get('name') != node['name']:
            problems.append((nid, 'name 不一致'))
        bad = [u['shape'] for u in party if u['shape'] not in SHAPES]
        if bad:
            problems.append((nid, 'unknown shape %s' % bad))
        for unit in script.get('summon', {}).get('units') or []:
            if unit['shape'] not in SHAPES:
                problems.append((nid, 'summon unknown shape %s' % unit['shape']))
    ok('P1-%d %s 每场都有阵容且造型真实' % (index, row['branch']), not problems, problems)

print('\n===== [S] 召唤小怪（机制不变，按流程表配到关卡） =====')
def summon_of(nid):
    return DUEL['opponents'][str(nid)].get('summon') or {}


ok('S1 南宫不忧仍第2回合丢酒鬼赌鬼',
   int(summon_of(4111).get('round') or 0) == 2
   and [(u['name'], u['shape'], u['count']) for u in summon_of(4111)['units']]
   == [('酒鬼', 3153, 2), ('赌鬼', 3154, 1)], summon_of(4111))
ok('S2 李天佑仍在玩家/宠物动作结束时喊禁卫军',
   summon_of(2150).get('trigger') == 'party'
   and [(u['name'], u['shape'], u['count']) for u in summon_of(2150)['units']]
   == [('禁卫军', 2582, 9)], summon_of(2150))
ok('S3 李二带3小鬼', [u['count'] for u in summon_of(4121)['units']] == [3])
ok('S4 王麻子带5鬼打手（开战即在场）',
   len(DUEL['opponents']['4122']['party']) == 6
   and [p['name'] for p in DUEL['opponents']['4122']['party'][1:]] == ['鬼打手'] * 5)
ok('S5 何老实第2回合召唤9个小怪',
   int(summon_of(4123).get('round') or 0) == 2 and summon_of(4123)['units'][0]['count'] == 9)
ok('S6 赵铁汉带9小怪', summon_of(4124)['units'][0]['count'] == 9)
ok('S7 曾无名会分身', summon_of(4118)['units'][0]['name'] == '曾无名的分身')
ok('S8 骨铎路带突厥散兵', summon_of(4134)['units'][0]['name'] == '突厥散兵')
ok('S9 阿提娜会分身', summon_of(4135)['units'][0]['name'] == '阿提娜的分身')
ok('S10 尉迟敬德单人收尾、不召唤', not DUEL['opponents']['2156'].get('summon'))
ok('S11 战斗代码里的召唤机制未改（_summon / 两个回合钩子都在）',
   all(token in (ROOT / 'native946_npc_quests.py').read_text('utf8') for token in
       ('def _summon(self, runtime, summon):', 'def on_round_start(self, runtime):',
        'def after_round(self, runtime):', "summon.get('trigger')!='party'")))

print('\n===== [R] 一环推进与结算 =====')
src = (ROOT / 'native946_npc_quests.py').read_text('utf8')
ok('R1 打完最后一场才收尾',
   "if int(task.get('ring') or 0)>=quest_rings('sanjie',branch):return ()" in src)
ok('R2 战斗结束自动切到下一场（advance_sanjie 用目标链）', 'nodes=sanjie_targets(tiers[branch])' in src)
ok('R3 只有清完一环才累计轮数',
   "sanjie_final = task['kind']=='sanjie' and ring>=quest_rings" in src)
ok('R4 追踪面板按场次显示', "'/'+str(rings)+'场'" in src)
ok('R5 每档收尾台词都在', all(t.get('task_end_final') for t in TIERS))
ok('R6 三界令枚数按档位写死（token_points 优先）',
   "points=int(tier.get('token_points') or target['points']) if last else 0" in src)
ok('R7 分支表允许七档（CHECK 0..6）', 'BETWEEN 0 AND 6' in src)
ok('R8 旧库迁移条件改成 0..6',
   "'BETWEEN 0 AND 6' not in old_sql" in src)

print('\n===== [V] 数值口径 =====')
ok('V1 奖励表七档齐全', len(FLAT) == 7, len(FLAT))
ok('V2 奖励表 points 与档位一致',
   [int(r['points']) for r in FLAT] == [r['points'] for r in TABLE],
   [r['points'] for r in FLAT])
ok('V3 每日三界令上限口径入库',
   [tuple(x) for x in Q.TOKEN_CAP_STEPS] == [(0, 40, 102, 4), (1, 30, 102, 5), (1, 103, 122, 6),
                                            (2, 45, 122, 7), (2, 123, 142, 8)],
   Q.TOKEN_CAP_STEPS)
ok('V4 上限函数按转生/等级取档',
   Q.sanjie_token_cap({'rebirth': 0, 'level': 60}) == 4
   and Q.sanjie_token_cap({'rebirth': 1, 'level': 110}) == 6
   and Q.sanjie_token_cap({'rebirth': 2, 'level': 140}) == 8)
ok('V5 上限默认不生效（本机放宽）', RULES['activities']['sanjie'].get('daily_token_cap') is False)
ok('V6 组队人数默认放宽（官服要求3人）',
   int(RULES['activities']['sanjie'].get('team_min') or 0) == 1)

print('\n===== [W] 奖励矩阵（七档 × 每场） =====')
from random import Random

bad = []
for index, row in enumerate(TABLE):
    total = EXPECTED[row['branch']]
    for ring in range(1, total + 1):
        value = Q.reward('sanjie', 100, ring, Random('w-%d-%d' % (index, ring)), index)
        want = row['points'] if ring == total else 0
        if int(value['points']) != want:
            bad.append((row['branch'], ring, value['points'], want))
        if value['experience'] <= 0 or value['gold'] <= 0:
            bad.append((row['branch'], ring, 'exp/gold'))
ok('W1 只有最后一场结算三界令，枚数等于流程表', not bad, bad)
ok('W2 越界环数会被拒绝', all(_raises(lambda: Q.reward('sanjie', 100, total + 1,
                                                         Random('x'), index))
                              for index, total in enumerate(EXPECTED.values())))
ok('W3 quest_rings 与实际场次一致',
   [Q.quest_rings('sanjie', i) for i in range(7)] == [r['points'] and EXPECTED[r['branch']] for r in TABLE],
   [Q.quest_rings('sanjie', i) for i in range(7)])

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
