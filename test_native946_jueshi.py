"""绝世神器：发放、穿戴校验与属性生效（隔离存档离线测试）。"""

import json
import unittest

from native946_codec import number, string_field as J_string
from native946_equipment import bonuses, validate_wear
import native946_jueshi as j
from native946_jueshi import (DATA, ITEMS, UNAVAILABLE, advance, advance_of, choose_appraisal,
                              compose, grant, profile, role_of, stats, tier)
from native946_login import MessageReader
import test_native946_refinement as fixtures


class JueshiTests(unittest.TestCase):
    setUp = fixtures.RefinementTests.setUp
    approach = fixtures.RefinementTests.approach
    request = fixtures.RefinementTests.request

    @property
    def p(self):
        return self.game.progression

    kind = '25239'  # 念虚妄（澹台却邪、杀破狼，2 级）
    tier1 = '25229'  # 春秋戟（澹台却邪、杀破狼，1 级）

    def _add(self, kind, amount):
        from native946_mall_bags import pages
        with self.p.transaction() as db:
            page = pages(db, self.p.cid)[0]
            occupied = {(row['page'], row['slot']) for row in db.execute(
                'SELECT page,slot FROM inventory WHERE character_id=?', (self.p.cid,))}
            slot = next(s for s in range(1, 25) if (page, s) not in occupied)
            return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                              (self.p.cid, kind, page, slot, amount)).lastrowid

    def _cash(self, amount):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (amount, self.p.cid))

    def _count(self, kind):
        with self.p.transaction(write=False) as db:
            return db.execute('SELECT coalesce(sum(amount),0) FROM inventory '
                              'WHERE character_id=? AND type=?', (self.p.cid, kind)).fetchone()[0]

    def _gold(self):
        with self.p.transaction(write=False) as db:
            return db.execute('SELECT gold FROM characters WHERE id=?', (self.p.cid,)).fetchone()[0]

    def _advance_materials(self, kind, target, *, extra=0):
        """按当前配方进阶到 target 发放材料与现金（2026-12-21 逐档表）。"""
        recipe = j.advance_recipe(kind, target)
        for item_type, amount in recipe['need'].items():
            self._add(str(item_type), amount + extra)
        self._cash(recipe['cash'])
        return recipe

    def _become_role(self, role_id=113, race=2):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET role_id=?,race=?,sex=1,level=160 WHERE id=?',
                       (role_id, race, self.p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1 WHERE character_id=?',
                       (self.p.cid,))
        self.game.character.update(role_id=role_id, race=race, sex=1, level=160)

    def _choose(self, npc, match):
        """按 dialog_actions 里的条件点选 NPC 菜单项（1032 的选项序号从 1 开始）。"""
        index = 1 + next(i for i, value in enumerate(self.game.dialog_actions)
                         if isinstance(value, dict) and match(value))
        return self.request(1032, bytes([index]), npc)

    def _select(self, match):
        return next(value for value in self.game.dialog_actions
                    if isinstance(value, dict) and match(value))

    def test_npc_menu_offers_local_jueshi_entries(self):
        self.approach(2001, 6859)
        self.request(1034, 6859)
        ops = {value['op'] for value in self.game.dialog_actions
               if isinstance(value, dict) and value.get('kind') == 'jueshi'}
        self.assertEqual(ops, {'compose1', 'advance'})

    def test_npc_compose_level_one_settles_like_official_recipe(self):
        self._become_role(role_id=212)
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        self.approach(2001, 6859)
        self.request(1034, 6859)
        self._choose(6859, lambda value: value.get('op') == 'compose1')
        self._choose(6859, lambda value: value.get('op') == 'compose_do'
                     and value.get('artifact') == self.tier1)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.character_id=? '
                             'AND i.type=?', (self.p.cid, int(self.tier1))).fetchone()
        # 用户 2026-12-21 定稿：合成产物进背包，不自动装备。
        self.assertEqual((row['type'], row['grade']), (int(self.tier1), 1))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)

    def test_npc_advance_plus_one_settles_and_refreshes_item(self):
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        self._advance_materials(self.tier1, 1)
        self.approach(2001, 6859)
        self.request(1034, 6859)
        self._choose(6859, lambda value: value.get('op') == 'advance')
        self._choose(6859, lambda value: value.get('op') == 'advance_do'
                     and value.get('item_id') == iid)
        with self.p.transaction(write=False) as db:
            properties = json.loads(db.execute('SELECT properties FROM native_equipment '
                                               'WHERE item_id=?', (iid,)).fetchone()[0])
        self.assertEqual(properties, stats(self.tier1, 1))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('6106'), 0)
        self.assertEqual(self._gold(), 0)

    def test_npc_compose_keeps_materials_when_recipe_missing(self):
        self._become_role(role_id=212)
        self._add('46199', 1)
        self._cash(100000)
        self.approach(2001, 6859)
        self.request(1034, 6859)
        self._choose(6859, lambda value: value.get('op') == 'compose1')
        # 材料不足时对话框层把 ValueError 转成提示文本，资源与进度必须保持原样。
        self._choose(6859, lambda value: value.get('op') == 'compose_do'
                     and value.get('artifact') == self.tier1)
        self.assertEqual(self._count('46199'), 1)
        self.assertEqual(self._gold(), 100000)
        with self.p.transaction(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM native_equipment WHERE item_id IN '
                                         '(SELECT id FROM inventory WHERE character_id=? AND type=?)',
                                         (self.p.cid, int(self.tier1))).fetchone())

    # 946 客户端 configs.wdf 物品表 46199 的原始字段（chunk 0x0084D85F）。
    # 客户端道具栏/悬浮说明里显示的名称与说明就是这份数据，服务端下发必须与之一致，
    # 否则会退回 item_records 的兜底名「物品46199」（见 analysis/jueshi-craft-20261218/查证记录.md）。
    NATIVE_46199 = dict(
        name='铸灵神石', icon=7527, max_stack=9999,
        desc='吸收了阴阳之气的神石，是铸造绝世神器的必备宝物。'
             '#r【用途】用于#G铸造和进阶绝世神器。'
             '#r#G【获得途径】参加每日常规玩法#Y“神器试炼”#G有机会获得。')

    def test_material_metadata_matches_946_native_item_table(self):
        from native946_progression import DATA as item_data
        meta = item_data['items']['46199']
        self.assertEqual(meta['name'], self.NATIVE_46199['name'])
        self.assertEqual(meta['icon'], self.NATIVE_46199['icon'])
        self.assertEqual(meta['max_stack'], self.NATIVE_46199['max_stack'])
        self.assertEqual(meta['desc'], self.NATIVE_46199['desc'])

    def test_material_item_record_uses_native_name_instead_of_fallback(self):
        self._add('46199', 20)
        with self.p.transaction(write=False) as db:
            rows = [dict(row) for row in db.execute(
                'SELECT * FROM inventory WHERE character_id=? AND type=?', (self.p.cid, '46199'))]
            record = self.p.item_records(db, rows)[0]
        # 兜底名是「物品46199」，实机悬浮标题显示成它即说明道具表缺项。
        self.assertEqual(record['name'], self.NATIVE_46199['name'])
        self.assertEqual(record['icon'], self.NATIVE_46199['icon'])
        self.assertEqual(record['type'], 46199)

    def test_material_tooltip_uses_native_description(self):
        iid = self._add('46199', 20)
        with self.p.transaction(write=False) as db:
            item = dict(db.execute('SELECT * FROM inventory WHERE id=?', (iid,)).fetchone())
        _, desc, _, _ = self.p.item_detail(iid, item=item)
        self.assertEqual(desc, self.NATIVE_46199['desc'])

    def test_merge_query_reply_carries_current_recipe(self):
        """2537 带神器类型，回 2528：结果类型 + 材料类型×2 + 需求数量×2 + 现金。"""
        from native946_jueshi import receive
        # 实机抓到的完整帧：00 e9 09（帧头 2537）+ 04 4562（25157 龙凤剑，一级）
        reply = receive(self.game, 2537, MessageReader(b'\x00\xe9\x09\x04\x45\x62'))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2528)
        # 一级配方（用户 2026-12-18 定稿）：铸灵神石 20 + 玉祖精华 1 + 现金 50000。
        # 两格都是真材料，客户端点击回调要求的两格 meet 自然都成立。
        self.assertEqual(reply[3:], number(25157) + number(46199) + number(46767)
                         + number(120) + number(10) + number(100000))

    def test_merge_query_reply_accepts_already_stripped_reader(self):
        from native946_jueshi import receive
        reader = MessageReader(b'\x00\xe9\x09' + number(25239))
        reader.take(3)                       # 入口已经吃掉帧头的情况
        reply = receive(self.game, 2537, reader)
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2528)
        # 二级合成（2026-12-21 定稿）：第一格前一级神器（25239 对应代表类型 25135）+ 四象灵魄 30 + 200000。
        self.assertEqual(reply[3:], number(25239) + number(j._material_artifact_type('25239'))
                         + number(46767) + number(1) + number(30) + number(200000))

    def test_merge_request_settles_level_one_recipe(self):
        """2536 一级合成：只带结果类型，按 20 石 + 1 精华 + 50000 现金结算。"""
        from native946_jueshi import receive
        self._become_role(role_id=702)
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        reply = receive(self.game, 2536, MessageReader(b'\x00\xe8\x09\x04\x45\x62'))
        packets = [body for body in reply if isinstance(body, bytes)]
        panel = next(body for body in packets if int.from_bytes(body[1:3], 'little') == 2528)
        self.assertEqual(panel[3:], number(25157) + number(46199) + number(46767)
                         + number(120) + number(10) + number(100000))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)
        with self.p.transaction(write=False) as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE character_id=? AND type=?',
                                            (self.p.cid, 25157)).fetchone())

    def test_merge_reply_reports_slot_and_remaining_material(self):
        """成功回执要能核对到落点与剩余材料，避免「回报成功但界面看不出扣费」。"""
        from native946_jueshi import receive
        self._become_role(role_id=702)
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        reply = receive(self.game, 2536, MessageReader(b'\x00\xe8\x09\x04\x45\x62'))
        packets = [body for body in reply if isinstance(body, bytes)]
        notice = next(body for body in packets if '合成成功'.encode('gb18030') in body)
        self.assertIn('已放入物品栏'.encode('gb18030'), notice)
        self.assertIn('未自动装备'.encode('gb18030'), notice)
        self.assertIn('铸灵神石剩余0'.encode('gb18030'), notice)
        self.assertIn('四象灵魄剩余0'.encode('gb18030'), notice)

    def test_merge_request_allows_repeat_compose_like_official(self):
        """「每个角色只可使用一种绝世神器」是客户端说明文字，不拦重复铸造。

        2026-12-19 实机点二级合成被本机多余的「已拥有」拦截挡下（系统提示
        「当前已拥有飞花葬」），官方客户端本身不会拦；连点两次应各自结算一次。
        """
        from native946_jueshi import receive
        self._become_role(role_id=702)
        self._add('46199', 240)
        self._add('46767', 20)
        self._cash(200000)
        receive(self.game, 2536, MessageReader(b'\x00\xe8\x09\x04\x45\x62'))
        receive(self.game, 2536, MessageReader(b'\x00\xe8\x09\x04\x45\x62'))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)
        with self.p.transaction(write=False) as db:
            owned = db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=? '
                               'AND page NOT IN (1,3,4)',
                               (self.p.cid, 25157)).fetchone()[0]
        self.assertEqual(owned, 2)

    def test_compose_goes_to_bag_even_when_equip_slots_full(self):
        """用户 2026-12-21 定稿：即便装备页神器槽占满，合成产物也进背包，不原地升级/自动装备。"""
        from native946_jueshi import compose
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            ids = [grant(db, self.p.cid, self.tier1, 5)] + [grant(db, self.p.cid, self.tier1, 2) for _ in range(2)]
        self._add('46767', 30)
        self._cash(200000)
        with self.p.transaction() as db:
            result = compose(db, self.p.cid, self.kind, weapon2_id=ids[0])
        self.assertNotIn(result, ids)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (result,)).fetchone()
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (ids[0],)).fetchone())
        self.assertEqual(row['type'], int(self.kind))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(row['grade'], 2)
        self.assertEqual(json.loads(row['properties']), stats(self.kind, 0))

    def test_merge_request_settles_level_two_recipe(self):
        """2536 二级合成（2026-12-21 定稿）：一级 5 星神器 + 30 四象灵魄 + 200000 现金。"""
        from native946_jueshi import receive
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            mat = grant(db, self.p.cid, self.tier1, 5)
        self._add('46767', 30)
        self._cash(200000)
        reply = receive(self.game, 2536,
                        MessageReader(b'\x00\xe8\x09' + number(25239) + number(mat)))
        packets = [body for body in reply if isinstance(body, bytes)]
        self.assertTrue(any(int.from_bytes(body[1:3], 'little') == 2528 for body in packets))
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id '
                             'WHERE i.character_id=? AND i.type=?',
                             (self.p.cid, 25239)).fetchone()
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (mat,)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM native_jueshi_skills WHERE item_id=?',
                                         (mat,)).fetchone())
        self.assertEqual((row['type'], row['grade']), (25239, 2))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(json.loads(row['properties']), stats(self.kind, 0))
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)

    def test_merge_request_without_materials_changes_nothing(self):
        from native946_jueshi import receive
        self._become_role(role_id=702)
        self._cash(50000)
        with self.assertRaises(ValueError):
            receive(self.game, 2536, MessageReader(b'\x00\xe8\x09\x04\x45\x62'))
        self.assertEqual(self._gold(), 50000)

    def test_receive_answers_weapon_list_request(self):
        from native946_jueshi import receive
        reply = receive(self.game, 2535, MessageReader(b'\x00\xe7\x09'))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2527)

    def test_weapon_list_reply_carries_owned_item_ids(self):
        """2527 = 背包物品 id 数组：客户端 show_list 用 ITEM:get(list[i]) 取 .type/.shape。"""
        with self.p.transaction(write=True) as db:
            item_id = grant(db, self.p.cid, '25139', 0)
            # 进阶列表只列背包里的神器；装备页 23 号槽的实例由客户端过滤掉。
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (item_id,))
        from native946_jueshi import receive
        reply = receive(self.game, 2535, MessageReader(b'\x00\xe7\x09'))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2527)
        self.assertEqual(reply[3:], b'\x01' + number(item_id))

    def test_upgrade_query_reply_builds_materials_cash_and_ability(self):
        """2531：物品id、进阶等级、材料类型×2、需求数量×2、现金、说明、进阶前/后能力。"""
        from native946_jueshi import receive
        with self.p.transaction(write=True) as db:
            item_id = grant(db, self.p.cid, '25139', 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (item_id,))
        reply = receive(self.game, 2543, MessageReader(b'\x00\xef\x09' + number(item_id)))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2531)
        body = reply[3:]
        # 一级 +0→+1（2026-12-21 逐档表）：铸灵神石×40 + 和田玉×5 + 现金 10000。
        prefix = (number(item_id) + number(0) + number(46199) + number(6106)
                  + number(40) + number(5) + number(10000))
        self.assertEqual(body[:len(prefix)], prefix)
        # 2531 的 intro 是裸 GBK 文本，不是 string_field（不带长度前缀）。
        self.assertIn('1、每次进阶可提升神器的基础能力；'.encode('gb18030'), body)
        self.assertIn('2、每次进阶，当前神器等级对应的神器技能等级上限均可提升2级；'.encode('gb18030'), body)
        self.assertIn('3、进阶所需的铸灵神石可在常规玩法“神器试炼”中获得。'.encode('gb18030'), body)
        self.assertIn(J_string('加强震慑+2%#r加强加防+1%'), body)
        self.assertIn(J_string('加强震慑+3%#r加强加防+1.5%'), body)

    def test_upgrade_query_reply_for_level_two_uses_screenshot_recipe(self):
        """二级最高 +5：到 +5 用逐档表 铸灵神石 600 + 玉祖精华 5 + 现金 250000。"""
        from native946_jueshi import receive
        with self.p.transaction(write=True) as db:
            item_id = grant(db, self.p.cid, self.kind, 4)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (item_id,))
        reply = receive(self.game, 2543, MessageReader(b'\x00\xef\x09' + number(item_id)))
        # 已在 +4，下一档是 +5：材料类型[1]>0 表示仍可进阶。
        prefix = (number(item_id) + number(4) + number(46199) + number(45161)
                  + number(600) + number(5) + number(250000))
        self.assertEqual(reply[3:][:len(prefix)], prefix)
        # 到 +5 后 2531 显示「已进阶至最高级」（材料类型[1]=0）。
        with self.p.transaction(write=True) as db:
            db.execute('UPDATE native_equipment SET properties=? WHERE item_id=?',
                       (json.dumps(j.stats(self.kind, 5), ensure_ascii=False), item_id))
        reply = receive(self.game, 2543, MessageReader(b'\x00\xef\x09' + number(item_id)))
        prefix_max = number(item_id) + number(5) + number(0) + number(0)
        self.assertEqual(reply[3:][:len(prefix_max)], prefix_max)

    def test_upgrade_request_settles_and_refreshes_panel(self):
        """2542 只带物品 id：结算后回新的 2531（进阶等级变 1），材料与现金按配方扣除。"""
        from native946_jueshi import advance_of, receive
        with self.p.transaction() as db:
            item_id = grant(db, self.p.cid, '25139', 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (item_id,))
        self._advance_materials('25139', 1, extra=1)
        reply = receive(self.game, 2542, MessageReader(b'\x00\xee\x09' + number(item_id)))
        packets = [body for body in reply if isinstance(body, bytes)]
        panel = next(body for body in packets
                     if int.from_bytes(body[1:3], 'little') == 2531)
        self.assertTrue(panel[3:].startswith(number(item_id) + number(1)))
        self.assertEqual(self._count('46199'), 1)
        self.assertEqual(self._count('6106'), 1)
        self.assertEqual(self._gold(), 0)
        with self.p.transaction(write=False) as db:
            props = db.execute('SELECT properties FROM native_equipment WHERE item_id=?',
                               (item_id,)).fetchone()[0]
        self.assertEqual(advance_of('25139', json.loads(props)), 1)

    def test_upgrade_request_without_materials_changes_nothing(self):
        from native946_jueshi import receive
        with self.p.transaction() as db:
            item_id = grant(db, self.p.cid, '25139', 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (item_id,))
        self._cash(10000)
        with self.assertRaises(ValueError):
            receive(self.game, 2542, MessageReader(b'\x00\xee\x09' + number(item_id)))
        self.assertEqual(self._gold(), 10000)

    def test_stats_follow_cbg_samples(self):
        # CBG 原始样本（念虚妄 2 级 进阶+2）：命中90 攻击40 狂暴7.4%
        self.assertEqual(stats('25239', 2), {'命中': 90.0, '攻击': 40.0, '狂暴几率': 7.4})
        self.assertEqual(stats('25239', 5)['命中'], 135.0)
        self.assertEqual(tier('25239'), 2)
        self.assertIn('澹台却邪', role_of('25239'))

    def test_native_table_covers_174_types_and_lists_10_unverified(self):
        """946 configs.wdf 0x0145B9CB 有 174 个类型；其余 10 个按缺证登记。"""
        self.assertEqual(len(DATA['items']), 184)
        self.assertEqual(len(ITEMS), 174)
        self.assertEqual(set(DATA['items']) - set(ITEMS), set(UNAVAILABLE))
        self.assertEqual(sorted(UNAVAILABLE), [str(kind) for kind in range(25246, 25256)])
        self.assertEqual({meta['name'] for meta in UNAVAILABLE.values()},
                         {'灵岚雀', '念虚妄', '飞花葬', '紫璃魇'})
        for kind, meta in ITEMS.items():
            row = DATA['attributes'][kind]
            self.assertIn(row['levels'][0], (1, 2, 3))
            self.assertTrue(row['advance'])
            self.assertIsInstance(row['skill'], int)
            for spec in row['advance'].values():
                self.assertGreater(spec['step'], 0)

    def test_missing_type_25157_uses_native_ability_table(self):
        # 缺的 25157 龙凤剑（火薇、婴月，1 级）：加强消融2+进阶*2、加强蛊术2+进阶*1
        self.assertEqual(stats('25157', 0), {'加强消融': 2.0, '加强蛊术': 2.0})
        self.assertEqual(stats('25157', 3), {'加强消融': 8.0, '加强蛊术': 5.0})
        self.assertEqual(tier('25157'), 1)
        self.assertEqual(role_of('25157'), '火薇、婴月')
        self._become_role(role_id=702)
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, '25157')
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (iid,)).fetchone()
        self.assertEqual((row['type'], row['grade']), (25157, 1))
        self.assertEqual(json.loads(row['properties']), {'加强消融': 2.0, '加强蛊术': 2.0})

    def test_cbg_sample_overrides_stale_25161_advance_step(self):
        # 946 表写「加强消融2+进阶*1」，但 CBG 样本 +2=6、+4=10，按实测改为 step2。
        self.assertEqual(stats('25161', 2), {'加强消融': 6.0, '加强再生': 4.0})
        self.assertEqual(stats('25161', 4), {'加强消融': 10.0, '加强再生': 6.0})

    def test_unverified_types_are_refused_without_materials(self):
        self._become_role(role_id=702)
        self._add('46199', 100)
        self._add('46767', 5)
        self._cash(50000)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, '25246')
        self.assertIn('尚未核实', str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                grant(db, self.p.cid, '25246')
        self.assertIn('尚未核实', str(caught.exception))
        self.assertEqual(self._count('46199'), 100)
        self.assertEqual(self._count('46767'), 5)
        self.assertEqual(self._gold(), 50000)

    def test_grant_creates_equipment_instance(self):
        self._become_role()
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT slot,grade,role,requirements,properties FROM native_equipment '
                             'WHERE item_id=?', (iid,)).fetchone()
        self.assertEqual(row['slot'], 23)
        self.assertEqual(row['grade'], 2)
        self.assertEqual(json.loads(row['properties']), {'命中': 90.0, '攻击': 40.0, '狂暴几率': 7.4})
        need = json.loads(row['requirements'])
        self.assertEqual((need['kind'], need['level'], need['ascension']), ('绝世神器', 160, 1))

    def test_worn_jueshi_applies_bonuses(self):
        self._become_role()
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
            db.execute('UPDATE inventory SET page=1 WHERE id=?', (iid,))
        equipment = self.p.snapshot()['equipment']
        view = equipment[iid]
        _, _, battle = bonuses([dict(id=iid, page=1)], {iid: view})
        # 命中=AttValue；狂暴几率→CruelRate（×10）
        self.assertEqual(battle.get('AttValue'), 90.0)
        self.assertEqual(battle.get('CruelRate'), 74)

    def test_wear_rejects_wrong_role(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=160 WHERE id=?', (self.p.cid,))
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1 WHERE character_id=?',
                       (self.p.cid,))
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 0)
        snapshot = self.p.snapshot()
        instance = dict(snapshot['equipment'][iid], id=iid)
        with self.assertRaises(ValueError) as caught:
            validate_wear(snapshot, instance, 23)
        self.assertIn('角色', str(caught.exception))

    def test_compose_level_one_consumes_official_recipe(self):
        self._become_role(role_id=212)
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, self.tier1)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (iid,)).fetchone()
        self.assertEqual((row['type'], row['grade']), (25229, 1))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(json.loads(row['properties']), {'命中': 40.0, '狂暴几率': 3.0})
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)
        self.assertEqual(advance_of(self.tier1, json.loads(row['properties'])), 0)

    def test_compose_requires_ascension_and_keeps_materials(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=140 WHERE id=?', (self.p.cid,))
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, self.tier1)
        self.assertIn('飞升140', str(caught.exception))
        self.assertEqual(self._count('46199'), 120)
        self.assertEqual(self._count('46767'), 10)
        self.assertEqual(self._gold(), 100000)

    def test_compose_level_two_spends_classic_recipe(self):
        """2026-12-21 二级配方：一级 5 星神器 + 30 四象灵魄 + 200000 现金，直接铸出二级神器。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            mat = grant(db, self.p.cid, self.tier1, 5)
        self._add('46767', 30)
        self._cash(200000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, self.kind, weapon2_id=mat)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade,e.properties FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (iid,)).fetchone()
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (mat,)).fetchone())
        self.assertEqual((row['type'], row['grade']), (25239, 2))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(json.loads(row['properties']), stats(self.kind, 0))
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)

    def test_compose_level_three_spends_classic_recipe(self):
        """2026-12-21 三级配方：二级 5 星神器 + 40 四象灵魄 + 400000 现金。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            mat = grant(db, self.p.cid, self.kind, 5)
        self._add('46767', 40)
        self._cash(400000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, '20906', weapon2_id=mat)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.page,i.slot,e.grade FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (iid,)).fetchone()
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (mat,)).fetchone())
        self.assertEqual((row['type'], row['grade']), (20906, 3))
        self.assertNotIn(row['page'], (1, 3, 4))
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)

    def test_advance_plus_one_consumes_materials_and_updates_stats(self):
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        self._advance_materials(self.tier1, 1)
        with self.p.transaction() as db:
            level, properties = advance(db, self.p.cid, iid)
        self.assertEqual(level, 1)
        self.assertEqual(properties, {'命中': 52.0, '狂暴几率': 4.2})
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('6106'), 0)
        self.assertEqual(self._gold(), 0)
        with self.p.transaction(write=False) as db:
            saved = json.loads(db.execute('SELECT properties FROM native_equipment WHERE item_id=?',
                                          (iid,)).fetchone()[0])
        self.assertEqual(saved, properties)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                advance(db, self.p.cid, iid)
        # +1 之后仍可继续进阶（用 +2 档材料），这里因材料用完而报缺料，
        # 不再是「已进阶至最高级」（见 test_advance_runs_to_cap…）。
        self.assertIn('需要80个', str(caught.exception))

    def test_advance_runs_to_cap_and_only_then_reports_maximum(self):
        """+0→+5 连续进阶，逐档材料；到 +5 才报最高级，面板不再显示材料。"""
        from native946_jueshi import _upgrade_ui
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        # 逐档发放：1级 +1..+5 分别为 40/80/120/240/400 石 + 对应第二材料。
        for step in range(1, 6):
            recipe = self._advance_materials(self.tier1, step)
            with self.p.transaction() as db:
                level, properties = advance(db, self.p.cid, iid)
            self.assertEqual(level, step)
            self.assertEqual(properties, stats(self.tier1, step))
            self.assertEqual(self._count('46199'), 0)
            self.assertEqual(self._gold(), 0)
            panel = _upgrade_ui(self.game, iid)
            if step < 5:
                self.assertIn(number(int(next(iter(j.advance_recipe(self.tier1, step + 1)['need'])))), panel[3:])
        self.assertNotIn(number(46199), _upgrade_ui(self.game, iid)[3:])
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                advance(db, self.p.cid, iid)
        self.assertIn('最高级', str(caught.exception))

    def test_advance_reply_refreshes_tooltip_description(self):
        """进阶后客户端悬浮仍读旧说明缓存：回包要带 3757 + 791 新说明。"""
        from native946_jueshi import receive
        from native946_mall_bags import pages
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
            page = pages(db, self.p.cid)[0]
            occupied = {(row['page'], row['slot']) for row in db.execute(
                'SELECT page,slot FROM inventory WHERE character_id=?', (self.p.cid,))}
            slot = next(s for s in range(1, 25) if (page, s) not in occupied)
            db.execute('UPDATE inventory SET page=?,slot=? WHERE id=?', (page, slot, iid))
        self._advance_materials(self.tier1, 1)
        reply = receive(self.game, 2542, MessageReader(b'\x00\xee\x09' + number(iid)))
        packets = [body for body in reply if isinstance(body, bytes)]
        mids = [int.from_bytes(body[1:3], 'little') for body in packets]
        self.assertIn(3757, mids)
        self.assertIn(791, mids)
        description = next(body for body in packets if int.from_bytes(body[1:3], 'little') == 791)
        text = description[3:].decode('gb18030', 'replace')
        # 进阶后的实际数值必须出现在说明里（+1 = 命中52/狂暴4.2 或对应百分比行）。
        self.assertIn('52', text)

    def test_advance_level_two_plus_five_uses_screenshot_recipe(self):
        """二级 +4→+5（2026-12-21 逐档表）：铸灵神石 600 + 玉祖精华 5 + 现金 250000。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 4)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        self._advance_materials(self.kind, 5)
        with self.p.transaction() as db:
            level, properties = advance(db, self.p.cid, iid)
        self.assertEqual(level, 5)
        self.assertEqual(properties, stats(self.kind, 5))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('45161'), 0)
        self.assertEqual(self._gold(), 0)

    def test_advance_limits_follow_tier_maximums(self):
        """1/2/3 级神器进阶上限均为 +5（用户 2026-12-21 定稿）。"""
        from native946_jueshi import ADVANCE_MAX
        self.assertEqual(ADVANCE_MAX, {1: 5, 2: 5, 3: 5})
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 5)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                advance(db, self.p.cid, iid)
        self.assertIn('最高级', str(caught.exception))
        self.assertEqual(self._count('46199'), 120)
        self.assertEqual(self._gold(), 100000)

    def test_appraise_rule_range_and_free_count(self):
        """鉴定：2-4 条（946/950 原生 + 2014 公告 + 成就表 + CBG 样本）；免费 5 次与 2 次的分歧保留。"""
        from native946_jueshi import APPRAISE
        self.assertEqual(APPRAISE['count'], (2, 4))
        self.assertEqual(APPRAISE['free_per_day'], 5)
        self.assertIn('0x01F50545', APPRAISE['free_count_conflict'])
        self.assertEqual(APPRAISE['materials'][46200], ('精良', '珍品'))
        self.assertEqual(APPRAISE['materials'][46201], ('精良', '珍品', '无双'))

    def test_skill_cap_chain_matches_official_rules(self):
        """上限 5、每进阶 +1 加 2、+5 后 15、仙芝洗髓丹每颗 +5 且最高 20。"""
        from native946_jueshi import skill_cap
        self.assertEqual([skill_cap(step) for step in range(6)], [5, 7, 9, 11, 13, 15])
        self.assertEqual(skill_cap(5, 1), 20)
        self.assertEqual(skill_cap(5, 5), 20)          # 硬上限 20
        self.assertEqual(skill_cap(3, 1), 16)

    def test_skill_unlock_and_slot_rules(self):
        """进阶+1 开启一级技能位，每进阶再开 1 位，最多 3 位（2529 三格）。"""
        from native946_jueshi import initial_skill_unlocked, require_skill_slot, skill_slots
        self.assertFalse(initial_skill_unlocked(0))
        self.assertTrue(initial_skill_unlocked(1))
        self.assertEqual([skill_slots(level)['total'] for level in range(6)], [0, 1, 2, 3, 4, 4])
        self.assertTrue(skill_slots(1)['shared_level'])
        with self.assertRaises(ValueError) as caught:
            require_skill_slot(0, 1)
        self.assertIn('进阶+1', str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            require_skill_slot(1, 2)
        self.assertIn('进阶+2', str(caught.exception))
        self.assertEqual(require_skill_slot(2, 2)['total'], 2)
        self.assertEqual(require_skill_slot(3, 3)['total'], 3)

    def test_skill_catalog_matches_official_hover(self):
        """三级神器三个技能位＝一级/固本/本心：官服悬浮「白海双月·固守 + 魔神护体·固本 + 蛟灵佑海·本心」。

        946 技能表 2000-2038 是一级技能、2040-2043 是固本、2054-2084 是求仁/本心/天道/地祖；
        一级技能按经典版 CBG 样本（APPRAISE_DATA['innate']）逐类型号给出，角色组序号由技能后缀反推。
        """
        from native946_jueshi import role_slot_index, skill_catalog
        self.assertEqual(skill_catalog('20902'), [(1, 2007), (2, 2041), (3, 2066)])
        self.assertEqual(role_slot_index('20902'), 1)
        # 一级神器只有一级技能位，二级神器一级+固本，三级神器三个都开。
        self.assertEqual([position for position, _ in skill_catalog('25229')], [1])
        self.assertEqual([position for position, _ in skill_catalog('25239')], [1, 2])
        self.assertEqual([position for position, _ in skill_catalog('20902')], [1, 2, 3])

    def test_skill_training_and_crafting_settle(self):
        """培养用 46202-46205 的已证经验值；洗髓丹 +5 上限；进阶+2 后打造第 2 个技能。"""
        from native946_jueshi import (add_skill_cap, craft_skill, ensure_skills, skill_rows,
                                      train_skill)
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
            ensure_skills(db, self.p.cid, iid, 2)
            skill_id = skill_rows(db, iid)[0]['skill_id']
        self._add('46202', 1)
        self._add('46206', 1)
        self._add('46454', 1)
        with self.p.transaction() as db:
            gain = train_skill(db, self.p.cid, iid, skill_id, item_type=46202)
            self.assertGreaterEqual(gain['gain'], 10000)
            self.assertGreaterEqual(gain['grade'], 1)
            cap = add_skill_cap(db, self.p.cid, iid, skill_id)
            self.assertEqual(cap['cap'], 14)         # 进阶+2：5+4=9；洗髓丹 +5 → 14
            result = craft_skill(db, self.p.cid, iid, 46454)
        self.assertEqual(result['skill_id'], 2044)   # 流星追月·培元（946 技能表 2044）
        with self.p.transaction(write=False) as db:
            self.assertEqual(len(skill_rows(db, iid)), 2)
        self.assertEqual(self._count('46202'), 0)
        self.assertEqual(self._count('46206'), 0)
        self.assertEqual(self._count('46454'), 0)

    def test_second_tier_skills_share_level(self):
        """二级技能共用经验等级（946 0x0089E1F8）：打造继承当前等级，培养同步全部技能。"""
        from native946_jueshi import craft_skill, ensure_skills, skill_rows, train_skill
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 5)
            ensure_skills(db, self.p.cid, iid, 5)
            innate = int(skill_rows(db, iid)[0]['skill_id'])
        self._add('46205', 1)
        self._add('46454', 1)
        with self.p.transaction() as db:
            trained = train_skill(db, self.p.cid, iid, innate, item_type=46205)
            crafted = craft_skill(db, self.p.cid, iid, 46454)
            rows = {int(row['skill_id']): row for row in skill_rows(db, iid)}
        self.assertGreaterEqual(trained['grade'], 5)
        self.assertEqual(crafted['grade'], trained['grade'])
        self.assertEqual(int(rows[crafted['skill_id']]['grade']), trained['grade'])
        self._add('46205', 1)
        with self.p.transaction() as db:
            after = train_skill(db, self.p.cid, iid, crafted['skill_id'], item_type=46205)
            grades = [int(row['grade']) for row in skill_rows(db, iid)]
        self.assertTrue(all(grade == after['grade'] for grade in grades))

    def test_scrolls_combine_into_manual(self):
        """残卷（一）～（五）各 1 张 + 现金 100000 → 1 本秘籍（946 0x008A2C0E + 官方页收费格）。"""
        from native946_jueshi import MANUAL_MERGE, MANUALS, combine_scrolls
        scrolls = MANUALS[46454]
        for scroll in scrolls:
            self._add(str(scroll), 2)
        self._cash(MANUAL_MERGE['cash'] + 350734)
        with self.p.transaction() as db:
            self.assertEqual(combine_scrolls(db, self.p.cid, 46454), 46454)
        self.assertEqual([self._count(str(scroll)) for scroll in scrolls], [1, 1, 1, 1, 1])
        self.assertEqual(self._count('46454'), 1)
        self.assertEqual(self._gold(), 350734)

    def test_scrolls_combine_needs_cash_and_keeps_scrolls(self):
        """现金不足时不合成、不扣残卷（官方页「消耗现金 100000」）。"""
        from native946_jueshi import MANUALS, combine_scrolls
        scrolls = MANUALS[46454]
        for scroll in scrolls:
            self._add(str(scroll), 1)
        self._cash(99999)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                combine_scrolls(db, self.p.cid, 46454)
        self.assertIn('现金', str(caught.exception))
        self.assertEqual([self._count(str(scroll)) for scroll in scrolls], [1, 1, 1, 1, 1])
        self.assertEqual(self._count('46454'), 0)
        self.assertEqual(self._gold(), 99999)

    def test_scrolls_combine_keeps_everything_when_one_is_missing(self):
        from native946_jueshi import MANUALS, combine_scrolls
        scrolls = MANUALS[46454]
        for scroll in scrolls[:4]:
            self._add(str(scroll), 1)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                combine_scrolls(db, self.p.cid, 46454)
        self.assertIn('残卷（五）', str(caught.exception))
        self.assertEqual([self._count(str(scroll)) for scroll in scrolls], [1, 1, 1, 1, 0])
        self.assertEqual(self._count('46454'), 0)

    def test_manual_and_scroll_names_match_item_table(self):
        """残卷按（一）～（五）间隔 10 的排布由 946 物品表名字逐条校验，避免错配。"""
        from native946_jueshi import MANUALS, MATERIALS
        from native946_progression import DATA as item_data
        parts = '一二三四五'
        self.assertEqual(set(MANUALS), set(range(46454, 46464)))
        for manual, scrolls in MANUALS.items():
            self.assertEqual(scrolls, [manual + 10 + 10 * part for part in range(5)])
            base = MATERIALS[str(manual)]['name'].split('·')[-1]
            for index, scroll in enumerate(scrolls):
                self.assertEqual(item_data['items'][str(scroll)]['name'],
                                 f'{base}残卷（{parts[index]}）')
        # 48044 魔西天专属在 946 物品表没有配套残卷，只登记缺口。
        self.assertIn('48044', MATERIALS)

    def test_manual_names_bind_to_946_skill_ids(self):
        """秘籍名与 946 技能表逐条对齐（数据文件里的 skill 字段整体 +1，按名字回查纠正）。"""
        from native946_jueshi import APPRAISE_DATA, _skill_id_by_name, _native_skill
        for manual, info in APPRAISE_DATA['manuals'].items():
            skill_id = _skill_id_by_name(info['name'], info['skill'])
            self.assertEqual(_native_skill(skill_id).get('name'), info['name'], manual)

    def test_craft_needs_second_slot_and_second_tier(self):
        """秘籍都是二级（培元）技能：一级神器没有二级技能位，二级神器要进阶+2 才开得了该位。"""
        from native946_jueshi import craft_skill, ensure_skills, grant, skill_rows
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            tier1 = grant(db, self.p.cid, self.tier1, 2)
            ensure_skills(db, self.p.cid, tier1, 2)
        self._add('46454', 1)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                craft_skill(db, self.p.cid, tier1, 46454)
        self.assertIn('一级技能位', str(caught.exception))
        self.assertEqual(self._count('46454'), 1)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 1)
            ensure_skills(db, self.p.cid, iid, 1)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                craft_skill(db, self.p.cid, iid, 46454)
        self.assertIn('进阶+2', str(caught.exception))
        self.assertEqual(self._count('46454'), 1)
        with self.p.transaction() as db:
            db.execute('UPDATE native_equipment SET properties=? WHERE item_id=?',
                       (json.dumps(j.stats(self.kind, 2)), iid))
        with self.p.transaction() as db:
            result = craft_skill(db, self.p.cid, iid, 46454)
            rows = {int(row['slot']): int(row['skill_id']) for row in skill_rows(db, iid)}
        self.assertEqual(result['skill_id'], 2044)
        self.assertEqual(rows, {0: 2025, 1: 2044})   # 一级技能位保留，二级技能位换成培元
        self.assertEqual(self._count('46454'), 0)

    def test_third_tier_artifact_fills_three_slots_and_craft_swaps_second(self):
        """三级神器三个技能位全开（固守/固本/本心），打造只替换二级技能位，等级共用。"""
        from native946_jueshi import craft_skill, ensure_skills, grant, skill_rows, train_skill
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20902', 3)
            ensure_skills(db, self.p.cid, iid, 3)
        with self.p.transaction(write=False) as db:
            rows = {int(row['slot']): int(row['skill_id']) for row in skill_rows(db, iid)}
        self.assertEqual(rows, {0: 2007, 1: 2041, 2: 2066})
        self._add('46205', 1)
        self._add('46454', 1)
        with self.p.transaction() as db:
            trained = train_skill(db, self.p.cid, iid, 2066, item_type=46205)
            crafted = craft_skill(db, self.p.cid, iid, 46454)
            after = {int(row['slot']): row for row in skill_rows(db, iid)}
        self.assertEqual(len(after), 3)
        self.assertEqual(int(after[1]['skill_id']), 2044)
        self.assertEqual(crafted['grade'], trained['grade'])
        self.assertEqual({int(row['grade']) for row in after.values()}, {trained['grade']})

    def test_tooltip_lists_every_skill_and_pending_prompt(self):
        """悬浮【神器技能】逐行列出已领悟技能，技能位还没开满时补官服红字「进阶+1后可领取新技能」。"""
        from native946_equipment import description
        from native946_jueshi import ensure_skills, grant
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 1)
            ensure_skills(db, self.p.cid, iid, 1)
        with self.p.transaction(write=False) as db:
            single = description(self.p.snapshot()['equipment'][iid])
        self.assertIn('狂沙止战·战魂[0]', single)
        self.assertEqual(single.count('#cFF00FF'), 2)      # 标题 + 1 行技能（品红，不是浅蓝）
        self.assertIn('念虚妄进阶+1后可领取新技能', single)
        with self.p.transaction() as db:
            db.execute('UPDATE native_equipment SET properties=? WHERE item_id=?',
                       (json.dumps(j.stats(self.kind, 2)), iid))
        with self.p.transaction(write=False) as db:
            text = description(self.p.snapshot()['equipment'][iid])
        self.assertIn('魔神护体·固本[0]', text)
        self.assertEqual(text.count('#cFF00FF'), 3)      # 标题 + 2 行技能
        self.assertNotIn('后可领取新技能', text)      # 二级神器两个技能位都开了

    def test_old_single_skill_row_moves_to_its_own_slot(self):
        """旧存档里只有一行「自身技能」写在 0 号槽：按目录挪回二级/三级技能位并补齐其它位。"""
        from native946_jueshi import ensure_skills, grant, skill_rows
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20902', 3)
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,name) '
                       'VALUES(?,?,0,?,?)', (iid, self.p.cid, 2066, '蛟灵佑海·本心'))
        with self.p.transaction() as db:
            ensure_skills(db, self.p.cid, iid, 3)
            rows = {int(row['slot']): int(row['skill_id']) for row in skill_rows(db, iid)}
        self.assertEqual(rows, {0: 2007, 1: 2041, 2: 2066})

    def test_tooltip_middle_skill_follows_active(self):
        """用户 2026-12-22 11:33：背包悬浮【神器技能】要跟随打造/更换而替换，
        与技能页(2529)三格展示一致——中间格显示当前激活技能（打造的培元），
        不再显示被替换掉的旧固本；第 1/3 格固有技能不变。
        """
        from native946_equipment import description
        from native946_jueshi import (craft_skill, ensure_skills, grant, set_active_skill)
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20902', 4)
            ensure_skills(db, self.p.cid, iid, 2)
        self._add('46454', 1)
        with self.p.transaction() as db:
            crafted = craft_skill(db, self.p.cid, iid, 46454)
            set_active_skill(db, self.p.cid, iid, crafted['skill_id'])
        with self.p.transaction(write=False) as db:
            text = description(self.p.snapshot()['equipment'][iid])
        segment = text.split('【神器技能】', 1)[1]
        self.assertIn(crafted['name'], segment)          # 中间格显示打造的技能
        self.assertNotIn('魔神护体·固本', segment)       # 被替换的旧固本不再出现
        self.assertIn('蛟灵佑海·本心', segment)          # 第 3 格固有技能不变

    def test_third_tier_skill_families_are_registered(self):
        """三级技能族（求仁/本心/天道/地祖）都接进战斗，二级固本作为被动加成。"""
        from native946_jueshi_effects import ACTIVE, EFFECTS
        for skill in range(2054, 2085, 2):
            self.assertIn(skill, ACTIVE, skill)
        for skill in (2040, 2041, 2042, 2043):
            self.assertIn(skill, EFFECTS, skill)

    def test_skill_effect_text_fills_native_placeholders(self):
        """技能页「当前技能效果/升级后效果」要按 946 原文模板把数值填出来（之前整段空白）。"""
        from native946_jueshi import _skill_text
        guard = _skill_text(2027, 20)
        self.assertIn('降低', guard)
        self.assertIn('5000', guard)          # 固守 20 级：3000 + 400×(20-15)
        self.assertNotIn('%d', guard)
        self.assertNotIn('%0.2f', guard)
        self.assertIn('750', _skill_text(2051, 20))
        heart = _skill_text(2066, 20)
        self.assertIn('当前气血', heart)
        self.assertNotIn('%d', heart)

    def test_crafted_skill_moves_behind_tier_slots(self):
        """技能页只显示 3 个（固守/固本/本心），打造页与选择页能看到 4 个（后面多一个培元）。"""
        from native946_jueshi import (craft_skill, ensure_skills, grant, skill_rows,
                                      _skill_active_packet, _skill_list_packet)
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20902', 4)
            ensure_skills(db, self.p.cid, iid, 2)
        self._add('46454', 1)
        with self.p.transaction() as db:
            craft_skill(db, self.p.cid, iid, 46454)
        with self.p.transaction() as db:
            ensure_skills(db, self.p.cid, iid, 4)
            rows = {int(row['slot']): int(row['skill_id']) for row in skill_rows(db, iid)}
        self.assertEqual(rows, {0: 2007, 1: 2041, 2: 2066, 3: 2044})
        with self.p.transaction(write=False) as db:
            all_rows = skill_rows(db, iid)
        self.assertGreater(len(_skill_active_packet(2007, all_rows)), 500)   # 4 个技能都下发
        # 2529 定长 3 格：多出来的培元技能不进技能页
        self.assertEqual(len(_skill_list_packet(iid, all_rows, 20, 0)),
                         len(_skill_list_packet(iid, all_rows[:3], 20, 0)))

    def test_upgrade_to_three_moves_to_matching_third_tier(self):
        """二级+5 + 玉祖精华（本机数量）→ 同装备角色的三级神器，材料不足不扣。"""
        from native946_jueshi import upgrade_to_three
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 5)
        self._add('45161', 19)
        self._cash(200000)
        with self.assertRaises(ValueError):
            with self.p.transaction() as db:
                upgrade_to_three(db, self.p.cid, iid)
        self.assertEqual(self._count('45161'), 19)
        self._add('45161', 1)
        with self.p.transaction() as db:
            result = upgrade_to_three(db, self.p.cid, iid)
        self.assertEqual(j.tier(result['kind']), 3)
        self.assertEqual(result['advance'], 5)
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT type FROM inventory WHERE id=?', (iid,)).fetchone()[0],
                             int(result['kind']))
        self.assertEqual(self._count('45161'), 0)
        self.assertEqual(self._gold(), 0)

    def test_upgrade_request_is_registered_as_write_and_settles(self):
        """2542 必须按写请求处理：只读外层事务里再开写事务会抛 RuntimeError。

        实机 22:52/22:56 两次进阶都只回「操作未能执行，请重新选择。」，材料未扣，
        原因就是 2542 没进 WRITES；帧 00ee09 + 物品 id 与日志一致。
        """
        from native946_jueshi import WRITES, receive
        self.assertTrue({2536, 2542} <= WRITES)
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
            db.execute('UPDATE inventory SET page=15,slot=1 WHERE id=?', (iid,))
        self._advance_materials(self.tier1, 1)
        reply = receive(self.game, 2542, MessageReader(b'\x00\xee\x09' + number(iid)))
        self.assertIn(2531, [int.from_bytes(body[1:3], 'little')
                             for body in reply if isinstance(body, bytes)])
        with self.p.transaction(write=False) as db:
            properties = json.loads(db.execute('SELECT properties FROM native_equipment '
                                               'WHERE item_id=?', (iid,)).fetchone()[0])
        self.assertEqual(properties, stats(self.tier1, 1))
        self.assertEqual(self._count('46199'), 0)
        self.assertEqual(self._count('6106'), 0)
        self.assertEqual(self._gold(), 0)

    def test_checkup_query_replies_with_native_book_types(self):
        """2534 → 2526：type_list[2] + namount_list[2]（定长数组，无数量前缀）。"""
        from native946_jueshi import receive
        reply = receive(self.game, 2534, MessageReader(b'\x00\xe6\x09'))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2526)
        reader = MessageReader(reply[3:])
        types = [reader.integer() for _ in range(2)]
        amounts = [reader.integer() for _ in range(2)]
        reader.finish()
        self.assertEqual(types, [46200, 46201])
        self.assertEqual(amounts, [1, 1])

    def test_transform_keeps_advance_and_clears_appraisal(self):
        """同级转换：扣 10 颗洗髓丹 + 现金，保留进阶，清空鉴定（经典版 2023-07-19 公告）。"""
        from native946_jueshi import appraise, transform
        self._become_role(role_id=212)
        self._add('46201', 1)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 3)
            appraise(db, self.p.cid, iid, material=46201)
            choose_appraisal(db, self.p.cid, iid, 1)
        self._add('46206', 10)
        self._cash(100000)
        with self.p.transaction() as db:
            result = transform(db, self.p.cid, iid, '25183')
        self.assertEqual(result['advance'], 3)
        self.assertEqual(result['cash'], 100000)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT i.type,e.requirements FROM inventory i '
                             'JOIN native_equipment e ON e.item_id=i.id WHERE i.id=?',
                             (iid,)).fetchone()
        self.assertEqual(row['type'], 25183)
        self.assertNotIn('appraisal_properties', json.loads(row['requirements']))
        self.assertEqual(self._count('46206'), 0)
        self.assertEqual(self._gold(), 0)

    def test_dissolve_returns_materials_and_removes_artifact(self):
        """分解返还铸灵神石/四象灵魄/图鉴与洗髓丹（数量为本机规则）。"""
        from native946_jueshi import add_skill_cap, dissolve, ensure_skills, skill_rows
        self._become_role(role_id=212)
        self._add('46206', 1)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
            add_skill_cap(db, self.p.cid, iid, skill_rows(db, iid)[0]['skill_id'])
        with self.p.transaction() as db:
            returns = dissolve(db, self.p.cid, iid)
        self.assertEqual(returns[46199], 40)
        self.assertEqual(returns[46200], 1)
        self.assertGreaterEqual(returns[46206], 1)
        with self.p.transaction(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (iid,)).fetchone())

    def test_war_skills_fill_battle_start_weapon2_array(self):
        """2171 战斗开始指令的 weapon2_skills：穿戴神器进阶+1 后带上已领悟技能。"""
        from native946_jueshi import ensure_skills, war_skills
        from native946_codec import field
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
        with self.p.transaction(write=False) as db:
            rows = war_skills(db, self.p.cid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(int(rows[0]['id']), 2025)  # 初始技能 战魂（可主动释放）
        self.assertTrue(rows[0]['desc'])
        encoded = field(('array', 'weapon2_skill'), rows)
        self.assertEqual(encoded[0], len(rows))

    def test_war_skills_lists_all_active_skills_of_equipped_artifact(self):
        """战斗面板「神器」行下发装备绝世神器上的全部主动技能，与「激活」无关。

        实机 2026-12-22 用户定案：以装备的绝世神器为准，神器上有哪些技能就按描述
        各自生效——主动全下发可点放，被动（培元/固本）不下发、自动生效。
        """
        from native946_jueshi import ensure_skills, set_active_skill, war_skills, equipped_skills
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,'
                       'name,grade,exp,crafted) VALUES(?,?,?,?,?,?,?,1)',
                       (iid, self.p.cid, 1, 2045, '斗志昂扬·培元', 15, 0))
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,'
                       'name,grade,exp,crafted) VALUES(?,?,?,?,?,?,?,0)',
                       (iid, self.p.cid, 2, 2068, '汇雪凌华·本心', 20, 0))
            set_active_skill(db, self.p.cid, iid, 2045)      # 激活被动
        with self.p.transaction(write=False) as db:
            rows = war_skills(db, self.p.cid)
            equipped = equipped_skills(db, self.p.cid)
        self.assertEqual([int(row['id']) for row in rows], [2025, 2068])  # 两个主动，被动不下发
        self.assertEqual({int(row['skill']) for row in equipped}, {2025, 2045, 2068})
        with self.p.transaction() as db:
            set_active_skill(db, self.p.cid, iid, 2025)      # 换激活到主动，面板不变
        with self.p.transaction(write=False) as db:
            self.assertEqual([int(row['id']) for row in war_skills(db, self.p.cid)], [2025, 2068])

    def test_battle_skills_2149_lists_all_active_jueshi_skills_even_when_passive_active(self):
        """2149 战斗指令面板的「神器」行以装备神器为准，列出全部主动技能，
        与当前激活的是主动还是被动无关。

        2026-12-22 实机：629 苍雪霰激活被动 2051 培元时，旧实现只读 role_jueshi
        一个技能，导致 2149 一个神器技能都没有、面板压根不显示「神器」行。
        """
        from native946_jueshi import ensure_skills, set_active_skill
        from native946_jueshi_effects import ACTIVE as JUESHI_ACTIVE
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,'
                       'name,grade,exp,crafted) VALUES(?,?,?,?,?,?,?,1)',
                       (iid, self.p.cid, 1, 2045, '斗志昂扬·培元', 15, 0))
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,'
                       'name,grade,exp,crafted) VALUES(?,?,?,?,?,?,?,0)',
                       (iid, self.p.cid, 2, 2068, '汇雪凌华·本心', 20, 0))
            set_active_skill(db, self.p.cid, iid, 2045)      # 激活被动
        self.p._cached_snapshot = None
        skills = self.p.battle_skills()
        ids = {row['skill_id'] for row in skills}
        self.assertIn(2025, ids)
        self.assertIn(2068, ids)
        self.assertNotIn(2045, ids)      # 被动不上面板
        for sid in (2025, 2068):
            row = next(r for r in skills if r['skill_id'] == sid)
            self.assertEqual(row['cost'], f"怨气：{JUESHI_ACTIVE[sid]['cost']}")
        with self.p.transaction() as db:
            set_active_skill(db, self.p.cid, iid, 2025)      # 换激活到主动，2149 不变
        self.p._cached_snapshot = None
        self.assertEqual({2025, 2068} & {r['skill_id'] for r in self.p.battle_skills()}, {2025, 2068})

    def test_battle_skills_2149_description_matches_war_skills_and_skill_text(self):
        """局内 2149 tooltip 描述必须与 2171/装备页同源，按等级填真实数值而非 0。

        2026-12-22 实机：2068「汇雪凌华·本心」局内显示「减少0人当前气血0%、
        0回合内增加0人攻击力0%」，而 2171/装备页显示真实数值。根因是
        battle_skills() 用 re.sub(...,'0',...) 把 946 原生 des 的 %d/%0.2f
        占位符全替换成 0；改为 _skill_text(js, grade) 后与 war_skills 同源。
        """
        from native946_jueshi import ensure_skills, set_active_skill, war_skills, _skill_text
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
            db.execute('INSERT INTO native_jueshi_skills(item_id,character_id,slot,skill_id,'
                       'name,grade,exp,crafted) VALUES(?,?,?,?,?,?,?,0)',
                       (iid, self.p.cid, 2, 2068, '汇雪凌华·本心', 20, 0))
            set_active_skill(db, self.p.cid, iid, 2068)
        self.p._cached_snapshot = None
        row = next(r for r in self.p.battle_skills() if r['skill_id'] == 2068)
        expected = _skill_text(2068, 20)
        self.assertEqual(row['des'], expected)
        self.assertNotIn('减少#G0#n人', row['des'])
        self.assertNotIn('当前气血#G0', row['des'])
        self.assertIn('35.00', row['des'])          # 20 级真实百分比，不是 0
        with self.p.transaction() as db:
            war = war_skills(db, self.p.cid)
        self.assertEqual(row['des'], next(w['desc'] for w in war if w['id'] == 2068))

    def test_battle_notice_emits_no_text_trigger(self):
        """被动按描述真实施加数值，战斗开始不弹「已生效/已激活」文字提示。"""
        from native946_jueshi_effects import notice

        class NoticeRuntime:
            fighters = {1: dict(id=1, kind='hero', role_jueshi=dict(skill=2045, grade=2))}

        self.assertEqual(notice(NoticeRuntime()), ())

        class ActiveRuntime:
            fighters = {1: dict(id=1, kind='hero', role_jueshi=dict(skill=2025, grade=15))}

        self.assertEqual(notice(ActiveRuntime()), ())

    def test_battle_runtime_emits_no_jueshi_notice_packets(self):
        """战斗 Runtime 构造不产生「已生效」文字提示（被动靠数值生效，不靠文字）。"""
        import test_native946_wilderness_party as wfixtures
        case = wfixtures.WildernessPartyTests('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        from native946_role_battle import Runtime
        from native946_book_combat import local_rng
        battle = case.battle(party=False)
        try:
            cid = case.a.character['id']
            hero = battle.state['fighters'][cid]
            hero['role_jueshi'] = dict(skill=2045, grade=2)
            runtime = Runtime(battle.state['fighters'], {cid: case.a}, 1,
                              local_rng(dict(id=battle.id, round=1), cid, 'x'),
                              battle.state)
            texts = [body.decode('gb18030', 'ignore') for body in runtime.out
                     if body[1:3] == (2165).to_bytes(2, 'little')]
            self.assertFalse(any('已生效' in text or '已激活' in text for text in texts), texts)
        finally:
            battle.finish(False)

    def test_skill_list_query_returns_2529(self):
        """2540 技能列表请求：回 2529（三个技能位）。"""
        from native946_jueshi import ensure_skills, receive
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
        reply = receive(self.game, 2540, MessageReader(b'\x00\xec\x09'))
        mids = [int.from_bytes(body[1:3], 'little') for body in reply if isinstance(body, bytes)]
        self.assertIn(2529, mids)

    def test_skill_ui_sends_level_text_not_number(self):
        """2530 严格按 pto 0xBB03F9E3：4/5 项为字符串，9/10 项为 4 元定长数字数组。"""
        from native946_jueshi import (SKILL_EXP_ITEMS, _bytes_packet, _skill_text,
                                      _skill_ui_packet, ensure_skills, skill_rows, SKILL_UI)
        from native946_codec import message_id, number
        from native946_codec import string_field
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 1)
            ensure_skills(db, self.p.cid, iid, 1)
        with self.p.transaction(write=False) as db:
            row = skill_rows(db, iid)[0]
        types = sorted(SKILL_EXP_ITEMS)
        expected = _bytes_packet(
            SKILL_UI, number(iid), number(row['skill_id']), string_field(row['name']),
            string_field('0级'), string_field('15级（+0）'),
            number(0), number(1000), number(5),
            *[number(value) for value in types],
            *[number(SKILL_EXP_ITEMS[value]) for value in types],
            string_field(_skill_text(row['skill_id'], 0)),
            string_field(_skill_text(row['skill_id'], 1)),
            number(46206), number(1))
        self.assertEqual(_skill_ui_packet(iid, row, 15, 5, 5), expected)
        self.assertEqual(expected[:3], message_id(SKILL_UI))

    def test_skill_make_active_and_merge_choose_use_fixed_arrays(self):
        """2690/2689/2727 按 pto：技能/描述都是定长 4 元数组，残卷是定长 5 元数组。"""
        from native946_jueshi import (MANUALS, SKILL_ACTIVE, SKILL_MAKE, SKILL_MERGE_CHOOSE,
                                      _bytes_packet, _skill_active_packet, _skill_make_packet,
                                      _skill_merge_choose_packet, _skill_text)
        from native946_codec import number, string_field
        rows = [dict(skill_id=2044, name='流星追月·培元', grade=1)]
        make = _skill_make_packet(1, rows)
        self.assertEqual(make, _bytes_packet(
            SKILL_MAKE, number(2044), number(0), number(0), number(0),
            string_field('流星追月·培元'), string_field(''), string_field(''), string_field('')))
        active = _skill_active_packet(2044, rows)
        desc = _skill_text(2044, 1)
        self.assertIn('战斗中提升自身速度', desc)      # 选择页「所选技能描述」要有内容
        self.assertEqual(active, _bytes_packet(
            SKILL_ACTIVE, number(2044), number(2044), number(0), number(0), number(0),
            string_field(desc), string_field(''), string_field(''), string_field('')))
        scrolls = MANUALS[46454]
        choose = _skill_merge_choose_packet(46454, 10000)
        self.assertEqual(choose, _bytes_packet(
            SKILL_MERGE_CHOOSE, number(46454),
            *[number(value) for value in scrolls], number(10000)))
        self.assertEqual(len(scrolls), 5)

    def test_skill_active_refreshes_2530_main_panel(self):
        """点「激活技能」后主技能页必须同步新图标/名称/效果（2530）。"""
        from native946_jueshi import ensure_skills, receive, skill_rows
        from native946_codec import string_field
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
            ensure_skills(db, self.p.cid, iid, 2)
            rows = skill_rows(db, iid)
            target = next(row for row in rows if int(row['slot']) == 1)
            skill_id, name = int(target['skill_id']), target['name']
        reply = receive(self.game, 2691, MessageReader(number(skill_id) + number(1)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        mids = [int.from_bytes(p[1:3], 'little') for p in bodies]
        self.assertIn(2529, mids)
        self.assertIn(2689, mids)
        self.assertIn(2530, mids)
        ui = next(p for p, mid in zip(bodies, mids) if mid == 2530)
        self.assertTrue(ui[3:].startswith(number(iid) + number(skill_id)))
        self.assertIn(string_field(name), ui)

    def test_skill_query_2541_shows_active_skill_not_first_slot(self):
        """打开技能页后客户端 set_skill_list 末尾自动点第 1 格发 2541（带第 1 格技能号），
        这条自动查询应重定向到激活技能（rev42 契约）：面板默认跟随手动激活技能，
        不停在 2027 固守主动描述上。
        """
        from native946_jueshi import (ensure_skills, receive, set_active_skill, skill_rows,
                                      _skill_text)
        from native946_codec import string_field
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20901', 5)
            ensure_skills(db, self.p.cid, iid, 5)
            db.execute('INSERT INTO native_jueshi_skills'
                       '(item_id,character_id,slot,skill_id,name,grade,exp,crafted) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (iid, self.p.cid, 3, 2051, '怒发冲冠·培元', 20, 0, 1))
            set_active_skill(db, self.p.cid, iid, 2051)
            rows = skill_rows(db, iid)
            first_skill = int(rows[0]['skill_id'])  # 第 1 格固定技能
            active_desc = _skill_text(2051, 20)
            first_desc = _skill_text(first_skill, 20)
        self.assertNotEqual(first_skill, 2051)
        self.assertIn('首回合', active_desc)
        # 打开技能页（服务端发 2529，记录自动查询契约），客户端自动点第 1 格发 2541：
        # 应回激活技能 2051 的图标/名字/效果
        receive(self.game, 2540, MessageReader(b''))
        reply = receive(self.game, 2541, MessageReader(number(iid) + number(first_skill)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        mids = [int.from_bytes(p[1:3], 'little') for p in bodies]
        self.assertIn(2530, mids)
        ui = next(p for p, mid in zip(bodies, mids) if mid == 2530)
        self.assertTrue(ui[3:].startswith(number(iid) + number(2051)))
        self.assertIn(string_field('怒发冲冠·培元'), ui)
        self.assertIn(string_field(active_desc), ui)
        self.assertNotIn(string_field(first_desc), ui)

    def test_skill_query_manual_click_shows_clicked_skill(self):
        """用户 2026-12-22 11:18：点三个图标不能都显示同一个技能。
        自动查询（开页第一条 2541）之后，玩家手动点哪格就显示哪格技能的详情；
        再次点第 1 格固定技能（无新 2529）时也应显示该格自己的技能而非激活技能。
        """
        from native946_jueshi import (ensure_skills, receive, set_active_skill, skill_rows,
                                      _skill_text)
        from native946_codec import string_field
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20901', 5)
            ensure_skills(db, self.p.cid, iid, 5)
            db.execute('INSERT INTO native_jueshi_skills'
                       '(item_id,character_id,slot,skill_id,name,grade,exp,crafted) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (iid, self.p.cid, 3, 2051, '怒发冲冠·培元', 20, 0, 1))
            set_active_skill(db, self.p.cid, iid, 2051)
            rows = skill_rows(db, iid)
            ids = {int(r['slot']): int(r['skill_id']) for r in rows}
            first, third = ids[0], ids[2]
            # 描述随技能 grade 缩放，直接用各行真实 grade 生成期望文本
            desc = {int(r['skill_id']): _skill_text(int(r['skill_id']), int(r['grade']))
                    for r in rows}
            desc.setdefault(2051, _skill_text(2051, 20))
        self.assertNotIn(2051, (first, third))

        def query(skill_id):
            bodies = [p for p in receive(self.game, 2541, MessageReader(number(iid) + number(skill_id)))
                      if isinstance(p, bytes) and len(p) >= 3]
            return next(p for p in bodies if int.from_bytes(p[1:3], 'little') == 2530)

        def assert_shows(packet, skill_id):
            self.assertTrue(packet[3:].startswith(number(iid) + number(skill_id)),
                            f'2530 应显示技能 {skill_id}')
            self.assertIn(string_field(desc[skill_id]), packet)

        # 开页自动查询（消费契约）→ 激活技能
        receive(self.game, 2540, MessageReader(b''))
        assert_shows(query(first), 2051)
        # 手动点第 3 格（三级固有）→ 显示该格自己的技能
        assert_shows(query(third), third)
        # 手动再点第 1 格（无新 2529）→ 显示固守自己，而非激活技能 2051
        assert_shows(query(first), first)

    def test_appraised_stats_reach_bonuses(self):
        """鉴定属性写进 requirements 后必须进入战斗加成（与悬浮同源）。"""
        import random

        from native946_jueshi import appraise
        self._become_role()
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 0)
            db.execute('UPDATE inventory SET page=1 WHERE id=?', (iid,))
        with self.p.transaction(write=False) as db:
            view = self.p.snapshot()['equipment'][iid]
        before = bonuses([dict(id=iid, page=1)], {iid: view})[2]
        self._add('46201', 1)
        with self.p.transaction() as db:
            appraise(db, self.p.cid, iid, material=46201, rng=random.Random(1))
            choose_appraisal(db, self.p.cid, iid, 1)
        with self.p.transaction(write=False) as db:
            view = self.p.snapshot()['equipment'][iid]
        after = bonuses([dict(id=iid, page=1)], {iid: view})[2]
        self.assertNotEqual(before, after)
        requirement = view['requirements']
        if isinstance(requirement, str):
            requirement = json.loads(requirement)
        self.assertTrue(requirement['appraisal_properties'])

    def test_jueshi_skill_effect_buffs_hero_and_guardians(self):
        """已激活神器技能的加持按等级线性落到主角与参战守护（系数为本机规则）。"""
        from native946_jueshi_effects import prepare
        calls = []

        class Runtime:
            def __init__(self):
                self.fighters = {
                    1: dict(id=1, kind='hero', camp=4, hp=100,
                            role_jueshi=dict(skill=2044, grade=2)),
                    2: dict(id=2, kind='pet', camp=4, hp=100),
                }

            def allies(self, fighter):
                return [value for value in self.fighters.values() if value['camp'] == fighter['camp']]

            def buff(self, target, key, amount, permanent=False, status=True, **kw):
                calls.append((target['id'], key, amount))

        runtime = Runtime()
        for fighter in list(runtime.fighters.values()):
            prepare(runtime, fighter)
        self.assertIn((1, 'initiative', 60), calls)
        self.assertIn((2, 'initiative', 60), calls)
        # 2045 斗志昂扬·培元（946 技能表）：气血/抗风/抗火都是 20/级
        for fighter in list(runtime.fighters.values()):
            fighter.pop('jueshi_skill_applied', None)
        runtime.fighters[1]['role_jueshi'] = dict(skill=2045, grade=2)
        calls.clear()
        for fighter in list(runtime.fighters.values()):
            prepare(runtime, fighter)
        self.assertIn((1, 'hpmax', 400), calls)
        self.assertIn((2, 'hpmax', 400), calls)
        # 被动按技能描述真实施加数值，不靠 2165 文字提示触发。
        from native946_jueshi_effects import notice

        class NoticeRuntime:
            fighters = {1: dict(id=1, kind='hero', role_jueshi=dict(skill=2045, grade=2))}

        self.assertEqual(notice(NoticeRuntime()), ())

    def test_active_jueshi_skill_needs_manual_release(self):
        """主动神器技能由玩家选择释放：怨气足够才扣、冷却生效、不够时不结算也不扣。"""
        from native946_jueshi_effects import cast
        buffs = []
        hero = dict(id=1, kind='hero', camp=4, hp=20000, hpmax=20000, attack=1000,
                    role_wrath=750, role_jueshi=dict(skill=2027, grade=18))

        class Runtime:
            def __init__(self):
                self.round = 1
                self.out = []
                self.fighters = {1: hero}
                for index in range(2, 9):
                    self.fighters[index] = dict(id=index, kind='pet', camp=4, hp=100,
                                                hpmax=10000)
                self.fighters[99] = dict(id=99, kind='enemy', camp=1, hp=100, hpmax=100)

            def allies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] == fighter['camp']]

            def enemies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] != fighter['camp']]

            def buff(self, target, key, amount, duration, source):
                buffs.append((target['id'], key, amount, duration))

            def cleanse(self, actor, target, keys):
                return ()

        runtime = Runtime()
        ok, detail = cast(runtime, hero, 2027, 0)
        self.assertTrue(ok)
        self.assertEqual(hero['role_wrath'], 0)                         # 750 全部消耗
        self.assertEqual(hero['role_jueshi_cd'], 4)                     # 1 + 冷却 3
        self.assertEqual([item for item in buffs if item[1] == 'role_physical_taken'][0][2],
                         -210)                                          # 4200/20000 → 210‰
        self.assertIn((2, 'ReFire', 42, 5), buffs)
        # 主动神器技能释放不发 2165 文字提示，只靠真实数值与特效生效。
        self.assertEqual(runtime.out, [])
        # 怨气不足时不结算、不扣、不进冷却，返回原因给玩家。
        buffs.clear()
        runtime.out.clear()
        hero['role_wrath'] = 100
        runtime.round = 9
        ok, detail = cast(runtime, hero, 2027, 0)
        self.assertFalse(ok)
        self.assertIn('怨气不足', detail)
        self.assertEqual(hero['role_wrath'], 100)
        self.assertEqual(buffs, [])

    def test_active_jueshi_strike_hits_enemies(self):
        """战魂类：对敌方造成攻击力百分比伤害，同样由玩家释放并消耗怨气。"""
        from native946_jueshi_effects import cast
        hits = []
        hero = dict(id=1, kind='hero', camp=4, hp=1000, hpmax=1000, attack=1000,
                    role_wrath=750, role_jueshi=dict(skill=2005, grade=10))

        class Runtime:
            round = 1

            def __init__(self):
                self.out = []
                self.fighters = {1: hero,
                                 9: dict(id=9, kind='enemy', camp=1, hp=5000, hpmax=5000),
                                 10: dict(id=10, kind='enemy', camp=1, hp=5000, hpmax=5000)}

            def allies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] == fighter['camp']]

            def enemies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] != fighter['camp']]

            def damage(self, actor, target, amount, family='physical', primary=True):
                hits.append((target['id'], amount, family))

        runtime = Runtime()
        ok, detail = cast(runtime, hero, 2005, 0)
        self.assertTrue(ok)
        self.assertEqual([(target, family) for target, _, family in hits],
                         [(9, 'physical'), (10, 'physical')])
        self.assertEqual(hits[0][1], 400)                               # 攻击 1000 × 40%
        self.assertEqual(hero['role_jueshi_cd'], 4)
        self.assertEqual(hero['role_wrath'], 0)
        self.assertEqual(runtime.out, [])                              # 不发 2165 文字提示

    def test_anger_first_round_uses_wrath_bar(self):
        """怒发冲冠·培元：首回合给战斗内的怨气（role_wrath，黄条）加值，被动生效不占指令。"""
        from native946_jueshi_effects import ANGER_FIRST_ROUND_MAX, WRATH, round_begin
        hero = dict(id=1, kind='hero', camp=4, hp=100, role_wrath=250,
                    role_jueshi=dict(skill=2051, grade=20))

        class Runtime:
            round = 1

            def __init__(self):
                self.out = []
                self.bars_calls = []

            def bars(self, fighter):
                self.bars_calls.append(fighter['id'])

        runtime = Runtime()
        round_begin(runtime, hero)
        self.assertEqual(hero['role_wrath'],
                         min(WRATH['maximum'], 250 + ANGER_FIRST_ROUND_MAX))
        self.assertEqual(runtime.bars_calls, [1])
        self.assertEqual(runtime.out, [])       # 被动自动生效，不出现“释放技能”提示
        runtime.round = 2
        round_begin(runtime, hero)
        self.assertEqual(hero['role_wrath'], WRATH['maximum'])   # 只在首回合加

    def test_initial_wrath_fixed_250_plus_artifact_bonus(self):
        """初始 250 怨气固定给，其余增量完全看装备神器上有没有增加怒气技能。"""
        from native946_jueshi_effects import first_round_wrath_bonus, initial_wrath
        plain = dict(id=1, kind='hero', camp=4, hp=100)
        self.assertEqual(first_round_wrath_bonus(plain), 0)
        self.assertEqual(initial_wrath(plain), 250)
        # 只装备主动技能、没有增加怒气被动 → 仍是固定 250
        only_active = dict(id=1, kind='hero', camp=4, hp=100,
                           role_jueshi_skills=[dict(skill=2027, grade=20, slot=0),
                                               dict(skill=2068, grade=20, slot=1)])
        self.assertEqual(initial_wrath(only_active), 250)
        # 装备 2051 怒发冲冠·培元 20 级 → +750，首回合即 1000
        angry = dict(id=1, kind='hero', camp=4, hp=100,
                     role_jueshi_skills=[dict(skill=2027, grade=20, slot=0),
                                         dict(skill=2051, grade=20, slot=1)])
        self.assertEqual(first_round_wrath_bonus(angry), 750)
        self.assertEqual(initial_wrath(angry), 1000)
        # 等级按比例缩放（10 级 → 375，合计 625）
        angry10 = dict(id=1, kind='hero', camp=4, hp=100,
                       role_jueshi_skills=[dict(skill=2051, grade=10, slot=1)])
        self.assertEqual(initial_wrath(angry10), 250 + 750 * 10 // 20)
        # 兼容旧快照只有 role_jueshi 激活技能的情形
        legacy = dict(id=1, kind='hero', camp=4, hp=100,
                      role_jueshi=dict(skill=2051, grade=20))
        self.assertEqual(initial_wrath(legacy), 1000)

    def test_battle_entry_packets_show_1000_wrath_with_anger_artifact(self):
        """入场 2148 / 3458 首回合即为 1000，不再开场 250、首轮才延迟跳变。"""
        from native946_role_battle import RULE, fighter_entry, fighter_vitals_packet, nums
        hero = dict(id=3, kind='hero', camp=4, hp=10150, hpmax=10150, mp=5730, mpmax=5730,
                    role_jueshi_skills=[dict(skill=2027, grade=20, slot=0),
                                        dict(skill=2051, grade=20, slot=1)])
        entry = fighter_entry(hero, 'battle-1')
        self.assertIn(nums(3458, 3, 1000, RULE['wrath_max']), entry)
        anger = hero.get('role_anger', RULE['anger_start'])
        self.assertEqual(
            fighter_vitals_packet(hero),
            nums(2148, 3, 10150, 10150, 10150, 5730, 5730, 5730,
                 anger, 1000, RULE['wrath_max'], 0))
        self.assertEqual(hero['role_wrath'], 1000)

    def test_second_round_keeps_wrath_when_no_skill_cast(self):
        """不释放任何怒气技能，第二回合怨气保持 1000，不被清空。"""
        from native946_jueshi_effects import round_begin
        from native946_role_battle import advance_battle_anger, nums
        hero = dict(id=3, kind='hero', camp=4, hp=10000, role_wrath=1000, role_anger=4,
                    role_jueshi_skills=[dict(skill=2051, grade=20, slot=1)])

        class Runtime:
            def __init__(self):
                self.round = 1

            def bars(self, fighter):
                pass

        runtime = Runtime()
        round_begin(runtime, hero)
        self.assertEqual(hero['role_wrath'], 1000)
        runtime.round = 2
        round_begin(runtime, hero)
        anger_packets = advance_battle_anger({3: hero})
        self.assertEqual(hero['role_wrath'], 1000)
        self.assertEqual(anger_packets, [nums(2158, 3, 7, 5)])   # 只推进战意 index7
        self.assertFalse(any(p.startswith(nums(2158, 3, 8)) for p in anger_packets))

    def test_all_active_skills_of_equipped_artifact_are_castable(self):
        """装备神器上的全部主动技能都能点放，不要求「激活」这一个；冷却按技能号独立。"""
        from native946_jueshi_effects import cast, castable_rules, on_cooldown, set_cooldown
        hero = dict(id=1, kind='hero', camp=4, hp=20000, hpmax=20000, attack=1000,
                    role_wrath=2000,
                    role_jueshi=dict(skill=2051, grade=20),  # 激活的是被动
                    role_jueshi_skills=[dict(skill=2027, grade=20, slot=0),
                                        dict(skill=2051, grade=20, slot=1),
                                        dict(skill=2068, grade=20, slot=2)])
        self.assertEqual(set(castable_rules(hero)), {2027, 2068})

        class Runtime:
            def __init__(self):
                self.round = 1
                self.out = []
                self.fighters = {1: hero,
                                 9: dict(id=9, kind='enemy', camp=1, hp=5000, hpmax=5000)}
                for index in range(2, 8):
                    self.fighters[index] = dict(id=index, kind='pet', camp=4, hp=100, hpmax=10000)

            def allies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] == fighter['camp']]

            def enemies(self, fighter):
                return [f for f in self.fighters.values() if f['camp'] != fighter['camp']]

            def group(self, actor, targets, skill):
                pass

            def buff(self, target, key, amount, duration, source, permanent=False):
                pass

            def damage(self, actor, target, amount, family='physical', primary=True):
                pass

        runtime = Runtime()
        ok, _ = cast(runtime, hero, 2027, 0)      # 固守：消耗 750
        self.assertTrue(ok)
        self.assertEqual(hero['role_wrath'], 1250)
        self.assertFalse(on_cooldown(hero, 2068, 1))  # 本心冷却不受固守影响
        runtime.round = 2
        ok, _ = cast(runtime, hero, 2068, 0)      # 本心：消耗 1000
        self.assertTrue(ok)
        self.assertEqual(hero['role_wrath'], 250)
        self.assertTrue(on_cooldown(hero, 2027, 2))   # 固守仍在冷却
        self.assertTrue(on_cooldown(hero, 2068, 2))   # 本心进冷却

    def test_all_passive_skills_of_equipped_artifact_apply(self):
        """装备神器上全部被动技能按描述生效：2041 固本属性 + 2051 培元首回合怨气。"""
        from native946_jueshi_effects import prepare, round_begin, WRATH, ANGER_FIRST_ROUND_MAX
        calls = []
        hero = dict(id=1, kind='hero', camp=4, hp=10000, role_wrath=250,
                    role_jueshi_skills=[dict(skill=2027, grade=20, slot=0),
                                        dict(skill=2041, grade=20, slot=1),
                                        dict(skill=2051, grade=20, slot=2),
                                        dict(skill=2068, grade=20, slot=3)])

        class Runtime:
            round = 1

            def __init__(self):
                self.fighters = {1: hero}
                self.out = []

            def allies(self, fighter):
                return [fighter]

            def buff(self, target, key, amount, permanent=False, status=True, **kw):
                calls.append((key, amount))

            def bars(self, fighter):
                pass

        runtime = Runtime()
        prepare(runtime, hero)
        round_begin(runtime, hero)
        self.assertIn(('hpmax', 200 * 20), calls)      # 2041 固本气血
        self.assertIn(('DodValue', 20 * 20), calls)    # 2041 固本躲闪
        self.assertEqual(hero['role_wrath'],
                         min(WRATH['maximum'], 250 + ANGER_FIRST_ROUND_MAX))  # 2051 首回合怨气

    def test_hpmax_passive_raises_current_hp_so_blood_bar_stays_full(self):
        """加最大气血的被动同步抬当前气血，避免满血单位血条右端空一截。

        2026-12-22 实机：2041 固本 20 级 +200×20=4000，hpmax 10150→14150 而 hp 仍 10150，
        客户端血条只填 10150/14150（约 72%），右端空一截。
        """
        from native946_jueshi_effects import prepare

        class Runtime:
            round = 1

            def __init__(self):
                self.fighters = {1: hero}

            def allies(self, fighter):
                return [fighter]

            def buff(self, target, key, amount, permanent=False, status=True, **kw):
                target[key] = target.get(key, 0) + amount

        hero = dict(id=1, kind='hero', camp=4, hp=10150, hpmax=10150,
                    role_jueshi_skills=[dict(skill=2041, grade=20, slot=1)])
        prepare(Runtime(), hero)
        self.assertEqual(hero['hpmax'], 10150 + 200 * 20)
        self.assertEqual(hero['hp'], hero['hpmax'])   # 满血入场仍满血，血条无空缺

    def test_hpmax_passive_value_applies_without_status_icon(self):
        """被动加最大气血只生效数值，不请求 status 248 白色环形光环。

        2026-12-22 实机：2041 固本被动的 2130(3,248,0) 白色环形光环
        （status 248→status_type 1823→status/1823.tcp）与 2068 主动施法动画
        （skill/8004/0.tcp 蓝青冰晶）在释放时同帧叠加，玩家看到「两种效果」。
        数值（hpmax/hp/血条满）照常生效，只让 hpmax 的 buff 不挂状态图标。
        """
        from native946_jueshi_effects import prepare

        calls = []

        class Runtime:
            round = 1

            def __init__(self):
                self.fighters = {1: hero}

            def allies(self, fighter):
                return [fighter]

            def buff(self, target, key, amount, permanent=False, status=True, **kw):
                calls.append((key, amount, status))
                target[key] = target.get(key, 0) + amount

        hero = dict(id=1, kind='hero', camp=4, hp=10150, hpmax=10150,
                    role_jueshi_skills=[dict(skill=2041, grade=20, slot=1)])
        prepare(Runtime(), hero)
        self.assertEqual(hero['hpmax'], 10150 + 200 * 20)
        self.assertEqual(hero['hp'], hero['hpmax'])
        hpmax_calls = [c for c in calls if c[0] == 'hpmax']
        self.assertEqual(len(hpmax_calls), 1)
        self.assertEqual(hpmax_calls[0][1], 200 * 20)
        self.assertFalse(hpmax_calls[0][2])   # status=False，不发 status 248 白环

    def test_weapon2_packets_use_fixed_arrays_without_count(self):
        """2526/2529 是定长数组（无数量前缀），2544 是动态数组（数量为原始 1 字节）。

        2026-12-19 12:45–12:47 实机三处 unpack error 都来自这里：
        `data_t->len > 0 && data_t->len < 6` 是客户端把数组数量/字段错位后
        读到非法变长数字宽度。
        """
        from native946_jueshi import _checkup_ui, _dis_packet, _skill_list_packet
        checkup = _checkup_ui()
        self.assertEqual(checkup[3], number(46200)[0])       # 直接是第一个元素，不是 count=2
        rows = [dict(slot=0, skill_id=2045, grade=1),
                dict(slot=1, skill_id=2046, grade=0)]
        packet = _skill_list_packet(481, rows, 5, 0)
        rest = packet[3 + len(number(481)):]
        self.assertEqual(rest[0], number(2045)[0])           # 四个定长数组的第一个元素
        expected = (sum(len(number(value)) for value in (2045, 2046, 0))
                    + sum(len(number(5)) for _ in range(3))
                    + sum(len(number(value)) for value in (1, 0, 0)) + 3)
        self.assertEqual(len(rest), expected)
        self.assertEqual(rest[-3:], bytes([2, 2, 1]))        # 已领悟=2、空槽=1
        dis = _dis_packet(486, {46199: 40, 46767: 3})
        self.assertEqual(dis[3 + len(number(486))], 2)      # 动态数组的原始计数

    def test_appraisal_text_matches_official_panel_format(self):
        """2525 鉴定结果面板行：官服截图逐字复刻（方括号品级、白属性名、绿数值带 %）。"""
        from native946_jueshi import appraisal_text

        # 图二官服截图三行原文：[无双]加强加攻+6.5% / [精良]每回合自动回法力上限+44 /
        # [精良]致命几率+1.6%。
        out = appraisal_text(
            {'加强加攻': 6.5, '每回合自动回法力上限': 44, '致命几率': 1.6},
            {'加强加攻': '无双', '每回合自动回法力上限': '精良', '致命几率': '精良'})
        self.assertEqual(
            out,
            '#cFF00FF[无双]#W加强加攻#G+6.5%#r'
            '#G[精良]#W每回合自动回法力上限#G+44#r'
            '#G[精良]#W致命几率#G+1.6%')

        # 品级颜色：珍品浅蓝 #c80FFFF（官服截图淡青蓝，本机旧为深蓝 #B）；
        # 非百分比属性（力量）与百分比属性（抗致命）的 % 归属。
        out2 = appraisal_text({'力量': 11, '抗致命': 4.4}, {'力量': '珍品'})
        self.assertIn('#c80FFFF[珍品]#W力量#G+11', out2)
        self.assertIn('#W抗致命#G+4.4%', out2)

    def test_checkup_request_appraises_and_charges_book(self):
        """2532 鉴定：扣一张图鉴、写 2-4 条鉴定属性、回 2525。"""
        from native946_jueshi import receive
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
        self._add('46200', 3)
        reply = receive(self.game, 2532, MessageReader(b'\x00\xe4\x09' + number(iid) + number(46200)))
        packets = [body for body in reply if isinstance(body, bytes)]
        self.assertIn(2525, [int.from_bytes(body[1:3], 'little') for body in packets])
        self.assertEqual(self._count('46200'), 2)
        with self.p.transaction() as db:
            choose_appraisal(db, self.p.cid, iid, 1)
        with self.p.transaction(write=False) as db:
            need = json.loads(db.execute('SELECT requirements FROM native_equipment '
                                         'WHERE item_id=?', (iid,)).fetchone()[0])
        appraisal = need['appraisal_properties']
        self.assertTrue(2 <= len(appraisal) <= 4)
        self.assertIn(need['appraisal_grade'], ('精良', '珍品'))
        # 每条属性单独判品级（946 成就「鉴定出1条无双属性的绝世神器」）。
        self.assertEqual(set(need['appraisal_grades']), set(appraisal))
        self.assertTrue(set(need['appraisal_grades'].values()) <= {'精良', '珍品'})

    def test_free_daily_appraisal_stops_after_five(self):
        from native946_jueshi import receive
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
        for _ in range(5):
            receive(self.game, 2532, MessageReader(b'\x00\xe4\x09' + number(iid) + number(0)))
        with self.assertRaises(ValueError) as caught:
            receive(self.game, 2532, MessageReader(b'\x00\xe4\x09' + number(iid) + number(0)))
        self.assertIn('免费鉴定次数已用完', str(caught.exception))

    def test_item_use_equips_artifact_to_slot_23(self):
        """右键/使用神器（807）= 原生装备到 23 号槽，不再弹制作面板。"""
        from native946_inventory import EQUIP_PAGES
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
        # 已穿在 23 号槽：右键先放回背包（背包页不属于装备页集合）。
        reply = self.request(807, 0, iid)
        packets = [body for body in reply if isinstance(body, bytes)]
        self.assertFalse(any('dlg_weapon2_panel'.encode() in body for body in packets))
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (iid,)).fetchone()
        self.assertNotIn(row['page'], EQUIP_PAGES)
        # 再右键：回到装备页 23 号槽（原生装备协议）。
        self.request(807, 0, iid)
        with self.p.transaction(write=False) as db:
            row = db.execute('SELECT page,slot FROM inventory WHERE id=?', (iid,)).fetchone()
        self.assertIn(row['page'], EQUIP_PAGES)
        self.assertEqual(row['slot'], 23)

    def test_tooltip_stars_follow_advance_level(self):
        """官服悬浮在「等级需求」下一行用 #e972 贴图星级：+1 一颗、+2 两颗。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 2)
        with self.p.transaction(write=False) as db:
            item = dict(db.execute('SELECT * FROM inventory WHERE id=?', (iid,)).fetchone())
        _, desc, _, _ = self.p.item_detail(iid, item=item)
        self.assertEqual(desc.count('#e972'), 2)
        self.assertLess(desc.index('【等级需求】'), desc.index('#e972'))
        self.assertNotIn('#e972#e972#e972', desc)

    def test_tooltip_has_no_star_row_at_zero_advance(self):
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.tier1, 0)
        with self.p.transaction(write=False) as db:
            item = dict(db.execute('SELECT * FROM inventory WHERE id=?', (iid,)).fetchone())
        _, desc, _, _ = self.p.item_detail(iid, item=item)
        self.assertNotIn('#e972', desc)

    def test_composed_artifact_bonus_enters_panel_stats(self):
        self._become_role(role_id=212)
        before = self.p.snapshot()
        self._add('46199', 120)
        self._add('46767', 10)
        self._cash(100000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, self.tier1)
            db.execute('UPDATE inventory SET page=1 WHERE id=?', (iid,))
        after = self.p.snapshot()
        self.assertIn(iid, after['equipment'])
        self.assertEqual(after['cultivation'].get('AttValue', 0)
                         - before['cultivation'].get('AttValue', 0), 40)
        self.assertEqual(after['cultivation'].get('CruelRate', 0)
                         - before['cultivation'].get('CruelRate', 0), 30)
        _, _, battle = bonuses([dict(id=iid, page=1)], {iid: after['equipment'][iid]})
        self.assertEqual(battle.get('AttValue'), 40.0)
        self.assertEqual(battle.get('CruelRate'), 30)


    def test_merge_page_level_two_and_three_first_cell_is_artifact(self):
        """2528 二/三级第一格改为前一级神器类型（不是铸灵神石），第二格四象灵魄 30/40。"""
        from native946_jueshi import receive
        reply = receive(self.game, 2537, MessageReader(b'\x00\xe9\x09' + number(25239)))
        first = j._material_artifact_type('25239')
        self.assertTrue(j.tier(first) == 1 and str(first) in j.ITEMS)
        self.assertEqual(reply[3:], number(25239) + number(first) + number(46767)
                         + number(1) + number(30) + number(200000))
        reply3 = receive(self.game, 2537, MessageReader(b'\x00\xe9\x09' + number(20906)))
        first3 = j._material_artifact_type('20906')
        self.assertEqual(j.tier(first3), 2)
        self.assertEqual(reply3[3:], number(20906) + number(first3) + number(46767)
                         + number(1) + number(40) + number(400000))

    def test_merge_page_first_cell_uses_owned_five_star_artifact_type(self):
        """2528 第一格发玩家实际持有的前一级 5 星神器 type。

        客户端 ITEM_D:get_item_id_list(need_type[0]) 按 item.type 精确匹配背包物品；
        静态代表类型与实持实例 type 不符时装备选择器为空，满足条件的无法选择
        （2026-12-22 实机 cid3 媚灵狐持 25155 龙凤剑+5，静态代表却是 25139）。
        """
        from native946_jueshi import receive
        self._become_role(role_id=201, race=2)  # 媚灵狐
        self.assertEqual(int(j._material_artifact_type('25187')), 25139)
        with self.p.transaction() as db:
            grant(db, self.p.cid, '25155', 5, to_bag=True)  # 龙凤剑+5，媚灵狐组
        reply = receive(self.game, 2537, MessageReader(b'\x00\xe9\x09' + number(25187)))
        self.assertEqual(reply[3:], number(25187) + number(25155) + number(46767)
                         + number(1) + number(30) + number(200000))

    def test_merge_page_level_three_first_cell_uses_owned_second_tier_type(self):
        """三级同样发玩家实际持有的二级 5 星神器 type，而非静态代表类型。"""
        from native946_jueshi import receive
        self._become_role(role_id=201, race=2)
        self.assertEqual(int(j._material_artifact_type('20910')), 25187)
        with self.p.transaction() as db:
            grant(db, self.p.cid, '25203', 5, to_bag=True)  # 飞花葬+5，媚灵狐组
        reply3 = receive(self.game, 2537, MessageReader(b'\x00\xe9\x09' + number(20910)))
        self.assertEqual(reply3[3:], number(20910) + number(25203) + number(46767)
                         + number(1) + number(40) + number(400000))

    def test_merge_page_first_cell_artifact_end_to_end_settles(self):
        """按 2528 第一格选中的实例 id 发 2536，二/三级都能真正合成结算。"""
        from native946_jueshi import receive
        self._become_role(role_id=201, race=2)
        with self.p.transaction() as db:
            mat2 = grant(db, self.p.cid, '25155', 5, to_bag=True)
        self._add('46767', 30)
        self._cash(200000)
        reply = receive(self.game, 2536,
                        MessageReader(b'\x00\xe8\x09' + number(25187) + number(mat2)))
        self.assertTrue(any(int.from_bytes(b[1:3], 'little') == 2528
                            for b in reply if isinstance(b, bytes)))
        with self.p.transaction(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (mat2,)).fetchone())
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE character_id=? AND type=?',
                                            (self.p.cid, 25187)).fetchone())

    def test_compose_level_two_requires_five_star_previous_artifact(self):
        """二/三级必须选前一级 5 星神器：未选、星级不足、等级不符、角色不符均不扣任何东西。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            low = grant(db, self.p.cid, self.tier1, 4)
        self._add('46767', 30)
        self._cash(200000)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, self.kind)
        self.assertIn('5星', str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, self.kind, weapon2_id=low)
        self.assertIn('5星', str(caught.exception))
        self.assertEqual(self._count('46767'), 30)
        self.assertEqual(self._gold(), 200000)
        with self.p.transaction() as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (low,)).fetchone())
        # 三级用一级神器同样拒绝
        with self.p.transaction() as db:
            five = grant(db, self.p.cid, self.tier1, 5)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, '20906', weapon2_id=five)
        self.assertIn('2级', str(caught.exception))
        self.assertEqual(self._count('46767'), 30)
        self.assertEqual(self._gold(), 200000)

    def test_compose_level_two_rejects_wrong_role_artifact(self):
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            other = grant(db, self.p.cid, '25157', 5)   # 龙凤剑，其他角色组
        self._add('46767', 30)
        self._cash(200000)
        with self.assertRaises(ValueError) as caught:
            with self.p.transaction() as db:
                compose(db, self.p.cid, self.kind, weapon2_id=other)
        self.assertIn('角色', str(caught.exception))
        self.assertEqual(self._count('46767'), 30)
        self.assertEqual(self._gold(), 200000)
        with self.p.transaction() as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (other,)).fetchone())

    def test_compose_level_two_does_not_consume_cast_stone(self):
        """二级新配方不再要铸灵神石：手里只有四象灵魄和现金也能合成，原有铸灵神石不动。"""
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            mat = grant(db, self.p.cid, self.tier1, 5)
        self._add('46199', 5)
        self._add('46767', 30)
        self._cash(200000)
        with self.p.transaction() as db:
            iid = compose(db, self.p.cid, self.kind, weapon2_id=mat)
        self.assertEqual(self._count('46199'), 5)
        self.assertEqual(self._count('46767'), 0)
        self.assertEqual(self._gold(), 0)
        with self.p.transaction(write=False) as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (iid,)).fetchone())

    def test_mainskill_active_query_and_activation_refresh_panels(self):
        """4828：0 打开选择页回 4826；选中技能号后改 active_slot 并回 4826+2529+2530。"""
        from native946_jueshi import ensure_skills, receive, skill_rows, MAIN_ACTIVE_UI
        from native946_codec import message_id
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
            ensure_skills(db, self.p.cid, iid, 2)
            rows = skill_rows(db, iid)
            target = next(row for row in rows if int(row['slot']) == 1)
            skill_id, name = int(target['skill_id']), target['name']
        reply = receive(self.game, 4828, MessageReader(number(0)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        self.assertEqual(int.from_bytes(bodies[0][1:3], 'little'), MAIN_ACTIVE_UI)
        self.assertTrue(bodies[0][3:].startswith(number(rows[0]['skill_id'])))
        reply = receive(self.game, 4828, MessageReader(number(skill_id)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        mids = [int.from_bytes(p[1:3], 'little') for p in bodies]
        self.assertIn(4826, mids)
        self.assertIn(2529, mids)
        self.assertIn(2530, mids)
        choose = next(p for p, mid in zip(bodies, mids) if mid == 4826)
        self.assertTrue(choose[3:].startswith(number(skill_id)))
        ui = next(p for p, mid in zip(bodies, mids) if mid == 2530)
        self.assertTrue(ui[3:].startswith(number(iid) + number(skill_id)))
        self.assertIn(J_string(name), ui)
        with self.p.transaction(write=False) as db:
            state = db.execute('SELECT active_slot FROM native_jueshi_state WHERE item_id=?',
                               (iid,)).fetchone()
        self.assertEqual(int(state['active_slot']), 1)

    def test_skill_list_middle_slot_follows_active_skill(self):
        """第 1 格一级固有(slot 0)、第 3 格三级固有(slot 2)固定；中间第 2 格跟随当前
        激活技能 active_slot 更换图标/名称/效果（用户 2026-12-22 确认：1、3 固定不能更换，
        2 中间可更换，且第 2 格图标要跟随激活技能）。
        打造的培元技能排在 slot>=3；激活 slot 3 时中间格应显示该培元技能（2051），
        激活固定槽(0/2)时中间格回退到二级技能位，避免与第 1/3 格重复。
        """
        from native946_jueshi import _skill_list_packet
        from native946_codec import number
        rows = [dict(slot=0, skill_id=2027, grade=20),
                dict(slot=1, skill_id=2041, grade=20),
                dict(slot=2, skill_id=2068, grade=20),
                dict(slot=3, skill_id=2051, grade=20)]
        def rd(buf, off):
            head = buf[off]; off += 1
            width = head >> 1
            return int.from_bytes(buf[off:off + width], 'little'), off + width
        def decode(slot):
            packet = _skill_list_packet(629, rows, 20, slot)
            rest = packet[3 + len(number(629)):]
            ids, off = [], 0
            for _ in range(3):
                value, off = rd(rest, off)
                ids.append(value)
            maxes = []
            for _ in range(3):
                value, off = rd(rest, off)
                maxes.append(value)
            grades = []
            for _ in range(3):
                value, off = rd(rest, off)
                grades.append(value)
            statuses = list(rest[off:off + 3])
            self.assertEqual(maxes, [20, 20, 20])
            self.assertEqual(grades, [20, 20, 20])
            self.assertEqual(statuses, [2, 2, 2])
            self.assertEqual(off + 3, len(rest))
            return ids
        # 激活打造的培元技能 slot 3：中间格跟随显示 2051，第 1/3 格仍固定 2027/2068
        self.assertEqual(decode(3), [2027, 2051, 2068])
        # 激活二级固本 slot 1：中间格显示 2041
        self.assertEqual(decode(1), [2027, 2041, 2068])
        # 激活固定槽(0/2)：中间格回退到二级技能位 2041，第 1/3 格不变
        self.assertEqual(decode(0), [2027, 2041, 2068])
        self.assertEqual(decode(2), [2027, 2041, 2068])

    def test_active_skill_effect_matches_middle_slot_icon(self):
        """激活的技能效果（active_skill → 战斗快照 role_jueshi）与 2529 中间格图标同源，
        均为 active_slot 对应技能：激活 slot 3 的培元技能 2051 后，战斗生效的也是 2051，
        中间格图标也显示 2051，不是旧的二级固本。
        """
        from native946_codec import number
        from native946_jueshi import (active_skill, _skill_list_packet, ensure_skills,
                                      set_active_skill, skill_rows, _state)
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, '20901', 5)  # 三级神器，grant 默认装到装备页 23 槽
            ensure_skills(db, self.p.cid, iid, 5)
            # 模拟打造的培元技能排在 slot 3（与实机 cid3 item629 一致）
            db.execute('INSERT INTO native_jueshi_skills'
                       '(item_id,character_id,slot,skill_id,name,grade,exp,crafted) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (iid, self.p.cid, 3, 2051, '怒发冲冠·培元', 20, 0, 1))
            set_active_skill(db, self.p.cid, iid, 2051)
            eff = active_skill(db, self.p.cid)
            rows = skill_rows(db, iid)
            slot = int(_state(db, iid, self.p.cid)['active_slot'])
        packet = _skill_list_packet(iid, rows, 20, slot)
        rest = packet[3 + len(number(iid)):]
        def rd(buf, off):
            head = buf[off]; off += 1
            width = head >> 1
            return int.from_bytes(buf[off:off + width], 'little'), off + width
        ids = []
        off = 0
        for _ in range(3):
            value, off = rd(rest, off)
            ids.append(value)
        self.assertEqual(slot, 3)
        self.assertEqual(eff['skill'], 2051)
        self.assertEqual(ids[1], eff['skill'], '2529 中间格图标应跟随激活技能')

    def test_skill_target_reads_bag_only_and_ignores_warehouse(self):
        """神器技能只读玩家背包里符合的神器，存在仓库（STORAGE_PAGE=20）的不读取。"""
        from native946_jueshi import _skill_target, ensure_skills, receive
        from native946_npc_services import STORAGE_PAGE
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            bag_id = grant(db, self.p.cid, self.tier1, 1, to_bag=True)
            ensure_skills(db, self.p.cid, bag_id, 1)
            wh_id = grant(db, self.p.cid, self.tier1, 5)
            db.execute('UPDATE inventory SET page=?,slot=1 WHERE id=?', (STORAGE_PAGE, wh_id))
        with self.p.transaction(write=False) as db:
            self.assertEqual(_skill_target(db, self.p.cid), bag_id)
        # 仓库神器即使进阶更高，2541 技能查询也必须拒绝
        with self.assertRaises(ValueError):
            receive(self.game, 2541, MessageReader(number(wh_id) + number(2027)))
        # 只有仓库神器、背包无神器时，2540 返回空 2529 并提示，不读仓库
        with self.p.transaction() as db:
            db.execute('UPDATE inventory SET page=?,slot=2 WHERE id=?', (STORAGE_PAGE, bag_id))
        reply = receive(self.game, 2540, MessageReader(b'\x00\xec\x09'))
        packets = [body for body in reply if isinstance(body, bytes)]
        skill_list = next(body for body in packets
                          if int.from_bytes(body[1:3], 'little') == 2529)
        self.assertEqual(skill_list[3:3 + len(number(0))], number(0))
        self.assertIn('背包里没有绝世神器'.encode('gb18030'), b''.join(packets))

    def test_weapon_list_and_upgrade_entries_ignore_warehouse(self):
        """诉求1/3：进阶列表 2535 与进阶查询/执行 2543/2542 不读仓库神器。"""
        from native946_jueshi import receive
        from native946_npc_services import STORAGE_PAGE
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            bag_id = grant(db, self.p.cid, self.tier1, 1, to_bag=True)
            wh_id = grant(db, self.p.cid, self.tier1, 1)
            db.execute('UPDATE inventory SET page=?,slot=1 WHERE id=?', (STORAGE_PAGE, wh_id))
        # 2535 进阶列表只列背包页 bag_id，不含仓库 wh_id
        reply = receive(self.game, 2535, MessageReader(b'\x00\xe7\x09'))
        self.assertEqual(int.from_bytes(reply[1:3], 'little'), 2527)
        self.assertEqual(reply[3:], b'\x01' + number(bag_id))
        # 2543 进阶查询、2542 进阶执行对仓库神器一律拒绝
        with self.assertRaises(ValueError):
            receive(self.game, 2543, MessageReader(b'\x00\xef\x09' + number(wh_id)))
        with self.assertRaises(ValueError):
            receive(self.game, 2542, MessageReader(b'\x00\xee\x09' + number(wh_id)))

    def test_checkup_dissolve_transform_reject_warehouse(self):
        """诉求3：鉴定/分解/转换入口一律不读仓库神器。"""
        from native946_jueshi import receive
        from native946_npc_services import STORAGE_PAGE
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            wh_id = grant(db, self.p.cid, self.kind, 1)
            db.execute('UPDATE inventory SET page=?,slot=1 WHERE id=?', (STORAGE_PAGE, wh_id))
        with self.assertRaises(ValueError):
            receive(self.game, 2547, MessageReader(b'\x00\xeb\x09' + number(wh_id)))
        with self.assertRaises(ValueError):
            receive(self.game, 2546, MessageReader(b'\x00\xea\x09' + number(wh_id)))
        with self.assertRaises(ValueError):
            receive(self.game, 3824, MessageReader(b'\x00\xf0\x0e' + number(0) + number(wh_id)))
        with self.assertRaises(ValueError):
            receive(self.game, 3820, MessageReader(b'\x00\xec\x0e' + number(0) + number(wh_id)))
        with self.assertRaises(ValueError):
            receive(self.game, 2532, MessageReader(b'\x00\xe4\x09' + number(wh_id) + number(0)))
        with self.assertRaises(ValueError):
            receive(self.game, 2533, MessageReader(b'\x00\xe5\x09' + number(wh_id) + b'\x00'))

    def test_skill_target_skips_unskilled_equipped_slot_for_bag_artifact(self):
        """诉求2：当前装备页 23 槽是 advance=0 无技能神器时，技能页应读背包里已领悟技能的神器。"""
        from native946_jueshi import _skill_target, ensure_skills, receive, skill_view
        from native946_inventory import active_page
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            # 装备页 1 的 23 槽放一件 advance=0 的无技能神器
            unskilled = grant(db, self.p.cid, self.tier1, 0)
            db.execute('UPDATE native_inventory_state SET equipment_page=1 WHERE character_id=?',
                       (self.p.cid,))
            # 背包里放一件 advance=1 已领悟技能的神器
            bag_id = grant(db, self.p.cid, self.tier1, 1, to_bag=True)
            ensure_skills(db, self.p.cid, bag_id, 1)
            self.assertEqual(active_page(db, self.p.cid), 1)
            self.assertEqual(_skill_target(db, self.p.cid), bag_id)
            self.assertTrue(skill_view(db, self.p.cid, bag_id)['rows'])
        reply = receive(self.game, 2540, MessageReader(b'\x00\xec\x09'))
        packets = [body for body in reply if isinstance(body, bytes)]
        skill_list = next(body for body in packets
                          if int.from_bytes(body[1:3], 'little') == 2529)
        self.assertTrue(skill_list[3:].startswith(number(bag_id)))

    def test_mainskill_make_query_and_craft_with_48044(self):
        """4829：0 打开打造面板回 4827；带 48044 秘籍打造主技能（1708 打破顽空）后刷新。"""
        from native946_jueshi import ensure_skills, receive, skill_rows, MAIN_MAKE_UI
        self._become_role(role_id=212)
        with self.p.transaction() as db:
            iid = grant(db, self.p.cid, self.kind, 2)
            ensure_skills(db, self.p.cid, iid, 2)
        self._add('48044', 1)
        reply = receive(self.game, 4829, MessageReader(number(0)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        self.assertEqual(int.from_bytes(bodies[0][1:3], 'little'), MAIN_MAKE_UI)
        self.assertEqual(self._count('48044'), 1)
        reply = receive(self.game, 4829, MessageReader(number(48044)))
        bodies = [p for p in reply if isinstance(p, bytes) and len(p) >= 3]
        mids = [int.from_bytes(p[1:3], 'little') for p in bodies]
        self.assertIn(4827, mids)
        self.assertIn(2529, mids)
        self.assertIn(2530, mids)
        make = next(p for p, mid in zip(bodies, mids) if mid == 4827)
        self.assertIn(number(1708), make[3:])
        self.assertEqual(self._count('48044'), 0)
        with self.p.transaction(write=False) as db:
            rows = skill_rows(db, iid)
        main = next(row for row in rows if int(row['slot']) == 0)
        self.assertEqual((int(main['skill_id']), main['name']), (1708, '打破顽空·无相'))


class JueshiTooltipTests(unittest.TestCase):
    """绝世神器 tooltip 按官服春秋戟截图 1:1 的顺序与字体配色。"""

    def _instance(self, advance=0, appraisal=None):
        from native946_equipment import description, profile_requirements
        prof = j.profile(self.kind, advance)
        need = profile_requirements(prof)
        if appraisal:
            need['鉴定属性'] = appraisal
        return dict(grade=prof['grade'], durability=prof['durability'],
                    requirements=need, properties=j.stats(self.kind, advance))

    kind = '25229'  # 春秋戟（1 级）

    def test_meta_white_extra_need_and_no_durability(self):
        from native946_equipment import description
        level = profile(self.kind, 0)['level']
        out = description(self._instance())
        lines = out.split('#r')
        self.assertEqual(lines[0], '#W【等级】1')
        self.assertEqual(lines[1], '#W【额外需求】飞升')
        self.assertEqual(lines[2], f'#W【等级需求】{level}')
        # 绝世神器不显示【耐久】行，飞升不并入【等级需求】。
        self.assertNotIn('【耐久】', out)
        self.assertNotIn(f'飞升{level}', out)

    def test_basic_attributes_are_yellow_section(self):
        from native946_equipment import description
        out = description(self._instance())
        self.assertIn('#Y【基本属性】#n', out)
        self.assertIn('#Y狂暴几率+3%#n', out)   # 春秋戟基础属性，整数百分比
        self.assertIn('#Y命中+40#n', out)
        self.assertTrue(out.index('#Y【基本属性】#n') < out.index('#Y狂暴几率'))

    def test_appraisal_attributes_are_green_section(self):
        from native946_equipment import description
        out = description(self._instance(appraisal={'抗中毒': 4, '最大气血': 306, '加强混乱': 3}))
        self.assertIn('#G【鉴定属性】#n', out)
        self.assertIn('#G抗中毒+4#n', out)       # 官服原名，不映射为「抗中毒几率」
        self.assertIn('#G最大气血+306#n', out)
        self.assertIn('#G加强混乱+3#n', out)     # 整数，不套用 PERCENT 的 +3.0%
        self.assertTrue(out.index('#Y【基本属性】#n') < out.index('#G【鉴定属性】#n'))

    def test_integer_percent_for_jueshi(self):
        from native946_equipment import description
        out = description(self._instance(appraisal={'狂暴几率': 3}))
        self.assertIn('#Y狂暴几率+3%#n', out)
        self.assertNotIn('+3.0%', out)


if __name__ == '__main__':
    unittest.main()
