"""宝象国降妖：原生领取、轮次结算、阶段奖励与排行。"""
from datetime import datetime
from unittest.mock import patch
import unittest

from native946_activities import ACTIVITY_TIMEZONE
from native946_baoxiang import (
    BASE, KEY, RANK_CONFIG, STAGES, claim_rank, claim_stage, cycle_key, is_open,
    rank_rows, rank_tier, reward_packet, status_text, title_name,
)
from native946_codec import message_id, number, packet
from native946_role_systems import save, state
import test_native946_tasks as task_fixtures


def rounds_state(p, rounds, claimed=(), rank_claimed=0):
    with p.transaction() as db:
        save(db, p.cid, KEY, dict(cycle=cycle_key(), rounds=rounds, claimed=list(claimed),
                                  rank_claimed=rank_claimed, last=0))


class ScheduleTests(unittest.TestCase):
    def test_original_window_is_monday_and_thursday_evening(self):
        monday = datetime(2026, 12, 21, 20, 30, tzinfo=ACTIVITY_TIMEZONE)
        thursday = datetime(2026, 12, 24, 21, 59, tzinfo=ACTIVITY_TIMEZONE)
        self.assertTrue(is_open(monday))
        self.assertTrue(is_open(thursday))
        self.assertFalse(is_open(monday.replace(hour=19)))
        self.assertFalse(is_open(monday.replace(hour=22)))
        self.assertFalse(is_open(datetime(2026, 12, 22, 20, 30, tzinfo=ACTIVITY_TIMEZONE)))
        self.assertIn('正在进行', status_text(monday))
        self.assertIn('20:00-22:00', status_text(monday.replace(hour=12)))

    def test_cycle_restarts_at_monday_and_thursday_midnight(self):
        monday = datetime(2026, 12, 21, 10, 0, tzinfo=ACTIVITY_TIMEZONE)
        thursday = datetime(2026, 12, 24, 2, 0, tzinfo=ACTIVITY_TIMEZONE)
        self.assertEqual(cycle_key(monday), '2026-12-21')
        self.assertEqual(cycle_key(monday.replace(hour=23)), '2026-12-21')
        self.assertEqual(cycle_key(thursday), '2026-12-24')

    def test_panel_payload_carries_finished_rounds_and_claimed_stages(self):
        empty = packet(3704, ['number', ('array', 'pair_number')], [0, []])
        self.assertEqual(reward_packet(0, []), empty)
        body = reward_packet(6, [3, 1, 3])
        self.assertEqual(body[:3], empty[:3])
        self.assertEqual(body[3:], number(6) + b'\x02'
                         + number(1) + number(1) + number(3) + number(1))

    def test_rank_tiers_keep_the_original_title_text(self):
        self.assertIn('宝象镇国将军', title_name(rank_tier(3)))
        self.assertIn('宝象斩妖大将', title_name(rank_tier(9)))
        self.assertIn('宝象除妖先锋', title_name(rank_tier(15)))
        self.assertIsNone(rank_tier(16))
        self.assertEqual([row['Rank'] for row in RANK_CONFIG], [5, 10, 15])


class DialogueTests(unittest.TestCase):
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

    def test_giver_opens_the_original_four_options(self):
        if self.g.character['map_id'] != 2041:
            self.goto(2041)
        self.g.world_npc_look(7777)
        ops = [action['op'] for action in self.g.dialog_actions]
        self.assertEqual(ops, ['fight', 'rewards', 'ranks', 'help', 'close'])
        self.assertEqual([action['kind'] for action in self.g.dialog_actions], ['baoxiang'] * 5)
        self.assertEqual(BASE['SignNpcMenu1'], '前往降妖')
        self.assertEqual(BASE['SignNpcMenu3'], '查看排名')
        self.assertIn('我看少侠英武不凡', BASE['SignNpcHeadMsg'])

    def test_join_outside_the_window_changes_nothing(self):
        if self.g.character['map_id'] != 2041:
            self.goto(2041)
        self.g.world_npc_look(7777)
        before = self.p.snapshot()
        with patch('native946_baoxiang.is_open', lambda now=None: False):
            reply = self.f.login.receive(packet(1032, ['byte', 'number'], [1, 7777]))
        self.assertIn('活动时间'.encode('gb18030'), reply)
        self.assertEqual(self.p.snapshot(), before)

    def test_stage_reward_needs_finished_rounds_then_grants_the_fixed_items(self):
        before = self.p.snapshot()
        with self.assertRaises(ValueError):
            claim_stage(self.g, 1)
        self.assertEqual(self.p.snapshot(), before)
        rounds_state(self.p, 1)
        reply = claim_stage(self.g, 1)
        self.assertTrue(any(packet.startswith(message_id(3704)) for packet in reply))
        self.assertEqual(STAGES[0]['Reward'], [[46988, 2, 0], [47101, 10, 0]])
        with self.p.transaction(write=False) as db:
            counts = {row['type']: row['amount'] for row in db.execute(
                'SELECT type,amount FROM inventory WHERE character_id=? AND type IN (46988,47101)',
                (self.p.cid,))}
            saved = state(db, self.p.cid, KEY, {})
        self.assertEqual(counts, {46988: 2, 47101: 10})
        self.assertEqual(saved['claimed'], [1])
        with self.assertRaises(ValueError):
            claim_stage(self.g, 1)
        with self.assertRaises(ValueError):
            claim_stage(self.g, 0)

    def test_round_victory_counts_the_round_and_writes_the_ranking(self):
        from native946_baoxiang import _record_rounds, progress

        class FakeBattle:
            games = {}

        FakeBattle.games = {self.p.cid: self.g}
        before = self.p.snapshot()['experience']
        with self.p.transaction() as db:
            _record_rounds(db, FakeBattle(), True)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
            rows = rank_rows(db)
            body = state(db, self.p.cid, 'goldbody', {})
        self.assertEqual(value['rounds'], 1)
        self.assertEqual([(row['character_id'], row['rounds']) for row in rows], [(self.p.cid, 1)])
        self.assertGreater(body.get('exp', 0), 0)
        self.assertEqual(self.p.snapshot()['experience'], before)

    def test_rounds_from_the_previous_cycle_are_not_reused(self):
        from native946_baoxiang import progress

        with self.p.transaction() as db:
            save(db, self.p.cid, KEY, dict(cycle='2026-01-01', rounds=9, claimed=[1], rank_claimed=1))
            value = progress(db, self.p.cid)
        self.assertEqual((value['rounds'], value['claimed'], value['rank_claimed']), (0, [], 0))

    def test_rank_claim_requires_a_top15_place(self):
        with self.assertRaises(ValueError):
            claim_rank(self.g)
        with self.p.transaction() as db:
            rank_rows(db)
            db.execute(f'''INSERT INTO native_baoxiang_rounds(cycle,character_id,name,rounds,updated)
                           VALUES(?,?,?,?,?)''', (cycle_key(), self.p.cid, '测试角色', 7, 1))
        reply = claim_rank(self.g)
        self.assertTrue(any(packet.startswith(message_id(3706)) for packet in reply))
        with self.p.transaction(write=False) as db:
            titles = [row['name'] for row in db.execute(
                'SELECT name FROM native_hero_titles WHERE character_id=?', (self.p.cid,))]
            rows = rank_rows(db)
        self.assertEqual(titles, ['宝象镇国将军'])
        self.assertEqual([(row['character_id'], row['rounds']) for row in rows],
                         [(self.p.cid, 7)])
        with self.assertRaises(ValueError):
            claim_rank(self.g)


class RoundBattleTests(unittest.TestCase):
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
        for index in range(3):
            owner = 'baoxiang' + str(index)
            accounts.register(dict(username=owner, password='fixture-password'))
            character = self.characters.create(owner, '降妖测试' + str(index), 702)
            game = NativeGameplay(character, self.characters, lambda: ())
            game.source_port = 31000 + index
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
        self.assertEqual(len(self.svc.team(self.a.character['id'])['members']), 3)

    def buff(self, game):
        with game.progression.transaction() as db:
            db.execute('UPDATE characters SET level=120 WHERE id=?', (game.character['id'],))
            db.execute('UPDATE progression SET cor=1000,mag=1000,strength=1000,speed=1000 '
                       'WHERE character_id=?', (game.character['id'],))
        game.character['level'] = 120
        snapshot = game.progression.snapshot()
        game.progression.set_vitals(snapshot['hpmax'], snapshot['mpmax'])

    def fight(self, battle):
        for _ in range(100):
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

    def test_round_victory_counts_one_round_for_the_whole_party(self):
        from native946_baoxiang import BaoxiangBattle, battle_zone, progress

        self.team()
        for game in self.games:
            self.buff(game)
        battle = BaoxiangBattle(self.a, self.games, battle_zone(self.games))
        self.fight(battle)
        self.assertTrue(battle.state['victory'])
        for game in self.games:
            with game.progression.transaction(write=False) as db:
                value = progress(db, game.progression.cid)
                rows = rank_rows(db)
            self.assertEqual(value['rounds'], 1)
            self.assertIn(game.progression.cid, {row['character_id'] for row in rows})
            self.assertGreater(battle.state['rewards'][game.progression.cid]['experience'], 0)

    def test_first_three_rounds_use_the_double_policy(self):
        from native946_baoxiang import battle_zone

        self.team()
        for game in self.games:
            self.buff(game)
        fast = battle_zone(self.games)
        self.assertTrue(fast['doubled'])
        self.assertIn('双倍', fast['level_rewards']['policy'])
        for game in self.games:
            rounds_state(game.progression, 3)
        slow = battle_zone(self.games)
        self.assertFalse(slow['doubled'])
        self.assertEqual(slow['level_rewards']['hero']['experience'] * 2,
                         fast['level_rewards']['hero']['experience'])


if __name__ == '__main__':
    unittest.main()
