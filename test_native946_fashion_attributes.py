"""时装（熙阳融雪/沁水晴岚）属性：观察区间取整、激活条门槛与快照/面板/战斗生效。"""

import unittest
from random import Random
from unittest.mock import patch

from native946_fashion_attributes import FASHION, values
from native946_growth import hero_stats
from native946_lua_values import table
from native946_login import MessageReader
import test_native946_refinement as fixtures
from test_native946_npc_services import mid

ROLE = dict(role_id=111, race=1, sex=1)  # 易水寒：三个部位都有熙阳融雪属性样本
PARTS = ((20, '25507'), (21, '25508'), (22, '25509'))


class FashionAttributeTests(unittest.TestCase):
    setUp = fixtures.RefinementTests.setUp

    @property
    def p(self):
        return self.game.progression

    def become_role(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET role_id=?,race=?,sex=? WHERE id=?',
                       (ROLE['role_id'], ROLE['race'], ROLE['sex'], self.p.cid))
        self.game.character.update(ROLE)

    def wear(self, level=0):
        ids = {}
        with self.p.transaction() as db:
            for slot, kind in PARTS:
                iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,1,?,1)',
                                 (self.p.cid, int(kind), slot)).lastrowid
                ids[int(kind)] = iid
                if level:
                    db.execute('INSERT INTO native_fashion_strength VALUES(?,?,?)', (iid, self.p.cid, level))
        return ids

    def test_base_values_are_stable_and_inside_the_observed_range(self):
        meta = FASHION['25508']
        first = values('25508', 4242)
        self.assertEqual(first, values('25508', 4242))
        self.assertEqual(set(first), set(meta['base']))
        for name, spec in meta['base'].items():
            self.assertTrue(spec['low'] <= first[name] <= spec['high'], (name, first[name]))
        # 不同物品 id 在区间内取到不同值，说明区间确实参与出值。
        self.assertNotEqual({name: values('25508', 7)[name] for name in meta['base']},
                            {name: values('25508', 900001)[name] for name in meta['base']})

    def test_activation_lines_unlock_at_their_gates(self):
        base = values('25508', 4242)
        self.assertEqual(values('25508', 4242, 3), base)
        at4 = values('25508', 4242, 4)
        self.assertEqual(at4['抗青面'], base['抗青面'] + 200)  # +4 激活
        self.assertEqual(at4['抗浩然'], base['抗浩然'])
        at7 = values('25508', 4242, 7)
        self.assertEqual(at7['抗浩然'], base['抗浩然'] + 300)  # +7 激活
        self.assertEqual(at7['抗解体'], base['抗解体'])
        at10 = values('25508', 4242, 10)
        self.assertEqual(at10['抗解体'], base['抗解体'] + 300)  # +10 激活

    def test_worn_fashion_reaches_snapshot_resistance_panel_and_attributes(self):
        self.become_role()
        before = self.p.snapshot()
        ids = self.wear()
        after = self.p.snapshot()
        rolled = {kind: values(kind, iid) for kind, iid in ids.items()}

        bones = sum(row.get('根骨', 0) for row in rolled.values())
        flat_hp = sum(row.get('最大气血', 0) for row in rolled.values())
        self.assertEqual(after['cor'], before['cor'] + bones)
        # 根骨经 hero_stats 换算成气血上限，再叠时装的最大气血条。
        expected_hp = (before['hpmax'] + flat_hp
                       + hero_stats(dict(before, cor=after['cor']))['hpmax'] - hero_stats(before)['hpmax'])
        self.assertEqual(after['hpmax'], expected_hp)

        seal = sum(row.get('抗封印', 0) for row in rolled.values())
        faint = sum(row.get('抗昏睡', 0) for row in rolled.values())
        jieti = sum(row.get('抗解体', 0) for row in rolled.values())
        tianya = sum(row.get('抗天涯', 0) for row in rolled.values())
        self.assertTrue(seal and faint and jieti and tianya)
        for key, amount in (('ReSeal', seal * 10), ('ReFaint', faint * 10),
                            ('ReJieti', jieti), ('ReTianya', tianya)):
            self.assertEqual(after['cultivation'][key], amount, key)

        self.assertEqual(self.p.attribute_values()['HpMax'], after['hpmax'])
        reply = self.p.resistance_packet(1)
        self.assertEqual(mid(reply), 698)
        reader = MessageReader(reply[3:])
        self.assertEqual(reader.integer(), 1)
        panel = table(reader.string().decode('gb18030'))
        reader.finish()
        self.assertEqual(panel['ReSeal'], seal * 10)
        self.assertEqual(panel['ReFaint'], faint * 10)
        self.assertEqual(panel['ReJieti'], jieti)

        # 取下来后加成必须消失，不能留在快照里。
        with self.p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE id IN (%s)' % ','.join('?' for _ in ids), tuple(ids.values()))
        restored = self.p.snapshot()
        self.assertEqual((restored['cor'], restored['hpmax']), (before['cor'], before['hpmax']))
        self.assertEqual(restored['cultivation'].get('ReSeal'), 0)

    def test_strengthening_activation_changes_the_snapshot(self):
        self.become_role()
        ids = self.wear()
        plain = self.p.snapshot()
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_fashion_strength VALUES(?,?,10)', (ids[25508], self.p.cid))
        upgraded = self.p.snapshot()
        base = values('25508', ids[25508])
        # +10 后抗浩然、抗解体各多 300，抗青面多 200。
        self.assertEqual(upgraded['cultivation']['ReHaoran'] - plain['cultivation']['ReHaoran'], 300)
        self.assertEqual(upgraded['cultivation']['ReJieti'] - plain['cultivation']['ReJieti'], 300)
        self.assertEqual(upgraded['cultivation']['ReQingmian'] - plain['cultivation']['ReQingmian'], 200)
        self.assertEqual(base['抗浩然'] + 300, values('25508', ids[25508], 10)['抗浩然'])

    def test_worn_seal_resistance_changes_a_battle_control_roll(self):
        from native946_gameplay import ENEMY_ID
        from native946_role_battle import Runtime, solo_fighters

        self.become_role()
        self.game.begin_battle()
        fighters = solo_fighters(self.game)
        runtime = Runtime(fighters, {self.p.cid: self.game}, 1, Random(1), self.game.battle)
        with patch.object(runtime.rng, 'randrange', return_value=500):
            self.assertTrue(runtime.control(fighters[ENEMY_ID], fighters[self.p.cid], 'seal'))
        self.game.battle = None

        ids = self.wear()
        seal = values('25508', ids[25508])['抗封印']
        self.assertGreaterEqual(seal, 18)
        self.game.begin_battle()
        fighters = solo_fighters(self.game)
        runtime = Runtime(fighters, {self.p.cid: self.game}, 1, Random(1), self.game.battle)
        # 700‰ 基础封印命中被时装的抗封印抵消，掷到新的边界值即失败。
        with patch.object(runtime.rng, 'randrange', return_value=700 - seal * 10):
            self.assertFalse(runtime.control(fighters[ENEMY_ID], fighters[self.p.cid], 'seal'))


if __name__ == '__main__':
    unittest.main()
