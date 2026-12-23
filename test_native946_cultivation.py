import unittest
from unittest.mock import patch

from native946_characters import scene_actor_packet
from native946_campaign import TRIALS, VERSION
from native946_codec import SCHEMAS, number, packet
from native946_cosmetics import Cosmetics
from native946_cultivation import LAO_JUN, MENG_PO, YU_RONG_WANG
from native946_game_login import NativeGameLogin, message_id
from native946_gameplay import FIGHTER_TYPES, NativeGameplay
from native946_login import MessageReader, string_field
from native946_party import packets
from native946_sessions import LEASES
import test_native946_npcs as fixtures


def read_record(reader, schema):
    fields = {}
    for name, field in SCHEMAS[schema]:
        if field == 'number':
            fields[name] = reader.integer()
        elif field == 'string':
            fields[name] = reader.string().decode('gb18030')
        else:
            fields[name] = int.from_bytes(reader.take(1 if field == 'byte' else 2), 'little')
    return fields


def find_actor(replies, cid, kind='oci_player'):
    ident = message_id(1590 if kind == 'oci_player' else 1592)
    for reply in packets(replies):
        if reply.startswith(ident):
            reader = MessageReader(reply[3:])
            actor = read_record(reader, kind)
            reader.finish()
            if actor['id'] == cid:
                return actor
    raise AssertionError('Missing native scene actor')


class CultivationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.NpcGameplayTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.game = self.fixture.game
        self.progress = self.game.progression
        self.cid = self.progress.cid

    def stage(self):
        state = self.progress.snapshot()
        return tuple(state[key] for key in ('rebirth', 'ascension', 'sanctification'))

    def level(self, value):
        with self.progress.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (value, self.cid))

    def open(self, location):
        self.fixture.approach(*location)
        reply = self.fixture.login.receive(packet(1034, ['number'], [location[1]]))
        if any(isinstance(a, dict) and a.get('op') in ('accept', 'trial_guide') for a in self.game.dialog_actions):
            service = next(i for i, a in enumerate(self.game.dialog_actions, 1)
                           if isinstance(a, dict) and a.get('op') == 'service')
            return self.choose(location, service)
        return reply

    def choose(self, location, op):
        return self.fixture.login.receive(packet(1032, ['byte', 'number'], [op, location[1]]))

    def test_rebirth_resets_practice_and_sends_the_new_learning_cap(self):
        from native946_campaign import Campaign
        from native946_progression import DATA, Progression
        from native946_school import SCHOOL_SKILLS, add_contribution

        master = (2361, 6311)
        skill = 6100

        def select(location, op):
            index = next(i for i, action in enumerate(self.game.dialog_actions, 1)
                         if isinstance(action, dict) and action.get('op') == op)
            return packets(self.choose(location, index))

        self.level(100)
        self.open(master)
        select(master, 'join')
        self.progress.shortcut(2, skill)
        with self.progress.transaction() as db:
            db.executemany('INSERT INTO learned_skills VALUES(?,?,0)', ((self.cid, 6036), (self.cid, 6127)))
            db.execute('UPDATE characters SET gold=1000 WHERE id=?', (self.cid,))

        for chapter, level, stage, cap in (('912101', 100, 1, 15000), ('912201', 120, 2, 20000)):
            with self.subTest(chapter=chapter):
                self.level(level)
                final = len(TRIALS[chapter]['nodes']) - 1
                with self.progress.transaction() as db:
                    self.progress._learn_level_spells(db)
                    db.execute("INSERT INTO native_campaign_runs VALUES(?,?,?,'active',?,0)",
                               (self.cid, chapter, final, VERSION))
                    db.execute('UPDATE learned_skills SET rank=? WHERE character_id=?', (cap - 5000, self.cid))
                    add_contribution(db, self.cid, 50)
                before = self.progress.snapshot()
                self.open(MENG_PO)
                reply = select(MENG_PO, 'complete')
                self.assertIn(packet(695, ['number', 'number'], [int(DATA['attributes']['Rei']), stage]), reply)
                raw = next(value for value in reply if value.startswith(message_id(699)))
                reader = MessageReader(raw[3:])
                reader.integer()
                for _ in range(reader.take(1)[0]):
                    read_record(reader, 'fly_stunt_info')
                skills = {row['skill_id']: row['practice']
                          for row in (read_record(reader, 'hero_skill_info') for _ in range(reader.take(1)[0]))}
                self.assertIn(skill, skills)
                self.assertEqual(set(skills.values()), {0})
                saved = Progression(self.fixture.path, 'npc_owner', self.cid).snapshot()
                self.assertEqual(saved['skills'], dict.fromkeys(before['skills'], 0))
                self.assertEqual(saved['shortcuts'], before['shortcuts'])

                self.open(master)
                raw = next(value for value in select(master, 'learn') if value.startswith(message_id(701)))
                reader = MessageReader(raw[3:])
                rows = [read_record(reader, 'learn_skill_info') for _ in range(reader.take(1)[0])]
                self.assertEqual(len(rows), 16)
                self.assertEqual({row['skill_id'] for row in rows}, (saved['skills'].keys() & SCHOOL_SKILLS) - {6036})
                self.assertEqual({(row['cur_value'], row['max_value']) for row in rows}, {(0, cap)})
                cross_school = next(row for row in rows if row['skill_id'] == 6111)
                self.assertEqual((cross_school['next_money'], cross_school['next_contribute']), (25, 5))
                self.fixture.login.receive(packet(749, ['number', 'number'], [skill, 1]))
                gold = self.progress.snapshot()['gold']
                reply = packets(self.fixture.login.receive(packet(749, ['number', 'number'], [6111, 10])))
                self.assertTrue(any(value.startswith(message_id(701)) for value in reply))
                learned = Progression(self.fixture.path, 'npc_owner', self.cid).snapshot()
                self.assertEqual((learned['skills'][6111], learned['gold']), (10, gold - 250))
                self.assertFalse(Campaign(self.game).advance(chapter, final))
                self.assertEqual(self.progress.snapshot()['skills'][skill], 1)

    def test_npc_advancement_updates_actor_observers_and_character_select(self):
        self.assertEqual(self.stage(), (0, 0, 0))
        self.level(99)
        self.open(MENG_PO)
        self.assertFalse(any(isinstance(a, dict) and a.get('kind') == 'cultivation'
                             for a in self.game.dialog_actions))
        # stage 是库里存的（转生, 飞升, 封圣），wire 是下发的档位：
        # feng 按 0 普通 / 1 飞升 / 2 封圣 折算，所以飞升一步是 (2,1,1)、封圣一步是 (2,1,2)。
        for location, level, chapter, stage, wire, halo, new_level, resistance in (
            (MENG_PO, 100, '912101', (1, 0, 0), (1, 0, 0), 0, 30, 30),
            (MENG_PO, 120, '912201', (2, 0, 0), (2, 0, 0), 0, 45, 46),
            (LAO_JUN, 140, '111321', (2, 1, 0), (2, 1, 1), 100, 120, 65),
            (YU_RONG_WANG, 165, '222400', (2, 1, 1), (2, 1, 2), 101, 165, 45),
        ):
            with self.subTest(chapter=chapter):
                self.level(level)
                final = len(TRIALS[chapter]['nodes']) - 1
                with self.progress.transaction() as db:
                    db.execute('INSERT INTO native_campaign_runs VALUES(?,?,?,\'active\',?,0)', (self.cid, chapter, final, VERSION))
                    db.execute('UPDATE characters SET experience=1234 WHERE id=?', (self.cid,))
                    db.execute('UPDATE progression SET cor=?,mag=?,strength=?,speed=?,points=? WHERE character_id=?',
                               (level, level, level, level, level * 4 + 20, self.cid))
                self.open(location)
                if chapter == '912101':
                    row = self.fixture.characters.create('npc_owner', '修行观测', 702)
                    row.update({key: self.game.character[key] for key in ('map_id', 'x', 'y')})
                    viewer = NativeGameplay(row, self.fixture.characters, lambda: ())
                else:
                    viewer.character.update({key: self.game.character[key] for key in ('map_id', 'x', 'y')})
                self.game.party_service.drain(viewer)
                index = next(i for i, item in enumerate(self.game.dialog_actions, 1)
                             if item.get('kind') == 'campaign' and item.get('op') == 'complete')
                before = self.progress.snapshot()
                reply = packets(self.choose(location, index))
                spawn = next(i for i, value in enumerate(reply) if value.startswith(message_id(1590)))
                self.assertEqual(reply[spawn - 1], packet(1604, ['number'], [self.cid]))
                self.assertEqual(reply[spawn + 1], packet(1585, ['number', 'number'], [self.cid, self.cid]))
                actor = find_actor(reply, self.cid)
                self.assertEqual((actor['rei'], actor['fly'], actor['feng'], actor['halo']), (*wire, halo))
                received = self.game.party_service.drain(viewer)
                self.assertEqual(received[0], packet(1604, ['number'], [self.cid]))
                peer = find_actor(received, self.cid)
                self.assertEqual((peer['rei'], peer['fly'], peer['feng'], peer['halo']), (*wire, halo))
                after = self.progress.snapshot()
                self.assertEqual(self.stage(), stage)
                self.assertEqual((after['level'], after['points']), (new_level, new_level * 4 + 80))
                self.assertEqual(after['experience'], 1000 + (1234 if chapter == '222400' else 0))
                self.assertEqual(after['cultivation_state']['earned_points'] - before['cultivation_state']['earned_points'], resistance)
                self.choose(location, index)
                self.assertEqual(self.stage(), stage)

        service = self.game.party_service
        service.detach_port(self.fixture.login.source_port)
        self.assertEqual(service.drain(viewer), (packet(1604, ['number'], [self.cid]),))
        service.detach_port(self.fixture.login.source_port)
        self.assertEqual(service.drain(viewer), ())
        LEASES.release_port(self.fixture.path,self.fixture.login.source_port)
        login = NativeGameLogin(544, None, number, None, self.fixture.characters)
        login.username = 'npc_owner'
        self.addCleanup(lambda: LEASES.release_port(self.fixture.path,544))
        restored = find_actor(login.enter_world(self.cid), self.cid)
        self.assertEqual((restored['rei'], restored['fly'], restored['feng'], restored['halo']), (2, 1, 2, 101))
        self.assertEqual(find_actor(service.drain(viewer), self.cid), restored)
        reader = MessageReader(login.account_packets()[1][3:])
        rows = [read_record(reader, 'player_info') for _ in range(reader.take(1)[0])]
        self.assertEqual((rows[0]['rei'], rows[0]['fly'], rows[0]['feng']), (2, 1, 2))
        rider = dict(login.current_character, appearance=dict(login.current_character['appearance'], mount_shape=2018))
        mounted = find_actor(scene_actor_packet(rider), self.cid, 'oci_rider')
        self.assertEqual((mounted['rei'], mounted['fly'], mounted['feng'], mounted['rhalo']), (2, 1, 2, 101))
        for value in login.gameplay.begin_battle():
            if not value.startswith(message_id(2147)):
                continue
            reader = MessageReader(value[3:])
            if reader.integer() != self.cid:
                continue
            for kind in FIGHTER_TYPES[1:17]:
                if kind == 'number':
                    reader.integer()
                elif kind == 'string':
                    reader.string()
                else:
                    reader.take(3 if isinstance(kind, tuple) else 1)
            self.assertEqual(reader.take(1), bytes([101]))
            break
        else:
            self.fail('Missing native battle actor')

    def test_jing_upgrade_refreshes_scene_and_team_without_losing_speed(self):
        from native946_fashion_shop import FashionShop
        from native946_level_exp import jing_step_cost
        from native946_mall_uses import MallUses
        from native946_premium_items import PILL_RUN_SPEED, SPEED_KEY
        from native946_role_systems import RULES, save
        from native946_storage import StorageBusy

        self.level(184)
        # 化境按天推进：老存档 level=1 折成 1境10天，升到 2境1天消耗第 11 天的经验。
        cost = jing_step_cost(10)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.cid,))
            db.execute('UPDATE characters SET experience=? WHERE id=?', (cost, self.cid))
            MallUses(self.game).grant(db, SPEED_KEY, 56659, 1)
        failed = self.fixture.login.receive(message_id(2551))
        self.assertTrue(failed.startswith(message_id(98)))
        self.assertEqual(self.progress.snapshot()['experience'], cost)
        self.level(185)
        blocked = self.fixture.login.receive(message_id(2551))
        self.assertIn('请先在幽冥地府找地藏王完成化境·五蕴'.encode('gb18030'),blocked)
        self.assertEqual(self.progress.snapshot()['experience'], cost)
        with self.progress.transaction() as db:
            save(db,self.cid,'jing',dict(level=1,exp=0))
        self.game.sync_progression()
        row = self.fixture.characters.create('npc_owner', '化境观测', 702)
        viewer = NativeGameplay(row, self.fixture.characters, lambda: ())
        service = self.game.party_service
        self.fixture.login.receive(packet(2039, ['number'], [row['id']]))
        viewer.receive(2038, MessageReader(number(self.cid)))
        self.assertEqual(self.game.character['run_speed'], PILL_RUN_SPEED)
        self.assertEqual(viewer.character['run_speed'], PILL_RUN_SPEED)
        row = self.fixture.characters.create('npc_owner', '远处观测', 702)
        row['x'] = self.game.character['x'] - 120
        distant = NativeGameplay(row, self.fixture.characters, lambda: ())
        service.reconnect_packets(self.game)
        self.assertEqual(find_actor(service.drain(distant), self.cid)['jing'], 1)
        service.drain(viewer)

        frame_packets = FashionShop.frame_packets
        with patch.object(FashionShop, 'frame_packets', autospec=True) as render:
            render.side_effect = [StorageBusy('fixture read contention'),
                                  frame_packets(FashionShop(self.game))]
            reply = self.fixture.login.receive(message_id(2551))
            self.assertEqual(render.call_count, 2)
        self.assertTrue(any(value.startswith(message_id(2548)) for value in reply))
        shown_to_peer = service.drain(viewer)
        for values in (reply, shown_to_peer, service.drain(distant)):
            actor = find_actor(values, self.cid)
            self.assertEqual(values.count(packet(1604, ['number'], [self.cid])), 1)
            self.assertEqual((actor['jing'], actor['halo'], actor['run_speed']), (2, 101, PILL_RUN_SPEED))
        panel = next(value for value in shown_to_peer if value.startswith(message_id(3228)))
        reader = MessageReader(panel[3:])
        reader.integer()
        reader.string()
        team = {row['id']: row for row in (read_record(reader, 'team_player_info')
                                          for _ in range(reader.take(1)[0]))}
        # 场景里的 1604 用「境数」（上面 actor['jing']==2，客户端拿它选光效），
        # 队伍面板 3228 用的是「化境天数」：客户端 get_jing_str 按天数折成「X境Y天」。
        # 1境10天升一天后是 2境1天 = 11 天，与人物属性面板（2548 也发天数）一致。
        self.assertEqual(team[self.cid]['jing'], 11)
        self.assertEqual(self.progress.snapshot()['experience'], 0)
        failed = self.fixture.login.receive(message_id(2551))
        self.assertTrue(failed.startswith(message_id(98)))
        self.assertEqual(service.drain(viewer), ())
        self.assertEqual(service.drain(distant), ())

    def test_team_panel_carries_huajing_days_for_a_fifteen_level_character(self):
        """队伍面板 3228 的 Jing 必须发「天数」，15 境 = 150 天 = 拾伍境拾天。

        发境数（15）会被客户端 get_jing_str 当成 15 天，折成「壹境伍天」，
        队伍界面和人物属性面板就一个「壹境伍天」一个「拾伍境拾天」对不上。
        """
        from native946_role_systems import RULES, save

        self.level(185)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.cid,))
            save(db, self.cid, 'jing', dict(level=RULES['jing_max_level'], exp=0,
                                            credited=RULES['jing_max_level']))
        self.game.sync_progression()
        row = self.fixture.characters.create('npc_owner', '队伍观测', 702)
        viewer = NativeGameplay(row, self.fixture.characters, lambda: ())
        service = self.game.party_service
        self.fixture.login.receive(packet(2039, ['number'], [row['id']]))
        viewer.receive(2038, MessageReader(number(self.cid)))
        service.drain(self.game)
        reply = viewer.receive(2054, MessageReader(b''))
        panel = next(value for value in (reply if isinstance(reply, tuple) else (reply,))
                     if value and value.startswith(message_id(3228)))
        reader = MessageReader(panel[3:])
        reader.integer()
        reader.string()
        team = {item['id']: item for item in (read_record(reader, 'team_player_info')
                                             for _ in range(reader.take(1)[0]))}
        days = RULES['jing_max_level'] * RULES.get('jing_days_per_level', 10)
        self.assertEqual(team[self.cid]['jing'], days)
        # 客户端 get_jing_str 把 150 天折成「拾伍境拾天」，与属性面板一致；
        # 改回发境数（15）就会被折成「壹境伍天」。
        self.assertEqual(days, 150)

    def test_jing_panel_shows_stage_unlock_hints(self):
        """2548 的 JingDesc/NextGradeDesc 两行绿字按境界里程碑递进。

        实机截图：贰境陆天当前显示「圣心秘法可研修至12级」、下一境显示
        「天机秘法可研修至220级」；叁境当前显示天机 220、下一境显示
        「人物修炼开启化境（第四境）」。之前这两位写的是上限说明和空串。
        """
        from native946_role_systems import save

        self.level(185)
        for stage, current, following in (
            (2, '圣心秘法可研修至12级', '天机秘法可研修至220级'),
            (3, '天机秘法可研修至220级', '人物修炼开启化境（第四境）'),
        ):
            with self.progress.transaction() as db:
                save(db, self.cid, 'jing', dict(level=stage, exp=0, credited=stage))
            reply = self.fixture.login.receive(message_id(2549))
            reader = MessageReader(next(p for p in packets(reply)
                                        if p.startswith(message_id(2548)))[3:])
            self.assertEqual(reader.integer(), stage * 10)
            self.assertEqual(reader.string().decode('gb18030'), current)
            self.assertEqual(reader.integer(), stage * 10 + 1)
            self.assertEqual(reader.string().decode('gb18030'), following)

    def test_jing_cap_matches_official_fifteen_levels(self):
        from native946_level_exp import jing_step_cost
        from native946_role_systems import RULES, save, state

        self.level(185)
        self.assertEqual((RULES['jing_max_level'], RULES['jing_point_per_level'],
                          RULES['jing_resist_per_level']), (15, 100, 30))
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.cid,))
            db.execute('UPDATE characters SET experience=? WHERE id=?',
                       (jing_step_cost(140), self.cid))
            save(db, self.cid, 'jing', dict(level=14, exp=0, credited=14))
        reply = self.fixture.login.receive(message_id(2551))
        panel = next(value for value in packets(reply) if value.startswith(message_id(2548)))
        reader = MessageReader(panel[3:])
        # 14境10天升一天是 15境1天 = 141 天，境数到 15 即封顶。
        self.assertEqual(reader.integer(), 141)
        with self.progress.transaction() as db:
            jing = state(db, self.cid, 'jing')
            self.assertEqual((jing['level'], jing['days']), (15, 141))
            # 化境改成按天发点：每天 8~10 点人物属性、1~3 点抗性，记在 attrs/resists 上。
            self.assertEqual(jing['awarded'], 141)
            total = sum(jing['attrs'].values())
            self.assertGreaterEqual(total, 141 * 8)
            self.assertLessEqual(total, 141 * 10)
            earned = db.execute('SELECT earned_points FROM cultivation_state '
                                'WHERE character_id=?', (self.cid,)).fetchone()[0]
            # 化境抗性点都记成已获得点数，修炼面板的可分配抗性不会出现负数。
            self.assertGreaterEqual(earned, sum(jing['resists'].values()))
            db.execute('UPDATE characters SET experience=? WHERE id=?',
                       (jing_step_cost(149), self.cid))
            save(db, self.cid, 'jing', dict(level=15, days=150, exp=0, credited=15))
        capped = self.fixture.login.receive(message_id(2551))
        self.assertIn('化境已达最高境（15境10天）'.encode('gb18030'), capped)

    def test_jing_legacy_save_tops_up_attribute_points(self):
        # 老存档只记了境数、没有记账标记：进面板时按 8~10 点/天把化境属性补到四维，
        # 同时把旧口径放在待分配池里的 100 点/境 收回来，避免同一份奖励发两遍。
        from native946_role_systems import RULES, save, state

        self.level(185)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET earned_points=0, rebirth=2, ascension=1, '
                       'sanctification=1 WHERE character_id=?', (self.cid,))
            db.execute('DELETE FROM resistance_points WHERE character_id=?', (self.cid,))
            db.execute('UPDATE progression SET points=? WHERE character_id=?',
                       (5 * RULES['jing_point_per_level'], self.cid))
            save(db, self.cid, 'jing', dict(level=5, exp=0, credited=5))
        self.fixture.login.receive(message_id(2549))
        with self.progress.transaction(write=False) as db:
            jing = state(db, self.cid, 'jing')
            pool = db.execute('SELECT points FROM progression WHERE character_id=?',
                              (self.cid,)).fetchone()[0]
        self.assertEqual(jing['awarded'], 50)
        total = sum(jing['attrs'].values())
        self.assertGreaterEqual(total, 50 * 8)
        self.assertLessEqual(total, 50 * 10)
        self.assertEqual(pool, 0, '旧口径的化境池点已按新口径重发，不再留在待分配池')

    def test_jing_panel_fields_and_unverified_actions_preserve_saved_points_and_items(self):
        from native946_role_systems import RULES, give, save

        self.level(185)
        with self.progress.transaction() as db:
            save(db, self.cid, 'jing', dict(level=RULES['jing_max_level'], exp=0,
                                            credited=RULES['jing_max_level']))
            db.execute('UPDATE characters SET experience=1000000 WHERE id=?', (self.cid,))
            db.execute('UPDATE progression SET cor=201,mag=202,strength=203,speed=204 WHERE character_id=?',
                       (self.cid,))
            db.executemany('INSERT INTO resistance_points VALUES(?,?,?)',
                           ((self.cid, 'FaintPoint', 2), (self.cid, 'DefPoint', 3)))
            give(db, self.progress, 46222)
        before = self.progress.snapshot()
        item = next(row['id'] for row in before['items'] if row['type'] == 46222)
        reply = self.fixture.login.receive(message_id(2549))
        reader = MessageReader(next(p for p in packets(reply) if p.startswith(message_id(2548)))[3:])
        self.assertEqual(reader.integer(), RULES['jing_max_level'] * RULES.get('jing_days_per_level', 10))
        reader.string()
        self.assertEqual(reader.integer(), 0)
        reader.string()
        reader.integer()
        self.assertGreater(reader.integer(), 0)  # 已封顶也照实机发下一天的经验需求
        attr_total = reader.string().decode('ascii')
        def pairs(count):
            return {reader.string().decode('gb18030'): reader.integer() for _ in range(count)}
        attrs = pairs(4)
        resist_total = reader.string().decode('ascii')
        resists = pairs(10)
        reader.finish()
        # 面板打开时会把老存档的化境点数补到四维上，之后两个入口都不该再动存档。
        before = self.progress.snapshot()
        # 总点数写成「已获得/上限」，前半=各行之和；上限=天数×每天最多发点数。
        days = RULES['jing_max_level'] * RULES.get('jing_days_per_level', 10)
        self.assertEqual(attr_total, '%d/%d' % (sum(attrs.values()), days * 10))
        self.assertEqual(resist_total.split('/')[0], str(sum(resists.values())))
        # 抗性行只发化境自己的十项，别处（DefPoint）不进面板。
        self.assertEqual(resists['FaintPoint'], 2)
        self.assertEqual(resists['AbsorbPoint'], 0)
        self.assertNotIn('DefPoint', resists)
        # 兑换入口仍未开放；直接使用道境无边只提示去面板重悟，两者都不动存档。
        for request, expected in ((message_id(2799), '暂未开放'),
                                  (packet(807, ['number', 'number'], [0, item]), '重悟')):
            reply = self.fixture.login.receive(request)
            msg_id = message_id(98)
            notice = next(p for p in packets(reply) if p.startswith(msg_id))
            self.assertIn(expected,
                          MessageReader(notice[len(msg_id):]).string().decode('gb18030'))
            self.assertEqual(self.progress.snapshot(), before)

    def test_jing_reset_consumes_item_and_rerolls_only_huajing_points(self):
        """2550：消耗1个道境无边重排化境属性/抗性，封圣 185 级前加的点不被重置。"""
        from native946_role_systems import give, save, state

        pre = dict(cor=1000, mag=900, strength=1100, speed=800)
        attrs = dict(Cor=120, Mag=110, Str=130, Spe=90)
        self.level(185)
        with self.progress.transaction() as db:
            save(db, self.cid, 'jing', dict(days=50, level=5, awarded=50, attrs=attrs,
                                            resists={'FirePoint': 20, 'WaterPoint': 15}))
            db.execute('UPDATE progression SET cor=?,mag=?,strength=?,speed=? WHERE character_id=?',
                       (pre['cor'] + attrs['Cor'], pre['mag'] + attrs['Mag'],
                        pre['strength'] + attrs['Str'], pre['speed'] + attrs['Spe'], self.cid))
            db.executemany('INSERT INTO resistance_points VALUES(?,?,?)',
                           ((self.cid, 'FirePoint', 20), (self.cid, 'WaterPoint', 15)))
        # 没有道具时一点不扣、一件不少，只提示要消耗道境无边。
        denied = self.fixture.login.receive(packet(2550, ['number'], [1]))
        self.assertIn('道境无边'.encode('gb18030'), b''.join(packets(denied)))
        with self.progress.transaction(write=False) as db:
            row = db.execute('SELECT cor,mag,strength,speed FROM progression WHERE character_id=?',
                             (self.cid,)).fetchone()
        self.assertEqual(list(row), [pre['cor'] + attrs['Cor'], pre['mag'] + attrs['Mag'],
                                     pre['strength'] + attrs['Str'], pre['speed'] + attrs['Spe']])
        with self.progress.transaction() as db:
            give(db, self.progress, 46222)
        reply = self.fixture.login.receive(packet(2550, ['number'], [1]))
        self.assertTrue(any(value.startswith(message_id(2548)) for value in packets(reply)))
        with self.progress.transaction(write=False) as db:
            jing = state(db, self.cid, 'jing')
            row = db.execute('SELECT cor,mag,strength,speed FROM progression WHERE character_id=?',
                             (self.cid,)).fetchone()
        # 化境点数总数不变，封圣前加的点一分不少。
        self.assertEqual(sum(jing['attrs'].values()), sum(attrs.values()))
        self.assertEqual([int(row[key]) - pre[key] for key in ('cor', 'mag', 'strength', 'speed')],
                         [jing['attrs'][key] for key in ('Cor', 'Mag', 'Str', 'Spe')])
        for key in ('cor', 'mag', 'strength', 'speed'):
            self.assertGreaterEqual(int(row[key]), pre[key])
        with self.progress.transaction(write=False) as db:
            left = db.execute('SELECT coalesce(sum(amount),0) FROM inventory '
                              'WHERE character_id=? AND type=46222', (self.cid,)).fetchone()[0]
        self.assertEqual(left, 0)
        # 抗性重悟同样消耗一个道具，总数不变。
        with self.progress.transaction() as db:
            give(db, self.progress, 46222)
            db.executemany('INSERT INTO resistance_points VALUES(?,?,?)',
                           ((self.cid, 'SealPoint', 9),))
        reply = self.fixture.login.receive(packet(2550, ['number'], [2]))
        self.assertTrue(any(value.startswith(message_id(2548)) for value in packets(reply)))
        with self.progress.transaction(write=False) as db:
            jing = state(db, self.cid, 'jing')
            total = db.execute('SELECT coalesce(sum(value),0) FROM resistance_points '
                               'WHERE character_id=?', (self.cid,)).fetchone()[0]
        self.assertEqual(sum(jing['resists'].values()), 35)
        self.assertEqual(total, 35 + 9, '别的玩法落在抗性上的点不受重悟影响')

    def test_attach_exposes_saved_stage_before_first_self_scene(self):
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1 WHERE character_id=?', (self.cid,))
        row = self.fixture.characters.create('npc_owner', '入场观测', 702)
        viewer = NativeGameplay(row, self.fixture.characters, lambda: ())
        service = self.game.party_service
        service.detach(self.cid)
        saved = self.fixture.characters.enter('npc_owner', self.cid)
        reloaded = NativeGameplay(saved, self.fixture.characters, lambda: ())
        actor = find_actor(service.scene_players(viewer), reloaded.character['id'])
        self.assertEqual((actor['rei'], actor['fly'], actor['halo']), (2, 1, 100))

    def test_creating_another_role_keeps_saved_stage_in_character_list(self):
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1 WHERE character_id=?', (self.cid,))
        request = message_id(913) + string_field('新建角色') + number(702) + number(0) + b'\x00'
        reply = self.fixture.login.receive(request)
        reader = MessageReader(reply[1][3:])
        rows = {row['id']: row for row in (read_record(reader, 'player_info')
                                          for _ in range(reader.take(1)[0]))}
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[self.cid]['rei'], rows[self.cid]['fly']), (2, 1))

    def test_existing_wearable_takes_priority_over_stage_aura(self):
        self.level(140)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1 WHERE character_id=?', (self.cid,))
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,55011,29,2,1)', (self.cid,))
        Cosmetics(self.game).refresh()
        self.assertEqual(self.game.character['appearance']['halo'], 2)
        with self.progress.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=? AND type=55011', (self.cid,))
        Cosmetics(self.game).refresh()
        self.assertEqual(self.game.character['appearance']['halo'], 100)

    def fighters(self, replies, mid_id):
        """按 FIGHTER_TYPES 解码 24 字段的战斗单位包。"""
        ident = message_id(mid_id)
        out = []
        for reply in packets(replies):
            if not reply.startswith(ident):
                continue
            reader = MessageReader(reply[len(ident):])
            values = []
            for field in FIGHTER_TYPES:
                if field == 'string':
                    values.append(reader.string().decode('gb18030'))
                elif field == 'byte':
                    values.append(reader.take(1)[0])
                elif isinstance(field, tuple):
                    values.append([reader.take(1)[0] for _ in range(field[2])])
                else:
                    values.append(reader.integer())
            reader.finish()
            out.append(values)
        return out

    def test_battle_fighter_sends_stage_rank_and_monsters_fall_back_to_yellow(self):
        # 客户端把第 7 个字段当转生档位、第 15~17 个字段当飞升/封圣/极境品阶，
        # 一起拼 HERO_{档}_{品阶} 取名牌颜色。非玩家单位（怪物/守护）固定走
        # NON_PLAYER_NAME_TIER（=3，HERO_3_0 在字体表里染黄），品阶保持 0，
        # 避免跟玩家同档位一起变色。
        self.level(185)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.cid,))
        Cosmetics(self.game).refresh()
        try:
            entry = self.game.begin_battle()
            fighters = self.fighters(entry, 2147)
            hero = next(f for f in fighters if f[0] == self.cid)
            self.assertEqual((hero[6], hero[14], hero[15]), (2, 1, 2))
            self.assertEqual(hero[3], self.game.character['name'])
            from native946_gameplay import NON_PLAYER_NAME_TIER
            for enemy in (f for f in fighters if f[1] != 1):
                self.assertEqual((enemy[6], enemy[14], enemy[15], enemy[16]),
                                 (NON_PLAYER_NAME_TIER, 0, 0, 0))
        finally:
            self.game.finish_battle(False)

    def test_sanctification_aura_yields_to_worn_halo(self):
        # 封圣光环（101，player_effect/封圣.tcp）只是没有穿戴光环时的默认外观。
        # 玩家换上的光环变必须能顶掉它，否则封圣角色换了光环看不到变化；
        # 徽章由 rei/feng 品阶决定，与光环槽位无关。
        self.level(185)
        with self.progress.transaction() as db:
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.cid,))
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) '
                       'VALUES(?,55011,29,2,1)', (self.cid,))
        Cosmetics(self.game).refresh()
        visual = self.game.character['appearance']
        self.assertEqual((visual['feng'], visual['halo']), (2, 2))
        with self.progress.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=? AND type=55011', (self.cid,))
        Cosmetics(self.game).refresh()
        self.assertEqual(self.game.character['appearance']['halo'], 101)


if __name__ == '__main__':
    unittest.main()
