"""兑换面板清单：类型号必须都在本地守护表里，且品阶对得上。"""

import unittest

from native946_court_lists import EGG_TYPES, HIGH_TYPES
from native946_growth import DATA


class CourtListTests(unittest.TestCase):
    def test_egg_list_is_sixty_four_super_guardians(self):
        self.assertEqual(len(EGG_TYPES), 64)
        self.assertEqual(len(set(EGG_TYPES)), 64)
        for kind in EGG_TYPES:
            row = DATA['summon_species'].get(str(kind))
            self.assertIsNotNone(row, '神兽蛋清单里的 %s 不在守护表' % (kind,))
            self.assertEqual(row['kind'], 3, '%s %s 不是超级守护' % (kind, row['name']))

    def test_high_list_is_fifty_one_advanced_guardians(self):
        self.assertEqual(len(HIGH_TYPES), 51)
        self.assertEqual(len(set(HIGH_TYPES)), 51)
        for kind in HIGH_TYPES:
            row = DATA['summon_species'].get(str(kind))
            self.assertIsNotNone(row, '高守清单里的 %s 不在守护表' % (kind,))
            self.assertEqual(row['kind'], 2, '%s %s 不是高级守护' % (kind, row['name']))

    def test_rare_type_is_the_only_rare_species(self):
        from native946_rare_guardians import is_rare, is_super

        rare = [int(key) for key, row in DATA['summon_species'].items() if row['kind'] == 13]
        self.assertEqual(rare, [3366])
        self.assertTrue(is_rare(3366))
        self.assertFalse(is_super(3366))
        self.assertTrue(is_super(3363))

    def test_jing_list_is_the_client_preview_table(self):
        # 客户端 BaseDataConfig.JingStuntConfig 的 30 条，图鉴就是它按编号铺两页。
        from native946_court_lists import JING_SKILLS

        self.assertEqual(sorted(JING_SKILLS), [4634, 4635] + list(range(4714, 4738)) + [4745, 4746, 4747, 4748])
        for skill, meta in JING_SKILLS.items():
            self.assertTrue(meta['name'].startswith('境·'), skill)
            self.assertTrue(meta['intro'], skill)
