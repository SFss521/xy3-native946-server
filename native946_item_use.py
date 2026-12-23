"""807「使用物品」分派之外的道具：装备右键穿戴与其余可右键道具的本地实现。

2026-12-15 排查：客户端脚本 client-946/bin_script.wdf 共 9140 个 chunk，全部常量里
没有「当前不能使用该物品」这句，说明该提示来自服务端 Progression.use_item 的兜底
（它只处理药品）。本机存档 99 种持有道具里有 22 种落到这条兜底，右键一律被拒。
本模块按客户端道具表 desc 的【功能】/【使用方法】补上这些道具的行为：
- 背包里尚未穿戴的实例装备：右键直接穿到对应装备槽；
- 大愿经：真气 +10000，每日 5 个（与客户端 desc 同源）；
- 人参果王：人物经验（客户端只写「大量经验」，本机取 等级×10000）；
- 九千年蟠桃：随机一项已学师门法术 +666 熟练度；
- 灵兽丹：守护经验 +10000（需把使用对象切换为守护）；
- 精选武侯图礼包：按武侯图奖励池随机一本；
- 初级/中级/高级嘉奖礼盒（神器试炼）：开启后按物品表【内含奖励】发放；
- 材料、兑换、召唤、洗髓等需要在专用界面使用的道具：给出准确提示，
  不再统一回「当前不能使用该物品」；
- 叠加消耗品（守护经验丹、大愿经、人参果王、九千年蟠桃）一次使用多个：
  右键且数量>1 时弹原生 1023 数字输入框（c_npc_input / s_npc_input 1033），
  标题与正文按参考图显示为「一键使用」+ 道具图标/红名 + 拥有数量 + 最小/最大；
  选 1~持有量 后单事务结算；回包只发变化的物品/目标，不再全量同步。
"""
import json
from secrets import SystemRandom, randbelow
from time import monotonic

from native946_codec import packet, text_notice

RNG = SystemRandom()

DAYANGJING = 45791
DAYANGJING_ZHENQI = 10000
DAYANGJING_DAILY = 5
GINSENG_KING = 6598
GINSENG_MULTIPLIER = 10000
PEACH_9000 = 6030
PEACH_9000_RANK = 666
GUARDIAN_EXP_PILL = 6023
GUARDIAN_EXP = 10000
WUHOU_BOX = 48025
NEIDAN_BOX = 48135
# 神器试炼嘉奖礼盒：初级/中级/高级，开启后按【内含奖励】发放（native946_field_trials）。
RELIC_BOXES = frozenset({46196, 46197, 46198})
# 支持一次使用多个的叠加消耗品（右键数量>1 时弹 1023 数字输入框）。
QUANTITY_TYPES = frozenset({47606, 47100, 47101, 47102, 6023, 6025,
                            DAYANGJING, GINSENG_KING, PEACH_9000})
GUARDIAN_QUANTITY_TYPES = frozenset({47606, 47100, 47101, 47102, 6023, 6025})

# 客户端道具表 desc 里写明使用场景的道具：给准确提示，避免「不能使用」的误导。
INTERFACE_HINTS = {
    6046: '血玲珑是炼化装备所需的原料，请在炼化界面使用。',
    6106: '和田玉用于升级神兵、合成仙器或重洗普通装备，请在铁匠铺/炼化界面使用。',
    6107: '珊瑚玉用于升级神兵或重洗普通装备，请在铁匠铺/炼化界面使用。',
    6108: '鬼血石用于升级神兵或重洗普通装备，请在铁匠铺/炼化界面使用。',
    6109: '广寒之晶用于升级神兵、打造普通装备或重洗，请在铁匠铺/炼化界面使用。',
    45161: '玉祖精华用于制作圣武、合成仙器、打造或重铸装备，请在铁匠铺/炼化界面使用。',
    6110: '猛兽之力是力量需求型药引，请在作坊打造装备时使用。',
    6111: '鬼魂之怨是根骨需求型药引，请在作坊打造装备时使用。',
    6112: '妖魔之心是敏捷需求型药引，请在作坊打造装备时使用。',
    6113: '仙人之灵是灵性需求型药引，请在作坊打造装备时使用。',
    46207: '繁花锦用于强化时装，请在时装强化界面使用。',
    46208: '玲珑珠花在强化时装时与繁花锦一同使用，请在时装强化界面使用。',
    46546: '炼化图鉴用于神兵、仙器和圣武炼化，请在炼化界面使用。',
    47223: '墨家玉是境装备炼化材料，请交给汤谷的墨陌仟进行炼化。',
    47411: '境·宝石精粹可兑换成境·宝石，请在宝石界面使用。',
    6015: '金柳露需要与守护进行炼气使用（先把使用对象切换为守护）。',
    6035: '龙之骨需要与守护进行炼气使用（先把使用对象切换为守护）。',
    46979: '草还丹需要在守护修抗界面使用。',
    6134: '九彩云龙珠是装备炼化、追加时的价值材料，可在炼化/追加界面使用。',
    8775: '鸿义令可在三界令高级兑换使吕风处兑换奖励。',
    45675: '洗髓心经用于洗髓灵络秘法，请在洗髓界面使用。',
    47630: '武侯秘典要与武侯天演图/鬼谷神启图组合使用，请在化境（守护技能）面板使用。',
    47821: '超级守护魂石用于超级守护境技能重悟，请在化境面板使用。',
    6745: '凤篆天符使用后会在五指山召唤地损星，请在星宿界面使用。',
}

HANDLED = frozenset(INTERFACE_HINTS) | {DAYANGJING, GINSENG_KING, PEACH_9000,
                                        GUARDIAN_EXP_PILL, WUHOU_BOX, NEIDAN_BOX}


def equipment_instance(db, item_id):
    """取物品的装备实例（native_equipment），requirements/properties 转成 dict。"""
    row = db.execute('SELECT * FROM native_equipment WHERE item_id=?', (item_id,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    for key in ('requirements', 'properties'):
        if isinstance(data.get(key), str):
            try:
                data[key] = json.loads(data[key])
            except ValueError:
                data[key] = {}
    return data


def _refresh(game, item_id, message, *, extra_items=(), skills=False):
    # 直接返回包，不走 defer：807 的连接层会对整个请求包一层写事务，
    # 延迟执行的包一旦抛错会把刚提交的道具效果一起回滚。
    # 只发属性 + 本次变化的物品格，避免全量 item_packets + 任务包导致右键卡顿。
    progression = game.progression
    progression._cached_snapshot = None
    packets = [*progression.attribute_packets(),
               *progression.item_packets(item_ids={item_id, *extra_items})]
    if skills:
        packets.extend(progression.skill_packets())
    packets.append(text_notice(message))
    return tuple(packets)


def guardian_use_packets(game, item_id, sid, message=None):
    """807 给守护用道具的精简回包：只更新被用的物品与这只守护，不发全量列表。"""
    progression = game.progression
    packets = (*progression.item_packets(item_ids={item_id}),
               *game.summons.info_packets(sid),
               game.summons.neidan_packet(sid),
               game.summons.stunt_packet(sid))
    if message:
        packets = (*packets, text_notice(message))
    return packets


def _item_name(kind):
    from native946_progression import DATA
    return str(DATA['items'].get(str(kind), {}).get('name') or '道具')


def _wear(game, item_id, instance):
    progression = game.progression
    snapshot = progression.snapshot()
    if item_id in snapshot['equipment']:
        raise ValueError('该装备已经穿在身上。')
    changed = progression.move_item(item_id, snapshot['equipment_page'], int(instance['slot']))
    name = str(instance.get('name') or '')
    return _refresh(game, item_id, ('已穿戴' + name + '。') if name else '已穿戴装备。',
                    extra_items=changed)


def _dayangjing(game, item_id, count=1):
    from native946_inventory_features import consume
    from native946_role_growth import talents
    from native946_role_systems import counter, save, state
    progression = game.progression
    with progression.transaction() as db:
        value = state(db, progression.cid, 'dayangjing', {})
        counter(value, 'uses', DAYANGJING_DAILY, count)
        talent = talents(db, progression.cid)
        talent['zhenqi'] = int(talent.get('zhenqi', 0)) + DAYANGJING_ZHENQI * count
        save(db, progression.cid, 'talent', talent)
        save(db, progression.cid, 'dayangjing', value)
        consume(db, progression.cid, item_id, count)
    return _refresh(game, item_id, '大愿经：真气增加%d。' % (DAYANGJING_ZHENQI * count))


def _ginseng_king(game, item_id, count=1):
    from native946_inventory_features import consume
    progression = game.progression
    with progression.transaction() as db:
        snapshot = progression._snapshot(db)
        gain = int(snapshot['level']) * GINSENG_MULTIPLIER * count
        db.execute('UPDATE characters SET experience=experience+? WHERE id=?', (gain, progression.cid))
        consume(db, progression.cid, item_id, count)
    return _refresh(game, item_id, '人参果王：人物经验增加%d。' % gain)


def _peach(game, item_id, count=1):
    from native946_inventory_features import consume
    from native946_role_battle import profile
    from native946_school import SKILLS, practice_limit
    progression = game.progression
    with progression.transaction() as db:
        snapshot = progression._snapshot(db)
        if snapshot['sanctification']:
            raise ValueError('封圣后九千年蟠桃的丹田之气转换待核，当前无法使用。')
        limit = practice_limit(snapshot)
        ordinary = {skill for spells in SKILLS.values() for skill in spells}
        total_gain = {}
        for _ in range(count):
            rows = dict(db.execute('SELECT skill_id,rank FROM learned_skills WHERE character_id=?',
                                   (progression.cid,)))
            choices = [(skill, rank) for skill, rank in rows.items()
                       if skill in ordinary and rank < limit]
            if not choices:
                raise ValueError('可提升且未满熟练度的师门法术不足，无法使用%d个九千年蟠桃；道具未消耗。' % count)
            skill, rank = RNG.choice(choices)
            gain = min(PEACH_9000_RANK, limit - rank)
            db.execute('UPDATE learned_skills SET rank=rank+? WHERE character_id=? AND skill_id=?',
                       (gain, progression.cid, skill))
            total_gain[skill] = total_gain.get(skill, 0) + gain
        consume(db, progression.cid, item_id, count)
        parts = ['%s熟练度增加%d' % (profile(skill)['name'], gain)
                 for skill, gain in total_gain.items()]
    return _refresh(game, item_id, '九千年蟠桃：' + '；'.join(parts) + '。', skills=True)


def _guardian_exp_pill(game, target, item_id, count=1):
    if target in (0, game.character['id']):
        raise ValueError('请将道具使用对象切换为守护。')
    from native946_inventory_features import consume
    progression = game.progression
    with progression.transaction() as db:
        game.summons._owned(db, target)
        game.summons.add_experience(db, target, GUARDIAN_EXP * count)
        consume(db, progression.cid, item_id, count)
    return guardian_use_packets(game, item_id, target,
                                '灵兽丹：守护经验增加%d。' % (GUARDIAN_EXP * count))


def _give_own(db, progression, kind, count=1):
    """按服务端道具表发放。inventory_features.DATA 只收录部分道具（武侯图不在其中），
    所以这里不借它的 give()，避免「奖励物品定义无效」。返回被改动/新增的物品 id 集合。"""
    from native946_mall_bags import pages
    from native946_progression import DATA
    if str(kind) not in DATA['items']:
        raise ValueError('奖励物品定义无效。')
    touched = set()
    maximum = int(DATA['items'][str(kind)].get('max_stack', 1))
    if maximum > 1:
        row = db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=? '
                         'ORDER BY page,slot', (progression.cid, kind)).fetchone()
        if row and row['amount'] < maximum:
            add = min(count, maximum - row['amount'])
            db.execute('UPDATE inventory SET amount=amount+? WHERE id=?', (add, row['id']))
            touched.add(int(row['id']))
            count -= add
            if not count:
                return touched
    used = {(r['page'], r['slot']) for r in
            db.execute('SELECT page,slot FROM inventory WHERE character_id=?', (progression.cid,))}
    for page in pages(db, progression.cid):
        for slot in range(1, 25):
            if (page, slot) in used:
                continue
            new_id = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                                (progression.cid, kind, page, slot, count)).lastrowid
            touched.add(int(new_id))
            return touched
    raise ValueError('物品存储空间不足，请先整理。')


def _wuhou_box(game, item_id):
    from native946_court_npcs import _fodder_pool
    from native946_inventory_features import consume
    from native946_progression import DATA
    progression = game.progression
    with progression.transaction() as db:
        pool = _fodder_pool()
        if not pool:
            raise ValueError('武侯图奖励池为空。')
        kind = RNG.choice(pool)
        consume(db, progression.cid, item_id)
        touched = _give_own(db, progression, kind, 1)
        name = DATA['items'][str(kind)]['name']
    return _refresh(game, item_id, '精选武侯图礼包：获得%s。' % name, extra_items=touched)


def _neidan_box(game, item_id):
    from native946_inventory_features import consume
    from native946_neidan import ITEM_TYPES, PILL_TYPES
    from native946_progression import DATA
    progression = game.progression
    advanced = [kind for kind, pill in ITEM_TYPES.items() if PILL_TYPES.get(pill) == 2]
    if not advanced:
        raise ValueError('高级内丹道具表为空。')
    with progression.transaction() as db:
        kind = RNG.choice(advanced)
        consume(db, progression.cid, item_id)
        touched = _give_own(db, progression, kind, 1)
        name = DATA['items'][str(kind)]['name']
    return _refresh(game, item_id, '高级守护内丹宝箱：获得%s。' % name, extra_items=touched)


def _relic_box(game, item_id, kind):
    """开启初级/中级/高级嘉奖礼盒：内容照 946 物品表【内含奖励】与窗口脚本。"""
    from native946_field_trials import RELIC_BOX_CONTENTS
    from native946_inventory_features import consume
    from native946_progression import DATA
    progression = game.progression
    with progression.transaction() as db:
        consume(db, progression.cid, item_id)
        touched = set()
        for child, count in RELIC_BOX_CONTENTS[kind].items():
            touched |= _give_own(db, progression, child, count)
        name = DATA['items'][str(kind)]['name']
    return _refresh(game, item_id, '开启%s，获得内含奖励。' % name, extra_items=touched)


def quantity_prompt(game, item, target):
    """叠加消耗品右键且数量>1：返回 1023 数字输入框；不是这类道具返回 None。"""
    if not item:
        return None
    kind = int(item['type'])
    if kind not in QUANTITY_TYPES:
        return None
    amount = int(item.get('amount') or 0)
    if amount <= 1:
        return None
    if kind in GUARDIAN_QUANTITY_TYPES and target in (0, game.character['id']):
        raise ValueError('请将%s的使用对象切换为守护。' % _item_name(kind))
    token = randbelow(1 << 28) + 700_000_000
    game.item_use_quantity_session = dict(
        token=token, item=int(item['id']), kind=kind, target=int(target), amount=amount,
        until=monotonic() + 180, scene=game.character['map_id'], cid=game.progression.cid)
    from native946_progression import DATA
    name = _item_name(kind)
    meta = DATA['items'].get(str(kind), {})
    shape = int(meta.get('shape') or 0)
    icon = '#e%d' % shape if shape else ''
    # 1023 数字输入框在本客户端是唯一能带 token 回传数量的原生窗口；按参考图
    # 把标题、道具图标/红名、拥有数量与最小/最大提示放进正文，尽量减少普通
    # 「请输入数量」的割裂感。
    head = '%s#R%s#n#r拥有数量：%d' % (icon, name, amount)
    if kind in GUARDIAN_QUANTITY_TYPES:
        message = (head + '#r给所选守护增加经验，最小1、最大%d。' % amount)
    else:
        message = (head + '#r最小1、最大%d，请输入1至%d之间的整数。' % (amount, amount))
    return packet(1023, [('array', 'npc_chat'), ('array', 'string'), ('array', 'number'), 'number', 'number'],
                  [[dict(chat_msg=message, speaker=0)], ['一键使用'], [1], token, 0])


def quantity_matches(game, reader):
    session = getattr(game, 'item_use_quantity_session', None)
    if not session:
        return False
    from native946_login import MessageReader
    try:
        probe = MessageReader(reader.data[reader.offset:])
        count = probe.take(1)[0]
        if count > 1:
            return False
        for _ in range(count):
            probe.string()
        token = probe.integer()
        probe.finish()
        return token == session['token']
    except ValueError:
        return False


def quantity_submit(game, reader):
    count = reader.take(1)[0]
    if count not in (0, 1):
        raise ValueError('数量输入格式无效。')
    raw = [reader.string() for _ in range(count)]
    token = reader.integer()
    reader.finish()
    session = getattr(game, 'item_use_quantity_session', None)
    if (not session or token != session['token'] or monotonic() > session['until']
            or session['scene'] != game.character['map_id']
            or session['cid'] != game.progression.cid):
        raise ValueError('数量输入已失效，请重新使用道具。')
    if not raw:
        game.item_use_quantity_session = None
        return packet(1183, ['string'], ['dlg_npc_chat'])
    text = raw[0].decode('gb18030').strip()
    if not text.isdigit() or not 1 <= int(text) <= session['amount']:
        raise ValueError('使用数量需为1至%d之间的整数。' % session['amount'])
    game.item_use_quantity_session = None
    return use_quantity(game, session, int(text))


def use_quantity(game, session, count):
    """按玩家输入的数量单事务结算；回包只含本次变化的物品/守护。"""
    from native946_inventory_locks import require_unlocked
    progression = game.progression
    item_id, kind, target = session['item'], session['kind'], session['target']
    with progression.transaction(write=False) as db:
        row = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',
                         (item_id, progression.cid)).fetchone()
        if row is None or int(row['type']) != kind:
            raise ValueError('道具已变化，请重新使用。')
        if int(row['amount']) < count:
            raise ValueError('使用数量超过当前持有数量（%d个）。' % int(row['amount']))
        require_unlocked(db, progression.cid, item_id)
    if kind == 47606:
        if target in (0, game.character['id']):
            raise ValueError('请将百年元婴丹的使用对象切换为守护。')
        from native946_guardian_lottery import GuardianLottery
        return GuardianLottery(game).use_experience(target, item_id, count)
    if kind in GUARDIAN_QUANTITY_TYPES:
        if target in (0, game.character['id']):
            raise ValueError('请将%s的使用对象切换为守护。' % _item_name(kind))
        game.summons.use_item(target, item_id, count=count)
        from native946_guardian_xp_forge import MATERIAL_XP
        name = _item_name(kind)
        unit = MATERIAL_XP.get(kind)
        message = ('%s已使用%d个，守护获得%d经验。' % (name, count, unit * count)
                   if unit else '%s已使用%d个。' % (name, count))
        return guardian_use_packets(game, item_id, target, message)
    if kind == DAYANGJING:
        return _dayangjing(game, item_id, count)
    if kind == GINSENG_KING:
        return _ginseng_king(game, item_id, count)
    if kind == PEACH_9000:
        return _peach(game, item_id, count)
    raise ValueError('该道具不支持数量选择。')


def dispatch(game, target, item_id):
    """返回要下发的包；None 表示不属于本模块，交回 807 原有兜底。"""
    from native946_progression import DATA
    progression = game.progression
    with progression.transaction(write=False) as db:
        row = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',
                         (item_id, progression.cid)).fetchone()
        if row is None:
            return None
        kind = int(row['type'])
        instance = equipment_instance(db, item_id)
    if instance is not None:
        return _wear(game, item_id, instance)
    if kind in INTERFACE_HINTS:
        raise ValueError(INTERFACE_HINTS[kind])
    if kind == DAYANGJING:
        return _dayangjing(game, item_id)
    if kind == GINSENG_KING:
        return _ginseng_king(game, item_id)
    if kind == PEACH_9000:
        return _peach(game, item_id)
    if kind == GUARDIAN_EXP_PILL:
        return _guardian_exp_pill(game, target, item_id)
    if kind == WUHOU_BOX:
        return _wuhou_box(game, item_id)
    if kind == NEIDAN_BOX:
        return _neidan_box(game, item_id)
    if kind in RELIC_BOXES:
        return _relic_box(game, item_id, kind)
    if kind not in HANDLED:
        desc = str(DATA['items'].get(str(kind), {}).get('desc') or '')
        # 只认「【装备角色】」：药品/材料也写【种类】，用【种类】会把药品误判成装备，
        # 让本该走药品兜底的 4018 佛泪这类道具拿到错误的提示。
        if '【装备角色】' in desc:
            raise ValueError('该装备缺少实例数据，暂时无法穿戴；请从商店或奖励重新获得。')
    return None
