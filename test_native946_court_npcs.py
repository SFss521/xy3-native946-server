from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import native946_court_npcs as court_npcs
from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number, packet
from native946_court_npcs import (ITEM_MIDIAN, ITEM_NEIDAN_BOX, JING_BOOKS,
                                  jing_reroll,
                                  QIFU_SYSTEM, TIANJIE_SYSTEM, execute, fodder_count,
                                  guardian_grade, huahun, jing_open, liangji_confirm, menu,
                                  merge_confirm, qifu_pray)
from native946_game_login import NativeGameLogin
from native946_role_systems import save, state
from native946_tickets import NativeTickets

SUPER = 3292    # 美猴王，天缘分档「超级」
RARE = 3401     # 境·哪吒，天缘分档「珍稀」
WUHOU = 6214    # 武侯天演图·万物之灵


class CourtNpcTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        database = Path(self.temp.name) / 'accounts.sqlite3'
        accounts = LocalAccounts(database)
        accounts.register({'username': '123123123', 'password': '123456789'})
        self.characters = Characters(database)
        self.login = NativeGameLogin(0, NativeTickets(), number, None, self.characters)
        self.login.username = '123123123'
        created = self.characters.create('123123123', '钦天监', 702)
        self.login.created_character = created
        self.login.receive(packet(915, ['number'], [created['id']]))
        self.game = self.login.gameplay
        self.cid = self.game.progression.cid

    # -- 夹具

    def give(self, item_type, amount):
        from native946_temp_inventory import award

        with self.game.progression.transaction() as db:
            award(db, self.game.progression, 'test:' + str(item_type) + ':' + str(amount),
                  {item_type: amount})

    def count(self, item_type):
        from native946_court_npcs import item_count

        with self.game.progression.transaction(write=False) as db:
            return item_count(db, self.cid, item_type)

    def pet(self, kind, *, level=1, name=None):
        self._pets = getattr(self, '_pets', 0) + 1
        sid = self.game.summons.acquire(kind, 'test-pet:%s:%s' % (kind, self._pets))
        if level != 1:
            with self.game.progression.transaction() as db:
                db.execute('UPDATE summons SET level=? WHERE id=?', (level, sid))
        if name:
            self.game.summons.rename(sid, name)
        return sid

    # -- 菜单

    def test_three_npcs_open_their_own_menus(self):
        for scene, npc, op in ((2002, 1201, 'native_merge'), (2002, 1388, 'native_panel'),
                               (2002, 1389, 'native_panel')):
            with self.subTest(npc=npc):
                npc_row = dict(scene_id=scene, npc_id=npc, name='', title='', desc='',
                               npc_type=1, shape=2430)
                reply = menu(self.game, npc_row)
                self.assertIsNotNone(reply)
                self.assertTrue(self.game.dialog_actions)
                self.assertTrue(any(isinstance(action, dict) and action.get('op') == op
                                    for action in self.game.dialog_actions))

    def test_unknown_npc_is_not_handled(self):
        self.assertIsNone(menu(self.game, dict(scene_id=2003, npc_id=1, name='', title='', desc='')))

    def test_npc_services_routes_the_three_npcs(self):
        from native946_npc_services import NpcServices
        from native946_world import world

        catalog = world()
        for npc_id in (1201, 1388, 1389):
            with self.subTest(npc=npc_id):
                npc = catalog.npc(2002, npc_id)
                self.assertIsNotNone(npc)
                self.assertIsNotNone(NpcServices(self.game).menu(npc))

    def test_guardian_grades_follow_lottery_tiers(self):
        self.assertEqual(guardian_grade(SUPER), '超级')
        self.assertEqual(guardian_grade(RARE), '珍稀')

    # -- 祈福祭天

    def test_qifu_consumes_wuhou_and_records_progress(self):
        self.give(WUHOU, 6)
        qifu_pray(self.game)
        # 消耗 3 张，抽到前两档时再返还 1-2 张。
        with self.game.progression.transaction(write=False) as db:
            left = fodder_count(db, self.cid)
        self.assertIn(left, (3, 4, 5))
        with self.game.progression.transaction(write=False) as db:
            value = state(db, self.cid, QIFU_SYSTEM, {})
        self.assertEqual(value['draws'], 1)
        self.assertIn(value['stage'], range(5))

    def test_qifu_free_draw_does_not_consume_items(self):
        self.give(WUHOU, 3)
        with self.game.progression.transaction() as db:
            save(db, self.cid, QIFU_SYSTEM, dict(stage=3, free=1, draws=0, fortune='', fortune_day=''))
        qifu_pray(self.game)
        with self.game.progression.transaction(write=False) as db:
            self.assertGreaterEqual(fodder_count(db, self.cid), 3)
        with self.game.progression.transaction(write=False) as db:
            value = state(db, self.cid, QIFU_SYSTEM, {})
        self.assertEqual(value['free'], 0)
        self.assertEqual(value['draws'], 1)

    # -- 境技能与化魂

    def test_jing_open_installs_skill_in_jing_slot(self):
        # 与客户端面板同源的开销：1 本武侯秘典 + 5000000 现金。
        from native946_innate_training import jing_books

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_MIDIAN, 1)
        with self.game.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (5000100, self.cid))
            # 客户端「境」格要等守护化境后才开放，开启境技能前先给 1 境 1 天。
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        jing_open(self.game, sid)
        self.assertEqual(self.count(ITEM_MIDIAN), 0)
        with self.game.progression.transaction(write=False) as db:
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
            books = jing_books(db, sid)
        self.assertEqual(gold, 100)
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]['position'], 13)
        self.assertLess(books[0]['base'], 0)
        # 面板显示位：wire position 必须保留 13，客户端「特殊技能」页靠
        # transfer_jing_skill_list 把 13 映射到第一行最后一格（第 6 格）。
        from native946_skillbooks import SkillBooks

        stunts, _ = SkillBooks(self.game.summons).list_state(sid)
        shown = next(row for row in stunts if row['stunt_id'] == books[0]['skill'])
        self.assertEqual(shown['position'], 13)
        self.assertEqual(stunts[-1]['stunt_id'], books[0]['skill'])

    def test_jing_reroll_swaps_skill_for_soul_stone(self):
        # 重悟材料是超级守护魂石（47821），不再是高级守护内丹宝箱。
        from native946_court_npcs import ITEM_HUNSHI
        from native946_innate_training import jing_books
        from native946_innate_training import schema as training_schema

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_HUNSHI, 1)
        with self.game.progression.transaction() as db:
            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)', (sid, 301, 4146, 13))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (2500100, self.cid))
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        from native946_court_npcs import jing_reroll_choose, jing_reroll_start

        jing_reroll_start(self.game, sid)
        # 4254 只扣材料并弹对比窗，落库要等玩家点「使用新技能」。
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual([row['skill'] for row in jing_books(db, sid)], [4146])
        jing_reroll_choose(self.game, sid, 1)
        self.assertEqual(self.count(ITEM_HUNSHI), 0)
        with self.game.progression.transaction(write=False) as db:
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
            books = jing_books(db, sid)
        self.assertEqual(gold, 100)
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]['position'], 13)

    def test_jing_reroll_reopens_pending_panel_without_charging(self):
        # 上一次对比窗口没选完（掉线、关窗）时再点重悟：不能报「上一次境技能
        # 重悟还没有选择保留或使用新技能」卡死，也不能重复扣费——直接把原来那
        # 组「原技能 / 新技能」再弹一次。
        from native946_court_npcs import ITEM_HUNSHI, jing_reroll_start
        from native946_game_login import message_id
        from native946_innate_training import schema as training_schema

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_HUNSHI, 1)
        with self.game.progression.transaction() as db:
            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)', (sid, 301, 4146, 13))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (2500100, self.cid))
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)

        with patch.object(court_npcs, '_world_broadcast'), \
                patch.object(court_npcs, 'screen_notice', return_value=b''):
            jing_reroll_start(self.game, sid)

        def snapshot():
            with self.game.progression.transaction(write=False) as db:
                gold = db.execute('SELECT gold FROM characters WHERE id=?',
                                  (self.cid,)).fetchone()[0]
                pending = court_npcs._reroll_pending(db, self.cid)
            return gold, dict(pending)

        gold, pending = snapshot()
        self.assertEqual(self.count(ITEM_HUNSHI), 0)
        # 客户端路径（native=True）应当直接把 4256 对比窗重新发一遍。
        reply = jing_reroll_start(self.game, sid, native=True)
        self.assertTrue(any(message_id(4256) in bytes(packet) for packet in reply)
                        or message_id(4256) in reply[0])
        # 不重复扣费，候选技能也不变，玩家仍能接着选。
        self.assertEqual(snapshot(), (gold, pending))
        self.assertEqual(self.count(ITEM_HUNSHI), 0)

    def test_jing_reroll_drops_stale_pending_of_another_pet(self):
        # 上一只守护的对比窗被玩家放弃了，换一只守护点重悟不能被它挡住，
        # 否则玩家永远卡在「上一次还没有选择保留或使用新技能」。
        from native946_court_npcs import ITEM_HUNSHI, jing_reroll_start
        from native946_innate_training import schema as training_schema

        first = self.pet(SUPER, level=185)
        second = self.pet(SUPER, level=185)
        self.give(ITEM_HUNSHI, 2)
        with self.game.progression.transaction() as db:
            training_schema(db)
            for sid in (first, second):
                db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)',
                           (sid, 301, 4146, 13))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (100000000, self.cid))
            from native946_guardian_jing import write as jing_write

            jing_write(db, first, 1, 1)
            jing_write(db, second, 1, 1)

        with patch.object(court_npcs, '_world_broadcast'), \
                patch.object(court_npcs, 'screen_notice', return_value=b''):
            jing_reroll_start(self.game, first)
            jing_reroll_start(self.game, second)
        with self.game.progression.transaction(write=False) as db:
            pending = court_npcs._reroll_pending(db, self.cid)
        self.assertEqual(int(pending['summon_id']), second)
        self.assertEqual(self.count(ITEM_HUNSHI), 0)

    def test_jing_open_notice_colors_follow_screenshot(self):
        sid = self.pet(SUPER, level=185, name='测试昵称')
        self.give(ITEM_MIDIAN, 1)
        with self.game.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (5000100, self.cid))
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        noticed = []

        def fake_notice(text):
            noticed.append(text)
            return b''

        with patch.object(court_npcs, '_world_broadcast') as broadcast, \
                patch.object(court_npcs, 'screen_notice', side_effect=fake_notice):
            court_npcs.jing_open(self.game, sid)
        self.assertEqual(len(noticed), 1)
        screen = noticed[0]
        self.assertTrue(screen.startswith('#Y您的守护#G测试昵称#n#Y开启境技能成功，获得了#G'))
        self.assertTrue(screen.endswith('#n'))
        self.assertNotIn('#c00FFFF', screen)
        text = broadcast.call_args.args[1]
        self.assertTrue(text.startswith(
            '#c00FFFF' + str(self.game.character['name']) + '#n#Y在李淳风处开启境技能时'))
        # 系统频道只说守护本名，改名「测试昵称」不能进全服播报；名字仍是绿色。
        self.assertIn('#G' + court_npcs.species_name(SUPER) + '#n#Y开启了#G', text)
        self.assertNotIn('测试昵称', text)
        self.assertTrue(text.endswith('#n#Y，真是可喜可贺！#n'))

    def test_jing_reroll_notice_colors_follow_screenshot(self):
        sid = self.pet(SUPER, level=185, name='测试昵称')
        self.give(court_npcs.ITEM_HUNSHI, 1)
        with self.game.progression.transaction() as db:
            from native946_innate_training import schema as training_schema

            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)',
                       (sid, 301, 4146, court_npcs.JING_POSITION))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (2500100, self.cid))
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        noticed = []

        def fake_notice(text):
            noticed.append(text)
            return b''

        with patch.object(court_npcs, '_world_broadcast') as broadcast, \
                patch.object(court_npcs, 'screen_notice', side_effect=fake_notice):
            court_npcs.jing_reroll_start(self.game, sid)
            self.assertEqual(noticed, [])
            court_npcs.jing_reroll_choose(self.game, sid, 1)
        self.assertEqual(len(noticed), 1)
        screen = noticed[0]
        self.assertTrue(screen.startswith('#Y您的守护#G测试昵称#n#Y境技能重悟成功，获得了#G'))
        self.assertTrue(screen.endswith('#n'))
        self.assertNotIn('#c00FFFF', screen)
        text = broadcast.call_args.args[1]
        self.assertTrue(text.startswith(
            '#c00FFFF' + str(self.game.character['name']) + '#n#Y在李淳风处进行境技能重悟时'))
        self.assertIn('#G' + court_npcs.species_name(SUPER) + '#n#Y重悟了#G', text)
        self.assertNotIn('测试昵称', text)
        self.assertTrue(text.endswith('#n#Y，真是可喜可贺！#n'))

    def test_huahun_releases_super_guardian_and_grants_soul_stones(self):
        from native946_court_npcs import ITEM_HUNSHI

        sid = self.pet(SUPER)
        huahun(self.game, sid)
        self.assertEqual([pet['id'] for pet in self.game.summons.snapshot()], [])
        self.assertEqual(self.count(ITEM_HUNSHI), 5)

    def test_huahun_rejects_non_super_guardian(self):
        from native946_court_npcs import ITEM_HUNSHI

        sid = self.pet(RARE)
        with self.assertRaises(ValueError):
            huahun(self.game, sid)
        self.assertEqual(self.count(ITEM_HUNSHI), 0)

    # -- 守护合成

    def test_merge_keeps_level_and_returns_same_grade(self):
        with self.game.progression.transaction() as db:
            db.execute('UPDATE characters SET level=100 WHERE id=?', (self.cid,))
        self.game.progression._cached_snapshot = None
        main = self.pet(SUPER, level=40)
        first = self.pet(SUPER)
        second = self.pet(SUPER)
        self.game.court_session = dict(main=main, a=first, b=second)
        merge_confirm(self.game)
        pets = self.game.summons.snapshot()
        self.assertEqual(len(pets), 1)
        self.assertEqual(pets[0]['level'], 40)
        self.assertEqual(guardian_grade(pets[0]['type']), '超级')

    def test_merge_flow_through_dialog_actions(self):
        with self.game.progression.transaction() as db:
            db.execute('UPDATE characters SET level=100 WHERE id=?', (self.cid,))
        self.game.progression._cached_snapshot = None
        main = self.pet(SUPER, level=40)
        first = self.pet(SUPER)
        second = self.pet(SUPER)
        execute(self.game, 1201, dict(kind='court_npc', op='merge'))
        execute(self.game, 1201, dict(kind='court_npc', op='merge_main', target=main))
        execute(self.game, 1201, dict(kind='court_npc', op='merge_grade', grade='超级'))
        execute(self.game, 1201, dict(kind='court_npc', op='merge_first', target=first))
        execute(self.game, 1201, dict(kind='court_npc', op='merge_second', target=second))
        execute(self.game, 1201, dict(kind='court_npc', op='merge_confirm'))
        pets = self.game.summons.snapshot()
        self.assertEqual(len(pets), 1)
        self.assertEqual(pets[0]['level'], 40)
        self.assertEqual(guardian_grade(pets[0]['type']), '超级')

    def test_merge_rejects_mixed_grades(self):
        main = self.pet(SUPER)
        first = self.pet(SUPER)
        second = self.pet(RARE)
        self.game.court_session = dict(main=main, a=first, b=second)
        with self.assertRaises(ValueError):
            merge_confirm(self.game)

    # -- 炼技

    def test_liangji_moves_skill_and_consumes_secondary(self):
        from native946_skillbooks import raw_list

        main = self.pet(RARE)
        second = self.pet(SUPER)
        with self.game.progression.transaction() as db:
            db.execute('INSERT INTO native_guardian_books(summon_id,skill,position,level,rebirth,'
                       'experience,expnext,tier,ascension,sanctification) '
                       'VALUES(?,301,7,10,0,0,40,0,0,0)', (main,))
            db.execute('INSERT INTO native_guardian_books(summon_id,skill,position,level,rebirth,'
                       'experience,expnext,tier,ascension,sanctification) '
                       'VALUES(?,365,8,5,0,0,40,1,0,0)', (second,))
        self.game.court_session = dict(main=main, second=second)
        liangji_confirm(self.game)
        with self.game.progression.transaction(write=False) as db:
            rows = raw_list(db, main)
            self.assertEqual([row['skill'] for row in rows], [301, 365])
        self.assertEqual([pet['id'] for pet in self.game.summons.snapshot()], [main])

    # -- 天劫

    def test_tianjie_rejects_low_level_character(self):
        with self.assertRaises(ValueError):
            execute(self.game, 1201, dict(kind='court_npc', op='tianjie_fight'))

    def test_tianjie_accept_requires_advancement(self):
        with self.assertRaises(ValueError):
            execute(self.game, 1201, dict(kind='court_npc', op='tianjie_accept'))

    def test_tianjie_state_defaults_to_first_stage(self):
        with self.game.progression.transaction(write=False) as db:
            value = state(db, self.cid, TIANJIE_SYSTEM, dict(stage=0, done=0))
        self.assertEqual(value['stage'], 0)


if __name__ == '__main__':
    unittest.main()
