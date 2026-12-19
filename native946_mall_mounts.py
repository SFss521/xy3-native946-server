"""Native 946 appearance-mount services reached from the mall."""

import json
from pathlib import Path
from secrets import choice
from time import monotonic, time

from native946_codec import packet, text_notice

DATA = json.loads(Path(__file__).with_name('native946_mall_mounts_data.json').read_text('utf8'))
PAY_MOUNTS = frozenset(DATA['pay_mounts'])
SKILLS = {int(key): value for key, value in DATA['skills'].items()}
FIXED_DYES = {int(key): value for key, value in DATA['fixed_dyes'].items()}
ITEMS = {str(key): value['item'] for key, value in FIXED_DYES.items()}
EXCHANGE = {int(kind): row for kind, row in DATA['fragment_exchange'].items()}
ITEMS.update(DATA['fragments'])
LOCAL_RULES = DATA['local_rules']
RANDOM_DYES = {int(key): value for key, value in DATA['random_dye'].items()}
DYE_MATERIAL = LOCAL_RULES['dye_material']
DYE_SHORTCUT = LOCAL_RULES['dye_shortcut']
ITEMS[str(DYE_MATERIAL)] = dict(name='七色染', icon=2038, max_stack=20, days=0,
                                desc=f"可在坐骑浣色页使用。本机服效果持续{LOCAL_RULES['dye_days']}天。")
REPEL_KEY = 'mount_repel'
REFERENCE_WIRE_VERSION = 7
MOUNT_SHOPS = {957: (2001, 3407), 958: (2033, 1270)}
SUPPORTED_SKILLS = {73, 77, 82, 213, 301, 327, 347, *MOUNT_SHOPS}
WAREHOUSE_NPC = 3439
REQUESTS = {1751, 1831, 2299, 3231, 3565, 3566, 3567, 3682, 4002, 4003, 4004, 4005}
WRITES = {1751, 2299, 3566, 3682, 4002, 4003, 4004}


def feature_value(features, key):
    return features.get(key, {}).get('value', 0)


def put_feature(db, cid, key, value, expires=0):
    db.execute('''INSERT INTO cosmetic_features VALUES(?,?,?,?)
        ON CONFLICT(character_id,key) DO UPDATE SET value=excluded.value,expires=excluded.expires''',
        (cid, key, value, expires))


def equipped_colors(features, mount):
    kind = feature_value(features, f'mount_dye:{mount}')
    dye = FIXED_DYES.get(kind)
    if dye and dye['mount'] == mount and feature_value(features, f'mount_dye_unlocked:{kind}') == mount:
        return dye['rgb']
    row = features.get(f'mount_random_dye:{mount}')
    if row and mount in RANDOM_DYES:
        palette = RANDOM_DYES[mount]['palette']
        if 1 <= row['value'] <= len(palette):
            return palette[row['value'] - 1]
    return (0, 0, 0)


def known_skills(features):
    return sorted({skill for mount in PAY_MOUNTS if f'mount:{mount}' in features
                   if (skill := feature_value(features, f'mount_skill:{mount}')) in SKILLS})


def fixed_dye_reply(features, mount):
    current = feature_value(features, f'mount_dye:{mount}')
    available = [kind for kind, dye in FIXED_DYES.items() if dye['mount'] == mount and
                 feature_value(features, f'mount_dye_unlocked:{kind}') == mount]
    if current not in available:
        current = 0
    return packet(4000, ['number', 'number', ('array', 'byte'), ('array', 'number')],
                  [mount, current, [0, 0, 0], available])


def dye_packet(game, mount):
    from native946_mall_uses import DATA as MALL_DATA, features
    from native946_progression import lua_data

    if not 1 <= mount <= len(MALL_DATA['mounts']):
        raise ValueError('坐骑编号无效。')
    with game.progression.transaction(write=False) as db:
        current = features(db, game.progression.cid)
    if any(dye['mount'] == mount for dye in FIXED_DYES.values()):
        return fixed_dye_reply(current, mount)
    row = current.get(f'mount_random_dye:{mount}')
    seconds = max(0, row['expires'] - int(time())) if row else 0
    return packet(3564, ['number', 'number', 'string', 'number', ('array', 'byte')],
                  [mount, 0, lua_data([DYE_MATERIAL]) if mount in RANDOM_DYES else '{}',
                   (seconds + 86399) // 86400, equipped_colors(current, mount)])


def dye_refresh(game, mount):
    from native946_cosmetics import Cosmetics

    return (*game.progression.item_packets(), dye_packet(game, mount),
            *Cosmetics(game).visual_packets(recreate=True))


def expire_dye(game):
    expires = game.character.get('appearance', {}).get('_mount_dye_expires',0)
    if expires and expires <= time():
        from native946_cosmetics import Cosmetics
        return Cosmetics(game).visual_packets(recreate=True)


def clear_expired_ride(db, cid, now):
    return db.execute(
        """UPDATE cosmetic_features AS ride SET value=0
           WHERE ride.character_id=? AND ride.key='ride' AND ride.value<>0
             AND NOT EXISTS (
                 SELECT 1 FROM cosmetic_features AS mount
                 WHERE mount.character_id=ride.character_id AND mount.key='mount:'||ride.value
                   AND (mount.expires=0 OR mount.expires>?)
             )""", (cid, now)).rowcount


def expire_ride(game):
    published = getattr(game, '_published_cosmetic_appearance', None) or game.character.get('appearance', {})
    expires = published.get('_mount_ride_expires', 0)
    now = int(time())
    if not expires or expires > now:
        return ()
    from native946_cosmetics import Cosmetics

    with game.progression.transaction() as db:
        dropped = clear_expired_ride(db, game.progression.cid, now)
    visuals = Cosmetics(game).visual_packets()
    return (*visuals, packet(2267, ['number'], [0])) if dropped else visuals


def apply_random_dye(game, mount):
    from native946_mall_uses import features
    from native946_refinement import Refinement

    if game.battle:
        raise ValueError('战斗中无法修改坐骑配色。')
    if mount not in RANDOM_DYES:
        raise ValueError('这只坐骑无法进行随机浣色。')
    rule = RANDOM_DYES[mount]
    cid = game.progression.cid
    with game.progression.transaction() as db:
        current = features(db, cid)
        if f'mount:{mount}' not in current:
            raise ValueError('尚未拥有该坐骑或坐骑已经到期。')
        previous = tuple(equipped_colors(current, mount))
        options = [index for index, rgb in enumerate(rule['palette'], 1) if tuple(rgb) != previous]
        if not options:
            raise ValueError('该坐骑没有其他可用配色。')
        Refinement(game).take(db, DYE_MATERIAL, rule['cost'])
        expires = int(time()) + LOCAL_RULES['dye_days'] * 86400
        put_feature(db, cid, f'mount_random_dye:{mount}', choice(options), expires)
    return game.defer_packets(lambda: dye_refresh(game, mount))


def repel_active(game):
    expiry = getattr(game, '_mount_repel_until', None)
    if expiry is None:
        with game.progression.transaction(write=False) as db:
            row = db.execute('SELECT expires FROM cosmetic_features WHERE character_id=? AND key=?',
                             (game.progression.cid, REPEL_KEY)).fetchone()
        expiry = game._mount_repel_until = row[0] if row else 0
    return expiry > time()


def apply_fixed_dye(game, mount, kind, *, unlock, source_item=None):
    from native946_mall_uses import consume, features
    from native946_refinement import Refinement

    if game.battle:
        raise ValueError('战斗中无法修改坐骑配色。')
    dye = FIXED_DYES.get(kind)
    if not any(row['mount'] == mount for row in FIXED_DYES.values()) or (
            (unlock or kind) and (not dye or dye['mount'] != mount)):
        raise ValueError('染色道具与坐骑不匹配。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        current = features(db, cid)
        if f'mount:{mount}' not in current:
            raise ValueError('尚未拥有该坐骑或坐骑已经到期。')
        if unlock:
            if feature_value(current, f'mount_dye_unlocked:{kind}') == mount:
                raise ValueError('该配色已解锁，染色道具已保留。')
            if source_item is None:
                Refinement(game).take(db, kind, dye['cost'])
            else:
                consume(db, source_item, dye['cost'])
            put_feature(db, cid, f'mount_dye_unlocked:{kind}', mount)
        elif kind and feature_value(current, f'mount_dye_unlocked:{kind}') != mount:
            raise ValueError('尚未解锁该配色。')
        put_feature(db, cid, f'mount_dye:{mount}', kind)

    return game.defer_packets(lambda: dye_refresh(game, mount))


def teach(game, mount, skill):
    from native946_mall_uses import MallUses, features
    from native946_shops import change_liuguang, liuguang_balance, liuguang_packets

    if game.battle:
        raise ValueError('战斗中无法学习坐骑技能。')
    if mount not in PAY_MOUNTS or skill not in SKILLS:
        raise ValueError('灵兽或坐骑技能无效。')
    if skill not in SUPPORTED_SKILLS:
        raise ValueError('该技能的实际服务尚未接通，未扣除流光声望。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        current = features(db, cid)
        if f'mount:{mount}' not in current:
            raise ValueError('尚未拥有该灵兽或灵兽已经到期。')
        if feature_value(current, f'mount_skill:{mount}') or skill in known_skills(current):
            raise ValueError('该灵兽已有技能或该技能已经学会。')
        change_liuguang(db, cid, -SKILLS[skill]['price'])
        put_feature(db, cid, f'mount_skill:{mount}', skill)
        balance = liuguang_balance(db, cid)
    return game.defer_packets(lambda: (MallUses(game).mounts(3683), MallUses(game).mounts(3231),
                                      *liuguang_packets(balance), text_notice(f"已学会{SKILLS[skill]['name']}。")))


def use_skill(game, skill):
    from native946_mall_uses import features
    from native946_mount_spaces import SKILL_SPACES, space_kind, transfer

    if game.battle:
        raise ValueError('战斗中无法使用此坐骑技能。')
    p = game.progression
    target_space = SKILL_SPACES.get(skill)
    if target_space and space_kind(game.character['map_id']) == target_space:
        # Leaving remains available if a temporary mount expired inside.
        return transfer(game,target_space)
    with p.transaction(write=skill in (77, 82)) as db:
        if skill not in known_skills(features(db, p.cid)):
            raise ValueError('尚未拥有启用该技能的灵兽。')
        if skill == 77:
            until = int(time()) + LOCAL_RULES['repel_seconds']
            put_feature(db, p.cid, REPEL_KEY, 1, until)
        if skill == 82:
            from native946_premium_items import _restore
            _restore(game, db, 'all', paid=False)
    if target_space:
        return transfer(game,target_space)
    if skill == 77:
        def refresh_repel():
            game._mount_repel_until = until
            game._encounter_steps = 0
            return text_notice(f"快捷慑妖已生效，持续{LOCAL_RULES['repel_seconds'] // 60}分钟。")
        return game.defer_packets(refresh_repel)
    if skill == 301:
        from native946_npc_services import NpcServices
        game.npc_service_session = dict(kind='storage', npc=WAREHOUSE_NPC, source='pay_mount_warehouse',
                                        scene=game.character['map_id'], expires=monotonic() + 600)
        return NpcServices(game).storage_view(WAREHOUSE_NPC)
    if skill == 327:
        from native946_afei_society import Chamber
        return Chamber(game).open_remote()
    if skill == 82:
        return game.defer_packets(lambda: (*p.attribute_packets(), *game.summons.sync(),
                                            text_notice('随身治疗已恢复气血和法力。')))
    if skill == 347:
        return packet(1303, ['number', 'number'], [60, 0])
    if skill in MOUNT_SHOPS:
        from native946_shops import Shops
        return Shops(game).open_mount_shop(skill)
    raise ValueError('此坐骑技能的实际服务尚未接通。')


def pioneer_fragments(npc_service, nid, action):
    from native946_guild_war import WAR_NPCS
    from native946_guild_war_duels import WIN_SCORE
    from native946_inventory_features import give
    from native946_role_systems import state, save

    game = npc_service.g
    p = game.progression
    npc = npc_service.validate(nid)
    if (npc['scene_id'], nid) not in WAR_NPCS or game.battle:
        raise ValueError('请在战斗外找阳关帮战管理员领取。')
    amount = LOCAL_RULES['pioneer_fragments_per_win']
    kind = action.get('item')
    with p.transaction(write=kind is not None) as db:
        wins = db.execute('SELECT count(*) FROM native_war_squad_scores WHERE cid=? AND score=?',
                          (p.cid, WIN_SCORE)).fetchone()[0]
        saved = state(db, p.cid, 'pioneer_mount_fragments')
        taken = saved.get('wins', 0)
        remaining = wins - taken
        if remaining <= 0:
            raise ValueError(f'暂无可领取的先锋胜场，每胜一场可自选{amount}枚坐骑碎片。')
        if kind is None:
            options = [(f"领取{amount}枚{row['name']}", dict(kind='mount_fragments', item=int(key), before=taken))
                       for key, row in DATA['fragments'].items()]
            return npc_service._menu(nid, f'本服先锋实际胜场可另领坐骑碎片，每胜{amount}枚，三选一。尚余{remaining}胜。', options)
        if action.get('before') != taken or str(kind) not in DATA['fragments']:
            raise ValueError('领取记录已变化，请重新选择。')
        give(db, p, kind, amount, bound=True)
        save(db, p.cid, 'pioneer_mount_fragments', dict(wins=taken + 1))
    notice = text_notice(f"已领{amount}枚{DATA['fragments'][str(kind)]['name']}，尚余{remaining-1}胜。")
    return game.defer_packets(lambda: (*p.item_packets(), notice), fallback=(notice,))


def exchange_panel(db, cid):
    from native946_role_systems import state
    from native946_story_comments import table_wire

    bought = state(db, cid, 'mount_fragment_exchange')
    return packet(4001, ['string'], [table_wire({int(kind): {'Count': count} for kind, count in bought.items()})])


def exchange(game, kind, amount):
    from native946_cosmetics import Cosmetics
    from native946_inventory_features import PERMANENT_BINDING
    from native946_mall_uses import features
    from native946_mount_growth import pay_items
    from native946_role_systems import state, save

    rule = EXCHANGE.get(kind)
    if game.battle or not rule or amount != 1:
        raise ValueError('请在战斗外选择一件可兑换的坐骑商品。')
    p = game.progression
    with p.transaction() as db:
        bought = state(db, p.cid, 'mount_fragment_exchange')
        if bought.get(str(kind), 0) >= rule['LimitCount']:
            raise ValueError('此商品已兑换至上限。')
        current = features(db, p.cid)
        mount, required = rule['ZQTypeLimit']
        if (f'mount:{mount}' in current) != bool(required):
            raise ValueError('请先获得对应坐骑。' if required else '已经拥有此坐骑。')
        if required and feature_value(current, f'mount_dye_unlocked:{kind}') == mount:
            raise ValueError('已经解锁此配色。')
        if prerequisite := rule.get('FixedColorItemLimit'):
            if feature_value(current, f'mount_dye_unlocked:{prerequisite[0]}') != mount:
                raise ValueError('请先解锁前一档配色。')
        pay_items(db, p.cid, [(rule['StoreItemType'], rule['Cost'])])
        iid = Cosmetics(game)._add(db, kind, backpack=True)
        if rule['NoTrade']:
            db.execute('UPDATE cosmetic_expiry SET expires=? WHERE item_id=? AND expires=0', (PERMANENT_BINDING, iid))
        bought[str(kind)] = bought.get(str(kind), 0) + 1
        save(db, p.cid, 'mount_fragment_exchange', bought)
        panel = exchange_panel(db, p.cid)
    return game.defer_packets(lambda: (*p.item_packets(), panel))


def receive(game, mid, reader):
    if mid == 4005:
        reader.finish()
        with game.progression.transaction(write=False) as db:
            return exchange_panel(db, game.progression.cid)
    if mid == 4004:
        kind, amount = reader.integer(), reader.integer()
        reader.finish()
        return exchange(game, kind, amount)
    if mid == 1751:
        owner = reader.integer()
        reader.finish()
        from native946_community import friend_home,travel_with_token
        from native946_mall_uses import features
        with game.progression.transaction() as db:
            person,home=friend_home(game,db,owner)
            mount_shortcut=person['id']==game.progression.cid and 213 in known_skills(features(db,game.progression.cid))
            if home and not mount_shortcut:
                return travel_with_token(game,db,home['land'])
        if person['id']!=game.progression.cid:raise ValueError('该角色尚未在人间家园入住。')
        return use_skill(game,213)
    if mid == 1831:
        reader.finish()
        return use_skill(game, 327)
    if mid == 3231:
        reader.finish()
        from native946_mall_uses import MallUses
        return MallUses(game).mounts(mid)
    if mid == 3567:
        reader.finish()
        from native946_cosmetics import Cosmetics
        return Cosmetics(game).single_buy_offer(DYE_MATERIAL, 1)
    first = reader.integer()
    second = reader.integer() if mid in (3682, 4002, 4003) else None
    reader.finish()
    if mid == 2299:
        return use_skill(game, first)
    if mid == 3682:
        return teach(game, first, second)
    if mid == 3565:
        return dye_packet(game, first)
    if mid == 3566:
        return apply_random_dye(game, first)
    return apply_fixed_dye(game, first, second, unlock=mid == 4002)
