"""807 分派之外的道具：右键使用必须有真实效果或准确提示。

2026-12-15 排查结论：客户端脚本里没有「当前不能使用该物品」这句，提示来自服务端
Progression.use_item 的药品兜底。本测试锁住 22 类未覆盖道具的修复：
装备右键穿戴、大愿经真气、人参果王经验、九千年蟠桃熟练度、灵兽丹守护经验、
精选武侯图礼包，以及材料/兑换/界面类道具的准确提示（不再统一回「当前不能使用」）。

注：game.receive 会把玩法里的 ValueError 转成系统提示包，所以需要断言「抛错」的
场景直接调用 dispatch，成功场景仍走 807 端到端。
"""
import unittest

from native946_codec import packet, string_field
from native946_login import MessageReader
from native946_school import SKILLS
import native946_item_use as item_use
import test_native946_battle_actions as fixtures


class ItemUseTests(unittest.TestCase):
    setUp = fixtures.BattleActionTests.setUp
    call = fixtures.BattleActionTests.call

    def give(self, kind, page=8, slot=1, count=1):
        with self.p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=? AND page=? AND slot=?',
                       (self.c['id'], page, slot))
            return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                              (self.c['id'], kind, page, slot, count)).lastrowid

    def items(self):
        return {i['id']: i for i in self.p.snapshot()['items']}

    def quantity_input(self, text):
        session = self.g.item_use_quantity_session
        values = [] if text is None else [text]
        payload = packet(1033, [('array', 'string'), 'number'], [values, session['token']])
        return self.g.receive(1033, MessageReader(payload[3:]))

    @staticmethod
    def mids(reply):
        return [fixtures.mid(reply)] if isinstance(reply, bytes) else [fixtures.mid(p) for p in reply]

    @staticmethod
    def total_exp(pet):
        from native946_level_exp import guardian_cost
        return pet['experience'] + guardian_cost(0, pet['level'], pet)

    def test_dayangjing_adds_zhenqi_through_807_and_caps_daily_uses(self):
        from native946_role_growth import talents
        item = self.give(item_use.DAYANGJING, count=item_use.DAYANGJING_DAILY + 1)
        with self.p.transaction() as db:
            before = talents(db, self.c['id']).get('zhenqi', 0)
        # 持有数量>1：807 先弹 1023 原生数字输入框，不直接消耗。
        self.assertEqual(fixtures.mid(self.call(807, 0, item)), 1023)
        with self.p.transaction() as db:
            self.assertEqual(talents(db, self.c['id']).get('zhenqi', 0), before)
        self.quantity_input('1')
        with self.p.transaction() as db:
            self.assertEqual(talents(db, self.c['id'])['zhenqi'],
                             before + item_use.DAYANGJING_ZHENQI)
        for _ in range(item_use.DAYANGJING_DAILY - 1):
            item_use.dispatch(self.g, 0, item)
        with self.assertRaises(ValueError) as caught:
            item_use.dispatch(self.g, 0, item)
        self.assertIn('上限', str(caught.exception))
        with self.p.transaction() as db:
            self.assertEqual(talents(db, self.c['id'])['zhenqi'],
                             before + item_use.DAYANGJING_ZHENQI * item_use.DAYANGJING_DAILY)

    def test_quantity_input_uses_selected_amount_and_rejects_invalid(self):
        from native946_role_growth import talents
        item = self.give(item_use.DAYANGJING, count=4)
        with self.p.transaction() as db:
            before = talents(db, self.c['id']).get('zhenqi', 0)
        prompt = self.call(807, 0, item)
        self.assertEqual(fixtures.mid(prompt), 1023)
        self.assertIn(string_field('一键使用'.encode('gb18030')), prompt)
        self.assertIn('拥有数量：4'.encode('gb18030'), prompt)
        self.assertIn('最小1、最大4'.encode('gb18030'), prompt)
        # 超出持有量：回提示且不消耗；会话保留可重填。
        self.assertIn(98, self.mids(self.quantity_input('5')))
        self.assertIsNotNone(self.g.item_use_quantity_session)
        self.assertIn(item, self.items())
        # 取消（空输入）：关闭对话框，不消耗。
        self.assertEqual(fixtures.mid(self.quantity_input(None)), 1183)
        self.assertIsNone(self.g.item_use_quantity_session)
        self.assertIn(item, self.items())
        # 重新右键并一次使用 3 个。
        self.assertEqual(fixtures.mid(self.call(807, 0, item)), 1023)
        self.quantity_input('3')
        with self.p.transaction() as db:
            self.assertEqual(talents(db, self.c['id'])['zhenqi'],
                             before + item_use.DAYANGJING_ZHENQI * 3)
        self.assertEqual(int(self.items()[item]['amount']), 1)

    def test_quantity_guardian_items_require_guardian_target(self):
        item = self.give(47100, count=2)
        reply = self.call(807, 0, item)
        self.assertEqual(fixtures.mid(reply), 98)
        self.assertIn('守护'.encode('gb18030'), reply)
        self.assertEqual(int(self.items()[item]['amount']), 2)
        self.assertIsNone(getattr(self.g, 'item_use_quantity_session', None))

    def test_guardian_exp_pill_batch_updates_only_used_item_and_summon(self):
        item = self.give(47100, count=3)   # 元婴灵丹：每颗 200000 经验
        before = self.total_exp(self.s.get(self.sid))
        self.assertEqual(fixtures.mid(self.call(807, self.sid, item)), 1023)
        reply = self.quantity_input('2')
        mids = self.mids(reply)
        self.assertEqual(self.total_exp(self.s.get(self.sid)), before + 400000)
        self.assertEqual(int(self.items()[item]['amount']), 1)
        self.assertIn(706, mids)
        self.assertNotIn(699, mids)
        self.assertNotIn(1314, mids)
        self.assertEqual(mids.count(786), 1)

    def test_guardian_exp_pill_single_use_returns_compact_packets(self):
        item = self.give(47101, count=1)   # 珍品灵丹：每颗 1000000 经验
        self.p.item_packets()              # 模拟登录已下发过背包（known 缓存含该物品）
        before = self.total_exp(self.s.get(self.sid))
        reply = self.call(807, self.sid, item)
        mids = self.mids(reply)
        self.assertEqual(self.total_exp(self.s.get(self.sid)), before + 1000000)
        self.assertNotIn(item, self.items())
        self.assertIn(706, mids)
        self.assertNotIn(699, mids)
        self.assertNotIn(1314, mids)
        self.assertEqual(mids.count(780) + mids.count(786), 1)

    def test_ginseng_king_adds_level_scaled_experience(self):
        item = self.give(item_use.GINSENG_KING)
        before = self.p.snapshot()
        self.call(807, 0, item)
        after = self.p.snapshot()
        self.assertEqual(after['experience'] - before['experience'],
                         int(before['level']) * item_use.GINSENG_MULTIPLIER)
        self.assertNotIn(item, self.items())

    def test_peach_9000_raises_one_spell_rank(self):
        all_spells = {spell for spells in SKILLS.values() for spell in spells}
        skill = next(kind for kind in self.p.snapshot()['skills'] if kind in all_spells)
        with self.p.transaction() as db:
            # 蟠桃随机挑一项未满熟练度的法术；把其它法术设为满级，锁定候选便于断言。
            db.execute('UPDATE learned_skills SET rank=999999 WHERE character_id=?', (self.c['id'],))
            db.execute('INSERT OR REPLACE INTO learned_skills(character_id,skill_id,rank) VALUES(?,?,0)',
                       (self.c['id'], skill))
        item = self.give(item_use.PEACH_9000)
        self.call(807, 0, item)
        with self.p.transaction() as db:
            rank = db.execute('SELECT rank FROM learned_skills WHERE character_id=? AND skill_id=?',
                              (self.c['id'], skill)).fetchone()[0]
        self.assertEqual(rank, item_use.PEACH_9000_RANK)

    def test_guardian_exp_pill_requires_guardian_target(self):
        item = self.give(item_use.GUARDIAN_EXP_PILL)
        with self.assertRaises(ValueError) as caught:
            item_use.dispatch(self.g, 0, item)
        self.assertIn('守护', str(caught.exception))
        self.assertIn(item, self.items())

    def test_wuhou_box_grants_one_wuhou_chart(self):
        from native946_court_npcs import _fodder_pool
        item = self.give(item_use.WUHOU_BOX)
        before = set(self.items())
        item_use.dispatch(self.g, 0, item)
        after = self.items()
        added = [i for i in after if i not in before]
        self.assertEqual(len(added), 1, '礼包应恰好发放一本武侯图：%r' % added)
        self.assertIn(int(after[added[0]]['type']), _fodder_pool())
        self.assertNotIn(item, after)

    def test_neidan_box_grants_one_advanced_pill(self):
        from native946_neidan import ITEM_TYPES, PILL_TYPES
        advanced = {kind for kind, pill in ITEM_TYPES.items() if PILL_TYPES.get(pill) == 2}
        item = self.give(item_use.NEIDAN_BOX)
        before = set(self.items())
        item_use.dispatch(self.g, 0, item)
        after = self.items()
        added = [i for i in after if i not in before]
        self.assertEqual(len(added), 1, '宝箱应恰好发放一颗高级内丹：%r' % added)
        self.assertIn(int(after[added[0]]['type']), advanced)
        self.assertNotIn(item, after)

    def test_wearable_instance_in_bag_can_be_worn(self):
        from native946_gm_test_weapon import grant
        with self.p.transaction() as db:
            grant(db, self.c['id'])
        item_id = next(i['id'] for i in self.p.snapshot()['items'] if i['type'] == 5573)
        page, slot = self.p.free_bag_slot(self.p.snapshot())
        self.p.move_item(item_id, page, slot)
        self.call(807, 0, item_id)
        snapshot = self.p.snapshot()
        self.assertIn(item_id, snapshot['equipment'])
        self.assertEqual(snapshot['equipment'][item_id]['slot'], 4)
        self.assertEqual(next(i['page'] for i in snapshot['items'] if i['id'] == item_id),
                         snapshot['equipment_page'])

    def test_equipment_without_instance_reports_exact_reason(self):
        item = self.give(18182)
        with self.assertRaises(ValueError) as caught:
            item_use.dispatch(self.g, 0, item)
        self.assertIn('实例数据', str(caught.exception))

    def test_materials_and_interface_items_give_exact_hints(self):
        cases = {6134: '炼化', 8775: '兑换', 45675: '洗髓', 47630: '化境',
                 47821: '化境', 6745: '星宿', 46979: '修抗', 6015: '炼气', 6035: '炼气',
                 6046: '炼化', 6106: '炼化', 45161: '炼化', 6110: '作坊',
                 46207: '时装', 46546: '炼化', 47223: '墨陌仟', 47411: '宝石'}
        for kind, keyword in cases.items():
            item = self.give(kind)
            with self.assertRaises(ValueError) as caught:
                item_use.dispatch(self.g, 0, item)
            self.assertIn(keyword, str(caught.exception))
            self.assertNotIn('不能使用', str(caught.exception))


if __name__ == '__main__':
    unittest.main()