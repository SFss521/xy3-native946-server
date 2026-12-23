"""装备性别/角色穿戴校验的回归测试（2026-12-21）。

覆盖：
1. 女角色右键男仙器（幻羽 7570，role=男）被拒，物品留在背包；
2. 男角色满足等级后可以正常右键穿戴；
3. 角色标签同时含性别与种族名（如「男,人族」）也不能用种族绕过性别限制；
4. 旧版 GM 直接写进装备页的异性装备在登录清理时移回背包。
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number
from native946_equipment import persist, release_role_mismatches, wear_issues
from native946_fairy_catalog import creation
from native946_gameplay import NativeGameplay
from native946_login import MessageReader
from test_native946_battle_actions import mid


class EquipmentRoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'fixture.sqlite3'
        LocalAccounts(self.path).register({'username': 'owner946', 'password': '123456789'})
        self.characters = Characters(self.path)

    def new_game(self, role_id, name):
        character = self.characters.create('owner946', name, role_id)
        return NativeGameplay(character, self.characters, lambda: ())

    def give_instance(self, game, kind, *, role=None, page=8, slot=None):
        profile, properties = creation(kind)
        if role is not None:
            profile['role'] = role
        cid = game.progression.cid
        with game.progression.transaction() as db:
            if slot is None:
                occupied = {r[0] for r in db.execute(
                    'SELECT slot FROM inventory WHERE character_id=? AND page=?', (cid, page))}
                slot = next(s for s in range(1, 25) if s not in occupied)
            item_id = db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                (cid, kind, page, slot)).lastrowid
            persist(db, cid, item_id, profile, properties)
        return item_id

    def item_page(self, game, item_id):
        with game.progression.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (item_id,)).fetchone()
        return row['page'], row['slot']

    def send(self, game, kind, *args):
        return game.receive(kind, MessageReader(b''.join(number(n) for n in args)))

    def test_female_cannot_wear_male_fairy_equipment(self):
        game = self.new_game(201, '女测试甲')   # 媚灵狐 sex=2
        item_id = self.give_instance(game, 7570)  # 幻羽 1 阶 role=男
        page, slot = self.item_page(game, item_id)
        reply = self.send(game, 807, 0, item_id)
        self.assertEqual(mid(reply), 98)
        self.assertIn('装备角色要求不匹配'.encode('gb18030'), reply)
        self.assertEqual(self.item_page(game, item_id), (page, slot))

    def test_male_character_can_wear_male_fairy_equipment(self):
        game = self.new_game(311, '男测试乙')   # 武尊神 sex=1
        cid = game.progression.cid
        with game.progression.transaction() as db:
            db.execute('UPDATE characters SET level=200 WHERE id=?', (cid,))
        item_id = self.give_instance(game, 7570)
        reply = self.send(game, 807, 0, item_id)
        self.assertEqual(self.item_page(game, item_id), (game.progression.snapshot()['equipment_page'], 1))
        self.assertNotIn('装备角色要求不匹配'.encode('gb18030'), reply if isinstance(reply, bytes)
                         else b''.join(reply))

    def test_gender_tag_cannot_be_bypassed_by_race_tag(self):
        game = self.new_game(102, '女测试丙')   # 潇湘 人族 sex=2
        snapshot = game.progression.snapshot()
        instance = {'slot': 1, 'role': '男,人族', 'properties': {},
                    'requirements': {'level': 0, 'rebirth': 0}}
        issues = list(wear_issues(snapshot, instance, 1))
        self.assertEqual(issues[0], ('role', '装备角色要求不匹配。'))

    def test_female_gear_allowed_for_female_character(self):
        game = self.new_game(201, '女测试丁')
        snapshot = game.progression.snapshot()
        instance = {'slot': 1, 'role': '女', 'properties': {},
                    'requirements': {'level': 0, 'rebirth': 0}}
        self.assertEqual(list(wear_issues(snapshot, instance, 1)), [])

    def test_login_cleanup_moves_legacy_male_gear_off_female_equipment_page(self):
        game = self.new_game(201, '女测试戊')
        item_id = self.give_instance(game, 7570, page=1)  # 模拟旧 GM 直写装备页
        from native946_mall_bags import pages
        with game.progression.transaction() as db:
            moved = release_role_mismatches(db, game.progression)
            opened = set(pages(db, game.progression.cid, True))
        self.assertEqual(moved, 1)
        page, _ = self.item_page(game, item_id)
        self.assertIn(page, opened)
        self.assertNotIn(page, (1, 3, 4))

    def test_gm_tool_grant_does_not_equip_male_gear_on_female(self):
        try:
            import gm_tool
        except ImportError as error:
            self.skipTest(f'gm_tool unavailable: {error}')
        game = self.new_game(201, '女测试己')
        cid = game.progression.cid
        gm_tool.Catalog.load()
        _, profile = next((label, profile) for label, profile in gm_tool.Catalog.profiles
                          if label.startswith('幻羽｜'))
        store = gm_tool.Store(self.path)
        granted = store.give_equipment(cid, profile, count=1)
        item_id = granted[0][0]
        page, _ = self.item_page(game, item_id)
        self.assertNotIn(page, (1, 3, 4))
        self.assertEqual(game.progression.snapshot()['equipment_page'], 1)


if __name__ == '__main__':
    unittest.main()
