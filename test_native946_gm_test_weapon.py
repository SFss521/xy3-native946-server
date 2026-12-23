"""GM 测试装备（武器/项链）的战斗行为回归。

覆盖 2026-12-14 新增的四项：
1. 「免疫一切伤害和法术」让外来物理/仙法伤害归零并回原生未命中包 2144；
2. 「法术躲闪」按千分比判定未命中；
3. 免疫同时让人法控制失效；
4. 「法术连击率/次数」产生额外仙法段数。
以及装备本身：role 通用、无等级/转生门槛，任何角色都可穿戴。
"""
from copy import deepcopy
from random import Random
from unittest.mock import patch
import unittest

from native946_gameplay import ENEMY_ID
from native946_role_battle import Runtime, nums, solo_fighters
from native946_gm_test_weapon import PROFILE, PROFILE_NECKLACE, PROPERTIES
from native946_equipment import wear_issues
import test_native946_battle_actions as actions


class GMTestWeaponTests(unittest.TestCase):
    setUp = actions.BattleActionTests.setUp

    def runtime(self):
        self.g.begin_battle()
        fighters = solo_fighters(self.g)
        return Runtime(fighters, {self.p.cid: self.g}, 1, Random(1), self.g.battle), fighters

    def grant_cultivation(self, hero, **values):
        hero.setdefault('cultivation', {})
        hero['cultivation'].update(values)

    def test_immune_target_ignores_physical_and_elemental_damage(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(hp=5000, hpmax=5000, hp_limit=5000)
        self.grant_cultivation(hero, GMImmune=1000)
        before = hero['hp']
        self.assertEqual(runtime.damage(enemy, hero, 500, 'physical'), 0)
        self.assertEqual(runtime.damage(enemy, hero, 500, 'fire'), 0)
        self.assertEqual(runtime.damage(enemy, hero, 500, 'poison'), 0)
        self.assertEqual(hero['hp'], before)
        self.assertIn(nums(2144, hero['id']), runtime.out)

    def test_spell_dodge_rolls_a_miss_without_immunity(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        hero.update(hp=5000, hpmax=5000, hp_limit=5000)
        self.grant_cultivation(hero, GMImmune=0, SpellDodge=1000)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            self.assertEqual(runtime.damage(enemy, hero, 500, 'fire'), 0)
            # 法术躲闪只拦法术：物理伤害仍然生效。
            self.assertGreater(runtime.damage(enemy, hero, 500, 'physical'), 0)

    def test_immunity_blocks_human_control_shield(self):
        runtime, fighters = self.runtime()
        hero, enemy = fighters[self.p.cid], fighters[ENEMY_ID]
        self.grant_cultivation(hero, GMImmune=1000)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            self.assertFalse(runtime.control(enemy, hero, 'disorder'))
            self.assertNotIn('disorder', hero['controls'])

    def test_spell_double_hits_follow_rate_and_count(self):
        runtime, fighters = self.runtime()
        hero, _ = fighters[self.p.cid], fighters[ENEMY_ID]
        self.grant_cultivation(hero, SpellDoubleRate=1000, SpellDoubleCount=5)
        with patch.object(runtime.rng, 'randrange', return_value=0):
            self.assertEqual(runtime.spell_double_hits(hero), 5)
        self.grant_cultivation(hero, SpellDoubleRate=0)
        self.assertEqual(runtime.spell_double_hits(hero), 0)

    def test_both_profiles_are_universal_and_free_of_requirements(self):
        snapshot = self.p.snapshot()
        for profile in (PROFILE, PROFILE_NECKLACE):
            self.assertEqual(profile['role'], '通用')
            self.assertEqual(profile['level'], 0)
            self.assertEqual(profile['rebirth'], 0)
            self.assertEqual(profile['need'], {})
        inst = {'grade': 11, 'slot': PROFILE['slot'], 'role': PROFILE['role'],
                'requirements': {'level': 0, 'rebirth': 0}, 'properties': dict(PROPERTIES)}
        snap = deepcopy(snapshot)
        snap.setdefault('items', []).append({'id': 990001, 'type': PROFILE['native_type'],
                                             'page': 1, 'slot': PROFILE['slot'], 'amount': 1})
        snap.setdefault('equipment', {})[990001] = inst
        self.assertEqual(list(wear_issues(snap, inst, PROFILE['slot'])), [])
        neck = dict(inst, slot=PROFILE_NECKLACE['slot'])
        snap['items'][-1]['slot'] = PROFILE_NECKLACE['slot']
        snap['equipment'][990001] = neck
        self.assertEqual(list(wear_issues(snap, neck, PROFILE_NECKLACE['slot'])), [])


if __name__ == '__main__':
    unittest.main()