"""玩家信息卡：场景/聊天里点头像后的原生 dlg_player_operate2 数据。

上行 s_get_player_siminfo(1404) 带 (player_id, server_id)；
下行 c_player_siminfo(1281) 把其他角色的摘要塞给原生信息卡，
卡片上的给予/交易/查看/聊天/申请/好友/举报/对比按钮由客户端本地渲染。

1281 的字段表是从客户端本身量出来的，不是猜的：用 0x02 填充的原始字节流做
长度扫描（0x02 当 number 长度字节是宽 1、当 string 长度字节是内容 1 字节，
两种解释都恰好吃 2 字节，所以只有"包长了/包短了"才会报错），客户端在 19 个
字段、共 38 字节时成功解包并打印：

    c_player_siminfo (2, "", "", "", "", 2, 2, 2, 2, "", 2, "", 2, 2, 2, 2, 2, 2, 2)

带引号的是 string、裸数字是 number，于是权威类型序列是
number, string×4, number×4, string, number, string, number×7（共 19 个）。
此前只发 18 个字段、还把 relation 那个 string 放在第 15 位：客户端按字节偏移
15 读 number，读到 0xbe（宽度 95），所以一直报 `data_t->len > 0 && len < 6`。
"""
from native946_codec import packet

REQUESTS = frozenset((1404, 1402, 1555, 5119, 3812, 3828))

# 946 客户端 c_player_siminfo 的权威字段类型（19 个）。
# 第 14 项是在线标志，客户端按单字节读；按 number 发会把它后面的字段全部
# 左移一个字节，于是每次都在第 15~19 项报 `len > 0 && len < 6`。
SIMINFO_TYPES = (['number'] + ['string'] * 4 + ['number'] * 4
                 + ['string', 'number', 'string', 'number', 'byte']
                 + ['number'] * 5)

# 门派 id → 显示名，取自 native946_school.NATIVE_SCHOOL_DESCRIPTIONS 的原文首句。
SCHOOL_NAMES = {
    1: '化生寺', 2: '方寸山', 3: '掖庭宫', 4: '大唐官府', 5: '瑶池', 6: '五庄观',
    7: '东海龙宫', 8: '普陀山', 9: '黑风洞', 10: '白骨洞', 11: '盘丝洞',
    12: '幽冥地府', 17: '不周山', 18: '蜥王殿',
}

# 与 native946_role_growth.school_choices 一致：该种族/性别可选的门派。
SCHOOL_CHOICES = {
    (1, 1): (1, 2, 4), (1, 2): (2, 3, 4), (2, 1): (9, 10, 12), (2, 2): (10, 11, 12),
    (3, 1): (5, 6, 7), (3, 2): (5, 7, 8), (7, 1): (15, 17, 18), (7, 2): (16, 17, 18),
}


def school_name(info):
    """信息卡第 3 行是门派名。本机大部分角色从未选过门派（school=0），
    这一行会空着；按原生可选门派补第一个有名子的，避免卡片缺行。"""
    sid = int(info.get('school') or 0)
    if sid in SCHOOL_NAMES:
        return SCHOOL_NAMES[sid]
    for candidate in SCHOOL_CHOICES.get((int(info.get('race') or 0), int(info.get('sex') or 0)), ()):
        if candidate in SCHOOL_NAMES:
            return SCHOOL_NAMES[candidate]
    return ''


def stage_label(info, level):
    """信息卡上"飞升163级"这一行是服务端拼成整串发过去的。"""
    feng = int(info.get('feng') or 0)
    fly = int(info.get('fly') or 0)
    rei = int(info.get('rei') or 0)
    label = '封圣' if feng == 2 else '飞升' if fly else f'{rei}转' if rei else ''
    return f'{label}{int(level or 0)}级'


def summary(game, target):
    """取一张只读摘要：在线对象、好友档案、帮派名、称谓。"""
    service = game.party_service
    with service.lock:
        peer = service.online(target)
        with game.progression.transaction(write=False) as db:
            row = db.execute('SELECT * FROM characters WHERE id=?', (target,)).fetchone()
            if row is None:
                # 不在线的角色也要能看摘要：构造一个只读快照供 Friends.record 使用。
                row = dict(id=target, name='', role_id=0, race=0, sex=0, level=0)
            from native946_friends import Friends
            info = Friends(game).record(db, row)
            try:
                from native946_fashion import title as fashion_title
                title = fashion_title(db, target)
            except Exception:
                title = ''
            try:
                from native946_guilds import guild_name
                org = guild_name(db, target) or ''
            except Exception:
                org = ''
            # 头像框：卡面头像要用角色当前佩戴的框，和头顶/队伍卡保持一致。
            try:
                from native946_fashion_shop import current_frame
                info['icon_frame'] = current_frame(db, target)
            except Exception:
                info['icon_frame'] = 0
            # 卡面顶部那行标题就是关系字符串，客户端不做 id→名称的转换：
            # 早先发 "0"，标题栏就原样显示一个 0，按钮回调也跟着不正常。
            relation = '陌生人'
            try:
                link = db.execute('SELECT group_id FROM native_contacts '
                                  'WHERE character_id=? AND target_id=?',
                                  (game.character['id'], target)).fetchone()
                if link is not None:
                    group = int(link['group_id'] if hasattr(link, 'keys') else link[0])
                    relation = {2: '黑名单', 1: '普通好友'}.get(group, '好友')
            except Exception:
                pass
            info['relation'] = relation
    # 原生卡片的帮派行：没有帮派时服务端发的是「无帮派」三个字，
    # 发空串客户端就留一行空白（和「查看」大资料窗的行为完全不同）。
    if not org:
        org = '无帮派'
    if peer is not None:
        info['icon'] = info.get('icon') or peer.character.get('role_id', 0)
    return peer, info, org, title


def _u16(value):
    """客户端 number 的首字节必须小于 6，也就是宽度最多 2 字节（0..65535）。

    本机角色 id 很小，但 identity() 返回的靓号 showid 有 5~8 位（69828、82444、
    20070520），直接编码成 3~4 字节，客户端在 data_format.cpp:140 的
    `data_t->len > 0 && data_t->len < 6` 上必然断言失败。所有 number 字段统一
    压到 16 位以内，宁可靓号显示不全，也不能整张资料卡打不开。
    """
    number = int(value or 0)
    if number <= 0:
        return 0
    return number if number <= 0xFFFF else number & 0xFFFF


def siminfo_values(target, info, org, title, online):
    """按客户端实测的 19 字段顺序取值（顺序错了客户端就会解包失败）。"""
    return [_u16(target),
            info.get('name', ''),
            school_name(info),
            stage_label(info, info.get('level')),
            str(info.get('relation', '0')),
            _u16(info.get('icon')), _u16(info.get('icon_frame')),
            # 靓号（showid）是唯一会超过 65535 的字段：本机 69828 / 82444 这些
            # 5 位数以前被压成 16 位（69828 -> 4292），资料窗和选角页对不上。
            # 客户端解析 player_info 时同样收 3 字节 number 且不报错，这里按原值发。
            int(info.get('showid') or 0), _u16(info.get('jing')),
            org,
            0,                                  # host_id：帮主 id，本机不维护
            title,
            _u16(info.get('fight_icon')), _u16(online),
            _u16(info.get('fashion_score')), _u16(info.get('medal')),
            _u16(info.get('name_card')), _u16(info.get('match_space')),
            0]


def siminfo_packets(game, target):
    """按客户端实测结构组装 c_player_siminfo(1281)。"""
    peer, info, org, title = summary(game, target)
    values = siminfo_values(target, info, org, title, int(peer is not None))
    return (packet(1281, SIMINFO_TYPES, values),)


# c_get_user_profile(3811) 第 1 参数（客户端里叫 userinfo / profile_info）。
# 这张表不是 friend_info：字段数、顺序、宽度都不同，以前照 friend_info 发，
# 客户端在第 1 个参数就整包解包失败，大资料窗只能拿本地残缺缓存画，装备空白。
#
# 顺序与宽度是用「逐字节长度截断」量出来的：把包体填成 n 个 0x02（n 从 1 递增），
# 客户端读到数据耗尽时会报 key=<当前字段名>。同一个字段连续占两档 n 说明它是 2 字节
# （number/string），只占一档的才是单字节 byte。结果：40 字段共 70 字节，10 个单字节。
PROFILE_TYPES = (
    'number',  # server_id      1-2
    'byte',    # hide_equip     3
    'number',  # medal          4-5
    'string',  # signature      6-7
    'number',  # fight_icon     8-9
    'number',  # foot_halo      10-11
    'byte',    # is_weapon2     12
    'number',  # escore         13-14
    'number',  # level          15-16
    'number',  # icon           17-18
    'number',  # cloak_id       19-20
    'number',  # summon_score   21-22
    'number',  # jing           23-24
    'byte',    # color2         25
    'string',  # name           26-27
    'byte',    # sex            28
    'number',  # shape          29-30
    'string',  # server_name    31-32
    'number',  # flyreigrade    33-34
    'number',  # fashion_score  35-36
    'byte',    # weapon_color   37
    'number',  # race           38-39
    'number',  # suit_id        40-41
    'byte',    # weapon_idx     42
    'string',  # org            43-44
    'number',  # charm_shoulder 45-46
    'number',  # charm_head     47-48
    'string',  # title          49-50
    'number',  # id             51-52
    'number',  # match_space    53-54
    'byte',    # halo           55
    'byte',    # color1         56
    'number',  # hat_id         57-58
    'number',  # charm_nimbus   59-60
    'byte',    # color3         61
    'number',  # uscore         62-63
    'number',  # school         64-65
    'number',  # icon_frame     66-67
    'number',  # showid         68-69
    'byte',    # is_online      70
)

# 第 2 参数（riderinfo）：骑乘外观，共 4 字段 5 字节。
RIDER_TYPES = ('byte', 'byte', 'number', 'byte')


def _profile_visual(db, target):
    """人物模型用的 12 个外观字段。

    客户端 dlg_player_profile 的 update_userinfo 只把 userinfo 里
    hat_id / suit_id / cloak_id / halo / charm_shoulder / charm_head /
    charm_nimbus / weapon_idx / weapon_color / color1..3 丢给
    dlg_3d_scale_show，其余一律不用。这几个值服务端本来就有——
    cosmetics.appearance 就是自己角色面板用的同一套算法（时装、光环、
    法宝外观、武器模型、染色）。以前全发 0，所以窗口里的人是裸模。
    """
    try:
        from native946_cosmetics import appearance
        return appearance(db, target) or {}
    except Exception:
        return {}


def _profile_escore(db, target):
    """装备评分：和属性面板同一套 equipped_total（品质 + 属性 + 宝石 + 炼化）。"""
    try:
        from native946_equipment import records as equipment_records
        from native946_equipment_score import equipped_total
        from native946_inventory import active_page
        from native946_progression import GEAR
        page = active_page(db, target)
        items = [dict(row) for row in db.execute(
            'SELECT * FROM inventory WHERE character_id=? AND page=?', (target, page))]
        snapshot = {'equipment_page': page, 'items': items,
                    'equipment': equipment_records(db, target)}
        return int(equipped_total(db, target, snapshot, GEAR))
    except Exception:
        return 0


def _profile_uscore(db, target):
    """人物修为：客户端只显示一个整数，原生按每一级战斗修为记 4 点评价。"""
    try:
        total = db.execute('SELECT coalesce(sum(level),0) FROM cultivated_skills '
                           'WHERE character_id=?', (target,)).fetchone()[0]
        return 4 * int(total or 0)
    except Exception:
        return 0


def _profile_lists(db, game, target):
    """第 3/4 参数：装备格与时装格。

    客户端 show_equip / show_fashion 都是「遍历数组，按每项的 grid 放到对应格子」，
    所以把穿着中的装备按背包 slot 发过去就能落到原生的 8 个装备格上。
    元素就是标准 item_info（首字节 can_trade 是单字节，长度扫描时不会报错，
    所以之前误以为数组元素以 type 开头，整包在第 1 项就断言失败）。
    """
    from native946_inventory import active_page
    page = active_page(db, target)
    rows = [dict(row) for row in db.execute(
        'SELECT * FROM inventory WHERE character_id=? AND page=? ORDER BY slot', (target, page))]
    try:
        records = game.progression.item_records(db, rows) if rows else []
    except Exception:
        records = []
    # rev17：客户端 bin_script.wdf 已 patch（ITEM_COMMON 第 198 行那段分发器里，
    # 资料窗装备格不再按 item.server_id 判定走 s_user_profile_equip(3828)，而是落到
    # s_new_item_string(806) —— 与「查看自己装备」完全相同的 tooltip 通道，正文用
    # _richtext 小字渲染）。因此装备格只需发原始 item_info，服务端在 806 分支用
    # 「最近查看的角色」回查 desc 走 791，两端显示完全一致，不再需要把属性拼进 name。
    return records, _fashion_records(db, game, target)


# 资料窗「时装」页只有三个格：头饰 / 衣服 / 肩饰。编号取自
# native946_fashion_refinement.PART_SLOT（穿时装校验用的也是这套 20/21/22），
# 而穿戴中的时装都是「青花琼蕊·头饰」这种名字，按后缀归位即可。
FASHION_GRIDS = (('头饰', 20), ('头冠', 20), ('衣服', 21), ('服装', 21), ('衣裳', 21),
                 ('肩饰', 22))


def _fashion_grid(name):
    for token, grid in FASHION_GRIDS:
        if token in name:
            return grid
    return 0


def _fashion_records(db, game, target):
    """时装格：读穿戴栏 inventory.page=29（native946_cosmetics.WEAR_PAGE），
    每件的 slot 就是资料窗时装格的 grid，物品本体（type/name/icon）走 item_records。

    之前从 native_fashion_used（已使用记录）按名字猜 grid 是错的：那份表不对应
    当前穿戴栏，所以取出来的物品不在格子上，时装页全空。
    """
    try:
        from native946_cosmetics import WEAR_PAGE
        rows = [dict(row) for row in db.execute(
            'SELECT * FROM inventory WHERE character_id=? AND page=? ORDER BY slot',
            (target, WEAR_PAGE))]
        if not rows:
            return []
        result = []
        for record in game.progression.item_records(db, rows):
            result.append(dict(record, grid=int(record['grid'])))
        return result
    except Exception:
        return []


def _profile_values(target, info, org, title, online, visual=None, escore=0, uscore=0):
    visual = visual or {}
    return [
        1,                                   # server_id：本机只有一个服
        0,                                   # hide_equip
        _u16(info.get('medal')),
        info.get('signature') or '',
        _u16(info.get('fight_icon')),
        _u16(visual.get('foot_halo')),        # foot_halo：脚印外观
        0,                                   # is_weapon2
        int(escore),                          # escore：装备评分（资料窗左上，可达百万级）
        _u16(info.get('level')),
        _u16(info.get('icon')),
        _u16(visual.get('cloak_id')),        # cloak_id：披风
        _u16(info.get('summon_score')),      # 守护评分：946 客户端 set_show(false)
        _u16(info.get('jing')),
        int(visual.get('color2') or 0),      # color2：染色
        info.get('name') or '',
        int(info.get('sex') or 0),
        _u16(visual.get('shape') or info.get('shape')),
        '',                                  # server_name
        _u16(info.get('rei') or info.get('fly')),
        _u16(info.get('fashion_score')),
        int(visual.get('weapon_color') or 0),
        _u16(info.get('race')),
        _u16(visual.get('suit_id')),         # suit_id：衣裳
        int(visual.get('weapon_idx') or 0),
        '' if org == '无帮派' else org,        # 大资料窗用空串表示无帮派
        _u16(visual.get('charm_shoulder')),
        _u16(visual.get('charm_head')),
        title or '',
        int(target),
        _u16(info.get('match_space')),
        int(visual.get('halo') or 0),        # halo：光环
        int(visual.get('color1') or 0),
        _u16(visual.get('hat_id')),          # hat_id：头饰
        _u16(visual.get('charm_nimbus')),
        int(visual.get('color3') or 0),
        int(uscore),                          # uscore：人物修为（资料窗右上）
        _u16(info.get('school')),
        _u16(info.get('icon_frame')),
        int(info.get('showid') or 0),
        int(online),                         # is_online
    ]


def _profile_packets(game, target):
    from native946_codec import field, message_id
    try:
        peer, info, org, title = summary(game, target)
        with game.progression.transaction(write=False) as db:
            visual = _profile_visual(db, target)
            escore = _profile_escore(db, target)
            uscore = _profile_uscore(db, target)
            equipped, fashion = _profile_lists(db, game, target)
        body = bytearray(message_id(3811))
        values = _profile_values(target, info, org, title, int(peer is not None),
                                 visual, escore, uscore)
        for kind, value in zip(PROFILE_TYPES, values):
            body.extend(field(kind, value))
        # 第 2 参数：hcolor2, hcolor1, rider_shape, hcolor3（坐骑染色与外形）
        rider = (int(visual.get('rcolor2') or 0), int(visual.get('rcolor1') or 0),
                 _u16(visual.get('rider_shape')), int(visual.get('rcolor3') or 0))
        for kind, value in zip(RIDER_TYPES, rider):
            body.extend(field(kind, value))
        # 第 3/4 参数：装备格与时装格，客户端各按每项的 grid 落位。
        body.extend(field(('array', 'item_info'), equipped))
        body.extend(field(('array', 'item_info'), fashion))
    except Exception as error:
        import traceback
        from pathlib import Path
        Path(__file__).with_name('.tmp_profile_err.txt').write_text(
            'target=%r\n%s' % (target, traceback.format_exc()), encoding='utf8')
        return ()
    return (bytes(body),)


# 大资料窗的装备格：客户端为每一格单独发 s_user_profile_equip(3828)
#   (server_id, player_id, item_id)，等服务端回 c_user_profile_equip(3827)。
# 3827 的字段类型由定案探针逐字节还原（客户端成功解包后打印）：
#   c_user_profile_equip (0, 0, 0, "", 0, 0, 0, 0, "", {["eff"]=2,...})
# 探针字节 = number*7 + byte(0) + number + table，客户端按下面的 pto 类型读：
#   number, number, number, string, number, number, number, BYTE, string, table
# 第 8 字段是 byte（单字节）不是 number！之前按 number 发 02 00 两个字节，
# 客户端只读一个 02，第 9 字段 string 随即读到 00 →
#   unpack protocol error index=9 msg=read length is 0 → 整包被丢。
# 这就是为什么改 desc 长度 / carve 内容都不生效：错位发生在更早的第 8 字段。
# table(carve_info) = level_num:number, eff:byte, ctype:number,
#                     cname:string, content:string, ctime:number。
EQUIP_DETAIL_TYPES = ('number', 'number', 'number', 'string',
                      'number', 'number', 'number', 'byte',
                      'string', 'carve_info')

# 末字段 carve_info 虽然客户端打印成 {carve_info}，但线上编码就是结构体平铺：
# c_new_item_string(791) 一直按 record('carve_info', ...) 平铺发，客户端能正常
# 解析并画出物品提示。这里少发一根就会让整包被丢：
#   unpack protocol error! func=c_user_profile_equip index=9 msg=read length is 0
# （index=9 正是第 10 个字段 carve_info，读时缓冲区已空。）
# 装备格里的属性行走的也是这条 desc 字段，所以 carve_info 必须一起发。
EQUIP_DETAIL_CARVE = True


def _equip_description(db, target, item):
    """该件装备的说明文字（原生 #r/#Y 标记），给资料窗的装备格用。"""
    from native946_progression import DATA
    meta = DATA['items'].get(str(item['type'])) or {}
    desc = meta.get('desc') or ''
    row = db.execute('SELECT * FROM native_equipment WHERE character_id=? AND item_id=?',
                     (target, item['id'])).fetchone()
    if row is not None:
        import json
        instance = dict(row)
        for key in ('properties', 'requirements'):
            try:
                instance[key] = json.loads(instance.get(key) or '{}')
            except ValueError:
                instance[key] = {}
        try:
            from native946_equipment import description
            desc = (desc + '#r' if desc else '') + description(instance)
        except Exception:
            pass
    return desc


def _equip_desc_791_packets(game, target, item_id):
    """用 791 c_new_item_string 格式补发装备描述（tooltip 缓存写入路径）。"""
    from native946_codec import field, message_id
    try:
        with game.progression.transaction(write=False) as db:
            rows = [dict(row) for row in db.execute(
                'SELECT * FROM inventory WHERE character_id=? AND id=?', (target, item_id))]
            if not rows:
                return ()
            desc = _equip_description(db, target, rows[0])
            try:
                from native946_mall_carving import stored
                carve = stored(db, target, item_id) or {'ctype': -2}
            except Exception:
                carve = {'ctype': -2}
        types = ('number', 'string', 'number', 'number', 'number', 'number', 'byte', 'string', 'carve_info')
        values = (item_id, desc, 0, 0, 0, 0, 0, '', carve)
        body = bytearray(message_id(791))
        for kind, value in zip(types, values):
            body.extend(field(kind, value))
        return (bytes(body),)
    except Exception:
        return ()


def _equip_detail_packets(game, target, item_id):
    from native946_codec import field, message_id
    try:
        with game.progression.transaction(write=False) as db:
            rows = [dict(row) for row in db.execute(
                'SELECT * FROM inventory WHERE character_id=? AND id=?', (target, item_id))]
            if not rows:
                return ()
            record = game.progression.item_records(db, rows)[0]
            desc = _equip_description(db, target, rows[0])
            # desc 整段下发（含【攻击】等属性行）。客户端 protocol reader 与
            # 背包物品串 791 共用同一套 string 编解码，>254 字节会走 \x00
            # 两字节扩展长度，791 的长 desc 一直是这么发、能正常显示的。
            # （之前的 index=9 报错真因是第 8 字段 byte 被误发成 number，
            #  与 desc 长度无关，见 EQUIP_DETAIL_TYPES 常量注释。）
            try:
                from native946_mall_carving import stored
                carve = stored(db, target, item_id)
            except Exception:
                carve = {}
            # 与 native946_progression 里 791 的默认一致：没有刻字就发 ctype=-2。
            if not carve:
                carve = {'ctype': -2}
        body = bytearray(message_id(3827))
        # 第 1 字段必须是 item_id：客户端 show_desc 的守卫是 _item.id == 参数1，
        # 装备格 _item.id 就是被 hover 的那件物品 id。之前填 server_id=1 导致
        # 守卫恒失败、desc 被丢弃（看自己装备走 791 时第 1 字段正是 item_id，
        # 所以属性正常显示）。791 与 3827 用同一套 show_desc，参数语义一致。
        values = (int(item_id), int(target), int(item_id), record.get('name') or '',
                  int(record.get('icon') or 0), int(record.get('amount') or 1),
                  0, 0, desc, carve)
        types = EQUIP_DETAIL_TYPES if EQUIP_DETAIL_CARVE else EQUIP_DETAIL_TYPES[:9]
        for kind, value in zip(types, values):
            body.extend(field(kind, value))
    except Exception:
        import traceback
        from pathlib import Path
        Path(__file__).with_name('.tmp_profile_err.txt').write_text(
            'equip=%r\n%s' % (item_id, traceback.format_exc()), encoding='utf8')
        return ()
    return (bytes(body),)


def receive(game, reader, mid=1404):
    if mid == 3828:
        # 大资料窗的每个装备格：客户端单独发 s_user_profile_equip
        # (server_id, player_id, item_id) 要该件装备的详情，原生回
        # c_user_profile_equip(3827)。名字前缀是按客户端视角的（s_ 是它发出去的），
        # 号段和 proto 表的 inbound/outbound 标注相反，按实测号走。
        # 3811 的第 3/4 个数组已经让装备格有了图标和名字（客户端按 grid 落格后
        # 就带着 server_id/player_id/item_id 来问详情，日志里能看到
        # s_user_profile_equip (1, 3, 58/59/60) 正是背包里那三件），这一步补的是
        # 悬停/详情里的装备说明（desc 含 #r/#G 属性标记）。
        reader.integer()                        # server_id
        target = reader.integer()
        item = reader.integer()
        reader.finish()
        # 实验：同时回一发 791 c_new_item_string（自己背包 tooltip 用的那条，
        # 客户端 handler 已验证能把 desc 写进 tooltip 缓存），看查看别人时
        # 装备格悬停能否显示属性。
        extra = _equip_desc_791_packets(game, target, item)
        return _equip_detail_packets(game, target, item) + extra
    if mid in (1555, 5119):
        # 举报/对比的字段表没有落在本机归档里：把整段上行原样吃掉，
        # 不让它落到通用 receive 里触发 trailing fields 错误。
        reader.offset = len(reader.data)
        if mid == 5119:
            return (packet(5118, [], []),)
        return ()
    if mid == 3812:
        # 记录当前查看的目标，供资料窗装备格 hover 的 806/791 通道回查该角色装备。
        # 客户端已 patch：资料窗装备格的 item 不再带 server_id 判定，hover 时改走
        # s_new_item_string(806)（与查看自己装备完全相同的 tooltip 路径，小字正文）。
        # 资料卡「查看」：客户端本地先拿 FRIEND_D 的数据画一遍，再发
        # s_get_user_profile(server_id, player_id) 要完整资料。原生回包是
        # c_get_user_profile，客户端直接 show_update('dlg_player_profile', ...)。
        reader.integer()                        # server_id，本机只有一个服
        target = reader.integer()
        reader.finish()
        import time as _time
        game._profile_view_target = (int(target), _time.time())
        return _profile_packets(game, target)
    target = reader.integer()
    if mid == 1404:
        reader.integer()                        # server_id，本机只有一个服
    reader.finish()
    if mid == 1402:
        # s_get_player_equip(1402) → c_player_equip(1278)。
        # record.wdf 里 6 个版本的 .pto 一致：id:number, name:string,
        # icon:number, items:array(item_info)。之前误发 (id,name,school,icon)
        # 让客户端把 school 当 icon、把 icon 当数组长度，装备预览画不出来。
        _, info, _, _ = summary(game, target)
        return (packet(1278, ['number', 'string', 'number', ('array', 'item_info')],
                       [target, info.get('name', ''), int(info.get('icon') or 0), []]),)
    return siminfo_packets(game, target)
