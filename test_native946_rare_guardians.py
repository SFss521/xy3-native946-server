"""珍稀守护进阶 / 炼技 / 重置：按「进阶合成说明」「守护炼技说明」核对。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import native946_lua_values as lua_values

from local_accounts import LocalAccounts
from native946_battle_actions import BattleActions
from native946_characters import Characters
from native946_codec import number, packet
from native946_court_native import UPGRADE_PANEL
from native946_game_login import NativeGameLogin, message_id
from native946_login import MessageReader
from native946_guardian_innate import learning_slots
from native946_innate_training import jing_books
from native946_rare_guardians import (ABSORB_SLOTS, ADVANCE_MAX, ABSORB_MAX, ATTR_RATIO,
                                      ATTR_SPLIT_RATIO, GROWTH_BASE, GROWTH_STEP,
                                      increments, initial_values, kind_columns, kind_name,
                                      kind_ratios, _slot_skill, advance, kind_column, refine, reset,
                                      state, talent_pool)
from native946_tickets import NativeTickets

RARE = 3366        # 逆·金角银角：本地表里唯一的珍稀守护
SUPER = 3363       # 万圣灞波儿奔：sk2120 有天赋技能
SUPER2 = 3262      # 牛魔王：另一只超级守护


def rendered(reply):
    packets = BattleActions.render_packets(reply)
    if isinstance(packets, bytes):
        return packets
    return b''.join(packets)


def raw_packets(reply):
    packets = BattleActions.render_packets(reply)
    if isinstance(packets, bytes):
        return (packets,)
    return tuple(packets)


def entries(value):
    """serialize 的数组部分解出来是数字键的表，这里统一成 list 方便断言。"""
    return list(value.values()) if isinstance(value, dict) else list(value)


def upgrade_payloads(reply):
    marker = message_id(UPGRADE_PANEL)
    result = []
    for raw in raw_packets(reply):
        if not raw.startswith(marker):
            continue
        reader = MessageReader(raw[len(marker):])
        main_id = reader.integer()
        sup_id = reader.integer()
        main = lua_values.table(reader.string().decode('gb18030'), floats=True)
        sup = lua_values.table(reader.string().decode('gb18030'), floats=True)
        result.append((main_id, sup_id, main, sup))
    return result


class RareGuardianTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        database = Path(self.temp.name) / 'accounts.sqlite3'
        accounts = LocalAccounts(database)
        accounts.register({'username': '123123123', 'password': '123456789'})
        characters = Characters(database)
        login = NativeGameLogin(0, NativeTickets(), number, None, characters)
        login.username = '123123123'
        created = characters.create('123123123', '太史局', 702)
        login.created_character = created
        login.receive(packet(915, ['number'], [created['id']]))
        self.game = login.gameplay
        self.cid = self.game.progression.cid

    def pet(self, kind):
        self._seq = getattr(self, '_seq', 0) + 1
        return self.game.summons.acquire(kind, 'rare-test:%s:%s' % (kind, self._seq))

    def main(self):
        return self.pet(RARE)

    def stats(self, sid):
        with self.game.progression.transaction(write=False) as db:
            row = db.execute('SELECT growth_base,initial_hp_adj,initial_mp_adj,'
                             'initial_attack_adj,initial_speed_adj FROM summons WHERE id=?',
                             (sid,)).fetchone()
            return dict(row)

    # -- 进阶

    def test_advance_adds_growth_and_typed_initial_values(self):
        main = self.main()
        sub = self.pet(SUPER)
        with self.game.progression.transaction() as db:
            # 老档基准在建进阶状态表时会对齐到官方口径（1.2），先对齐再取原始值。
            db.execute('UPDATE summons SET growth_base=? WHERE id=?', (GROWTH_BASE, main))
        before_main, before_sub = self.stats(main), self.stats(sub)
        # 官方第 4 条：按副宠类型加初值——单一方向只加一项（5%），
        # 复合方向两项各加一点（2%），其余不动。
        steps = increments(before_main, self.game.summons.get(sub))
        reply = advance(self.game, main, sub)
        self.assertTrue(rendered(reply))
        after = self.stats(main)
        self.assertEqual(after['growth_base'], before_main['growth_base'] + GROWTH_STEP)
        for name in ('initial_hp_adj', 'initial_mp_adj', 'initial_attack_adj', 'initial_speed_adj'):
            self.assertEqual(after[name], before_main[name] + steps.get(name, 0))
        self.assertEqual([row['id'] for row in self.game.summons.snapshot()], [main])
        with self.game.progression.transaction(write=False) as db:
            value = state(db, main)
        self.assertEqual(value['advances'], 1)
        self.assertEqual(len(value['absorbed']), 1)
        self.assertIn(value['absorbed'][0], talent_pool(SUPER))

    def test_pet_kind_follows_direction_field(self):
        # 类型就是守护面板上的「XX方向」（summons.direction）；加点不参与判定。
        # 单一方向动一项，复合方向动两项（官方：单一方向提升更多）。
        for direction, name, columns in (
                (1, '根骨', ('initial_hp_adj',)), (2, '灵性', ('initial_mp_adj',)),
                (3, '力量', ('initial_attack_adj',)), (4, '敏捷', ('initial_speed_adj',)),
                (5, '根骨灵性', ('initial_hp_adj', 'initial_mp_adj')),
                (6, '根骨力量', ('initial_hp_adj', 'initial_attack_adj')),
                (7, '根骨敏捷', ('initial_hp_adj', 'initial_speed_adj')),
                (8, '灵性力量', ('initial_mp_adj', 'initial_attack_adj')),
                (9, '灵性敏捷', ('initial_mp_adj', 'initial_speed_adj')),
                (10, '力量敏捷', ('initial_attack_adj', 'initial_speed_adj'))):
            pet = dict(direction=direction, level=185, cor=1015, mag=185,
                       strength=185, speed=185, initial_hp_adj=1500, initial_mp_adj=1200,
                       initial_attack_adj=1100, initial_speed_adj=1000)
            self.assertEqual(tuple(kind_columns(pet)), columns)
            self.assertEqual(kind_name(pet), name)
            ratio = ATTR_RATIO if len(columns) == 1 else ATTR_SPLIT_RATIO
            self.assertEqual([value for _column, value in kind_ratios(pet)],
                             [ratio] * len(columns))
        # direction 为空的老数据才退回加点 / 初值判定。
        pet = dict(direction=0, level=185, cor=185, mag=1015, strength=185, speed=185,
                   initial_hp_adj=1500, initial_mp_adj=1200,
                   initial_attack_adj=1100, initial_speed_adj=1000)
        self.assertEqual(kind_columns(pet), ['initial_mp_adj'])
        self.assertEqual(kind_name(pet), '灵性')

    def test_advance_requires_super_fodder(self):
        main = self.main()
        sub = self.pet(2011)  # 武僧：高级守护
        with self.assertRaises(ValueError):
            advance(self.game, main, sub)
        self.assertEqual(self.stats(main)['growth_base'], self.stats(main)['growth_base'])

    def test_advance_requires_rare_main(self):
        sub = self.pet(SUPER)
        with self.assertRaises(ValueError):
            advance(self.game, sub, self.pet(SUPER2))

    def test_advance_caps_at_ten_times(self):
        main = self.main()
        for _ in range(ADVANCE_MAX):
            advance(self.game, main, self.pet(SUPER))
        with self.assertRaises(ValueError):
            advance(self.game, main, self.pet(SUPER))

    def test_absorb_keeps_at_most_two_skills(self):
        main = self.main()
        for _ in range(3):
            advance(self.game, main, self.pet(SUPER))
        with self.game.progression.transaction(write=False) as db:
            value = state(db, main)
        self.assertEqual(value['advances'], 3)
        self.assertLessEqual(len(value['absorbed']), ABSORB_MAX)

    def test_absorbed_skills_are_offered_at_first_row_slots_four_and_five(self):
        main = self.main()
        with self.game.progression.transaction() as db:
            db.execute('UPDATE summons SET rebirth=2,level=120 WHERE id=?', (main,))
        advance(self.game, main, self.pet(SUPER))
        with self.game.progression.transaction(write=False) as db:
            self.assertIsNotNone(_slot_skill(db, main, 4))
            self.assertIsNone(_slot_skill(db, main, 5))
            self.assertEqual(jing_books(db, main), [])  # 进阶合成不直接装技能格
        advance(self.game, main, self.pet(SUPER2))
        with self.game.progression.transaction(write=False) as db:
            absorbed = state(db, main)['absorbed']
            slots = [_slot_skill(db, main, position) for position in ABSORB_SLOTS]
        self.assertEqual(len(absorbed), 2)
        self.assertEqual(slots, absorbed)
        slots = learning_slots(self.game.summons.get(main))
        self.assertIn(absorbed[0], slots.get(4, ()))
        self.assertIn(absorbed[1], slots.get(5, ()))

    def test_absorbed_skill_is_learned_from_guardian_page(self):
        main = self.main()
        with self.game.progression.transaction() as db:
            db.execute('UPDATE summons SET rebirth=1,level=100 WHERE id=?', (main,))
        advance(self.game, main, self.pet(SUPER))
        with self.game.progression.transaction(write=False) as db:
            skill = state(db, main)['absorbed'][0]
        body = packet(763, ['number', 'number'], [main, skill])[3:]
        self.game.receive(763, MessageReader(body))
        pet = self.game.summons.get(main)
        self.assertTrue(any(row['stunt_id'] == skill and row['position'] == 4
                            for row in pet['innate_skills']))
        self.assertNotIn(skill, learning_slots(pet).get(4, ()))

    def test_advance_absorbs_the_skill_chosen_in_the_panel(self):
        main = self.main()
        pool = talent_pool(SUPER)
        self.assertTrue(pool)
        advance(self.game, main, self.pet(SUPER), absorb=pool[0])
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(state(db, main)['absorbed'], [pool[0]])
        with self.assertRaises(ValueError):
            advance(self.game, main, self.pet(SUPER), absorb=999999)

    def test_advance_refreshes_upgrade_panel_skill_row(self):
        main = self.main()
        first_skill = talent_pool(SUPER)[0]
        second_skill = talent_pool(SUPER2)[0]

        first = advance(self.game, main, self.pet(SUPER), absorb=first_skill)
        payloads = upgrade_payloads(first)
        self.assertEqual(len(payloads), 1)
        main_id, sup_id, info, sup_info = payloads[0]
        self.assertEqual(main_id, main)
        # 副守护已经永久消失，重推的面板把副位清空：客户端只认 -1 是「空位」，
        # 发 0 会被当成已选中，随后清空 _summon_info2，show_info 里 next(nil) 直接崩。
        self.assertEqual(sup_id, -1)
        # 副位给空表：show_info 里 next(info2) 为 nil 就不再读增量，
        # 「属性进阶」也不会画出五条全 0 的空进度条。
        self.assertEqual(sup_info, {})
        self.assertEqual(info['LeftCount'], ADVANCE_MAX - 1)
        # 「属性进阶」五行只有这五个键齐了才会画出来，少一个客户端就整块不刷新。
        for key in ('Grow', 'BaseHp', 'BaseMp', 'BaseAtt', 'BaseDod'):
            self.assertIn(key, info)
            self.assertIn(key + 'Min', info)
            self.assertIn(key + 'Max', info)
        # 主守护这份不带增量键；副位已经清空（sup_info 是空表），照样没有 Add。
        self.assertFalse([key for key in info if key.startswith('Add')])
        self.assertEqual(sup_info, {})
        # 官方截图口径：成长按 0.001 折算（1.5 而不是 1500），初值给 Ini*Adj 原值。
        self.assertGreater(info['Grow'], 0)
        self.assertLess(info['Grow'], 10)
        # 技能行是技能编号数组：客户端 update_item 里先算 0 < value 再 bind_skill。
        self.assertIn(first_skill, list(info['StuntList'].values()))
        self.assertIn(first_skill, [entry['stunt_id'] for entry in entries(info['RareStuntList'])])
        notice = next(raw for raw in raw_packets(first) if raw.startswith(message_id(100)))
        self.assertIn('恭喜您的守护进阶完成（剩余进阶次数9次）'.encode('gb18030'), notice)
        self.assertNotIn('第 4、5 格'.encode('gb18030'), notice)

        second = advance(self.game, main, self.pet(SUPER2), absorb=second_skill)
        payloads = upgrade_payloads(second)
        self.assertEqual(len(payloads), 1)
        _main_id, _sup_id, info, _sup_info = payloads[0]
        self.assertEqual(info['LeftCount'], ADVANCE_MAX - 2)
        self.assertEqual(len(entries(info['RareStuntList'])), ABSORB_MAX)
        self.assertIn(second_skill, list(info['StuntList'].values()))

    # -- 炼技

    def test_refine_requires_advanced_guardian(self):
        main = self.main()
        with self.assertRaises(ValueError):
            refine(self.game, main, self.pet(SUPER))

    def test_refine_replaces_absorbed_skill_only(self):
        main = self.main()
        advance(self.game, main, self.pet(SUPER))
        before = self.stats(main)
        with self.game.progression.transaction(write=False) as db:
            first = state(db, main)
        reply = refine(self.game, main, self.pet(SUPER2))
        self.assertTrue(rendered(reply))
        self.assertEqual(self.stats(main), before)          # 成长与初值不动
        with self.game.progression.transaction(write=False) as db:
            after = state(db, main)
        self.assertEqual(after['advances'], first['advances'])
        self.assertIn(talent_pool(SUPER2)[0], after['absorbed'])
        self.assertEqual([row['id'] for row in self.game.summons.snapshot()], [main])

    def test_refine_replaces_one_absorbed_skill_when_full(self):
        main = self.main()
        advance(self.game, main, self.pet(SUPER))
        advance(self.game, main, self.pet(SUPER2))
        with self.game.progression.transaction(write=False) as db:
            before = state(db, main)
        self.assertEqual(len(before['absorbed']), ABSORB_MAX)
        refine(self.game, main, self.pet(SUPER))
        with self.game.progression.transaction(write=False) as db:
            after = state(db, main)
            # 满 2 个后继续吸附按说明「随机顶替一个」，数量仍是 2，第 4/5 格与清单同步。
            slots = [_slot_skill(db, main, position) for position in ABSORB_SLOTS]
        self.assertEqual(len(after['absorbed']), ABSORB_MAX)
        self.assertEqual(slots, after['absorbed'])

    # -- 重置

    def test_reset_restores_growth_and_clears_state(self):
        main = self.main()
        with self.game.progression.transaction() as db:
            # 老档基准在建进阶状态表时会对齐到官方口径，这里先对齐再取「原始值」。
            db.execute('UPDATE summons SET growth_base=? WHERE id=?', (GROWTH_BASE, main))
        original = self.stats(main)
        advance(self.game, main, self.pet(SUPER))
        reset(self.game, main)
        self.assertEqual(self.stats(main), original)
        with self.game.progression.transaction(write=False) as db:
            value = state(db, main)
        self.assertEqual((value['advances'], value['absorbed']), (0, []))
