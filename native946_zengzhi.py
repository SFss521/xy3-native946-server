"""曾知（云游仙人，长安 2001/4775）原生对话与各服务入口。

协议与原生 UI 框（946 客户端 bin_script + tools/handler_map 实测）：

- 对话：``c_npc_menu`` 1025 + ``s_npc_answer`` 1032（answer + session_id）。
- 重置人物属性点：``c_reset_point`` 1292（5 字段）→ ``dlg_attribute_reset``
  （``attribute_reset_panel``，左键 +1、右键 +50）；面板提交 ``s_reset_point`` 1470。
- 重置转生修正点：``c_resistant_reset`` 1294（3 个 number + 序列化串）→
  ``dlg_resetting_resistance_new``（人物修炼更改）；提交 ``s_resistant_reset`` 1472，
  已由 ``native946_hero_resistance`` 实现。
- 更换角色造型/种族：``c_open_choose_role_ui`` 1253（``[session_id, reason]``，
  reason 3 = 更换角色）；客户端回 ``s_change_role_answer`` 1357 / ``s_change_role_answer_free`` 1358。
- 重置守护属性点：``c_summon_jinginfo_open_panel`` 2808（``native946_innate_training.jing_panel``），
  面板「境悟重生」提交 ``s_summon_jing_reset_point`` 2809（已实现）。
- 改名：原生文本输入框 ``c_npc_input`` 1023（chat / 标签 / 类型 / token），
  提交 ``s_npc_input`` 1033。客户端个人名片「修改名字」即 ``goto_npc(4775)``，由曾知办理。
- 靓号：已有 ``native946_nice_ids``（1857 / 1859-1866）。

来源：协议号与 UI 框 = 946 原生已证；台词 = 用户截图；收费与门槛 = 本机规则（见各函数）。
"""
from secrets import randbelow
from time import monotonic

from native946_codec import packet, text_notice
from native946_login import MessageReader


NPC = (2001, 4775)
KIND = 'zengzhi'
SESSION = 'zengzhi'

# 下行
ATTRIBUTE_PANEL = 1292       # c_reset_point
CHANGE_ROLE_PANEL = 1253     # c_open_choose_role_ui
ROLE_SUCCESS = 1330          # c_welcome_change_role_success
INPUT_PANEL = 1023           # c_npc_input
JING_PANEL = 2808            # c_summon_jinginfo_open_panel
JING_RESET = 2809            # s_summon_jing_reset_point

# 上行
RESET_POINT = 1470           # s_reset_point
CHANGE_ROLE_ANSWER = 1357    # s_change_role_answer
CHANGE_ROLE_FREE = 1358      # s_change_role_answer_free
INPUT_REPLY = 1033           # s_npc_input
REQUESTS = frozenset({RESET_POINT, CHANGE_ROLE_ANSWER, CHANGE_ROLE_FREE, INPUT_REPLY})
WRITES = frozenset({RESET_POINT, CHANGE_ROLE_ANSWER, CHANGE_ROLE_FREE, INPUT_REPLY})

CHANGE_ROLE_REASON = 3       # 客户端 RACE_BTN_CFG.CHANGE_ROLE
CLOSE = packet(1183, ['string'], ['dlg_npc_chat'])
MENU_TEXT = ('少侠找本仙有何贵干，本仙法力无边，重置属性点数、更换门派、改名、更换ID'
             '甚至更换种族角色皆能一手包办，当然，本仙会收取一些手续费怎样，想清楚要干啥没？')
RENAME_TEXT = ('好的名字能让人心旷神怡，就如同我每次听到苏柔若的名字，总是想到她那婀娜的身段'
               '与迷人的气质！而江湖山那个杀手游的杀戮蛊惑主张暴戾，听名字就知道是个泼求！'
               '怎么样？小兄弟，是不是要找我帮忙起个好听的名儿啊')
RENAME_RULE = ('#Y改名的规矩#n：名字要与本仙有缘，不可与旁人相冲，也不可用帮派的名号。'
               '#r本机规则：每次改名免费，改名后立即生效；名字限2至7个字，不能带符号和空格。'
               '#r#G注意：每次改名都会重新登记，请想清楚再改。#n')
ATTR_RESET_TEXT = ('我可以帮你重置 人物属性点，把已经加好的属性点数恢复到未加状态。'
                   '#r一个玩家有一次免费机会，之后再度需要重置，就要收取费用了。'
                   '确定要现在重置点数？')
RESIST_RESET_TEXT = ('我可以帮你重置 转生修正点 （因前世修炼了技能而获得的属性点），'
                     '把已经加好的点数恢复到未加状态。#r一个玩家有一次免费机会，'
                     '之后再度需要重置，就要收取费用了。确定要现在重置点数？')
GUARDIAN_RESET_TEXT = ('我可以帮你重置 守护属性点，把该守护已经加好的属性点数恢复到未加状态。'
                       '#r一个玩家有一次免费机会，之后再度需要洗点，就要收取费用了。'
                       '确定要重置守护属性点？')
RESET_DONE = '您本次消费的是通宝0，现金0 重置成功。'


def _scene(game):
    return game.character['map_id']


def menu(game, npc):
    nid = npc['npc_id']
    game.dialog_actions = [
        dict(kind=KIND, op='attribute'),
        dict(kind=KIND, op='resistance'),
        dict(kind=KIND, op='school'),
        dict(kind=KIND, op='role'),
        dict(kind=KIND, op='guardian'),
        dict(kind=KIND, op='ningshen'),
        dict(kind=KIND, op='rename'),
        dict(kind=KIND, op='nice_id'),
    ]
    return game.menu(MENU_TEXT, (
        '我要重置人物属性点',
        '请帮我重置转生修正点',
        '请帮我更换门派',
        '我要更换角色造型或者种族',
        '请帮我重置守护属性点',
        '请帮我重置守护凝神丹',
        '我要改名字',
        '我要极品靓号',
    ), nid, speaker=nid)


def _token():
    return randbelow(1 << 29) + (1 << 29)


def _sub_menu(game, nid, text, choices):
    game.dialog_actions = [dict(kind=KIND, **action) for _, action in choices]
    return game.menu(text, [label for label, _ in choices], nid, speaker=nid)


def execute(game, nid, action):
    op = action.get('op')
    if op == 'attribute':
        return _confirm_reset(game, nid, ATTR_RESET_TEXT, 'attribute_confirm')
    if op == 'attribute_confirm':
        return reset_attributes(game)
    if op == 'resistance':
        return _confirm_reset(game, nid, RESIST_RESET_TEXT, 'resistance_confirm')
    if op == 'resistance_confirm':
        return reset_resistance(game)
    if op == 'school':
        return school_menu(game, nid)
    if op == 'school_pick':
        return school_confirm(game, nid, action['school'])
    if op == 'school_do':
        return school_change(game, nid, action['school'])
    if op == 'role':
        return open_change_role(game, nid)
    if op == 'guardian':
        return guardian_menu(game, nid)
    if op == 'guardian_pick':
        return guardian_confirm(game, nid, action['summon'])
    if op == 'guardian_confirm':
        return reset_guardian(game, nid, action['summon'])
    if op == 'ningshen':
        return (game.close_npc_dialogue(),
                text_notice('本机尚未接入守护凝神丹的孔位数据，凝神丹重置暂不可办理；'
                            '守护属性点可在「重置守护属性点」里用境悟重生重悟。'))
    if op == 'rename':
        return rename_menu(game, nid)
    if op == 'rename_rule':
        return rename_rule(game, nid)
    if op == 'rename_start':
        return rename_start(game, nid)
    if op == 'rename_cancel':
        game.zengzhi_rename = None
        return (game.close_npc_dialogue(), text_notice('那本仙就不改你的名字了。'))
    if op == 'cancel':
        return (game.close_npc_dialogue(), text_notice('那本仙就不替你办了。'))
    if op == 'nice_id':
        from native946_nice_ids import NiceIds
        return NiceIds(game).open()
    raise ValueError('这个选项不可用。')


# ---------------------------------------------------------------- 属性重置

def _confirm_reset(game, nid, text, op):
    return _sub_menu(game, nid, text, [
        ('确定', dict(op=op)),
        ('取消', dict(op='cancel')),
    ])


def _reset_reply(game, *extra):
    game.npc_service_session = None
    return (game.close_npc_dialogue(), *extra, text_notice(RESET_DONE))


def reset_attributes(game):
    """人物洗点：四维回到等级基线，已加点数全部退回可分配池；永久附加属性保留。"""
    from native946_progression import ATTRS
    from native946_hero_extra_points import values as permanent_points

    p = game.progression
    with p.transaction() as db:
        before = p._snapshot(db)
        level = int(before['level'])
        extra = permanent_points(db, p.cid)
        # snapshot 四维含永久附加属性（人参果等），洗点只动 progression 的原始四维。
        raw = {key: int(before[key]) - int(extra.get(key, 0)) for key in ATTRS}
        base = [level] * len(ATTRS)
        returned = sum(raw[key] for key in ATTRS) - sum(base)
        if returned < 0:
            raise ValueError('人物基础属性点记录不完整，暂不能重置属性点。')
        points = int(before['points']) + returned
        db.execute('UPDATE progression SET cor=?,mag=?,strength=?,speed=?,points=? WHERE character_id=?',
                   (*base, points, p.cid))
        after = p._snapshot(db)
        db.execute('UPDATE progression SET hp=?,mp=? WHERE character_id=?',
                   (min(before['hp'], after['hpmax']), min(before['mp'], after['mpmax']), p.cid))
    game.zengzhi_attribute = None
    game.last_event = dict(action='zengzhi_reset_attributes', level=level, returned=returned,
                           points=points)
    return _reset_reply(game, *p.sync())


def reset_resistance(game):
    """转生修正点：把已分配的点数清零，回到未加状态（未分配池回到 earned_points）。"""
    p = game.progression
    with p.transaction() as db:
        db.execute('DELETE FROM resistance_points WHERE character_id=?', (p.cid,))
    game.last_event = dict(action='zengzhi_reset_resistance')
    return _reset_reply(game, *p.sync(), p.resistance_packet(1))


def open_attribute(game, nid):
    from native946_progression import ATTRS
    from native946_hero_extra_points import values as permanent_points

    s = game.progression.snapshot()
    token = _token()
    scene = _scene(game)
    level = int(s['level'])
    with game.progression.transaction(write=False) as db:
        extra = permanent_points(db, game.progression.cid)
    # 本机洗点：四维基线 = 等级（每级四维各 +1），已分配点数可重新分配；
    # 永久附加属性（人参果等）不属于可洗点数，不参与限额。
    current = [int(s[key]) - int(extra.get(key, 0)) for key in ATTRS]
    game.zengzhi_attribute = dict(token=token, expires=monotonic() + 300, scene=scene,
                                  base=[level] * 4, total=sum(current) + int(s['points']))
    game.npc_service_session = dict(kind='zengzhi_attribute', npc=nid, scene=scene,
                                    expires=monotonic() + 300)
    # c_reset_point：point、session_id、预留三项。四维由面板从 HERO_D 本地读取。
    return (game.close_npc_dialogue(),
            packet(ATTRIBUTE_PANEL, ['number'] * 5, [int(s['points']), token, 0, 0, 0]))


def reset_point(game, reader):
    from native946_progression import ATTRS

    session = getattr(game, 'zengzhi_attribute', None)
    if not session or session['expires'] < monotonic():
        raise ValueError('洗点窗口已失效，请重新与曾知交谈。')
    values = []
    while reader.offset < len(reader.data):
        values.append(reader.integer())
    reader.finish()
    if not values:
        game.zengzhi_attribute = None
        return (CLOSE, text_notice('已取消洗点。'))
    # 原生 dlg_attribute_reset 提交 6 字段：(flag, cor, mag, str, spe, session_id)；
    # flag=0 是取消，flag=1 才是确认修改。兼容旧 5 字段 (cor, mag, str, spe, session_id)。
    if len(values) >= 6:
        flag, attrs, token = values[0], values[1:5], values[5]
        if not flag:
            game.zengzhi_attribute = None
            game.npc_service_session = None
            return (CLOSE, text_notice('已取消洗点。'))
    else:
        token, attrs = values[-1], values[:4]
    if token != session['token']:
        raise ValueError('洗点会话不匹配，请重新与曾知交谈。')
    base = session['base']
    if len(base) != 4:
        raise ValueError('洗点记录已损坏，请重新打开面板。')
    if any(value < base[index] for index, value in enumerate(attrs)):
        raise ValueError('四维不能低于初始点数。')
    total = int(session.get('total', sum(base)))
    if sum(attrs) > total:
        raise ValueError('洗点只能重新分配，不能增减总点数。')
    points = total - sum(attrs)
    before = game.progression.snapshot()
    with game.progression.transaction() as db:
        db.execute('UPDATE progression SET cor=?,mag=?,strength=?,speed=?,points=? WHERE character_id=?',
                   (*attrs, points, game.progression.cid))
        after = game.progression.snapshot()
        db.execute('UPDATE progression SET hp=?,mp=? WHERE character_id=?',
                   (min(before['hp'], after['hpmax']), min(before['mp'], after['mpmax']),
                    game.progression.cid))
    game.zengzhi_attribute = None
    game.npc_service_session = None
    game.last_event = dict(action='zengzhi_reset_point', attrs=list(ATTRS), values=attrs)
    return (*game.progression.sync(), text_notice('人物属性点已按你的分配重置，四维总和未变。'))


# ---------------------------------------------------------------- 更换门派

def _school_names():
    from native946_role_growth import cfg
    return {int(key): row.get('Name', str(key)) for key, row in cfg()['SchoolConfig'].items()}


def school_menu(game, nid):
    from native946_role_growth import school, school_choices

    with game.progression.transaction(write=False) as db:
        current = school(db, game.progression.cid)
        choices = school_choices(db, game.progression.cid)
    names = _school_names()
    available = [index for index in choices if index != current]
    if not available:
        return (game.close_npc_dialogue(),
                text_notice('当前种族可选的门派里没有别的去处，本仙也无能为力。'))
    labels = [(f'加入{names.get(index, str(index))}', dict(op='school_pick', school=index))
              for index in available]
    labels.append(('我再想想', dict(op='school_cancel')))
    return _sub_menu(game, nid,
                     '更换门派需要重新投师，原来的门派修炼与门派技能会一并清空。'
                     '本机免费，只限本族可选的门派。想投哪一家？', labels)


def school_confirm(game, nid, index):
    names = _school_names()
    return _sub_menu(game, nid, f'你确定要离开原来的门派，改投{names.get(index, index)}吗？',
                     [(f'确定改投{names.get(index, index)}', dict(op='school_do', school=index)),
                      ('我再想想', dict(op='school_cancel'))])


def school_change(game, nid, index):
    from native946_role_growth import save, school, school_choices
    from native946_school import SCHOOL_SKILLS

    with game.progression.transaction() as db:
        if school(db, game.progression.cid) == 0:
            raise ValueError('你尚未加入门派。')
        if index not in school_choices(db, game.progression.cid):
            raise ValueError('所选门派与当前种族不匹配。')
        save(db, game.progression.cid, 'school', dict(school=index))
        learned = [row[0] for row in db.execute('SELECT skill_id FROM learned_skills WHERE character_id=?',
                                                (game.progression.cid,))]
        dropped = [skill for skill in learned if skill in SCHOOL_SKILLS]
        if dropped:
            db.execute('DELETE FROM learned_skills WHERE character_id=? AND skill_id IN (%s)'
                       % ','.join('?' * len(dropped)), (game.progression.cid, *dropped))
            db.execute('DELETE FROM skill_shortcuts WHERE character_id=? AND skill_id IN (%s)'
                       % ','.join('?' * len(dropped)), (game.progression.cid, *dropped))
    game.npc_service_session = None
    game.last_event = dict(action='zengzhi_change_school', school=index, dropped=len(dropped))
    names = _school_names()
    return (CLOSE, *game.progression.sync(),
            text_notice(f'你已改投{names.get(index, index)}。原门派技能已清空，请到师父处重新学习。'))


# ---------------------------------------------------------------- 更换造型/种族

def open_change_role(game, nid):
    from native946_characters import ROLES

    token = _token()
    scene = _scene(game)
    game.zengzhi_role = dict(token=token, expires=monotonic() + 300, scene=scene,
                             role_id=int(game.character['role_id']))
    game.npc_service_session = dict(kind='zengzhi_role', npc=nid, scene=scene,
                                    expires=monotonic() + 300)
    return (game.close_npc_dialogue(),
            packet(CHANGE_ROLE_PANEL, ['number', 'number'], [token, CHANGE_ROLE_REASON]))


def change_role(game, reader, free=False):
    from native946_characters import ROLES

    session = getattr(game, 'zengzhi_role', None)
    if not session or session['expires'] < monotonic():
        raise ValueError('换角色窗口已失效，请重新与曾知交谈。')
    # 原生界面 0xc31a1b 提交 s_change_role_answer(session_id, _role_id)，两个 number：
    # 客户端日志实测 s_change_role_answer (585448642, 202)。
    session_id = reader.integer()
    role_id = reader.integer()
    reader.finish()
    if session_id != session['token']:
        raise ValueError('换角色会话不匹配，请重新与曾知交谈。')
    role = ROLES.get(str(role_id))
    if role is None:
        raise ValueError('这个角色形象不存在。')
    if int(role_id) == int(session['role_id']):
        raise ValueError('这本来就是你现在用的形象，换一个吧。')
    cid = game.progression.cid
    with game.progression.transaction() as db:
        before = game.progression._snapshot(db)
        row = db.execute('SELECT role_id,race,sex,level FROM characters WHERE id=? AND owner=?',
                         (cid, game.progression.owner)).fetchone()
        if row is None:
            raise ValueError('角色不存在。')
        old_race, level = int(row['race']), int(before['level'])
        race_changed = old_race != int(role['race'])
        if race_changed:
            from native946_school import level_spells, SCHOOL_SKILLS
            old_role = dict(level=level, race=old_race, sex=int(row['sex']))
            old_spells = set(level_spells(db, cid, old_role))
        db.execute('UPDATE characters SET role_id=?,race=?,sex=? WHERE id=? AND owner=?',
                   (int(role_id), int(role['race']), int(role['sex']), cid, game.progression.owner))
        if race_changed:
            from native946_role_growth import save as save_role_state, school
            from native946_school import SCHOOL_SKILLS, level_spells
            # 原生转换种族说明：门派/门派技能清空；人物属性点重置；转生抗性点重置；
            # 种族法术改变（这里清掉旧种族专属法术并补学新种族法术）。
            save_role_state(db, cid, 'school', dict(school=0))
            from native946_hero_extra_points import values as permanent_points
            extra = permanent_points(db, cid)
            base = [level] * 4
            raw_attrs = [int(before[k]) - int(extra.get(k, 0))
                         for k in ('cor', 'mag', 'strength', 'speed')]
            returned = sum(raw_attrs) - sum(base)
            points = int(before['points']) + max(0, returned)
            db.execute('UPDATE progression SET cor=?,mag=?,strength=?,speed=?,points=? WHERE character_id=?',
                       (*base, points, cid))
            db.execute('DELETE FROM resistance_points WHERE character_id=?', (cid,))
            dropped = set(SCHOOL_SKILLS)
            new_role = dict(level=level, race=int(role['race']), sex=int(role['sex']))
            new_spells = set(level_spells(db, cid, new_role))
            # 旧种族法术在新种族不再可用的一并清掉。
            dropped |= (old_spells - new_spells)
            if dropped:
                marks = ','.join('?' * len(dropped))
                db.execute('DELETE FROM learned_skills WHERE character_id=? AND skill_id IN (%s)'
                           % marks, (cid, *sorted(dropped)))
                db.execute('DELETE FROM skill_shortcuts WHERE character_id=? AND skill_id IN (%s)'
                           % marks, (cid, *sorted(dropped)))
            db.execute("UPDATE progression SET disposition=0 WHERE character_id=?", (cid,))
            game.progression._learn_level_spells(db)
        after = game.progression._snapshot(db)
        db.execute('UPDATE progression SET hp=?,mp=? WHERE character_id=?',
                   (min(before['hp'], after['hpmax']), min(before['mp'], after['mpmax']), cid))
    game.zengzhi_role = None
    game.npc_service_session = None
    game.character['role_id'] = int(role_id)
    game.character['race'] = int(role['race'])
    game.character['sex'] = int(role['sex'])
    game.last_event = dict(action='zengzhi_change_role', role_id=int(role_id), free=bool(free),
                           race_changed=race_changed)
    try:
        from native946_cosmetics import Cosmetics
        look = Cosmetics(game).visual_packets(recreate=True, with_fashion=False)
    except Exception:  # noqa: BLE001 - 场景刷新失败不阻塞换角色结果
        look = ()
    return (*game.progression.sync(), *look, packet(ROLE_SUCCESS, ['number'], [int(role_id)]),
            text_notice(f'你已换上{role["name"]}的形象。'))


# ---------------------------------------------------------------- 守护属性 / 凝神丹

def guardian_menu(game, nid):
    pets = game.summons.snapshot()
    if not pets:
        return (game.close_npc_dialogue(), text_notice('你身上没有可以重悟的守护。'))
    labels = [(f'{pet["name"]}（{pet["level"]}级）', dict(op='guardian_pick', summon=pet['id']))
              for pet in pets[:12]]
    labels.append(('我再想想', dict(op='cancel')))
    return _sub_menu(game, nid,
                     '守护化境之后，每升一级可得4-8点守护属性、1-2点抗性，用境悟重生即可重悟。'
                     '要替哪只守护重悟？', labels)


def guardian_panel(game, nid, sid):
    from native946_innate_training import InnateTraining

    game.summons.get(sid)
    game.npc_service_session = None
    return (game.close_npc_dialogue(), InnateTraining(game).jing_panel(sid))


def guardian_confirm(game, nid, sid):
    game.summons.get(sid)
    game.dialog_actions = [dict(kind=KIND, op='guardian_confirm', summon=sid),
                           dict(kind=KIND, op='cancel')]
    return game.menu(GUARDIAN_RESET_TEXT, ['确定', '取消'], nid, speaker=nid)


def reset_guardian(game, nid, sid):
    from native946_guardian_jing import reset_attrs
    from native946_innate_training import InnateTraining

    with game.progression.transaction() as db:
        game.summons._owned(db, sid)
        refunded = reset_attrs(db, sid)
        updated = game.summons.stats(game.summons._owned(db, sid))
        db.execute('UPDATE summons SET hp=?,mp=? WHERE id=?',
                   (updated['hp'], updated['mp'], sid))
    game.npc_service_session = None
    game.last_event = dict(action='zengzhi_reset_guardian', summon=sid, returned=refunded)
    return (game.close_npc_dialogue(), *game.summons.info_packets(sid),
            InnateTraining(game).jing_panel(sid), text_notice(RESET_DONE))


# ---------------------------------------------------------------- 改名

def rename_menu(game, nid):
    return _sub_menu(game, nid, RENAME_TEXT, [
        ('我因初到此地，名字与他人相冲，故此需改个适宜的名字', dict(op='rename_rule')),
        ('我的帮派因初到此地，名字与别帮相冲，需要修改', dict(op='rename_rule')),
        ('你是干嘛的呀？', dict(op='rename_rule')),
        ('付费改名', dict(op='rename_rule')),
    ])


def rename_rule(game, nid):
    return _sub_menu(game, nid, RENAME_RULE, [
        ('知道了哦，我要改名字', dict(op='rename_start')),
        ('我暂时不想改名', dict(op='rename_cancel')),
    ])


def rename_start(game, nid):
    token = _token()
    scene = _scene(game)
    game.zengzhi_rename = dict(token=token, expires=monotonic() + 300, scene=scene)
    game.npc_service_session = dict(kind='zengzhi_rename', npc=nid, scene=scene,
                                    expires=monotonic() + 300)
    # c_npc_input：对话、标签、类型（0 文本 / 1 数字）、token、0。
    return (packet(INPUT_PANEL,
                   [('array', 'npc_chat'), ('array', 'string'), ('array', 'number'),
                    'number', 'number'],
                   [[dict(chat_msg='请输入你的新名字，本仙这就替你改。', speaker=nid)],
                    ['新名字'], [0], token, 0]))


def rename_reply(game, reader):
    session = getattr(game, 'zengzhi_rename', None)
    if not session:
        return None
    count = reader.take(1)[0]
    if count not in (0, 1):
        return None
    raw = reader.string() if count else None
    token = reader.integer()
    if token != session['token'] or session['expires'] < monotonic():
        raise ValueError('改名窗口已失效，请重新与曾知交谈。')
    reader.finish()
    if raw is None:
        game.zengzhi_rename = None
        game.npc_service_session = None
        return (CLOSE, text_notice('那本仙就不改你的名字了。'))
    name = raw.decode('gb18030').strip()
    if not 2 <= len(name) <= 7 or '#' in name or ' ' in name or not name.isprintable():
        raise ValueError('名字限2至7个字，不能带符号、空格和颜色标记。')
    with game.progression.transaction() as db:
        taken = db.execute('SELECT id FROM characters WHERE name=? COLLATE NOCASE AND id<>?',
                           (name, game.progression.cid)).fetchone()
        if taken:
            raise ValueError('这个名字已经有人在用了，换一个吧。')
        db.execute('UPDATE characters SET name=? WHERE id=? AND owner=?',
                   (name, game.progression.cid, game.progression.owner))
    game.zengzhi_rename = None
    game.npc_service_session = None
    game.character['name'] = name
    game.last_event = dict(action='zengzhi_rename', name=name)
    return (*game.progression.sync(), text_notice(f'本仙已替你改名，从今往后你就叫{name}了。'))


# ---------------------------------------------------------------- 上行分发

def has_input_session(game):
    session = getattr(game, 'zengzhi_rename', None)
    return bool(session and session['expires'] >= monotonic())


def receive(game, mid, reader):
    if mid == RESET_POINT:
        return reset_point(game, reader)
    if mid in (CHANGE_ROLE_ANSWER, CHANGE_ROLE_FREE):
        return change_role(game, reader, free=mid == CHANGE_ROLE_FREE)
    if mid == INPUT_REPLY and has_input_session(game):
        return rename_reply(game, reader)
    return None