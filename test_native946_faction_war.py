"""攻山夺宝（阵营任务/领地战/首领）与比武大会（战绩/兑奖）的回归。"""

import unittest
from datetime import datetime
from unittest.mock import patch

from native946_codec import packet
from native946_login import MessageReader
from native946_map import load_map
import test_native946_tasks as fixtures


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
    result = []
    for value in packets(reply):
        if mid(value) != 98:
            continue
        result.append(MessageReader(value[1:]).string().decode('gb18030'))
    return '#r'.join(result)


def moment(label):
    from native946_calendar_activities import HK

    return datetime.strptime(label, '%Y-%m-%d %H:%M').replace(tzinfo=HK)


class FactionWarTests(unittest.TestCase):
    setUp = fixtures.TaskJournalTests.setUp
    send = fixtures.TaskJournalTests.send

    def choose(self, op, **fields):
        index = next(i for i, a in enumerate(self.g.dialog_actions, 1)
                     if a['op'] == op and all(a.get(k) == v for k, v in fields.items()))
        return self.login.receive(packet(1032, ['byte', 'number'], [index, self.g.dialog_npc]))

    def ops(self):
        return [action['op'] for action in self.g.dialog_actions]

    def clock(self, label):
        return patch('native946_calendar_activities.clock', lambda: moment(label))

    def qualify(self, level=180):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (level, self.p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=1,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.p.cid,))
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

    def stand_npc(self, scene, npc):
        from native946_world import world

        row = world().npc(scene, npc)
        self.assertIsNotNone(row, f'{scene}:{npc} 不存在')
        self.stand_at(scene, row['x'] // 20, row['y'] // 20)

    def play_out(self, op):
        """选一个战斗动作并打完这一场。"""
        self.choose(op)
        battle = self.g._wild_battle
        self.assertIsNotNone(battle)
        for _ in range(40):
            if not self.g.battle:
                self.assertTrue(battle.state['victory'])
                return
            if battle.state['phase'] == 'drawing':
                self.send(2184)
            else:
                self.send(2177, 3, battle.enemies()[0]['id'])
        self.fail('战斗没有结束')

    def state(self, key='faction_assault'):
        from native946_calendar_events import _read

        with self.p.transaction(write=False) as db:
            return _read(db, self.p.cid, key)

    def test_assault_full_route_covers_tasks_land_and_boss(self):
        from native946_faction_war import ASSAULT, FACTIONS

        self.qualify()
        with self.clock('2026-12-25 11:00'):
            self.stand_npc(2006, 8951006)
            self.send(1034, 8951006)
            self.assertIn('assault_join', self.ops())
            entry = packets(self.choose('assault_join', faction='blade'))
            self.assertEqual(self.g.character['map_id'], int(FACTIONS['blade']['scene']))
            self.assertIn(1589, [mid(value) for value in entry])
            start = self.p.snapshot()
            self.stand_at(int(FACTIONS['blade']['scene']), *FACTIONS['blade']['point'])
            self.send(1034, int(FACTIONS['blade']['npc']))
            self.play_out('assault_task')
            self.assertEqual(self.state()['tasks'], int(ASSAULT['task_per_battle']))
            self.assertEqual(self.p.snapshot()['experience'] - start['experience'],
                             ASSAULT['task_experience'])
        clocks = ('2026-12-25 22:05', '2026-12-25 22:15', '2026-12-25 22:25')
        for index, clock in enumerate(clocks):
            with self.clock(clock):
                self.stand_at(int(FACTIONS['blade']['scene']), *FACTIONS['blade']['point'])
                self.send(1034, int(FACTIONS['blade']['npc']))
                self.assertIn('assault_land', self.ops())
                self.play_out('assault_land')
                if index == 0:
                    # 同一阵不能重复打，等待下一阵开放。
                    self.send(1034, int(FACTIONS['blade']['npc']))
                    self.assertNotIn('assault_land', self.ops())
        with self.clock('2026-12-25 22:26'):
            state = self.state()
            self.assertTrue(state['land'])
            self.assertEqual(sorted(state['land_done']),
                             list(range(len(FACTIONS['blade']['land_phases']))))
            self.assertEqual(self.p.snapshot()['experience'] - start['experience'],
                             ASSAULT['task_experience'] + ASSAULT['land_experience'])
        with self.clock('2026-12-25 22:40'):
            hero = self.p.snapshot()
            self.p.set_vitals(hero['hpmax'], hero['mpmax'])
            self.stand_at(int(FACTIONS['blade']['boss_scene']), *FACTIONS['blade']['boss_point'])
            self.send(1034, int(FACTIONS['blade']['boss_npc']))
            self.assertIn('assault_boss', self.ops())
            self.play_out('assault_boss')
            self.assertTrue(self.state()['boss'])
            self.assertIn('开明兽', text(self.send(1034, int(FACTIONS['blade']['boss_npc']))))

    def test_kunlun_members_can_kill_the_blade_leader_at_its_world_npc(self):
        from native946_faction_war import FACTIONS

        self.qualify()
        with self.clock('2026-12-25 11:00'):
            self.stand_npc(2006, 8951006)
            self.send(1034, 8951006)
            self.choose('assault_join', faction='kunlun')
            self.assertEqual(self.g.character['map_id'], int(FACTIONS['kunlun']['scene']))
        with self.clock('2026-12-25 22:35'):
            self.stand_at(int(FACTIONS['kunlun']['boss_scene']), *FACTIONS['kunlun']['boss_point'])
            self.send(1034, int(FACTIONS['kunlun']['boss_npc']))
            self.assertIn('assault_boss', self.ops())
            self.play_out('assault_boss')
            self.assertTrue(self.state()['boss'])

    def test_assault_windows_block_tasks_and_boss(self):
        from native946_faction_war import FACTIONS

        self.qualify()
        with self.clock('2026-12-22 11:00'):
            self.stand_npc(2006, 8951006)
            self.send(1034, 8951006)
            self.assertIn('未开放', notice(self.choose('assault_join', faction='blade')))
            self.assertFalse(self.state())

    def test_duel_accumulates_battle_points_and_exchange_deducts_them(self):
        from native946_faction_war import CASHIER, DUEL, _points

        self.qualify()
        with self.clock('2026-12-21 19:30'):
            self.stand_npc(2223, 4764)
            self.send(1034, 4764)
            self.assertIn('duel_fight', self.ops())
            start = self.p.snapshot()
            for _ in range(int(DUEL['rounds'])):
                self.play_out('duel_fight')
                self.send(1034, 4764)
            with self.p.transaction(write=False) as db:
                self.assertEqual(_points(db, self.p.cid), int(DUEL['rounds']) * int(DUEL['points_per_win']))
            self.assertEqual(self.p.snapshot()['experience'] - start['experience'],
                             int(DUEL['rounds']) * int(DUEL['round_experience']))
            self.assertNotIn('duel_fight', self.ops())
            from native946_faction_war import POINTS_STATE, _record

            with self.p.transaction() as db:
                _record(db, self.p.cid, POINTS_STATE, dict(day=None, points=400))
            self.stand_npc(*CASHIER)
            self.send(1034, CASHIER[1])
            self.assertIn('duel_exchange', self.ops())
            cheapest = min(int(row[0]) for row in DUEL['exchange'])
            self.choose('duel_exchange', price=cheapest)
            with self.p.transaction(write=False) as db:
                left = _points(db, self.p.cid)
            self.assertEqual(left, 400 - cheapest)

    def test_duel_exchanges_points_and_potential_for_character_experience(self):
        from native946_faction_war import CASHIER, DUEL, POINTS_STATE, _points, _record
        from native946_potential import ensure as ensure_potential

        row = DUEL['experience_exchange']
        self.qualify()
        with self.p.transaction() as db:
            ensure_potential(db)
            _record(db, self.p.cid, POINTS_STATE, dict(day=None, points=int(row['points']) + 500))
            db.execute('INSERT OR REPLACE INTO native_hero_potential(character_id, pote) VALUES(?, ?)',
                       (self.p.cid, int(row['potential']) * 2))
        with self.clock('2026-12-21 20:00'):
            self.stand_npc(*CASHIER)
            self.send(1034, CASHIER[1])
            self.assertIn('duel_exchange_exp', self.ops())
            start = self.p.snapshot()
            self.assertIn('经验', notice(self.choose('duel_exchange_exp')))
            after = self.p.snapshot()
        self.assertEqual(after['experience'] - start['experience'], int(row['experience']))
        with self.p.transaction(write=False) as db:
            self.assertEqual(_points(db, self.p.cid), 500)
            self.assertEqual(db.execute('SELECT pote FROM native_hero_potential WHERE character_id=?',
                                        (self.p.cid,)).fetchone()[0], int(row['potential']))

    def test_duel_lists_pending_official_exchange_categories_without_charging(self):
        from native946_faction_war import CASHIER, POINTS_STATE, _points, _record

        self.qualify()
        with self.p.transaction() as db:
            _record(db, self.p.cid, POINTS_STATE, dict(day=None, points=20000))
        with self.clock('2026-12-21 20:00'):
            self.stand_npc(*CASHIER)
            self.send(1034, CASHIER[1])
            kinds = [a.get('exchange_kind') for a in self.g.dialog_actions
                     if a['op'] == 'duel_exchange_pending']
            self.assertEqual(len(kinds), 4)
            self.assertIn('兑换守护经验', kinds)
            self.assertIn('官方尚未公布', notice(self.choose('duel_exchange_pending',
                                                       exchange_kind='兑换守护经验')))
        with self.p.transaction(write=False) as db:
            self.assertEqual(_points(db, self.p.cid), 20000)

    def test_duel_title_unlocks_official_jade_for_the_character_race(self):
        from native946_faction_war import CASHIER, DUEL, POINTS_STATE, _record

        self.qualify()
        with self.p.transaction() as db:
            _record(db, self.p.cid, POINTS_STATE, dict(day=None, points=5000))
            race = db.execute('SELECT race FROM characters WHERE id=?', (self.p.cid,)).fetchone()[0]
        with self.clock('2026-12-21 20:00'):
            self.stand_npc(*CASHIER)
            self.send(1034, CASHIER[1])
            self.choose('duel_titles')
            reply = b''.join(self.choose('duel_title', tier=0)).decode('gbk', 'ignore')
            self.assertIn('红莲小鬼', reply)
            self.send(1034, CASHIER[1])
            self.choose('duel_jade_menu')
            self.choose('duel_jade', tier=0)
            self.send(1034, CASHIER[1])
            self.choose('duel_jade_menu')
            self.assertNotIn('duel_jade', self.ops())
        kind = DUEL['jade']['季军'][{1: '人', 2: '妖', 3: '仙', 7: '巫'}[int(race)]]
        with self.p.transaction(write=False) as db:
            owned = db.execute('SELECT amount FROM inventory WHERE character_id=? AND type=?',
                               (self.p.cid, kind)).fetchone()
        self.assertEqual(owned[0], 1)

    def test_duel_closed_window_reports_the_schedule(self):
        self.qualify()
        with self.clock('2026-12-21 12:00'):
            self.stand_npc(2223, 4764)
            self.send(1034, 4764)
            self.assertIn('未开放', notice(self.choose('duel_fight')))


if __name__ == '__main__':
    unittest.main()
