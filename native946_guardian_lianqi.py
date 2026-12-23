"""守护炼气四个原生页签：物品炼气、护驾归元、守护凝神、守护化生。

协议、界面、物品编号和参与条件来自 946 客户端；费用、经验、产量、成功率和
额外加成来自本机规则文件 native946_guardian_lianqi_data.json，并随数据标注。
"""
import json
from pathlib import Path
from secrets import choice, randbelow
from time import time

from native946_codec import packet, text_notice
from native946_growth import species

DATA = json.loads(Path(__file__).with_name('native946_guardian_lianqi_data.json').read_text('utf8'))
REQUESTS = {869, 870, 1933, 1934, 1938, 1939, 1940, 1941}
WRITES = {869, 870, 1934, 1941}
MIX = DATA['mix']
MERGE = DATA['merge']
BOOST = DATA['boost']
PILLS = DATA['pills']

PILL_TYPES = {int(kind): meta for kind, meta in PILLS['types'].items()}
PILL_KINDS = set(PILL_TYPES)
FORGE_KINDS = {DATA['items'][name] for name in
               ('ordinary_dew', 'super_dew', 'dragon_bone_cleanse')} | {DATA['items']['dragon_bone']['type']} | PILL_KINDS
PILL_NAMES = {45969: '血凝丹·地', 45970: '法凝丹·地', 45971: '力凝丹·地', 45972: '速凝丹·地',
              45973: '血凝丹·天', 45974: '法凝丹·天', 45975: '力凝丹·天', 45976: '速凝丹·天'}
ITEM_META = {
    '6015': dict(name='金柳露', icon=5215, max_stack=99, trade_flag=1,
                 desc='炼妖之物。与未转守护炼气，使其回到初始状态。'),
    '6035': dict(name='龙之骨', icon=5245, max_stack=99, trade_flag=1,
                 desc='可以提升守护成长率和初值。与守护进行炼气使用。'),
    '6037': dict(name='超级金柳露', icon=5247, max_stack=99, trade_flag=1,
                 desc='使守护初值最大并获得高成长。与守护进行炼气使用。'),
    '45794': dict(name='琉璃光', icon=6436, max_stack=10, trade_flag=1,
                  desc='去除守护的全部龙之骨效果。与守护进行炼气使用。'),
}
# 丹药图标取 item.wdf 的 item40 宝珠美术；7427 起的旧占位 ID 在客户端不存在。
PILL_ICONS = {45969: 5219, 45970: 5221, 45971: 5222, 45972: 5220,
              45973: 5236, 45974: 5226, 45975: 5233, 45976: 5229}
for _kind, _meta in PILL_TYPES.items():
    ITEM_META[str(_kind)] = dict(name=PILL_NAMES[_kind], icon=PILL_ICONS[_kind], max_stack=99,
                                 trade_flag=1, desc='守护凝神所得，可为守护提升能力。与守护进行炼气使用。')

# 让背包同步拿到原生名称和图标，避免出现“物品45969”式的占位名。
from native946_progression import DATA as PROGRESSION_DATA
PROGRESSION_DATA['items'].update(ITEM_META)


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_fate (
        summon_id INTEGER PRIMARY KEY REFERENCES summons(id) ON DELETE CASCADE,
        fate INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_mix_pills (
        summon_id INTEGER PRIMARY KEY REFERENCES summons(id) ON DELETE CASCADE,
        slots TEXT NOT NULL DEFAULT '[]')''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(summons)')}
    for name in ('alter_hp', 'alter_mp', 'alter_attack', 'alter_speed',
                 'mix_pill_hp', 'mix_pill_mp', 'mix_pill_attack', 'mix_pill_speed'):
        if name not in columns:
            db.execute('ALTER TABLE summons ADD COLUMN ' + name + ' INTEGER NOT NULL DEFAULT 0')


def fate(db, sid, default=None):
    row = db.execute('SELECT fate FROM native_guardian_fate WHERE summon_id=?', (sid,)).fetchone()
    if row is not None:
        return row[0]
    return MERGE['fate_default'] if default is None else default


def pill_slots(db, sid):
    """十个原生孔位（按位置存）；None 表示该孔已开但还没有丹药。
    低阶只能进前四孔，高阶只能进后六孔。"""
    row = db.execute('SELECT slots FROM native_guardian_mix_pills WHERE summon_id=?', (sid,)).fetchone()
    return json.loads(row[0]) if row else []


def pill_capacity(pet):
    kind = species(pet['type'])['kind']
    return PILLS['capacity_by_kind'].get(str(kind), PILLS['capacity_by_kind']['default'])


def pill_digit(kind):
    """0/1 是地/天阶空孔；2-5、6-9 才是血/法/力/速丹药。"""
    meta = PILL_TYPES[int(kind)]
    return str(2 + (meta['stage'] - 1) * 4 + meta['category'])


PILL_SLOT_COUNT = 10


def mix_pill_str(slots, capacity):
    # 0x0110EE1D 常量表：'1'→905 是开孔金环、'0'→906 是封孔灰珠。
    # 串固定 10 位：前 capacity 位开孔，其余封孔，已镶嵌的位置写丹药数字，
    # 于是面板上开孔在前、封印孔在后。
    result = ['1' if index < capacity else '0' for index in range(PILL_SLOT_COUNT)]
    for index, row in enumerate(slots[:capacity]):
        if not row:
            continue
        # 重新由丹药类型计算，兼容首版误存为 0-7 的 digit。
        result[index] = pill_digit(row['type'])
    return ''.join(result)


def pill_text(pet, slots):
    return '、'.join('%d孔%s' % (index, PILL_NAMES[row['type']]) for index, row in enumerate(slots, 1) if row)


# 提示面板正文的配色取自官方截图（原色）：血=红、法=蓝、力=黄、速=绿；
# 空孔与锁定孔统一深灰，放大后即为玩家看到的“黑色”文字。
PILL_COLORS = {0: '#ce04040', 1: '#c499aee', 2: '#ceecd49', 3: '#c54d93e'}
TIP_NEUTRAL = '#c787878'
TIP_BONUS = '#cffffff'
# 孔位圈图标是客户端原生 emote/897-906（ui.wd2 卷），字符表见
# native946_ningshen_icons.DIGIT_ICONS：'1'=开孔金环、'0'=封孔灰珠。
from native946_ningshen_icons import DIGIT_ICONS
TIP_ICONS = {'empty': DIGIT_ICONS['1'], 'sealed': DIGIT_ICONS['0']}


def pill_effect_percent(slots):
    """按已镶嵌颗数取“所有凝神丹效果提升”：5 颗 +10%、8 颗 +20%、10 颗 +30%。"""
    count = sum(1 for row in slots if row)
    percent = 0
    for need, basis_points in PILLS['effect_basis_points_by_count'].items():
        if count >= int(need):
            percent = max(percent, basis_points // 100)
    return percent


def pill_tip_line(pet, slots, index):
    # 采用客户端的富文本内联图标（#e%d）与颜色码（#cRRGGBB），与官方面板一致。
    capacity = pill_capacity(pet)
    if index > capacity:
        return '%s#e%d不可用' % (TIP_NEUTRAL, TIP_ICONS['sealed'])
    row = slots[index - 1] if index <= len(slots) else None
    if not row:
        stage_text = '地' if index <= 4 else '天'
        extra = {5: '（所有凝神丹效果提升10%）', 8: '（所有凝神丹效果提升20%）',
                 10: '（所有凝神丹效果提升30%）'}.get(index, '')
        return '%s#e%d凝神丹位·%s%s' % (TIP_NEUTRAL, TIP_ICONS['empty'], stage_text, extra)
    meta = PILL_TYPES[row['type']]
    stat = {'hpmax': '气血', 'mpmax': '法力', 'attack': '攻击', 'initiative': '速度'}[meta['stat']]
    icon = DIGIT_ICONS[pill_digit(row['type'])]
    # 明面只写丹药基础数值，括号里是按已镶颗数累计的“所有凝神丹效果提升”。
    percent = pill_effect_percent(slots)
    suffix = '%s（+%d%%）' % (TIP_BONUS, percent) if percent > 0 else ''
    return '%s#e%d%s：%s+%d%s' % (PILL_COLORS[meta['category']], icon, PILL_NAMES[row['type']],
                                 stat, int(meta['amount']), suffix)


def pill_tips_text(pet, slots):
    """dlg_ningshen_tips.show_detail 追加的正文：固定 10 行，行间用 '#r'。
    面板标题与服用规则由客户端本地拼接（0x010D169B）。"""
    return '#r'.join(pill_tip_line(pet, slots, index) for index in range(1, 11))


def merge_rates(db, pet):
    amity = min(int(pet['amity']), MERGE['amity_cap'])
    amity_rate = amity * MERGE['amity_rate_max_basis_points'] // MERGE['amity_cap']
    remaining = max(0, MERGE['fate_max'] - fate(db, pet['id']))
    fate_rate = remaining * MERGE['fate_rate_max_basis_points'] // max(1, MERGE['fate_max'])
    total = min(MERGE['total_rate_cap_basis_points'],
                MERGE['base_rate_basis_points'] + amity_rate + fate_rate)
    return amity_rate, fate_rate, total


class GuardianLianqi:
    def __init__(self, game):
        self.g = game
        self.p = game.progression
        self.s = game.summons

    # ---------- 共用校验 ----------
    def _owned(self, db, sid):
        return self.s._owned(db, sid)

    def _material(self, db, sid, *, kinds, action, rebirth=None):
        from native946_guardian_chamber import AVAILABLE
        row = db.execute('SELECT * FROM summons WHERE id=? AND character_id=? AND ' + AVAILABLE,
                         (sid, self.p.cid)).fetchone()
        if row is None:
            raise ValueError('守护不属于当前角色。')
        pet = dict(row)
        native = species(pet['type'])
        # kinds=None 表示不限类型（物品炼气对任何守护都可用）。
        if kinds is not None and native['kind'] not in kinds:
            raise ValueError('该守护类型不能用于' + action + '。')
        if pet['rebirth'] < (MIX['minimum_rebirth'] if rebirth is None else rebirth):
            raise ValueError('参与' + action + '的守护需要达到2转0级以上。')
        if (db.execute('SELECT 1 FROM legacy_neidan WHERE summon_id=?', (sid,)).fetchone()
                or db.execute('SELECT 1 FROM native_new_neidan WHERE summon_id=?', (sid,)).fetchone()):
            raise ValueError('请先卸下守护身上的内丹。')
        if db.execute("SELECT 1 FROM native_guardian_equipment WHERE summon_id=? AND "
                      "(category LIKE 'artifact%' OR category='ornament')", (sid,)).fetchone():
            raise ValueError('请先卸下守护身上的法宝和饰品。')
        if db.execute('SELECT 1 FROM native_guardian_jade WHERE summon_id=?', (sid,)).fetchone():
            raise ValueError('请先卸下守护身上的宝玉。')
        from native946_inventory_locks import records
        if sid in records(db, self.p.cid, 'summon'):
            raise ValueError('加锁的守护不能参与' + action + '，请先解锁。')
        return pet

    def _destroy(self, db, sid):
        db.execute('INSERT OR IGNORE INTO native_guardian_releases VALUES(?,?)', (sid, int(time())))
        db.execute('UPDATE summons SET fight=0,show=0 WHERE id=?', (sid,))

    def _give(self, db, kind, amount):
        from native946_mall_bags import pages
        from native946_inventory_locks import require_unlocked
        normal = pages(db, self.p.cid)
        limit = int(ITEM_META[str(kind)]['max_stack'])
        remaining = amount
        for row in db.execute('SELECT i.*,coalesce(e.expires,0) expires FROM inventory i '
                              'LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
                              'WHERE i.character_id=? AND i.type=? AND i.amount<? ORDER BY i.id',
                              (self.p.cid, kind, limit)).fetchall():
            if remaining <= 0:
                break
            if row['page'] not in normal or row['expires'] and row['expires'] <= time():
                continue
            try:
                require_unlocked(db, self.p.cid, row['id'])
            except ValueError:
                continue
            take = min(remaining, limit - row['amount'])
            db.execute('UPDATE inventory SET amount=amount+? WHERE id=?', (take, row['id']))
            remaining -= take
        while remaining:
            used = {(r['page'], r['slot']) for r in db.execute(
                'SELECT page,slot FROM inventory WHERE character_id=?', (self.p.cid,))}
            slot = next(((page, n) for page in normal for n in range(1, 25) if (page, n) not in used), None)
            if slot is None:
                raise ValueError('背包已满，请整理后重试；本次未消耗材料。')
            take = min(remaining, limit)
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                       (self.p.cid, kind, *slot, take))
            remaining -= take

    def _debit(self, amount):
        from native946_refinement import debit
        with self.p.transaction() as db:
            debit(db, self.p.cid, amount)

    # ---------- 护驾归元 869 ----------
    def boost(self, main_id, sub_id):
        if self.g.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if main_id == sub_id:
            raise ValueError('护驾归元需要两只不同的守护。')
        with self.p.transaction() as db:
            main = self._material(db, main_id, kinds=BOOST['guardian_kinds'], action='护驾归元', rebirth=0)
            sub = self._material(db, sub_id, kinds=BOOST['guardian_kinds'], action='护驾归元', rebirth=0)
            gain = BOOST['experience_per_level'] * int(sub['level'])
            if BOOST['include_material_experience']:
                gain += int(sub['experience'])
            self.s.add_experience(db, main_id, gain)
            self._destroy(db, sub_id)
        return self.g.defer_packets(lambda: (
            *self.p.item_packets(), *self.s.sync(),
            text_notice('护驾归元完成，主护驾获得%d点经验。' % gain)))

    # ---------- 守护凝神 1940/1938/1941 ----------
    def open_mix(self):
        with self.p.transaction(write=False) as db:
            rows = []
            for row in db.execute('SELECT * FROM summons WHERE character_id=? ORDER BY id',
                                  (self.p.cid,)).fetchall():
                try:
                    pet = self._material(db, row['id'], kinds=MIX['material_kinds'], action='凝神')
                except ValueError:
                    continue
                rows.append(pet['id'])
        percent = self.officer_percent()
        # c_open_summon_mix_panel，见 native946_proto_ids.json 的 inbound 表。
        return packet(1937, [('array', 'number'), 'string'], [rows, '血凝 +%d%%' % percent])

    def officer_percent(self):
        from native946_role_systems import state
        with self.p.transaction(write=False) as db:
            level = int(state(db, self.p.cid, 'official', {}).get('level', 0))
        return min(MIX['officer_percent_cap'], level * MIX['officer_percent_per_rank'])

    def mix_preview(self, id1, id2):
        if id1 == id2:
            raise ValueError('凝神需要两只不同的材料守护。')
        with self.p.transaction(write=False) as db:
            one = self._material(db, id1, kinds=MIX['material_kinds'], action='凝神')
            two = self._material(db, id2, kinds=MIX['material_kinds'], action='凝神')
        score = (int(one['level']) + int(two['level'])) // 2
        stage = 2 if score >= MIX['high_quality_score'] else 1
        low, high = MIX['output_ranges'][str(stage)]
        percent = self.officer_percent()
        high = high + high * percent // 100
        low = low + low * percent // 100
        cash = MIX['cash_base'] + MIX['cash_per_score'] * score
        # c_get_summon_mix_info
        return packet(1935, ['number', 'number', 'number', 'number', 'string', 'number'],
                      [id1, id2, cash, percent, '%d-%d' % (low, high), stage])

    def mix_confirm(self, id1, id2):
        if self.g.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if id1 == id2:
            raise ValueError('凝神需要两只不同的材料守护。')
        with self.p.transaction() as db:
            one = self._material(db, id1, kinds=MIX['material_kinds'], action='凝神')
            two = self._material(db, id2, kinds=MIX['material_kinds'], action='凝神')
            score = (int(one['level']) + int(two['level'])) // 2
            stage = 2 if score >= MIX['high_quality_score'] else 1
            low, high = MIX['output_ranges'][str(stage)]
            percent = self.officer_percent()
            amount = randbelow(high - low + 1) + low
            amount += amount * percent // 100
            from native946_refinement import debit
            debit(db, self.p.cid, MIX['cash_base'] + MIX['cash_per_score'] * score)
            categories = []
            for pet in (one, two):
                categories.extend(MIX['direction_categories'][str(pet['direction'])])
            category = choice(sorted(set(categories)))
            base = MIX['low_item_base'] if stage == 1 else MIX['high_item_base']
            kind = base + category
            self._give(db, kind, amount)
            self._destroy(db, id1)
            self._destroy(db, id2)
        return self.g.defer_packets(lambda: (
            *self.p.item_packets(), *self.s.sync(),
            text_notice('凝神完成，获得%d颗%s。' % (amount, PILL_NAMES[kind]))))

    # ---------- 守护化生 1933/1934 ----------
    def merge_panel(self):
        rows = []
        # 可用守护列表 = 所有满足化生条件（2转0级以上、未装备内丹/法宝/宝玉、未加锁）
        # 且类型能参与化生的守护（旧世/合成/练功区/新手）：其中只有化生公式里的
        # 特殊守护能被客户端选为主守护，其余作为辅守护材料。
        with self.p.transaction(write=False) as db:
            for row in db.execute('SELECT * FROM summons WHERE character_id=? ORDER BY id',
                                  (self.p.cid,)).fetchall():
                try:
                    pet = self._material(db, row['id'], kinds=MERGE['material_kinds'], action='化生')
                except ValueError:
                    continue
                amity_rate, fate_rate, total = merge_rates(db, pet)
                # 客户端把 amityrate/faterate 乘 100 后按 %.2f%% 显示，需要小数，
                # 而服务端的原生 number 编码只覆盖整数；这两个分项先置 0，
                # 由 totalrate 文本给出总成功率和分项，避免整包数值失真。
                rows.append(dict(id=pet['id'], cash=MERGE['cash'],
                                 fate_count_rate=fate(db, pet['id']),
                                 faterate=0, amityrate=0,
                                 totalrate='%.2f%%（亲密%.2f%% 劫数%.2f%%）' % (
                                     total / 100, amity_rate / 100, fate_rate / 100)))
        # c_open_summon_merge_panel
        return packet(1932, [('array', 'summon_merge_data')], [rows])

    def merge_confirm(self, main_id, assist1, assist2):
        if self.g.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if len({main_id, assist1, assist2}) != 3:
            raise ValueError('化生需要一只主守护和两只不同的辅守护。')
        with self.p.transaction() as db:
            main = self._material(db, main_id,
                                  kinds=(MERGE['synthetic_kind'], MERGE['wild_kind']), action='化生')
            # 官服化生公式（客户端 INFO_SUMMON_HUASHENG 同表）：只有公式里列出的特殊
            # 守护才能作为主守护；镜泉灵、紫翼鹦鹉等只能作为辅守护材料。
            products = MERGE['products'].get(str(main['type']))
            if not products:
                raise ValueError('只有化生公式中的特殊守护才能作为主守护。')
            allowed = ((MERGE['synthetic_kind'],)
                       if species(main['type'])['kind'] == MERGE['synthetic_kind']
                       else MERGE['material_kinds'])
            for sid in (assist1, assist2):
                self._material(db, sid, kinds=allowed, action='化生')
            from native946_refinement import debit
            debit(db, self.p.cid, MERGE['cash'])
            amity_rate, fate_rate, total = merge_rates(db, main)
            success = randbelow(10000) < total
            if success:
                kind = choice(products)
                self._destroy(db, main_id)
                for sid in (assist1, assist2):
                    self._destroy(db, sid)
                newsid = self.s.acquire(kind, 'guardian-merge:%d-%d-%d' % (
                    main_id, int(time()), randbelow(1 << 20)), level=MERGE['product_level'])
            else:
                for sid in (assist1, assist2):
                    self._destroy(db, sid)
                left = max(0, fate(db, main_id) - MERGE['failure_fate_reduction'])
                db.execute('INSERT INTO native_guardian_fate VALUES(?,?) ON CONFLICT(summon_id) '
                           'DO UPDATE SET fate=excluded.fate', (main_id, left))
        if success:
            return self.g.defer_packets(lambda: (
                *self.p.item_packets(), *self.s.sync(),
                text_notice('化生成功，获得新守护：%s。' % self.s.get(newsid)['name'])))
        return self.g.defer_packets(lambda: (
            *self.p.item_packets(), *self.s.sync(),
            text_notice('化生失败，辅守护已消耗，主守护保留并降低劫数。')))

    # ---------- 物品炼气 870 ----------
    def item_forge(self, sid, ids):
        if self.g.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if not ids or len(ids) != len(set(ids)):
            raise ValueError('炼气材料列表无效；本次未消耗。')
        with self.p.transaction() as db:
            items = []
            from native946_mall_bags import pages
            from native946_inventory_locks import require_unlocked
            normal = pages(db, self.p.cid)
            for iid in ids:
                row = db.execute('SELECT i.*,coalesce(e.expires,0) expires FROM inventory i '
                                 'LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
                                 'WHERE i.id=? AND i.character_id=?', (iid, self.p.cid)).fetchone()
                if row is None or row['page'] not in normal:
                    raise ValueError('炼气材料不在当前角色的有效背包中；本次未消耗。')
                if row['expires'] and row['expires'] <= time():
                    raise ValueError('炼气材料已经到期；本次未消耗。')
                if int(row['type']) not in FORGE_KINDS:
                    raise ValueError('该物品不能用于守护炼气；本次未消耗。')
                require_unlocked(db, self.p.cid, iid)
                items.append(dict(row))
            kinds = {int(item['type']) for item in items}
            if kinds & PILL_KINDS:
                # 凝神丹是守护自身培养，不是“凝神材料”消耗；原生操作不要求卸内丹/装备。
                pet = self._owned(db, sid)
                from native946_inventory_locks import records
                if sid in records(db, self.p.cid, 'summon'):
                    raise ValueError('加锁的守护不能参与物品炼气，请先解锁。')
                if len(kinds) != 1:
                    raise ValueError('一次炼气只能使用同一品质的凝神丹；本次未消耗。')
                result = self._use_pills(db, pet, items)
            else:
                # 物品炼气不限守护类型：境/名将/高级等任何守护都能吃金柳露、龙之骨等。
                pet = self._material(db, sid, kinds=None, action='物品炼气', rebirth=0)
                if len(kinds) != 1:
                    raise ValueError('一次炼气只能使用同一种材料；本次未消耗。')
                result = self._use_material(db, pet, items, kinds.pop())
        return self.g.defer_packets(lambda: (
            *self.p.item_packets(), *self.s.sync(),
            # 属性面板只在收到 706 时重建，道具栏靠 714 的 on_summon_update 刷新，
            # 713/714/706 一起重发，镶嵌成功或失败都能立刻更新孔位条。
            *self.s.info_packets(sid, refresh_appearance=True), text_notice(result)))

    def _use_material(self, db, pet, items, kind):
        from native946_mall_uses import consume
        item = items[0]
        if kind == DATA['items']['dragon_bone']['type']:
            # 官服规则（客户端提示）：每只守护最多炼化3根龙之骨；每根提高成长率0.01
            # 并增加四项初值（alter_*），不是只累加数量。
            limit = DATA['items']['dragon_bone']['max_count']
            used = int(pet.get('longgu') or 0)
            remaining = max(0, limit - used)
            if remaining == 0:
                raise ValueError('该守护已经炼化%d根龙之骨，无法继续使用。' % limit)
            chosen = items[:remaining]
            count = len(chosen)
            fields = DATA['items']['dragon_bone']['initial_alter_per_count']
            db.execute('UPDATE summons SET longgu=longgu+?,alter_hp=alter_hp+?,alter_mp=alter_mp+?,'
                       'alter_attack=alter_attack+?,alter_speed=alter_speed+? WHERE id=?',
                       (count, fields['hp'] * count, fields['mp'] * count,
                        fields['attack'] * count, fields['speed'] * count, pet['id']))
            for row in chosen:
                consume(db, row, 1)
            return '已使用%d根龙之骨。' % count
        if kind == DATA['items']['dragon_bone_cleanse']:
            db.execute('UPDATE summons SET longgu=0,alter_hp=0,alter_mp=0,alter_attack=0,alter_speed=0 '
                       'WHERE id=?', (pet['id'],))
            consume(db, item, 1)
            return '已清除该守护的全部龙之骨效果。'
        native = species(pet['type'])
        if kind == DATA['items']['ordinary_dew']:
            if pet['rebirth'] or pet['ascension']:
                raise ValueError('金柳露只能用于未转生守护；本次未消耗。')
            self._reset_initial(db, pet, native)
            grant = pet['grant_key']
            if grant.startswith('capture:'):
                db.execute('UPDATE summons SET grant_key=? WHERE id=?',
                           ('guardian-dew:' + str(item['id']), pet['id']))
            consume(db, item, 1)
            return '金柳露炼气完成，该守护已回到初始状态。'
        if kind == DATA['items']['super_dew']:
            self._reset_initial(db, pet, native)
            level = 120 if pet['ascension'] else 1
            db.execute('UPDATE summons SET level=?,experience=0 WHERE id=?', (level, pet['id']))
            consume(db, item, 1)
            return '超级金柳露炼气完成，守护初值达到最大并重新成长。'
        raise ValueError('该物品不能用于守护炼气；本次未消耗。')

    def _reset_initial(self, db, pet, native):
        db.execute('UPDATE summons SET initial_hp_adj=?,initial_mp_adj=?,initial_attack_adj=?,'
                   'initial_speed_adj=?,growth_base=? WHERE id=?',
                   (native['hp_max'], native['mp_max'], native['att_max'], native['dod_max'],
                    native['grow_max'] * 10, pet['id']))

    def _use_pills(self, db, pet, items):
        from native946_mall_uses import consume
        slots = pill_slots(db, pet['id'])
        capacity = pill_capacity(pet)
        changes = []
        for item in items:
            meta = PILL_TYPES[int(item['type'])]
            index = self._free_pill_slot(slots, capacity, meta['stage'])
            if index is None:
                raise ValueError('凝神丹镶嵌已满：' + ('前4个孔位都已镶嵌。' if meta['stage'] == 1
                                 else '后6个孔位都已镶嵌。'))
            while len(slots) < index - 1:
                slots.append(None)
            consume(db, item, 1)
            if randbelow(10000) >= PILLS['success_basis_points_by_slot'][index - 1]:
                # 失败只消耗这一颗，孔位留空可重试，不影响其他孔位。
                changes.append('第%d孔镶嵌失败' % index)
                continue
            # 只记录丹药基础数值；加成到属性时再按“已镶颗数”统一折算。
            row = dict(type=int(item['type']), stage=meta['stage'],
                       digit=pill_digit(item['type']),
                       amount=int(meta['amount']))
            slots.append(row)
            changes.append('第%d孔镶嵌%s' % (index, PILL_NAMES[row['type']]))
        db.execute('INSERT INTO native_guardian_mix_pills VALUES(?,?) ON CONFLICT(summon_id) '
                   'DO UPDATE SET slots=excluded.slots',
                   (pet['id'], json.dumps(slots, ensure_ascii=False)))
        self._recalc_pills(db, pet['id'])
        return '凝神丹镶嵌：' + '，'.join(changes) + '。'

    @staticmethod
    def _free_pill_slot(slots, capacity, stage):
        """按位置取该阶第一个空孔：低阶 1-4，高阶 5-10，且不超过孔位数。"""
        allowed = range(1, 5) if stage == 1 else range(5, 11)
        occupied = {position + 1 for position, row in enumerate(slots) if row}
        for position in allowed:
            if position <= capacity and position not in occupied:
                return position
        return None

    def _recalc_pills(self, db, sid):
        """按孔位表整体重算凝神丹加成：基础值之和 × （1 + 已镶颗数加成）。"""
        slots = pill_slots(db, sid)
        percent = pill_effect_percent(slots)
        totals = {'hpmax': 0, 'mpmax': 0, 'attack': 0, 'initiative': 0}
        for row in slots:
            if row:
                meta = PILL_TYPES[int(row['type'])]
                totals[meta['stat']] += int(meta['amount'])
        for stat, column in (('hpmax', 'mix_pill_hp'), ('mpmax', 'mix_pill_mp'),
                             ('attack', 'mix_pill_attack'), ('initiative', 'mix_pill_speed')):
            value = totals[stat] + totals[stat] * percent // 100
            db.execute('UPDATE summons SET ' + column + '=? WHERE id=?', (value, sid))

    # ---------- 入口 ----------
    def receive(self, mid, reader):
        if mid == 869:
            main_id, sub_id = reader.integer(), reader.integer()
            reader.finish()
            return self.boost(main_id, sub_id)
        if mid == 870:
            raw = reader.data[reader.offset:]
            sid = reader.integer()
            count = reader.take(1)[0]
            ids = [reader.integer() for _ in range(count)]
            reader.finish()
            from native946_guardian_acquisition import DATA as ACQUISITION_DATA
            types = []
            with self.p.transaction(write=False) as db:
                for iid in ids:
                    row = db.execute('SELECT type FROM inventory WHERE id=? AND character_id=?',
                                     (iid, self.p.cid)).fetchone()
                    if row:
                        types.append(row[0])
            if len(types) == len(ids) and all(str(kind) in ACQUISITION_DATA['essence_exchanges']
                                              for kind in types):
                from native946_guardian_acquisition import GuardianAcquisition
                from native946_login import MessageReader
                return GuardianAcquisition(self.g).receive(mid, MessageReader(raw))
            return self.item_forge(sid, ids)
        if mid == 1940:
            reader.finish()
            return self.open_mix()
        if mid == 1938:
            id1, id2 = reader.integer(), reader.integer()
            reader.finish()
            return self.mix_preview(id1, id2)
        if mid == 1939:
            # s_get_summon_mixpill_tips(summonid, host_id)：第二字段是面板宿主标识，
            # 不是孔位序号；回包 c_get_summon_mixpill_tips(summonid, tips:string)。
            sid = reader.integer()
            reader.integer()
            reader.finish()
            with self.p.transaction(write=False) as db:
                row = db.execute('SELECT * FROM summons WHERE id=? AND character_id=?',
                                 (sid, self.p.cid)).fetchone()
                if row is None:
                    # 非本角色守护只回空正文，避免客户端悬停时弹系统提示。
                    return packet(1936, ['number', 'string'], [sid, ''])
                slots = pill_slots(db, sid)
            # c_get_summon_mixpill_tips
            return packet(1936, ['number', 'string'],
                          [sid, pill_tips_text(dict(row), slots)])
        if mid == 1941:
            id1, id2 = reader.integer(), reader.integer()
            reader.finish()
            return self.mix_confirm(id1, id2)
        if mid == 1933:
            reader.finish()
            return self.merge_panel()
        if mid == 1934:
            main_id, assist1, assist2 = reader.integer(), reader.integer(), reader.integer()
            reader.finish()
            return self.merge_confirm(main_id, assist1, assist2)
        raise ValueError('守护炼气请求无效。')
