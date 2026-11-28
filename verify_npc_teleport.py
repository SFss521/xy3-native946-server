# -*- coding: utf-8 -*-
"""三界令传送使 齐冠 传送功能离线验证（不连服务端、不碰线上库）。

覆盖：七档任务名（流程表口径）+ 离开、关闭对话、七档传送目标场景与
精确落点可走、走近校验、分派入口挂接、版本号升级。
运行：runtime\\python.exe -B -X utf8 verify_npc_teleport.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PASS = FAIL = 0
EXPECT_LABELS = ['御前比武（40~49级）', '捉拿刺客（50~59级）', '长安驱邪（60~69级）',
                 '扬威西域（70~79级）', '收服叛军（80~89级）', '武林盟主（90~99级）',
                 '破除邪阵（100级以上）', '离开']
EXPECT_ROUTES = {0: (2003, (60, 164)), 1: (2003, (7, 135)), 2: (2001, (326, 38)),
                 3: (2006, (42, 86)), 4: (2027, (416, 178)), 5: (2001, (524, 274)),
                 6: (2256, (143, 62))}


def ok(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS  ' + name)
    else:
        FAIL += 1
        print('FAIL  ' + name + ('  :: ' + str(extra) if extra else ''))


class StubGame:
    """最小 Game 替身：只承载菜单与场景切换所需字段。"""

    def __init__(self, x=598, y=56):
        self.character = dict(id=1, map_id=2001, x=x, y=y)
        self.progression = None
        self.battle = None
        self.dialog_actions = []
        self.dialog_open = False
        self.dialog_npc = None
        self.last_event = None

    def menu(self, message, options=(), npc_id=None, *, speaker=0):
        self.dialog_open = bool(options)
        self.dialog_npc = npc_id
        self.last_menu = (message, list(options), npc_id)
        return ('menu', message, list(options), npc_id)

    def change_scene(self, route, request_key):
        self.last_route = route
        self.last_key = request_key
        self.dialog_open = False
        self.last_event = dict(action='scene_changed', to=route['to'], position=route['arrival'])
        return ('scene', route)


from native946_sqlite_runtime import bootstrap

bootstrap(strict=True)

from native946_map import load_map
from native946_npc_services import NpcServices
from native946_npc_teleport import DESTINATIONS, NPC, tier_label, tiers
from native946_world import world

npc = world().npc(*NPC)
ok('V1 齐冠 NPC 存在于长安，标题为三界令传送使',
   npc is not None and npc['title'] == '三界令传送使' and npc['name'] == '齐冠', npc)
ok('V2 落点表覆盖全部七档', set(DESTINATIONS) == set(range(7)))
ok('V3 档位文案取自规则', [tier_label(tiers()[i]) for i in sorted(DESTINATIONS)] == EXPECT_LABELS[:7])

print('\n===== [S] 对话菜单 =====')
game = StubGame()
reply = NpcServices(game).menu(npc)
labels = game.last_menu[1] if hasattr(game, 'last_menu') else []
ok('S1 点齐冠返回对话而非兜底提示', isinstance(reply, tuple) and reply[0] == 'menu')
ok('S2 选项八项：七档任务 + 离开', labels == EXPECT_LABELS, labels)
ok('S3 对话标题带「可传送」', '可传送' in game.last_menu[0], game.last_menu[0])
ok('S4 dialog_actions 八个动作已挂载', len(game.dialog_actions) == 8
   and [a['kind'] for a in game.dialog_actions] == ['npc_teleport'] * 8
   and [a.get('op') for a in game.dialog_actions] == ['go'] * 7 + ['close'], game.dialog_actions)
ok('S5 对话绑定在齐冠 npc_id', game.last_menu[2] == NPC[1])
ok('S5.1 长安驱邪已出现在传送菜单', any('长安驱邪' in label for label in labels), labels)

print('\n===== [S] 七档传送 =====')
for branch, (scene, arrival) in EXPECT_ROUTES.items():
    game = StubGame()
    NpcServices(game).menu(npc)
    action = next(a for a in game.dialog_actions if a.get('branch') == branch)
    reply = NpcServices(game).execute(NPC[1], action)
    route = getattr(game, 'last_route', None)
    walkable = load_map(scene).walkable(*route['arrival']) if route else False
    ok('S6.%d %s -> 场景%s 落点%s 可走' % (branch + 1, tier_label(tiers()[branch]), scene,
                                      route and route['arrival']),
       isinstance(reply, tuple) and reply[0] == 'scene' and route['to'] == scene and walkable
       and tuple(route['arrival']) == arrival, (route, walkable))
    ok('S6.%d.1 事件记录档位与落点' % (branch + 1),
       game.last_event.get('npc_teleport', {}).get('branch') == tiers()[branch]['branch']
       and game.last_event['npc_teleport']['to'] == scene, game.last_event)

print('\n===== [S] 离开与校验 =====')
game = StubGame()
NpcServices(game).menu(npc)
reply = NpcServices(game).execute(NPC[1], dict(kind='npc_teleport', op='close'))
ok('S7 离开关闭对话且不传送', game.dialog_open is False and getattr(game, 'last_route', None) is None
   and isinstance(reply, tuple) and reply[2] == [] and reply[1] == '', reply)

game = StubGame(x=550, y=56)  # 距齐冠 (598,56) 48 格，超过 12 格交谈距离
raised = ''
try:
    NpcServices(game).execute(NPC[1], dict(kind='npc_teleport', op='go', branch=0))
except ValueError as error:
    raised = str(error)
ok('S8 离得远时拒绝传送', '请走近' in raised, raised)

game = StubGame()
raised = ''
try:
    NpcServices(game).execute(NPC[1], dict(kind='npc_teleport', op='go', branch=9))
except ValueError as error:
    raised = str(error)
ok('S9 非法档位被拒', '不可用' in raised, raised)

print('\n===== [S] 挂接与版本 =====')
services = (ROOT / 'native946_npc_services.py').read_text('utf8')
gameplay = (ROOT / 'native946_gameplay.py').read_text('utf8')
ok('S10 menu 入口挂接 npc_teleport', 'from native946_npc_teleport import menu as teleport_menu' in services)
ok('S11 execute 分派挂接 npc_teleport', "if action['kind']=='npc_teleport':" in services)
ok('S12 npc_services 版本升到 25', 'REFERENCE_WIRE_VERSION=25' in services)
ok('S13 gameplay 最低版本同步 25', "_feature=='native946_npc_services':_minimum=25" in gameplay)

world_data = json.loads((ROOT / 'native946_world_data.json').read_text('utf8'))
routes = [r for r in world_data['npc_transports'] if r['npc_id'] == NPC[1]]
ok('S14 未改动原生传送线路表（4198 仍走专用模块）', routes == [], routes)

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)