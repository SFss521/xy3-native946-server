"""人族封印/妖族增益/擂台稻草人的行为回归。

对应 2026-12-13 的五条修复：
1. 封印期间目标不能被伤害（原生说明「其他人也无法伤害他」）；
2. 同一控制重复命中不再重复下发 2130，避免客户端冰罩特效叠加；
3. 妖族增益按原生计算器取值（攻/防/速/命中/持续回合）；
4. 伤害测试擂台的稻草人有满血满蓝、名字与「只挨打」的待机行为。
"""
from copy import deepcopy
from random import Random
from unittest.mock import patch
import unittest

from native946_gameplay import ENEMY_ID
from native946_role_battle import Runtime, native_spell_amount, nums, solo_fighters
import test_native946_battle_actions as actions


class CombatFixTests(unittest.TestCase):
    setUp = actions.BattleActionTests.setUp

    def runtime(self):
        self.g.begin_battle()
        fighters = solo_fighters(self.g)
        return Runtime(fighters, {self.p.cid: self.g}, 1, Random(1), self.g.battle), fighters

    def test_sealed_target_ignores_outside_damage_until_seal_expires(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(race=1, sex=1, skills={31: 1}, mp=100, mpmax=100, level=100, mp_dummy=0)
        enemy.update(hp=5000, hpmax=5000, hp_limit=5000)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            self.assertTrue(runtime.control(hero, enemy, 'seal', duration=2))
        before = enemy['hp']
        self.assertEqual(runtime.damage(hero, enemy, 500, 'fire'), 0)
        self.assertEqual(enemy['hp'], before)
        self.assertIn(nums(2144, enemy['id']), runtime.out)
        # 封印结束后恢复受伤。
        runtime.round = 3
        self.assertGreater(runtime.damage(hero, enemy, 500, 'fire'), 0)
        self.g.battle = None

    def test_seal_does_not_block_self_inflicted_damage(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        enemy.update(hp=5000, hpmax=5000, hp_limit=5000)
        enemy['controls']['seal'] = 2
        self.assertGreater(runtime.damage(enemy, enemy, 100, 'physical'), 0)
        self.g.battle = None

    def test_repeated_control_refreshes_duration_without_duplicate_status(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(race=1, sex=1, skills={31: 1}, mp=100, mpmax=100, level=100)
        seal = nums(2130, enemy['id'], 38, 0)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            self.assertTrue(runtime.control(hero, enemy, 'seal', duration=2))
            self.assertEqual(runtime.out.count(seal), 1)
            self.assertTrue(runtime.control(hero, enemy, 'seal', duration=4))
        self.assertEqual(runtime.out.count(seal), 1, '重复封印又发了一次状态包，客户端会叠第二层冰罩')
        self.assertEqual(enemy['controls']['seal'], 4)
        self.g.battle = None

    def test_demon_buffs_use_native_calculator_values(self):
        runtime, fighters = self.runtime()
        hero = fighters[self.p.cid]
        hero.update(race=2, sex=2, level=100, attack=1000, defense=200, initiative=1000,
                    hp=5000, hpmax=5000, mp=1000, mpmax=1000,
                    skills={81: 0, 85: 0, 91: 0, 95: 0, 101: 0})
        expected_defense = max(1, int(native_spell_amount(hero, 85, '物理防御')))
        expected_power = max(1, int(native_spell_amount(hero, 95, '加攻程度')))
        expected_speed = max(0, int(native_spell_amount(hero, 101, '加速程度')))

        runtime.cast(hero, 85, hero['id'])
        self.assertEqual(hero['defense'], 200 + expected_defense)
        self.assertIn(nums(2130, hero['id'], 150, 0), runtime.out, '加防应下发150加防状态(1818球罩)')
        self.assertNotIn(nums(2130, hero['id'], 78, 0), runtime.out, '加防不再用78(1913小圈)')

        base_attack = hero['attack']
        runtime.cast(hero, 95, hero['id'])
        self.assertEqual(hero['attack'], base_attack + max(1, base_attack * expected_power // 1000))
        self.assertEqual(hero['AttValue'], 12)
        self.assertIn(nums(2130, hero['id'], 802, 0), runtime.out, '加攻应下发802攻击提高状态(1819粉紫图腾水晶)')
        self.assertNotIn(nums(2130, hero['id'], 34, 0), runtime.out, '加攻不再靠 2130 状态显示光效')
        self.assertNotIn(nums(2130, hero['id'], 262, 0), runtime.out, '不应再发黄绿球串(262)')

        base_initiative = hero['initiative']
        runtime.cast(hero, 101, hero['id'])
        self.assertEqual(hero['initiative'], base_initiative + max(1, base_initiative * expected_speed // 1000))
        self.assertIn(nums(2130, hero['id'], 195, 0), runtime.out, '速度增益没有下发状态图标')
        self.g.battle = None

    def test_demon_buffs_apply_equipment_and_feng_power(self):
        runtime, fighters = self.runtime()
        hero = fighters[self.p.cid]
        hero.update(race=2, sex=2, level=100, attack=1000, defense=200, initiative=1000,
                    hp=5000, hpmax=5000, mp=1000, mpmax=1000,
                    skills={81: 0, 91: 0, 101: 0},
                    cultivation={'RoleLineupGuardBuff': 500, 'RoleLineupAttackBuff': 500,
                                 'RoleLineupSpeedBuff': 500},
                    role_feng={81: {'power': 100}, 91: {'power': 100}, 101: {'power': 100}})
        bare = dict(hero, cultivation={}, role_feng={})
        guard_native = int(native_spell_amount(hero, 81, '物理防御'))
        attack_native = int(native_spell_amount(hero, 91, '加攻程度'))
        speed_native = int(native_spell_amount(hero, 101, '加速程度'))
        self.assertGreater(guard_native, int(native_spell_amount(bare, 81, '物理防御')))
        self.assertGreater(attack_native, int(native_spell_amount(bare, 91, '加攻程度')))
        self.assertGreater(speed_native, int(native_spell_amount(bare, 101, '加速程度')))

        runtime.cast(hero, 81, hero['id'])
        self.assertEqual(hero['defense'], 200 + max(1, guard_native * 1100 // 1000))
        self.assertEqual(hero.get('role_guard_percent', 0), 0,
                         '加强加防已进原生公式，不能再当额外百分比减伤重复叠加')

        base_attack = hero['attack']
        runtime.cast(hero, 91, hero['id'])
        attack_power = max(1, attack_native * 1100 // 1000)
        self.assertEqual(hero['role_attack_buff'], attack_power)
        self.assertEqual(hero['attack'], base_attack + max(1, base_attack * attack_power // 1000))

        base_initiative = hero['initiative']
        runtime.cast(hero, 101, hero['id'])
        speed_percent = max(0, speed_native) * 1100 // 1000
        self.assertEqual(hero['initiative'],
                         base_initiative + max(1, base_initiative * speed_percent // 1000))
        self.g.battle = None

    def test_demon_buff_rounds_follow_the_calculator(self):
        runtime, fighters = self.runtime()
        hero = fighters[self.p.cid]
        hero.update(race=2, sex=2, level=100, attack=1000, defense=200, initiative=1000,
                    hp=5000, hpmax=5000, mp=1000, mpmax=1000, skills={95: 0})
        rounds = max(1, int(native_spell_amount(hero, 95, '持续回合')))
        runtime.cast(hero, 95, hero['id'])
        buff = next(b for b in hero['role_buffs'] if b['key'] == 'attack')
        self.assertEqual(buff['until'], 1 + rounds - 1)
        self.g.battle = None

    def test_demon_buff_recast_refreshes_without_resending_status_icons(self):
        runtime, fighters = self.runtime()
        hero = fighters[self.p.cid]
        hero.update(race=2, sex=2, level=100, attack=1000, defense=200, initiative=1000,
                    hp=5000, hpmax=5000, mp=1000, mpmax=1000, skills={85: 0, 95: 0})
        runtime.cast(hero, 85, hero['id'])
        runtime.cast(hero, 95, hero['id'])
        defense = hero['defense']
        runtime.cast(hero, 85, hero['id'])
        runtime.cast(hero, 95, hero['id'])
        # 加防只挂一个 150（type=1818 球罩），加攻只挂一个 802（type=1819 粉紫图腾水晶），
        # 重复施放不重复发 2130；不改施法动画/INFO_SKILL.res_id。
        self.assertEqual(runtime.out.count(nums(2130, hero['id'], 150, 0)), 1)
        self.assertEqual(runtime.out.count(nums(2130, hero['id'], 802, 0)), 1)
        self.assertEqual(runtime.out.count(nums(2130, hero['id'], 78, 0)), 0)
        self.assertEqual(runtime.out.count(nums(2130, hero['id'], 34, 0)), 0)
        self.assertEqual(runtime.out.count(nums(2130, hero['id'], 262, 0)), 0)
        self.assertEqual(hero['defense'], defense)
        self.g.battle = None

    def test_poison_cast_merges_dot_and_sends_one_poison_icon(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(race=1, sex=2, level=100, mp=1000, mpmax=1000,
                    skills={1: 1500}, role_talents={'7133': 10})
        enemy.update(hp=100000, hpmax=100000, hp_limit=100000)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            runtime.cast(hero, 1, ENEMY_ID)
            runtime.cast(hero, 1, ENEMY_ID)
        dots = [d for d in enemy.get('role_dots', []) if d['kind'] == 'poison']
        self.assertEqual(len(dots), 1, '同一来源同一毒法术应合并刷新，而不是每次追加dot')
        self.assertEqual(runtime.out.count(nums(2130, enemy['id'], 106, 0)), 1,
                         '重复命中又发 2130 106 会在客户端叠多层中毒图标')
        self.assertEqual(runtime.out.count(nums(2126, 1)), 2, '两次施法各一个回合窗口')

    def test_poison_repeat_uses_one_combo_window_with_two_set_actor_commands(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(race=1, sex=2, level=100, mp=1000, mpmax=1000,
                    skills={1: 1500}, role_talents={'7133': 10})
        enemy.update(hp=100000, hpmax=100000, hp_limit=100000)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            runtime.cast(hero, 1, ENEMY_ID)
        self.assertEqual(runtime.out.count(nums(2126, 1)), 1)
        self.assertEqual(runtime.out.count(nums(2126, 2)), 1)
        self.assertEqual(sum(1 for p in runtime.out if actions.mid(p) == 2157), 2,
                         '法术连击应在一个 do_actor_begin 窗口里下发两条 do_set_actor')

    def test_poison_round_tick_does_not_replay_the_cast_action(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        enemy.update(hp=100000, hpmax=100000, hp_limit=100000)
        enemy['role_dots'] = [dict(source=hero['id'], skill=1, kind='poison', damage=500, until=3)]
        runtime.out.clear()
        runtime.begin_round()
        self.assertNotIn(2157, [actions.mid(p) for p in runtime.out])
        self.assertNotIn(2126, [actions.mid(p) for p in runtime.out])
        self.assertIn(nums(2164, enemy['id'], -500, 1, 0), runtime.out)
        self.g.battle = None

    def test_dispel_skill_clears_buff_icons_with_2138(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(race=1, sex=2, level=100, mp=1000, mpmax=1000)
        enemy.update(hp=100000, hpmax=100000, hp_limit=100000)
        runtime.buff(enemy, 'defense', 300, 3, 81)
        runtime.buff(enemy, 'attack', 100, 3, 91)
        self.assertIn(nums(2130, enemy['id'], 150, 0), runtime.out, '加防应下发150')
        self.assertIn(nums(2130, enemy['id'], 802, 0), runtime.out, '加攻应下发802')
        runtime.out.clear()
        with patch.object(runtime.rng, 'randrange', return_value=0):
            runtime.cast(hero, 6004, ENEMY_ID)
        self.assertIn(nums(2138, enemy['id'], 150), runtime.out, '驱散应移除150状态')
        self.assertIn(nums(2138, enemy['id'], 802), runtime.out, '驱散应移除802状态')
        self.assertNotIn(nums(2138, enemy['id'], 78), runtime.out)
        self.assertNotIn(nums(2138, enemy['id'], 34), runtime.out)
        self.g.battle = None


class ArenaDummyTests(unittest.TestCase):
    """擂台稻草人：名字、满血满蓝、只当靶子不还手。"""

    def setUp(self):
        import test_native946_wilderness_party as fixtures
        case = fixtures.WildernessPartyTests('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        from native946_wilderness import ArenaPracticeBattle
        self.g = case.a
        self.battle = ArenaPracticeBattle(self.g, [self.g], dict(name='擂台稻草人', shape=2007))

    def test_dummies_have_native_names_and_full_vitals(self):
        enemies = self.battle.enemies()
        self.assertEqual(len(enemies), 8)
        self.assertEqual(enemies[0]['name'], '擂台稻草人')
        self.assertTrue(all(f['name'] == '稻草人' for f in enemies[1:]))
        for fighter in enemies:
            self.assertEqual(fighter['mp'], fighter['mpmax'])
            self.assertEqual(fighter['hp'], fighter['hpmax'])
            self.assertTrue(fighter.get('dummy_wait'))

    def test_dummies_wait_instead_of_attacking(self):
        from native946_book_combat import local_rng
        state = self.battle.state
        hero = state['fighters'][self.g.character['id']]
        dummy = self.battle.enemies()[0]
        before = hero['hp']
        runtime = Runtime(state['fighters'], {self.g.character['id']: self.g}, 1,
                          local_rng(dict(id=self.battle.id, round=1), self.g.character['id'], 'x'), state)
        from native946_role_battle import play_round
        play_round(runtime, {hero['id']: {'kind': 'attack', 'target': dummy['id']}}, None)
        self.assertEqual(hero['hp'], before, '稻草人还手了')
        self.assertLess(dummy['hp'], dummy['hpmax'], '稻草人没有受到伤害')


if __name__ == '__main__':
    unittest.main()
