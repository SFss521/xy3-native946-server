"""道具商品表完整性回归：背包里出现的每一件物品都必须能构建同步包。

背景：2026-12-15 反馈「GM 发放测试武器后游戏里毫无反应」。根因是角色 1 背包含
type 47020（经验符）而服务端道具表没有该定义，item_records() 抛 KeyError，
整个物品/装备同步包构建失败；客户端因此收不到任何刷新。本测试锁住两点：
1. 本机存档里持有的每一种道具类型都在道具表里，不需要走兜底；
2. 每个角色的 item_packets() 都能完整构建（含 GM 测试武器/项链所在槽位）。
"""
from pathlib import Path
import sqlite3
import unittest


class ItemMetadataTests(unittest.TestCase):
    database = Path(__file__).resolve().with_name('client-946-accounts.sqlite3')

    def setUp(self):
        if not self.database.is_file():
            self.skipTest('本机存档不存在')
        from native946_progression import DATA, Progression
        self.items = DATA['items']
        self.Progression = Progression
        self.db = sqlite3.connect(str(self.database))
        self.db.row_factory = sqlite3.Row

    def tearDown(self):
        self.db.close()

    def characters(self):
        return [dict(row) for row in
                self.db.execute('SELECT id,owner FROM characters ORDER BY id')]

    def test_held_item_types_all_have_metadata(self):
        held = sorted(int(row[0]) for row in self.db.execute('SELECT DISTINCT type FROM inventory'))
        missing = [kind for kind in held if str(kind) not in self.items]
        self.assertEqual(missing, [], '道具表缺少这些类型的定义：%s' % missing)

    def test_experience_charm_and_spirit_pill_have_real_metadata(self):
        self.assertEqual(self.items['47020']['name'], '经验符')
        self.assertEqual(self.items['6023']['name'], '灵兽丹')
        # 图标 0 是 item_records 的兜底值，正规条目必须有图标。
        self.assertTrue(self.items['47020']['icon'])
        self.assertTrue(self.items['6023']['icon'])

    def test_item_packets_build_for_every_character(self):
        for character in self.characters():
            progression = self.Progression(str(self.database), character['owner'], character['id'])
            packets = progression.item_packets()
            self.assertIsInstance(packets, tuple, '角色 %s 的同步包无法构建' % character['id'])
            self.assertTrue(packets)


if __name__ == '__main__':
    unittest.main()