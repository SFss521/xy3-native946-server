"""周一至周日限时活动的本机闭环回归（原生领取人 → 活动场景 → 阶段战斗 → 结算）。"""

import json
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from native946_codec import packet
from native946_login import MessageReader
from native946_map import load_map
import test_native946_tasks as fixtures

ROOT = Path(__file__).resolve().parent


def packets(value):
    if isinstance(value, bytes):
        return [value]
    if isinstance(value, (tuple, list)):
        return [packet for item in value for packet in packets(item)]
    return []


def mid(value):
    return int.from_bytes(value[1:3], 'little') if value[0] == 0 else value[0]


def text(reply):
    result = []
    for value in packets(reply):
        if mid(value) != 1025:
            continue
        reader = MessageReader(value[3:])
        for _ in range(reader.take(1)[0]):
            result.append(reader.string().decode('gb18030'))
            reader.integer()
    return '#r'.join(result)


def notice(reply):
    """c_sys_message(98) 的中文正文。"""
    result = []
    for value in packets(reply):
        if mid(value) != 98:
            continue
        result.append(MessageReader(value[1:]).string().decode('gb18030'))
    return '#r'.join(result)


def moment(label):
    from native946_calendar_activities import HK

    return datetime.strptime(label, '%Y-%m-%d %H:%M').replace(tzinfo=HK)


class CalendarPlanTests(unittest.TestCase):
    def test_every_plan_uses_installed_scene_and_known_species(self):
        from native946_activity_entrances import ENTRIES
        from native946_calendar_activities import PLANS
        from native946_world import world

        species = json.loads((ROOT / 'native946_wilderness_data.json').read_text('utf8'))['species']
        scenes = world().scene_catalog
        self.assertGreaterEqual(len(PLANS), 17)
        for name, row in PLANS.items():
            self.assertIn(name, ENTRIES)
            self.assertIn(int(row['scene']), scenes)
            self.assertGreaterEqual(len(row['waves']), 2)
            self.assertEqual(row['experience'], row['level'] * 20)
            self.assertEqual(row['gold'], row['level'] * 3)
            for label, units, interval in row['waves']:
                self.assertTrue(label)
                self.assertIn(interval, (0, 2, 3))
                for unit in units:
                    self.assertIn(str(unit[1]), species)

    def test_teleport_activities_use_official_scene_hosts(self):
        from native946_calendar_activities import PLANS, guide_display
        from native946_world import world

        shapes = {row['shape'] for rows in world().npcs.values()
                  for row in rows.values() if row.get('shape')}
        for name, row in PLANS.items():
            if not row['teleport']:
                continue
            host = row.get('guide_npc')
            self.assertIsNotNone(host, name)
            self.assertTrue(host['name'], name)
            self.assertIn(int(host['shape']), shapes, name)
            self.assertEqual(guide_display(name),
                             (host['name'], host['title'] or '', int(host['shape'])))

    def test_card_like_activities_keep_the_entrance_layer(self):
        from native946_calendar_activities import PLANS
        from native946_activity_entrances import BY_NPC

        for name in ('御前文举', '物华天宝', '神魔轶事录', '夺镖'):
            self.assertNotIn(name, PLANS)
        self.assertIn('御前文举', BY_NPC[(2026, 1953)])


class CalendarActivityTests(unittest.TestCase):
    setUp = fixtures.TaskJournalTests.setUp
    send = fixtures.TaskJournalTests.send

    def choose(self, op, **fields):
        index = next(i for i, a in enumerate(self.g.dialog_actions, 1)
                     if a['op'] == op and all(a.get(k) == v for k, v in fields.items()))
        return self.login.receive(packet(1032, ['byte', 'number'], [index, self.g.dialog_npc]))

    def clock(self, label):
        return patch('native946_calendar_activities.clock', lambda: moment(label))

    def qualify(self, level=180, advanced=True):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (level, self.p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=?,ascension=?,sanctification=? '
                       'WHERE character_id=?', (1 if advanced else 0, 1 if advanced else 0,
                                                1 if advanced else 0, self.p.cid))
        self.g.character['level'] = level
        hero = self.p.snapshot()
        self.p.set_vitals(hero['hpmax'], hero['mpmax'])

    def stand_at(self, scene, x, y):
        character = self.g.character
        revision = self.characters.change_scene(character['owner'], character['id'], character['map_id'],
                                                scene, x, y, character.get('position_revision', 0))
        character.update(map_id=scene, x=x, y=y, position_revision=revision)
        self.g.grid = load_map(scene)
        self.g.npc_position = None

    def stand_at_giver(self, name):
        from native946_activity_entrances import entry as entrance

        giver = entrance(name)['givers'][0]
        self.stand_at(giver['scene'], giver['x'], giver['y'])
        return giver

    def play_wave(self):
        reply = packets(self.choose('fight'))
        battle = self.g._wild_battle
        self.assertIsNotNone(battle)
        self.assertIn(2171, [mid(value) for value in reply])
        for _ in range(40):
            if not self.g.battle:
                self.assertTrue(battle.state['victory'])
                return
            if battle.state['phase'] == 'drawing':
                self.send(2184)
            else:
                self.send(2177, 3, battle.enemies()[0]['id'])
        self.fail('活动战斗没有结束')

    def test_teleport_activity_full_loop_grants_experience_and_gold(self):
        from native946_calendar_activities import GUIDE, PLANS

        name = '会猎狮驼'
        plan = PLANS[name]
        self.qualify()
        with self.clock('2026-12-23 15:00'):
            giver = self.stand_at_giver(name)
            talk = self.send(1034, giver['npc'])
            self.assertIn(name, text(talk))
            self.assertEqual({a['kind'] for a in self.g.dialog_actions}, {'calendar_activity'})
            start = self.p.snapshot()
            entry = packets(self.choose('join'))
            self.assertEqual(self.g.character['map_id'], 2384)
            self.assertIn(1589, [mid(value) for value in entry])
            for index in range(len(plan['waves'])):
                self.send(1034, GUIDE[name])
                self.play_wave()
                with self.p.transaction(write=False) as db:
                    from native946_calendar_activities import progress

                    run = progress(db, self.p.cid, name)
                self.assertEqual(run['stage'], index + 1)
                self.assertEqual(run['state'], 'entered')
                self.send(1034, GUIDE[name])
            self.assertIn('可以领取活动奖励', text(self.send(1034, GUIDE[name])))
            reply = notice(self.choose('claim'))
            self.assertIn('已完成', reply)
            after = self.p.snapshot()
            self.assertEqual(after['experience'] - start['experience'], plan['experience'])
            self.assertEqual(after['gold'] - start['gold'], plan['gold'])
            self.assertEqual(self.g.character['map_id'], giver['scene'])
            with self.p.transaction(write=False) as db:
                from native946_calendar_activities import progress

                run = progress(db, self.p.cid, name)
                self.assertEqual(run['state'], 'completed')
                self.assertEqual(db.execute('SELECT count(*) FROM battle_results WHERE battle_id=?',
                                            ('calendar:' + run['instance'],)).fetchone()[0], 1)
            self.send(1034, giver['npc'])
            self.assertIn('已经完成', notice(self.choose('join')))
            self.assertEqual(self.p.snapshot()['experience'], after['experience'])

    def test_in_place_activity_runs_at_the_native_giver(self):
        from native946_calendar_activities import PLANS

        name = '一字千金'
        plan = PLANS[name]
        self.qualify()
        with self.clock('2026-12-26 12:00'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            self.choose('join')
            self.assertIn('fight', [a['op'] for a in self.g.dialog_actions])
            start = self.p.snapshot()
            for _ in range(len(plan['waves'])):
                self.play_wave()
                menu_reply = self.send(1034, giver['npc'])
            self.assertIn('可以领取活动奖励', text(menu_reply))
            reply = notice(self.choose('claim'))
            self.assertIn('已完成', reply)
            after = self.p.snapshot()
            self.assertEqual(after['experience'] - start['experience'], plan['experience'])
            self.assertEqual(self.g.character['map_id'], giver['scene'])

    def test_closed_window_reports_schedule_without_progress(self):
        from native946_calendar_activities import progress
        from native946_activity_entrances import entry, schedule_text

        name = '会猎狮驼'
        self.qualify()
        with self.clock('2026-12-21 15:00'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            reply = notice(self.choose('join'))
            self.assertIn('当前未开放', reply)
            self.assertIn(schedule_text(entry(name)), reply)
            self.assertNotIn('原版排期', reply)
            self.assertNotIn('今日状态', reply)
        with self.p.transaction(write=False) as db:
            self.assertIsNone(progress(db, self.p.cid, name))

    def test_grade_limit_blocks_acceptance(self):
        from native946_calendar_activities import progress

        name = '会猎狮驼'
        self.qualify(level=10, advanced=False)
        with self.clock('2026-12-23 15:00'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            reply = notice(self.choose('join'))
            self.assertIn('还不能参加', reply)
            self.assertIn('等级≥0转50级', reply)
        with self.p.transaction(write=False) as db:
            self.assertIsNone(progress(db, self.p.cid, name))

    def test_guild_requirement_uses_the_native_membership_check(self):
        name = '剿灭流寇'
        self.qualify()
        with self.clock('2026-12-22 14:10'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            self.assertIn('帮派', notice(self.choose('join')))

    def test_abandon_forfeits_the_rest_of_the_day(self):
        from native946_calendar_activities import GUIDE, progress

        name = '会猎狮驼'
        self.qualify()
        with self.clock('2026-12-23 15:00'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            self.choose('join')
            self.send(1034, GUIDE[name])
            reply = notice(self.choose('abandon'))
            self.assertIn('今日不能再次参加', reply)
            self.assertEqual(self.g.character['map_id'], giver['scene'])
            with self.p.transaction(write=False) as db:
                self.assertIsNone(progress(db, self.p.cid, name))

    def test_group_star_activity_rolls_a_star_sigil_drop(self):
        from native946_calendar_activities import PLANS, _drop_name, _drop_roll

        name = '群星会'
        plan = PLANS[name]
        self.assertIn('drops', plan)
        self.qualify()
        with self.clock('2026-12-23 20:30'):
            giver = self.stand_at_giver(name)
            self.send(1034, giver['npc'])
            self.choose('join')
            for _ in range(len(plan['waves'])):
                self.play_wave()
                self.send(1034, giver['npc'])
            reply = notice(self.choose('claim'))
            expected = _drop_roll(self.p.cid, name)
        if expected is None:
            self.assertNotIn('额外获得', reply)
        else:
            self.assertIn(expected and _drop_name(expected), reply)
            with self.p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE type=? AND character_id=?',
                                            (expected, self.p.cid)).fetchone()[0], 1)

    def test_npc_dialogue_uses_original_text_and_native_activity_panel(self):
        from native946_activity_entrances import clean, entry, schedule_text

        name = '蟠桃盛会'
        row = entry(name)
        self.qualify()
        with self.clock('2026-12-27 15:00'):
            giver = self.stand_at_giver(name)
            menu_reply = self.send(1034, giver['npc'])
            body = text(menu_reply)
            self.assertIn(clean(row['content']), body)
            self.assertIn(schedule_text(row), body)
            for removed in ('原版排期', '今日状态', '本机战斗规则', '原版本活动没有独立场景',
                            '本机按本机规则放宽', '本机活动流程', '来源说明', '本机额外掉落'):
                self.assertNotIn(removed, body)
            reply = packets(self.choose('rules'))
            self.assertIn(packet(1183, ['string'], ['dlg_npc_chat']), reply)
            self.assertIn(packet(3993, ['string'], ['dlg_newtask_panel']), reply)


if __name__ == '__main__':
    unittest.main()
