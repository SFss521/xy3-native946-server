"""九重幻境：原生领取、分层首领/守卫结算、积分宝箱与活动排行。"""
from datetime import datetime
from unittest.mock import patch
import unittest

from native946_activities import ACTIVITY_TIMEZONE
from native946_codec import message_id, number, packet
from native946_jiuchong import (
    BASE, CHESTS, KEY, MAX_LAYER, RANK_CONFIG, boss_score, claim_rank, claim_score,
    cycle_key, guardian_indexes, guardian_label, is_claim_time, is_open, menu,
    progress, rank_ready, rank_rows, ranks_panel, score_packet, status_text,
)
from native946_role_systems import save, state
import test_native946_tasks as task_fixtures


def state_with(p, **values):
    saved = dict(cycle=cycle_key(), layer=1, score=0, guardians={}, patrol=0,
                 claimed=[], rank_claimed=0, team=[])
    saved.update(values)
    with p.transaction() as db:
        save(db, p.cid, KEY, saved)


class ScheduleTests(unittest.TestCase):
    def test_original_window_is_thursday_evening(self):
        evening = datetime(2026, 12, 24, 20, 30, tzinfo=ACTIVITY_TIMEZONE)
        self.assertTrue(is_open(evening))
        self.assertTrue(is_claim_time(evening.replace(hour=23, minute=54)))
        self.assertFalse(is_open(evening.replace(hour=19)))
        self.assertFalse(is_open(evening.replace(hour=22)))
        self.assertFalse(is_claim_time(evening.replace(hour=23, minute=55)))
        self.assertFalse(is_open(datetime(2026, 12, 22, 20, 30, tzinfo=ACTIVITY_TIMEZONE)))
        self.assertIn('正在进行', status_text(evening))
        self.assertIn('20:00-22:00', status_text(evening.replace(hour=12)))

    def test_cycle_and_rank_settle_after_the_event_ends(self):
        thursday = datetime(2026, 12, 24, 20, 30, tzinfo=ACTIVITY_TIMEZONE)
        self.assertEqual(cycle_key(thursday), '2026-12-24')
        self.assertFalse(rank_ready(thursday))
        self.assertTrue(rank_ready(thursday.replace(hour=22)))
        self.assertTrue(rank_ready(thursday.replace(hour=23, minute=58)))
        self.assertTrue(rank_ready(datetime(2026, 12, 26, 10, 0, tzinfo=ACTIVITY_TIMEZONE)))

    def test_score_panel_payload_follows_the_two_field_protocol(self):
        empty = packet(4448, ['number', 'string'], [0, '{}'])
        self.assertEqual(score_packet(0, []), empty)
        body = score_packet(300, [2, 1, 2])
        self.assertEqual(body[:3], empty[:3])
        self.assertEqual(body[3:3 + len(number(300))], number(300))
        self.assertTrue(body.endswith(b'{[1]=1,[2]=1}'))

    def test_layers_expose_five_guardians_and_one_hundred_score(self):
        self.assertEqual(MAX_LAYER, 9)
        self.assertEqual(guardian_indexes(1), [1, 2, 3, 4, 5])
        self.assertEqual(guardian_indexes(9), [41, 42, 43, 44, 45])
        self.assertEqual([boss_score(layer) for layer in (1, 9)], [100, 100])
        self.assertIn('宫', guardian_label(1))
        self.assertEqual([chest['Score'] for chest in CHESTS], [200, 400, 600, 800])
        self.assertEqual(len(RANK_CONFIG), 30)


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p

    def test_giver_opens_the_five_original_options(self):
        menu(self.g, dict(scene_id=2416, npc_id=8_950_001))
        ops = [action['op'] for action in self.g.dialog_actions]
        self.assertEqual(ops, ['fight', 'help', 'ranks', 'score', 'close'])
        self.assertEqual({action['kind'] for action in self.g.dialog_actions}, {'jiuchong'})
        self.assertEqual(BASE['NpcMenu1'], '我要前往挑战')
        self.assertEqual(BASE['NpcMenu4'], '我要领取积分奖励')
        self.assertEqual(BASE['NpcMenu5'], '我再考虑下')
        self.assertIn('万妖塔中迷雾四起', BASE['NpcHeadMsg'])

    def test_score_chest_requires_score_then_grants_the_fixed_item(self):
        before = self.p.snapshot()
        with patch('native946_jiuchong.is_claim_time', lambda now=None: True):
            with self.assertRaises(ValueError):
                claim_score(self.g, 1)
            self.assertEqual(self.p.snapshot(), before)
            state_with(self.p, score=250)
            reply = claim_score(self.g, 1)
            with self.p.transaction(write=False) as db:
                counts = {row['type']: row['amount'] for row in db.execute(
                    'SELECT type,amount FROM inventory WHERE character_id=? AND type=?',
                    (self.p.cid, 47937))}
                saved = state(db, self.p.cid, KEY, {})
        self.assertTrue(any(packet.startswith(message_id(4448)) for packet in reply))
        self.assertEqual(counts, {47937: 1})
        self.assertEqual(saved['claimed'], [1])
        with patch('native946_jiuchong.is_claim_time', lambda now=None: True):
            with self.assertRaises(ValueError):
                claim_score(self.g, 1)
            with self.assertRaises(ValueError):
                claim_score(self.g, 0)

    def test_score_claim_is_closed_outside_the_claim_window(self):
        state_with(self.p, score=900)
        with patch('native946_jiuchong.is_claim_time', lambda now=None: False):
            with self.assertRaises(ValueError):
                claim_score(self.g, 1)

    def test_rank_claim_needs_a_settled_event_and_a_top_thirty_place(self):
        from native946_jiuchong import _upsert_rank

        with patch('native946_jiuchong.rank_ready', lambda now=None: False):
            with self.assertRaises(ValueError):
                claim_rank(self.g)
        with patch('native946_jiuchong.rank_ready', lambda now=None: True):
            with self.assertRaises(ValueError):
                claim_rank(self.g)
            with self.p.transaction() as db:
                _upsert_rank(db, self.p.cid, '测试角色', 800, 9, 1)
            reply = claim_rank(self.g)
            with self.p.transaction(write=False) as db:
                counts = {row['type']: row['amount'] for row in db.execute(
                    'SELECT type,amount FROM inventory WHERE character_id=? AND type=?',
                    (self.p.cid, 46669))}
                value = state(db, self.p.cid, KEY, {})
        self.assertTrue(any(packet.startswith(message_id(4447)) for packet in reply))
        self.assertEqual(counts, {46669: 2})
        self.assertEqual(value['rank_claimed'], 1)
        with patch('native946_jiuchong.rank_ready', lambda now=None: True):
            with self.assertRaises(ValueError):
                claim_rank(self.g)

    def test_ranks_panel_reports_my_place_and_page(self):
        from native946_jiuchong import _upsert_rank

        with self.p.transaction() as db:
            _upsert_rank(db, self.p.cid, '测试角色', 700, 8, 1)
            reply = ranks_panel(self.g, 1)
        panel = next(packet for packet in reply if packet.startswith(message_id(4449)))
        self.assertEqual(panel[:3], message_id(4449)[:3])
        self.assertIn(b'["Value"]=700', panel)
        self.assertEqual(rank_rows_count(self.p), 1)

    def test_previous_cycle_progress_is_not_reused(self):
        with self.p.transaction() as db:
            save(db, self.p.cid, KEY, dict(cycle='2026-01-01', layer=6, score=900, claimed=[1, 2],
                                           guardians={'1': [1, 2]}, patrol=10, rank_claimed=1))
            value = progress(db, self.p.cid)
        self.assertEqual((value['layer'], value['score'], value['claimed'], value['patrol']),
                         (1, 0, [], 0))
        self.assertEqual(value['guardians'], {})


def rank_rows_count(p):
    with p.transaction(write=False) as db:
        return len(rank_rows(db))


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.f = task_fixtures.TaskJournalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.g = self.f.g
        self.p = self.f.p

    def record(self, mode, layer, victory=True, index=1):
        from native946_jiuchong import _record_outcome

        class FakeBattle:
            games = {self.p.cid: self.g}
            zone = dict(jiuchong=dict(mode=mode, layer=layer, index=index))

        with self.p.transaction() as db:
            return _record_outcome(db, FakeBattle(), victory)

    def test_boss_victory_adds_the_layer_score_and_advances(self):
        result = self.record('boss', 1)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
            row = rank_rows(db)[0]
        self.assertEqual((value['layer'], value['score'], value['patrol']), (2, 100, 1))
        self.assertEqual((row['character_id'], row['score']), (self.p.cid, 100))
        self.assertTrue(any('第1层首领' in message for message in result['messages'].values()))

    def test_guardian_victory_costs_score_and_marks_the_guardian(self):
        state_with(self.p, score=100, layer=2)
        result = self.record('guardian', 2, index=3)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual(value['score'], 90)
        self.assertEqual(value['guardians'], {'2': [3]})
        self.assertEqual(value['layer'], 2)
        self.assertTrue(any('减少' in message for message in result['messages'].values()))

    def test_defeat_changes_neither_score_nor_layer(self):
        state_with(self.p, score=100, layer=3)
        result = self.record('boss', 3, victory=False)
        with self.p.transaction(write=False) as db:
            value = progress(db, self.p.cid)
        self.assertEqual((value['layer'], value['score']), (3, 100))
        self.assertEqual(result['messages'], {})


class BossBattleTests(unittest.TestCase):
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
            owner = 'jiuchong' + str(index)
            accounts.register(dict(username=owner, password='fixture-password'))
            character = self.characters.create(owner, '幻境测试' + str(index), 702)
            game = NativeGameplay(character, self.characters, lambda: ())
            game.source_port = 32000 + index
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

    def test_layer_boss_victory_counts_the_score_for_the_whole_party(self):
        from native946_jiuchong import JiuchongBattle, boss_zone

        self.team()
        for game in self.games:
            self.buff(game)
        zone = boss_zone(self.games, 1)
        battle = JiuchongBattle(self.a, self.games, zone)
        self.fight(battle)
        self.assertTrue(battle.state['victory'])
        for game in self.games:
            with game.progression.transaction(write=False) as db:
                value = progress(db, game.progression.cid)
                rows = rank_rows(db)
            self.assertEqual((value['layer'], value['score']), (2, 100))
            self.assertIn(game.progression.cid, {row['character_id'] for row in rows})
            self.assertGreater(battle.state['rewards'][game.progression.cid]['experience'], 0)

    def test_guardian_zone_uses_the_requested_guardian(self):
        from native946_jiuchong import guardian_zone

        zone = guardian_zone(self.games, 1, 2)
        self.assertEqual(zone['jiuchong'], dict(mode='guardian', layer=1, index=2))
        self.assertTrue(zone['enemies'][0]['name'].startswith('赐福守卫·'))


if __name__ == '__main__':
    unittest.main()
