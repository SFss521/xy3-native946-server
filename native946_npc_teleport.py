"""三界令传送使 齐冠：按档位把玩家送到三界令战场。

真服截图：长安「三界令传送使 / 齐冠」对话框为
「御前比武（30~60级）」「扬威西域（55~85级）」「收服叛军（80~110级）」「离开」。
2026-11-28 按《大话3经典版三界令任务流程表》重建为七档，传送线路同步改为七条，
落点一律取该档第一场目标所站的可走格，确保"送到首个对手旁"。
档位名称与等级区间取自 native946_reference_rules.json activities.sanjie.tiers。
"""
from pathlib import Path
import json

from native946_map import load_map
from native946_world import world

REFERENCE_WIRE_VERSION = 1
NPC = (2001, 4198)          # 长安 三界令传送使 齐冠
APPROACH_CELLS = 12         # 与原生对话一致的交谈距离（格）
RULES = Path(__file__).with_name('native946_reference_rules.json')

# 档位序号 -> (目标场景, 落点格)；索引与 activities.sanjie.tiers 一致，七档全部开放传送。
DESTINATIONS = {0: (2003, (60, 164)),    # 御前比武：宫城，猛虎张涛旁
                1: (2003, (7, 135)),     # 捉拿刺客：宫城，四大侍卫·秦武旁
                2: (2001, (326, 38)),    # 长安驱邪：长安，李二附近最近可走格
                3: (2006, (42, 86)),     # 扬威西域：阳关，真服截图坐标
                4: (2027, (416, 178)),   # 收服叛军：大唐东，真服截图坐标
                5: (2001, (524, 274)),   # 武林盟主：长安，周威旁
                6: (2256, (143, 62))}    # 破除邪阵：火焰山，枯木阵·洞渊蛟旁


def tiers():
    return json.loads(RULES.read_text('utf8'))['activities']['sanjie']['tiers']


def tier_label(tier):
    low, high = tier['level_range']
    if high is None:
        return '%s（%s级以上）' % (tier['branch'], low)
    return '%s（%s~%s级）' % (tier['branch'], low, high)


def menu(game, npc):
    if (npc['scene_id'], npc['npc_id']) != NPC:
        return None
    tiers_data = tiers()
    choices = [(tier_label(tiers_data[index]), dict(kind='npc_teleport', op='go', branch=index))
               for index in sorted(DESTINATIONS)]
    choices.append(('离开', dict(kind='npc_teleport', op='close')))
    game.dialog_actions = [value for _, value in choices]
    return game.menu('可传送：', [label for label, _ in choices], npc['npc_id'])


def execute(game, nid, action):
    if game.battle is not None:
        raise ValueError('战斗中不能传送。')
    scene = game.character['map_id']
    if (scene, nid) != NPC:
        raise ValueError('这里没有三界令传送使。')
    npc = world().npc(scene, nid)
    if npc is None:
        raise ValueError('这里没有三界令传送使。')
    character = game.character
    if max(abs(npc['x'] // 20 - character['x']), abs(npc['y'] // 20 - character['y'])) > APPROACH_CELLS:
        raise ValueError('请走近三界令传送使再交谈。')
    op = action.get('op')
    if op == 'close':
        game.dialog_actions = []
        game.dialog_open = False
        return game.menu('', [], nid)
    if op != 'go':
        raise ValueError('这条传送线路不可用。')
    branch = action.get('branch')
    if type(branch) is not int or branch not in DESTINATIONS:
        raise ValueError('这条传送线路不可用。')
    target, arrival = DESTINATIONS[branch]
    x, y = load_map(target).nearest_walkable(*arrival)
    route = dict(id='npctele' + str(branch), to=target, arrival=[x, y])
    result = game.change_scene(route, (scene, nid, branch, 'npctele'))
    game.last_event['npc_teleport'] = dict(npc=nid, branch=tiers()[branch]['branch'], to=target,
                                           position=[x, y])
    return result