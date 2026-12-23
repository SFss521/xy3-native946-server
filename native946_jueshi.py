"""绝世神器（第二武器，装备槽 23）：穿戴、属性、合成与进阶。

数据来源与查证（详见 analysis/jueshi-craft-20261218/查证记录.md）：
- 槽位：946 原生 equip_slots 已证（184 个第二武器类型全部映射 slot 23）。
- 物品条目：946 configs.wdf 0x0084D85F 物品表，184 个【装备种类】绝世神器类型。
- 基础属性与进阶系数：946 configs.wdf 0x0145B9CB「能力预览」表逐条原文
  （属性 = base + advance*step），174 个类型；与 CBG 挂售样本逐条吻合。
- 剩余 10 个类型（25246-25255）在该表中缺项，infos.wdf 0x013FD887 的另一套数值
  与 946 现行表冲突，按缺证不发放（见 UNAVAILABLE）。
- 等级需求：17173 合成详解（2014-11-05）已证一级神器飞升 140；CBG 实测 2/3 级飞升 160。
- 耐久：CBG 全量样本 2000/2000。
- 外观：官服「显示神器」勾选为客户端行为，本机不干预。
- 合成（用户 2026-12-21 截图定稿）：
  一级 铸灵神石×120 + 四象灵魄×10 + 现金 100000；
  二级 一级 5 星绝世神器×1 + 四象灵魄×30 + 现金 200000；
  三级 二级 5 星绝世神器×1 + 四象灵魄×40 + 现金 400000。
  第一格材料是前一级 5 星神器本体（946 客户端 0x00894F88 合成页第一格走装备选择器，
  请求 2536 第二位带所选物品 id），产物一律进背包不自动装备。
- 进阶（同一神器等级内每阶同价，上限 5/10/15）：
  一级 50 石 + 四象灵魄×5 + 50000；二级 120 石 + 四象灵魄×10 + 100000；三级 300 石 + 四象灵魄×15 + 200000。
  旧版「进阶+5 一级神器 → 二级」的转换分支已随经典版配方移除。
- 进阶上限：946 客户端进阶页说明 1/2/3 级神器为 5/10/15 阶（保留该说明）。
- 悬浮星级：官服 CBG 原始 equip_desc 在「等级需求」下一行是 `#e972` 重复（数量=进阶等级），
  946 客户端 URichText 把 `#e%d` 解析成 UISprite 贴图（bin_script 0x110EE1D），
  即金色六角星图标，不是字体字符（见 native946_equipment.jueshi_description）。
- 鉴定：条数 2–4 条（946 0x0089C580/0x00899F07、950、2014-09-24 公告、成就表、CBG 样本五重一致），
  每日免费 5 次（946 configs.wdf 0x020667C7；infos.wdf 0x01F50545 写 2 次，分歧已记录）；
  属性名称、数值区间与每一档的条数分布取经典版 CBG 1499 件挂售样本
  （analysis/jueshi-craft-20261218/build_appraise_pools.py → native946_jueshi_appraise_data.json），
  品级倍率（60%/80%/100%）与品级权重官方未公布，标注为本机规则。
- 神器技能：进阶+1 领悟初始技能、上限 5；每进阶 +1 上限 +2；+5 后 15；仙芝洗髓丹（46206）再 +5 到 20；
  二级神器在技能 5/10/15 级各可打造 1 个（1 原始 + 3 打造），二级技能共用经验等级；
  残卷（一）～（五）各 1 + 现金 100000 合成秘籍（官方服合成页截图，用户 2026-12-19 提供）；
  经验道具 46202-46205 的 +10000/+20000/+50000/+100000 取自 946 物品表原文；
  每级经验表、无消耗培养次数、打造现金官方未公布，按本机规则实现（SKILL_EXP 一组常量）。
- 怒气/神器技能效果：技能名与描述取自 946 configs.wdf 0x011785C6（2045-2054「·培元」系列），
  每级效果系数未公布，按本机规则在 native946_jueshi_effects 里按等级线性施加。
- 分解/转换/升级：返还数量、转换角色差价、玉祖精华数量官方只给材料种类，
  数量按本机规则；转换的 10 颗仙芝洗髓丹与 10/30 万现金取自 946 客户端配置。
"""
import json
import random
from datetime import date
from pathlib import Path

DATA = json.loads(Path(__file__).with_name('native946_jueshi_data.json').read_text('utf8'))
_APPRAISE_PATH = Path(__file__).with_name('native946_jueshi_appraise_data.json')
APPRAISE_DATA = (json.loads(_APPRAISE_PATH.read_text('utf8')) if _APPRAISE_PATH.exists()
                 else {'roles': {}, 'global_pool': {}, 'count_weights': {}, 'innate': {},
                       'skill_names': {}, 'manuals': {}})
# 只有属性与进阶系数都已从 946 原生表取到的类型才可发放/合成；
# 缺失的 10 个类型登记在 UNAVAILABLE，明确返回缺证而不是当作不存在。
UNAVAILABLE = DATA.get('unverified', {})
ITEMS = {kind: meta for kind, meta in DATA['items'].items() if kind in DATA['attributes']}
MATERIALS = DATA.get('materials', {})
ATTRS = DATA['attributes']
# 进阶上限（用户 2026-12-21 定稿：绝世神器最高进阶 5 星，1/2/3 级相同）。
ADVANCE_MAX = {1: 5, 2: 5, 3: 5}
DURABILITY = 2000
LEVEL_NEED = {1: 140, 2: 160, 3: 160}

# 合成（用户 2026-12-21 截图定稿：二级起第一格改为前一级 5 星神器本体，不再用铸灵神石）。
# tier 2/3 的 artifact 字段描述被消耗神器实例：tier=前一级、advance=必须达到的星级（5 星满）。
SYNTHESIS = {
    1: dict(need={46199: 120, 46767: 10}, cash=100000, artifact=None,
            source='经典版客户端合成页截图（用户 2026-12-19 定稿）'),
    2: dict(need={46767: 30}, cash=200000, artifact=dict(tier=1, advance=5, amount=1),
            source='用户 2026-12-21 截图：第一格改为一级 5 星绝世神器 + 四象灵魄 30 + 20 万现金'),
    3: dict(need={46767: 40}, cash=400000, artifact=dict(tier=2, advance=5, amount=1),
            source='用户 2026-12-21 截图：第一格改为二级 5 星绝世神器 + 四象灵魄 40 + 40 万现金'),
}
# 进阶材料（用户 2026-12-21 定稿：按「进阶到 +N」逐档计价，最高 +5；失败不扣除）。
# 来源：用户提供的进阶消耗表截图，逐档抄录：
#   1级：+1 石40/和田玉5/1万；+2 石80/珊瑚玉5/3万；+3 石120/鬼血石5/5万；
#        +4 石240/广寒之晶5/8万；+5 石400/玉祖精华5/12万。
#   2级：+1 石60/和田玉5/5万；+2 石100/珊瑚玉5/8万；+3 石160/鬼血石5/12万；
#        +4 石320/广寒之晶5/18万；+5 石600/玉祖精华5/25万。
#   3级：+1 石240/四象灵魄60/10万；+2 石300/四象灵魄80/15万；+3 石380/四象灵魄100/20万；
#        +4 石480/四象灵魄120/30万；+5 石660/四象灵魄160/40万。
# 材料 id：46199 铸灵神石、6106 和田玉、6107 珊瑚玉、6108 鬼血石、6109 广寒之晶、
# 45161 玉祖精华、46767 四象灵魄（均取自 946 客户端物品表）。
_SOURCE_ADVANCE = '用户进阶消耗表截图（2026-12-21 定稿）'
ADVANCE_TABLE = {
    (1, 1): dict(need={46199: 40, 6106: 5}, cash=10_000, source=_SOURCE_ADVANCE),
    (1, 2): dict(need={46199: 80, 6107: 5}, cash=30_000, source=_SOURCE_ADVANCE),
    (1, 3): dict(need={46199: 120, 6108: 5}, cash=50_000, source=_SOURCE_ADVANCE),
    (1, 4): dict(need={46199: 240, 6109: 5}, cash=80_000, source=_SOURCE_ADVANCE),
    (1, 5): dict(need={46199: 400, 45161: 5}, cash=120_000, source=_SOURCE_ADVANCE),
    (2, 1): dict(need={46199: 60, 6106: 5}, cash=50_000, source=_SOURCE_ADVANCE),
    (2, 2): dict(need={46199: 100, 6107: 5}, cash=80_000, source=_SOURCE_ADVANCE),
    (2, 3): dict(need={46199: 160, 6108: 5}, cash=120_000, source=_SOURCE_ADVANCE),
    (2, 4): dict(need={46199: 320, 6109: 5}, cash=180_000, source=_SOURCE_ADVANCE),
    (2, 5): dict(need={46199: 600, 45161: 5}, cash=250_000, source=_SOURCE_ADVANCE),
    (3, 1): dict(need={46199: 240, 46767: 60}, cash=100_000, source=_SOURCE_ADVANCE),
    (3, 2): dict(need={46199: 300, 46767: 80}, cash=150_000, source=_SOURCE_ADVANCE),
    (3, 3): dict(need={46199: 380, 46767: 100}, cash=200_000, source=_SOURCE_ADVANCE),
    (3, 4): dict(need={46199: 480, 46767: 120}, cash=300_000, source=_SOURCE_ADVANCE),
    (3, 5): dict(need={46199: 660, 46767: 160}, cash=400_000, source=_SOURCE_ADVANCE),
}
# 兼容旧调用：ADVANCE[tier] 指该级 +0→+1 的配方（单测 test_upgrade_query_reply… 等按此取值）。
ADVANCE = {tier: ADVANCE_TABLE[(tier, 1)] for tier in (1, 2, 3)}


def advance_recipe(kind, target_level):
    """返回进阶到 target_level 的配方；未到档位或超上限时返回 None。"""
    return ADVANCE_TABLE.get((tier(kind), int(target_level)))
# 鉴定（用户 2026-12-18 定稿：按 946/950 原生文案，条数 2–4）。
# 946 0x0089C580 / 0x00899F07、950 0x008A672A / 0x008A40B1、2014-09-24 公告、成就表与 CBG 1499 件样本
# 五重一致；异版截图写的「2~5 条」不采用。品级仍是精良/珍品/无双。
# 每日免费次数取 946 configs.wdf 0x020667C7「每天登录即赠送玩家 5 次免费鉴定」；
# 同一客户端 infos.wdf 0x01F50545 同一句写 2 次（950 同样分裂），此项按 5 实现并保留分歧记录。
APPRAISE = dict(count=(2, 4), free_per_day=5,
                materials={46200: ('精良', '珍品'), 46201: ('精良', '珍品', '无双')},
                source='946 原生文案 0x0089C580/0x00899F07（2-4 条）+ configs.wdf 0x020667C7（免费 5 次）',
                free_count_conflict='infos.wdf 0x01F50545 写 2 次；每日实际剩余次数由服务端下发（0x0089B578）')

REQUESTS = {2532, 2533, 2534, 2535, 2536, 2537, 2538, 2539, 2540, 2541, 2542, 2543,
            2546, 2547, 2691, 2692, 2693, 2694, 2728, 2729, 3820, 3824, 4828, 4829}
# 2542 必须按写请求处理：native946_gameplay 的 _receive_local 默认把请求包在只读事务里，
# 之前漏登记导致 advance() 再开写事务时报
# RuntimeError('Invalid cross-database or read-to-write nested transaction')，
# 客户端只看到「操作未能执行，请重新选择。」（2026-12-18 实机 22:52/22:56 两次进阶）。
WRITES = {2532, 2533, 2536, 2538, 2539, 2540, 2541, 2542, 2546, 2547,
          2691, 2692, 2693, 2694, 2728, 2729, 3820, 3824, 4828, 4829}

# 神器技能规则（946 原生 + 2014 官方公告已证；数值类缺口见 gaps，不编造）：
# - 进阶 +1 领悟初始技能：946 0x0089C580「神器进阶+1后可开启神器技能」；2014-09-24 公告「进阶至1级时即可自动领悟」。
# - 上限 5、每进阶 +1 加 2、+5 后 15、仙芝洗髓丹 +5 到 20：官方《绝世神器介绍》第 4 页
#   http://x3.163.com/2014/9/18/16443_463971-4.html；946 0x0089C580、0x0089FCFA。
# - 技能位：进阶 +1 开启第 1 位并领悟初始技能，此后每进阶 +1 再开 1 位，最多 3 位。
#   946 0x0089C580「神器进阶+1后可开启神器技能」；606 客户端悬浮「<神器名>进阶+1后可领取新技能」
#   （用户 2026-12-19 官服截图：同一件 3 级神器已列 3 个技能、末行标「可领取」）；
#   2529 c_weapon2_skill_list 是定长 3 元数组，客户端 0x008A0692 只建 skill1..skill3，
#   打造页（2690）与技能选择页（2689）也是 3 个技能 + 1 个空位，故上限 3。
# - 打造：946 0x0089D209「最多打造4个一级技能」、0x0089E1F8「最多打造3个二级技能，共用经验等级，
#   可选择一个激活生效，打造的技能可选择遗忘」。两段原文都没有限定神器等级，也没有「技能到
#   5/10/15 级各解锁一个打造位」的说法（旧版按该说法把打造锁在二级神器上，导致一级/三级神器
#   的技能位永远锁死）；现在按原文：任意神器都可用秘籍打造，只受技能位数量限制。
# - 残卷（一）～（五）合成为完整秘籍：946 0x008A2C0E；物品表 46454-46463 秘籍、46464-46513 残卷。
SKILL = dict(
    unlock_advance=1, base_cap=5, cap_per_advance=2, advance_cap=5,
    cap_after_advance=15, dan_item=46206, dan_bonus=5, hard_cap=20,
    slots_max=4, slot_advance_step=1,
    source='946 0x0089C580/0x0089D209/0x0089E1F8/0x00893B23/0x0089FCFA/0x008A2C0E + 2014 官方介绍第 4 页',
    gaps=('每级效果系数', '每级经验表', '每日免费培养次数', '打造现金',
          '一级技能 4 格（0x0089D209）在 946 客户端没有对应页面，按 3 格实现'),
)
# 秘籍 46454-46463，每组残卷从「秘籍+10」起、按（一）～（五）间隔 10 排布，
# 即残卷 = 46464+10n+i（已用物品表名字逐条校验，见 test_manual_and_scroll_names_match_item_table）。
# 48044 魔西天专属「打破顽空」在 946 物品表里没有配套残卷，登记为缺口，不参与合成。
MANUALS = {kind: [kind + 10 + 10 * part for part in range(5)] for kind in range(46454, 46464)}
MANUAL_GAPS = {48044: '946 物品表没有配套残卷（一）～（五），获得方式待核实'}
# 主技能（第一神器技能）打造的秘籍：946 客户端打造主技能面板 0x0089D209 的
# SKILL_ITEMS 列表只有 48044「神器秘籍·打破顽空」，技能号 1708 取自 946 技能表
# （打破顽空·无相，魔西天专属第一神器技能，消耗 750 怨气）。
MAIN_MANUALS = {48044: dict(skill=1708, name='打破顽空·无相')}
# 秘籍合成现金：官方服 946「神器秘籍合成」页（用户 2026-12-19 截图）说明栏写
# 「消耗现金：100000/450734」，合成按钮同页；对应 pto 0x13160E 的 need_cash 字段。
# 之前按 946 0x008A2C0E 的「集齐五张残卷即可合成」当成不收费，与本机 2727 下发 0 一致，
# 但与官方页面的收费格冲突；现按截图收 100000 两，扣费前先校验，失败不扣任何东西。
MANUAL_MERGE = dict(cash=100000,
                    source='官方服 946「神器秘籍合成」截图：消耗现金 100000（用户 2026-12-19 提供）')


def _check_available(kind):
    """缺证的 10 个类型有物品条目但无 946 原生属性，明确拒绝而不是按不存在处理。"""
    meta = UNAVAILABLE.get(str(kind))
    if meta:
        raise ValueError(f'{meta["name"]}（{meta["role"]}）的属性数值尚未核实，暂不开放。')


def role_of(kind):
    desc = ITEMS[str(kind)].get('desc', '')
    marker = '【装备角色】'
    return desc.split(marker, 1)[1].split('#')[0].strip() if marker in desc else '全部'


def tier(kind):
    levels = ATTRS.get(str(kind), {}).get('levels') or [1]
    return min(levels)


def stats(kind, advance=0):
    row = ATTRS[str(kind)]['advance']
    return {name: a['base'] + a['step'] * advance for name, a in row.items()}


def profile(kind, advance=0):
    level = LEVEL_NEED.get(tier(kind), 140)
    return dict(reference_id=int(kind), grade=tier(kind), slot=23, role=role_of(kind),
                need={}, level=level, rebirth=0, ascension=1, durability=DURABILITY,
                kind='绝世神器', advance=advance)


def advance_of(kind, properties):
    """从已存属性反推进阶等级：属性 = base + step*advance。"""
    row = ATTRS.get(str(kind), {}).get('advance') or {}
    for name, spec in row.items():
        step = spec.get('step') or 0
        if step:
            current = float(properties.get(name, spec['base']))
            return max(0, int(round((current - spec['base']) / step)))
    return 0


def _free_slot(db, cid):
    from native946_inventory import EQUIP_PAGES
    occupied = {(r['page'], r['slot']) for r in db.execute(
        'SELECT page,slot FROM inventory WHERE character_id=? AND page IN (?,?,?)',
        (cid, *EQUIP_PAGES)).fetchall()}
    return next(((page, 23) for page in EQUIP_PAGES if (page, 23) not in occupied), None)


def grant(db, cid, kind, advance=0, *, to_bag=False):
    """发放神器（默认到装备页 23 号槽；to_bag=True 时放进已开启的普通背包空格）。"""
    from native946_equipment import persist
    from native946_inventory import EQUIP_PAGES
    kind = str(kind)
    _check_available(kind)
    if kind not in ITEMS:
        raise ValueError('没有这种绝世神器。')
    if to_bag:
        from native946_mall_bags import pages
        used = {(r['page'], r['slot']) for r in db.execute(
            'SELECT page,slot FROM inventory WHERE character_id=?', (cid,)).fetchall()}
        free = next(((page, slot) for page in pages(db, cid)
                     for slot in range(1, 25) if (page, slot) not in used), None)
        if free is None:
            raise ValueError('已开启的物品栏已放满，神器无法放入背包。')
    else:
        occupied = {(r['page'], r['slot']) for r in db.execute(
            'SELECT page,slot FROM inventory WHERE character_id=? AND page IN (?,?,?)',
            (cid, *EQUIP_PAGES)).fetchall()}
        free = next(((page, 23) for page in EQUIP_PAGES if (page, 23) not in occupied), None)
        if free is None:
            raise ValueError('三个装备页的神器槽都已占用。')
    data = profile(kind, advance)
    item_id = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                         (cid, int(kind), free[0], free[1])).lastrowid
    persist(db, cid, item_id, data, stats(kind, advance))
    return item_id


def _require_unlocked(db, cid):
    from native946_training import state as training_state
    row = db.execute('SELECT level FROM characters WHERE id=?', (cid,)).fetchone()
    if row is None:
        raise ValueError('角色不存在。')
    state = training_state(db, cid)
    if int(row['level']) < 140 or int(state.get('ascension', 0)) < 1:
        raise ValueError('飞升140级之后才可开放绝世神器系统。')


def _role_matches(db, cid, kind):
    from native946_characters import ROLES
    row = db.execute('SELECT role_id,sex FROM characters WHERE id=?', (cid,)).fetchone()
    role = ROLES[str(row['role_id'])]['name']
    tags = set(role_of(kind).replace('、', ',').split(','))
    return bool(tags & {role, '男' if row['sex'] == 1 else '女', '通用', '全部', ''})


def _material_name(kind):
    from native946_progression import DATA as ITEM_DATA
    return ITEM_DATA['items'].get(str(kind), {}).get('name', '材料')


def _check_recipe(db, cid, recipe):
    """先校验再扣除，避免调用方忘记事务时出现扣一半的情况。"""
    from native946_role_systems import count
    for kind, amount in recipe['need'].items():
        have = count(db, cid, int(kind))
        if have < amount:
            raise ValueError(f'需要{amount}个{_material_name(kind)}，当前只有{have}个；物品未消耗。')
    gold = db.execute('SELECT gold FROM characters WHERE id=?', (cid,)).fetchone()[0]
    if gold < recipe['cash']:
        raise ValueError(f'需要{recipe["cash"]}两现金，当前只有{gold}两；物品未消耗。')


def _take_recipe(db, cid, recipe):
    from native946_role_systems import pay, take
    for kind, amount in recipe['need'].items():
        take(db, cid, int(kind), amount)
    pay(db, cid, cash=recipe['cash'])


def _role_set(kind):
    return set(role_of(kind).replace('、', ',').split(','))


def _base_for_compose(db, cid, kind):
    """没有空槽时找一件低一级、角色匹配的神器，按官服「原地升级」处理（沿用 item_id/槽位）。"""
    base_tier = tier(kind) - 1
    if base_tier < 1:
        return None
    for row in _owned_bag(db, cid):
        if tier(row['kind']) == base_tier and _role_matches(db, cid, row['kind']):
            return row
    return None


def _reforge_instance(db, cid, row, kind, advance):
    """把已有实例改成新神器类型：保留 item_id、槽位、进阶等级、鉴定与耐久。"""
    from native946_equipment import persist
    old = db.execute('SELECT requirements,durability FROM native_equipment '
                     'WHERE item_id=? AND character_id=?', (row['item_id'], cid)).fetchone()
    profile_data = profile(kind, advance)
    profile_data['slot'] = int(row['slot']) if row.get('slot') is not None else 23
    if old:
        need = json.loads(old['requirements'] or '{}')
        profile_data['durability'] = old['durability']
        for key in ('appraisal_properties', 'appraisal_grades', 'appraisal_grade'):
            if key in need:
                profile_data[key] = need[key]
    db.execute('UPDATE inventory SET type=? WHERE id=? AND character_id=?',
               (int(kind), row['item_id'], cid))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?',
               (row['item_id'], cid))
    persist(db, cid, row['item_id'], profile_data, stats(kind, advance))
    return row['item_id']


def _material_artifact_type(kind):
    """2528 合成页第一格（前一级 5 星神器）的展示类型。

    优先取同角色组、同上一级的神器类型；找不到完全一致的取有角色标签交集的，
    再退到该级第一个可用类型。客户端用该类型图标显示第一格，is_equip(type) 为真时
    开放装备选择器（选出的物品 id 随 2536 第 2 字段回传）。
    """
    want = tier(kind) - 1
    if want < 1:
        return 0
    roles = _role_set(kind)
    fallback = None
    for other in sorted(ITEMS, key=lambda value: int(value)):
        if other not in ATTRS or tier(other) != want:
            continue
        other_roles = _role_set(other)
        if other_roles == roles:
            return int(other)
        if fallback is None and (other_roles & roles):
            fallback = int(other)
    if fallback is not None:
        return fallback
    for other in sorted(ITEMS, key=lambda value: int(value)):
        if other in ATTRS and tier(other) == want:
            return int(other)
    return 0


def _synthesis_material_type(db, cid, kind):
    """2528 合成页第一格（前一级 5 星神器）的展示类型。

    客户端 0x894F88 test_material 用 need_type[0] 调 ITEM_D:get_item_id_list，
    后者按 `item.type == need_type[0]` 精确匹配普通背包页物品填充装备选择器；
    故第一格必须发玩家实际持有的、满足前一级 tier / 5 星 / 角色匹配的神器实例
    的真实 type，否则装备选择器为空、满足条件的神器无法选择（2026-12-22 实机
    cid3 媚灵狐持 25155 龙凤剑+5，而静态代表类型 25139 与之不符）。
    没有符合条件的持有实例时回退静态代表类型，保持配方图标与既有单测语义。
    """
    recipe = SYNTHESIS.get(tier(kind))
    rule = recipe.get('artifact') if recipe else None
    if not rule or not cid:
        return _material_artifact_type(kind)
    from native946_inventory import EQUIP_PAGES
    rank = tier(kind) - 1
    need_star = int(rule.get('advance', ADVANCE_MAX.get(rank, 5)))
    for row in _owned_bag(db, cid):
        if tier(row['kind']) != rank or row['advance'] < need_star:
            continue
        if int(row['page']) in EQUIP_PAGES:
            continue
        if not _role_matches(db, cid, row['kind']):
            continue
        return int(row['kind'])
    return _material_artifact_type(kind)


def _check_synthesis_artifact(db, cid, kind, weapon2_id, rule):
    """校验 2536 第 2 字段所选的前一级 5 星神器实例（只读，不改任何数据）。"""
    rank = tier(kind) - 1
    need_star = int(rule.get('advance', ADVANCE_MAX.get(rank, 5)))
    if not weapon2_id:
        raise ValueError(f'合成{ITEMS[str(kind)]["name"]}需要选择一件{rank}级{need_star}星绝世神器；物品未消耗。')
    item_id = int(weapon2_id)
    row = db.execute('SELECT e.item_id,e.properties,i.type,i.amount,i.page FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id AND i.character_id=e.character_id '
                     'WHERE e.item_id=? AND e.character_id=?', (item_id, cid)).fetchone()
    if row is None:
        raise ValueError('找不到所选绝世神器；物品未消耗。')
    from native946_inventory import EQUIP_PAGES
    # 合成材料只排除仓库/任务页（用户 2026-12-22 要求仓库不读取）；
    # 装备在身上的神器（EQUIP_PAGES 23 槽）属于「玩家手里」，历史契约允许作材料。
    if int(row['page']) not in _artifact_bag_pages(db, cid):
        raise ValueError('仓库里的绝世神器不能作为合成材料，请先把神器放入背包；物品未消耗。')
    old_kind = str(row['type'])
    if old_kind not in ITEMS:
        raise ValueError('所选物品不是绝世神器；物品未消耗。')
    _check_available(old_kind)
    if tier(old_kind) != rank:
        raise ValueError(f'需要{rank}级绝世神器作为材料，所选神器不符合；物品未消耗。')
    level = advance_of(old_kind, json.loads(row['properties'] or '{}'))
    if level < need_star:
        raise ValueError(f'需要{rank}级{need_star}星绝世神器，所选神器当前+{level}；物品未消耗。')
    if not _role_matches(db, cid, old_kind):
        raise ValueError('所选绝世神器的装备角色与当前角色不符；物品未消耗。')
    return dict(item_id=item_id, kind=old_kind, advance=level)


def _consume_synthesis_artifact(db, cid, chosen):
    """消耗校验通过的前一级神器实例（连同装备属性、技能与技能状态）。"""
    item_id = int(chosen['item_id'])
    row = db.execute('SELECT amount FROM inventory WHERE id=? AND character_id=?',
                     (item_id, cid)).fetchone()
    if row is not None and int(row['amount'] or 1) > 1:
        db.execute('UPDATE inventory SET amount=amount-1 WHERE id=? AND character_id=?',
                   (item_id, cid))
        return
    db.execute('DELETE FROM native_jueshi_skills WHERE item_id=? AND character_id=?',
               (item_id, cid))
    db.execute('DELETE FROM native_jueshi_state WHERE item_id=?', (item_id,))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?',
               (item_id, cid))
    db.execute('DELETE FROM inventory WHERE id=? AND character_id=?', (item_id, cid))


def _auto_material_artifact(db, cid, kind):
    """NPC 本机菜单自动选一件符合条件的前一级 5 星神器；没有返回 0（由 compose 报错）。"""
    rule = SYNTHESIS.get(tier(kind), {}).get('artifact')
    if not rule:
        return 0
    rank = tier(kind) - 1
    need_star = int(rule.get('advance', ADVANCE_MAX.get(rank, 5)))
    for row in _owned_bag(db, cid):
        if tier(row['kind']) != rank or row['advance'] < need_star:
            continue
        if not _role_matches(db, cid, row['kind']):
            continue
        return int(row['item_id'])
    return 0


def compose(db, cid, kind, weapon2_id=None):
    """神器合成结算：一级用材料铸造；二级/三级消耗前一级 5 星神器 + 四象灵魄 + 现金。

    946 客户端合成页（0x00894F88）第一格对 need_type[0] 调 is_equip，为神器类型时
    显示装备选择器；确认合成把选中的物品 id 作为 2536 第 2 位发来（weapon2_id）。
    二/三级必须带该参数且校验通过（前一级、+5 星满、角色匹配），校验失败不扣任何
    材料/现金/神器。产物与一级一样直接进背包（to_bag=True），不自动装备。
    调用方负责事务与下发 item_packets；失败抛 ValueError 且不产生部分扣除。
    """
    kind = str(kind)
    _check_available(kind)
    if kind not in ITEMS:
        raise ValueError('没有这种绝世神器。')
    recipe = SYNTHESIS.get(tier(kind))
    if recipe is None:
        raise ValueError('当前只开放一级至三级神器合成。')
    _require_unlocked(db, cid)
    if not _role_matches(db, cid, kind):
        raise ValueError('该绝世神器的装备角色与当前角色不符。')
    # 946 客户端合成页的「每个角色只可使用一种绝世神器」只是说明文字，客户端不拦请求；
    # 2026-12-19 实机点二级合成被本机这条多余的拦截挡下（系统提示「当前已拥有飞花葬」）。
    # 官方「使用一种」指同时装备/使用一种，不禁重复铸造。
    # 用户 2026-12-21 定稿：做出的绝世神器一律进背包，不自动装备到角色身上。
    # 放到背包也解决了「进阶/鉴定页选不到新神器」——那两页的列表（2535/2526）
    # 只列背包实例，之前直接进装备页 23 槽的实例被客户端过滤掉。
    chosen = None
    rule = recipe.get('artifact')
    if rule:
        chosen = _check_synthesis_artifact(db, cid, kind, weapon2_id, rule)
    _check_recipe(db, cid, recipe)
    _take_recipe(db, cid, recipe)
    if chosen is not None:
        _consume_synthesis_artifact(db, cid, chosen)
    return grant(db, cid, kind, 0, to_bag=True)


def advance(db, cid, item_id):
    """神器进阶结算：1/2/3 级最高 +5，按「进阶到 +N」逐档扣材料。"""
    from native946_inventory import active_page
    row = db.execute('SELECT e.*,i.type,i.page FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id '
                     'WHERE e.item_id=? AND e.character_id=?', (item_id, cid)).fetchone()
    if row is None:
        raise ValueError('找不到这件绝世神器。')
    kind = str(row['type'])
    _check_available(kind)
    if kind not in ITEMS:
        raise ValueError('这不是绝世神器。')
    properties = json.loads(row['properties'] or '{}')
    level = advance_of(kind, properties)
    limit = ADVANCE_MAX.get(tier(kind), 5)
    if level >= limit:
        raise ValueError(f'{tier(kind)}级神器已进阶至最高级（+{limit}）。')
    recipe = advance_recipe(kind, level + 1)
    if recipe is None:
        raise ValueError(f'{tier(kind)}级神器的进阶材料尚未核实，进阶暂未开放。')
    if row['page'] == active_page(db, cid):
        raise ValueError('请先卸下这件神器再进阶。')
    _check_recipe(db, cid, recipe)
    _take_recipe(db, cid, recipe)
    result = stats(kind, level + 1)
    db.execute('UPDATE native_equipment SET properties=? WHERE item_id=? AND character_id=?',
               (json.dumps(result, ensure_ascii=False), item_id, cid))
    # 官方 0x0089C580「神器进阶+1后可开启神器技能」/ 2014-09-24 公告：
    # 进阶到 +1 当场领悟初始技能，不等玩家打开技能页才补建。
    ensure_skills(db, cid, item_id, level + 1)
    return level + 1, result


def advance_requirement(kind, advance=0):
    """返回进阶到 advance+1 的配方（advance 为当前进阶等级）；未核实档位返回未开放。"""
    recipe = advance_recipe(kind, int(advance) + 1)
    if recipe is None:
        raise ValueError(f'{tier(kind)}级神器的进阶材料尚未核实，进阶暂未开放。')
    return dict(recipe)


# 鉴定：条数 2-4、品级三档、每日免费次数均已证；具体数值区间官方从未公布。
# 数值取经典版 CBG 1499 件挂售样本的观察区间（native946_jueshi_appraise_data.json），
# 品级倍率与品级权重为本机规则，逐项标注在 GRADE_* 与 APPRAISE 里，便于后续替换。
GRADE_RANK = {'精良': 1, '珍品': 2, '无双': 3}
GRADE_SCALE = {1: 0.6, 2: 0.8, 3: 1.0}
GRADE_WEIGHTS = {
    0: (('精良', 70), ('珍品', 30)),          # 每日登录免费鉴定：精良、珍品（946 原文）
    46200: (('精良', 70), ('珍品', 30)),      # 神器图鉴·普通：精良、珍品（946 物品表原文）
    46201: (('精良', 60), ('珍品', 30), ('无双', 10)),
}
DECIMAL_ATTRS = frozenset({'狂暴几率', '致命几率', '连击几率', '反击几率', '抗致命', '加强混乱',
                           '加强封印', '加强昏睡', '加强中毒几率', '加强震慑', '加强再生',
                           '加强消融', '加强加攻', '加强加防', '加强蛊术', '加强毒伤害'})


def _weighted(rng, pairs):
    total = sum(weight for _, weight in pairs)
    pick = rng.randrange(total)
    for value, weight in pairs:
        pick -= weight
        if pick < 0:
            return value
    return pairs[-1][0]


def appraise_pool(kind):
    """按神器可装备角色取鉴定属性池；该角色样本不足时退回全量样本池。"""
    role = role_of(kind)
    return APPRAISE_DATA['roles'].get(role) or APPRAISE_DATA['global_pool']


def _roll_value(name, spec, grade, rng):
    low, high = float(spec[0]), float(spec[1])
    top = low + (high - low) * GRADE_SCALE[grade]
    if name in DECIMAL_ATTRS:
        return round(rng.uniform(low, top), 1)
    return int(round(rng.uniform(low, top)))


# 品级颜色：精良绿 #G、珍品浅蓝 #c80FFFF（RGB 128,255,255）、无双品红 #cFF00FF。
# 珍品原为深蓝 #B(0,0,255)，与官服鉴定面板截图不符：官服截图「[珍品]」为淡青蓝，
# 核心像素 ≈(111,208,206)，R/G≈0.53、G≈B；同图「[无双]」R/B≈0.96 与 #cFF00FF
# 的 R/B=1.0 一致，证明 JPG 未破坏通道比例，故珍品取 R/G≈0.5、G≈B 的 #c80FFFF。
GRADE_COLORS = {'精良': '#G', '珍品': '#c80FFFF', '无双': '#cFF00FF'}
# 百分比属性：CBG 1499 件 equip_desc 逐项统计，只有这些属性在官服带 %（真值）。
# 例：加强加攻+6.9%、抗致命+7.4%、致命几率+1.6%、反击几率+1.5%、加强震慑+2.9%。
# 其余（力量/命中/攻击/根骨/灵性/每回合自动回血/回法力上限/加强混乱等）官服均为整数、无 %。
PERCENT_ATTRS = frozenset({'加强加攻', '加强加防', '加强毒伤害', '加强震慑',
                           '反击几率', '连击几率', '抗致命', '狂暴几率', '致命几率'})


def appraisal_text(properties, grades=None):
    """鉴定结果面板（2525 高级雕饰）文本，按官服截图逐字复刻：
    每行 `#c[品级]#W属性名#G+数值[%]` —— 品级带方括号且无空格、属性名白色、
    数值绿色带 +；百分比属性固定一位小数并带 %，其余属性为整数不带 %。

    来源：用户提供的官服鉴定面板截图（[无双]加强加攻+6.5% /
    [精良]每回合自动回法力上限+44 / [精良]致命几率+1.6%），
    与本机旧格式（精良 加强加防+3.2）逐行比对；% 归属取 CBG equip_desc 真值。
    品级色按官服截图：珍品浅蓝 #c80FFFF（本机旧为深蓝 #B，已改）。
    """
    lines = []
    for name, value in properties.items():
        grade = (grades or {}).get(name)
        head = f'{GRADE_COLORS.get(grade, "#G")}[{grade}]' if grade else ''
        if name in PERCENT_ATTRS:
            tail = f'#G+{float(value):.1f}%'
        else:
            tail = f'#G+{value:g}'
        lines.append(f'{head}#W{name}{tail}')
    return '#r'.join(lines)


def appraise(db, cid, item_id, *, material=0, rng=None):
    """神器鉴定结算：2-4 条属性、品级越高数值上限越高。

    material=0 走每日登录免费次数；46200/46201 扣一张神器图鉴。
    结果写入 native_equipment.requirements['appraisal_properties']（悬浮【鉴定属性】与
    战斗加成都会读取），失败不扣材料也不改已有鉴定。
    """
    row = db.execute('SELECT e.*,i.type AS item_type FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id '
                     'WHERE e.item_id=? AND e.character_id=?', (item_id, cid)).fetchone()
    if row is None:
        raise ValueError('找不到这件绝世神器。')
    kind = str(row['item_type'])
    _check_available(kind)
    if kind not in ITEMS:
        raise ValueError('这不是绝世神器。')
    material = int(material or 0)
    if material not in GRADE_WEIGHTS:
        raise ValueError('鉴定需要神器图鉴·普通或神器图鉴·高级。')
    from native946_role_systems import count, take
    today = date.today().isoformat()
    state_row = _state(db, item_id, cid)
    if material:
        if count(db, cid, material) < 1:
            raise ValueError(f'没有{_material_name(material)}；本次未做任何改动。')
    else:
        used = int(state_row['appraise_free'] or 0) if state_row['appraise_date'] == today else 0
        if used >= APPRAISE['free_per_day']:
            raise ValueError(f'今日免费鉴定次数已用完（每日{APPRAISE["free_per_day"]}次），'
                             '请使用神器图鉴继续鉴定。')
    rng = rng or random.Random()
    # 条数权重取经典版 CBG 样本分布（2:619 / 3:457 / 4:422），官方只公布 2-4 条。
    weights = [(int(n), w) for n, w in APPRAISE_DATA['count_weights'].items() if int(n) >= 2]
    number_of = _weighted(rng, weights or [(2, 1)])
    pool = appraise_pool(kind)
    picks = rng.sample(sorted(pool), min(number_of, len(pool)))
    # 每条属性各自判定品级（946 成就「鉴定出1条无双属性的绝世神器」与官服结果面板
    # 都是逐条品级）；整体品级只用于系统提示。
    grades = {name: _weighted(rng, GRADE_WEIGHTS[material]) for name in picks}
    grade = max(grades.values(), key=lambda name: GRADE_RANK[name])
    properties = {name: _roll_value(name, pool[name], GRADE_RANK[grades[name]], rng) for name in picks}
    need = json.loads(row['requirements'] or '{}')
    before = dict(need.get('appraisal_properties') or {})
    before_grades = dict(need.get('appraisal_grades') or {})
    if material:
        take(db, cid, material, 1)
    else:
        _save_state(db, item_id, appraise_date=today, appraise_free=used + 1)
    # 客户端收到 2525 后会弹结果面板，玩家点「使用新属性/保留原属性」再发 2533。
    # 在 2533 之前不写入装备，避免玩家点「保留」时旧鉴定已经被覆盖。
    _save_state(db, item_id, pending=json.dumps(
        dict(properties=properties, grades=grades, grade=grade, material=material),
        ensure_ascii=False))
    return dict(item_id=item_id, kind=kind, material=material, grade=grade, grades=grades,
                count=len(properties), before=before, before_grades=before_grades, after=properties)


def choose_appraisal(db, cid, item_id, choice):
    """s_weapon2_checkup_choose(2533)：choice=1 使用新属性，0 保留原属性。"""
    state = _state(db, item_id, cid)
    pending = json.loads(state['pending'] or 'null')
    if not pending:
        raise ValueError('没有待确认的鉴定结果。')
    row = db.execute('SELECT requirements FROM native_equipment WHERE item_id=? AND character_id=?',
                     (item_id, cid)).fetchone()
    if row is None:
        raise ValueError('找不到这件绝世神器。')
    applied = bool(int(choice))
    if applied:
        need = json.loads(row[0] or '{}')
        need['appraisal_properties'] = pending['properties']
        need['appraisal_grades'] = pending.get('grades') or {}
        need['appraisal_grade'] = pending['grade']
        db.execute('UPDATE native_equipment SET requirements=? WHERE item_id=? AND character_id=?',
                   (json.dumps(need, ensure_ascii=False), item_id, cid))
    _save_state(db, item_id, pending=None)
    return dict(applied=applied, properties=pending['properties'], grade=pending['grade'],
                grades=pending.get('grades') or {})



def initial_skill_unlocked(advance):
    """进阶 +1 后开启神器技能并自动领悟初始技能（946 0x0089C580 / 2014-09-24 公告）。"""
    return int(advance) >= SKILL['unlock_advance']


def skill_cap(advance, dan=0):
    """技能等级上限：5 + 2×进阶，+5 时封顶 15；每颗仙芝洗髓丹（46206）再 +5，最高 20。"""
    advance = max(0, int(advance))
    base = min(SKILL['cap_after_advance'],
               SKILL['base_cap'] + SKILL['cap_per_advance'] * advance)
    return min(SKILL['hard_cap'], base + SKILL['dan_bonus'] * max(0, int(dan)))


def skill_slots(advance):
    """当前已开启的神器技能位数量。

    进阶 +1 开第 1 位（946 0x0089C580「进阶+1后可开启神器技能」），此后每进阶 +1 再开 1 位，
    上限 3 位（2529 定长 3 元数组、客户端 0x008A0692 的 skill1..skill3、打造页与选择页都只列 3 个技能）。
    三个技能位共用经验等级、同时只有 1 个生效（946 0x0089D209/0x0089E1F8）。
    """
    advance = max(0, int(advance))
    unlocked = 0 if advance < SKILL['unlock_advance'] else (
        SKILL['unlock_advance']
        + (advance - SKILL['unlock_advance']) // SKILL['slot_advance_step'])
    return dict(total=min(SKILL['slots_max'], unlocked), crafted=None,
                shared_level=True, active=1)


# 一级技能（946 技能表 2000-2038）＝ 4 个神器名前缀 × 4 个技能；前缀按神器名固定，
# 技能按装备角色组序号固定。段后缀与角色组序号的对应由经典版 CBG 样本（APPRAISE_DATA['innate']）
# 逐条反推：断肠/破胆=0、固守/战魂=1、凤鸣/龙吟=2、喋血/噬灵=3。
TIER1_SUFFIX_INDEX = {'断肠': 0, '破胆': 0, '固守': 1, '战魂': 1,
                      '凤鸣': 2, '龙吟': 2, '喋血': 3, '噬灵': 3}
# 二级技能位默认技能：946 技能表 2040-2043「·固本」，按同一个装备角色组序号取。
# 依据：用户 2026-12-19 官服悬浮「无界光（本心系、角色组序号 1）」第二行是「魔神护体·固本」＝2041；
# 二级神器的自身技能本来就是 2040-2043（同一序号），据此把三级神器的二级技能位补成 2040+序号。
TIER2_SKILL_BASE = 2040


def _innate_name(kind):
    """一级技能名：946 经典版 CBG 样本按类型号逐条给出；缺样本时按同(神器名, 装备角色)补齐。"""
    rows = APPRAISE_DATA.get('innate') or {}
    if str(kind) in rows:
        return rows[str(kind)]
    name, role = ITEMS[str(kind)]['name'], role_of(kind)
    for other, value in rows.items():
        if (other in ITEMS and ITEMS[other]['name'] == name
                and role_of(other) == role):
            return value
    return ''


def first_skill(kind):
    """一级技能号：一级神器就是自身技能；二/三级神器取 CBG 样本里同名同角色的一级技能。"""
    if tier(kind) == 1:
        return int(ATTRS[str(kind)]['skill'])
    return _skill_id_by_name(_innate_name(kind), 0)


def role_slot_index(kind):
    """装备角色组序号（0-3），由该神器的一级技能后缀反推。"""
    name = _native_skill(first_skill(kind)).get('name') or ''
    return TIER1_SUFFIX_INDEX.get(name.split('·')[-1], 0)


def skill_catalog(kind):
    """该神器按级别可拥有的技能（槽 0 一级 / 1 二级 / 2 三级）。

    - 一级技能：946 技能表 2000-2038，CBG 样本按类型号已证（first_skill）。
    - 二级技能：946 技能表 2040-2043「·固本」；二级神器自身技能就是它。
    - 三级技能：946 技能表 2054-2084「求仁/本心/天道/地祖」，三级神器自身技能。
    一级神器只有一级技能位，二级神器有一级+二级，三级神器三个都开
    （用户 2026-12-19 官服截图：3 级神器悬浮列出「固守 / 固本 / 本心」三条）。
    """
    kind = str(kind)
    level = tier(kind)
    own = int(ATTRS[kind]['skill'])
    catalog = [(1, first_skill(kind))]
    if level >= 2:
        catalog.append((2, own if level == 2
                        else TIER2_SKILL_BASE + role_slot_index(kind)))
    if level >= 3:
        catalog.append((3, own))
    return [(position, skill) for position, skill in catalog if skill]


def require_skill_slot(advance, position):
    """打造前的规则校验：该层技能位是否已开启，不改任何数据。"""
    if not initial_skill_unlocked(advance):
        raise ValueError(f'神器进阶+{SKILL["unlock_advance"]}后才可开启神器技能。')
    slots = skill_slots(advance)
    if int(position) > slots['total']:
        raise ValueError(f'进阶+{int(position)}后才可开启该技能位（当前已开{slots["total"]}位）。')
    return slots


def schema(db):
    """神器鉴定次数、技能与洗髓丹计数的持久化表（旧存档首次访问自动建表）。"""
    db.executescript('''
      CREATE TABLE IF NOT EXISTS native_jueshi_state (
        item_id INTEGER PRIMARY KEY,
        character_id INTEGER NOT NULL,
        dan INTEGER NOT NULL DEFAULT 0,
        active_slot INTEGER NOT NULL DEFAULT 0,
        appraise_date TEXT,
        appraise_free INTEGER NOT NULL DEFAULT 0,
        train_date TEXT,
        train_free INTEGER NOT NULL DEFAULT 0,
        pending TEXT);
      CREATE TABLE IF NOT EXISTS native_jueshi_skills (
        item_id INTEGER NOT NULL,
        character_id INTEGER NOT NULL,
        slot INTEGER NOT NULL,
        skill_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        grade INTEGER NOT NULL DEFAULT 0,
        exp INTEGER NOT NULL DEFAULT 0,
        crafted INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(item_id, slot));
    ''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_jueshi_state)')}
    if 'pending' not in columns:
        db.execute('ALTER TABLE native_jueshi_state ADD COLUMN pending TEXT')


def _state(db, item_id, cid):
    row = db.execute('SELECT * FROM native_jueshi_state WHERE item_id=?', (item_id,)).fetchone()
    if row is None:
        db.execute('INSERT INTO native_jueshi_state(item_id,character_id) VALUES(?,?)',
                   (item_id, cid))
        row = db.execute('SELECT * FROM native_jueshi_state WHERE item_id=?', (item_id,)).fetchone()
    return row


def _save_state(db, item_id, **values):
    if not values:
        return
    columns = ', '.join(f'{name}=?' for name in values)
    db.execute(f'UPDATE native_jueshi_state SET {columns} WHERE item_id=?',
               (*values.values(), item_id))


def _load_artifact(db, cid, item_id):
    row = db.execute('SELECT e.*,i.type AS item_type,i.page AS page FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id '
                     'WHERE e.item_id=? AND e.character_id=?', (item_id, cid)).fetchone()
    if row is None:
        raise ValueError('找不到这件绝世神器。')
    kind = str(row['item_type'])
    _check_available(kind)
    if kind not in ITEMS:
        raise ValueError('这不是绝世神器。')
    properties = json.loads(row['properties'] or '{}')
    return dict(row=row, kind=kind, level=advance_of(kind, properties),
                requirements=json.loads(row['requirements'] or '{}'), properties=properties)


def skill_rows(db, item_id):
    return db.execute('SELECT * FROM native_jueshi_skills WHERE item_id=? ORDER BY slot',
                      (item_id,)).fetchall()


def _restore_extra_rows(db, item_id, unlocked):
    """把占着目录技能位的打造技能挪到目录技能位之后。

    目录技能（一级/固本/三级）各占自己的技能位，打造的培元技能排在其后：打造页 2690 与
    技能选择页 2689 要能看到 4 个技能，技能页 2529 与悬浮只显示前 3 个。
    """
    kind = str(db.execute('SELECT type FROM inventory WHERE id=?', (item_id,)).fetchone()[0])
    catalog_size = len(skill_catalog(kind))
    used = {int(row['slot']) for row in skill_rows(db, item_id)}
    for row in skill_rows(db, item_id):
        if not int(row['crafted']) or int(row['slot']) >= catalog_size:
            continue
        free = next((value for value in range(catalog_size, unlocked) if value not in used), None)
        if free is None:
            continue
        db.execute('UPDATE native_jueshi_skills SET slot=? WHERE item_id=? AND slot=?',
                   (free, item_id, int(row['slot'])))
        used.discard(int(row['slot']))
        used.add(free)


def ensure_skills(db, cid, item_id, level):
    """进阶后自动领悟该层技能位的神器技能（946 0x0089C580 / 2014-09-24 公告）。

    每个技能位（一级/二级/三级）各一个技能，按进阶逐位开启。旧存档里那一行技能原来
    按「自身技能」写在 0 号槽（二级/三级神器其实分别是固本/三级技能），这里按目录把
    它挪回自己的槽，再补上其它已开启的槽；技能名取 946 技能表原文，保证悬浮、技能页与
    战斗提示用的是同一个名字。
    """
    if not initial_skill_unlocked(level):
        return
    kind = str(db.execute('SELECT type FROM inventory WHERE id=? AND character_id=?',
                          (item_id, cid)).fetchone()[0])
    catalog = skill_catalog(kind)
    positions = {int(skill): position for position, skill in catalog}
    for row in skill_rows(db, item_id):
        target = positions.get(int(row['skill_id']))
        native = _native_skill(int(row['skill_id'])).get('name')
        if native and native != row['name']:
            # 旧存档按「自身技能号 + 一级技能名」写过一行，名字和技能号对不上，
            # 这里统一刷成 946 技能表原名，避免悬浮里出现两个同名技能。
            db.execute('UPDATE native_jueshi_skills SET name=? WHERE item_id=? AND slot=?',
                       (native, item_id, int(row['slot'])))
        if target is None or target - 1 == int(row['slot']):
            continue
        if db.execute('SELECT 1 FROM native_jueshi_skills WHERE item_id=? AND slot=?',
                      (item_id, target - 1)).fetchone():
            continue
        db.execute('UPDATE native_jueshi_skills SET slot=? WHERE item_id=? AND slot=?',
                   (target - 1, item_id, int(row['slot'])))
    unlocked = skill_slots(level)['total']
    # 打造出来的培元技能排在目录技能位之后：技能页/悬浮只显示前 3 个（官服也是 3 个），
    # 打造页与技能选择页要能看到全部 4 个。
    _restore_extra_rows(db, item_id, unlocked)
    used = {int(row['slot']) for row in skill_rows(db, item_id)}
    for position, skill_id in catalog:
        if position > unlocked:
            break
        slot = position - 1
        if slot in used:
            continue
        name = (_native_skill(skill_id).get('name')
                or APPRAISE_DATA['skill_names'].get(str(skill_id)) or '神器技能')
        db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,name) '
                   'VALUES(?,?,?,?,?)', (item_id, cid, slot, int(skill_id), name))
        used.add(slot)


def skill_exp_next(grade):
    """每级所需经验：本机规则（官方只公布「参加神器试炼/道具培养可提升经验」，无经验表）。"""
    return 1000 * (int(grade) + 1) * (int(grade) + 2) // 2


# 技能经验道具数值：946 物品表 0x0084D85F 原文（+10000/+20000/+50000/+100000 技能经验）。
SKILL_EXP_ITEMS = {46202: 10000, 46203: 20000, 46204: 50000, 46205: 100000}
FREE_TRAIN_PER_DAY = 5
FREE_TRAIN_EXP = 200


def _skill_by_id(db, item_id, skill_id):
    row = db.execute('SELECT * FROM native_jueshi_skills WHERE item_id=? AND skill_id=?',
                     (item_id, int(skill_id))).fetchone()
    if row is None:
        raise ValueError('这件神器没有该技能。')
    return row


def _shares_level(db, item_id):
    """同一件神器的技能共用经验等级（946 0x0089E1F8「二级技能共用经验等级」）。

    打造出的秘籍技能都是二级（培元）技能，共用一套等级与经验：培养任一技能时全部同步，
    新打造出的技能直接继承当前等级，而不是从 0 级重新培养。官服 3 级神器悬浮里
    「怒发冲冠·培元 20/20」与「汇雪凌华·本心 20/20」同级，因此一级/三级神器同样共用
    （按同一件神器共用一个等级实现，标注为本机规则）。
    """
    return True


def _share_level(db, item_id, grade, exp):
    """把等级/经验同步到该神器全部技能行（同一件神器共用一套技能等级）。"""
    db.execute('UPDATE native_jueshi_skills SET grade=?,exp=? WHERE item_id=?',
               (int(grade), int(exp), item_id))


def skill_view(db, cid, item_id):
    """2530 所需的技能详情：名称、等级、上限、经验、可用经验道具与洗髓丹。"""
    art = _load_artifact(db, cid, item_id)
    ensure_skills(db, cid, item_id, art['level'])
    rows = skill_rows(db, item_id)
    if not rows:
        raise ValueError('这件神器还没有领悟神器技能（进阶+1后开启）。')
    state = _state(db, item_id, cid)
    cap = skill_cap(art['level'], state['dan'])
    active = next((row for row in rows if int(row['slot']) == int(state['active_slot'])),
                  rows[0])
    return dict(art=art, rows=rows, state=state, cap=cap, grade=int(active['grade']),
                active=active)


def train_skill(db, cid, item_id, skill_id, *, item_type=0, amount=1):
    """技能培养：道具培养用 46202-46205（已证经验值），无道具时消耗每日免费次数。"""
    from native946_role_systems import count, take
    view = skill_view(db, cid, item_id)
    row = _skill_by_id(db, item_id, skill_id)
    cap = view['cap']
    grade = int(row['grade'])
    exp = int(row['exp'])
    item_type = int(item_type or 0)
    if item_type:
        if item_type not in SKILL_EXP_ITEMS:
            raise ValueError('该道具不能用于培养神器技能。')
        amount = max(1, int(amount or 1))
        if count(db, cid, item_type) < amount:
            raise ValueError(f'没有足够的{_material_name(item_type)}；技能未变化。')
        take(db, cid, item_type, amount)
        gain = SKILL_EXP_ITEMS[item_type] * amount
    else:
        today = date.today().isoformat()
        state = view['state']
        used = int(state['train_free'] or 0) if state['train_date'] == today else 0
        if used >= FREE_TRAIN_PER_DAY:
            raise ValueError(f'今日无消耗培养次数已用完（每日{FREE_TRAIN_PER_DAY}次），请使用培养道具。')
        gain = FREE_TRAIN_EXP
        _save_state(db, item_id, train_date=today, train_free=used + 1)
    if grade >= cap:
        raise ValueError(f'当前技能等级上限为{cap}级，请先进阶或使用仙芝洗髓丹提升上限。')
    exp += gain
    while grade < cap and exp >= skill_exp_next(grade):
        exp -= skill_exp_next(grade)
        grade += 1
    db.execute('UPDATE native_jueshi_skills SET grade=?,exp=? WHERE item_id=? AND skill_id=?',
               (grade, exp, item_id, int(skill_id)))
    if _shares_level(db, item_id):
        _share_level(db, item_id, grade, exp)
    return dict(gain=gain, grade=grade, exp=exp, cap=cap)


def add_skill_cap(db, cid, item_id, skill_id):
    """仙芝洗髓丹（46206）：技能等级上限 +5，最高 20（2014 官方介绍第 4 页已证）。"""
    from native946_role_systems import count, take
    art = _load_artifact(db, cid, item_id)
    _skill_by_id(db, item_id, skill_id)
    state = _state(db, item_id, cid)
    if skill_cap(art['level'], state['dan']) >= SKILL['hard_cap']:
        raise ValueError(f'技能等级上限已达{SKILL["hard_cap"]}级。')
    if count(db, cid, SKILL['dan_item']) < 1:
        raise ValueError(f'需要{_material_name(SKILL["dan_item"])}；上限未变化。')
    take(db, cid, SKILL['dan_item'], 1)
    _save_state(db, item_id, dan=int(state['dan']) + 1)
    return dict(cap=skill_cap(art['level'], int(state['dan']) + 1), dan=int(state['dan']) + 1)


def _skill_id_by_name(name, fallback=0):
    """按技能名回查 946 原生技能号（native_skills，configs 0x011785C6）。

    秘籍数据里的 skill 字段是早期按序号推的，整段比技能表大 1（46454 流星追月·培元
    写成 2045，而 946 技能表里 2044 才是流星追月·培元），会让打造出来的技能显示对、
    战斗加成却套到下一个技能上。名字能对上就以技能表为准。
    """
    global _NATIVE_SKILLS
    if _NATIVE_SKILLS is None:
        _native_skill(0)
    for key, row in (_NATIVE_SKILLS or {}).items():
        if row.get('name') == name:
            return int(key)
    return int(fallback)


def _craft_manuals():
    """可打造的秘籍：46454-46463「·培元」系列 + 48044 主技能「打破顽空」。"""
    table = {int(key): dict(value) for key, value in APPRAISE_DATA['manuals'].items()}
    table.update(MAIN_MANUALS)
    return table


def craft_skill(db, cid, item_id, manual):
    """打造神器技能：消耗一本完整秘籍，把二级技能位换成秘籍对应的技能。

    946 0x0089E1F8「神器最多可以打造3个二级技能；二级技能共用经验等级，可选择一个激活生效；
    打造的技能可选择遗忘」。秘籍（46454-46463）都是培元系列二级技能，所以打造只作用于
    二级及以上的技能位（进阶+2 起）：先填空着的已开启技能位，都占满时替换二级技能位，
    换上去保留当前等级与经验（共用等级）。
    一级神器只有一级技能位，946 物品表也没有一级技能秘籍，按缺证不开放。
    打造现金官方未公布，本机不收费。
    """
    from native946_role_systems import count, take
    art = _load_artifact(db, cid, item_id)
    manual = int(manual)
    is_main = manual in MAIN_MANUALS
    if tier(art['kind']) < 2 and not is_main:
        raise ValueError('一级神器只有一级技能位，946 物品表没有一级技能秘籍，暂不可打造。')
    info = _craft_manuals().get(manual)
    if not info:
        raise ValueError(f'没有这种神器秘籍。{MANUAL_GAPS.get(manual, "")}')
    ensure_skills(db, cid, item_id, art['level'])
    rows = skill_rows(db, item_id)
    skill_id = _skill_id_by_name(info['name'], info['skill'])
    if any(int(row['skill_id']) == int(skill_id) for row in rows):
        raise ValueError(f'这件神器已经拥有{info["name"]}。')
    if not is_main:
        require_skill_slot(art['level'], 2)
    if count(db, cid, manual) < 1:
        raise ValueError(f'没有{_material_name(manual)}；技能未打造。')
    # 打造落在第一个「已开启且还空着」的技能位；都占满时替换二级技能位（946 可遗忘）。
    # 主技能秘籍（48044）占第一位（slot 0），并保留原有等级与经验。
    unlocked = skill_slots(art['level'])['total']
    used = {int(row['slot']) for row in rows}
    if is_main:
        free = 0
    else:
        free = next((slot for slot in range(unlocked) if slot not in used), None)
        if free is None:
            if not rows:
                raise ValueError('技能位已满，无法打造。')
            free = 1 if 1 in used else int(rows[-1]['slot'])
    take(db, cid, manual, 1)
    # 技能共用经验等级：新打造技能沿用该神器当前等级与经验。
    shared_grade = int(rows[0]['grade']) if rows else 0
    shared_exp = int(rows[0]['exp']) if rows else 0
    if free in used:
        db.execute('UPDATE native_jueshi_skills SET skill_id=?,name=?,grade=?,exp=?,crafted=? '
                   'WHERE item_id=? AND slot=?',
                   (int(skill_id), info['name'], shared_grade, shared_exp,
                    0 if is_main else 1, item_id, free))
    else:
        db.execute('INSERT INTO native_jueshi_skills'
                   '(item_id,character_id,slot,skill_id,name,grade,exp,crafted) '
                   'VALUES(?,?,?,?,?,?,?,?)',
                   (item_id, cid, int(free), int(skill_id), info['name'], shared_grade,
                    shared_exp, 0 if is_main else 1))
    return dict(skill_id=int(skill_id), name=info['name'], grade=shared_grade)


def set_active_skill(db, cid, item_id, skill_id):
    art = _load_artifact(db, cid, item_id)
    ensure_skills(db, cid, item_id, art['level'])
    rows = skill_rows(db, item_id)
    index = next((row['slot'] for row in rows if int(row['skill_id']) == int(skill_id)), None)
    if index is None:
        raise ValueError('这件神器没有该技能。')
    # 新发放/首次激活的神器在 native_jueshi_state 里还没有行，先建行再写，
    # 否则 UPDATE 命中 0 行、active_slot 静默不落库（图标与战斗效果都不跟随激活技能）。
    _state(db, item_id, cid)
    _save_state(db, item_id, active_slot=int(index))
    return int(skill_id)


# 分解返还：官方只写「分解为铸灵神石、神器图鉴等，培养道具可部分返还，均绑定」，
# 数量未公布，按本机规则给返还（可整段替换，不影响别的分支）。
DISSOLVE = {
    1: dict(materials={46199: 40, 46767: 3}, extra={46200: 1}),
    2: dict(materials={46199: 100, 46767: 10}, extra={46200: 1}),
    3: dict(materials={46199: 200, 46767: 20}, extra={46200: 1}),
    'source': ('来源：2014 官网《绝世神器介绍》九、神器分解（道具种类已证）；'
               '数量为本机规则（analysis/jueshi-craft-20261218/查证记录.md）'),
}


def dissolve_returns(db, cid, item_id):
    art = _load_artifact(db, cid, item_id)
    rule = DISSOLVE.get(tier(art['kind']))
    if rule is None:
        raise ValueError('这种神器暂不支持分解。')
    state = _state(db, item_id, cid)
    returns = dict(rule['materials'])
    for kind, amount in rule['extra'].items():
        returns[kind] = returns.get(kind, 0) + amount
    if int(state['dan']):
        returns[SKILL['dan_item']] = int(state['dan'])
    grades = [int(row['grade']) for row in skill_rows(db, item_id)]
    if grades:
        returns[46202] = max(1, max(grades) // 5)
    return art, returns


def dissolve(db, cid, item_id):
    """分解神器：返还绑定材料，删除实例、神器属性与技能记录。"""
    art, returns = dissolve_returns(db, cid, item_id)
    for kind, amount in returns.items():
        if not _bag_room(db, cid, kind, amount):
            raise ValueError(f'背包空间不足，无法放入{_material_name(kind)}×{amount}；神器未分解。')
    db.execute('DELETE FROM native_jueshi_skills WHERE item_id=? AND character_id=?', (item_id, cid))
    db.execute('DELETE FROM native_jueshi_state WHERE item_id=?', (item_id,))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?', (item_id, cid))
    db.execute('DELETE FROM inventory WHERE id=? AND character_id=?', (item_id, cid))
    for kind, amount in returns.items():
        _give_stack(db, cid, kind, amount)
    return returns


# 转换：946 configs.wdf 0x0145FEDF Weapon2TransConfig 原文（TransItemType 46206 ×10、
# TransNeedMoney 300000；STransNeedMoney 100000）。经典版 2023-07-19 公告只证
# 「同级 2/3 级神器、洗髓丹数量与角色类型改变影响费用、保留进阶与技能、清空鉴定」。
TRANSFORM = dict(item=46206, amount=10, cash_same=100000, cash_role=300000,
                 source='946 configs.wdf 0x0145FEDF Weapon2TransConfig；经典版 2023-07-19 公告')


def transform_cost(db, cid, item_id, aim_type):
    art = _load_artifact(db, cid, item_id)
    aim = str(aim_type)
    if aim not in ITEMS:
        raise ValueError('没有这种绝世神器。')
    _check_available(aim)
    if tier(art['kind']) not in (2, 3) or tier(aim) != tier(art['kind']):
        raise ValueError('只有相同等级的二级、三级神器之间可以转换。')
    if not _role_matches(db, cid, aim):
        raise ValueError('目标神器的装备角色与当前角色不符。')
    same = _role_set(art['kind']) == _role_set(aim)
    return dict(aim=aim, item=TRANSFORM['item'], amount=TRANSFORM['amount'],
                cash=TRANSFORM['cash_same'] if same else TRANSFORM['cash_role'], same=same)


def transform(db, cid, item_id, aim_type):
    """神器转换：保留进阶等级与技能，清空鉴定属性。"""
    from native946_role_systems import count, pay, take
    cost = transform_cost(db, cid, item_id, aim_type)
    art = _load_artifact(db, cid, item_id)
    if count(db, cid, cost['item']) < cost['amount']:
        raise ValueError(f'需要{_material_name(cost["item"])}×{cost["amount"]}；转换未执行。')
    gold = db.execute('SELECT gold FROM characters WHERE id=?', (cid,)).fetchone()[0]
    if gold < cost['cash']:
        raise ValueError(f'需要{cost["cash"]}两现金，当前只有{gold}两；转换未执行。')
    take(db, cid, cost['item'], cost['amount'])
    pay(db, cid, cash=cost['cash'])
    from native946_equipment import persist
    aim = cost['aim']
    profile_data = profile(aim, art['level'])
    db.execute('UPDATE inventory SET type=? WHERE id=? AND character_id=?', (int(aim), item_id, cid))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?', (item_id, cid))
    result = stats(aim, art['level'])
    persist(db, cid, item_id, profile_data, result)
    db.execute('UPDATE native_equipment SET durability=? WHERE item_id=?',
               (art['row']['durability'], item_id))
    ensure_skills(db, cid, item_id, art['level'])
    return dict(kind=aim, advance=art['level'], **cost)


# 二级 → 三级升级：2016-01-20 经典版公告「二级神器（+5）加上一定数量的玉祖精华」，
# 数量官方未公布，按本机规则收 玉祖精华 20 + 现金 200000。
UPGRADE_THREE = dict(need={45161: 20}, cash=200000, advance=5,
                     source='2016-01-20 经典版公告（材料种类已证，数量为本机规则）')


def _three_of(db, cid, kind):
    roles = _role_set(kind)
    candidates = [aim for aim in ITEMS if tier(aim) == 3 and _role_set(aim) == roles
                  and _role_matches(db, cid, aim)]
    return sorted(candidates)[0] if candidates else None


def upgrade_to_three(db, cid, item_id):
    from native946_equipment import persist
    from native946_role_systems import count
    art = _load_artifact(db, cid, item_id)
    if tier(art['kind']) != 2:
        raise ValueError('只有二级神器可以升级为三级神器。')
    if art['level'] < UPGRADE_THREE['advance']:
        raise ValueError(f'二级神器进阶+{UPGRADE_THREE["advance"]}后才能升级为三级神器。')
    aim = _three_of(db, cid, art['kind'])
    if aim is None:
        raise ValueError('没有与当前角色匹配的三级神器。')
    recipe = dict(need=UPGRADE_THREE['need'], cash=UPGRADE_THREE['cash'])
    _check_recipe(db, cid, recipe)
    _take_recipe(db, cid, recipe)
    profile_data = profile(aim, art['level'])
    db.execute('UPDATE inventory SET type=? WHERE id=? AND character_id=?', (int(aim), item_id, cid))
    db.execute('DELETE FROM native_equipment WHERE item_id=? AND character_id=?', (item_id, cid))
    persist(db, cid, item_id, profile_data, stats(aim, art['level']))
    return dict(kind=aim, advance=art['level'])



def active_skill(db, cid):
    """当前穿戴的神器上激活的技能（供战斗快照读取；未穿戴或未激活返回 None）。"""
    import sqlite3
    from native946_inventory import active_page
    page = active_page(db, cid)
    row = db.execute('SELECT e.item_id,e.properties,i.type FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id '
                     'WHERE e.character_id=? AND i.page=? AND i.slot=23', (cid, page)).fetchone()
    if row is None:
        return None
    kind = str(row['type'])
    if kind not in ITEMS:
        return None
    level = advance_of(kind, json.loads(row['properties'] or '{}'))
    if not initial_skill_unlocked(level):
        return None
    try:
        rows = skill_rows(db, row['item_id'])
        state = db.execute('SELECT active_slot FROM native_jueshi_state WHERE item_id=?',
                           (row['item_id'],)).fetchone()
    except sqlite3.OperationalError:
        # 热更后新表尚未建好时按「未激活」处理，不能影响战斗快照。
        return None
    if not rows:
        return None
    active_slot = int(state['active_slot']) if state else 0
    active = next((row for row in rows if int(row['slot']) == active_slot), rows[0])
    return dict(skill=int(active['skill_id']), grade=int(active['grade']), level=level)


def equipped_skills(db, cid):
    """当前装备页 23 槽绝世神器上的全部神器技能（战斗按技能描述生效用）。

    返回 [{skill, grade, slot}, ...]；未穿戴或未解锁返回 []。
    与 active_skill 的区别：active_skill 只取「激活的那一个」供技能页三格/详情显示，
    而战斗里以玩家装备的绝世神器为准——神器上有哪些技能，就按每个技能的描述
    各自生效（主动可释放、被动自动生效），不依赖「激活」这一个状态。
    """
    import sqlite3
    from native946_inventory import active_page
    page = active_page(db, cid)
    row = db.execute('SELECT e.item_id,e.properties,i.type FROM native_equipment e '
                     'JOIN inventory i ON i.id=e.item_id '
                     'WHERE e.character_id=? AND i.page=? AND i.slot=23', (cid, page)).fetchone()
    if row is None:
        return []
    kind = str(row['type'])
    if kind not in ITEMS:
        return []
    level = advance_of(kind, json.loads(row['properties'] or '{}'))
    if not initial_skill_unlocked(level):
        return []
    try:
        rows = skill_rows(db, row['item_id'])
    except sqlite3.OperationalError:
        return []
    return [dict(skill=int(r['skill_id']), grade=int(r['grade']), slot=int(r['slot']))
            for r in rows]


def war_skills(db, cid):
    """2171 战斗开始指令第 10 项 weapon2_skills（weapon2_skill 表：{id, desc}）。

    下发当前装备绝世神器上的「全部主动技能」（ACTIVE 表内）：客户端把列表里的每个
    技能画成战斗指令面板「神器」行的可点图标，玩家怨气足够即可点放，不再要求
    「先激活这一个」。被动技能（培元/固本）不进面板，由 jueshi_effects 的
    prepare/round_begin 按技能描述自动施加数值。
    """
    from native946_jueshi_effects import ACTIVE as CASTABLE
    seen, result = set(), []
    for row in equipped_skills(db, cid):
        skill_id = int(row['skill'])
        if skill_id not in CASTABLE or skill_id in seen:
            continue
        seen.add(skill_id)
        grade = int(row['grade'])
        name = _native_skill(skill_id).get('name') or '神器技能'
        text = _skill_text(skill_id, grade) or f'{name} {grade}级'
        result.append(dict(id=skill_id, desc=text))
    return result


def _bag_room(db, cid, kind, amount=1):
    """已打开背包页能否再放下 amount 个该物品（同类型未满栈优先）。"""
    from native946_mall_bags import pages
    from native946_progression import DATA as ITEM_DATA
    limit = int(ITEM_DATA['items'][str(kind)]['max_stack'])
    opened = pages(db, cid)
    rows = db.execute('SELECT page,slot,type,amount FROM inventory WHERE character_id=?',
                      (cid,)).fetchall()
    room = sum(min(limit - row['amount'], amount) for row in rows
               if row['type'] == kind and row['page'] in opened and row['amount'] < limit)
    if room >= amount:
        return True
    occupied = {(row['page'], row['slot']) for row in rows}
    return any((page, slot) not in occupied for page in opened for slot in range(1, 25))


def _give_stack(db, cid, kind, amount=1):
    """把可叠加物品放进已打开的背包页：先并入同类型未满栈，再占用空格。"""
    from native946_mall_bags import pages
    from native946_progression import DATA as ITEM_DATA
    kind = int(kind)
    limit = int(ITEM_DATA['items'][str(kind)]['max_stack'])
    opened = pages(db, cid)
    for row in db.execute('SELECT id,page,amount FROM inventory WHERE character_id=? AND type=? '
                          'ORDER BY page,slot', (cid, kind)).fetchall():
        if row['page'] not in opened or row['amount'] >= limit:
            continue
        used = min(limit - row['amount'], amount)
        db.execute('UPDATE inventory SET amount=amount+? WHERE id=?', (used, row['id']))
        amount -= used
        if not amount:
            return
    occupied = {(row['page'], row['slot']) for row in db.execute(
        'SELECT page,slot FROM inventory WHERE character_id=?', (cid,))}
    for page in opened:
        for slot in range(1, 25):
            if (page, slot) in occupied:
                continue
            used = min(limit, amount)
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                       (cid, kind, page, slot, used))
            amount -= used
            if not amount:
                return
    raise ValueError('背包已满，无法获得秘籍。')


def combine_scrolls(db, cid, manual):
    """残卷（一）～（五）各 1 张 + 现金 100000 → 一本完整秘籍（946 0x008A2C0E + 官方截图）。

    缺任何一张或现金不足都直接报错，已持有的残卷与现金保持原状。
    """
    from native946_role_systems import count, pay, take
    manual = int(manual)
    scrolls = MANUALS.get(manual)
    if not scrolls:
        raise ValueError(f'没有这种神器秘籍。{MANUAL_GAPS.get(manual, "")}')
    missing = [scroll for scroll in scrolls if count(db, cid, scroll) < 1]
    if missing:
        names = '、'.join(_material_name(scroll) for scroll in missing)
        raise ValueError(f'缺少{names}；需集齐残卷（一）至（五）才能合成秘籍。')
    if not _bag_room(db, cid, manual):
        raise ValueError('背包已满，无法获得秘籍；残卷未消耗。')
    cash = int(MANUAL_MERGE['cash'])
    gold = db.execute('SELECT gold FROM characters WHERE id=?', (cid,)).fetchone()[0]
    if gold < cash:
        raise ValueError(f'合成秘籍需要{cash}两现金，当前只有{gold}两；残卷未消耗。')
    for scroll in scrolls:
        take(db, cid, scroll, 1)
    pay(db, cid, cash=cash)
    _give_stack(db, cid, manual, 1)
    return manual


# ---------------------------------------------------------------- 客户端协议入口
# 946 客户端「绝世神器」面板发 s_weapon2_merge_query(2537) / s_weapon2_merge(2536) /
# s_weapon2_list(2535) / s_weapon2_upgrade_query(2543) / s_weapon2_upgrade(2542)，
# 服务端回 c_weapon2_merge_ui(2528) / c_weapon2_list(2527) / c_weapon2_upgrade_ui(2531)。
# 回包字段布局取自 bin_script.wdf 里的 pto 定义（见 analysis/jueshi-craft-20261218/查证记录.md）。
NPC = (2001, 6859)          # 长安·罗炎（神器试炼使者）
LOCAL_NOTE = ('绝世神器（本机入口）：按现行客户端截图与官方公告的配方结算，'
              '材料或现金不足时不扣除，也不会写入任何部分结果。')

MERGE_UI = 2528
WEAPON_LIST = 2527
UPGRADE_UI = 2531
CHECKUP_UI = 2526


def _checkup_ui():
    """2526 鉴定页：c_weapon2_checkup_ui = type_list[2] + namount_list[2]。

    946 pto 0x00130BAF 的结构是 `{type_list,number,2}`、`{namount_list,number,2}`：
    定长数组在客户端**不带数量前缀**（与 2528 need_type[2] 同法）。之前按动态数组
    多写了一个 count，客户端把第一个数量当元素读，第二个数量首字节越界，
    日志报 `c_weapon2_checkup_ui ... data_t->len > 0 && data_t->len < 6`，
    整包被丢弃，两个图鉴格全空（2026-12-19 12:45:59 实机）。
    """
    from native946_codec import packet
    types = list(APPRAISE['materials'])
    return packet(CHECKUP_UI, [('fixed_array', 'number', 2), ('fixed_array', 'number', 2)],
                  [types, [1] * len(types)])


def _merge_ui(game, kind):
    """2528 合成页：show_formula(结果类型, 材料类型×2, 需求数量×2, 现金)。

    字段来自 bin_script.wdf 的 pto `c_weapon2_merge_ui`：
    equip_type:number、need_type:number[2]、need_amount:number[2]、need_cash:number。
    结果神器的名称与等级由客户端按类型本地取表，服务端只给配方。

    两个材料格都必须带类型：客户端 0x00894F88 的 show_formula 只有在
    need_type[i] 非 0 时才设置该格的 meet，而「确认合成」的点击回调要求
    item_amount1/2.meet 都为真，否则直接 return、连 s_weapon2_merge 都不发
    （2026-12-18 实机：一级配方只给一格时点击无任何反应，客户端日志也没有请求）。
    一级配方已是真两种材料（铸灵神石 46199 + 玉祖精华 45161），两格天然都置真；
    只有二级这类单材料配方仍需把第二格补成同材料、需求 0。
    """
    from native946_codec import packet
    types = ['number', ('fixed_array', 'number', 2), ('fixed_array', 'number', 2), 'number']
    recipe = SYNTHESIS.get(tier(kind)) if str(kind) in ITEMS else None
    materials = []
    amounts = []
    if recipe:
        rule = recipe.get('artifact')
        if rule:
            # 二级/三级：第一格是前一级 5 星神器（客户端 is_equip 识别后开放装备选择器），
            # 第二格是四象灵魄；产物与现金同 2528 原字段。
            # 第一格类型发玩家实际持有的、可装备的 5 星神器 type：客户端装备选择器
            # ITEM_D:get_item_id_list(need_type[0]) 按 item.type 精确匹配背包物品，
            # 静态代表类型若与玩家持有实例 type 不符会导致「满足条件的无法选择」。
            p = getattr(game, 'progression', None)
            if p is not None:
                with p.transaction(write=False) as db:
                    materials.append(_synthesis_material_type(db, p.cid, kind))
            else:
                materials.append(_material_artifact_type(kind))
            amounts.append(int(rule.get('amount', 1)))
        for material, amount in recipe['need'].items():
            if len(materials) >= 2:
                break
            materials.append(int(material))
            amounts.append(int(amount))
    while len(materials) < 2:
        materials.append(materials[0] if materials else 0)
        amounts.append(0)
    return packet(MERGE_UI, types, [int(kind), materials, amounts,
                                    int(recipe['cash']) if recipe else 0])


def _merge(game, reader):
    """2536 s_weapon2_merge：equip_type + 第一格选中的物品 id（weapon2_id）。

    客户端 0x00894F88 的确认回调 for_caller('s_weapon2_merge', cur_result, _is_weapon_material and _own_equip_id or 0)：
    第 1 位是合成结果的神器类型；第 2 位是装备选择器选中的背包物品 id。
    二级/三级第一格改为前一级 5 星神器本体，必须由第 2 位传入并在 compose() 校验消耗；
    一级配方第一格是铸灵神石，第 2 位为 0，读掉即可。
    结算复用 compose()；失败抛 ValueError，由 native946_gameplay 转成原生提示且不扣材料。
    """
    from native946_codec import text_notice
    equip_type = reader.integer()
    weapon2_id = _arg_int(reader) if reader.offset < len(reader.data) else 0
    reader.finish()
    p = game.progression
    kind = str(equip_type)
    with p.transaction() as db:
        item_id = compose(db, p.cid, kind, weapon2_id=int(weapon2_id))
        row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item_id,)).fetchone()
        # 回执要能让玩家当场核对「成功」与真实扣除一致：给出落点与剩余材料。
        from native946_role_systems import count
        left = {material: count(db, p.cid, material)
                for material in SYNTHESIS[tier(kind)]['need']}
    game.last_event = dict(action='jueshi_merge', artifact=kind,
                           weapon2_id=int(weapon2_id or 0))
    stock = '、'.join(f'{_material_name(material)}剩余{amount}' for material, amount in left.items())
    return (*p.sync(), _merge_ui(game, int(equip_type)),
            text_notice(f'合成成功：{ITEMS[kind]["name"]}，已放入物品栏第{row["page"]}页'
                        f'第{row["slot"]}格（未自动装备）；{stock}。'))


def _ability_text(kind, level):
    """进阶前/后能力文本：946 原生表里每项都是 base + step*进阶等级（percent 为百分比）。"""
    row = ATTRS.get(str(kind), {}).get('advance') or {}
    parts = []
    for name, spec in row.items():
        value = spec['base'] + spec['step'] * level
        parts.append('%s+%g%s' % (name, value, '%' if spec.get('percent') else ''))
    return '#r'.join(parts)


def _upgrade_ui(game, item_id):
    """2531 进阶页：show_content(物品id, 进阶等级, 材料类型×2, 需求数量×2, 现金, 说明, 前能力, 后能力)。

    0x008A98D8 常量表已证字段用途：
      - 材料格按 ITEM[类型 id] 取图标与名字，'itemamount' 标签读 .itype/.need 显示「拥有/需要」，
        拥有量由客户端 ITEM_D:get_item_amount 自己算，服务端只给类型 id 与需求数量；
      - 现金直接 string.format('%d', 第5位)，与 HERO_D:get('cash') 比较后红/绿着色；
      - 第7位写给 data1（进阶前神器能力），第8位写给 data2（进阶成功后神器能力）；
      - 「已进阶至最高级」提示与进阶按钮都由 材料类型[1] > 0 决定，没有已核实的配方时给 0。
    """
    from native946_codec import packet
    types = ['number', 'number', ('fixed_array', 'number', 2), ('fixed_array', 'number', 2),
             'number', 'string', 'string', 'string']
    p = getattr(game, 'progression', None)
    if p is None:
        return packet(UPGRADE_UI, types, [item_id, 0, [0, 0], [0, 0], 0, '', '', ''])
    with p.transaction(write=False) as db:
        _require_artifact_bag(db, p.cid, item_id)
        row = db.execute('SELECT i.type,i.amount,e.properties FROM inventory i '
                         'LEFT JOIN native_equipment e ON e.item_id=i.id AND e.character_id=i.character_id '
                         'WHERE i.id=? AND i.character_id=?', (item_id, p.cid)).fetchone()
    kind = str(row['type']) if row else ''
    level = 0
    if row is not None and kind in ITEMS:
        level = advance_of(kind, json.loads(row['properties'] or '{}'))
    cap = ADVANCE_MAX.get(tier(kind), 0) if kind in ITEMS else 0
    # 客户端 0x008A98D8：0.0 < 材料类型[1] 才显示进阶按钮，否则显示「已进阶至最高级」。
    # 因此在未到上限时一律要有材料类型，不能因为某档材料缺证就误报最高级。
    # 逐档配方：进阶到 +level+1 用对应档位材料/现金（用户 2026-12-21 定稿）。
    recipe = advance_recipe(kind, level + 1) if kind in ITEMS and level < cap else None
    needs = list(recipe['need'].items()) if recipe else []
    materials = [int(kind_id) for kind_id, _ in needs][:2]
    amounts = [int(amount) for _, amount in needs][:2]
    while len(materials) < 2:
        materials.append(0)
        amounts.append(0)
    cash = int(recipe['cash']) if recipe else 0
    # 进阶页说明改为用户 2026-12-21 参考图三条（旧版是神器背景故事，玩家无法
    # 从说明里看到进阶规则）。客户端 add_text 直接渲染 #r 换行。
    intro = ('1、每次进阶可提升神器的基础能力；'
             '#r2、每次进阶，当前神器等级对应的神器技能等级上限均可提升2级；'
             '#r3、进阶所需的铸灵神石可在常规玩法“神器试炼”中获得。')
    before = _ability_text(kind, level) if kind in ITEMS else ''
    after = _ability_text(kind, level + 1) if recipe else ''
    return packet(UPGRADE_UI, types,
                  [item_id, level, materials, amounts, cash, intro, before, after])


def _upgrade(game, item_id):
    """2542 s_weapon2_upgrade：实机 payload 只有一个背包物品 id（日志 s_weapon2_upgrade (481)）。

    校验材料与现金 → advance() 结算 → 回一份新的 2531 刷新面板（客户端没有 c_weapon2_upgrade
    这种回包名，服务端→客户端只有 c_weapon2_upgrade_ui）。失败抛 ValueError，由
    native946_gameplay 转成原生提示，材料和现金保持原样。
    """
    from native946_codec import packet, text_notice
    p = game.progression
    with p.transaction() as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        level, _ = advance(db, p.cid, int(item_id))
    game.last_event = dict(action='jueshi_advance', item_id=int(item_id), advance=level)
    # 进阶只改 native_equipment.properties，客户端悬浮仍读上次的说明缓存：
    # 与炼化保存同一套刷新（3757 通知该物品变化 + 791 说明），否则悬浮一直是旧数值。
    # 神器若放在未打开的背包页，791 会因为「不在可见快照」而失败；那种情况只发 3757，
    # 客户端悬浮时会自己重新请求说明。
    packets = [*p.sync(), packet(3757, ['number'], [int(item_id)])]
    try:
        packets.append(p.item_description(int(item_id)))
    except ValueError:
        pass
    return (*packets, _upgrade_ui(game, int(item_id)),
            text_notice(f'进阶成功：当前进阶+{level}。'))


# ---------------------------------------------------------------- 鉴定/技能/分解/转换回包
SKILL_LIST, SKILL_UI = 2529, 2530
CHECKUP_RESULT = 2525
DIS_UI, DIS_UI_OPEN = 2544, 2545
SKILL_ACTIVE, SKILL_MAKE = 2689, 2690
SKILL_MERGE, SKILL_MERGE_CHOOSE = 2726, 2727
# 主技能页（0x008A0692 的 _skill_idx==1）单独走 mainskill 协议：
# 4828 s_weapon2_mainskill_active → 4826 c_weapon2_mainskill_active（dlg_weapon2_choose_main_skill），
# 4829 s_weapon2_mainskill_make → 4827 c_weapon2_mainskill_make（dlg_weapon2_make_main_skill）。
# 4826/4827 的回包结构分别与选择页 0x00892DA3 update(active_id, skill_ids, skill_descs)
# 和打造页 0x0089D209 update(skill_ids, skill_names) 对应，字段布局同 2689/2690。
MAIN_ACTIVE_UI, MAIN_MAKE_UI = 4826, 4827
MAIN_ACTIVE, MAIN_MAKE = 4828, 4829
TRANSFORM_RESULT, TRANSFORM_QUERY_UI = 3822, 3823


def _bytes_packet(mid, *chunks):
    from native946_codec import message_id
    return message_id(mid) + b''.join(chunks)


def skill_display_rows(rows, active_slot):
    """技能页(2529)与悬浮【神器技能】段共用的三格展示顺序。

    [一级固有 slot0, 当前激活技能, 三级固有 slot2]：中间格跟随激活技能
    （打造/更换的技能排在 slot>=3）；激活固定槽(0/2)时回退二级技能位，
    避免与第 1/3 格重复。用户 2026-12-22 确认「1、3 固定、2 中间可换」，
    且背包悬浮的神器技能也要跟随更换而替换（悬浮原来仍显示旧固本）。
    """
    ordered = sorted(rows, key=lambda row: int(row['slot']))
    by_slot = {int(row['slot']): row for row in ordered}
    active = next((row for row in ordered if int(row['slot']) == int(active_slot)), None)
    if active is not None and int(active['slot']) in (0, 2):
        active = by_slot.get(1) or next((row for row in ordered if int(row['slot']) >= 3), None)
    return [by_slot.get(0), active, by_slot.get(2)]


def _skill_list_packet(equip_id, rows, cap, active_slot):
    """2529 = equip_id + 四个定长数组[3]：skill_id、max_grade、grade、skill_status。

    946 pto 0x0013130B 的 arg_list 是五个平级项（不是数组套记录）：
    `equip_id:number`、`skill_list:number[3]`、`max_grade:number[3]`、
    `grade:number[3]`、`skill_status:byte[3]`；客户端 0x008A0692 的
    show_skill_list(self, equip_id, ids, max_grades, grades, statuses) 一一对应。
    定长数组不带数量前缀。客户端 0x008A0692 只有 status>1 的格子可点、且
    才隐藏「请将需要培养技能的绝世神器装备在身上」（status>1 时 set_grey(false)+
    disable(false)，否则置灰并 disable）；因此已领悟槽写 2、空槽写 1，三格全部可见。
    三格语义（用户 2026-12-22 确认）：第 1 格一级固有（slot 0）、第 3 格三级固有
    （slot 2）固定不可更换；中间第 2 格是「可更换的二级技能位」，跟随当前激活技能
    active_slot 对应的技能更换图标/名称/效果（可以是固本，也可以是打造的培元技能，
    打造的培元技能排在 slot>=3）。客户端 0x008A0692 的 make_btn/change_btn 只在
    _skill_idx∈{1,2} 显示、compose_btn 仅 _skill_idx==2 显示，即第 2 格可打造/更换；
    若激活的是固定槽（slot 0/2）技能，中间格回退到二级技能位，避免与第 1/3 格重复。
    战斗生效技能由 active_skill() 按同一 active_slot 读取，保证图标与效果一致。
    """
    from native946_codec import number
    cells = skill_display_rows(rows, active_slot)
    ids = [0, 0, 0]
    maxes = [0, 0, 0]
    grades = [0, 0, 0]
    statuses = [1, 1, 1]
    for index, row in enumerate(cells):
        if row is None:
            continue
        ids[index] = int(row['skill_id'])
        maxes[index] = int(cap)
        grades[index] = int(row['grade'])
        statuses[index] = 2
    return _bytes_packet(SKILL_LIST, number(int(equip_id)),
                         *[number(value) for value in ids],
                         *[number(value) for value in maxes],
                         *[number(value) for value in grades],
                         *[bytes([value]) for value in statuses])


_NATIVE_SKILLS = None


def _native_skill(skill_id):
    """946 技能表原文（native946_role_combat_data.json native_skills，来自 configs 0x011785C6）。"""
    global _NATIVE_SKILLS
    if _NATIVE_SKILLS is None:
        try:
            path = Path(__file__).with_name('native946_role_combat_data.json')
            _NATIVE_SKILLS = json.loads(path.read_text('utf8')).get('native_skills', {})
        except (OSError, ValueError):
            _NATIVE_SKILLS = {}
    return _NATIVE_SKILLS.get(str(int(skill_id)), {})


def _effect_args(skill_id, grade):
    """946 技能表 des 占位符的实参（顺序与原文一致），系数取本机规则表。

    946 原文只给格式（`#G[效果1]#n消耗#G750#n点怨气，在#G%d#n回合内…`），数值由服务端按
    技能公式填。公式官方未公布，这里用 native946_jueshi_effects 里的本机系数，
    保证技能页「当前技能效果 / 升级后效果」和技能选择页都有内容。
    """
    from native946_jueshi_effects import ACTIVE, EFFECTS, _numbers
    grade = max(1, int(grade))
    skill_id = int(skill_id)
    spec = ACTIVE.get(skill_id)
    if spec:
        mode = spec['mode']
        values = _numbers(mode, grade)
        if mode == 'breakfree':
            return [values['rounds'], values['resist'], values['rounds'],
                    values['percent'] / 10.0]
        if mode == 'strike':
            return [values['targets'], values['percent'] / 10.0]
        if mode == 'guard':
            return [values['rounds'], values['targets'], values['reduce'],
                    values['resist'], 0.0]
        if mode == 'dragon':
            return [values['targets'], values['thunder'], values['wind'], 0.0]
        if mode == 'phoenix':
            return [values['targets'], values['thunder'], values['fire'],
                    values['water'], 0.0]
        if mode == 'siphon':
            return [values['targets'], values['damage'], values['heal_targets'],
                    values['heal_percent'] / 10.0]
        if mode == 'blood':
            return [values['targets'], values['rate'] / 10.0, values['targets'],
                    values['rounds'], values['hit'], values['spell']]
        if mode == 'justice':
            return [values['seal_targets'], values['seal_rounds'],
                    values['seal_rate'] / 10.0, values['confuse_targets'],
                    values['confuse_rounds'], values['confuse_rate'] / 10.0]
        if mode == 'venom':
            return [values['targets'], values['rounds'], values['damage']]
        if mode == 'heart':
            return [values['targets'], values['percent'] / 10.0, values['percent'] / 10.0,
                    values['rounds'], values['buff_targets'],
                    values['attack_percent'] / 10.0, 0.0]
        if mode == 'thunder':
            return [values['targets'], values['damage'], values['targets'],
                    values['damage'], 0.0]
        if mode == 'mend':
            return [values['targets'], values['percent'] / 10.0, 100.0]
        if mode == 'witch':
            return [values['targets'], values['damage'], values['targets'], 2,
                    values['damage'], values['damage']]
        return None
    rule = EFFECTS.get(skill_id)
    if not rule:
        return None
    own = rule.get('self') or {}
    guard = rule.get('guardian') or {}
    if skill_id in (2040, 2041, 2042, 2043):
        return list(own.values())[:2]
    if skill_id == 2044:
        return [own['initiative'], guard['initiative']]
    if skill_id == 2045:
        return [own['hpmax'], own['ReFire'], guard['hpmax'], guard['ReFire']]
    if skill_id in (2046, 2048):
        return [own['attack'], own['AttValue'], guard['attack'], guard['AttValue']]
    if skill_id == 2047:
        return [own['hpmax'], own['ReThunder'], guard['hpmax'], guard['ReThunder']]
    if skill_id == 2049:
        return [own['hpmax_percent'] / 100.0, guard['hpmax_percent'] / 100.0]
    if skill_id == 2050:
        return [own['EquipHpRegen'], guard['EquipHpRegen']]
    if skill_id == 2051:
        return [750]      # 946 des「首回合提升%d点怨气」，官服截图 20 级显示 750
    if skill_id == 2052:
        return [own['ReJieti'], own['ReTianya'], guard['ReJieti'], guard['ReTianya']]
    if skill_id == 2053:
        return [own['EquipRePoisonDamage'], own['ReGushu'],
                guard['EquipRePoisonDamage'], guard['ReGushu']]
    return None


def _skill_text(skill_id, grade):
    """技能页「当前技能效果 / 升级后效果」文本。

    946 原生 des 带 %d/%0.2f 占位符（例 2027「…降低%d人受到的物理伤害结果%d点…」），
    官服由服务端按技能公式填数。公式未公布的部分用本机系数补齐，格式与 946 原文一致；
    「您当前的加点方式能带来额外的%0.2f％效果加成」本机没有加点数据，按 0.00％ 显示。
    """
    native = _native_skill(skill_id)
    text = native.get('des') or native.get('war_des') or ''
    if not text:
        return ''
    if not any(token in text for token in ('%d', '%0.2f', '%.')):
        return text
    args = _effect_args(skill_id, grade)
    if args is None:
        return text
    try:
        return text % tuple(args)
    except (TypeError, ValueError):
        return text


def _skill_ui_packet(equip_id, row, cap, free_cnt, advance=0):
    """2530 c_weapon2_skill_ui：14 个字段，顺序按客户端 0x008A0692 show_skill_info。

    `data_format.cpp` 的 unpack 顺序与 show_skill_info(self, equip_id, skill_id, name,
    level, leveltop, cur_exp, need_exp, unused, item_type, item_exp, cur_desc,
    next_desc, promote_item_type, promote_item_amount) 一一对应；
    第 4、5 项是**字符串**（客户端直接 set_text/add_text，例如「18级」「18级（+2）」）。
    之前按数字下发会把第 4 个字节当成字符串长度，导致后续字段整体错位，
    实机报 `unpack protocol error! func=c_weapon2_skill_ui index=10`。
    """
    from native946_codec import number, string_field
    grade = int(row['grade'])
    exp = int(row['exp'])
    base = min(SKILL['cap_after_advance'],
               SKILL['base_cap'] + SKILL['cap_per_advance'] * max(0, int(advance)))
    bonus = max(0, int(cap) - base)
    exp_types = sorted(SKILL_EXP_ITEMS)
    return _bytes_packet(
        SKILL_UI,
        number(int(equip_id)), number(int(row['skill_id'])), string_field(row['name']),
        string_field(f'{grade}级'), string_field(f'{cap}级（+{bonus}）'),
        number(exp), number(skill_exp_next(grade)), number(int(free_cnt)),
        # pto 0xBB03F9E3「第二武器技能列表」：item_type 与 item_exp 是 **4 个定长数字**
        # （item_type:number[4]、item_exp:number[4]），不带数量前缀。
        # 实机 17:05:05 报 `index=9 unpack array error index=2`：
        # 之前这里多写了 1 字节数量 0x04，被当成第 1 个数字读入，数组从第 2 项起错位。
        *[number(value) for value in exp_types],
        *[number(SKILL_EXP_ITEMS[value]) for value in exp_types],
        string_field(_skill_text(row['skill_id'], grade)),
        string_field(_skill_text(row['skill_id'], grade + 1) if grade < int(cap) else ''),
        number(SKILL['dan_item']), number(1))


def _slot_of(row):
    """兼容 sqlite3.Row 与测试里的 dict 行，取技能位下标。"""
    try:
        return int(row['slot'])
    except (IndexError, KeyError):
        return 0


def _skill_make_packet(equip_id, rows, name=None, packet_id=SKILL_MAKE):
    """2690 c_weapon2_skill_make：pto 0x5714DC00「第二武器技能打造」。

    字段是 `skill_id:number[4]` + `skill_name:string[4]`（两个定长 4 元数组，
    不带数量前缀），不是「4 个技能号 + 1 个名称」。4827 主技能打造面板同布局。
    """
    from native946_codec import number, string_field
    rows = [row for row in rows if _slot_of(row) < SKILL['slots_max']]
    ids = [int(row['skill_id']) for row in rows][:4]
    ids += [0] * (4 - len(ids))
    names = [str(row['name']) for row in rows][:4]
    names += [''] * (4 - len(names))
    return _bytes_packet(packet_id, *[number(value) for value in ids],
                         *[string_field(value) for value in names])


def _skill_active_packet(active_id, rows, desc=None, packet_id=SKILL_ACTIVE):
    """2689 c_weapon2_skill_active：pto 0x7EDDE4B2「第二武器技能激活」。

    字段是 `active_id:number` + `skill_id:number[4]` + `skill_desc:string[4]`
    （两个定长 4 元数组，不带数量前缀）。第 3 组是技能描述，选择页「所选技能描述」
    直接显示它，之前填的是技能名，所以点更换看不到换过的技能效果。4826 主技能选择页同布局。
    """
    from native946_codec import number, string_field
    rows = [row for row in rows if _slot_of(row) < SKILL['slots_max']]
    ids = [int(row['skill_id']) for row in rows][:4]
    ids += [0] * (4 - len(ids))
    descs = []
    for row in rows[:4]:
        try:
            grade = int(row['grade'] or 0)
        except (IndexError, KeyError):
            grade = 0
        descs.append(_skill_text(row['skill_id'], max(1, grade)))
    descs += [''] * (4 - len(descs))
    return _bytes_packet(packet_id, number(int(active_id)),
                         *[number(value) for value in ids],
                         *[string_field(value) for value in descs])


def _skill_merge_choose_packet(manual, need_cash=0):
    """2727 c_weapon2_skill_merge_choose：pto 0x2115FA89「第二武器技能合成」。

    字段是 `item_type:number` + `item_list:number[5]`（定长 5 元数组，不带数量前缀）
    + `need_cash:number`；之前多写 1 字节数量、少补 1 个空位会让残卷窗口错位。
    """
    from native946_codec import number
    scrolls = [int(value) for value in MANUALS.get(int(manual), [])[:5]]
    scrolls += [0] * (5 - len(scrolls))
    return _bytes_packet(SKILL_MERGE_CHOOSE, number(int(manual)),
                         *[number(value) for value in scrolls], number(int(need_cash)))


def _skill_merge_packet(items):
    from native946_codec import number
    # 2726 item_list 是 0.0 动态数组：数量前缀是**原始 1 字节**（同 2527），不是变长数字。
    return _bytes_packet(SKILL_MERGE, bytes([len(items)]),
                         *[number(int(value)) for value in items])


def _dis_packet(equip_id, returns=None):
    from native946_codec import number
    items = list((returns or {}).items())
    # 2544 type_list / amount_list 都是 0.0 动态数组，数量前缀为原始 1 字节。
    return _bytes_packet(DIS_UI, number(int(equip_id)), bytes([len(items)]),
                         *[number(int(kind)) for kind, _ in items], bytes([len(items)]),
                         *[number(int(amount)) for _, amount in items])


def _checkup_result(item_id, material, result):
    from native946_codec import number, string_field
    return _bytes_packet(CHECKUP_RESULT, number(int(item_id)), number(int(material)),
                         number(1), string_field(appraisal_text(result['before'],
                                                               result.get('before_grades'))),
                         string_field(appraisal_text(result['after'], result.get('grades'))))


def _artifact_bag_pages(db, cid):
    """绝世神器认可的「玩家背包」页：装备页 + 已开启的普通背包页，仓库页（STORAGE_PAGE）排除。"""
    from native946_inventory import EQUIP_PAGES
    from native946_mall_bags import pages as bag_pages
    from native946_npc_services import STORAGE_PAGE
    return (set(EQUIP_PAGES) | set(bag_pages(db, cid, True))) - {STORAGE_PAGE}


# 兼容旧名（技能页曾独立定义这两个函数，现统一为全绝世神器面板共用）
_skill_bag_pages = _artifact_bag_pages


def _require_artifact_bag(db, cid, item_id):
    """绝世神器所有面板读写只认背包/装备页里的神器，仓库里的神器一律不读取。"""
    pages = _artifact_bag_pages(db, cid)
    row = db.execute('SELECT page FROM inventory WHERE id=? AND character_id=?',
                     (int(item_id), cid)).fetchone()
    if row is None or int(row['page']) not in pages:
        raise ValueError('仓库里的绝世神器不参与神器操作，请先把神器放入背包。')


_require_skill_bag = _require_artifact_bag


def _owned_bag(db, cid):
    """只返回玩家背包（装备页 + 普通背包页，排除仓库页）里的绝世神器实例。"""
    pages = _artifact_bag_pages(db, cid)
    return [row for row in _owned(db, cid) if int(row['page']) in pages]


def _skill_target(db, cid):
    # 技能页只读「玩家背包里已领悟神器技能的神器」：
    # 优先当前装备页 23 号槽，但该槽若是 advance=0 尚未开启技能的过渡神器，
    # 不能让技能页停在这件上（玩家背包里真正有技能的苍雪凝会被跳过，
    # 表现为「背包里的绝世神器技能总是读取不到相关数据」）；此时回退到背包里
    # 已领悟技能（advance >= unlock_advance）的神器。存在仓库的不读取。
    from native946_inventory import active_page
    pages = _artifact_bag_pages(db, cid)
    page = active_page(db, cid)
    equipped = db.execute('SELECT e.item_id,e.properties,i.type FROM native_equipment e '
                          'JOIN inventory i ON i.id=e.item_id '
                          'WHERE e.character_id=? AND i.page=? AND i.slot=23',
                          (cid, page)).fetchone()
    if (equipped is not None and str(equipped['type']) in ITEMS and page in pages
            and advance_of(str(equipped['type']),
                           json.loads(equipped['properties'] or '{}')) >= SKILL['unlock_advance']):
        return equipped['item_id']
    rows = _owned_bag(db, cid)
    if not rows:
        raise ValueError('背包里没有绝世神器。')
    advanced = [row for row in rows if row['advance'] >= SKILL['unlock_advance']]
    return (advanced or rows)[0]['item_id']


def _free_train_left(db, item_id):
    state = db.execute('SELECT * FROM native_jueshi_state WHERE item_id=?', (item_id,)).fetchone()
    if state is None or state['train_date'] != date.today().isoformat():
        return FREE_TRAIN_PER_DAY
    return max(0, FREE_TRAIN_PER_DAY - int(state['train_free'] or 0))


def _skill_list_sent(game, equip_id, rows, cap, active_slot):
    """发 2529 前在连接上记录「客户端将自动点 skill1 发 2541」契约。

    客户端 0x008A0692 的 set_skill_list（2529）末尾自动点 skill1 发 s_weapon2_skill_query
    (2541) 带三格第 0 格技能号：这条自动查询要重定向到激活技能（2026-12-22 rev42）；
    而玩家手动点任意一格要显示该格自己的技能（用户 2026-12-22 11:18 反馈
    「点三个图标都显示一个技能」）。以 game 连接对象记录最近一次 2529 的
    equip_id + 第 0 格技能号，2541 里第一条匹配的视为自动查询，其余按点击显示。
    """
    slot0 = 0
    try:
        ordered = sorted(rows, key=lambda row: int(row['slot']))
        slot0 = int(ordered[0]['skill_id']) if ordered else 0
    except Exception:
        slot0 = 0
    game.__dict__['_jueshi_auto_query'] = (int(equip_id), slot0)
    return _skill_list_packet(equip_id, rows, cap, active_slot)


def _skill_ui_for(game, item_id, notice=None):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction(write=False) as db:
        target = int(item_id) if item_id else _skill_target(db, p.cid)
        _require_skill_bag(db, p.cid, target)
        view = skill_view(db, p.cid, target)
        rows = view['rows']
        active = view['active']
        free = _free_train_left(db, target)
        packet_ui = _skill_ui_packet(target, active, view['cap'], free, view['art']['level'])
        packet_list = _skill_list_sent(game, target, rows, view['cap'], view['state']['active_slot'])
    packets = [packet_list, packet_ui, *p.sync()]
    if notice:
        packets.append(text_notice(notice))
    return tuple(packets)


def _dis_query(game, item_id):
    p = game.progression
    with p.transaction(write=False) as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        art, returns = dissolve_returns(db, p.cid, int(item_id))
    return _dis_packet(int(item_id), returns)


def _dis(game, item_id):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        returns = dissolve(db, p.cid, int(item_id))
    game.last_event = dict(action='jueshi_dissolve', item_id=int(item_id), returns=returns)
    text = '、'.join(f'{_material_name(kind)}×{amount}' for kind, amount in returns.items())
    return (_bytes_packet(DIS_UI_OPEN), _dis_packet(int(item_id), {}), *p.sync(),
            text_notice(f'神器已分解，获得：{text}。'))


def _transform_query(game, aim, item_id):
    from native946_codec import number
    p = game.progression
    with p.transaction(write=False) as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        cost = transform_cost(db, p.cid, int(item_id), aim)
    return _bytes_packet(TRANSFORM_QUERY_UI, number(int(aim)), number(int(item_id)),
                         number(cost['item']), number(cost['amount']), number(cost['cash']))


def _transform_save(game, aim, item_id):
    from native946_codec import packet, text_notice
    p = game.progression
    with p.transaction() as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        result = transform(db, p.cid, int(item_id), aim)
    game.last_event = dict(action='jueshi_transform', item_id=int(item_id), aim=result['kind'])
    packets = [_bytes_packet(TRANSFORM_RESULT), *p.sync(),
               packet(3757, ['number'], [int(item_id)])]
    try:
        packets.append(p.item_description(int(item_id)))
    except ValueError:
        pass
    packets.append(text_notice(f'转换完成：{ITEMS[result["kind"]]["name"]}，'
                               '进阶等级与技能保留，鉴定属性已清空。'))
    return tuple(packets)


def receive(game, mid, reader):
    """绝世神器面板的请求入口（合成页、进阶页）。

    有的调用路径在进 _receive 前已经吃掉帧头，有的没有；只在 offset=0 且确实是本帧帧头时才跳。
    """
    from native946_codec import packet
    raw = bytes(reader.data)
    if reader.offset == 0 and raw[:1] == b'\x00' and len(raw) >= 3 \
            and int.from_bytes(raw[1:3], 'little') == mid:
        reader.take(3)
    elif reader.offset == 0 and raw and raw[0] == mid:
        reader.take(1)
    if mid == 2537:
        kind = reader.integer()
        reader.finish()
        return _merge_ui(game, int(kind))
    if mid == 2536:
        return _merge(game, reader)
    if mid == 2535:
        # 客户端 0x014E2916 sub#53：c_weapon2_list → dlg_weapon2_upgrade.panel.set_equip_list(list)，
        # 随后 show_list 用 ITEM:get(list[i]) 取 .type/.shape，即 list 是「背包物品 id」数组。
        reader.finish()
        ids = []
        p = getattr(game, 'progression', None)
        if p is not None:
            from native946_inventory import EQUIP_PAGES
            with p.transaction(write=False) as db:
                # 进阶列表只认玩家背包里的神器：装在装备页（1/3/4 的 23 号槽）的实例会被
                # 客户端过滤掉，实机表现为列表空白并提示「您的物品栏中没有可进阶的神器」；
                # 存在仓库（STORAGE_PAGE=20）里的不读取（用户 2026-12-22 要求）。
                pages = _artifact_bag_pages(db, p.cid) - set(EQUIP_PAGES)
                ids = [int(row['item_id']) for row in _owned(db, p.cid)
                       if int(row['page']) in pages]
        return packet(WEAPON_LIST, [('array', 'number')], [ids])
    if mid == 2543:
        # 客户端 0x008A98D8：选中列表项后发 s_weapon2_upgrade_query(2543)，
        # 实机 payload 00ef09 04e101 → 一个整数 481（背包物品 id，与 2527 列表元素同义）。
        item_id = reader.integer()
        reader.finish()
        return _upgrade_ui(game, int(item_id))
    if mid == 2534:
        # 打开鉴定页时客户端发 s_weapon2_checkup_query(2534)，payload 为空。
        reader.finish()
        return _checkup_ui()
    if mid == 2532:
        # s_weapon2_checkup(equip_id, item_type)：实机帧 04e6010200 = (486, 0)。
        return _checkup(game, reader)
    if mid == 2533:
        # 鉴定结果面板「使用新属性/保留原属性」：s_weapon2_checkup_choose(equip_id, choice)。
        item_id = reader.integer()
        choice = _arg_int(reader) if reader.offset < len(reader.data) else 0
        reader.finish()
        return _appraise_choose(game, int(item_id), int(choice))
    if mid == 2542:
        # 实机日志 19:24:22 s_weapon2_upgrade (481)：进阶按钮只带物品 id。
        item_id = reader.integer()
        reader.finish()
        return _upgrade(game, int(item_id))
    if mid == 2540:
        # 技能页打开时发 s_weapon2_skill_list_query(2540)，无参数。
        reader.finish()
        return _skill_list_reply(game)
    if mid == 2541:
        # 点技能格发 s_weapon2_skill_query(2541)：装备物品 id + 技能号。
        item_id = reader.integer()
        skill_id = reader.integer() if reader.offset < len(reader.data) else 0
        reader.finish()
        return _skill_query(game, int(item_id), int(skill_id))
    if mid == 2539:
        # pto 0x8E7FB700「第二武器技能」：equip_id:number, skill_id:number,
        # op_type:byte, item_type:number。byte 是单字节，不能按 number 变长读。
        item_id = reader.integer()
        skill_id = reader.integer()
        op_type = reader.take(1)[0] if reader.offset < len(reader.data) else 0
        item_type = reader.integer() if reader.offset < len(reader.data) else 0
        reader.finish()
        return _skill_addexp(game, int(item_id), int(skill_id), int(item_type), op_type=int(op_type))
    if mid == 2538:
        # pto 0xF8BF989F「第二武器技能」：equip_id:number, skill_id:number（仙芝洗髓丹提上限）。
        item_id = reader.integer()
        skill_id = reader.integer() if reader.offset < len(reader.data) else 0
        reader.finish()
        return _skill_add_cap(game, int(item_id), int(skill_id))
    if mid == 2694:
        reader.finish()
        return _skill_make_query(game)
    if mid == 2693:
        # 打造面板的「确定」带一本秘籍的物品 id。
        manual = reader.integer()
        reader.finish()
        return _skill_make(game, int(manual))
    if mid == 2692:
        reader.finish()
        return _skill_active_query(game)
    if mid == 2691:
        # s_weapon2_skill_active(技能号, 1)，第二位是 byte。
        skill_id = reader.integer()
        if reader.offset < len(reader.data):
            _arg_int(reader)
        reader.finish()
        return _skill_active(game, int(skill_id))
    if mid == 2729:
        reader.finish()
        return _skill_merge_query(game)
    if mid == 2728:
        return _skill_merge(game, reader)
    if mid == 2547:
        item_id = reader.integer()
        reader.finish()
        return _dis_query(game, int(item_id))
    if mid == 2546:
        item_id = reader.integer()
        reader.finish()
        return _dis(game, int(item_id))
    if mid == 3824:
        aim = reader.integer()
        item_id = reader.integer()
        reader.finish()
        return _transform_query(game, int(aim), int(item_id))
    if mid == 3820:
        aim = reader.integer()
        item_id = reader.integer()
        reader.finish()
        return _transform_save(game, int(aim), int(item_id))
    if mid == 4828:
        # s_weapon2_mainskill_active：单 number 参数（0=主技能页打开，非 0=选中技能号）。
        skill_id = _arg_int(reader) if reader.offset < len(reader.data) else 0
        reader.finish()
        return _mainskill_active(game, int(skill_id))
    if mid == 4829:
        # s_weapon2_mainskill_make：单 number 参数（0=主技能页打开，非 0=所选秘籍物品 id）。
        manual = _arg_int(reader) if reader.offset < len(reader.data) else 0
        reader.finish()
        return _mainskill_make(game, int(manual))
    raise ValueError('这个神器面板请求不可用。')


def _arg_int(reader):
    """读一个整数参数；只剩 1 字节时按 byte 处理（2533 的 choice 等字段是 byte）。"""
    remaining = len(reader.data) - reader.offset
    if remaining == 1:
        return reader.take(1)[0]
    return reader.integer()


def _checkup(game, reader):
    """鉴定结算并回 c_weapon2_checkup_result（2525）。"""
    from native946_codec import packet, text_notice
    item_id = reader.integer()
    item_type = reader.integer() if reader.offset < len(reader.data) else 0
    reader.finish()
    p = game.progression
    with p.transaction() as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        result = appraise(db, p.cid, int(item_id), material=int(item_type))
    game.last_event = dict(action='jueshi_appraise', item_id=int(item_id), grade=result['grade'])
    packets = [*p.sync(), _checkup_result(item_id, item_type, result)]
    packets.append(text_notice(f'鉴定完成：{result["grade"]}，{result["count"]}条；'
                               '请在结果面板选择使用新属性或保留原属性。'))
    return tuple(packets)


def _appraise_choose(game, item_id, choice):
    from native946_codec import packet, text_notice
    p = game.progression
    with p.transaction() as db:
        _require_artifact_bag(db, p.cid, int(item_id))
        result = choose_appraisal(db, p.cid, int(item_id), int(choice))
    game.last_event = dict(action='jueshi_appraise_choose', item_id=int(item_id),
                           applied=result['applied'])
    packets = [*p.sync(), packet(3757, ['number'], [int(item_id)])]
    try:
        packets.append(p.item_description(int(item_id)))
    except ValueError:
        pass
    packets.append(text_notice('已使用新的鉴定属性。' if result['applied']
                               else '已保留原有鉴定属性。'))
    return tuple(packets)


def _skill_list_reply(game):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        try:
            target = _skill_target(db, p.cid)
            view = skill_view(db, p.cid, target)
        except ValueError as error:
            # 没有进阶+1 的神器时不抛给客户端（否则只看到「操作未能执行」）。
            return (_skill_list_packet(0, [], 0, 0), *p.sync(), text_notice(str(error)))
        packet_list = _skill_list_sent(game, target, view['rows'], view['cap'],
                                       view['state']['active_slot'])
    return (packet_list, *p.sync())


def _make_name(db, cid):
    from native946_role_systems import count
    for manual, info in APPRAISE_DATA['manuals'].items():
        if count(db, cid, int(manual)):
            return info['name']
    return ''


def _skill_query(game, item_id, skill_id):
    """2541 s_weapon2_skill_query：面板主展示区（圆形图标/技能名字/当前技能效果）详情。

    区分两种 2541（用户 2026-12-22 11:18 反馈「点三个图标都显示一个技能」）：
    - 服务端刚发过 2529（打开技能页/激活/打造/培养刷新）后，客户端 set_skill_list 末尾
      自动点 skill1 发的第一条 2541（带三格第 0 格技能号）：重定向到当前激活技能
      view['active']，面板默认跟随激活技能，与战斗生效技能（active_skill 按同一
      active_slot 读取、按描述判主动/被动）同源（rev42 契约保持）。
    - 其后的 2541 是玩家手动点击技能格：按点击的技能号显示该格自己的详情。
    连接级契约由 _skill_list_sent 发 2529 时记录、此处消费一次即清除。
    """
    from native946_codec import text_notice
    p = game.progression
    pending = game.__dict__.pop('_jueshi_auto_query', None)
    with p.transaction(write=False) as db:
        _require_skill_bag(db, p.cid, item_id)
        view = skill_view(db, p.cid, item_id)
        rows = view['rows']
        clicked = int(skill_id)
        slot0 = int(rows[0]['skill_id']) if rows else None
        if pending is not None and pending[0] == int(item_id) and clicked == slot0:
            row = view['active']
        else:
            row = next((value for value in rows if int(value['skill_id']) == clicked),
                       view['active'])
        free = _free_train_left(db, item_id)
        packet_ui = _skill_ui_packet(item_id, row, view['cap'], free, view['art']['level'])
    return (packet_ui, *p.sync())


def _skill_addexp(game, item_id, skill_id, item_type, op_type=1):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        _require_skill_bag(db, p.cid, item_id)
        gain = train_skill(db, p.cid, item_id, skill_id, item_type=item_type)
        view = skill_view(db, p.cid, item_id)
        row = _skill_by_id(db, item_id, skill_id)
        free = _free_train_left(db, item_id)
        packet_ui = _skill_ui_packet(item_id, row, view['cap'], free, view['art']['level'])
        packet_list = _skill_list_sent(game, item_id, view['rows'], view['cap'],
                                       view['state']['active_slot'])
    game.last_event = dict(action='jueshi_skill_train', item_id=item_id, skill_id=skill_id,
                           gain=gain['gain'], grade=gain['grade'])
    return (packet_list, packet_ui, *p.sync(),
            text_notice(f'技能经验+{gain["gain"]}，当前{gain["grade"]}级。'))


def _skill_add_cap(game, item_id, skill_id):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        _require_skill_bag(db, p.cid, item_id)
        result = add_skill_cap(db, p.cid, item_id, skill_id)
        view = skill_view(db, p.cid, item_id)
        row = _skill_by_id(db, item_id, skill_id)
        free = _free_train_left(db, item_id)
        packet_ui = _skill_ui_packet(item_id, row, view['cap'], free, view['art']['level'])
    game.last_event = dict(action='jueshi_skill_cap', item_id=item_id, cap=result['cap'])
    return (packet_ui, *p.sync(), text_notice(f'技能等级上限提升至{result["cap"]}级。'))


def _skill_make_query(game):
    p = game.progression
    with p.transaction(write=False) as db:
        target = _skill_target(db, p.cid)
        rows = skill_rows(db, target)
        name = _make_name(db, p.cid)
    return (_skill_make_packet(target, rows, name), *p.sync())


def _skill_make(game, manual):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        target = _skill_target(db, p.cid)
        result = craft_skill(db, p.cid, target, manual)
        view = skill_view(db, p.cid, target)
        packet_list = _skill_list_sent(game, target, view['rows'], view['cap'],
                                       view['state']['active_slot'])
        packet_make = _skill_make_packet(target, view['rows'], _make_name(db, p.cid))
    game.last_event = dict(action='jueshi_skill_make', item_id=target, skill_id=result['skill_id'])
    return (packet_list, packet_make, *p.sync(),
            text_notice(f'打造成功：{result["name"]}。'))


def _skill_active_query(game):
    p = game.progression
    with p.transaction(write=False) as db:
        target = _skill_target(db, p.cid)
        view = skill_view(db, p.cid, target)
        active = view['rows'][min(int(view['state']['active_slot']), len(view['rows']) - 1)]
        ids = sorted({int(row['skill_id']) for row in view['rows']})
        names = '、'.join(row['name'] for row in view['rows'])
    return (_skill_active_packet(active['skill_id'], view['rows'], names), *p.sync())


def _skill_active(game, skill_id):
    from native946_codec import text_notice
    p = game.progression
    with p.transaction() as db:
        target = _skill_target(db, p.cid)
        set_active_skill(db, p.cid, target, skill_id)
        view = skill_view(db, p.cid, target)
        active = next(row for row in view['rows'] if int(row['skill_id']) == skill_id)
        packet_active = _skill_active_packet(skill_id, view['rows'],
                                             '、'.join(row['name'] for row in view['rows']))
        packet_list = _skill_list_sent(game, target, view['rows'], view['cap'],
                                       view['state']['active_slot'])
        # 主技能页的图标/名称/当前效果由 2530 驱动；只回 2529+2689 时主页面
        # 仍停留在旧技能，必须把刚激活的技能详情也刷一次。
        packet_ui = _skill_ui_packet(target, active, view['cap'],
                                     _free_train_left(db, target), view['art']['level'])
    game.last_event = dict(action='jueshi_skill_active', item_id=target, skill_id=skill_id)
    return (packet_list, packet_ui, packet_active, *p.sync(),
            text_notice(f'已激活神器技能：{active["name"]}。'))


def _mainskill_active(game, skill_id):
    """4828 s_weapon2_mainskill_active → 4826 c_weapon2_mainskill_active。

    客户端主技能页 0x008A0692（_skill_idx==1）的「更换/激活」带 0 打开发送；
    选择页 0x00892DA3 的「激活技能」带 self._chosen_skill（技能号）。
    参数 0：只回 4826 选择页数据（当前已激活技能号 + 4 个技能号与描述）；
    有效技能号：set_active_skill 后再回 4826，并补发 2529/2530 刷新主技能页
    图标/名称/效果（问题 2：更换后图标不同步）。
    """
    from native946_codec import text_notice
    p = game.progression
    skill_id = int(skill_id or 0)
    if skill_id <= 0:
        with p.transaction() as db:
            try:
                target = _skill_target(db, p.cid)
                view = skill_view(db, p.cid, target)
                packet_choose = _skill_active_packet(
                    int(view['active']['skill_id']), view['rows'],
                    packet_id=MAIN_ACTIVE_UI)
            except ValueError:
                packet_choose = _skill_active_packet(0, [], packet_id=MAIN_ACTIVE_UI)
        return (packet_choose, *p.sync())
    with p.transaction() as db:
        target = _skill_target(db, p.cid)
        set_active_skill(db, p.cid, target, skill_id)
        view = skill_view(db, p.cid, target)
        active = next(row for row in view['rows'] if int(row['skill_id']) == skill_id)
        packet_choose = _skill_active_packet(
            active['skill_id'], view['rows'], '、'.join(row['name'] for row in view['rows']),
            packet_id=MAIN_ACTIVE_UI)
        packet_list = _skill_list_sent(game, target, view['rows'], view['cap'],
                                       view['state']['active_slot'])
        packet_ui = _skill_ui_packet(target, active, view['cap'],
                                     _free_train_left(db, target), view['art']['level'])
    game.last_event = dict(action='jueshi_skill_active', item_id=target, skill_id=skill_id)
    return (packet_choose, packet_list, packet_ui, *p.sync(),
            text_notice(f'已激活神器技能：{active["name"]}。'))


def _mainskill_make(game, manual):
    """4829 s_weapon2_mainskill_make → 4827 c_weapon2_mainskill_make。

    主技能页「打造」带 0 打开打造面板（0x0089D209）；面板内「确定」带所选秘籍
    物品 id（SKILL_ITEMS 只有 48044 打破顽空）。参数 0 只回 4827 当前 4 个技能；
    有效秘籍 id 走 craft_skill 后再回 4827 + 2529/2530 刷新。
    """
    from native946_codec import text_notice
    p = game.progression
    manual = int(manual or 0)
    if manual <= 0:
        with p.transaction(write=False) as db:
            try:
                target = _skill_target(db, p.cid)
                rows = skill_rows(db, target)
            except ValueError:
                target, rows = 0, []
            packet_make = _skill_make_packet(target, rows, packet_id=MAIN_MAKE_UI)
        return (packet_make, *p.sync())
    with p.transaction() as db:
        target = _skill_target(db, p.cid)
        result = craft_skill(db, p.cid, target, manual)
        view = skill_view(db, p.cid, target)
        row = next((value for value in view['rows']
                    if int(value['skill_id']) == int(result['skill_id'])), view['active'])
        packet_make = _skill_make_packet(target, view['rows'], packet_id=MAIN_MAKE_UI)
        packet_list = _skill_list_sent(game, target, view['rows'], view['cap'],
                                       view['state']['active_slot'])
        packet_ui = _skill_ui_packet(target, row, view['cap'],
                                     _free_train_left(db, target), view['art']['level'])
    game.last_event = dict(action='jueshi_skill_make', item_id=target,
                           skill_id=result['skill_id'])
    return (packet_make, packet_list, packet_ui, *p.sync(),
            text_notice(f'打造成功：{result["name"]}。'))


def _skill_merge_query(game):
    p = game.progression
    with p.transaction(write=False) as db:
        manuals = list(MANUALS)
        packet_choose = _skill_merge_choose_packet(manuals[0], MANUAL_MERGE['cash'])
        packet_list = _skill_merge_packet(manuals)
    return (packet_list, packet_choose, *p.sync())


def _skill_merge(game, reader):
    # pto 0x13a728「第二武器技能合成」：item_type:number, op_type:byte。
    # 客户端在「选择/切换残卷」时也会发这条请求（op_type=0），只有点合成按钮才是 op_type=1；
    # op_type=0 只回合成页数据，不扣残卷也不扣现金（用户 2026-12-19：不许自动合成）。
    from native946_codec import text_notice
    manual = reader.integer()
    op = _arg_int(reader) if reader.offset < len(reader.data) else 0
    reader.finish()
    p = game.progression
    if int(op) <= 0:
        with p.transaction(write=False) as db:
            packet_list = _skill_merge_packet(list(MANUALS))
            packet_choose = _skill_merge_choose_packet(int(manual), MANUAL_MERGE['cash'])
        game.last_event = dict(action='jueshi_skill_merge_preview', manual=int(manual))
        return (packet_list, packet_choose, *p.sync())
    with p.transaction() as db:
        result = combine_scrolls(db, p.cid, manual)
        packet_list = _skill_merge_packet(list(MANUALS))
        packet_choose = _skill_merge_choose_packet(result, MANUAL_MERGE['cash'])
    game.last_event = dict(action='jueshi_skill_merge', manual=result)
    return (packet_list, packet_choose, *p.sync(),
            text_notice(f'残卷合成成功：{_material_name(result)}，消耗现金{MANUAL_MERGE["cash"]}两。'))


def _recipe_summary():
    lines = []
    for level, recipe in SYNTHESIS.items():
        parts = []
        rule = recipe.get('artifact')
        if rule:
            parts.append(f'前一级{rule.get("advance", 5)}星神器×{rule.get("amount", 1)}（合成页第一格选择）')
        parts.extend(f'{_material_name(kind)}×{amount}'
                     for kind, amount in recipe['need'].items())
        parts.append(f'现金 {recipe["cash"]}')
        lines.append(f'{level}级神器合成：' + '、'.join(parts))
    for level in (1, 2, 3):
        for target in range(1, ADVANCE_MAX[level] + 1):
            recipe = ADVANCE_TABLE[(level, target)]
            material = '、'.join(f'{_material_name(kind)}×{amount}' for kind, amount in recipe['need'].items())
            lines.append(f'{level}级神器进阶到+{target}：{material}、现金 {recipe["cash"]}')
    return '#r'.join(lines)


def _artifact_label(kind):
    return f'{ITEMS[str(kind)]["name"]}（{tier(kind)}级）'


def _owned(db, cid):
    """已发放的神器实例：item_id、类型、当前进阶等级、所在装备页。"""
    rows = db.execute('SELECT e.item_id,e.properties,i.type,i.page,i.slot FROM native_equipment e '
                      'JOIN inventory i ON i.id=e.item_id WHERE e.character_id=?', (cid,)).fetchall()
    out = []
    for row in rows:
        kind = str(row['type'])
        if kind not in ITEMS:
            continue
        out.append(dict(item_id=row['item_id'], kind=kind, page=row['page'], slot=row['slot'],
                        advance=advance_of(kind, json.loads(row['properties'] or '{}'))))
    return out


def _show(game, nid, text, choices):
    game.dialog_actions = [value for _, value in choices]
    return game.menu(text, [label for label, _ in choices], nid, speaker=nid)


def menu(game, npc):
    from native946_role_systems import count
    nid = npc['npc_id']
    p = game.progression
    with p.transaction(write=False) as db:
        stock = {kind: count(db, p.cid, kind)
                 for kind in (46199, 45161, 46767, 46200, 46201, 46206)}
    text = (LOCAL_NOTE + f'#r当前持有：铸灵神石 {stock[46199]}、玉祖精华 {stock[45161]}、'
                         f'四象灵魄 {stock[46767]}、神器图鉴·普通 {stock[46200]}、'
                         f'神器图鉴·高级 {stock[46201]}、仙芝洗髓丹 {stock[46206]}。')
    return _show(game, nid, text, [
        ('本机铸造一级神器', dict(kind='jueshi', op='compose1')),
        ('本机铸造二级神器', dict(kind='jueshi', op='compose2')),
        ('本机进阶神器', dict(kind='jueshi', op='advance')),
        ('本机鉴定神器', dict(kind='jueshi', op='appraise')),
        ('本机神器技能', dict(kind='jueshi', op='skill')),
        ('本机升级三级神器', dict(kind='jueshi', op='upgrade3')),
        ('本机分解神器', dict(kind='jueshi', op='dissolve')),
        ('本机转换神器', dict(kind='jueshi', op='transform')),
        ('查看配方', dict(kind='jueshi', op='recipe')),
        ('离开', dict(kind='close_dialogue')),
    ])


def _compose_menu(game, nid, level=1):
    p = game.progression
    with p.transaction(write=False) as db:
        kinds = [kind for kind in ITEMS if tier(kind) == level and _role_matches(db, p.cid, kind)]
    choices = [(_artifact_label(kind), dict(kind='jueshi', op='compose_do', artifact=kind))
               for kind in sorted(kinds)]
    if not choices:
        return _show(game, nid, f'当前角色没有可用的{level}级神器。', [
            ('返回', dict(kind='jueshi', op='menu'))])
    return _show(game, nid, f'选择要铸造的{level}级神器。#r' + _recipe_summary(), [
        *choices, ('返回', dict(kind='jueshi', op='menu'))])


def _advance_menu(game, nid):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = [row for row in _owned_bag(db, p.cid)
                if tier(row['kind']) in ADVANCE
                and row['advance'] < ADVANCE_MAX.get(tier(row['kind']), 0)]
    choices = [(f'{ITEMS[row["kind"]]["name"]}（进阶+{row["advance"]}）',
                dict(kind='jueshi', op='advance_do', item_id=row['item_id'])) for row in rows]
    if not choices:
        return _show(game, nid, '物品栏里没有可进阶的神器；进阶需要先卸下当前装备页的神器。', [
            ('返回', dict(kind='jueshi', op='menu'))])
    return _show(game, nid, '选择要进阶的神器。#r' + _recipe_summary(), [
        *choices, ('返回', dict(kind='jueshi', op='menu'))])


def _appraise_menu(game, nid, item_id=None):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = _owned_bag(db, p.cid)
    if item_id is None:
        choices = [(f'{ITEMS[row["kind"]]["name"]}（{tier(row["kind"])}级，进阶+{row["advance"]}）',
                    dict(kind='jueshi', op='appraise_pick', item_id=row['item_id']))
                   for row in rows]
        if not choices:
            return _show(game, nid, '物品栏里没有可鉴定的绝世神器。', [
                ('返回', dict(kind='jueshi', op='menu'))])
        return _show(game, nid, '选择要鉴定的神器。鉴定可为神器附加2-4条属性，'
                                '品级越高数值上限越高。', [
            *choices, ('返回', dict(kind='jueshi', op='menu'))])
    return _show(game, nid, '选择鉴定方式：#r每日登录免费鉴定（精良/珍品）'
                            '#r神器图鉴·普通（精良/珍品）#r神器图鉴·高级（精良/珍品/无双）', [
        ('每日免费鉴定', dict(kind='jueshi', op='appraise_do', item_id=item_id, material=0)),
        ('使用神器图鉴·普通', dict(kind='jueshi', op='appraise_do', item_id=item_id, material=46200)),
        ('使用神器图鉴·高级', dict(kind='jueshi', op='appraise_do', item_id=item_id, material=46201)),
        ('返回', dict(kind='jueshi', op='appraise')),
    ])


def _skill_menu(game, nid):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = [row for row in _owned_bag(db, p.cid) if row['advance'] >= SKILL['unlock_advance']]
    choices = [(f'{ITEMS[row["kind"]]["name"]}（进阶+{row["advance"]}）',
                dict(kind='jueshi', op='skill_do', item_id=row['item_id'])) for row in rows]
    if not choices:
        return _show(game, nid, '神器进阶+1后才可开启神器技能。', [
            ('返回', dict(kind='jueshi', op='menu'))])
    return _show(game, nid, '选择要培养的神器技能。', [
        *choices, ('返回', dict(kind='jueshi', op='menu'))])


def _skill_detail_menu(game, nid, item_id):
    from native946_role_systems import count
    p = game.progression
    with p.transaction() as db:
        art = _load_artifact(db, p.cid, item_id)
        ensure_skills(db, p.cid, item_id, art['level'])
        view = skill_view(db, p.cid, item_id)
        state = view['state']
        free = _free_train_left(db, item_id)
        manuals = {manual: count(db, p.cid, manual) for manual in MANUALS}
    lines = [f'{row["name"]}：{row["grade"]}级（上限{view["cap"]}级），经验 {row["exp"]}/'
             f'{skill_exp_next(row["grade"])}；洗髓丹已用 {state["dan"]} 颗。'
             for row in view['rows']]
    text = '#r'.join(lines) + f'#r今日无消耗培养剩余 {free} 次。'
    choices = []
    for row in view['rows']:
        choices.append((f'无消耗培养 {row["name"]}',
                        dict(kind='jueshi', op='skill_train_do', item_id=item_id,
                             skill_id=int(row['skill_id']))))
        choices.append((f'仙芝洗髓丹提升 {row["name"]} 上限',
                        dict(kind='jueshi', op='skill_cap_do', item_id=item_id,
                             skill_id=int(row['skill_id']))))
    for manual, amount in manuals.items():
        if amount:
            info = APPRAISE_DATA['manuals'].get(str(manual)) or {}
            choices.append((f'打造 {info.get("name", _material_name(manual))}',
                            dict(kind='jueshi', op='skill_craft_do', item_id=item_id,
                                 manual=manual)))
    choices.append(('返回', dict(kind='jueshi', op='skill')))
    return _show(game, nid, text, choices)


def _upgrade3_menu(game, nid):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = [row for row in _owned_bag(db, p.cid)
                if tier(row['kind']) == 2 and row['advance'] >= UPGRADE_THREE['advance']]
    choices = [(_artifact_label(row['kind']), dict(kind='jueshi', op='upgrade3_do',
                                                   item_id=row['item_id'])) for row in rows]
    if not choices:
        return _show(game, nid, f'没有进阶+{UPGRADE_THREE["advance"]}的二级神器。', [
            ('返回', dict(kind='jueshi', op='menu'))])
    need = '、'.join(f'{_material_name(kind)}×{amount}'
                    for kind, amount in UPGRADE_THREE['need'].items())
    return _show(game, nid, f'二级神器进阶+5可升级为同级三级神器：{need}、现金 '
                            f'{UPGRADE_THREE["cash"]}（数量为本机规则）。', [
        *choices, ('返回', dict(kind='jueshi', op='menu'))])


def _dissolve_menu(game, nid):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = _owned_bag(db, p.cid)
        text = []
        for row in rows:
            _, returns = dissolve_returns(db, p.cid, row['item_id'])
            text.append(_artifact_label(row['kind']) + '：' +
                        '、'.join(f'{_material_name(kind)}×{amount}'
                                  for kind, amount in returns.items()))
    choices = [(_artifact_label(row['kind']), dict(kind='jueshi', op='dissolve_do',
                                                   item_id=row['item_id'])) for row in rows]
    if not choices:
        return _show(game, nid, '物品栏里没有可分解的绝世神器。', [
            ('返回', dict(kind='jueshi', op='menu'))])
    return _show(game, nid, '分解返还（本机规则）：#r' + '#r'.join(text), [
        *choices, ('返回', dict(kind='jueshi', op='menu'))])


def _transform_menu(game, nid, item_id=None):
    p = game.progression
    with p.transaction(write=False) as db:
        rows = [row for row in _owned_bag(db, p.cid) if tier(row['kind']) in (2, 3)]
        if item_id is None:
            choices = [(_artifact_label(row['kind']),
                        dict(kind='jueshi', op='transform_pick', item_id=row['item_id']))
                       for row in rows]
            if not choices:
                return _show(game, nid, '没有可转换的二级/三级神器。', [
                    ('返回', dict(kind='jueshi', op='menu'))])
            return _show(game, nid, '选择要转换的神器。转换保留进阶等级与技能，清空鉴定属性。', [
                *choices, ('返回', dict(kind='jueshi', op='menu'))])
        source = next(row for row in rows if row['item_id'] == item_id)
        aims = [aim for aim in sorted(ITEMS)
                if tier(aim) == tier(source['kind']) and aim != source['kind']
                and _role_matches(db, p.cid, aim)]
        choices = [(f'{_artifact_label(aim)}（类型{aim}）',
                    dict(kind='jueshi', op='transform_do', item_id=item_id, aim=aim))
                   for aim in aims]
    if not choices:
        return _show(game, nid, '没有同级可转换的神器类型。', [
            ('返回', dict(kind='jueshi', op='transform'))])
    return _show(game, nid, f'转换需{_material_name(TRANSFORM["item"])}×{TRANSFORM["amount"]}，'
                            f'现金 {TRANSFORM["cash_same"]}（装备角色不变）或 '
                            f'{TRANSFORM["cash_role"]}（装备角色改变）。', [
        *choices, ('返回', dict(kind='jueshi', op='transform'))])


def execute(game, nid, action):
    """罗炎菜单里的本机神器合成/进阶；结算全部复用 compose()/advance()。"""
    from native946_codec import text_notice
    op = action.get('op')
    if op == 'menu':
        return menu(game, dict(scene_id=NPC[0], npc_id=nid))
    if op == 'recipe':
        return _show(game, nid, _recipe_summary(), [('返回', dict(kind='jueshi', op='menu'))])
    if op == 'compose1':
        return _compose_menu(game, nid)
    if op == 'compose2':
        return _compose_menu(game, nid, 2)
    if op == 'advance':
        return _advance_menu(game, nid)
    if op == 'compose_do':
        kind = str(action['artifact'])
        p = game.progression
        with p.transaction() as db:
            weapon2_id = _auto_material_artifact(db, p.cid, kind)
            item_id = compose(db, p.cid, kind, weapon2_id=weapon2_id)
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item_id,)).fetchone()
        game.last_event = dict(action='jueshi_compose', artifact=kind, item_id=item_id)
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'本机铸造完成：{ITEMS[kind]["name"]}'
                            f'（物品栏第{row["page"]}页第{row["slot"]}格，未自动装备）。'))
    if op == 'advance_do':
        p = game.progression
        with p.transaction(write=False) as db:
            kind = str(db.execute('SELECT type FROM inventory WHERE character_id=? AND id=?',
                                  (p.cid, int(action['item_id']))).fetchone()[0])
        with p.transaction() as db:
            level, _ = advance(db, p.cid, int(action['item_id']))
        game.last_event = dict(action='jueshi_advance', artifact=kind, advance=level)
        # 神器进阶时通常放在未打开的装备页，item_description 会因不在可见快照而报“物品不存在”，
        # 这里只推 sync；客户端下次悬浮/打开装备页时会重新请求 791 拿到新说明。
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'进阶完成：{ITEMS[kind]["name"]} 已进阶+{level}。'))
    if op == 'appraise':
        return _appraise_menu(game, nid)
    if op == 'appraise_pick':
        return _appraise_menu(game, nid, int(action['item_id']))
    if op == 'appraise_do':
        p = game.progression
        with p.transaction() as db:
            result = appraise(db, p.cid, int(action['item_id']), material=int(action.get('material', 0)))
            choose_appraisal(db, p.cid, int(action['item_id']), 1)
        game.last_event = dict(action='jueshi_appraise', item_id=int(action['item_id']),
                               grade=result['grade'])
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'鉴定完成：{result["grade"]}，{result["count"]}条——'
                            + '、'.join(f'{name}+{value:g}' for name, value in result['after'].items())))
    if op == 'skill':
        return _skill_menu(game, nid)
    if op == 'skill_do':
        return _skill_detail_menu(game, nid, int(action['item_id']))
    if op == 'skill_train_do':
        p = game.progression
        with p.transaction() as db:
            gain = train_skill(db, p.cid, int(action['item_id']), int(action['skill_id']))
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'技能经验+{gain["gain"]}，当前{gain["grade"]}级。'))
    if op == 'skill_cap_do':
        p = game.progression
        with p.transaction() as db:
            result = add_skill_cap(db, p.cid, int(action['item_id']), int(action['skill_id']))
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'技能等级上限提升至{result["cap"]}级（洗髓丹已用{result["dan"]}颗）。'))
    if op == 'skill_craft_do':
        p = game.progression
        with p.transaction() as db:
            result = craft_skill(db, p.cid, int(action['item_id']), int(action['manual']))
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'打造成功：{result["name"]}。'))
    if op == 'upgrade3':
        return _upgrade3_menu(game, nid)
    if op == 'upgrade3_do':
        p = game.progression
        with p.transaction() as db:
            result = upgrade_to_three(db, p.cid, int(action['item_id']))
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'升级完成：{ITEMS[result["kind"]]["name"]}（三级神器，'
                            f'保留进阶+{result["advance"]}）。'))
    if op == 'dissolve':
        return _dissolve_menu(game, nid)
    if op == 'dissolve_do':
        p = game.progression
        with p.transaction() as db:
            returns = dissolve(db, p.cid, int(action['item_id']))
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice('分解完成，获得：' + '、'.join(
                    f'{_material_name(kind)}×{amount}' for kind, amount in returns.items())))
    if op == 'transform':
        return _transform_menu(game, nid)
    if op == 'transform_pick':
        return _transform_menu(game, nid, int(action['item_id']))
    if op == 'transform_do':
        p = game.progression
        with p.transaction() as db:
            result = transform(db, p.cid, int(action['item_id']), action['aim'])
        return (game.close_npc_dialogue(), *p.sync(),
                text_notice(f'转换完成：{ITEMS[result["kind"]]["name"]}，进阶等级与技能保留，'
                            '鉴定属性已清空。'))
    raise ValueError('这个选项不可用。')
