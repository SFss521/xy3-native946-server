"""种族法宝战斗主动/被动技能与战斗技能面板下发（隔离存档离线测试）。"""

import unittest
from pathlib import Path
from time import monotonic

from native946_codec import number
from native946_game_login import message_id
from native946_login import MessageReader
import native946_race_fabao as rf
import native946_race_fabao_battle as rfb
import test_native946_refinement as fixtures


class RaceFabaoBattleTests(unittest.TestCase):
    setUp = fixtures.RefinementTests.setUp
    approach = fixtures.RefinementTests.approach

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

    def _set_yinyang(self, side):
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_race_fabao(character_id,skill_yinyang) VALUES(?,?) '
                       'ON CONFLICT(character_id) DO UPDATE SET skill_yinyang=excluded.skill_yinyang',
                       (self.p.cid, side))

    def _add_attr(self, tier, yinyang, index=17, value=10):
        self._set_yinyang(-1)
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_race_fabao_attributes VALUES(?,?,?,?,?)',
                       (self.p.cid, tier, yinyang, index, value))

    def test_sanctified_character_unlocks_without_story_script(self):
        self._sanctify()
        with self.p.transaction(write=False) as db:
            self.assertTrue(rf.unlocked(db, self.p.cid))
            saved, attrs = rf.state(db, self.p.cid)
        self.assertEqual(saved['tier'], 1)
        self.assertEqual(attrs, [])

    def test_non_sanctified_character_stays_locked(self):
        with self.p.transaction(write=False) as db:
            self.assertFalse(rf.unlocked(db, self.p.cid))
            with self.assertRaises(ValueError):
                rf.state(db, self.p.cid)
            self.assertEqual(rf.effects(db, self.p.cid,
                                        dict(sanctification=False, level=185, campaign={'runs': {}})), {})

    def test_yinyang_passive_effect_applies_to_sanctified(self):
        self._sanctify()
        self._add_attr(1, 1, 17, 25)  # 索引17=attack，阴属性
        with self.p.transaction(write=False) as db:
            self.assertEqual(rf.effects(db, self.p.cid,
                                        dict(sanctification=True, level=185, campaign={'runs': {}})),
                             {'attack': 25})

    def test_active_skill_follows_yinyang_and_race(self):
        self._sanctify(race=1)
        with self.p.transaction(write=False) as db:
            self.assertEqual(rfb.active_skill(db, self.p.cid, 1), 0)  # 阴阳数相同无主动技能
        self._set_yinyang(1)
        with self.p.transaction(write=False) as db:
            self.assertEqual(rfb.active_skill(db, self.p.cid, 1), 4857)  # 阴·大曼陀罗
        self._set_yinyang(2)
        with self.p.transaction(write=False) as db:
            self.assertEqual(rfb.active_skill(db, self.p.cid, 1), 4856)  # 阳·大曼陀罗

    def test_battle_view_emits_5258_with_active_skill(self):
        self._sanctify(race=1)
        self._set_yinyang(1)
        state = {'race_fabao': {'participants': {self.p.cid: (4857, 8, 1)},
                                'energy': 2, 'pending': {}, 'ready': {}}}
        packets = rfb.view(state, self.p.cid)
        self.assertEqual(len(packets), 2)
        self.assertTrue(packets[0].startswith(message_id(4467)))  # c_set_fabao_rage
        self.assertTrue(packets[1].startswith(message_id(5258)))
        self.assertIn('法术伤害结果下降'.encode('gb18030'), packets[1])
        self.assertIn('消耗玄意'.encode('gb18030'), packets[1])

    def test_submit_accepts_single_skill_id_param(self):
        self._sanctify(race=1)
        self._set_yinyang(1)
        fighters = {self.p.cid: {'id': self.p.cid, 'hp': 100, 'race': 1, 'controls': {}}}
        state = {'race_fabao': {'participants': {self.p.cid: (4857, 8, 1)},
                                'energy': 5, 'pending': {}, 'ready': {}},
                 'phase': 'input', 'deadline': monotonic() + 30, 'round': 1}
        rfb.submit(state, fighters, self.p.cid, MessageReader(number(4857)))
        self.assertEqual(state['race_fabao']['pending'][self.p.cid], (4857, 8, 1))
        self.assertEqual(state['race_fabao']['energy'], 0)
        with self.assertRaises(ValueError):
            rfb.submit(state, fighters, self.p.cid, MessageReader(number(4857)))

    def test_initialize_only_includes_unlocked_fighters(self):
        from unittest.mock import MagicMock
        fighters = {self.p.cid: {'id': self.p.cid, 'race': 1, 'hp': 100}}
        game = MagicMock()
        game.character = {'race': 1}
        game.progression = self.p
        # 未封圣：不建 race_fabao 阶段
        state = {}
        rfb.initialize(state, fighters, {self.p.cid: game})
        self.assertNotIn('race_fabao', state)
        # 封圣 180 + 阴属性：建立阶段并带 4857
        self._sanctify(race=1)
        self._set_yinyang(1)
        rfb.initialize(state, fighters, {self.p.cid: game})
        self.assertEqual(state['race_fabao']['participants'][self.p.cid], (4857, 8, 1))

    def test_gm_test_kit_enables_both_active_skills_end_to_end(self):
        """GM 发放测试道具/状态后，2149 战斗技能面板与玄意/神器主动技能可精确验证。"""
        from native946_gm_test_weapon import battle_skill_test_kit
        from native946_jueshi_effects import ACTIVE as JUESHI_ACTIVE

        cid = self.p.cid
        # 人族(race=1)阴属性 → 阴·大曼陀罗 4857，与用户诉求一致
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=1 WHERE id=?', (cid,))
        with self.p.transaction() as db:
            info = battle_skill_test_kit(db, cid)
        self.assertEqual(info['race'], 1)
        self.assertEqual(info['race_fabao_skill'], 4857)
        self.assertIn(info['jueshi_skill'], JUESHI_ACTIVE)
        with self.p.transaction(write=False) as db:
            self.assertEqual(rfb.active_skill(db, cid, 1), 4857)
            self.assertTrue(rf.unlocked(db, cid))
            saved, attrs = rf.state(db, cid)
            self.assertEqual(saved['tier'], 2)
            self.assertEqual(len(attrs), 2)
            self.assertEqual(rf.effects(db, cid,
                                        dict(sanctification=True, level=185, campaign={'runs': {}})),
                             {'attack': 25, 'initiative': 20})
        self.p._cached_snapshot = None
        pkt = self.p.combat_skills_packet()
        self.assertTrue(pkt.startswith(message_id(2149)))
        self.assertIn('消耗玄意'.encode('gb18030'), pkt)
        skills = self.p.battle_skills()
        ids = {row['skill_id'] for row in skills}
        self.assertIn(4857, ids)
        self.assertIn(info['jueshi_skill'], ids)

    def test_combat_skills_include_race_fabao_active(self):
        self._sanctify(race=1)
        self._set_yinyang(1)
        skills = self.p.battle_skills()
        self.assertIn(4857, {row['skill_id'] for row in skills})
        self.assertIn('消耗玄意', next(row['cost'] for row in skills if row['skill_id'] == 4857))
        # 699 技能面板仍只列已学技能，不能被种族法宝/神器主动技能污染
        self.assertNotIn(4857, {row['skill_id'] for row in self.p.combat_skills()})


    def test_race_fabao_cost_ends_with_digits_for_grey_out(self):
        """客户端 add_skill/tooltip 用 string.match(cost,'%d+$') 从 cost 末尾取所需玄意，
        与 RACE_FABAO_RAGE 比较决定技能格置灰；cost 末尾必须是纯数字且不能带 #n 颜色标签。"""
        import re
        self._sanctify(race=1)
        self._set_yinyang(1)
        cost = next(row['cost'] for row in self.p.battle_skills() if row['skill_id'] == 4857)
        m = re.search(r'\d+$', cost)
        self.assertIsNotNone(m, f'cost 末尾必须是纯数字: {cost!r}')
        self.assertEqual(int(m.group()), rfb.COST)
        self.assertNotIn('#n', cost)
        state = {'race_fabao': {'participants': {self.p.cid: (4857, 8, 1)},
                                'energy': 2, 'pending': {}, 'ready': {}}}
        p5258 = rfb.view(state, self.p.cid)[1]
        self.assertIn(f'消耗玄意：{rfb.COST}'.encode('gb18030'), p5258)
        self.assertNotIn(f'消耗玄意：{rfb.COST}#n'.encode('gb18030'), p5258)

    def test_s_use_race_fabao_queues_placeholder_order_and_does_not_stall_battle(self):
        """战斗技能面板「种族」分类 s_use(9, 4858) 入队后必须落占位指令触发结算，
        不能只入 pending 就 return（实机 2026-12-22 卡战斗 1分43秒根因）。"""
        import test_native946_wilderness_party as wfixtures
        from native946_game_login import message_id as mid
        from native946_login import MessageReader
        from native946_codec import number

        case = wfixtures.WildernessPartyTests('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        # 复用同一隔离存档，给主角封圣 + 阴属性 → 人族主动技能 4857
        cid = case.a.character['id']
        with case.a.progression.transaction() as db:
            db.execute('UPDATE characters SET race=?,level=? WHERE id=?', (1, 185, cid))
            db.execute('INSERT INTO cultivation_state(character_id,sanctification) VALUES(?,1) '
                       'ON CONFLICT(character_id) DO UPDATE SET sanctification=1', (cid,))
            db.execute('INSERT INTO native_race_fabao(character_id,skill_yinyang) VALUES(?,1) '
                       'ON CONFLICT(character_id) DO UPDATE SET skill_yinyang=1', (cid,))
        case.a.character.update(race=1, level=185)
        battle = case.battle(party=False)
        try:
            self.assertIn('race_fabao', battle.state)
            phase = battle.state['race_fabao']
            self.assertEqual(phase['participants'][cid][0], 4857)
            phase['energy'] = 10
            enemy = battle.enemies()[0]
            reply = battle.receive(case.a, 2185, MessageReader(
                b''.join(number(n) for n in (9, 4857, enemy['id']))))
            # 入队成功：扣玄意、占位指令落库，战斗不再停在等输入
            self.assertEqual(phase['energy'], 5)
            self.assertIn(cid, battle.state['orders'])
            self.assertEqual(battle.state['orders'][cid]['kind'], 'race_fabao')
            self.assertEqual(battle.state['orders'][cid]['skill_id'], 4857)
            self.assertNotIn(cid, phase['pending'] or {})
        finally:
            battle.finish(False)
