"""四个原生炼气页签：协议字段、参与条件、金钱与物品事务。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys, unittest

sys.path.insert(0, str(Path(__file__).parent / '.test-deps'))
from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import SCHEMAS, packet
from native946_gameplay import NativeGameplay
from native946_game_login import message_id
from native946_growth import guardian_defaults
from native946_login import MessageReader


def read_record(reader, name):
    result = {}
    for key, kind in SCHEMAS[name]:
        result[key] = (reader.string().decode('gb18030') if kind == 'string'
                       else reader.take(1)[0] if kind == 'byte' else reader.integer())
    return result


class GuardianLianqiTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'lianqi.sqlite3'
        LocalAccounts(path).register(dict(username='lianqi', password='fixture-only-password'))
        self.characters = Characters(path)
        self.char = self.characters.create('lianqi', '炼气验证', 702)
        self.g = NativeGameplay(self.char, self.characters, lambda: ())
        self.s = self.g.summons
        self.cid = self.g.progression.cid
        self.sid = self.s.claim_starter()
        self.oracle = 0

    # ---------- 工具 ----------
    def send(self, mid, types, values):
        self.g.last_event = None
        return self.g.receive(mid, MessageReader(packet(mid, types, values)[3:]))

    def reason(self):
        return (self.g.last_event or {}).get('reason', '')

    def pet(self, kind, *, rebirth=2, level=60, gold=None):
        """直接落库，绕开携带等级与编号限制；原生字段口径与 acquire 一致。"""
        params = guardian_defaults(kind)
        self.oracle += 1
        with self.g.progression.transaction() as db:
            columns = ['character_id', 'grant_key', 'type', 'name', 'level', 'hp', 'mp', 'fight',
                       'cor', 'mag', 'strength', 'speed', 'points', 'formula_version',
                       'rebirth', 'amity', *params]
            values = [self.cid, 'fixture:%d:%d:%d' % (kind, level, self.oracle), kind,
                      '验证%d' % kind, level, 1, 1, 0, level, level, level, level, 4 * level,
                      1, rebirth, 100, *params.values()]
            sid = db.execute('INSERT INTO summons(' + ','.join(columns) + ') VALUES(' +
                             ','.join('?' for _ in columns) + ')', values).lastrowid
            if gold is not None:
                db.execute('UPDATE characters SET gold=? WHERE id=?', (gold, self.cid))
        return sid

    def gold(self):
        with self.g.progression.transaction(write=False) as db:
            return db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]

    def released(self, sid):
        with self.g.progression.transaction(write=False) as db:
            return db.execute('SELECT 1 FROM native_guardian_releases WHERE summon_id=?',
                              (sid,)).fetchone() is not None

    def give(self, kind, amount=1):
        with self.g.progression.transaction() as db:
            from native946_mall_bags import pages
            used = {(r['page'], r['slot']) for r in db.execute(
                'SELECT page,slot FROM inventory WHERE character_id=?', (self.cid,))}
            slot = next((page, n) for page in pages(db, self.cid)
                        for n in range(1, 25) if (page, n) not in used)
            return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                              (self.cid, kind, *slot, amount)).lastrowid

    # ---------- 护驾归元 869 ----------
    def test_boost_gives_experience_and_consumes_sub_guardian(self):
        main, sub = self.pet(3215), self.pet(3215)
        before = self.s.get(main)['experience']
        self.send(869, ['number', 'number'], [main, sub])
        self.assertEqual(self.reason(), '')
        self.assertTrue(self.released(sub))
        self.assertGreater(self.s.get(main)['experience'], before)

    def test_boost_rejects_locked_sub_guardian_without_consuming(self):
        main, sub = self.pet(3215), self.pet(3215)
        with self.g.progression.transaction() as db:
            db.execute("INSERT INTO native_object_locks VALUES(?,?,?,?,0)", (self.cid, 'summon', sub, 1))
        self.send(869, ['number', 'number'], [main, sub])
        self.assertIn('解锁', self.reason())
        self.assertFalse(self.released(sub))

    def test_boost_rejects_guardian_with_neidan(self):
        main, sub = self.pet(3215), self.pet(3215)
        with self.g.progression.transaction() as db:
            db.execute('INSERT INTO legacy_neidan (summon_id,kind,level,rebirth) VALUES (?,231,140,2)', (sub,))
        self.send(869, ['number', 'number'], [main, sub])
        self.assertIn('内丹', self.reason())
        self.assertFalse(self.released(sub))

    def test_boost_rejects_same_guardian(self):
        main = self.pet(3215)
        self.send(869, ['number', 'number'], [main, main])
        self.assertIn('两只不同', self.reason())
        self.assertFalse(self.released(main))

    # ---------- 守护凝神 1938/1941 ----------
    def test_open_mix_uses_native_panel_reply(self):
        pet = self.pet(2614)
        result = self.send(1940, [], [])
        self.assertEqual(result[:3], message_id(1937))
        r = MessageReader(result[3:])
        ids = [r.integer() for _ in range(r.take(1)[0])]
        text = r.string().decode('gb18030')
        r.finish()
        self.assertIn(pet, ids)
        self.assertIn('%', text)

    def test_mix_preview_uses_native_six_fields(self):
        one, two = self.pet(2614), self.pet(2618)
        result = self.send(1938, ['number', 'number'], [one, two])
        # 回包号必须与 native946_proto_ids.json 的 inbound 表一致。
        self.assertEqual(result[:3], message_id(1935))
        r = MessageReader(result[3:])
        self.assertEqual(r.integer(), one)
        self.assertEqual(r.integer(), two)
        self.assertGreater(r.integer(), 0)
        self.assertGreaterEqual(r.integer(), 0)
        self.assertRegex(r.string().decode(), r'^\d+-\d+$')
        self.assertIn(r.integer(), (1, 2))
        r.finish()

    def test_mix_confirm_charges_cash_and_grants_native_pill(self):
        one, two = self.pet(2614), self.pet(2618, gold=100000)
        self.send(1941, ['number', 'number'], [one, two])
        self.assertEqual(self.reason(), '')
        self.assertTrue(self.released(one) and self.released(two))
        self.assertLess(self.gold(), 100000)
        with self.g.progression.transaction(write=False) as db:
            kinds = {r[0] for r in db.execute('SELECT type FROM inventory WHERE character_id=?', (self.cid,))}
        self.assertTrue(kinds & set(range(45969, 45977)))

    def test_mix_confirm_without_cash_changes_nothing(self):
        one, two = self.pet(2614), self.pet(2618, gold=0)
        self.send(1941, ['number', 'number'], [one, two])
        self.assertIn('金钱', self.reason())
        self.assertFalse(self.released(one) or self.released(two))

    def test_mix_rejects_first_rebirth_material(self):
        one, two = self.pet(2614, rebirth=0), self.pet(2618, rebirth=0)
        self.send(1938, ['number', 'number'], [one, two])
        self.assertIn('2转', self.reason())

    def test_mix_rejects_equipped_artifact(self):
        one, two = self.pet(2614), self.pet(2618)
        with self.g.progression.transaction() as db:
            db.execute("INSERT INTO native_guardian_equipment VALUES(?,?,?)", (self.give(5201), one, 'artifact:1'))
        self.send(1938, ['number', 'number'], [one, two])
        self.assertIn('法宝', self.reason())

    # ---------- 守护化生 1933/1934 ----------
    def test_merge_panel_sends_native_records(self):
        main = self.pet(2614)
        result = self.send(1933, [], [])
        self.assertEqual(result[:3], message_id(1932))
        r = MessageReader(result[3:])
        count = r.take(1)[0]
        rows = [read_record(r, 'summon_merge_data') for _ in range(count)]
        self.assertIn(main, [row['id'] for row in rows])
        row = next(row for row in rows if row['id'] == main)
        self.assertLessEqual(row['cash'], 0xFFFF)
        self.assertIn('%', row['totalrate'])
        r.finish()

    def test_merge_record_field_order_matches_client(self):
        # 客户端按 Lua 表遍历顺序（而非 tbl 定义书写顺序）解包 summon_merge_data，
        # 实测客户端回显顺序为 fate_count_rate, amityrate, id, totalrate, faterate, cash；
        # 按书写顺序发 id 在前时客户端报 key=cash data_t->len 断言，面板列表为空。
        from native946_codec import number
        self.assertEqual([name for name, _ in SCHEMAS['summon_merge_data']],
                         ['fate_count_rate', 'amityrate', 'id', 'totalrate', 'faterate', 'cash'])
        self.pet(2614)
        result = self.send(1933, [], [])
        body = result[3:]
        r = MessageReader(body)
        count = r.take(1)[0]
        self.assertGreater(count, 0)
        row = read_record(r, 'summon_merge_data')
        self.assertEqual(body[1:1 + len(number(row['fate_count_rate']))],
                         number(row['fate_count_rate']))

    def test_merge_success_consumes_three_and_keeps_product(self):
        main, a, b = self.pet(2614), self.pet(2618), self.pet(2622, level=62, gold=100000)
        product = self.sid
        with patch('native946_guardian_lianqi.randbelow', return_value=0), \
             patch('native946_guardian_lianqi.choice', side_effect=lambda seq: seq[0]), \
             patch.object(self.g.summons, 'acquire', return_value=product):
            self.send(1934, ['number', 'number', 'number'], [main, a, b])
        self.assertEqual(self.reason(), '')
        self.assertTrue(self.released(main) and self.released(a) and self.released(b))
        self.assertLess(self.gold(), 100000)

    def test_merge_failure_keeps_main_and_reduces_fate(self):
        main, a, b = self.pet(2614), self.pet(2618), self.pet(2622, level=62, gold=100000)
        with self.g.progression.transaction() as db:
            db.execute('INSERT INTO native_guardian_fate VALUES(?,3)', (main,))
        with patch('native946_guardian_lianqi.randbelow', return_value=9999):
            self.send(1934, ['number', 'number', 'number'], [main, a, b])
        self.assertEqual(self.reason(), '')
        self.assertFalse(self.released(main))
        self.assertTrue(self.released(a) and self.released(b))
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT fate FROM native_guardian_fate WHERE summon_id=?',
                                        (main,)).fetchone()[0], 2)

    def test_merge_rejects_synthetic_main_with_wild_assist(self):
        main, a, b = self.pet(2052), self.pet(2618), self.pet(2622)
        self.send(1934, ['number', 'number', 'number'], [main, a, b])
        self.assertIn('不能用于', self.reason())
        self.assertFalse(self.released(main) or self.released(a) or self.released(b))

    def test_merge_panel_lists_assist_guardians_but_non_formula_cannot_be_main(self):
        # 紫翼鹦鹉(2623)是合成守护(kind4)但不在化生公式里：可作为辅守护材料出现在
        # 「可用守护列表」，但客户端 INFO_SUMMON_HUASHENG 只放行公式里的特殊守护作主守护。
        assist, a, b = self.pet(2623), self.pet(2623), self.pet(3210, gold=100000)
        low = self.pet(2623, rebirth=0)
        result = self.send(1933, [], [])
        self.assertEqual(result[:3], message_id(1932))
        r = MessageReader(result[3:])
        rows = [read_record(r, 'summon_merge_data') for _ in range(r.take(1)[0])]
        ids = [row['id'] for row in rows]
        self.assertIn(assist, ids)
        self.assertNotIn(low, ids)
        r.finish()
        self.send(1934, ['number', 'number', 'number'], [assist, a, b])
        self.assertIn('主守护', self.reason())
        self.assertFalse(self.released(assist) or self.released(a) or self.released(b))

    def test_merge_panel_lists_kind_one_and_eight_material_guardians(self):
        # 练功区主守护(如仙童 2614, kind5)可吃旧世/新手/练功区/合成辅守护，
        # 所以新手守护(猴儿精 3197, kind8)2转后也要出现在可用列表里。
        main, legacy = self.pet(2614), self.pet(3197)
        result = self.send(1933, [], [])
        r = MessageReader(result[3:])
        rows = [read_record(r, 'summon_merge_data') for _ in range(r.take(1)[0])]
        ids = [row['id'] for row in rows]
        self.assertIn(main, ids)
        self.assertIn(legacy, ids)
        r.finish()

    def test_item_forge_accepts_jing_guardian(self):
        # 境·广泽龙王(3352, kind=3) 之前被类型过滤拒绝，官方物品炼气对任何守护可用。
        pet = self.pet(3352, rebirth=0)
        item = self.give(6035)
        self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertEqual(self.reason(), '')
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT longgu FROM summons WHERE id=?', (pet,)).fetchone()[0], 1)

    def test_merge_rejects_guardian_without_native_formula(self):
        main, a, b = self.pet(3197), self.pet(2618), self.pet(2622)
        self.send(1934, ['number', 'number', 'number'], [main, a, b])
        self.assertIn('化生', self.reason())

    # ---------- 物品炼气 870 ----------
    def test_dragon_bone_raises_longgu_and_consumes_item(self):
        pet = self.pet(2614, rebirth=0)
        a, b = self.give(6035, 3), self.give(6035, 4)
        self.send(870, ['number', ('array', 'number')], [pet, [a, b]])
        self.assertEqual(self.reason(), '')
        with self.g.progression.transaction(write=False) as db:
            row = db.execute('SELECT longgu,alter_hp,alter_mp,alter_attack,alter_speed '
                             'FROM summons WHERE id=?', (pet,)).fetchone()
            self.assertEqual(tuple(row), (2, 4, 4, 4, 4))
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (a,)).fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (b,)).fetchone()[0], 3)
        # 初值一览(684/706)的「龙之骨」列来自 AlterIni*，必须随龙骨同步下发。
        record = self.s.info_record(self.s.get(pet))
        self.assertEqual((record['AlterIniHp'], record['AlterIniMp'],
                          record['AlterIniAtt'], record['AlterIniDod']), (4, 4, 4, 4))

    def test_dragon_bone_caps_existing_and_usage_at_three(self):
        # 官服提示：每只守护最多炼化3根龙之骨；已有2根时再喂2根只消耗1根。
        pet = self.pet(2614, rebirth=0)
        with self.g.progression.transaction() as db:
            db.execute('UPDATE summons SET longgu=2,alter_hp=4,alter_mp=4,alter_attack=4,'
                       'alter_speed=4 WHERE id=?', (pet,))
        a, b = self.give(6035, 3), self.give(6035, 4)
        self.send(870, ['number', ('array', 'number')], [pet, [a, b]])
        self.assertEqual(self.reason(), '')
        with self.g.progression.transaction(write=False) as db:
            row = db.execute('SELECT longgu,alter_hp,alter_mp,alter_attack,alter_speed '
                             'FROM summons WHERE id=?', (pet,)).fetchone()
            self.assertEqual(tuple(row), (3, 6, 6, 6, 6))
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (a,)).fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (b,)).fetchone()[0], 4)

    def test_dragon_bone_rejects_guardian_already_at_three(self):
        pet = self.pet(2614, rebirth=0)
        with self.g.progression.transaction() as db:
            db.execute('UPDATE summons SET longgu=3,alter_hp=6,alter_mp=6,alter_attack=6,'
                       'alter_speed=6 WHERE id=?', (pet,))
        item = self.give(6035, 1)
        self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertIn('龙之骨', self.reason())
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT longgu FROM summons WHERE id=?', (pet,)).fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (item,)).fetchone()[0], 1)

    def test_pill_fills_first_slot_and_raises_base_stats(self):
        pet = self.pet(2614, rebirth=0)
        with self.g.progression.transaction(write=False) as db:
            before = db.execute('SELECT mix_pill_hp FROM summons WHERE id=?', (pet,)).fetchone()[0]
        item = self.give(45969)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertEqual(self.reason(), '')
        with self.g.progression.transaction(write=False) as db:
            self.assertGreater(db.execute('SELECT mix_pill_hp FROM summons WHERE id=?',
                                          (pet,)).fetchone()[0], before)
            self.assertIsNotNone(db.execute('SELECT slots FROM native_guardian_mix_pills WHERE summon_id=?',
                                            (pet,)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (item,)).fetchone())
        # 首孔血凝丹·地为 2；普通守护 7 孔开在前、3 孔封在后。
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2111111000')
        self.assertEqual(self.s.list_record(self.s.get(pet))['MixPillStr'], '2111111000')

    def test_native_empty_and_filled_slot_digits(self):
        from native946_guardian_lianqi import mix_pill_str, pill_digit
        self.assertEqual([pill_digit(kind) for kind in range(45969, 45977)],
                         list('23456789'))
        self.assertEqual(mix_pill_str([], 7), '1111111000')
        self.assertEqual(mix_pill_str([], 8), '1111111100')
        self.assertEqual(mix_pill_str([], 10), '1111111111')
        self.assertEqual(mix_pill_str([{'type': 45969, 'digit': '0'}], 7), '2111111000')

    def test_high_grade_guardian_with_neidan_can_use_pill(self):
        pet = self.pet(3293, rebirth=0)
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '1111111100')
        with self.g.progression.transaction() as db:
            db.execute('INSERT INTO legacy_neidan (summon_id,kind,level,rebirth) VALUES (?,231,140,2)', (pet,))
        item = self.give(45969)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertEqual(self.reason(), '')
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2111111100')

    def test_native_information_and_hover_tip_carry_pill_slots(self):
        pet = self.pet(2614, rebirth=0)
        item = self.give(45969)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(870, ['number', ('array', 'number')], [pet, [item]])
        result = self.send(727, ['number'], [pet])
        r = MessageReader(result[3:])
        self.assertEqual(r.integer(), pet)
        read_record(r, 'summon_info')
        for _ in range(r.take(1)[0]):
            read_record(r, 'neidan_info')
        for _ in range(r.take(1)[0]):
            read_record(r, 'stunt_info')
        for _ in range(r.take(1)[0]):
            read_record(r, 'stunt_pos_empty')
        self.assertEqual([r.string() for _ in range(3)], [b'{}', b'{}', b'2111111000'])
        r.finish()
        tip = self.send(1939, ['number', 'number'], [pet, 1])
        self.assertEqual(tip[:3], message_id(1936))
        r = MessageReader(tip[3:])
        self.assertEqual(r.integer(), pet)
        text = r.string().decode('gb18030')
        lines = text.split('#r')
        self.assertEqual(len(lines), 10)
        # 已服用：血色 + 血凝丹小图标 + 名称：属性+数值（+官职加成%）
        self.assertTrue(lines[0].startswith('#ce04040#e904血凝丹·地：气血+250'), lines[0])
        self.assertRegex(lines[0], r'^#ce04040#e904血凝丹·地：气血\+250(#cffffff（\+\d+%）)?$')
        # 空孔：深灰 + 地阶空孔圈图标
        self.assertEqual(lines[1], '#c787878#e905凝神丹位·地')
        r.finish()

    def test_native_general_pill_tip_uses_port_zero(self):
        pet = self.pet(2614, rebirth=0)
        tip = self.send(1939, ['number', 'number'], [pet, 0])
        r = MessageReader(tip[3:])
        self.assertEqual(r.integer(), pet)
        text = r.string().decode('gb18030')
        lines = text.split('#r')
        self.assertEqual(len(lines), 10)
        self.assertEqual(lines[4], '#c787878#e905凝神丹位·天（所有凝神丹效果提升10%）')
        self.assertEqual(lines[5], '#c787878#e905凝神丹位·天')
        self.assertEqual(lines[7:], ['#c787878#e906不可用'] * 3)
        r.finish()
        # 第二字段是 host_id，不是孔位序号；任意值都返回同一份完整正文。
        other = self.send(1939, ['number', 'number'], [pet, 12345])
        r = MessageReader(other[3:])
        self.assertEqual(r.integer(), pet)
        self.assertEqual(r.string().decode('gb18030'), text)
        r.finish()
        # 非本角色守护回空正文，不弹系统提示。
        foreign = self.send(1939, ['number', 'number'], [999999, 0])
        r = MessageReader(foreign[3:])
        self.assertEqual((r.integer(), r.string()), (999999, b''))
        r.finish()
        self.assertEqual(self.reason(), '')

    def test_high_pill_goes_to_fifth_slot_first(self):
        pet = self.pet(2614, rebirth=0)
        item = self.give(45973)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertEqual(self.reason(), '')
        # 高阶丹只进后6孔：第一个空孔是第5孔，前4孔仍是开孔未镶嵌。
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '1111611000')

    def test_use_pill_on_guardian_inlays_slot(self):
        pet = self.pet(2614, rebirth=0)
        item = self.give(45969)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            replies = self.send(807, ['number', 'number'], [pet, item])
        self.assertEqual(self.reason(), '')
        self.assertTrue(replies)
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2111111000')
        with self.g.progression.transaction(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (item,)).fetchone())

    def test_pill_failure_consumes_one_and_keeps_slot_empty(self):
        pet = self.pet(2614, rebirth=0)
        first, second = self.give(45969), self.give(45969)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(807, ['number', 'number'], [pet, first])
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2111111000')
        # 第 2 孔成功率 95%，9999 必判失败：只消耗这一颗，孔位留空。
        with patch('native946_guardian_lianqi.randbelow', return_value=9999):
            replies = self.send(807, ['number', 'number'], [pet, second])
        self.assertEqual(self.reason(), '')
        self.assertTrue(replies)
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2111111000')
        with self.g.progression.transaction(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (second,)).fetchone())

    def test_failure_on_last_slot_keeps_previous_pill(self):
        pet = self.pet(3293, rebirth=0)
        lows = [self.give(45969) for _ in range(4)]
        highs = [self.give(45973) for _ in range(3)]
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            for iid in lows + highs:
                self.send(807, ['number', 'number'], [pet, iid])
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2222666100')
        seat = self.give(45973)
        with patch('native946_guardian_lianqi.randbelow', return_value=9999):
            self.send(807, ['number', 'number'], [pet, seat])
        # 第8孔失败不再销毁第7孔的丹药。
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2222666100')

    def test_full_slots_reject_further_inlay(self):
        pet = self.pet(2614, rebirth=0)
        items = [self.give(45969) for _ in range(4)] + [self.give(45973) for _ in range(3)]
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            for iid in items:
                self.send(807, ['number', 'number'], [pet, iid])
        self.assertEqual(self.s.get(pet)['mix_pill_str'], '2222666000')
        extra = self.give(45973)
        with patch('native946_guardian_lianqi.randbelow', return_value=0):
            self.send(807, ['number', 'number'], [pet, extra])
        self.assertIn('镶嵌已满', self.reason())
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (extra,)).fetchone()[0], 1)


    def test_unknown_item_is_rejected_without_consumption(self):
        pet = self.pet(2614, rebirth=0)
        item = self.give(5201)
        self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertIn('不能用于守护炼气', self.reason())
        with self.g.progression.transaction(write=False) as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (item,)).fetchone())

    def test_locked_item_is_rejected_without_consumption(self):
        pet = self.pet(2614, rebirth=0)
        item = self.give(6035)
        with self.g.progression.transaction() as db:
            db.execute("INSERT INTO native_object_locks VALUES(?,?,?,?,0)", (self.cid, 'item', item, 1))
        self.send(870, ['number', ('array', 'number')], [pet, [item]])
        self.assertIn('加锁', self.reason())
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (item,)).fetchone()[0], 1)

    # ---------- 旧存档 ----------
    def test_old_save_gets_new_columns_without_losing_guardians(self):
        before = self.s.get(self.sid)['name']
        with self.g.progression.transaction(write=False) as db:
            columns = {row[1] for row in db.execute('PRAGMA table_info(summons)')}
        self.assertTrue({'mix_pill_hp', 'mix_pill_mp', 'alter_hp', 'alter_speed'} <= columns)
        self.assertEqual(self.s.get(self.sid)['name'], before)


if __name__ == '__main__':
    unittest.main()
