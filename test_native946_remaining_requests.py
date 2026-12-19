import unittest
from datetime import datetime
from unittest.mock import patch

from native946_codec import number, packet, text_notice
from native946_local_queries import CN_TIME
from native946_role_systems import save
from test_native946_observed_requests import fields
import test_native946_wilderness_party as fixture


class RemainingRequestTests(unittest.TestCase):
    setUp = fixture.WildernessPartyTests.setUp
    call = fixture.WildernessPartyTests.call

    def test_exp_belongs_to_character_and_creation_retries_preserve_it(self):
        role = self.a.character
        self.assertEqual(self.call(self.a, 3270), (packet(3269, ['number'] * 2, [0, 0]),))
        with self.a.progression.transaction() as db:
            save(db, role['id'], 'activity_reserve_exp', {'user_exp': 100000, 'summon_exp': 325})
        self.characters.create(role['owner'], role['name'], role['role_id'])
        self.assertEqual(self.call(self.a, 3270), (packet(3269, ['number'] * 2, [100000, 325]),))
        self.assertEqual(self.call(self.b, 3270), (packet(3269, ['number'] * 2, [0, 0]),))
        with self.a.progression.transaction() as db:
            db.execute('DELETE FROM native_role_system_state WHERE character_id=? AND system=?',
                       (role['id'], 'activity_reserve_exp'))
        self.characters.create(role['owner'], role['name'], role['role_id'])
        self.assertEqual(self.call(self.a, 3270)[0][0], 98)
        with self.a.progression.transaction() as db:
            save(db, role['id'], 'activity_reserve_exp', {'user_exp': 1})
        self.assertEqual(self.call(self.a, 3270)[0][0], 98)
        self.assertEqual(self.call(self.a, 3270, 1)[0][0], 98)

    def test_sworn_roster_and_invitation_require_current_membership_and_consent(self):
        a, b = self.a.character, self.b.character
        invite = bytes([1]) + number(b['id'])
        empty = packet(3568, [('array', 'pair_string')], [[]])
        self.assertEqual(self.call(self.a, 3570)[0], empty)
        self.assertEqual(self.call(self.a, 3569, tail=invite)[0][0], 98)
        self.assertIsNone(self.svc.team(a['id']))
        with self.a.progression.transaction() as db:
            db.executemany('INSERT INTO native_sworn_members VALUES(?,?,?)',
                           [(a['id'], 101, 2), (b['id'], 101, 1)])
        (members,) = fields(self.call(self.a, 3570)[0], 3568, [('array', 'pair_string')])
        self.assertEqual([m['key'] for m in members], [b['id']])
        self.assertIn(b['name'], members[0]['value'])
        self.call(self.a, 3569, tail=invite)
        self.assertIn(packet(2020, ['number', 'string'], [a['id'], a['name']]), self.svc.drain(self.b))
        self.assertIsNone(self.svc.team(b['id']))
        self.call(self.b, 2038, a['id'])
        self.assertEqual(len(self.svc.team(a['id'])['members']), 2)
        with self.a.progression.transaction() as db:
            db.execute('DELETE FROM native_sworn_members WHERE character_id=?', (b['id'],))
        self.assertEqual(self.call(self.a, 3570)[0], empty)
        self.assertIn(text_notice('只能邀请本角色已登记的结拜成员。'), self.call(self.a, 3569, tail=invite))
        self.assertNotIn(packet(2020, ['number', 'string'], [a['id'], a['name']]), self.svc.drain(self.b))

    def test_observation_never_changes_world_position_without_viewer(self):
        old = tuple(self.a.character[key] for key in ('map_id', 'x', 'y'))
        for args in ((20, 30, old[0]), (20, 30, 2397), (-1, 30, old[0]), (0, 1, old[0], 4)):
            self.assertEqual(self.call(self.a, 2785, *args)[0][0], 98)
        self.assertEqual(tuple(self.a.character[key] for key in ('map_id', 'x', 'y')), old)
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(tuple(db.execute('SELECT map_id,x,y FROM characters WHERE id=?',
                                              (self.a.character['id'],)).fetchone()), old)
        self.a.character['map_id'] = 2386
        self.assertIn(text_notice('当前没有可核实的本帮观战场次，无法进行观战瞬移。'),
                      self.call(self.a, 2785, 20, 30, 2386))
        self.assertEqual((self.a.character['x'], self.a.character['y']), old[1:])

    def test_hujia_preview_only_for_owner_and_correct_native_kind(self):
        pet = self.a.summons.acquire(3392, 'fixture_hujia')
        ordinary = self.a.summons.claim_starter()
        for game, sid, op in ((self.b, pet, 1), (self.a, ordinary, 1), (self.a, pet, 2), (self.a, pet, 0)):
            self.assertEqual(self.call(game, 737, sid, tail=bytes([op]))[0][0], 98)
        title, body = fields(self.call(self.a, 737, pet, tail=b'\x01')[0], 227, ['string', 'string'])
        self.assertIn('预览', title)
        self.assertIn('五方狮伶', body)
        self.assertIn('铭刻', body)
        self.assertEqual(self.a.summons.get(pet)['type'], 3392)

    def test_vote_rules_anchor_to_server_week(self):
        with patch('native946_local_queries.datetime') as clock:
            for stamp, expected in ((datetime(2026, 12, 1, tzinfo=CN_TIME), '11月30日'),
                                    (datetime(2026, 12, 7, tzinfo=CN_TIME), '12月07日')):
                clock.now.return_value = stamp
                title, body = fields(self.call(self.a, 4759)[0], 227, ['string', 'string'])
                self.assertIn('投票规则', title)
                self.assertIn(expected, body)
                self.assertIn('尚缺本期候选', body)
