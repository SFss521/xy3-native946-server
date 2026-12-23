"""云阶秘藏：原生领取、三十阶推进、宝箱掷骰与固定宝箱。"""
from datetime import datetime
from unittest.mock import patch
import unittest

from native946_activities import ACTIVITY_TIMEZONE
from native946_codec import number
from native946_role_systems import save
from native946_yunjie import (
    BASE, BOSS_FLOORS, BOX_LIMIT, FIXED_FLOORS, KEY, MAX_FLOOR, _open_box,
    box_chance, box_types, cycle_key, is_open, menu, progress, status_text,
)
import test_native946_tasks as task_fixtures


def state_with(p, **values):
    saved = dict(cycle=cycle_key(), floor=1, boxes=0, boss_wins=0, fixed=[], team=[],
                 completed=0)
    saved.update(values)
    with p.transaction() as db:
        save(db, p.cid, KEY, saved)


class ScheduleTests(unittest.TestCase):
    def test_original_window_is_sunday_afternoon(self):
        sunday = datetime(2026, 12, 27, 14, 45, tzinfo=ACTIVITY_TIMEZONE)
        self.assertTrue(is_open(sunday))
        self.assertFalse(is_open(sunday.replace(hour=14, minute=20)))
        self.assertFalse(is_open(sunday.replace(hour=16, minute=30)))
        self.assertFalse(is_open(datetime(2026, 12, 20, 15, 0, tzinfo=ACTIVITY_TIMEZONE)))
        self.assertFalse(is_open(datetime(2026, 12, 26, 15, 0, tzinfo=ACTIVITY_TIMEZONE)))
        self.assertEqual(cycle_key(sunday), '2026-12-27')
        self.assertIn('正在进行', status_text(sunday))
        self.assertIn('14:30-16:30', status_text(sunday.replace(hour=12)))

    def test_floors_keep_the_original_boss_and_fixed_box_positions(self):
        self.assertEqual(MAX_FLOOR, 30)
        self.assertEqual(BOSS_FLOORS, (5, 10, 15, 20, 25, 30))
        self.assertEqual(FIXED_FLOORS, (7, 14, 21))
        self.assertEqual(BOX_LIMIT, 20)
        self.assertIn(1, box_types(1))
        self.assertIn(3, box_types(15))
        self.assertIn(4, box_types(30))
        self.assertLess(box_chance(1), box_chance(30))

    def test_previous_cycle_progress_is_not_reused(self):
        with self.p.transaction() as db:
            save(db, self.p.cid, KEY, dict(cycle='2026-01-04', floor=18, boxes=9,
                                           fixed=[7, 14], boss_wins=3))
            value = progress(db, self.p.cid)
        self.assertEqual((value['floor'], value['boxes'], value['fixed']), (1, 0, []))

    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p

    def test_giver_opens_the_three_original_options(self):
        menu(self.g, dict(scene_id=2001, npc_id=8_950_002))
        ops = [action['op'] for action in self.g.dialog_actions]
        self.assertEqual(ops, ['join', 'help', 'close'])
        self.assertEqual({action['kind'] for action in self.g.dialog_actions}, {'yunjie'})
        self.assertEqual(BASE['NpcMenu1'], '我要前往参加（需组成固定队）')
        self.assertEqual(BASE['NpcMenu2'], '了解玩法详情')
        self.assertIn('云阶现，秘藏出', BASE['NpcHeadMsg'])

    def test_box_roll_gives_the_item_to_the_highest_roll(self):
        from random import Random

        with self.p.transaction() as db:
            outcome = _open_box(db, [self.g], 3, 'patrol', Random('fixed-seed'))
            value = progress(db, self.p.cid)
            kinds = {row['type'] for row in db.execute(
                'SELECT type FROM inventory WHERE character_id=?', (self.p.cid,))}
        self.assertEqual(value['boxes'], 1)
        self.assertIn(outcome['item'], kinds)
        self.assertEqual(outcome['winner'], self.p.cid)
        self.assertIn('点数最高', outcome['message'])

    def test_box_limit_stops_further_rewards(self):
        state_with(self.p, floor=7, boxes=BOX_LIMIT)

        class FakeBattle:
            id = 'limit-battle'
            leader = self.p.cid
            games = {self.p.cid: self.g}
            zone = dict(yunjie=dict(mode='patrol', floor=7))

        from native946_yunjie import _record_floor

        with patch('native946_yunjie.box_chance', lambda floor: 100):
            with self.p.transaction() as db:
                result = _record_floor(db, FakeBattle(), True)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual(value['boxes'], BOX_LIMIT)
        self.assertTrue(any(BASE['RewardLimitHint'] in message
                            for message in result['messages'].values()))


class FloorOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p

    def record(self, mode, floor, victory=True):
        from native946_yunjie import _record_floor

        state_with(self.p, floor=floor)

        class FakeBattle:
            id = 'fixture-battle'
            leader = self.p.cid
            games = {self.p.cid: self.g}
            zone = dict(yunjie=dict(mode=mode, floor=floor))

        with self.p.transaction() as db:
            return _record_floor(db, FakeBattle(), victory)

    def test_patrol_victory_advances_the_floor_without_a_box(self):
        with patch('native946_yunjie.box_chance', lambda floor: 0):
            result = self.record('patrol', 2)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual((value['floor'], value['boxes']), (3, 0))
        self.assertTrue(any('通过第2阶' in message for message in result['messages'].values()))

    def test_patrol_victory_opens_a_box_when_the_roll_succeeds(self):
        with patch('native946_yunjie.box_chance', lambda floor: 100):
            self.record('patrol', 2)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual(value['boxes'], 1)

    def test_boss_victory_counts_a_boss_and_opens_a_box(self):
        self.record('boss', 5)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual((value['floor'], value['boss_wins'], value['boxes']), (6, 1, 1))

    def test_defeat_keeps_the_floor(self):
        self.record('patrol', 4, victory=False)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual(value['floor'], 4)


class FloorBattleTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from local_accounts import LocalAccounts
        from native946_characters import Characters
        from native946_gameplay import NativeGameplay
        from native946_login import MessageReader

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(path)
        self.characters = Characters(path)
        self.games = []
        for index in range(5):
            owner = 'yunjie' + str(index)
            accounts.register(dict(username=owner, password='fixture-password'))
            character = self.characters.create(owner, '云阶测试' + str(index), 702)
            game = NativeGameplay(character, self.characters, lambda: ())
            game.source_port = 33000 + index
            self.games.append(game)
        self.a = self.games[0]
        self.svc = self.a.party_service
        self.call = lambda game, kind, *args: game.receive(
            kind, MessageReader(b''.join(number(value) for value in args)))

    def team(self):
        self.call(self.a, 2042, self.a.character['id'])
        for other in self.games[1:]:
            self.call(self.a, 2039, other.character['id'])
            self.call(other, 2038, self.a.character['id'])
        self.assertEqual(len(self.svc.team(self.a.character['id'])['members']), 5)

    def buff(self, game):
        with game.progression.transaction() as db:
            db.execute('UPDATE characters SET level=140 WHERE id=?', (game.character['id'],))
            db.execute('UPDATE progression SET cor=1600,mag=1600,strength=1600,speed=1600 '
                       'WHERE character_id=?', (game.character['id'],))
        game.character['level'] = 140
        snapshot = game.progression.snapshot()
        game.progression.set_vitals(snapshot['hpmax'], snapshot['mpmax'])

    def fight(self, battle):
        for _ in range(200):
            if battle.state['phase'] == 'finished':
                return
            if battle.state['phase'] == 'input':
                for actor in list(battle.allies()):
                    if battle.state['phase'] != 'input':
                        break
                    game = battle.games[actor['owner']]
                    self.call(game, 2181 if actor['kind'] == 'pet' else 2177, 3, 0)
            if battle.state['phase'] == 'drawing':
                for game in list(battle.games.values()):
                    self.call(game, 2184)
        self.fail('battle did not finish')

    def test_first_floor_patrol_advances_the_whole_party(self):
        from native946_yunjie import YunjieBattle, floor_zone

        self.team()
        for game in self.games:
            self.buff(game)
        battle = YunjieBattle(self.a, self.games, floor_zone(self.games, 1))
        self.fight(battle)
        self.assertTrue(battle.state['victory'])
        for game in self.games:
            with game.progression.transaction(write=False) as db:
                value = progress(db, game.progression.cid)
            self.assertEqual(value['floor'], 2)
            self.assertGreater(battle.state['rewards'][game.progression.cid]['experience'], 0)


if __name__ == '__main__':
    unittest.main()
