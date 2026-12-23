"""种族法宝激活/逆转/洗炼/道行升级的培养链路离线测试（隔离存档）。"""

import unittest
from pathlib import Path

import native946_race_fabao as rf
import native946_race_fabao_cultivation as rfc
import test_native946_refinement as fixtures


class RaceFabaoCultivationTests(unittest.TestCase):
    setUp = fixtures.RefinementTests.setUp
    request = fixtures.RefinementTests.request
    add = fixtures.RefinementTests.add
    amount = fixtures.RefinementTests.amount
    cash = fixtures.RefinementTests.cash

    @property
    def p(self):
        return self.game.progression

    def _sanctify(self, race=1, level=185):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=?,level=? WHERE id=?',
                       (race, level, self.p.cid))
            db.execute('INSERT INTO cultivation_state(character_id,sanctification) VALUES(?,1) '
                       'ON CONFLICT(character_id) DO UPDATE SET sanctification=1',
                       (self.p.cid,))
        self.game.character.update(race=race, level=level)

    def _attrs(self):
        with self.p.transaction(write=False) as db:
            return db.execute('SELECT * FROM native_race_fabao_attributes WHERE character_id=? ORDER BY tier',
                              (self.p.cid,)).fetchall()

    def _saved(self):
        with self.p.transaction(write=False) as db:
            return db.execute('SELECT * FROM native_race_fabao WHERE character_id=?',
                              (self.p.cid,)).fetchone()

    def test_activate_reverse_forge_and_experience_end_to_end(self):
        """空权重表时按客户端原生明文规则完成激活→逆转→洗炼→道行升级。"""
        self._sanctify(race=1)
        self.cash(10_000_000)
        self.add(47934, 20)  # 阴阳灵石（激活/逆转）
        self.add(47935, 20)  # 道蕴魔晶（洗炼）
        self.add(47936, 20)  # 蓝月琼浆（道行）
        self.assertEqual(self._attrs(), [])

        # 4459 激活一阶：不报「尚缺原版抽取权重」，扣现金与阴阳灵石，落库一条原生属性。
        self.request(4459)
        attrs = self._attrs()
        self.assertEqual(len(attrs), 1)
        row = attrs[0]
        self.assertEqual(row['tier'], 1)
        self.assertIn(row['yinyang'], (1, 2))
        native = rfc.DATA['attributes'][str(row['attr_index'])]
        self.assertIn(1, native['RaceLimit'])
        self.assertEqual(native['YinYang'], row['yinyang'])
        self.assertEqual(row['attr_value'], native['AttrValue'])
        self.assertEqual(self.amount(47934), 19)
        self.assertEqual(self._saved()['tier'], 1)

        # 4462 逆转：阴阳翻转，属性仍属于人族原生属性库。
        self.request(4462, 1)
        rev = self._attrs()[0]
        self.assertEqual(rev['tier'], 1)
        self.assertNotEqual(rev['yinyang'], row['yinyang'])
        self.assertEqual(rfc.DATA['attributes'][str(rev['attr_index'])]['YinYang'], rev['yinyang'])
        self.assertEqual(self.amount(47934), 18)

        # 4463 洗炼（mode=0 直接替换）：阴阳不变，排除旧 index/value，落库新属性。
        self.request(4463, 1, 0)
        forged = self._attrs()[0]
        self.assertEqual(forged['yinyang'], rev['yinyang'])
        self.assertNotEqual((forged['attr_index'], forged['attr_value']),
                            (rev['attr_index'], rev['attr_value']))
        self.assertEqual(self.amount(47935), 19)

        # 4460 提升道行：激活一阶后可用蓝月琼浆加道行。
        self.request(4460, 5)
        self.assertEqual(self.amount(47936), 15)
        self.assertEqual(self._saved()['experience'], 5 * rf.NECTAR_EXPERIENCE)

    def test_experience_requires_activated_tier(self):
        """未激活当前层阶时不能使用蓝月琼浆提升道行。"""
        self._sanctify(race=2)
        self.cash(10_000_000)
        self.add(47936, 5)
        self.request(4460, 1)
        self.assertEqual(self.game.last_event['action'], 'action_rejected')
        self.assertIn('请先激活当前层阶的两仪属性', self.game.last_event['reason'])
        self.assertEqual(self.amount(47936), 5)

    def test_fallback_respects_race_library_and_yinyang_balance(self):
        """fallback 候选严格来自原生 AttrConfig 的种族/阴阳属性库，激活阴阳各 50%。"""
        for action, old in (('activate', None), ('reverse', {'yinyang': 1}),
                            ('forge', {'yinyang': 2, 'attr_index': 17, 'attr_value': 75})):
            pool = rfc._fallback_rolls(action, 1, 1, old)
            self.assertTrue(pool)
            for r in pool:
                attr = rfc.DATA['attributes'][str(r['attr_index'])]
                self.assertIn(1, attr['RaceLimit'])
                self.assertEqual(attr['YinYang'], r['yinyang'])
                self.assertEqual(r['attr_value'], attr['AttrValue'])
                if action == 'reverse':
                    self.assertNotEqual(r['yinyang'], 1)
                if action == 'forge':
                    self.assertEqual(r['yinyang'], 2)
                    self.assertNotEqual((r['attr_index'], r['attr_value']), (17, 75))
        # 人族阴库 7 条、阳库 8 条，激活时阴总权重 == 阳总权重 == 56。
        pool = rfc._fallback_rolls('activate', 1, 1, None)
        yin = sum(r['weight'] for r in pool if r['yinyang'] == 1)
        yang = sum(r['weight'] for r in pool if r['yinyang'] == 2)
        self.assertEqual(yin, yang)

    def test_explicit_weight_table_takes_priority(self):
        """若补入原版抽取权重表，仍优先命中，不回退到等权属性库。"""
        self._sanctify(race=1)
        with self.p.transaction() as db:
            rfc.schema(db)
            db.execute('INSERT INTO native_race_fabao_roll_weights VALUES(?,?,?,?,?,?)',
                       ('activate', 1, 1, 17, 75, 1))
            pool = rfc._available_rolls(db, 'activate', 1, 1, None)
        self.assertEqual(len(pool), 1)
        self.assertEqual((pool[0]['attr_index'], pool[0]['attr_value']), (17, 75))


if __name__ == '__main__':
    unittest.main()
