"""守护助战（帮战/战场）原生接入。

客户端脚本靠 2217545825（SUMMON_D）与 2972808333 / 2002196779（助战面板）
完成界面，服务端此前没有对应模块，所以「派遣 / 召回」点下去只发上行包、
没有任何回执，重新打开面板仍是未助战状态——这就是助战守护不生效的原因。

本模块只做原端已有的事：
  s_summon_help_lineup   3556  (pos,id)  派遣到助战位
  s_summon_help_linedown 3555  (id)      召回
  s_summon_help_getcmds  3991  (id)      查询该守护的助战指令
  s_summon_help_setcmds  3992  (idlist, pair_number) 设置指令
下行沿用客户端 set_help_list 的 {key,value} 记录（key=助战位, value=守护 Id）。

注意下行号：`c_*` 的线上协议号取自注册表记录 +0x28，**不是 +0x24**。
按 +0x24 发会把 `c_summon_help_list` 发成 `c_byss_give_rogue_panel`（白夜双生选道具），
把 `c_summon_help_getcmds` 发成 `c_pantaoxian_activity_panel`（桃天灼华）——这就是
「点守护弹桃天灼华、点派遣弹白夜双生」的原因。正确号：3554 / 3990 / 3806。
"""

from native946_codec import SCHEMAS, packet

LINEUP = 3556
LINEDOWN = 3555
GETCMDS = 3991
SETCMDS = 3992
SENIOR = 3807
REQUESTS = frozenset((LINEUP, LINEDOWN, GETCMDS, SETCMDS, SENIOR))
WRITES = frozenset((LINEUP, LINEDOWN, SETCMDS))

LIST_MID = 3554          # c_summon_help_list
CMDS_MID = 3990          # c_summon_help_getcmds
SENIOR_MID = 3806        # c_summon_help_senior

# 客户端 set_help_list 遍历元素取 .key / .value，字段名沿用原端。
SCHEMAS.setdefault('summon_help_pair', [['key', 'number'], ['value', 'number']])

# 守卫位：抓包实测 pos=2、pos=3 都在用，1 号位对应主战守护，助战位从 2 起。
FIRST_SLOT = 2
LAST_SLOT = 8


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_summon_help (
        character_id INTEGER NOT NULL,
        slot INTEGER NOT NULL,
        summon_id INTEGER NOT NULL,
        PRIMARY KEY (character_id, slot))''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_summon_help_by_summon '
               'ON native_summon_help(character_id, summon_id)')
    # 助战指令：客户端「助战指令」下拉里选的技能序列（原端 setcmds 的 idlist）。
    # cmds = 普通助战指令、senior = 高级战斗指令；两套分开存，原端 setcmds
    # 就是 (id, normal_cmds, senior_cmds) 三个字段。
    db.execute('''CREATE TABLE IF NOT EXISTS native_summon_help_cmd (
        character_id INTEGER NOT NULL,
        summon_id INTEGER NOT NULL,
        cmds TEXT NOT NULL,
        senior TEXT NOT NULL DEFAULT '[]',
        PRIMARY KEY (character_id, summon_id))''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_summon_help_cmd)')}
    if 'senior' not in columns:
        db.execute("ALTER TABLE native_summon_help_cmd ADD COLUMN senior TEXT NOT NULL DEFAULT '[]'")


def pairs(db, cid):
    rows = [(row['slot'], row['summon_id']) for row in db.execute(
        'SELECT slot, summon_id FROM native_summon_help WHERE character_id=? ORDER BY slot', (cid,))]
    # 946 新助战阵位（队长准备的助战守护）另存 native_team_guardian_assists；
    # 两套记录都是同一份 c_summon_help_list 面板的数据源，这里合并后按位去重，
    # 让队伍面板、战斗助战与 3554 名单看到同一份名单。
    try:
        from native946_guardian_assist_roster import rows as assist_rows
        extra = [(int(row['key']), int(row['value'])) for row in assist_rows(db, cid)]
    except Exception:  # noqa: BLE001 - 旧库或未建阵法表时只读本地名单
        extra = []
    if extra:
        seen = {slot for slot, _ in rows}
        rows = sorted(rows + [(slot, sid) for slot, sid in extra if slot not in seen])
    return rows


def commands(db, cid, sid, *, senior=False):
    """该守护配置的助战指令技能序列（原端 idlist 里筛出真实技能 id）。"""
    import json

    column = 'senior' if senior else 'cmds'
    try:
        row = db.execute('SELECT %s AS cmds FROM native_summon_help_cmd '
                         'WHERE character_id=? AND summon_id=?' % column,
                         (cid, sid)).fetchone()
    except Exception:
        # 老库还没建指令表（玩家尚未打开过该页）时按「未配置」处理。
        return []
    if row is None:
        return []
    try:
        return [int(v) for v in json.loads(row['cmds'])]
    except Exception:
        return []


def known_skills(game, sid):
    """这只守护真正拥有的主动仙法（战斗里 combat_skills 会实际出手的那些）。

    助战指令下拉、setcmds 校验、战斗轮换都必须用同一份列表：以前下拉塞了
    占位技能 336，导致面板显示「电光火石」、战斗里助战也真去放它，
    跟守护面板上看到的技能完全不符。
    """
    from native946_guardian_magic import combat_skills

    try:
        stats = game.summons.get(sid)
    except Exception:
        return []
    result = []
    for row in combat_skills(stats):
        skill = row.get('skill_id')
        if skill and int(skill) not in result:
            result.append(int(skill))
    return result


def save_commands(db, cid, sid, values, senior_values=(), allowed=None):
    """idlist 里混着指令标记（0/1/2）和技能 id，只保留这只守护真会的技能。

    allowed 传该守护的 known_skills；不传时退回「技能书表里有就收」的旧口径。
    """
    import json

    if allowed is None:
        from native946_guardian_magic import SKILLS
        accept = set(SKILLS)
    else:
        accept = {int(v) for v in allowed}

    def filtered(source):
        skills = []
        for value in source:
            try:
                value = int(value)
            except (TypeError, ValueError):
                continue
            if value in accept and value not in skills:
                skills.append(value)
        return skills[:5]

    db.execute('INSERT INTO native_summon_help_cmd(character_id, summon_id, cmds, senior) '
               'VALUES(?,?,?,?) ON CONFLICT(character_id, summon_id) '
               'DO UPDATE SET cmds=excluded.cmds, senior=excluded.senior',
               (cid, sid, json.dumps(filtered(values)), json.dumps(filtered(senior_values))))
    return filtered(values)


def list_packet(db, cid):
    """c_summon_help_list：整份助战位，客户端拿它刷新面板与守护状态标签。

    记录体直接按 `{key,value}` 拼字节，不依赖 SCHEMAS 注册——热更会重建
    SCHEMAS，若本模块没被一起重载，注册项就会丢。
    """
    from native946_codec import number
    from native946_game_login import message_id

    rows = pairs(db, cid)
    body = bytes([len(rows)]) + b''.join(number(slot) + number(sid) for slot, sid in rows)
    return message_id(LIST_MID) + body


def packets(blob):
    """list_packet 只产一个字节包；统一成 tuple，好和队伍刷新包拼在一起回。"""
    if not blob:
        return ()
    if isinstance(blob, (bytes, bytearray)):
        return (bytes(blob),)
    return tuple(blob)


def _owned(game, db, sid):
    row = db.execute('SELECT * FROM summons WHERE character_id=? AND id=?',
                     (game.progression.cid, sid)).fetchone()
    if row is None:
        raise ValueError('没有这个守护。')
    return row


def lineup(game, db, slot, sid):
    """派遣：一个守护只能占一个助战位，重复派遣即移动（客户端已先弹替换确认）。"""
    if not FIRST_SLOT <= slot <= LAST_SLOT:
        raise ValueError('助战位置无效。')
    pet = _owned(game, db, sid)
    db.execute('DELETE FROM native_summon_help WHERE character_id=? AND summon_id=?',
               (game.progression.cid, sid))
    db.execute('INSERT INTO native_summon_help(character_id, slot, summon_id) VALUES(?,?,?) '
               'ON CONFLICT(character_id, slot) DO UPDATE SET summon_id=excluded.summon_id',
               (game.progression.cid, slot, sid))
    if pet['fight']:
        # 主战守护已在场时仍然允许占位：原端把它当作「当前」位之外的备用。
        pass
    return list_packet(db, game.progression.cid)


def linedown(game, db, sid):
    row = db.execute('SELECT slot FROM native_summon_help WHERE character_id=? AND summon_id=?',
                     (game.progression.cid, sid)).fetchone()
    if row is None:
        raise ValueError('您的守护尚未参与助战，不必取消助战。')
    db.execute('DELETE FROM native_summon_help WHERE character_id=? AND summon_id=?',
               (game.progression.cid, sid))
    return list_packet(db, game.progression.cid)


def cmds_packet(game, db, sid):
    """c_summon_help_getcmds：守护技能 + 两套助战指令，交给原端指令框。

    客户端 update_summon_info 收 6 个字段：
      id, 技能表, 普通指令, 高级指令, 守护种类, 方向
    其中技能表/指令表都是 `array`，data_format.cpp:140 要求长度 1~5；
    发空数组（0 项）会让整包解包失败，助战指令面板就只剩一个空下拉框。
    """
    _owned(game, db, sid)
    stats = game.summons.get(sid)
    # 下拉里只列这只守护真会放的仙法。以前这里塞了 336（电光火石）当占位，
    # 结果面板显示「电光火石」、战斗里助战也真去放火法——跟守护实际技能对不上。
    skills = known_skills(game, sid)[:5]
    owned = set(skills)
    # 库里可能还留着旧版本写进去的占位技能（336），读的时候按真实技能过滤，
    # 免得下拉里的选中项指向一个这只守护根本不会的法术。
    normal = [int(v) for v in commands(db, game.progression.cid, sid) if int(v) in owned][:5]
    senior = [int(v) for v in commands(db, game.progression.cid, sid, senior=True) if int(v) in owned][:5]
    # 原端 update_summon_help_cmds 用 for_maker 解包，技能数组长度必须 1~5
    # （data_format.cpp 的 assert: len>0 && len<6）。没有学过主动技能的守护
    # 若发空数组，客户端直接 "unpack protocol error"，指令框打不开；
    # 这里发 0（客户端指令表里的「默认」项）占位，下拉会跳过查不到名字的 id，
    # 于是只剩「默认 / 防御 / 攻击」——正是没学仙法的守护该有的样子。
    if not skills:
        skills = [0]
    # 指令为空时发 [0]（默认指令）而不是空表，同样是为了那条 1~5 断言。
    normal = normal or [0]
    senior = senior or [0]
    return packet(CMDS_MID, ['number', ('array', 'number'), ('array', 'number'),
                             ('array', 'number'), 'number', 'number'],
                  [sid, skills, normal, senior,
                   int(stats.get('type') or 0), int(stats.get('direction') or 0)])


# ---------------------------------------------------------------------------
# 战斗：派遣到助战位的守护要以「助战单位」身份上场
# ---------------------------------------------------------------------------
# 助战单位不是玩家操作单位，所以内部 kind 用 companion（和两仪助战魔神同一条
# 通道），阵营仍属己方（camp=4），客户端看到的仍是守护造型（warrior_type=3）。
HELP_FIGHTER_BASE = 0x6A0000
# 助战守护在队伍里就是「补位的队员」：队伍面板 2~5 号位、战斗同一套布阵位。
# 客户端 do_init_fighter 只认己方布阵位 1~5（人物/队员），出战守护另占 6~10；
# 所以助战必须发 slot 2~5 才会落在队员列里。发 7~10 会被客户端塞进守护区，
# 四只挤在中场、看起来「站位错误」。HELP_SLOT_BASE 保留为 0 便于阅读。
HELP_SLOT_BASE = 0


def battle_pairs(db, cid):
    try:
        return pairs(db, cid)
    except Exception:
        return []


def battle_attach(battle):
    """把每位参战者已派遣的助战守护加进战斗阵列（在 entry 发包前调用）。"""
    if getattr(battle, 'help_summons_disabled', False):
        return []
    added = []
    # 真人队员已经占了 2~5 的位就不能再叠一个助战，否则客户端把两个单位
    # 画在同一格（又变成「只看到几个」）。助战优先用自己派遣的位，被占则顺延。
    used = {f.get('slot') for f in battle.state['fighters'].values()
            if f.get('camp') == 4 and not f.get('removed')}
    for cid, game in battle.games.items():
        with game.progression.transaction(write=False) as db:
            rows = battle_pairs(db, cid)
        for slot, sid in rows:
            try:
                pet = game.summons.get(sid)
            except Exception:
                pet = None
            if not pet or pet.get('hp', 0) <= 0:
                continue
            if slot in used:
                slot = next((p for p in range(2, 6) if p not in used), None)
                if slot is None:
                    continue
            used.add(slot)
            fid = HELP_FIGHTER_BASE + cid * 16 + slot
            actor = dict(pet, id=fid, owner=cid, kind='companion', camp=4,
                         slot=HELP_SLOT_BASE + slot, removed=False, help_slot=slot,
                         help_summon_id=sid, exit_on_defeat=False,
                         help_cmds=commands(db, cid, sid),
                         help_senior_cmds=commands(db, cid, sid, senior=True))
            battle.state['fighters'][fid] = actor
            added.append(actor)
    return added


def fighter_warrior_type(kind):
    """战斗单位入场造型：1=人物、2=怪/NPC、3=守护。

    助战守护内部 kind=companion，但造型必须按守护（3）发；否则客户端当 NPC，
    出现「5 个助战只显示 2 个」的显示异常。魔影（kind=shadow）同为召唤体，
    与守护同档（3）；发 2 会被客户端当 NPC 且走不到守护外观链路。
    """
    if kind in ('pet', 'companion', 'shadow'):
        return 3
    if kind == 'enemy':
        return 2
    return 1


def companion_orders(battle, fighter):
    """助战守护的原端行为：能放特技就放，否则物理攻击。"""
    enemies = [f for f in battle.state['fighters'].values()
               if f.get('camp') == 3 and f['hp'] > 0 and not f.get('removed')]
    if not enemies:
        return []
    target = enemies[0]['id']
    plain = [dict(kind='attack', target=target, skill=10, mana=0)]
    try:
        from native946_guardian_magic import combat_skills, prepared
    except Exception:
        return plain
    skills = [s for s in combat_skills(fighter) if s.get('skill_id')]
    if not skills:
        return plain
    owned = {int(s['skill_id']) for s in skills}
    round_number = int(battle.state.get('round') or 1)
    # 玩家在「助战指令」里配过技能就照配置轮换；没配（空表）才走原端智能战斗。
    # 优先普通指令；普通指令没配时才用高级战斗指令（本服不卖高级战斗时长，
    # 但玩家在面板里配过的序列仍然要生效，否则看起来「设置了没用」）。
    # 配置里可能有老数据留下的、这只守护根本不会的技能（例如占位的 336），
    # 这里按真实技能表过滤一遍，否则助战会放出面板上根本没有的法术。
    configured = [int(v) for v in (fighter.get('help_cmds') or []) if int(v) in owned]
    if not configured:
        configured = [int(v) for v in (fighter.get('help_senior_cmds') or []) if int(v) in owned]
    if configured:
        sid = configured[(round_number - 1) % len(configured)]
        try:
            cost = int(prepared(fighter, sid).get('mana') or 0)
        except Exception:
            cost = 0
        if fighter.get('mp', 0) >= cost:
            return [dict(kind='attack', target=target, guardian_skill=sid, mana=0)]
        return plain
    # 同一守护每回合只挑一个特技，按回合轮换，避免每回合都放同一个。
    choice = skills[(round_number - 1) % len(skills)]
    sid = int(choice['skill_id'])
    try:
        cost = int(prepared(fighter, sid).get('mana') or 0)
    except Exception:
        cost = 0
    if fighter.get('mp', 0) < cost:
        return plain
    # 守护特技必须走 guardian_skill 键（play_round -> guardian_cast ->
    # native946_guardian_magic.prepared）。写成 skill_id 会被当成人物师门法术
    # 送进 role_battle.cast()，那里 profile(sid) 查不到守护技能，直接抛
    # ValueError('原生技能定义不存在。')，整轮结算崩掉、战斗指令面板卡死。
    return [dict(kind='attack', target=target, guardian_skill=sid, mana=0)]


def team_packets(game):
    """派遣/召回后把队伍面板（3228 + 2029）一起刷新。

    客户端「派遣 / 召回」只更新助战名单，不会自己重发队伍列表；不补这一份，
    队伍面板要等到下次有成员变动才同步，看起来就是「点了没反应」。
    """
    service = getattr(game, 'party_service', None)
    if service is None:
        return ()
    try:
        team = service.team(game.character['id'])
        if team is None:
            return ()
        return service.view(game, team)
    except Exception:  # noqa: BLE001 - 面板刷新失败不能影响派遣结果
        return ()


def _parse_setcmds(reader):
    """把 s_summon_help_setcmds 的记录解成 (守护id或None, 普通指令, 高级指令)。

    客户端的 array 是「1 字节元素数 + 各元素 number」。原端 pto 只写了两项
    (idlist, pair_number)，而指令框实际按 (id, 普通表, 高级表) 回填，二者
    元素数不同。这里逐个候选形态试解，只用把字节恰好读完的那一个：

      A  (id, 普通表, 高级表)      ← 指令框正常保存
      A2 (id, 普通表)              ← 只改了普通指令
      B2 (id, ids..., pair)        ← 原端 pto 形态，带 id
      B  (ids..., pair)            ← 原端 pto 形态，不带 id

    全部对不上时退化为「1 字节计数 + number 列表」，宁可记不全也不丢包
    （整包丢弃会让玩家看到「设置了没用」）。
    """
    data = reader.data
    start = reader.offset

    def attempt(number_of_leading_numbers, arrays, trailing_number):
        reader.offset = start
        lead = [reader.integer() for _ in range(number_of_leading_numbers)]
        tables = []
        for _ in range(arrays):
            count = reader.take(1)[0]
            if count > 5:
                raise ValueError('指令表长度超出 5')
            tables.append([reader.integer() for _ in range(count)])
        if trailing_number:
            reader.integer()
        if reader.offset != len(data):
            raise ValueError('指令记录长度不符')
        return lead, tables

    for lead_count, arrays, trailing in ((1, 2, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)):
        try:
            lead, tables = attempt(lead_count, arrays, trailing)
        except (ValueError, IndexError):
            continue
        sid = lead[0] if lead else None
        normal = tables[0] if tables else []
        senior = tables[1] if len(tables) > 1 else []
        reader.offset = len(data)
        return sid, normal, senior
    # 兜底：取剩余字节里的 number 序列，全部当普通指令。
    reader.offset = start
    values = []
    while reader.offset < len(data):
        try:
            values.append(reader.integer())
        except (ValueError, IndexError):
            break
    reader.offset = len(data)
    return (values[0] if values else None), values[1:], []


def receive(game, mid, reader):
    if mid == LINEDOWN:
        sid = reader.integer()
        reader.finish()
        with game.progression.transaction() as db:
            schema(db)
            result = linedown(game, db, sid)
        return (*packets(result), *team_packets(game))
    if mid == LINEUP:
        slot, sid = reader.integer(), reader.integer()
        reader.finish()
        with game.progression.transaction() as db:
            schema(db)
            result = lineup(game, db, slot, sid)
        return (*packets(result), *team_packets(game))
    if mid == GETCMDS:
        sid = reader.integer()
        reader.finish()
        with game.progression.transaction(write=False) as db:
            return cmds_packet(game, db, sid)
    if mid == SENIOR:
        # 客户端点「高级战斗」或打开面板时发 (-1) 查询剩余天数；
        # 原端这一项来自高级战斗时长购买，本服无此商品，如实回 0 天。
        sid = reader.integer()
        reader.finish()
        return packet(SENIOR_MID, ['number', 'number'], [sid, 0])
    # SETCMDS：原端记录形态在解包前不确定（pto 里写的是 idlist + pair_number，
    # 但客户端 update_summon_info 是 (id, 普通表, 高级表)），所以按「整包恰好
    # 读完」为准逐个候选试；哪一形态把字节用干净就认哪一形态。
    sid, values, senior_values = _parse_setcmds(reader)
    with game.progression.transaction() as db:
        schema(db)
        if sid is None:
            # 没带守护 id 时按当前选中的第一只助战记，避免整包丢弃。
            row = db.execute('SELECT summon_id FROM native_summon_help WHERE character_id=? ORDER BY slot LIMIT 1',
                             (game.progression.cid,)).fetchone()
            sid = row[0] if row else None
        if sid is not None:
            save_commands(db, game.progression.cid, sid, values, senior_values,
                          allowed=known_skills(game, sid))
            # 回一份最新的助战指令，客户端据此刷新下拉的选中项。
            return cmds_packet(game, db, sid)
        return packet(CMDS_MID, ['number', ('array', 'number'), ('array', 'number'),
                                 ('array', 'number'), 'number', 'number'],
                      [0, [0], [0], [0], 0, 0])
