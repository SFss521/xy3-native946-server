"""守护化境（185 级之后的「N 境 M 天」）的本地存储与成长口径。

口径按官服面板与公告：「壹境拾天 → 贰境壹天 → …… → 拾伍境拾天」，
每个境界 10 天，共 15 境 150 天；每天提升四项基础属性 0.5%。
官服每天最多提升 6 天（小境界），本机同样按自然日计 6 天。

表结构独立于 summons，避免动到既有列；守护删除时随外键一起清掉。
"""
import random

from native946_level_exp import jing_step_cost

MAX_LEVEL = 15
MAX_DAY = 10
STEPS_PER_LEVEL = 10
MAX_STEPS = MAX_LEVEL * STEPS_PER_LEVEL  # 150 天 = 拾伍境拾天
BONUS_PER_MILLE_PER_STEP = 5  # 每天四项基础属性 +0.5%
# 每个自然日最多提升 30 天 = 贰境拾天（实机要求，原先 6 天太慢）。
DAILY_STEPS = 30
# 化境每升一级（一天）的加点，按面板底部提示：4~8 点守护属性、1~2 点抗性。
# 点数直接落到四项属性和十项抗性上（面板「总点数=各行之和」），不再放进
# summons.points 可分配池。
ATTR_PER_STEP = (4, 8)
RESIST_PER_STEP = (1, 2)
# 旧口径每天 +10 点属性，迁移时用它在 summons.points 里认出属于化境的那部分。
LEGACY_POINT_PER_STEP = 10
RESIST_CAP = 115
# 守护化境面板（2808）的四项与十项抗性。客户端 init 按下面这组固定键名取值：
# 属性 Cor/Mag/Str/Spe，抗性 FirePoint…GushuPoint。以前发的是中文名，客户端
# 一个都取不到，所以「总点数有值、各行全是 0」。
ATTR_KEYS = ('Cor', 'Mag', 'Str', 'Spe')
ATTR_NAMES = ('根骨', '灵性', '力量', '敏捷')
RESIST_KEYS = ('Fire', 'Water', 'Wind', 'Thunder', 'Poison',
               'Seal', 'Disorder', 'Faint', 'Gushu', 'Absorb')
RESIST_NAMES = ('抗火', '抗水', '抗风', '抗雷', '抗毒伤害',
                '抗封', '抗混', '抗睡', '抗蛊', '抗吸')
RESIST_FIELDS = ('FirePoint', 'WaterPoint', 'WindPoint', 'ThunderPoint', 'PoisonAttPoint',
                 'SealPoint', 'DisorderPoint', 'FaintPoint', 'GushuPoint', 'AbsorbPoint')


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_jing (
        summon_id INTEGER PRIMARY KEY REFERENCES summons(id) ON DELETE CASCADE,
        level INTEGER NOT NULL DEFAULT 0,
        day INTEGER NOT NULL DEFAULT 0,
        stamp TEXT,
        daily INTEGER NOT NULL DEFAULT 0,
        credited INTEGER NOT NULL DEFAULT 0,
        resist TEXT,
        awarded INTEGER NOT NULL DEFAULT 0,
        migrated INTEGER NOT NULL DEFAULT 0,
        attrs TEXT)''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(native_guardian_jing)')}
    legacy = 'stamp' not in columns
    if legacy:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN stamp TEXT')
    if 'daily' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN daily INTEGER NOT NULL DEFAULT 0')
    if 'credited' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN credited INTEGER NOT NULL DEFAULT 0')
    if 'resist' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN resist TEXT')
    if 'awarded' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN awarded INTEGER NOT NULL DEFAULT 0')
    if 'migrated' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN migrated INTEGER NOT NULL DEFAULT 0')
    if 'attrs' not in columns:
        db.execute('ALTER TABLE native_guardian_jing ADD COLUMN attrs TEXT')
    if legacy:
        # 旧库 day=0 表示该境的第 10 天，入库前折算成 1-10 的新口径。
        db.execute('UPDATE native_guardian_jing SET day=? WHERE day=0 AND level>0', (MAX_DAY,))
        db.execute('UPDATE native_guardian_jing SET level=1 WHERE level=0 AND day>0')
        db.execute('UPDATE native_guardian_jing SET level=?,day=? '
                   'WHERE level>? OR (level=? AND day>?)',
                   (MAX_LEVEL, MAX_DAY, MAX_LEVEL, MAX_LEVEL, MAX_DAY))
    # 老存档的化境属性点以前只进了 summons.points 池（面板总点数有值、四行全 0），
    # 建表/迁移时把属于化境的那部分挪到四项属性上；抗性旧值原样保留。
    for row in db.execute('SELECT summon_id FROM native_guardian_jing WHERE migrated=0').fetchall():
        _migrate_legacy(db, int(row[0]))
    # 还没记过账的天数按现行口径补发（幂等），避免「化境了却一点属性/抗性都没拿到」。
    for row in db.execute('SELECT summon_id FROM native_guardian_jing').fetchall():
        award(db, int(row[0]), ensure=False)


def record(db, sid):
    """读取某只守护的化境进度；表未建立时按未入化境处理。"""
    try:
        row = db.execute('SELECT level,day FROM native_guardian_jing WHERE summon_id=?',
                         (sid,)).fetchone()
    except Exception:  # noqa: BLE001 - 旧库还没跑 schema
        row = None
    daily, stamp, credited, resist, awarded, migrated = 0, '', 0, {}, 0, 0
    if row:
        # 后加的列在旧库尚未迁移时不能因此把整条记录当成 0。
        try:
            extra = db.execute("SELECT coalesce(daily,0),coalesce(stamp,''),"
                               "coalesce(credited,0),resist,coalesce(awarded,0),"
                               "coalesce(migrated,0) "
                               'FROM native_guardian_jing WHERE summon_id=?', (sid,)).fetchone()
            if extra:
                daily, stamp = int(extra[0]), extra[1] or ''
                credited = int(extra[2] or 0)
                awarded = int(extra[4] or 0)
                migrated = int(extra[5] or 0)
                if extra[3]:
                    import json as _json
                    parsed = _json.loads(extra[3])
                    if isinstance(parsed, dict):
                        resist = {str(k): int(v) for k, v in parsed.items()}
        except Exception:  # noqa: BLE001 - 迁移前按今日 0 天处理
            daily, stamp, credited, resist, awarded, migrated = 0, '', 0, {}, 0, 0
    level, day = (int(row[0]), int(row[1])) if row else (0, 0)
    level = min(max(level, 0), MAX_LEVEL)
    day = min(max(day, 0), MAX_DAY)
    if level and not day:
        day = MAX_DAY
    if not level and day:
        level = 1
    steps = 0 if not level else min(MAX_STEPS, (level - 1) * STEPS_PER_LEVEL + day)
    return dict(level=level, day=day, steps=steps, maximum=MAX_STEPS, daily=daily,
                stamp=stamp, credited=credited, resist=resist,
                awarded=awarded, migrated=migrated, attrs=_read_attrs(db, sid))


def _read_attrs(db, sid):
    """化境发到四项属性上的点数分配（4 项）；旧存档没有这列时返回 None。"""
    import json as _json

    try:
        row = db.execute('SELECT attrs FROM native_guardian_jing WHERE summon_id=?',
                         (sid,)).fetchone()
    except Exception:  # noqa: BLE001 - 迁移前还没有 attrs 列
        return None
    if not row or not row[0]:
        return None
    try:
        parsed = _json.loads(row[0])
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(parsed, list) or len(parsed) != 4:
        return None
    return [max(0, int(value)) for value in parsed]


def _write_attrs(db, sid, attrs):
    import json as _json

    db.execute('UPDATE native_guardian_jing SET attrs=? WHERE summon_id=?',
               (_json.dumps([int(value) for value in attrs], separators=(',', ':')), sid))


def label(level, day):
    return '未入化境' if not level and not day else '%d境%d天' % (level, day)


def write(db, sid, level, day):
    """写入化境进度；0 境 0 天视为清空。"""
    level, day = int(level), int(day)
    if not level and not day:
        schema(db)
        db.execute('DELETE FROM native_guardian_jing WHERE summon_id=?', (sid,))
        return record(db, sid)
    if not level:
        level, day = 1, day
    if not day:
        day = MAX_DAY
    if not 1 <= level <= MAX_LEVEL or not 1 <= day <= MAX_DAY:
        raise ValueError('化境需为 1-%d 境、1-%d 天。' % (MAX_LEVEL, MAX_DAY))
    schema(db)
    db.execute('INSERT INTO native_guardian_jing(summon_id,level,day) VALUES(?,?,?) '
               'ON CONFLICT(summon_id) DO UPDATE SET level=excluded.level,day=excluded.day',
               (sid, level, day))
    return award(db, sid)[0]


def step_cost(steps):
    """把化境从第 steps 天提到第 steps+1 天所需的守护经验。

    与人物化境同一曲线：第 1 天 1.1 亿，之后每天 +0.1 亿（用户 2026-12-17 指定）。
    """
    return jing_step_cost(steps)


def bonus_per_mille(row):
    """化境对气血、法力、攻击、速度的加成（千分比）。"""
    steps = int((row or {}).get('steps', 0))
    return steps * BONUS_PER_MILLE_PER_STEP


# 化境抗性点落到战斗属性上的换算，取 native946_training.POINT_EFFECTS 的同一口径。
# 十项抗性里 AbsorbPoint（抗吸）在人物表里没有对应条目，按守护抗吸法落到 ReMpAbsorb。
RESIST_POINT_ATTR = {'Fire': 'FirePoint', 'Water': 'WaterPoint', 'Wind': 'WindPoint',
                     'Thunder': 'ThunderPoint', 'Poison': 'PoisonPoint', 'Seal': 'SealPoint',
                     'Disorder': 'DisorderPoint', 'Faint': 'FaintPoint', 'Gushu': 'GushuPoint',
                     'Absorb': 'AbsorbPoint'}


def modifiers(row, db, sid):
    """把化境加成叠到守护已算好的四项基础属性上，抗性点折算成 Re* 抗性。"""
    state = record(db, sid)
    result = {}
    per_mille = bonus_per_mille(state)
    if per_mille:
        factor = 1000 + per_mille
        result.update(hpmax=int(row['hpmax']) * factor // 1000,
                      mpmax=int(row.get('mpmax', 0)) * factor // 1000,
                      attack=int(row['attack']) * factor // 1000,
                      initiative=int(row.get('initiative', 0)) * factor // 1000)
    resist = state.get('resist') or {}
    if resist:
        from native946_training import POINT_EFFECTS
        for key, value in resist.items():
            attr = RESIST_POINT_ATTR.get(key)
            effect = POINT_EFFECTS.get(attr)
            if effect is None and key == 'Absorb':
                effect = ('ReMpAbsorb', 1)
            if effect and effect[0] and value:
                result[effect[0]] = result.get(effect[0], 0) + int(value) * effect[1]
    return result


def _roll_step():
    """一级的加点：4~8 点属性随机分到四项，1~2 点抗性随机落到十项。"""
    total = random.randint(*ATTR_PER_STEP)
    increments = [0, 0, 0, 0]
    for _ in range(total):
        increments[random.randrange(4)] += 1
    keys = [RESIST_KEYS[random.randrange(len(RESIST_KEYS))]
            for _ in range(random.randint(*RESIST_PER_STEP))]
    return increments, keys


def describe_awards(events):
    """把 award() 的逐级明细拼成「根骨+2 灵性+1 抗风+1」的提示文本。"""
    if not events:
        return ''
    attrs = [0, 0, 0, 0]
    resists = {}
    for increments, keys in events:
        for index, value in enumerate(increments):
            attrs[index] += value
        for key in keys:
            resists[key] = resists.get(key, 0) + 1
    parts = ['%s+%d' % (ATTR_NAMES[index], value)
             for index, value in enumerate(attrs) if value]
    parts += ['%s+%d' % (RESIST_NAMES[RESIST_KEYS.index(key)], value)
              for key, value in resists.items()]
    return ' '.join(parts)


def _migrate_legacy(db, sid):
    """一次性迁移：把旧口径塞进 summons.points 的化境属性点挪到四项属性上。

    旧 credit() 每级往池里加 10 点，credited 记的正是已发级数；池里可能还有
    升级加点，所以只挪 min(pool, credited*10) 这部分，剩下的留给加点面板。
    抗性旧值（每级 3 点轮转）已经在 resist 里，原样保留。
    """
    row = record(db, sid)
    credited = int(row.get('credited') or 0)
    pet = db.execute('SELECT points FROM summons WHERE id=?', (sid,)).fetchone()
    if pet is None:
        db.execute('UPDATE native_guardian_jing SET migrated=1 WHERE summon_id=?', (sid,))
        return
    move = min(int(pet['points'] or 0), credited * LEGACY_POINT_PER_STEP) if credited else 0
    if move:
        base, rem = divmod(move, 4)
        increments = [base + (1 if index < rem else 0) for index in range(4)]
        db.execute('UPDATE summons SET cor=cor+?,mag=mag+?,strength=strength+?,'
                   'speed=speed+?,points=points-? WHERE id=?', (*increments, move, sid))
        # 这批点就是旧口径下化境发到四项上的，记成化境分配，面板与重悟都认它。
        _write_attrs(db, sid, increments)
    db.execute('UPDATE native_guardian_jing SET awarded=?,migrated=1 WHERE summon_id=?',
               (credited, sid))


def migrate_all(progression):
    """进场时把所有化境档案补迁移/补发一次。

    打开面板的收包路径被包在只读事务里（storage.transaction(write=False)），
    在只读事务里再开写事务会直接抛 RuntimeError，所以迁移放到登录/进场阶段，
    面板只负责读。只有在真的存在未迁移或未记账的行时才拿写锁。
    """
    with progression.transaction(write=False) as db:
        try:
            pending = db.execute('SELECT 1 FROM native_guardian_jing '
                                 'WHERE migrated=0 OR awarded<steps LIMIT 1').fetchone()
        except Exception:
            pending = True
        if not pending:
            return 0
    from native946_storage import StorageBusy
    try:
        with progression.transaction() as db:
            schema(db)
    except (RuntimeError, StorageBusy):
        # 已经处在只读事务里（某些进场/同步路径）或外部正持有存档写锁时，
        # 这次跳过迁移，等下一次真正可写再补，避免只读/排队中的收包被繁忙打断。
        return 0
    return 1


def award(db, sid, steps=None, ensure=True):
    """按化境天数发放属性/抗性点，返回 (最新记录, 本次逐级明细)。

    每级 4~8 点守护属性随机落到根骨/灵性/力量/敏捷，1~2 点抗性随机落到
    十项抗性；直接写进 summons 四维和本表 resist，面板总点数就是各行之和。
    """
    import json as _json

    if ensure:
        schema(db)
    row = record(db, sid)
    target = int(row['steps'] if steps is None else steps)
    awarded = int(row.get('awarded') or 0)
    attrs = row.get('attrs')
    if attrs is None:
        # 旧存档只记了已发天数、没记逐级怎么分的。那些点数当年已经加进四维，
        # 这里按同一发放规则重放一次，只补分配记录（不再加属性），供面板和重悟用。
        attrs = [0, 0, 0, 0]
        for _ in range(awarded):
            increments, _keys = _roll_step()
            for index, value in enumerate(increments):
                attrs[index] += value
        _write_attrs(db, sid, attrs)
        row = dict(row, attrs=attrs)
    if awarded and not row.get('resist'):
        # 旧版「境悟重生」把抗性清空又没留记录：已发天数还在，按同规则补回。
        resist = {}
        for _ in range(awarded):
            for key in _roll_step()[1]:
                if resist.get(key, 0) < RESIST_CAP:
                    resist[key] = resist.get(key, 0) + 1
        db.execute('UPDATE native_guardian_jing SET resist=? WHERE summon_id=?',
                   (_json.dumps(resist, separators=(',', ':')), sid))
        row = dict(row, resist=resist)
    if target <= awarded:
        return row, []
    pet = db.execute('SELECT id FROM summons WHERE id=?', (sid,)).fetchone()
    if pet is None:
        return row, []
    resist = dict(row.get('resist') or {})
    totals = [0, 0, 0, 0]
    events = []
    for _ in range(target - awarded):
        increments, keys = _roll_step()
        for index, value in enumerate(increments):
            totals[index] += value
        applied = []
        for key in keys:
            if resist.get(key, 0) < RESIST_CAP:
                resist[key] = resist.get(key, 0) + 1
                applied.append(key)
        events.append((tuple(increments), applied))
    db.execute('UPDATE summons SET cor=cor+?,mag=mag+?,strength=strength+?,speed=speed+? '
               'WHERE id=?', (*totals, sid))
    attrs = [attrs[index] + totals[index] for index in range(4)]
    db.execute('UPDATE native_guardian_jing SET awarded=?,resist=?,attrs=? WHERE summon_id=?',
               (target, _json.dumps(resist, separators=(',', ':')),
                _json.dumps(attrs, separators=(',', ':')), sid))
    return record(db, sid), events


def credit(db, sid, steps=None, ensure=True):
    """兼容旧调用：只返回记录，发放逻辑见 award()。"""
    return award(db, sid, steps=steps, ensure=ensure)[0]


def reset_attrs(db, sid):
    """境悟重生（属性）：四维回到等级基线，已加点数退回守护潜能点池。

    与升级加点一致：守护每级四维各 +1，超出 level 的部分都是可重置的加点
    （含化境发放的属性点，重置后同样回到可分配池）。化境的分配记录一并清空，
    但不动 awarded，避免重复领取。
    """
    pet = db.execute('SELECT level,cor,mag,strength,speed FROM summons WHERE id=?',
                     (sid,)).fetchone()
    if pet is None:
        raise ValueError('守护不存在。')
    level = int(pet['level'] or 0)
    attrs = [int(pet[key] or 0) for key in ('cor', 'mag', 'strength', 'speed')]
    refund = sum(value - level for value in attrs if value > level)
    reset = [value if value < level else level for value in attrs]
    if not refund:
        return 0
    db.execute('UPDATE summons SET cor=?,mag=?,strength=?,speed=?,points=points+? WHERE id=?',
               (*reset, refund, sid))
    schema(db)
    _write_attrs(db, sid, [0, 0, 0, 0])
    return refund


def reroll_attrs(db, sid):
    """境悟重生（守护属性重悟）：总数不变，把化境发到的点数重新随机分到四项。

    只动化境发放的那部分（本表 attrs 记的分配），升级加点与封圣前的加点不动。
    返回 (old, new, total)，old/new 都是列表 [根骨,灵性,力量,敏捷]。
    """
    schema(db)
    row = record(db, sid)
    attrs = row.get('attrs')
    if attrs is None:
        award(db, sid, ensure=False)
        attrs = record(db, sid).get('attrs') or [0, 0, 0, 0]
    old = list(attrs)
    total = sum(old)
    if not total:
        return old, old, 0
    if db.execute('SELECT 1 FROM summons WHERE id=?', (sid,)).fetchone() is None:
        raise ValueError('守护不存在。')
    new = [0, 0, 0, 0]
    for _ in range(total):
        new[random.randrange(4)] += 1
    db.execute('UPDATE summons SET cor=cor+?,mag=mag+?,strength=strength+?,speed=speed+? '
               'WHERE id=?',
               (new[0] - old[0], new[1] - old[1], new[2] - old[2], new[3] - old[3], sid))
    _write_attrs(db, sid, new)
    return old, new, total


def reroll_resists(db, sid):
    """境悟重生（守护抗性重悟）：总数不变，把化境抗性点重新随机落到十项。

    返回 (old, new, total)，old/new 都是 dict{ResistKey:value}。
    """
    schema(db)
    row = record(db, sid)
    old = dict(row.get('resist') or {})
    total = sum(old.values())
    if not total:
        return old, old, 0
    new = {}
    for _ in range(total):
        keys = [key for key in RESIST_KEYS if new.get(key, 0) < RESIST_CAP]
        if not keys:
            break
        key = keys[random.randrange(len(keys))]
        new[key] = new.get(key, 0) + 1
    import json as _json
    db.execute('UPDATE native_guardian_jing SET resist=? WHERE summon_id=?',
               (_json.dumps(new, separators=(',', ':')), sid))
    return old, new, sum(new.values())


def reset_resists(db, sid):
    """境悟重生（抗性）：清空化境抗性加点，回到未加状态；不动 awarded/steps。"""
    schema(db)
    row = db.execute('SELECT resist FROM native_guardian_jing WHERE summon_id=?',
                     (sid,)).fetchone()
    if row is None or not row['resist']:
        return 0
    import json as _json
    try:
        resist = _json.loads(row['resist'])
    except Exception:  # noqa: BLE001
        resist = {}
    total = sum(int(value) for value in resist.values()) if isinstance(resist, dict) else 0
    if total:
        db.execute('UPDATE native_guardian_jing SET resist=? WHERE summon_id=?',
                   (_json.dumps({}, separators=(',', ':')), sid))
    return total


def panel_data(db, sid):
    """守护化境面板（2808）要的两段「总点数 / 分配表」。

    四行只发化境发放到四项属性上的分配（本表 attrs 记的），封圣 185 级之前
    升级加的属性点不算进来；抗性十项取本表记的分配值。总点数按实机面板写成
    「已获得/上限」，上限是已提升天数 × 每天最多 8 点属性、2 点抗性。
    """
    row = record(db, sid)
    attrs = row.get('attrs') or [0, 0, 0, 0]
    resist = dict(row.get('resist') or {})
    steps = int(row.get('steps') or 0)
    attrs_total = sum(attrs)
    resist_total = sum(resist.values())
    return dict(row=row, attrs=attrs, attr_total=attrs_total,
                attr_cap=max(steps * ATTR_PER_STEP[1], attrs_total),
                resists=resist, resist_total=resist_total,
                resist_cap=max(steps * RESIST_PER_STEP[1], resist_total))


def advance(db, sid, pet):
    """提升一天化境，按当前天数扣守护经验；每天最多 30 天。"""
    from native946_role_systems import day as today

    if not pet.get('sanctification'):
        raise ValueError('守护需要先封圣才能开始化境。')
    current = record(db, sid)
    if current['steps'] >= MAX_STEPS:
        raise ValueError('该守护已到化境上限（%d境%d天）。' % (MAX_LEVEL, MAX_DAY))
    stamp = today()
    daily = current['daily'] if current['stamp'] == stamp else 0
    if daily >= DAILY_STEPS:
        raise ValueError('今日化境已提升%d天，明天再来。' % DAILY_STEPS)
    cost = step_cost(current['steps'])
    if pet['experience'] < cost:
        raise ValueError('守护经验不足%d点，无法提升化境。' % cost)
    steps = current['steps'] + 1
    level = (steps - 1) // STEPS_PER_LEVEL + 1
    day = (steps - 1) % STEPS_PER_LEVEL + 1
    schema(db)
    db.execute('UPDATE summons SET experience=experience-? WHERE id=?', (cost, sid))
    db.execute('INSERT INTO native_guardian_jing(summon_id,level,day,stamp,daily) VALUES(?,?,?,?,?) '
               'ON CONFLICT(summon_id) DO UPDATE SET level=excluded.level,day=excluded.day,'
               'stamp=excluded.stamp,daily=excluded.daily',
               (sid, level, day, stamp, daily + 1))
    row, events = award(db, sid)
    row = dict(row, award=events)
    return cost, row