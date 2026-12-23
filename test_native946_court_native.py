"""皇城三 NPC 的 946 原生面板：面板号、字段数与动作回包测试。

面板号是从客户端 `summon_op` 模块的处理函数里核对出来的：
`4252` 首字段 1 弹化魂、2 弹开启境技能；`4349/4350/4544` 是珍稀守护的三块面板；
`4433/4514` 是空包面板。动作包则是 `3312/3831/4353/4354/4546/4255/4257`。
"""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import native946_lua_values as lua_values

from local_accounts import LocalAccounts
from native946_battle_actions import BattleActions
from native946_characters import Characters
from native946_codec import number, packet
from native946_court_native import (ACTIONS, CHANGE_PANEL, CHANGE_RESULT, CLOSE_DIALOG,
                                    EGG_CHOOSE, EGG_CONFIRM, EGG_PANEL, HUAHUN,
                                    HUAHUN_PANEL, JING_BOOK_PANEL, JING_CAST,
                                    JING_ACTIVE, JING_CONFIRM, MERGE_PANEL, MERGE_RESULT,
                                    QITIAN_PANEL, SELECT_CHANGE, SELECT_RESET, SELECT_UPGRADE,
                                    RESET_PANEL, RESET_RESULT, SHANHU_PANEL, SHANHU_REMOVE,
                                    SHENGZHU_PANEL, SHZL_PANEL, TRANS_PANEL, TRANS_RESULT,
                                    UPGRADE_PANEL,
                                    UPGRADE_RESULT, egg_panel, huahun_panel, jing_book_panel,
                                    jing_panel, merge_panel, open_panel, receive, shanhu_panel)
from native946_game_login import NativeGameLogin, message_id
from native946_login import MessageReader
from native946_tickets import NativeTickets

SUPER = 3292
RARE = 3401
ADVANCED = 2302


def rendered(reply):
    packets = BattleActions.render_packets(reply)
    if isinstance(packets, bytes):
        return packets
    return b''.join(packets)


class CourtNativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        database = Path(self.temp.name) / 'accounts.sqlite3'
        accounts = LocalAccounts(database)
        accounts.register({'username': '123123123', 'password': '123456789'})
        self.characters = Characters(database)
        self.login = NativeGameLogin(0, NativeTickets(), number, None, self.characters)
        self.login.username = '123123123'
        created = self.characters.create('123123123', '太史局', 702)
        self.login.created_character = created
        self.login.receive(packet(915, ['number'], [created['id']]))
        self.game = self.login.gameplay
        self.cid = self.game.progression.cid

    # -- 夹具

    def give(self, item_type, amount):
        from native946_temp_inventory import award

        with self.game.progression.transaction() as db:
            award(db, self.game.progression, 'native-test:' + str(item_type) + ':' + str(amount),
                  {item_type: amount})

    def pet(self, kind, *, level=1):
        self._pets = getattr(self, '_pets', 0) + 1
        sid = self.game.summons.acquire(kind, 'native-pet:%s:%s' % (kind, self._pets))
        if level != 1:
            with self.game.progression.transaction() as db:
                db.execute('UPDATE summons SET level=? WHERE id=?', (level, sid))
        return sid

    def cash(self, amount):
        with self.game.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (amount, self.cid))

    def ask(self, mid, *values):
        body = b''.join(number(value) for value in values)
        return rendered(receive(self.game, mid, MessageReader(body)))

    def confirm(self, answer=1):
        """点掉 4353 弹出的二次确认框：客户端回 1031（answer 1 字节 + session）。"""
        token = self.game.rare_upgrade_session['token']
        return rendered(self.game.receive(1031, MessageReader(bytes([answer]) + number(token))))

    def owned(self):
        return sorted(p['id'] for p in self.game.summons.snapshot())

    # -- 面板号

    def test_panel_ids_match_client_handlers(self):
        # 面板必须是 c_ 号；发 s_ 号客户端只认名字但也解不出格式。
        self.assertEqual((MERGE_PANEL, MERGE_RESULT), (3311, 3312))
        self.assertEqual(HUAHUN_PANEL, 4252)
        self.assertEqual((UPGRADE_PANEL, UPGRADE_RESULT), (4349, 4353))
        self.assertEqual((RESET_PANEL, RESET_RESULT), (4350, 4354))
        self.assertEqual((CHANGE_PANEL, CHANGE_RESULT), (4544, 4546))
        self.assertEqual(TRANS_PANEL, 3829)
        self.assertEqual(JING_BOOK_PANEL, 4514)
        self.assertEqual(SHANHU_PANEL, 4433)
        self.assertEqual(EGG_PANEL, 2800)
        self.assertEqual((QITIAN_PANEL, SHZL_PANEL), (3306, 5398))
        self.assertEqual(SHENGZHU_PANEL, 1679)
        self.assertEqual((HUAHUN, SHANHU_REMOVE, JING_CONFIRM), (4255, 4434, 4257))

    def test_actions_cover_every_confirm_button(self):
        for mid in (MERGE_RESULT, TRANS_RESULT, UPGRADE_RESULT, RESET_RESULT, CHANGE_RESULT,
                    HUAHUN, SHANHU_REMOVE, JING_CONFIRM):
            self.assertIn(mid, ACTIONS)

    def test_every_panel_closes_npc_dialog_first(self):
        for opener in (merge_panel, huahun_panel, jing_panel, jing_book_panel, shanhu_panel,
                       egg_panel):
            self.assertTrue(rendered(opener()).startswith(CLOSE_DIALOG))

    # -- 具体字段

    def test_merge_panel_carries_summon_id(self):
        self.assertEqual(rendered(merge_panel()),
                         CLOSE_DIALOG + message_id(MERGE_PANEL) + number(0))

    def test_huahun_jing_and_reroll_share_panel_with_mode(self):
        # 4252 首字段按处理函数常量顺序：1 化魂、2 开启境技能、0 重悟。
        # 第二段是 summonid:number（.pto：tag, summonid），不是 info 字符串。
        self.assertEqual(rendered(huahun_panel()),
                         CLOSE_DIALOG + message_id(4252) + number(1) + number(0))
        self.assertEqual(rendered(jing_panel()),
                         CLOSE_DIALOG + message_id(4252) + number(2) + number(0))
        self.assertEqual(rendered(open_panel('jing_confirm')),
                         CLOSE_DIALOG + message_id(4252) + number(0) + number(0))
        # 菜单里带着已选守护开面板时，选中弟子段要如实带上。
        self.assertEqual(rendered(jing_panel(100014)),
                         CLOSE_DIALOG + message_id(4252) + number(2) + number(100014))

    def test_client_can_ask_for_panel_again(self):
        # 客户端自己发 4252 拉面板时（tag, summonid）要按窗口号回对应面板，
        # 不能落到「这个原生面板请求暂未接通」。它用 -123 表示还没选守护。
        self.assertEqual(self.ask(HUAHUN_PANEL, 1, -123),
                         CLOSE_DIALOG + message_id(4252) + number(1) + number(0))
        self.assertEqual(self.ask(HUAHUN_PANEL, 2, -123),
                         CLOSE_DIALOG + message_id(4252) + number(2) + number(0))
        self.assertEqual(self.ask(HUAHUN_PANEL, 0, 100014),
                         CLOSE_DIALOG + message_id(4252) + number(0) + number(100014))

    def test_empty_panels_have_no_fields(self):
        # 图鉴与移除珊瑚的处理函数没有参数，多发一个字节就 leftover 失败。
        self.assertEqual(rendered(jing_book_panel()), CLOSE_DIALOG + message_id(JING_BOOK_PANEL))
        self.assertEqual(rendered(shanhu_panel()), CLOSE_DIALOG + message_id(SHANHU_PANEL))

    def test_egg_and_yuanshen_send_full_type_lists(self):
        # 2800 = summon_egg：首段 super_summon_types 是要展示的守护类型号数组，
        # 尾段 kind 决定标题与现金：3 神兽蛋兑换（2000000）、2 高级守护元神兑换（300000）。
        from native946_court_lists import EGG_TYPES, HIGH_TYPES

        for opener, kind, types in ((egg_panel, 3, EGG_TYPES),
                                    (lambda: open_panel('shzl'), 2, HIGH_TYPES)):
            reply = rendered(opener())
            self.assertTrue(reply.startswith(CLOSE_DIALOG))
            self.assertIn(message_id(EGG_PANEL), reply)
            want = (b'\x01' * 0 + bytes([len(types)])
                    + b''.join(number(value) for value in types) + number(kind))
            self.assertIn(want, reply)
            self.assertNotIn(message_id(SHZL_PANEL), reply)

    def test_shengzhu_panel_uses_exchange_record_array(self):
        # 1679 = sellerid + items:array<advitemexc_item>，每条记录 5 段 number。
        from native946_court_native import SHENGZHU_PANEL

        reply = rendered(open_panel('shengzhu'))
        self.assertTrue(reply.startswith(CLOSE_DIALOG))
        self.assertIn(message_id(SHENGZHU_PANEL), reply)
        self.assertIn(b'\x01' + number(0) * 5, reply)

    def test_single_shot_panels_have_exact_fields(self):
        # 进阶/炼技是 (main_id, sup_id, main_info, sup_info)；重置是 (main_id, main_info)。
        for key, mid, fields in (('upgrade', UPGRADE_PANEL, 4), ('change', CHANGE_PANEL, 4),
                                 ('reset', RESET_PANEL, 2)):
            reply = rendered(open_panel(key))
            self.assertEqual(reply.count(message_id(mid)), 1)
            self.assertTrue(reply.startswith(CLOSE_DIALOG))
        # 还没选守护时两段编号必须是 -1：客户端只把 -1 当空位，
        # 收 0 会走「已选中」分支，随后清空 _summon_info2 抛 next(nil)。
        reply = rendered(open_panel('upgrade'))
        marker = message_id(UPGRADE_PANEL)
        reader = MessageReader(reply[reply.index(marker) + len(marker):])
        self.assertEqual((reader.integer(), reader.integer()), (-1, -1))

    def test_open_panels_send_unserializeable_archive(self):
        # 客户端 `@45gl0988:454` 对 info1/info2 调的是 `unserialize`，只认 Lua
        # 表字面量；发 JSON 时它读到 `"Type":` 的冒号就返回 nil，`show_info`
        # 随即 `next(nil)` 抛 `bad argument #1 to 'next'`，属性和技能整块不画。
        # 没选守护时必须给**空表**：show_info 只有 next(info1) 为真才画五行，
        # 给全 0 的完整档案会留下「守护成长 0 / 气血初值 0 …」五条空进度条。
        from native946_court_native import _empty_json

        empty = _empty_json()
        self.assertEqual(empty, '{}')
        self.assertEqual(lua_values.table(empty, floats=True), {})
        for key in ('upgrade', 'change', 'reset', 'trans'):
            reply = rendered(open_panel(key))
            self.assertIn(empty.encode('gb18030'), reply)

    def test_panel_request_survives_gameplay_read_transaction(self):
        # 面板请求在 gameplay 里被包在一层 **只读** 事务中下发。`_info_json` 里若再
        # 申请写事务，`native946_storage.transaction` 会抛
        # `Invalid cross-database or read-to-write nested transaction`，4349 整包
        # 发不出去，客户端只会弹「操作未能执行，请重新选择。」——走完整 gameplay
        # 通道（而不是直接调 receive）才能覆盖到这条路径。
        main = self.pet(RARE, level=185)
        reply = self.game.receive(SELECT_UPGRADE,
                                  MessageReader(number(main) + number(-1)))
        packets = reply if isinstance(reply, tuple) else (reply,)
        ids = [int.from_bytes(part[1:3], 'little') if part[0] == 0 else part[0]
               for part in packets if part]
        self.assertIn(UPGRADE_PANEL, ids)

    def test_upgrade_panel_only_adds_typed_initial_value(self):
        # 官方「进阶合成说明」第 4 条：按副宠的类型加初值，副守护档案里只有类型
        # 对应的那几行带 Add 键（单一方向一项、复合方向两项），其余整对键都不发。
        # 客户端拼的是 'Add'..键..'Max/Min'（前缀），后缀 <键>Add 它不读；
        # Add*Min 是显示在数值后的「+N」，Add*Max 是进阶后的落点（主守护当前值+N），
        # 客户端拿它画增量段。
        from native946_court_native import _info_json
        from native946_rare_guardians import initial_values, kind_columns

        names = {'BaseHp': 'hp', 'BaseMp': 'mp', 'BaseAtt': 'attack', 'BaseDod': 'speed'}
        main = self.pet(RARE, level=10)
        sup = self.pet(SUPER, level=10)
        columns = kind_columns(self.game.summons.get(sup))
        expected = [{'initial_hp_adj': 'BaseHp', 'initial_mp_adj': 'BaseMp',
                     'initial_attack_adj': 'BaseAtt',
                     'initial_speed_adj': 'BaseDod'}[column] for column in columns]
        info = lua_values.table(_info_json(self.game, sup, talent=True, main=main), floats=True)
        carried = sorted(key[3:-3] for key in info
                         if key.startswith('Add') and key.endswith('Max') and 'Grow' not in key)
        self.assertEqual(carried, sorted(expected))
        # 成长每档固定 +0.05，跟副守护类型无关，所以总带一个 AddGrow。
        self.assertEqual(info['AddGrowMin'], 0.05)
        base_values, _maximums = initial_values(self.game.summons.get(main))
        for key in expected:
            step = info['Add' + key + 'Min']
            self.assertGreater(step, 0)
            self.assertEqual(info['Add' + key + 'Max'], base_values[names[key]] + step)
        # 主守护那份不带任何增量键：没有增量还发 Add=0 会让客户端按
        # `0 * Max - 392` 画出一条贯穿全长的负宽度。
        info = lua_values.table(_info_json(self.game, main), floats=True)
        self.assertFalse([key for key in info if key.startswith('Add')])


    def test_skill_select_lists_every_innate_skill(self):
        # 官方公告第 5 条：吸附的是副守护的「自带技能」（天生 + 各转生阶段的
        # 五个），不是一个 sk2120。神珍铁的公告列表「霸者无双、剑胆琴心、贯天
        # 撼海、玉山佛甲、定海神珍」正是 sk0/sk50/sk100/sk1100/sk2120 五个字段。
        from native946_court_native import _info_json
        from native946_rare_guardians import talent_pool

        main = self.pet(RARE)
        sup = self.pet(SUPER)
        info = lua_values.table(_info_json(self.game, sup, talent=True, main=main), floats=True)
        stunts = info['StuntList']
        self.assertEqual([stunts[index] for index in sorted(stunts)], talent_pool(SUPER))

    def test_probe_panels_send_several_candidates(self):
        # 祈福祭天（3306 武侯图回收）状态位从 0 还是 1 起算不确定，一次发两种；
        # 圣珠还原一次把三套兑换清单都发一遍，能落下的那个才开窗。
        reply = rendered(open_panel('qitian'))
        self.assertTrue(reply.startswith(CLOSE_DIALOG))
        self.assertGreater(reply.count(message_id(QITIAN_PANEL)), 1)

        reply = rendered(open_panel('shengzhu'))
        self.assertTrue(reply.startswith(CLOSE_DIALOG))
        for mid in (SHENGZHU_PANEL, 1689, 1694):
            self.assertIn(message_id(mid), reply)

    def test_alias_table_covers_menu_keys(self):
        from native946_court_native import ALIASES

        for key in ('merge', 'huahun', 'jing', 'jing_confirm', 'upgrade', 'reset', 'change',
                    'trans', 'book', 'shanhu', 'qitian', 'egg', 'shzl', 'shengzhu'):
            self.assertIn(key, ALIASES)
            self.assertTrue(rendered(open_panel(key)).startswith(CLOSE_DIALOG))

    def test_open_panel_rejects_unknown_key(self):
        with self.assertRaises(ValueError):
            open_panel('nope')

    # -- 三合一

    def test_merge_action_merges_three_guardians(self):
        main = self.pet(SUPER)
        first = self.pet(SUPER)
        second = self.pet(SUPER)
        self.ask(MERGE_RESULT, main, first, second)
        ids = self.owned()
        self.assertEqual(len(ids), 1)
        self.assertNotIn(first, ids)
        self.assertNotIn(second, ids)
        self.assertNotEqual(ids[0], main)
        self.assertIsNone(self.game.court_session)

    def test_merge_action_fills_helpers_when_only_main_is_sent(self):
        # 客户端三合一面板只把主位 id 发上来，两只辅位由服务端按同品阶补齐。
        main = self.pet(SUPER)
        self.pet(SUPER)
        self.pet(SUPER)
        self.ask(MERGE_RESULT, main)
        ids = self.owned()
        self.assertEqual(len(ids), 1)
        self.assertNotEqual(ids[0], main)

    def test_merge_action_needs_helpers(self):
        with self.assertRaises(ValueError):
            self.ask(MERGE_RESULT, self.pet(SUPER))

    # -- 炼技

    def test_trans_action_moves_skill(self):
        main = self.pet(RARE)
        second = self.pet(SUPER)
        with self.game.progression.transaction() as db:
            for sid, skill, position, tier in ((main, 301, 7, 0), (second, 365, 8, 1)):
                db.execute('INSERT INTO native_guardian_books(summon_id,skill,position,level,rebirth,'
                           'experience,expnext,tier,ascension,sanctification) '
                           'VALUES(?,?,?,10,0,0,40,?,0,0)', (sid, skill, position, tier))
        self.ask(TRANS_RESULT, main, second)
        self.assertEqual(self.owned(), [main])
        from native946_skillbooks import raw_list

        with self.game.progression.transaction(write=False) as db:
            self.assertEqual([row['skill'] for row in raw_list(db, main)], [301, 365])

    def test_change_action_routes_to_rare_refine(self):
        # 4546 = 珍稀守护炼技：主守护要先完成进阶，副守护炼技后消失。
        from native946_rare_guardians import state
        from native946_court_native import UPGRADE_RESULT

        main = self.pet(3366)
        first = self.pet(SUPER)
        self.ask(UPGRADE_RESULT, main, first)
        self.confirm()
        second = self.pet(SUPER)
        self.ask(CHANGE_RESULT, main, second)
        self.assertNotIn(second, self.owned())
        with self.game.progression.transaction(write=False) as db:
            value = state(db, main)
        self.assertTrue(value['absorbed'])

    # -- 境技能

    def test_jing_active_installs_skill_in_jing_slot(self):
        # 4253 s_summon_active_jing_stunt 才是开启境技能面板的「开启」按钮；
        # 结算按面板同源开销：1 本武侯秘典 + 5000000，直接落到「境」格。
        from native946_court_npcs import ITEM_MIDIAN
        from native946_innate_training import jing_books

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_MIDIAN, 1)
        self.cash(5000000 + 1000)
        with self.game.progression.transaction() as db:
            # 客户端「境」格要守护化境后才开放，开启前先给 1 境 1 天。
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        self.ask(JING_ACTIVE, sid)
        with self.game.progression.transaction(write=False) as db:
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
            books = jing_books(db, sid)
        self.assertEqual(gold, 1000)
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]['position'], 13)

    def test_change_panel_select_refreshes_craft_panel(self):
        # 炼技面板（4544）里点守护，客户端发的是 4545 而不是 4544；
        # 以前没人接这个包（日志里一串 unhandled mid=4545），点守护完全没反应。
        from native946_court_native import REQUESTS

        self.assertIn(SELECT_CHANGE, REQUESTS)
        main = self.pet(3366)
        sub = self.pet(SUPER)
        out = self.ask(SELECT_CHANGE, main, sub)
        self.assertIn(message_id(CHANGE_PANEL), out)
        marker = message_id(CHANGE_PANEL)
        reader = MessageReader(out.split(marker, 1)[1])
        self.assertEqual(reader.integer(), main)
        self.assertEqual(reader.integer(), sub)

    def test_upgrade_asks_for_confirmation_before_settling(self):
        # 原端点「进阶合成」弹「本次进阶…进阶成功后副守护永久消失？确认/取消」。
        # 客户端只发 4353，所以这一包必须由服务端用 1020 发；取消与超时都不能落库。
        from native946_rare_guardians import state

        main = self.pet(3366)
        sub = self.pet(SUPER)
        with self.game.progression.transaction(write=False) as db:
            before = db.execute('SELECT growth_base FROM summons WHERE id=?',
                                (main,)).fetchone()[0]

        prompt = self.ask(UPGRADE_RESULT, main, sub)
        self.assertIn(message_id(1020), prompt)
        # 1020 五段：标题 / 正文 / 选项1 / 选项2 / 会话号；正文要带「永久消失」。
        self.assertIn('永久消失'.encode('gb18030'), prompt)
        self.assertEqual(self.owned(), sorted([main, sub]))

        # 点「取消」（answer=2）：什么都不变，副守护还在。
        self.confirm(2)
        self.assertEqual(self.owned(), sorted([main, sub]))
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT growth_base FROM summons WHERE id=?',
                                        (main,)).fetchone()[0], before)
            self.assertEqual(state(db, main)['advances'], 0)

        # 点过取消（或用过一次）会话就作废，同一个会话号不能再结算。
        self.assertIsNone(self.game.rare_upgrade_session)
        self.ask(UPGRADE_RESULT, main, sub)
        token = self.game.rare_upgrade_session['token']
        self.game.rare_upgrade_session['expires'] = 0.0
        # gameplay 会把拒绝原因转成一条提示，这里核对「没有结算」即可。
        self.game.receive(1031, MessageReader(bytes([1]) + number(token)))
        self.assertEqual(self.owned(), sorted([main, sub]))
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(state(db, main)['advances'], 0)

        # 重新发起并点「确认」：这次才真正结算。
        self.game.rare_upgrade_session = None
        self.ask(UPGRADE_RESULT, main, sub)
        self.confirm(1)
        self.assertEqual(self.owned(), [main])
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(state(db, main)['advances'], 1)

    def test_rare_upgrade_action_is_not_mistaken_for_jing(self):
        # 4353 是珍稀守护进阶，不能再落到开境技能上：武侯秘典不动，成长 +0.05。
        from native946_court_npcs import ITEM_MIDIAN, item_count
        from native946_rare_guardians import GROWTH_BASE, GROWTH_STEP

        main = self.pet(3366)
        sub = self.pet(SUPER)
        self.give(ITEM_MIDIAN, 2)
        self.cash(30000)
        with self.game.progression.transaction() as db:
            # 老档基准先对齐到官方口径（0 级成长 1.2），进阶在此之上 +0.05。
            db.execute('UPDATE summons SET growth_base=? WHERE id=?', (GROWTH_BASE, main))
        with self.game.progression.transaction(write=False) as db:
            before = db.execute('SELECT growth_base FROM summons WHERE id=?', (main,)).fetchone()[0]
        reply = self.ask(UPGRADE_RESULT, main, sub)
        # 客户端点「进阶合成」只发 4353、自己不弹框：服务端必须先回 1020 二次确认，
        # 这时候一分钱一件东西都不该动。
        self.assertIn(message_id(1020), reply)
        self.assertTrue(self.game.rare_upgrade_session)
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT growth_base FROM summons WHERE id=?',
                                        (main,)).fetchone()[0], before)
        self.confirm()
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_MIDIAN), 2)
            after = db.execute('SELECT growth_base FROM summons WHERE id=?', (main,)).fetchone()[0]
        self.assertEqual(after, before + GROWTH_STEP)

    def test_reset_action_does_not_touch_jing_skill(self):
        # 4354 是珍稀守护重置，不能落到境技能重悟上白扣魂石。
        from native946_court_npcs import ITEM_HUNSHI, item_count
        from native946_innate_training import jing_books, schema as training_schema

        sid = self.pet(3366)
        self.give(ITEM_HUNSHI, 1)
        with self.game.progression.transaction() as db:
            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)', (sid, 301, 4146, 13))
        reply = self.ask(RESET_RESULT, sid)
        self.assertTrue(reply)
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 1)
            self.assertEqual([row['skill'] for row in jing_books(db, sid)], [4146])

    def test_jing_ask_packets_never_settle(self):
        # 面板「选择守护」「是否保留原技能」会发 4256/4257，这两个号都不该扣费。
        from native946_court_native import JING_CONFIRM_PANEL
        from native946_court_npcs import ITEM_HUNSHI, item_count
        from native946_innate_training import schema as training_schema

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_HUNSHI, 1)
        self.cash(2500100)
        with self.game.progression.transaction() as db:
            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)', (sid, 301, 4146, 13))
        self.assertEqual(self.ask(JING_CONFIRM_PANEL, sid), b'')
        self.assertEqual(self.ask(JING_CONFIRM, sid), b'')
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 1)
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
        self.assertEqual(gold, 2500100)

    def test_jing_pool_matches_client_preview_table(self):
        # 领悟/重悟只能从客户端 BaseDataConfig.JingStuntConfig（境技能图鉴同源）里取。
        from native946_court_lists import JING_SKILLS
        from native946_court_npcs import _jing_pool, jing_skill_name

        self.assertEqual(_jing_pool(), [4634, 4635] + list(range(4714, 4738)) + [4745, 4746, 4747, 4748])
        self.assertEqual(sorted(JING_SKILLS), [4634, 4635] + list(range(4714, 4738)) + [4745, 4746, 4747, 4748])
        self.assertEqual(jing_skill_name(4736), '境·玄武神躯')
        self.assertEqual(jing_skill_name(4722), '境·法力强化')

    def test_jing_reroll_only_on_confirm_op(self):
        # 4254 第二段 op：0 是面板里选中守护（预览），1 才是点「重悟」。
        from native946_court_npcs import ITEM_HUNSHI, item_count
        from native946_innate_training import jing_books, schema as training_schema

        sid = self.pet(SUPER, level=185)
        self.give(ITEM_HUNSHI, 2)
        self.cash(2500000 * 2)
        with self.game.progression.transaction() as db:
            training_schema(db)
            db.execute('INSERT INTO native_guardian_jing_books VALUES(?,?,?,?)', (sid, 301, 4714, 13))
            from native946_guardian_jing import write as jing_write

            jing_write(db, sid, 1, 1)
        self.assertEqual(self.ask(JING_CAST, sid, 0), b'')
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 2)
            self.assertEqual([row['skill'] for row in jing_books(db, sid)], [4714])
        result = self.ask(JING_CAST, sid, 1)
        # 4256 把原技能与新技能交给客户端弹对比窗，此时技能还没换。
        self.assertTrue(result.startswith(message_id(4256)))
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 1)
            self.assertEqual([row['skill'] for row in jing_books(db, sid)], [4714])
        # 4257 op=1 才真正使用新技能；op=0 保留原技能。
        self.assertTrue(self.ask(JING_CONFIRM, sid, 1))
        with self.game.progression.transaction(write=False) as db:
            books = jing_books(db, sid)
        self.assertEqual(len(books), 1)
        self.assertNotEqual(books[0]['skill'], 4714)

    def test_egg_choose_replies_with_choose_ack(self):
        # 2797 放入后必须回 2796（三位 number），客户端 handler 才调 set_summon 画格子；
        # 只 return () 的表现就是点「放入神兽」「放入高守」没反应。
        from native946_court_native import EGG_REPLY
        from native946_court_npcs import ITEM_HUNSHI, item_count

        sid = self.pet(SUPER)
        reply = self.ask(EGG_CHOOSE, sid, 1, 3)
        self.assertEqual(reply, rendered(packet(EGG_REPLY, ['number'] * 3, [sid, 1, 3])))
        advanced = self.pet(ADVANCED)
        reply = self.ask(EGG_CHOOSE, advanced, 2, 2)
        self.assertEqual(reply, rendered(packet(EGG_REPLY, ['number'] * 3, [advanced, 2, 2])))
        self.assertEqual(self.owned(), sorted([sid, advanced]))
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 0)

    def test_egg_choose_rejects_wrong_grade_or_slot(self):
        # 品阶不对/格位超界要在放入这一步就报错，不能等到兑换才失败。
        sid = self.pet(SUPER)
        with self.assertRaisesRegex(ValueError, '不能放进'):
            self.ask(EGG_CHOOSE, sid, 1, 2)
        with self.assertRaisesRegex(ValueError, '格位无效'):
            self.ask(EGG_CHOOSE, sid, 4, 3)

    def test_egg_payload_accepts_client_packings(self):
        # 客户端把祭品表打包成不同形状（varint 数组 / 序列化字符串 / 4 字节小端）
        # 都要能解出 (ids, kind)，否则兑换一直提示「请先在面板里放满祭品守护」。
        from native946_court_native import _egg_payload
        from native946_login import MessageReader

        ids = (100030, 100029, 100028)
        varint_body = bytes([3]) + b''.join(number(v) for v in ids) + number(3)
        self.assertEqual(_egg_payload(MessageReader(varint_body)), (list(ids), 3))
        text = ('{%d,%d,%d}' % ids).encode()
        text_body = bytes([len(text) + 1]) + text + number(3)
        self.assertEqual(_egg_payload(MessageReader(text_body)), (list(ids), 3))
        le_body = bytes([3]) + b''.join(v.to_bytes(4, 'little') for v in ids) + (3).to_bytes(4, 'little')
        self.assertEqual(_egg_payload(MessageReader(le_body)), (list(ids), 3))
        plain = b''.join(number(v) for v in (*ids, 3))
        self.assertEqual(_egg_payload(MessageReader(plain)), (list(ids), 3))

    def test_egg_confirm_swaps_three_supers_for_one_egg(self):
        # 2798 s_eggexc_confirm：3 只超级祭品 + 2000000 → 1 个超级守护蛋（玩家自行开蛋）。
        from native946_court_lists import EGG_CASH
        from native946_court_npcs import item_count

        first, second, third = (self.pet(SUPER) for _ in range(3))
        self.cash(EGG_CASH + 5000)
        body = bytes([3]) + b''.join(number(value) for value in (first, second, third)) + number(3)
        reply = rendered(receive(self.game, EGG_CONFIRM, MessageReader(body)))
        self.assertTrue(reply)
        self.assertEqual(self.owned(), [])
        with self.game.progression.transaction(write=False) as db:
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
            self.assertEqual(item_count(db, self.cid, 46525), 1)
        self.assertEqual(gold, 5000)

    def test_yuanshen_confirm_swaps_one_advanced_for_yuanshen(self):
        # kind=2：1 只高级祭品 + 300000 → 1 个高级守护元神（集齐 8 个再开）。
        from native946_court_lists import YUANSHEN_CASH
        from native946_court_npcs import item_count

        pet = self.pet(ADVANCED)
        self.cash(YUANSHEN_CASH + 1000)
        body = bytes([1]) + number(pet) + number(2)
        reply = rendered(receive(self.game, EGG_CONFIRM, MessageReader(body)))
        self.assertTrue(reply)
        self.assertEqual(self.owned(), [])
        with self.game.progression.transaction(write=False) as db:
            gold = db.execute('SELECT gold FROM characters WHERE id=?', (self.cid,)).fetchone()[0]
            self.assertEqual(item_count(db, self.cid, 46882), 1)
        self.assertEqual(gold, 1000)

    def test_yuanshen_confirm_requires_one_advanced(self):
        # kind=2 只收 1 只高级守护；祭品品阶不对要报错且不扣钱。
        from native946_court_lists import YUANSHEN_CASH

        wrong = self.pet(SUPER)
        self.cash(YUANSHEN_CASH)
        with self.assertRaises(ValueError):
            body = bytes([1]) + number(wrong) + number(2)
            receive(self.game, EGG_CONFIRM, MessageReader(body))
        self.assertEqual(self.owned(), [wrong])

    def test_select_guardian_refreshes_panel(self):
        # 4351/4352 是面板里点守护的查询包，回 4349/4350 带主副守护资料。
        main = self.pet(RARE)
        sub = self.pet(SUPER)
        reply = self.ask(SELECT_UPGRADE, main, sub)
        self.assertIn(message_id(UPGRADE_PANEL), reply)
        self.assertIn(number(main), reply)
        self.assertIn(number(sub), reply)
        reset = self.ask(SELECT_RESET, main)
        self.assertIn(message_id(RESET_PANEL), reset)
        self.assertIn(number(main), reset)

    # -- 化魂

    def test_huahun_action_releases_super(self):
        from native946_court_npcs import ITEM_HUNSHI, item_count

        sid = self.pet(SUPER)
        self.ask(HUAHUN, sid)
        self.assertEqual(self.owned(), [])
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(item_count(db, self.cid, ITEM_HUNSHI), 5)

    def test_unimplemented_button_replies_with_notice(self):
        # 珊瑚/守护蛋这些面板的确认动作还没接通，至少给一句提示而不是报错。
        reply = self.ask(SHANHU_REMOVE, 0)
        self.assertTrue(reply)

    def test_unknown_request_is_rejected(self):
        with self.assertRaises(ValueError):
            receive(self.game, 1, MessageReader(b''))


if __name__ == '__main__':
    unittest.main()
