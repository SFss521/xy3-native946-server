# -*- coding: utf-8 -*-
"""三界令·七档重建（数据源：E:\\360\\大话3经典版三界令任务流程表.xlsx）。

口径（逐条对应流程表 01/02/03 三个工作表）：
  * 40~49 御前比武 / 50~59 捉拿刺客 / 60~69 长安驱邪 / 70~79 扬威西域 /
    80~89 收服叛军 / 90~99 武林盟主 / 100+ 破除邪阵，共七档；
  * 每档「场次」按表里的顺序打，场次即一环内要逐个清掉的目标数
    （御前5 / 捉拿5 / 长安驱邪4 / 扬威4·实为5 / 收服4 / 武林5 / 破除5）；
  * 完成一整轮发对应枚数三界令：4/4/5/5/6/6/7；
  * 阵容、召唤小怪、战败台词写在 native946_sanjie_duel_data.json，
    战斗里的召唤机制（QuestBattle._summon / on_round_start / after_round）一个字不动，
    本脚本只负责按表把 summon 配到对应关卡。

run:  python -B -X utf8 build_sanjie_flow.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
WORLD = json.loads((ROOT / 'native946_world_data.json').read_text('utf8'))
RULES_PATH = ROOT / 'native946_reference_rules.json'
DUEL_PATH = ROOT / 'native946_sanjie_duel_data.json'

NPCS = {}
for sid, rows in WORLD['npcs'].items():
    for row in rows:
        NPCS.setdefault(row['npc_id'], []).append(dict(row, scene_id=int(sid)))


def npc_of(scene, nid):
    for row in NPCS.get(nid, ()):
        if row['scene_id'] == int(scene):
            return row
    raise SystemExit('世界表里没有 NPC %s@%s' % (nid, scene))

# 虚拟小怪（客户端造型取自世界表真实怪物，名字按流程表口径）
MINION = {
    '小鬼': 2083,        # 独眼鬼造型
    '厉鬼': 2385,        # 红衣厉鬼造型
    '刺客': 2006,
}

DEFAULT_CHALLENGE = '能打败我大唐东西两路大军的精英，你已经很不错了！但是，你的好运气就到此为止了！'
DEFAULT_DEFEAT = '好久没有试过失败的滋味了……没想到，还是这样的苦呀！'


def fight(label, scene, leader, party, note=None, challenge=None, defeat=None,
          summon=None, name=None, shape=None):
    return dict(label=label, scene=scene, leader=leader, party=party, note=note,
                challenge=challenge, defeat=defeat, summon=summon,
                name=name, shape=shape)


TIERS = [
    dict(branch='御前比武', level=40, level_range=[40, 49], points=4, limit=20,
         denominator=40,
         task_open='御前比武（适合等级：40-49）',
         task_end='请往下一关进行切磋，我甘拜下风！！',
         task_end_final='尔等很厉害，我等佩服！！！',
         drops=['牛皮板带', '虎皮束腰', '双龙束腰', '青铜护镜', '禁卫军护镜', '天佑之铠'],
         fights=[
             fight('西路军五虎', 2003, 4103, [4103, 4104, 4105, 4106, 4107],
                   note='大唐三路精英第一轮，物理为主；常规控制+集火'),
             fight('东路军三杰', 2003, 4108, [4108, 4109, 4110],
                   note='第二轮精英；常规控制+集火'),
             fight('大内双龙', 2003, 4111, [4111, 4112],
                   note='大内侍卫，物法兼备；先控后排',
                   challenge=DEFAULT_CHALLENGE, defeat=DEFAULT_DEFEAT,
                   summon=dict(round=2, notice='南宫不忧将昨天在城墙磨刀的酒壶和骰子丢了出来！',
                               units=[dict(name='酒鬼', shape=3153, count=2),
                                      dict(name='赌鬼', shape=3154, count=1)]),
                   ),
             fight('李天佑', 2003, 2150, [2150],
                   note='单挑性质，带天佑之铠掉落；集火首领',
                   challenge='不用留手，让我们痛痛快快的打一场吧！',
                   defeat='果然好本事！如此高手若能为我大唐效力，必将无往不利！相信尉迟老将军也会同意我的吧！',
                   summon=dict(trigger='party', round=1,
                               notice='李天佑一声令下，禁卫军如潮水般涌来！',
                               units=[dict(name='禁卫军', shape=2582, count=9)]),
                   ),
             fight('尉迟敬德', 2003, 2156, [2156],
                   note='终场BOSS（比武主持）；压血量收尾',
                   defeat='尉迟敬德：你很厉害，老夫佩服！！！'),
         ]),

    dict(branch='捉拿刺客', level=50, level_range=[50, 59], points=4, limit=20,
         denominator=36,
         task_open='捉拿刺客（适合等级：50-59）',
         task_end='还有余党未擒，快追！',
         task_end_final='刺客尽擒，宫城可安！！！',
         drops=['青玉镯赝品', '青玉镯', '琥珀青玉镯', '银光镯赝品', '银光镯', '辟邪银光镯'],
         fights=[
             fight('四大侍卫', 2003, 4113, [4113, 4114, 4115, 4116],
                   note='宫内侍卫；集火',
                   challenge='大胆狂徒，竟敢闯宫城禁地！',
                   defeat='我等四人竟拦不住他……快追，别让人跑了！'),
             fight('侍卫长曹错', 2003, 4117, [4117, 4113, 4114],
                   note='侍卫首领；优先点杀',
                   challenge='侍卫长曹错在此，休想再进一步！',
                   defeat='好身手……这宫里的差事，我算是交出去了。'),
             fight('刺客曾无名', 2003, 4118, [4118],
                   note='建成余党刺客；会分身，注意偷袭',
                   challenge='既然被你找上门，那就别怪我不客气。',
                   defeat='连分身都被你破了……今日认栽！',
                   summon=dict(round=2, notice='曾无名身影一晃，两个一模一样的刺客落在场中！',
                               units=[dict(name='曾无名的分身', shape=2424, count=2)])),
             fight('刺客钱无惧', 2003, 4119, [4119],
                   note='刺客；控住再打',
                   challenge='钱某从不惧人，来吧！',
                   defeat='技不如人，无话可说。',
                   summon=dict(round=1, notice='钱无惧一挥手，暗处又窜出两个刺客！',
                               units=[dict(name='刺客', shape=MINION['刺客'], count=2)])),
             fight('刺客贺无心', 2003, 4120, [4120],
                   note='终场刺客首领；收尾集火',
                   challenge='无心之人，无牵无挂——杀！',
                   defeat='这一战……我无憾了。',
                   summon=dict(round=1, notice='贺无心一声长啸，三名刺客自梁上跃下！',
                               units=[dict(name='刺客', shape=MINION['刺客'], count=3)])),
         ]),

    dict(branch='长安驱邪', level=60, level_range=[60, 69], points=5, limit=20,
         denominator=32,
         task_open='长安驱邪（适合等级：60-69）',
         task_end='邪气未散，速往下处！',
         task_end_final='长安城内邪祟尽除，百姓称快！！！',
         drops=['珠翠项链', '琥珀项链', '五彩琥珀链', '精铁护镜', '百夫镜', '战魂镜',
                '军旅带', '将勇护腰', '战魂腰带'],
         fights=[
             fight('李二', 2001, 4121, [4121],
                   note='带3小鬼，小鬼用仙法、不抗混；仙法优先扫小鬼',
                   challenge='谁……谁在那儿？别过来！',
                   defeat='（李二浑身一抖）咦？我怎么在这儿……多谢仙长！',
                   summon=dict(round=1, notice='李二身子一抖，身后冒出三个青面小鬼！',
                               units=[dict(name='小鬼', shape=MINION['小鬼'], count=3)])),
             fight('王麻子', 2001, 4122,
                   [4122, dict(name='鬼打手', shape=MINION['小鬼']),
                    dict(name='鬼打手', shape=MINION['小鬼']),
                    dict(name='鬼打手', shape=MINION['小鬼']),
                    dict(name='鬼打手', shape=MINION['小鬼']),
                    dict(name='鬼打手', shape=MINION['小鬼'])],
                   note='BOSS与小怪都用仙法、不抗混；混住后仙法群秒',
                   challenge='麻子我可不是好惹的！',
                   defeat='好汉饶命！小的再也不敢了！'),
             fight('何老实', 2001, 4123, [4123],
                   note='第二回合召唤9个小怪，属性同前几场；先压BOSS，防止持续召唤',
                   challenge='邪祟入体，身不由己……你们小心了！',
                   defeat='（何老实瘫坐在地）那东西……终于走了……',
                   summon=dict(round=2, notice='何老实仰天一啸，九个小鬼从墙根钻了出来！',
                               units=[dict(name='小鬼', shape=MINION['小鬼'], count=9)])),
             fight('赵铁汉', 2001, 4124, [4124],
                   note='+9小怪，小怪用仙法、黑风突刺、加血，不抗混；优先清会加血的',
                   challenge='铁汉我顶得住，来吧！',
                   defeat='（赵铁汉吐出一口浊气）城里……总算清净了。',
                   summon=dict(round=1, notice='赵铁汉身后的九个小鬼一齐扑了上来！',
                               units=[dict(name='小鬼', shape=MINION['厉鬼'], count=9)])),
         ]),

    dict(branch='扬威西域', level=70, level_range=[70, 79], points=5, limit=20,
         denominator=30,
         task_open='扬威西域（适合等级：70-79）',
         task_end='还有强敌，莫要松劲！',
         task_end_final='西域扬威，大唐声名远播！！！',
         drops=['血珀镯', '斗弯镯', '斗弯血珀镯', '软玉镯', '化外镯', '化外软玉镯',
                '炼血石', '异域石', '异域炼血石'],
         fights=[
             fight('第一刀客屠吐克', 2006, 4133, [4133, 4138, 4139],
                   note='突厥刀客；集火',
                   challenge='大唐的软脚虾，也敢来阳关撒野？',
                   defeat='刀不如人，我服！'),
             fight('第一射手骨铎路', 2006, 4134, [4134],
                   note='射手，会短时间无敌；无敌回合先清小怪',
                   challenge='我的箭，你躲得过几支？',
                   defeat='箭囊空了……算你走运。',
                   summon=dict(round=1, notice='骨铎路一声呼哨，三名突厥散兵围了上来！',
                               units=[dict(name='突厥散兵', shape=2005, count=3)])),
             fight('第一刺客阿提娜', 2006, 4135, [4135],
                   note='刺客，会分身再分身；先杀本体，分身逐个清',
                   challenge='看得见我吗？',
                   defeat='分身再多，也不是你的对手……',
                   summon=dict(round=2, notice='阿提娜身形一晃，场上多出两个一模一样的人影！',
                               units=[dict(name='阿提娜的分身', shape=2006, count=2)])),
             fight('第一勇士额哈里', 2006, 4136, [4136, 4142, 4143],
                   note='突厥勇士；集火',
                   challenge='勇士的拳头，接得住吗！',
                   defeat='好力气……我认输。'),
             fight('突厥万夫长花查花差', 2006, 4137, [4137, 4144, 4145],
                   note='终场首领；收尾',
                   challenge='万夫莫敌，岂惧尔等！',
                   defeat='撤……全都撤！'),
         ]),

    dict(branch='收服叛军', level=80, level_range=[80, 89], points=6, limit=20,
         denominator=28,
         task_open='收服叛军（适合等级：80-89）',
         task_end='继续追击，剩下的叛徒！！',
         task_end_final='击杀完全部叛徒。回去复命！！！',
         drops=['将军之带', '督军之带', '龙骧之带', '武卫之镜', '奋威之镜', '虎翼之镜'],
         fights=[
             fight('邹韦', 2027, 4146, [4146, 4147, 4148],
                   note='叛军官佐；集火',
                   challenge='朝廷不仁，休怪我们反了！',
                   defeat='兄弟们……散了罢。'),
             fight('涂泗', 2027, 4150, [4150, 4149, 4153],
                   note='叛军军官；集火',
                   challenge='既已反了，就不回头！',
                   defeat='早知如此，何必当初。'),
             fight('文启', 2027, 4155, [4155, 4151, 4152],
                   note='叛军军粮官，掉将军/督军/龙骧之带；优先点杀',
                   challenge='断了我们的粮，还想让我们听话？',
                   defeat='军粮……我自己都保不住了。'),
             fight('郭兆', 2027, 4159, [4159, 4160, 4161],
                   note='终场叛军，掉武卫/奋威/虎翼之镜；收尾',
                   challenge='叛军之中，我郭兆最能打！',
                   defeat='罢了，随你去见将军。'),
         ]),

    dict(branch='武林盟主', level=90, level_range=[90, 99], points=6, limit=20,
         denominator=26,
         task_open='武林盟主（适合等级：90-99）',
         task_end='佩服佩服，请往下一关挑战！',
         task_end_final='武林盟主之位，非你莫属！',
         drops=['冰晶镯', '冰晶灵镯', '玉玑冰晶镯', '松明护符', '仙风护符', '仙风松明符',
                '罡风护腕', '罗汉镯', '灭风罗汉镯'],
         fights=[
             fight('河朔第一剑客周威', 2001, 4125, [4125],
                   note='擂台剑客；集火',
                   challenge='剑下无三合之将，请！',
                   defeat='这一剑，我输了。'),
             fight('妙手', 2001, 4126, [4126],
                   note='轻功、暗器型；控住',
                   challenge='手快过眼，你接得住么？',
                   defeat='妙手也有失手的时候。'),
             fight('松明道人', 2001, 4127, [4127],
                   note='道人法攻；优先控',
                   challenge='道法自然，尔等且看！',
                   defeat='道行尚浅，惭愧。'),
             fight('绝情仙子', 2001, 4128, [4128],
                   note='法系仙子；集火',
                   challenge='绝情绝爱，何来牵挂！',
                   defeat='情之一字，我终究没参透。'),
             fight('四绝阵', 2001, 4129, [4129, 4130, 4131, 4132],
                   note='李无锋、陈昂、公孙治、不空和尚四人结阵，物法僧兼备；按阵型逐个破，先控辅助',
                   challenge='剑、刀、掌、棍，四绝成阵，看你能破几绝！',
                   defeat='四绝阵破——武林盟主之位，非你莫属！'),
         ]),

    dict(branch='破除邪阵', level=100, level_range=[100, None], points=7, limit=20,
         denominator=24,
         task_open='破除邪阵（适合等级：100级以上）',
         task_end='阵眼未破，继续前行！',
         task_end_final='五行邪阵尽破，天下太平！！！',
         drops=['五彩镯', '五行镯', '奇门五行镯', '避水镯', '御水镯', '流光御水镯'],
         fights=[
             # 五行阵落在火焰山的五个「修罗X阵」实体上，名字/造型按流程表的护阵使者覆写
             fight('枯木阵护阵使者·洞渊蛟', 2256, 6025, [6025],
                   name='洞渊蛟', shape=2030,
                   note='五行木阵；破阵集火',
                   challenge='枯木逢春，生生不息——你破得了么？',
                   defeat='木阵已破，尔等前行罢。'),
             fight('息土阵护阵使者·龟丞相', 2256, 6026, [6026],
                   name='龟丞相', shape=2061,
                   note='土阵，高血高防；磨血破阵',
                   challenge='厚土载物，稳如泰山！',
                   defeat='土阵……竟也挡不住。'),
             fight('弱水阵护阵使者·玄武', 2256, 6022, [6022],
                   name='玄武', shape=2053,
                   note='水阵；集火',
                   challenge='弱水三千，只取一瓢——你取不走！',
                   defeat='水阵破，去吧。'),
             fight('业火阵护阵使者·赤风妖', 2256, 6023, [6023],
                   name='赤风妖', shape=2036,
                   note='火阵，法攻高；注意回血',
                   challenge='业火焚身，谁也逃不掉！',
                   defeat='火灭了……这阵，守不住了。'),
             fight('次金阵护阵使者·恶人虎', 2256, 6024, [6024],
                   name='恶人虎', shape=2037,
                   note='金阵终场；收尾破阵',
                   challenge='金阵终场，虎啸山河！',
                   defeat='五阵尽破，此阵已无用。'),
         ]),
]


def resolve_unit(scene, item):
    """party 成员：int 表示同场景真实 NPC，dict 表示按造型生成的场上单位。"""
    if isinstance(item, dict):
        return dict(name=item['name'], shape=int(item['shape']))
    row = npc_of(scene, item)
    return dict(name=row['name'], shape=int(row['shape']))


rules = json.loads(RULES_PATH.read_text('utf8'))
duel = json.loads(DUEL_PATH.read_text('utf8'))
sanjie = rules['activities']['sanjie']
old_tiers = {t['branch']: t for t in sanjie.get('tiers') or []}

tiers_out = []
flat = []
opponents = {}
for index, src in enumerate(TIERS):
    targets = []
    for node in src['fights']:
        scene, leader = node['scene'], node['leader']
        world_npc = npc_of(scene, leader)
        targets.append(dict(scene_id=int(scene), npc_id=int(leader),
                            name=node['name'] or world_npc['name'],
                            shape=int(node['shape'] or world_npc['shape']),
                            label=node['label'], note=node['note']))
        party = []
        for position, unit in enumerate(node['party']):
            if position == 0:
                party.append(dict(name=node['name'] or world_npc['name'],
                                  shape=int(node['shape'] or world_npc['shape'])))
            else:
                party.append(resolve_unit(scene, unit))
        script = dict(name=node['name'] or world_npc['name'],
                      challenge=node['challenge'] or DEFAULT_CHALLENGE,
                      defeat=node['defeat'] if node['defeat'] is not None else DEFAULT_DEFEAT,
                      party=party)
        if node['summon']:
            script['summon'] = node['summon']
            if node['summon'].get('round') == 2 and index == 0 and leader == 4111:
                script['buff_notice'] = '南宫不忧把家传的武功心法，攻击力提高了'
        opponents[str(leader)] = script

    tier = dict(task_set=115 + index,
                branch=src['branch'],
                level=src['level'],
                level_range=src['level_range'],
                limit=src['limit'],
                task_open=src['task_open'],
                task_end=src['task_end'],
                task_end_final=src['task_end_final'],
                rings=len(targets),
                token_points=src['points'],
                drops=src['drops'],
                targets=targets,
                opponents=[dict(scene_id=t['scene_id'], npc_id=t['npc_id']) for t in targets])
    tiers_out.append(tier)

    last = targets[-1]
    flat.append(dict(scene_id=last['scene_id'], npc_id=last['npc_id'],
                     x=npc_of(last['scene_id'], last['npc_id'])['x'],
                     y=npc_of(last['scene_id'], last['npc_id'])['y'],
                     shape=last['shape'], name=last['name'], branch=src['branch'],
                     denominator=src['denominator'], points=src['points']))

sanjie['tiers'] = tiers_out
sanjie['targets'] = flat
sanjie['level'] = 40
sanjie['note'] = (
    '七档按等级自动匹配（流程表：40御前比武 / 50捉拿刺客 / 60长安驱邪 / 70扬威西域 / '
    '80收服叛军 / 90武林盟主 / 100破除邪阵）。一轮为一环，一环内按流程表的场次顺序逐个清掉目标，'
    '全清才结算本轮三界令（4/4/5/5/6/6/7 枚）。')
sanjie['team_min'] = 1        # 流程表：官服要求 3 人以上；本机默认放宽，改 3 即按官服校验
sanjie['daily_token_cap'] = False   # 流程表：按转生/等级封顶 4~8 枚/日；默认关闭

# 关卡数据：整表重建，只保留真服抓到的御前比武台词与召唤
duel['version'] = 3
duel['note'] = (
    '三界令·七档关卡：阵容取自客户端世界表真实 NPC（id/造型/位置），场次顺序取自流程表；'
    '召唤小怪沿用真服机制——南宫不忧第2回合丢酒鬼赌鬼、李天佑在玩家与宠物动作结束时喊禁卫军，'
    '另按流程表给长安驱邪（李二3小鬼、王麻子5鬼打手、何老实第2回合9小怪、赵铁汉9小怪）、'
    '捉拿刺客（曾无名分身）、扬威西域（骨铎路散兵、阿提娜分身）配了同样的回合增援脚本。')
duel['opponents'] = opponents

RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False, indent=1), 'utf8')
DUEL_PATH.write_text(json.dumps(duel, ensure_ascii=False, indent=1), 'utf8')

print('档位  场次  三界令   目标链')
for tier in tiers_out:
    print('%s  %d场  %d枚  %s' % (tier['branch'], tier['rings'], tier['token_points'],
                                  '→'.join('%s(%s)' % (t['name'], t['npc_id']) for t in tier['targets'])))
