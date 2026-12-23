"""活动日历入口层：指定 NPC、原生对话、原生条件校验与原生任务追踪。"""
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import unittest

from native946_activities import ACTIVITY_TIMEZONE
from native946_activity_entrances import (
    BY_NPC, ENTRIES, extra_npcs, giver_of, is_open, menu,
    next_open, parse_limits, requirement_failures, schedule_text, status_text, tracked,
)
from native946_codec import packet
from native946_world import world
import test_native946_tasks as task_fixtures

CALENDAR_NAMES = {
    '剿灭流寇', '比武大会', '群星会', '西梁除魔', '九重幻境', '攻山夺宝', '决战平顶山',
    '天地劫2', '联盟大战', '拯救牛魔王', '宝象国降妖', '夺镖', '烽火连城', '会猎狮驼',
    '天地劫', '一字千金', '物华天宝', '守卫临墟', '蟠桃盛会', '御前武举', '御前文举',
    '混沌密战', '云阶秘藏', '决战灵山', '神魔轶事录', '璇玑幻域',
    '天竺突围战',
}


class EntranceDataTests(unittest.TestCase):
    def test_entries_cover_the_whole_original_calendar(self):
        calendar = {name for name, row in ENTRIES.items() if not row.get('supplemental')}
        self.assertEqual(calendar, CALENDAR_NAMES)
        for name, row in ENTRIES.items():
            self.assertTrue(row['weekdays'], name)
            self.assertTrue(row['periods'], name)

    def test_all_158_static_givers_are_in_the_entrance_layer(self):
        from native946_activity_entrances import BY_NPC_NAMES

        supplemental = {name: row for name, row in ENTRIES.items()
                        if row.get('supplemental')}
        self.assertEqual(len(supplemental), 50)
        keys = {(giver['scene'], giver['npc']) for row in supplemental.values()
                for giver in row['givers']}
        self.assertEqual(len(keys), 158)
        world_keys = {(npc['scene_id'], npc['npc_id'])
                      for rows in world().npcs.values() for npc in rows.values()}
        for key in keys:
            self.assertIn(key, BY_NPC_NAMES)
            self.assertIn(key, world_keys)
            self.assertGreater(len(BY_NPC_NAMES[key]), 0)
        for name, row in supplemental.items():
            self.assertEqual(row['giver_source'], 'task_tips_static_locations', name)
            self.assertTrue(all(giver['kind'] == 'world' for giver in row['givers']), name)
            self.assertTrue(row['schedule_label'], name)
            self.assertTrue(row['content'], name)

    def test_local_givers_are_placed_at_the_coordinates_the_client_tables_give(self):
        placed = {(row['scene_id'], row['npc_id']): row for row in extra_npcs()}
        # 西梁除魔 auto_path_aim {244,11,2001}；蟠桃盛会 {640,55,2001}；攻山夺宝 {180,155,2006}
        for name, scene, x, y in (('西梁除魔', 2001, 244, 11), ('蟠桃盛会', 2001, 640, 55),
                                  ('攻山夺宝', 2006, 180, 155)):
            giver = ENTRIES[name]['givers'][0]
            self.assertEqual((giver['scene'], giver['x'], giver['y']), (scene, x, y))
            npc = world().npc(scene, giver['npc'])
            self.assertEqual((npc['x'] // 20, npc['y'] // 20), (x, y))
            self.assertEqual(placed[(scene, giver['npc'])]['name'], giver['name'] or name)

    def test_local_givers_use_latest_official_coordinates(self):
        # 以官网/百科最新公告为准：一字千金 623,31、守卫临墟 615,37、混沌密战 635,45 等。
        official = {
            '一字千金': (2001, 623, 31), '会猎狮驼': (2001, 587, 62),
            '决战平顶山': (2001, 641, 275), '决战灵山': (2001, 477, 43),
            '守卫临墟': (2001, 615, 37), '攻山夺宝': (2006, 180, 155),
            '混沌密战': (2001, 635, 45), '蟠桃盛会': (2001, 640, 55),
            '西梁除魔': (2001, 244, 11),
            '拯救牛魔王': (2001, 616, 27), '烽火连城': (2001, 580, 65),
            '天竺突围战': (2001, 614, 23),
        }
        placed = {(row['scene_id'], row['npc_id']): row for row in extra_npcs()}
        for name, (scene, x, y) in official.items():
            giver = ENTRIES[name]['givers'][0]
            self.assertEqual((giver['scene'], giver['x'], giver['y']), (scene, x, y), name)
            row = placed[(scene, giver['npc'])]
            self.assertEqual((row['x'] // 20, row['y'] // 20), (x, y), name)

    def test_local_givers_use_official_names_and_existing_shapes(self):
        official = {
            '一字千金': ('周斌', 2068), '会猎狮驼': ('薇薇', 2410),
            '决战平顶山': ('茉雨仙子', 2054), '决战灵山': ('南无弥勒尊佛', 4549),
            '守卫临墟': ('木叶', 4746), '攻山夺宝': ('飞羽幻灵', 4337),
            '混沌密战': ('白鹤仙人', 2398), '蟠桃盛会': ('流元帅', 2058),
            '西梁除魔': ('西梁女官', 4354),
            '拯救牛魔王': ('禺狨王', 4540), '烽火连城': ('孔雀明王', 4602),
            '天竺突围战': ('毗沙雪薇', 4354),
        }
        shapes = {row['shape'] for rows in world().npcs.values()
                  for row in rows.values() if row.get('shape')}
        placed = {(row['scene_id'], row['npc_id']): row for row in extra_npcs()}
        for name, (npc_name, shape) in official.items():
            giver = ENTRIES[name]['givers'][0]
            row = placed[(giver['scene'], giver['npc'])]
            self.assertEqual(row['name'], npc_name)
            self.assertEqual(row['shape'], shape)
            self.assertIn(row['shape'], shapes)

    def test_existing_activity_npcs_are_not_duplicated(self):
        for name in ('群星会', '比武大会', '御前文举', '神魔轶事录', '宝象国降妖'):
            row = ENTRIES[name]
            self.assertEqual([g['kind'] for g in row['givers']], ['world'])
        # 限时入口沿用原版 NpcType 与坐标，不再另生成替身。
        self.assertEqual(ENTRIES['九重幻境']['givers'][0]['kind'], 'timed')
        self.assertEqual(ENTRIES['云阶秘藏']['givers'][0]['kind'], 'timed')
        self.assertNotIn((2001, ENTRIES['云阶秘藏']['givers'][0]['npc']),
                         {(row['scene_id'], row['npc_id']) for row in extra_npcs()})

    def test_activity_without_coordinate_evidence_keeps_no_map_npc(self):
        # 夺镖原版没有固定领取人；活动期间由三张镖路动态刷出镖队。
        self.assertEqual(ENTRIES['夺镖']['givers'], [])
        self.assertEqual(ENTRIES['夺镖']['giver_source'], 'dynamic_squads')

    def test_screenshot_npcs_face_same_direction_as_yulin_commander(self):
        directions = world().directions(2001)
        self.assertEqual(directions[1077], 5)
        for npc_id in (8951007, 8951008, 8258):
            self.assertEqual(directions.get(npc_id), directions[1077])
        self.assertEqual((world().npc(2001, 8951007)['x'], world().npc(2001, 8951007)['y']),
                         (635 * 20, 45 * 20))
        self.assertEqual((world().npc(2001, 8951008)['x'], world().npc(2001, 8951008)['y']),
                         (640 * 20, 55 * 20))
        self.assertEqual((world().npc(2001, 8258)['x'], world().npc(2001, 8258)['y']),
                         (12900, 1060))

    def test_monday_dynamic_givers_use_changan_controller_positions(self):
        from native946_activity_entrances import BY_NPC

        self.assertEqual(BY_NPC[(2001, 6017)], '拯救牛魔王')
        self.assertEqual(BY_NPC[(2001, 7248)], '烽火连城')
        self.assertEqual(BY_NPC[(2001, 7316)], '天竺突围战')
        self.assertNotIn((2256, 6017), BY_NPC)
        expected = {
            (2001, 6017): ('禺狨王', '驱神大圣', 616, 27),
            (2001, 7248): ('孔雀明王', '烽火连城活动使者', 580, 65),
            (2001, 7316): ('毗沙雪薇', '天竺突围战发布使', 614, 23),
        }
        placed = {(row['scene_id'], row['npc_id']): row for row in extra_npcs()}
        for key, (name, title, x, y) in expected.items():
            row = placed[key]
            self.assertEqual((row['name'], row['title'], row['x'] // 20, row['y'] // 20),
                             (name, title, x, y))
            self.assertEqual((row['scene_id'], row['npc_id']), key)
        self.assertEqual(world().npc(2256, 6017)['name'], '禺狨王')
        self.assertEqual(world().npc(2041, 7777)['name'], '宝象国国师')
        self.assertEqual(ENTRIES['宝象国降妖']['weekdays'], [1, 4])


class EntranceDialogueTests(unittest.TestCase):
    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p

    def goto(self, scene):
        from native946_map import load_map

        c = self.g.character
        rev = self.f.characters.change_scene(c['owner'], c['id'], c['map_id'], scene, c['x'], c['y'],
                                            c.get('position_revision', 0))
        c.update(map_id=scene, position_revision=rev)
        self.g.grid = load_map(scene)

    def click(self, scene, npc):
        if self.g.character['map_id'] != scene:
            self.goto(scene)
        return self.g.world_npc_look(npc)

    def open_giver(self, scene, npc):
        self.assertIsNotNone(self.click(scene, npc))
        return self.g.dialog_actions

    def choose(self, op, callback):
        index = next(i for i, action in enumerate(self.g.dialog_actions, 1) if action['op'] == op)
        return self.f.login.receive(packet(1032, ['byte', 'number'], [index, callback]))

    def test_clicking_a_calendar_giver_opens_the_original_dialogue(self):
        reply = self.click(2001, 4373)
        self.assertIsNotNone(reply)
        # 群星会已接通本机战斗流程，动作改由 calendar_activity 处理；入口层活动仍为 activity_entrance。
        self.assertTrue(all(action['kind'] in ('activity_entrance', 'calendar_activity')
                            for action in self.g.dialog_actions))
        self.assertEqual([a['op'] for a in self.g.dialog_actions][:2], ['join', 'rules'])
        text = menu(self.g, dict(scene_id=2001, npc_id=4373))
        self.assertIsNotNone(text)

    def test_dialogue_shows_original_schedule_and_current_state(self):
        row = ENTRIES['群星会']
        text = schedule_text(row)
        self.assertEqual(text, '周三、周五 20:00-22:00')
        opened = datetime(2026, 12, 23, 20, 30, tzinfo=ACTIVITY_TIMEZONE)   # 周三
        closed = datetime(2026, 12, 23, 22, 30, tzinfo=ACTIVITY_TIMEZONE)
        self.assertTrue(is_open(row, opened))
        self.assertFalse(is_open(row, closed))
        self.assertIn('正在进行', status_text(row, opened))
        self.assertIn('下一次', status_text(row, closed))
        self.assertEqual(next_open(row, closed).isoweekday(), 5)

    def test_native_activity_query_lists_only_that_weekdays_controller_ids(self):
        from native946_activity_entrances import activity_query_rows

        saturday = datetime(2026, 12, 26, 16, 30, tzinfo=ACTIVITY_TIMEZONE)
        rows = activity_query_rows(saturday)
        keys = {row['key'] for row in rows}
        self.assertTrue({100151, 100241, 100201}.issubset(keys))
        self.assertNotIn(100181, keys)  # 蟠桃盛会为周日
        self.assertEqual(len(keys), len(rows))
        self.assertTrue(all(row['value'] == '' for row in rows))
        sunday = activity_query_rows(datetime(2026, 12, 27, 16, 30, tzinfo=ACTIVITY_TIMEZONE))
        self.assertIn(100181, {row['key'] for row in sunday})

    def test_join_blocked_outside_the_original_window_changes_nothing(self):
        self.open_giver(2001, 4373)
        before = self.p.snapshot()
        with patch('native946_activity_entrances.timezone_now',
                   lambda now=None: datetime(2026, 12, 21, 12, 0, tzinfo=ACTIVITY_TIMEZONE)):
            reply = self.choose('join', 4373)
        self.assertIn('未开放'.encode('gb18030'), reply)
        self.assertEqual(self.p.snapshot(), before)

    def test_join_reports_the_original_limit_columns(self):
        requirement = parse_limits(['等级≥0转80级；≥3人组队；加入帮派'])
        self.assertEqual((requirement['grade'], requirement['team'], requirement['guild']), (80, 3, True))
        self.assertEqual(parse_limits(['等级≥飞升120级；单人；'])['grade'], 10120)
        self.assertEqual(parse_limits(['等级≥封圣140级；5人组队；'])['grade'], 100140)
        self.assertEqual(parse_limits(['等级≥封圣140级；5人组队；'])['team_exact'], 5)

    def test_join_reports_missing_party_and_guild_without_side_effects(self):
        before = self.p.snapshot()
        row = ENTRIES['剿灭流寇']
        with patch('native946_activity_entrances.timezone_now',
                   lambda now=None: datetime(2026, 12, 22, 14, 10, tzinfo=ACTIVITY_TIMEZONE)):
            failures = requirement_failures(self.g, row)
        self.assertTrue(any('至少3人组队' in value for value in failures), failures)
        self.assertTrue(any('需先加入帮派' in value for value in failures), failures)
        self.assertEqual(self.p.snapshot(), before)

    def test_exam_registration_grants_no_reward_before_the_results(self):
        self.open_giver(2026, 1953)
        before = self.p.snapshot()
        row = ENTRIES['御前文举']
        self.assertEqual(row['limits'], ['等级≥0转80级；单人/组队；'])
        with patch('native946_activity_entrances.timezone_now',
                   lambda now=None: datetime(2026, 12, 26, 12, 0, tzinfo=ACTIVITY_TIMEZONE)), \
             patch('native946_activity_entrances.grade_number', lambda game: 80):
            self.assertEqual(requirement_failures(self.g, row), [])
            # 御前文举已接通科举答题流程，报名本身不发奖励。
            reply = self.choose('exam_register', 1953)
        payload = b''.join(value for value in reply if isinstance(value, bytes))
        self.assertIn('已报名'.encode('gb18030'), payload)
        after = self.p.snapshot()
        self.assertEqual((after['experience'], after['gold']), (before['experience'], before['gold']))

    def test_tracking_publishes_a_native_task_trace_and_can_be_cancelled(self):
        self.open_giver(2001, 4373)
        with patch('native946_activity_entrances.timezone_now',
                   lambda now=None: datetime(2026, 12, 23, 20, 30, tzinfo=ACTIVITY_TIMEZONE)):
            self.choose('track', 4373)
        with self.p.transaction(write=False) as db:
            self.assertEqual(tracked(db, self.p.cid), ['群星会'])
        trace, listing = self.p.task_records()
        entry = next(row for row in trace if row['title'] == '群星会')
        self.assertEqual((entry['scene'], entry['x'], entry['y']), (2001, 485, 276))
        self.assertIn(entry['id'], listing['其他'])
        self.open_giver(2001, 4373)
        self.choose('untrack', 4373)
        with self.p.transaction(write=False) as db:
            self.assertEqual(tracked(db, self.p.cid), [])
        trace, _ = self.p.task_records()
        self.assertFalse(any(row['title'] == '群星会' for row in trace))

    def test_tiandijie_givers_are_in_yaochi_and_huaguoshan(self):
        reply = self.click(2014, 5470)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        self.assertIn('瑶池'.encode('gb18030'), raw)
        self.assertIn('朱雀陵光神君'.encode('gb18030'), raw)
        self.assertEqual([a['op'] for a in self.g.dialog_actions], ['join', 'rules', 'track', 'close'])
        with patch('native946_world.World.closed_event_npcs', lambda self, sid: frozenset()):
            reply = self.click(2011, 5873)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        self.assertIn('花果山'.encode('gb18030'), raw)
        self.assertIn('天蓬元帅'.encode('gb18030'), raw)

    def test_tianzhu_giver_opens_original_options_and_help(self):
        reply = self.click(2001, 7316)
        self.assertIsNotNone(reply)
        self.assertEqual([a['op'] for a in self.g.dialog_actions],
                         ['tianzhu_enter', 'tianzhu_help', 'tianzhu_team', 'tianzhu_rank', 'close'])
        payload = self.choose('tianzhu_help', 7316)
        raw = b''.join(value for value in (payload if isinstance(payload, (tuple, list)) else [payload])
                       if isinstance(value, bytes))
        self.assertIn('每日最多可使用200点高额点数'.encode('gb18030'), raw)
        self.assertIn('tianzhu_back', [a['op'] for a in self.g.dialog_actions])
        back = self.choose('tianzhu_back', 7316)
        self.assertIsNotNone(back)
        self.assertIn('tianzhu_enter', [a['op'] for a in self.g.dialog_actions])
        blocked = self.choose('tianzhu_enter', 7316)
        self.assertIn('尚待查证'.encode('gb18030'),
                      b''.join(value for value in (blocked if isinstance(blocked, (tuple, list))
                                                   else [blocked]) if isinstance(value, bytes)))

    def test_fenghuo_giver_use_changan_dynamic_npc_and_original_options(self):
        self.assertEqual(world().npc(2001, 7248)['title'], '烽火连城活动使者')
        self.assertEqual(world().npc(2001, 7316)['title'], '天竺突围战发布使')
        reply = self.click(2001, 7248)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        self.assertIn('飞羽大人近日因为云中殿事务缠身'.encode('gb18030'), raw)
        self.assertIn('请送我前往对抗天庭来敌（简单难度）'.encode('gb18030'), raw)
        self.assertEqual([a['op'] for a in self.g.dialog_actions],
                         ['join', 'simple', 'skills', 'rules', 'team', 'rank', 'close'])
        blocked = self.choose('simple', 7248)
        self.assertIn('尚未查证'.encode('gb18030'),
                      b''.join(value for value in (blocked if isinstance(blocked, (tuple, list))
                                                   else [blocked]) if isinstance(value, bytes)))

    def test_supplemental_giver_uses_950_task_tips_in_native_dialog(self):
        reply = self.click(2008, 2007)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        self.assertIn('请二人组队到傲来'.encode('gb18030'), raw)
        self.assertIn('全天'.encode('gb18030'), raw)
        self.assertEqual([(a['name'], a['op']) for a in self.g.dialog_actions],
                         [('满庭芳', 'join'), ('满庭芳', 'rules'),
                          ('满庭芳', 'track'), ('满庭芳', 'close')])
        before = self.p.snapshot()
        joined = self.choose('join', 2007)
        raw_joined = b''.join(value for value in (joined if isinstance(joined, (tuple, list))
                                                else [joined]) if isinstance(value, bytes))
        self.assertIn('尚未接通'.encode('gb18030'), raw_joined)
        self.assertEqual(self.p.snapshot(), before)
        self.assertEqual([a['op'] for a in self.g.dialog_actions], ['menu', 'close'])
        self.click(2008, 2007)
        rules = self.choose('rules', 2007)
        raw_rules = b''.join(value for value in (rules if isinstance(rules, (tuple, list))
                                                else [rules]) if isinstance(value, bytes))
        self.assertIn('请二人组队到傲来'.encode('gb18030'), raw_rules)
        self.assertIn('返回'.encode('gb18030'), raw_rules)

    def test_tianpeng_uses_950_baseconfig_head_text_labels_and_help(self):
        reply = self.click(2009, 7946)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        self.assertIn('许久没回天庭'.encode('gb18030'), raw)
        for label in ('进入副本（推荐等级：封圣165级）', '副本详情',
                      '我想查询队员获得的奖励次数', '听上去好麻烦的样子，溜了溜了'):
            self.assertIn(label.encode('gb18030'), raw)
        self.assertEqual([a['op'] for a in self.g.dialog_actions],
                         ['join', 'rules', 'unsupported', 'close'])
        rules = self.choose('rules', 7946)
        raw_rules = b''.join(value for value in (rules if isinstance(rules, (tuple, list))
                                                else [rules]) if isinstance(value, bytes))
        self.assertIn('本副本为周常规副本'.encode('gb18030'), raw_rules)
        self.assertIn('返回'.encode('gb18030'), raw_rules)
        self.assertIn('离开'.encode('gb18030'), raw_rules)
        self.choose('menu', 7946)
        before = self.p.snapshot()
        with patch('native946_activity_entrances.timezone_now',
                   lambda now=None: datetime(2026, 12, 23, 12, 0, tzinfo=ACTIVITY_TIMEZONE)):
            joined = self.choose('join', 7946)
        raw_joined = b''.join(value for value in (joined if isinstance(joined, (tuple, list))
                                                else [joined]) if isinstance(value, bytes))
        self.assertIn('尚未接通'.encode('gb18030'), raw_joined)
        self.assertEqual(self.p.snapshot(), before)

    def test_shared_giver_opens_native_950_activity_chooser(self):
        reply = self.click(2011, 2601)
        raw = b''.join(value for value in (reply if isinstance(reply, (tuple, list)) else [reply])
                       if isinstance(value, bytes))
        for name in ('大圣齐天路', '玉华州伏狮', '重返车迟国'):
            self.assertIn(name.encode('gb18030'), raw)
        index = next(i for i, action in enumerate(self.g.dialog_actions, 1)
                     if action.get('op') == 'open' and action.get('name') == '大圣齐天路')
        opened = self.f.login.receive(packet(1032, ['byte', 'number'], [index, 2601]))
        raw_opened = b''.join(value for value in (opened if isinstance(opened, (tuple, list))
                                                else [opened]) if isinstance(value, bytes))
        self.assertIn('进入幻境，化身西游主角'.encode('gb18030'), raw_opened)
        self.assertEqual({a['name'] for a in self.g.dialog_actions}, {'大圣齐天路'})
        self.assertEqual([a['op'] for a in self.g.dialog_actions],
                         ['join', 'rules', 'track', 'close'])

    def test_every_supplemental_static_giver_has_a_native_menu(self):
        supplemental = {name: row for name, row in ENTRIES.items()
                        if row.get('supplemental')}
        for row in supplemental.values():
            for giver in row['givers']:
                reply = menu(self.g, dict(scene_id=giver['scene'], npc_id=giver['npc']))
                self.assertIsNotNone(reply, (row['name'], giver['scene'], giver['npc']))

    def test_timed_mijing_entrance_uses_the_same_original_dialogue(self):
        for scene, npc in ((2416, 8_950_001), (2001, 8_950_002)):
            self.assertIsNotNone(giver_of(scene, npc))
            self.assertIsNotNone(menu(self.g, dict(scene_id=scene, npc_id=npc)))


if __name__ == '__main__':
    unittest.main()
