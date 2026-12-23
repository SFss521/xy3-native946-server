"""物品栏页边界：过期临时物品栏与未开启的百纳袋页。

真服里 15 页是临时物品栏（摘星袋）、16-18 页是百纳袋扩充页，没开就不该往
里放东西；但旧版 GM 工具固定往这些页发放，物品留在服务端不认的页里，
客户端看不到也用不了，表现就是「发了不到账」「其他物品栏无法使用」。
"""
import unittest

from native946_mall_bags import pages as bag_pages
from test_native946_progression import ProgressionTests as fixtures


class InventoryPageBoundaryTests(unittest.TestCase):
    setUp = fixtures.setUp

    def stash(self, kind, page, slot, amount=1):
        with self.p.transaction() as db:
            return db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                (self.p.cid, kind, page, slot, amount)).lastrowid

    def test_closed_page_only_allows_moving_inside_itself(self):
        # 角色没开临时物品栏，旧存档里残留的第 15 页物品仍要能整理和取出。
        item = self.stash(6009, 15, 1)
        with self.p.transaction(write=False) as db:
            self.assertNotIn(15, bag_pages(db, self.p.cid))
        changed = self.p.move_item(item, 15, 7)
        self.assertEqual(changed, {item})
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item,)).fetchone()
        self.assertEqual((row['page'], row['slot']), (15, 7))

    def test_closed_page_still_rejects_items_from_an_open_page(self):
        item = self.stash(6009, 8, 24)
        with self.p.transaction(write=False) as db:
            self.assertNotIn(15, bag_pages(db, self.p.cid))
        with self.assertRaises(ValueError) as caught:
            self.p.move_item(item, 15, 1)
        self.assertIn('物品栏未开启', str(caught.exception))

    def test_closed_page_item_can_be_taken_back_to_an_open_page(self):
        item = self.stash(6213, 15, 2)
        changed = self.p.move_item(item, 8, 24)
        self.assertEqual(changed, {item})
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item,)).fetchone()
        self.assertEqual((row['page'], row['slot']), (8, 24))

    def test_drop_on_any_open_page_resolves_an_empty_slot(self):
        # 客户端把物品丢到某一页的空白处只发页号，格子号是 -1。
        with self.p.transaction() as db:
            db.execute("INSERT INTO cosmetic_features VALUES(?,?,?,0) "
                       "ON CONFLICT(character_id,key) DO UPDATE SET value=2",
                       (self.p.cid, 'bag_item', 2))
        with self.p.transaction(write=False) as db:
            opened = bag_pages(db, self.p.cid)
        target = opened[-1]
        self.assertGreater(len(opened), 1)
        item = self.stash(6009, opened[0], 24)
        page, slot = self.p.free_bag_slot(prefer=target)
        self.assertEqual(page, target)
        changed = self.p.move_item(item, page, slot, opened[0])
        self.assertEqual(changed, {item})
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item,)).fetchone()
        self.assertEqual((row['page'], row['slot']), (page, slot))

    def test_worn_wardrobe_uses_garment_and_charm_ids_on_the_wire(self):
        # 场景对象（1590/1592/2501）直接拿下行 hat_id/suit_id/cloak_id/charm_* 当
        # GarmentId/CharmId 查模型（实测发 12017/22017/32017 有衣服、发 ItemType
        # 56227/56228/56229 时模型全 0 人物裸体）。必须发 GarmentId/CharmId。
        with self.p.transaction() as db:
            for kind, slot in ((56005, 10), (56006, 11), (56007, 12), (56222, 15)):
                db.execute(
                    'INSERT INTO inventory(character_id,type,page,slot,amount) '
                    'VALUES(?,?,29,?,1)', (self.p.cid, kind, slot))
        from native946_cosmetics import appearance
        from native946_characters import scene_actor_packet, scene_player
        with self.p.transaction(write=False) as db:
            worn = appearance(db, self.p.cid)
        self.assertEqual(
            (worn['hat_id'], worn['suit_id'], worn['cloak_id'], worn['charm_nimbus']),
            (12001, 22001, 32001, 50001))
        character = {**self.character, 'appearance': {**worn, 'mount_ride': 1}}
        scene = scene_player(character)
        self.assertEqual(
            (scene['hat_id'], scene['suit_id'], scene['cloak_id'], scene['charm_nimbus']),
            (12001, 22001, 32001, 50001))
        packet = scene_actor_packet(character)
        message = int.from_bytes(packet[1:3], 'little') if packet[0] == 0 else packet[0]
        self.assertEqual(message, 1592)

    def test_gm_tidy_and_give_preserve_worn_cosmetics_and_route_wardrobe_items(self):
        try:
            import gm_tool
        except ImportError as error:  # 服务端 runtime 无 tkinter，GUI 工具测试跳过
            self.skipTest(f'gm_tool unavailable: {error}')
        store = gm_tool.Store(self.path)
        with self.p.transaction() as db:
            worn = db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) '
                'VALUES(?,56005,29,10,1)', (self.p.cid,)).lastrowid
            closet = db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) '
                'VALUES(?,56006,25,1,1)', (self.p.cid,)).lastrowid
            stranded = db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) '
                'VALUES(?,6009,16,1,1)', (self.p.cid,)).lastrowid
        self.assertEqual(store.tidy_inventory(self.p.cid), 1)
        with self.p.transaction(write=False) as db:
            rows = {r['id']: dict(r) for r in db.execute(
                'SELECT id,page,slot FROM inventory WHERE character_id=?', (self.p.cid,))}
            opened = bag_pages(db, self.p.cid)
        self.assertEqual((rows[worn]['page'], rows[worn]['slot']), (29, 10))
        self.assertEqual((rows[closet]['page'], rows[closet]['slot']), (25, 1))
        self.assertIn(rows[stranded]['page'], opened)
        self.assertEqual(store.give_items(self.p.cid, 56227, 1, 1), 1)
        from native946_cosmetics import PAGES as COSMETIC_PAGES
        with self.p.transaction(write=False) as db:
            given = db.execute(
                'SELECT page FROM inventory WHERE character_id=? AND type=56227 '
                'ORDER BY id DESC LIMIT 1', (self.p.cid,)).fetchone()
        self.assertIn(given['page'], COSMETIC_PAGES)

    def test_gm_equipment_grants_land_in_bag(self):
        """2026-12-21：GM 发放普通装备/仙器/神器/测试装备统一放入已开启背包，不再直写装备页。"""
        try:
            import gm_tool
        except ImportError as error:  # 服务端 runtime 无 tkinter，GUI 工具测试跳过
            self.skipTest(f'gm_tool unavailable: {error}')
        store = gm_tool.Store(self.path)
        gm_tool.Catalog.load()
        fairy_label, fairy_profile = next(
            (label, profile) for label, profile in gm_tool.Catalog.profiles
            if label.startswith('幻羽｜'))
        self.assertIn('仙器', fairy_label)
        result = store.give_equipment(self.p.cid, fairy_profile, count=2)
        status, weapon_id, _ = store.give_test_weapon(self.p.cid)
        self.assertEqual(status, 'granted')
        from native946_jueshi import ITEMS as JUESHI_ITEMS
        artifact_id = store.give_jueshi(self.p.cid, next(iter(JUESHI_ITEMS)), 0)
        with self.p.transaction(write=False) as db:
            opened = set(bag_pages(db, self.p.cid, True))
            rows = {r['id']: dict(r) for r in db.execute(
                'SELECT id,page,slot FROM inventory WHERE character_id=?', (self.p.cid,))}
            equipment_pages = {1, 3, 4}
        for item_id in [item_id for item_id, _ in result] + [weapon_id, artifact_id]:
            self.assertIn(rows[item_id]['page'], opened)
            self.assertNotIn(rows[item_id]['page'], equipment_pages)


if __name__ == '__main__':
    unittest.main()
