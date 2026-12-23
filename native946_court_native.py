"""皇城三个 NPC（袁天罡 / 李淳风 / 袁客师）的 946 原生面板入口。

协议号来自客户端 `common/protocol/**/*.pto` 清单（协议号 = 清单序号 + 3）。
字段表来自客户端脚本包里 `.pto` 定义块的常量区（`desc` + `arg_list`），
并与客户端日志 `[NET] c_xxx (...)` / `unpack protocol error ... index=N` 实测互证。

核对过的对应关系（面板 = 处理函数里 PANEL_MGR:show 的窗口）：

    3311  c_open_merge_summon_panel              dlg_merge_summon               守护三合一
    4252  c_summon_jing_stunt_main_panel         首字段 1 -> dlg_summon_huahun         守护化魂
                                                首字段 2 -> dlg_summon_activate_jing_skill 开启境技能
                                                首字段 0 -> dlg_summon_learn_jing_skill   境技能重悟
    4256  c_jing_stunt_confirm_panel             境技能确认（动作包，不是开面板）
    4349  c_open_raresummon_upgrade_panel        dlg_rare_summon               珍稀守护进阶
    4350  c_open_raresummon_upgrade_reset_panel  dlg_rare_summon_reset         珍稀守护重置
    4544  c_open_raresummon_upgrade_change_panel dlg_rare_summon_skill         珍稀守护炼技
    3829  c_summon_trans_stunt_panel             守护技能替换面板
    4514  c_summon_jing_stunt_preview_panel      dlg_summon_jing_skill_altas   境技能图鉴
    4433  c_summon_del_shanhu_panel              dlg_summon_remove_coral       移除七色珊瑚
    3306  c_open_merge_book_panel                武侯图回收（祈天法阵）          祈福祭天
    2800  c_eggexc_open_panel                    summon_egg 面板：kind=3 神兽蛋兑换（祭品神兽壹贰叁）
                                                kind=2 高级守护元神兑换（祭品高守）
    5398  c_featured_shzl_open_panel             dlg_summon_egg_feature_server（活动版，另案）
    1679  c_advitemexc_list                      dlg_shengzhu_change           圣珠还原

字段表（.pto 定义块常量区读出来的，已与客户端日志互证）：

    4349 / 4544   main_id:number, sup_id:number, main_info:string, sup_info:string
    4350          main_id:number, main_info:string
    4252          mode:number, info:string
    4256          summonid:number, old_stunt:number, new_stunt:number, op:number
    2800          super_summon_types:array<number>, kind:number
                  super_summon_types 是面板要列出的守护类型号（客户端自己取名字、
                  头像、初值方向，10 条一页）；kind 取客户端 mSUMMON_KIND_SUPER=3 /
                  mSUMMON_KIND_ADVANCED=2，换标题、格数与现金（2000000 / 300000）。
                  清单见 native946_court_lists.py
    5398          high_summon_types:array, super_summon_types:array
    1527          待定，按候选字段数探测

注意 `number` 不是 4 字节定长：首字节 = 字节数*2 + 符号位，后面跟紧凑小端数值。
所以 number(0) 是 `02 00`、number(1) 是 `02 01`、number(-1) 是 `03 01`。

打开面板前必须先 `c_close_panel("dlg_npc_chat")`，否则新面板压在下层不弹。
字段数与类型要和客户端格式完全一致：少一个就是
`unpack protocol error ... index=N msg=read length is 0`，
多一个则是 leftover 解析失败，表现都一样——对话框关了、面板不弹。
"""

import re

from native946_codec import packet

_LUA_KEY = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')

# NPC 对话框不关掉，新面板会被压住。
CLOSE_DIALOG = packet(1183, ['string'], ['dlg_npc_chat'])

# ---- 面板号（服务器 -> 客户端）
MERGE_PANEL = 3311            # 守护三合一
HUAHUN_PANEL = 4252           # 守护化魂 / 开启境技能（首字段选窗口）
JING_CONFIRM_PANEL = 4256     # 境技能重悟
UPGRADE_PANEL = 4349          # 珍稀守护进阶
RESET_PANEL = 4350            # 珍稀守护重置
CHANGE_PANEL = 4544           # 珍稀守护炼技
TRANS_PANEL = 3829            # 珍稀守护技能替换
JING_BOOK_PANEL = 4514        # 境技能图鉴
SHANHU_PANEL = 4433           # 移除七色珊瑚
QITIAN_PANEL = 3306           # 祈福祭天 = 武侯图回收（祈天法阵）
EGG_PANEL = 2800              # 神兽蛋兑换 / 高级守护元神兑换（同一个 summon_egg 面板）
EGG_KIND_SUPER = 3            # mSUMMON_KIND_SUPER：祭品神兽壹贰叁，消耗 2000000
EGG_KIND_ADVANCED = 2         # mSUMMON_KIND_ADVANCED：祭品高守，消耗 300000
SHZL_PANEL = 5398             # 守护之灵兑换：dlg_summon_egg_feature_server（活动版，另案）
SHENGZHU_PANEL = 1679         # 高级物品兑换列表 -> dlg_shengzhu_change（圣珠还原）
SHENGZHU_ALT = (1689, 1694)   # 同族另两套兑换列表（女娲石碎片 / 三界）
SHENGZHU_BUY = (2071, 2082, 2079)  # s_advitemexc_buy / s_sanjie_advitemexc_buy / s_nvwapieces_exchange

# 4252 首字段决定弹哪个窗口，来自客户端处理函数的常量顺序：
#   1 -> dlg_summon_huahun（化魂）
#   2 -> dlg_summon_activate_jing_skill（开启境技能）
#   0 -> 走 dlg_summon_skill 的技能按钮，弹 dlg_summon_learn_jing_skill（境技能重悟）
MODE_REROLL = 0
MODE_HUAHUN = 1
MODE_JING = 2

# ---- 面板里的确认动作（客户端 -> 服务器）
MERGE_RESULT = 3312           # s_merge_summon
TRANS_RESULT = 3831           # s_summon_trans_stunt
UPGRADE_RESULT = 4353         # s_raresummon_upgrade
RESET_RESULT = 4354           # s_raresummon_upgrade_reset
CHANGE_RESULT = 4546          # s_raresummon_upgrade_change
HUAHUN = 4255                 # s_summon_huahun
JING_ACTIVE = 4253            # s_summon_active_jing_stunt
JING_CAST = 4254              # s_summon_cast_jing_stunt
JING_CONFIRM = 4257           # s_summon_cast_jing_stunt_confirm
SHANHU_REMOVE = 4434          # s_summon_del_shanhu_item
EGG_CHOOSE = 2797             # s_eggexc_choose_summon（客户端放入时上行）
EGG_REPLY = 2796              # c_eggexc_choose_summon（下行回包，客户端 set_summon 画格子）
EGG_CONFIRM = 2798            # s_eggexc_confirm（summon_ids:array, kind）
SELECT_UPGRADE = 4351         # s_open_raresummon_upgrade_panel：进阶面板点「主/副守护」
SELECT_CHANGE = 4545          # s_open_raresummon_upgrade_change_panel：炼技面板点「主/副守护」
SELECT_RESET = 4352           # s_open_raresummon_upgrade_reset_panel：重置面板点守护
SHZL_EGG = 5399               # s_featured_shzl_exchange_egg
SHZL_YUANSHEN = 5400          # s_featured_shzl_exchange_yuanshen
MERGE_BOOK = 3307             # s_merge_book
RARE_CONFIRM = 1031           # 原生二次确认框回包（进阶合成确认）

ACTIONS = {MERGE_RESULT, TRANS_RESULT, UPGRADE_RESULT, RESET_RESULT, CHANGE_RESULT,
           HUAHUN, JING_ACTIVE, JING_CAST, JING_CONFIRM, SHANHU_REMOVE,
           EGG_CHOOSE, EGG_CONFIRM, SHZL_EGG, SHZL_YUANSHEN, MERGE_BOOK,
           RARE_CONFIRM, *SHENGZHU_BUY}
# 4351 / 4352 是「在面板里点了某只守护」的查询包，只回面板刷新，不入写集。
REQUESTS = set(ACTIONS) | {JING_CONFIRM_PANEL, SELECT_UPGRADE, SELECT_RESET, SELECT_CHANGE}


def _trace(event, mid, extra=''):
    """写下原生面板的实际往返，便于按日志核对是没发出去还是客户端没接。"""
    try:
        from datetime import datetime
        from pathlib import Path

        path = Path(__file__).with_name('logs') / 'native-court-panels.log'
        path.parent.mkdir(exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            # 带毫秒：客户端 log.txt 是毫秒精度，两边对齐才能把「协议名 -> 协议号」定死。
            handle.write('%s %-10s mid=%d %s\n'
                         % (datetime.now().strftime('%H:%M:%S.%f')[:-3], event, mid, extra))
    except OSError:
        pass


def _p(mid, spec):
    return packet(mid, [kind for kind, _ in spec], [value for _, value in spec])


def _burst(mid, specs):
    """字段数还没定下来的面板：把几种可能一次发下去。

    客户端只认字段数完全对得上的那一个，其它几个只写一条 unpack 错误，
    不会误开别的窗口（同一面板的首字段都填 0，弹哪个子窗口不变）。
    """
    packets = [CLOSE_DIALOG]
    for index, spec in enumerate(specs):
        _trace('burst', mid, 'spec=%d %s' % (index, [kind for kind, _ in spec]))
        packets.append(_p(mid, spec))
    return tuple(packets)


# ---------------------------------------------------------------- 面板

def merge_panel(sid=0):
    """三合一：只声明 summon_id:number（当前主位，没选时发 0）。"""
    _trace('panel', MERGE_PANEL, 'sid=%s' % (sid,))
    return CLOSE_DIALOG, _p(MERGE_PANEL, [('number', int(sid or 0))])


def huahun_panel(sid=0):
    """守护化魂：4252 首字段 1 = 化魂窗口。

    字段表（c_summon_jing_stunt_main_panel）：tag:number, summonid:number。
    第二段是「面板里当前选中的守护」，早先错发成 `'{}'` 字符串，客户端按
    数字读不出来，面板拿到的选中守护为空——点「重悟」时就会报
    「守护不属于当前角色」。
    """
    _trace('panel', HUAHUN_PANEL, 'mode=%d sid=%s' % (MODE_HUAHUN, sid))
    return CLOSE_DIALOG, _p(HUAHUN_PANEL, [('number', MODE_HUAHUN), ('number', int(sid or 0))])


def jing_panel(sid=0):
    """开启境技能：4252 首字段 2 = dlg_summon_activate_jing_skill。"""
    _trace('panel', HUAHUN_PANEL, 'mode=%d sid=%s' % (MODE_JING, sid))
    return CLOSE_DIALOG, _p(HUAHUN_PANEL, [('number', MODE_JING), ('number', int(sid or 0))])


def jing_confirm_panel(sid=0):
    """境技能重悟：还是 4252，首字段 0 走技能按钮那条分支，弹 dlg_summon_learn_jing_skill。"""
    _trace('panel', HUAHUN_PANEL, 'mode=%d sid=%s' % (MODE_REROLL, sid))
    return CLOSE_DIALOG, _p(HUAHUN_PANEL, [('number', MODE_REROLL), ('number', int(sid or 0))])


def upgrade_panel():
    """珍稀守护进阶：4349 (main_id, sup_id, main_info, sup_info)。

    「还没选」要用客户端的 `-1` 哨兵，不能写 0：客户端只在 `_summon_id2 == -1`
    时把副位当成空位（`set_add_skill()`），收到 0 会走「已选中」分支去读
    `_summon_info2`，那份档案一旦被它清空，`show_info` 立刻抛 `next(nil)`，
    「属性进阶」「技能进阶」整块都不画。
    两份档案都给空表 `{}`：`show_info` 用 `next(info1)` 判断有没有守护，
    空表就直接跳过五行与「剩余进阶」文案，与官方「没放守护时不显示」一致。
    """
    _trace('panel', UPGRADE_PANEL, 'open')
    empty = _empty_json()
    return CLOSE_DIALOG, _p(UPGRADE_PANEL, [('number', -1), ('number', -1),
                                            ('string', empty), ('string', empty)])


def reset_panel():
    """珍稀守护重置：4350 (main_id, main_info)。"""
    _trace('panel', RESET_PANEL, 'open')
    empty = _empty_json()
    return CLOSE_DIALOG, _p(RESET_PANEL, [('number', -1), ('string', empty)])


def change_panel():
    """珍稀守护炼技：4544 (main_id, sup_id, main_info, sup_info)。"""
    _trace('panel', CHANGE_PANEL, 'open')
    empty = _empty_json()
    return CLOSE_DIALOG, _p(CHANGE_PANEL, [('number', -1), ('number', -1),
                                           ('string', empty), ('string', empty)])


def trans_panel():
    """珍稀守护技能替换：3829，与 4544 同族字段。"""
    _trace('panel', TRANS_PANEL, 'open')
    empty = _empty_json()
    return CLOSE_DIALOG, _p(TRANS_PANEL, [('number', -1), ('number', -1),
                                          ('string', empty), ('string', empty)])


def jing_book_panel():
    """境技能图鉴：处理函数没有参数，空包即可。"""
    _trace('panel', JING_BOOK_PANEL, 'open')
    return CLOSE_DIALOG, _p(JING_BOOK_PANEL, [])


def shanhu_panel():
    """移除七色珊瑚：空包。"""
    _trace('panel', SHANHU_PANEL, 'open')
    return CLOSE_DIALOG, _p(SHANHU_PANEL, [])


def qitian_panel():
    """祈福祭天 = 祈天法阵，也就是「武侯图回收面板」（客户端 3306）。

    字段表：curr_state:number, max_state:number, free_count:number, itemreward_id:number。
    法阵状态从 1 还是 0 起算不确定，两种候选一起发。
    """
    return _burst(QITIAN_PANEL, [
        [('number', 1), ('number', 5), ('number', 0), ('number', 0)],
        [('number', 0), ('number', 5), ('number', 0), ('number', 0)],
    ])


def _egg_open(kind, note, types):
    """summon_egg 面板：super_summon_types 是「要展示的守护类型号」数组。

    客户端按这些类型号取本地守护表里的名字、头像和初值方向，10 条一页自行分页，
    所以服务端一次把整份清单发下去即可（顺序就是面板里的显示顺序）。
    kind 3 -> 神兽蛋兑换（祭品神兽壹贰叁，2000000）；
    kind 2 -> 高级守护元神兑换（祭品高守，300000）。
    """
    _trace('panel', EGG_PANEL, '%s kind=%d types=%d' % (note, kind, len(types)))
    return CLOSE_DIALOG, _p(EGG_PANEL, [(('array', 'number'), list(types)),
                                        ('number', kind)])


def egg_panel():
    """兑换超级守护蛋 -> 神兽蛋兑换（祭品神兽壹贰叁）。"""
    from native946_court_lists import EGG_TYPES

    return _egg_open(EGG_KIND_SUPER, 'egg', EGG_TYPES)


def shzl_panel():
    """兑换高级守护元神 -> 高守兑换（祭品高守）。"""
    from native946_court_lists import HIGH_TYPES

    return _egg_open(EGG_KIND_ADVANCED, 'shzl', HIGH_TYPES)


def shengzhu_panel():
    """圣珠还原：dlg_shengzhu_change 由「高级物品兑换列表」（1679）拉起来。

    字段表：sellerid:number + items:array<advitemexc_item>，
    advitemexc_item = id / type / cate / ptype / pcount 五段 number（pcount 是所需圣珠数）。
    兑换清单本来由服务端下发，本机还没有圣珠兑换表，先发一条占位条目把面板打开。
    """
    item = dict(id=0, type=0, cate=0, ptype=0, pcount=0)
    packets = [CLOSE_DIALOG]
    for mid in (SHENGZHU_PANEL,) + SHENGZHU_ALT:
        _trace('probe', mid, 'shengzhu')
        packets.append(_p(mid, [('number', 0), (('array', 'advitemexc_item'), [item])]))
    return tuple(packets)


PANELS = {
    MERGE_PANEL: merge_panel,
    HUAHUN_PANEL: huahun_panel,
    JING_CONFIRM_PANEL: jing_confirm_panel,
    UPGRADE_PANEL: upgrade_panel,
    RESET_PANEL: reset_panel,
    CHANGE_PANEL: change_panel,
    TRANS_PANEL: trans_panel,
    JING_BOOK_PANEL: jing_book_panel,
    SHANHU_PANEL: shanhu_panel,
    QITIAN_PANEL: qitian_panel,
    EGG_PANEL: egg_panel,
    SHZL_PANEL: shzl_panel,
}

# 菜单项传下来的 key -> 开面板函数。
# huahun / jing 共用 4252，必须按函数区分，不能只按协议号查表。
ALIASES = {
    'merge': merge_panel,
    'huahun': huahun_panel,
    'jing': jing_panel,
    'jing_confirm': jing_confirm_panel,
    'upgrade': upgrade_panel,
    'reset': reset_panel,
    'change': change_panel,
    'trans': trans_panel,
    'book': jing_book_panel,
    'shanhu': shanhu_panel,
    'qitian': qitian_panel,
    'egg': egg_panel,
    'shzl': shzl_panel,
    'shengzhu': shengzhu_panel,
}


def open_panel(key):
    """按菜单传下来的 key 或协议号开面板。"""
    if isinstance(key, str):
        opener = ALIASES.get(key)
        if opener is None:
            raise ValueError('这个面板还没有接通：%s' % (key,))
        return opener()
    opener = PANELS.get(int(key))
    if opener is None:
        raise ValueError('这个面板还没有接通：%s' % (key,))
    _trace('panel', int(key), 'open')
    return opener()


# ---------------------------------------------------------------- 收包

def _values(reader):
    """动作包字段：能按整数读就读，读不动就把剩下的当一段字符串。"""
    values = []
    while reader.offset < len(reader.data):
        start = reader.offset
        try:
            values.append(reader.integer())
            continue
        except ValueError:
            reader.offset = start
        try:
            values.append(reader.string().decode('gb18030', 'replace'))
            continue
        except ValueError:
            reader.offset = len(reader.data)
    return values


def _array_numbers(reader):
    """读 array<number>：1 字节条数 + 每条 number（2798 首字段）。"""
    if reader.offset >= len(reader.data):
        return []
    count = reader.take(1)[0]
    return [reader.integer() for _ in range(count)]


def _rest_numbers(reader):
    values = []
    while reader.offset < len(reader.data):
        try:
            values.append(reader.integer())
        except ValueError:
            break
    return values


def _egg_payload(reader):
    """2798 载荷：祭品 id 列表 + kind。

    客户端把 Lua 表当数组参数发上来，线上实际形状不一定只有一种：
      * 1 字节条数 + 若干个 number（本机测试的形状）
      * 引擎把表序列化成字符串（"{100030,100029,100028}"）再跟 kind
      * 不带条数的纯 number 流
    以前只按第一种读，客户端发的是序列化字符串时就解出空列表，兑换一律
    「请先在面板里放满祭品守护」。这里三种都认，取最后一组像守护 id 的数字。
    """
    import re as _re

    from native946_login import MessageReader

    data = bytes(reader.data[reader.offset:])
    if not data:
        return [], 0
    start = reader.offset
    try:
        count = data[0]
        if 1 <= count <= 5:
            ids = _array_numbers(reader)
            rest = _rest_numbers(reader)
            if len(ids) == count and rest:
                return ids, rest[0]
    except ValueError:
        pass
    reader.offset = start
    # 4 字节小端整数数组（引擎另一种打包形状）：1 字节条数 + 4 字节 id + 4/1 字节 kind
    count = data[0]
    if 1 <= count <= 5 and len(data) >= 1 + 4 * count + 1:
        try:
            ints = [int.from_bytes(data[1 + 4 * i:5 + 4 * i], 'little') for i in range(count)]
            tail = data[1 + 4 * count:]
            kind = int.from_bytes(tail[:4], 'little') if len(tail) >= 4 else tail[0]
            if kind in (2, 3) and all(1000 <= value <= 10 ** 9 for value in ints):
                return ints, kind
        except (IndexError, ValueError):
            pass
    values = _values(MessageReader(data))
    numbers = [int(value) for value in values if isinstance(value, int)]
    for value in values:
        if isinstance(value, str):
            numbers.extend(int(part) for part in _re.findall(r'\d+', value))
    if len(numbers) >= 2:
        ids, kind = numbers[:-1], numbers[-1]
        if kind in (2, 3) and all(value > 0 for value in ids):
            return ids, kind
        if numbers[0] in (2, 3) and all(value > 0 for value in numbers[1:]):
            return numbers[1:], numbers[0]
    return [], 0


def trace_unhandled(mid, reader):
    """本机没有实现的请求：记下协议号和载荷，原生面板点按钮时用它定位真实协议。"""
    payload = reader.data[reader.offset:reader.offset + 32]
    _trace('unhandled', mid, 'len=%d hex=%s' % (len(reader.data) - reader.offset, payload.hex()))


def _merge_targets(game, values):
    """三合一动作只带主位 id（客户端面板自己记着选了哪三只），
    辅位从玩家守护里按同品阶补齐；客户端要是把三只都传上来就直接用。"""
    from native946_court_npcs import _pets, guardian_grade

    main_id = values[0] if values else 0
    if not main_id:
        raise ValueError('请先在面板里选出主位守护。')
    if len(values) >= 3 and len(set(values[:3])) == 3:
        return values[0], values[1], values[2]
    pets = _pets(game)
    main = next((pet for pet in pets if pet['id'] == main_id), None)
    if main is None:
        raise ValueError('主位守护不存在，请重新打开面板。')
    grade = guardian_grade(main['type'])
    buckets = {}
    for pet in pets:
        if pet['id'] == main_id:
            continue
        buckets.setdefault(guardian_grade(pet['type']), []).append(pet['id'])
    for name in [grade] + [key for key in buckets if key != grade]:
        ids = buckets.get(name) or []
        if len(ids) >= 2:
            return main_id, ids[0], ids[1]
    raise ValueError('需要两只同品阶的辅助守护才能合成。')


def _notice(text):
    """面板里点了本机还没实现的按钮：给句提示，别静默。"""
    from native946_codec import screen_notice

    _trace('todo', 0, text)
    return screen_notice(text),


# 「属性进阶」五行读的 JSON 键：bin_script 0x010D23C2 的常量区就是
# Grow / BaseHp / BaseMp / BaseAtt / BaseDod 五个键配「守护成长 / 气血初值 /
# 法力初值 / 攻击初值 / 速度初值」五个标题；每行再读 <键>Min、<键>Max 画进度条，
# 副守护那份再读 <键>Add 画「+增量」。
# 官方截图里这五行是 1.5 / 1805 / 3959 / 515 / 150，也就是成长按 0.001 折算成
# 小数、初值直接用守护的 Ini*Adj 原值，所以这里同样口径给，不再乘种族基准。
_ATTR_ROWS = (
    ('BaseHp', 'initial_hp_adj'),
    ('BaseMp', 'initial_mp_adj'),
    ('BaseAtt', 'initial_attack_adj'),
    ('BaseDod', 'initial_speed_adj'),
)
# 行模板的 progress_max：一整条 392 像素，宽度 = 392 * cur / Max。
BAR_UNIT = 392.0


def _attr_block(pet, *, adds=None, base=None, base_growth=None, advances=None):
    """属性进阶五行：cur = 守护 0 级初值，Max = 该类型上限，Add = 进阶后的落点。

    客户端 `update`（bin_script 0x10d23c2 proto 8）逐项读
    `info1[键]` / `info1[键..'Min']` / `info1[键..'Max']`；副守护的增量读
    **前缀** 形式 `info2['Add'..键..'Max']` 与 `info2['Add'..键..'Min']`。

    **进度条公式**（这轮才找准）：行模板 `rare_summon_item1` 的行更新是
    `cur_img:set_size(cur / max * progress_max, 8)`，`progress_max` 在 `init`
    里写死 392。同一份字节码里勋章百分比条写的是
    `set_percent(math.floor(progress / progress_max * 100))`，两处形状一致，
    说明 `Max` 是**上限值**（和 cur 同单位），不是刻度 —— 之前那张 opcode 表
    把 DIV/MUL、MUL/SUB 读串了，反解出来的「刻度」反而让四项全部超过 392。
    现在的证据：旧包里 GrowMax=448.9 时「守护成长」那条画出来是**空槽**
    （1.55 / 448.9 ≈ 0），四项却是满格（1512 / 0.3669 ≫ 1），跟截图完全对得上。

    上限取「该守护 0 级极品值 × 成长拉满（2.0/1.2）」：`initial_values` 给的是
    0 级（成长 1.2）折算值，而条要比的是这守护把成长堆到顶时能到的位置，
    这样 1512 / 3167 / 515 / 150 四条落在 60% 上下，而不是一起顶满。
    老档/GM 发出高于种族上限的系数（`initial_*_adj` > `*_max`）时用 cur 兜底，
    条画满也不会顶出面板。成长一项直接以 2.0 为满格。

    `adds` 只有非 0 的行才写 `Add*`：`Add*Min` 是数值后的「+N」，
    `Add*Max` 是进阶后的落点（`cur + N`，客户端按同一条刻度画黄色增量段）。
    没增量的行整对键都不发。
    """
    from native946_rare_guardians import (GROWTH_BASE, GROWTH_MAX, GROWTH_STEP,
                                          display_growth, initial_values)

    values, maximums = initial_values(pet)
    anchored = base or values

    def ceiling(cur, name):
        # 0 级极品值 → 成长 2.0 时的上限；cur 已越界（老档）就别让条顶出去。
        cap = float(maximums.get(name) or 0) * (float(GROWTH_MAX) / float(GROWTH_BASE))
        return max(cap, float(cur), 1.0)

    block = {}
    for key, name in (('BaseHp', 'hp'), ('BaseMp', 'mp'),
                      ('BaseAtt', 'attack'), ('BaseDod', 'speed')):
        cur = int(values[name])
        block[key] = cur
        block[key + 'Min'] = 0
        block[key + 'Max'] = round(ceiling(cur, name), 3)
        if adds is not None:
            step = int(adds.get(name, 0))
            if step > 0:
                block['Add' + key + 'Max'] = int(anchored.get(name, cur)) + step
                block['Add' + key + 'Min'] = step
    grow = display_growth(pet, advances)
    block['Grow'] = grow
    block['GrowMin'] = 0
    block['GrowMax'] = round(max(GROWTH_MAX / 1000.0, float(grow)), 3)
    if adds is not None:
        anchor = base_growth if base_growth is not None else grow
        block['AddGrowMax'] = round(float(anchor) + GROWTH_STEP / 1000, 3)
        block['AddGrowMin'] = GROWTH_STEP / 1000
    return block


def _empty_info():
    """没有选守护时给客户端一份 **空表**。

    客户端 `update`（0x10d23c2 proto 8）先 `if next(self._summon_info1)` 才逐行
    读 `info1[键]`，只有读到值才 `table.insert` 这一行；给全 0 的完整档案反而
    会画出「守护成长 0 / 气血初值 0 …」五条空进度条（官方截图里没放守护时这
    一块整块不显示）。所以这里返回空表：`next({})` 为 nil，五行与「剩余进阶」
    文案都不会画。

    技能列表也跟着空；`StuntList` 缺键时客户端有 `or {}` 兜底，不会崩。
    """
    return {}


def _lua_text(value):
    """按原生 serialize() 的口径输出字符串：非 ASCII 写成 GBK 字节的 \\ddd。

    客户端拿 `unserialize` 解这串，它只认 Lua 表字面量。双引号与反斜杠按 Lua
    规则转义，可打印 ASCII 原样输出，其余字节一律三位定长转义，避免和紧随其
    后的数字粘成一个转义码（`native946_lua_values` 的读取口径与此一致）。
    """
    raw = str(value).encode('gb18030', 'replace')
    out = ['"']
    for byte in raw:
        if byte == 0x22:
            out.append('\\"')
        elif byte == 0x5C:
            out.append('\\\\')
        elif byte == 0x0A:
            out.append('\\n')
        elif byte == 0x0D:
            out.append('\\r')
        elif byte == 0x09:
            out.append('\\t')
        elif 0x20 <= byte < 0x7F:
            out.append(chr(byte))
        else:
            out.append('\\%03d' % byte)
    out.append('"')
    return ''.join(out)


def _lua_value(value):
    """把 Python 值写成 Lua 表字面量（`unserialize` 的输入格式）。"""
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            if isinstance(key, int):
                items.append('[%d]=%s' % (key, _lua_value(item)))
            elif isinstance(key, str) and _LUA_KEY.fullmatch(key):
                items.append('%s=%s' % (key, _lua_value(item)))
            else:
                items.append('[%s]=%s' % (_lua_text(key), _lua_value(item)))
        return '{' + ','.join(items) + '}'
    if isinstance(value, (list, tuple)):
        return '{' + ','.join(_lua_value(item) for item in value) + '}'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        # 整值写成整数，浮点保留小数（面板要用它算进度条并显示 1.5+0.05）。
        return str(int(value)) if value.is_integer() else repr(value)
    if value is None:
        return 'nil'
    return _lua_text(value)


def _empty_json():
    """`_empty_info()` 的 serialize 文本，给所有「还没选守护」的面板开窗包用。

    必须输出 Lua 表字面量 `{Type=0,...}`，不能是 JSON：客户端的
    `unserialize` 读到 `"Type":` 里的冒号就解析失败并返回 nil，
    `show_info` 随即 `next(nil)` 抛 `bad argument #1 to 'next'`，
    属性进阶与技能进阶整块都不画。
    """
    return _lua_value(_empty_info())


BAR_ROWS = ('Grow', 'BaseHp', 'BaseMp', 'BaseAtt', 'BaseDod')


def _bar_widths(block):
    """按客户端行更新函数反算每条进度条的像素宽度，只用于日志核对。

    客户端 `rare_summon_item1` 的行更新（bin_script 0x10d23c2 root.1.1）是
    `cur_img:set_size(cur / max * progress_max, 8)`，`progress_max` 写死 392。
    宽度落在 0~392 才是正常填充；>392 会顶出面板。
    """
    widths = []
    for key in BAR_ROWS:
        cur = block.get(key)
        top = block.get(key + 'Max')
        if cur is None or top is None:
            widths.append('%s=--' % key)
        else:
            widths.append('%s=%.1f' % (key, BAR_UNIT * float(cur) / float(top)))
    return ' '.join(widths)


def _info_json(game, sid, *, talent=False, main=None, bars=None):
    """把守护的协议档案（706 summon）序列化成客户端 `unserialize` 认的 Lua 表。

    客户端 `@45gl0988:454` 是
    `PANEL_MGR:show_update('dlg_rare_summon', nil, id1, id2, unserialize(info1), unserialize(info2))`，
    所以这里必须是 Lua 表字面量而不是 JSON。

    `StuntList` 两边都是 **技能编号数组**：面板 `show_info`（0x10d23c2 proto 8）
    把主守护那张 clone 出来用 `-1` 补到 6 格交给 `skill_list`，副守护那张交给
    `dlg_skill_select`（0x10d86cb）；两边的行更新函数都是
    `update_item(item, index, value)` → `0 < value` → `DLGLIB.bind_skill(img, value)`，
    点选时 `INFO.INFO_SKILL[item.id].name` 取技能名。元素必须是数字：
    给 `{id=..}` 时 `bind_skill` 只落到默认图标（`skill/40x40/0315.tcp`），
    技能名是空的——截图里「有图标没名字」就是这个原因。
    """
    # 空位也必须给完整档案：客户端解码后直接 next() 遍历，nil 会当场抛错。
    data = _empty_info()
    if not sid:
        return _lua_value(data)
    try:
        pet = game.summons.get(int(sid))
    except (ValueError, KeyError):
        return _lua_value(data)
    data.update(dict(game.summons.info_record(pet)))
    from native946_rare_guardians import ADVANCE_MAX

    # 进阶次数先读出来：成长那一行要按「1.5 + 0.05×次数」折算，不再看
    # `summons.growth_base`（老档被叠歪之后面板会显示 1.58 / 1.72 这种怪值）。
    # 这里只能用 **读** 事务：面板请求在 gameplay 里已经开了一层只读事务，
    # 再要一个写事务会抛 `Invalid cross-database or read-to-write nested
    # transaction`，整包 4349 发不出去，客户端只弹「操作未能执行，请重新选择」。
    # 建表与成长基准迁移放在进阶/重置/炼技自己的写事务里做（那里会调 schema）。
    row = dict(advances=0, absorbed=[])
    try:
        from native946_rare_guardians import state

        with game.progression.transaction(write=False) as db:
            row = state(db, int(sid))
    except (ValueError, KeyError, TypeError):
        pass
    advances = int(row.get('advances') or 0)
    absorbed = [int(value) for value in row.get('absorbed') or []]
    # 「属性进阶」给 0 级初值；副守护这份再带一份 Add，让面板在对应行显示 +N。
    # 增量段的落点要按 **主守护** 的当前值算：客户端拿 info2 的 Add*Max 去乘
    # info1 的 Max，用主守护自己的值才落在同一条进度条上。
    adds = None
    base = base_growth = None
    if talent:
        from native946_rare_guardians import display_growth, initial_values, preview_adds

        try:
            main_pet = game.summons.get(int(main)) if main else None
        except (ValueError, KeyError):
            main_pet = None
        if main_pet is not None:
            adds = preview_adds(main_pet, pet)
            base, _maximums = initial_values(main_pet)
            try:
                with game.progression.transaction(write=False) as db:
                    base_growth = display_growth(main_pet, state(db, int(main))['advances'])
            except (ValueError, KeyError, TypeError):
                base_growth = display_growth(main_pet)
    block = _attr_block(pet, adds=adds, base=base, base_growth=base_growth,
                        advances=advances)
    data.update(block)
    if bars is not None:
        bars['block'] = block
    data['Advances'] = advances
    data['AdvanceLeft'] = max(0, ADVANCE_MAX - advances)
    # 面板「(剩余进阶%d次)」读的是 LeftCount（bin_script 0x10d23c2 line 107）。
    data['LeftCount'] = data['AdvanceLeft']
    try:
        from native946_skillbooks import SkillBooks
        from native946_rare_guardians import skill_name, talent_pool

        books = SkillBooks(game.summons)
        if talent:
            # 技能选择面板拿数组元素当编号：bind_skill 画图标、
            # INFO_SKILL[id].name 显示名字，所以这里必须是数字数组。
            data['StuntList'] = [int(skill) for skill in talent_pool(pet['type'])]
            data['RareStuntList'] = []
        else:
            stunts, _empty = books.list_state(int(sid))
            # 「技能进阶」一行是主守护的六个技能格。原端把 **全部自带技能** 都画上，
            # 不看玩家有没有去守护页领悟——逆·金角银角自带 4 个（4797 倒反天罡、
            # 4798 七星宝剑、4799 紫金葫芦、4634 境·借尸还魂），只画已领悟的会少一个。
            # 所以顺序是：种族表自带技能 → 面板里另外学会的 → 进阶吸附来的。
            skills = [int(skill) for skill in talent_pool(pet['type'])]
            for entry in stunts:
                skill = int(entry['stunt_id'])
                if int(entry.get('position') or 0) in (1, 2, 3, 4, 5) and skill not in skills:
                    skills.append(skill)
            for skill in absorbed:
                if int(skill) not in skills:
                    skills.append(int(skill))
            data['StuntList'] = skills[:6]
            data['RareStuntList'] = [dict(stunt_id=int(skill), name=skill_name(skill))
                                     for skill in absorbed]
    except (ValueError, KeyError, TypeError):
        pass
    # 空列表也照常输出 `{}`：serialize 的空表是合法值，客户端 next({}) 不报错；
    # 省略键反而会让 `_summon_info2.StuntList` 变 nil，点技能按钮时崩。
    return _lua_value(data)


def _upgrade_info_packet(game, main_id, sup_id, *, sup_json=None, panel=None):
    """进阶面板点守护 / 进阶结算后回一包 4349，把主副守护资料带回去。

    结算时副守护已经永久消失，但面板还要继续显示它的天赋技能供下一次
    选择，所以允许调用方传入结算前缓存好的 `sup_json`。
    """
    main_bars = {}
    main_json = _info_json(game, main_id, bars=main_bars)
    if sup_json is None:
        sup_json = _info_json(game, sup_id, talent=True, main=main_id)
    # 面板显示「满格/溢出」时，先看这行：五个宽度都该在 0~392 之间。
    # 数据对、客户端还画错，就说明问题在渲染而不是协议。
    panel = UPGRADE_PANEL if panel is None else panel
    _trace('panel', panel, 'select main=%s sup=%s bytes=%d/%d bars %s'
           % (main_id, sup_id, len(main_json.encode('gb18030')),
              len(sup_json.encode('gb18030')),
              _bar_widths(main_bars.get('block') or {})))
    # 未选（0/空）统一发 -1：客户端只认 -1 是「空位」。
    main_value = int(main_id) if main_id else -1
    sup_value = int(sup_id) if sup_id else -1
    return _p(panel, [('number', main_value), ('number', sup_value),
                      ('string', main_json),
                      ('string', sup_json)])


def jing_result_packet(summon_id, old_skill, new_skill, op=-1):
    """4256：重悟后的「当前技能 / 新技能」对比窗口。

    客户端处理函数（bin_script 0x015527DB 第 64 段）第一个判断是
    `if op == -1 then` 才继续往下走，否则直接返回、什么都不弹。
    所以第四段必须是 -1；早先按 1 发，窗口就一直不出现。
    随后它取 `dlg_summon_learn_jing_skill` 面板当前选中的守护编号比对，
    一致才 `PANEL_MGR:show('dlg_summon_jing_skill_result', 守护, 旧技能, 新技能)`。
    """
    return _p(JING_CONFIRM_PANEL, [('number', int(summon_id)),
                                   ('number', int(old_skill)),
                                   ('number', int(new_skill)),
                                   ('number', int(op))])


def _reset_info_packet(game, main_id):
    _trace('panel', RESET_PANEL, 'select main=%s' % (main_id,))
    return _p(RESET_PANEL, [('number', int(main_id or 0)),
                            ('string', _info_json(game, main_id))])


def receive(game, mid, reader):
    """把被拒绝的操作也写进面板日志。

    以前只记 action/ask，点下去没反应时看不出是没发出来还是服务端拒了；
    现在拒绝原因（缺材料、未化境、没有境技能等）也会落一行 reject。
    """
    try:
        return _dispatch(game, mid, reader)
    except ValueError as exc:
        _trace('reject', mid, str(exc))
        raise


def _dispatch(game, mid, reader):
    from native946_court_npcs import (exchange_egg, huahun, jing_open, jing_reroll_choose,
                                      jing_reroll_start, liangji_confirm, merge_confirm)

    # 2798 首字段是 array<number>，必须先按数组读，交给 _values 会把条数当 id。
    if mid == EGG_CONFIRM:
        ids, kind = _egg_payload(reader)
        _trace('action', mid, 'hex=%s ids=%s kind=%s'
               % (bytes(reader.data)[:48].hex(), ids, kind))
        if not ids:
            raise ValueError('请先在面板里放满祭品守护。')
        return exchange_egg(game, ids, kind)

    # 1031 是原生二次确认框的回包：answer(byte) + session(number)，必须先按
    # 「一字节选项」读，交给 `_values` 会把 answer 当成整数读坏。
    if mid == RARE_CONFIRM:
        from native946_rare_guardians import confirm_upgrade

        _trace('action', mid, 'confirm')
        return confirm_upgrade(game, reader)

    values = _values(reader)
    _trace('action', mid, 'values=%s' % (values[:6],))

    if mid == MERGE_RESULT:
        main_id, first_id, second_id = _merge_targets(game, values)
        game.court_session = dict(main=main_id, a=first_id, b=second_id)
        return merge_confirm(game, native=True)
    if mid == CHANGE_RESULT:
        # 4546 s_raresummon_upgrade_change：珍稀守护炼技（只换吸附技能）。
        # 第三段同样是面板里选中的天赋技能编号（-1/缺省 = 取副守护第一个）。
        from native946_rare_guardians import refine

        if len(values) < 2:
            raise ValueError('请先在面板里选好主守护与副守护。')
        skill = int(values[2]) if len(values) > 2 else 0
        return refine(game, values[0], values[1], skill if skill > 0 else None)
    if mid == TRANS_RESULT:
        if len(values) < 2:
            raise ValueError('请先在面板里选好主位与副位守护。')
        game.court_session = dict(main=values[0], second=values[1])
        return liangji_confirm(game, native=True)
    if mid == JING_ACTIVE:
        if not values:
            raise ValueError('请先在面板里选出要开启境技能的守护。')
        # 4253 s_summon_active_jing_stunt：开启境技能面板的「开启」按钮。
        return jing_open(game, values[0], native=True)
    if mid == UPGRADE_RESULT:
        # 4353 s_raresummon_upgrade：(main_id, sup_id, 吸附技能)。
        # 第三段是面板里选中的天赋技能编号（-1/缺省 = 不吸附），不是开关布尔值。
        # 客户端点「进阶合成」只发这一包、自己不弹确认框，所以这里先回 1020
        # 二次确认（原端那句「进阶成功后副守护永久消失？」），玩家点确认后
        # 客户端回 1031，才在 `confirm_upgrade` 里真正结算。
        from native946_rare_guardians import request_upgrade

        if len(values) < 2:
            raise ValueError('请先在面板里选好主守护与副守护。')
        absorb = int(values[2]) if len(values) > 2 else 0
        if absorb < 0:
            absorb = 0
        return request_upgrade(game, values[0], values[1], absorb)
    if mid == HUAHUN_PANEL:
        # 4252 c_summon_jing_stunt_main_panel：(tag, summonid)。玩家在面板里
        # 重新拉一次「化魂 / 开启境技能 / 重悟」窗口时走这里；不接就会落到
        # 末尾的「这个原生面板请求暂未接通」。客户端用 -123 表示还没选守护，
        # 这边统一按 0 回，面板自己让玩家去列表里挑。
        tag = int(values[0]) if values else MODE_REROLL
        sid = int(values[1]) if len(values) > 1 else 0
        if sid < 0:
            sid = 0
        opener = {MODE_REROLL: jing_confirm_panel,
                  MODE_HUAHUN: huahun_panel,
                  MODE_JING: jing_panel}.get(tag)
        if opener is None:
            return ()
        # 三个开窗函数都返回 (关对话框, 面板包) 两段，直接透传。
        return opener(sid)
    if mid == JING_CAST:
        # 4254 s_summon_cast_jing_stunt：(summonid, op)。op=0 只是选中/预览，
        # op=1 是点「重悟」：扣费并回 4256 对比窗口，不直接替换技能。
        if not values:
            raise ValueError('请先在面板里选出要重悟的守护。')
        op = values[1] if len(values) > 1 else 1
        if int(op) == 0:
            _trace('ask', mid, 'preview summon=%s' % (values[0],))
            return ()
        return jing_reroll_start(game, values[0], native=True)
    if mid == SELECT_UPGRADE:
        # 4351 s_open_raresummon_upgrade_panel：面板里点了主/副守护，回一包资料。
        main_id = values[0] if values else 0
        sup_id = values[1] if len(values) > 1 else 0
        return (_upgrade_info_packet(game, main_id, sup_id),)
    if mid == SELECT_CHANGE:
        # 4545 s_open_raresummon_upgrade_change_panel：炼技面板里点了主/副守护。
        # 客户端自己不发 4544、只把选中的两个编号报上来，回包才刷新面板；
        # 以前这个包没人接（日志里一串 unhandled mid=4545），所以点守护没反应。
        main_id = values[0] if values else 0
        sup_id = values[1] if len(values) > 1 else 0
        return (_upgrade_info_packet(game, main_id, sup_id, panel=CHANGE_PANEL),)
    if mid == SELECT_RESET:
        main_id = values[0] if values else 0
        return (_reset_info_packet(game, main_id),)
    if mid == JING_CONFIRM_PANEL:
        # 4256 是服务端回给客户端的结果面板号；客户端回传时只留痕，不能重复扣费。
        _trace('ask', mid, 'values=%s' % (values[:6],))
        return ()
    if mid == JING_CONFIRM:
        # 4257 s_summon_cast_jing_stunt_confirm：(summonid, op)。
        # op=0 保留原技能，op=1 使用新技能；只有这一步才真正落库。
        if len(values) < 2:
            _trace('ask', mid, 'values=%s' % (values[:6],))
            return ()
        _trace('action', mid, 'choose summon=%s op=%s' % (values[0], values[1]))
        return jing_reroll_choose(game, values[0], values[1], native=True)
    if mid == RESET_RESULT:
        # 4354 s_raresummon_upgrade_reset：成长与初值回到进阶前，次数清零。
        from native946_rare_guardians import reset

        if not values:
            raise ValueError('请先在面板里选出要重置的珍稀守护。')
        return reset(game, values[0])
    if mid == HUAHUN:
        if not values:
            raise ValueError('请先在面板里选出要化魂的超级守护。')
        return huahun(game, values[0], native=True)
    if mid == EGG_CHOOSE:
        # 2797 是「放入」上行；客户端要等服务端回 2796（三位 number）才把守护画进格子。
        # 以前只记日志 return ()，表现就是点「放入神兽/放入高守」完全没反应。
        from native946_court_npcs import choose_egg_summon

        return choose_egg_summon(game, values)
    if mid in (SHANHU_REMOVE, SHZL_EGG, SHZL_YUANSHEN, MERGE_BOOK):
        return _notice('这个原生面板的确认动作本机还没接通，先用对话框菜单办理。')
    if mid in SHENGZHU_BUY:
        return _notice('圣珠兑换的结算还没接通（缺少圣珠兑换表），先用对话框菜单里的说明。')
    raise ValueError('这个原生面板请求暂未接通。')
