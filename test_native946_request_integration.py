"""December 1 request registry and world-state integration regressions."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from native946_codec import packet
from native946_guardian_flash import combat_order
from native946_login import string_field
import test_native946_mount_stunts as mounts
import test_native946_wilderness_party as wilderness


class WorldRequestTests(TestCase):
    setUp = wilderness.WildernessPartyTests.setUp
    call = wilderness.WildernessPartyTests.call

    def test_notices_read_each_request_and_reject_duplicate_ids(self):
        config = Path(self.temp.name) / 'notices.json'
        with patch('native946_client_reports.NOTICE_FILE', config):
            self.assertEqual(self.call(self.a, 106), (packet(101, [('array', 'notice_info')], [[]]),))
            rows = [{'id': 5, 'msg': '甲公告'}, {'id': 8, 'msg': '乙公告'}]
            config.write_text(json.dumps(rows), 'utf8')
            self.assertEqual(self.call(self.a, 106), (packet(101, [('array', 'notice_info')], [rows]),))
            config.write_text(json.dumps(rows * 2), 'utf8')
            self.assertEqual(self.call(self.a, 106)[0][0], 98)

    def test_time_and_one_way_reports(self):
        with patch('native946_client_reports.time', return_value=1800000000):
            self.assertEqual(self.call(self.a, 1345, -49), (packet(1317, ['number'], [1800000000]),))
        for mid, args, tail, event in [
                (909, (-75,), b'', {'action': 'client_life_report', 'sample': -75}),
                (1154, (2,), b'', {'action': 'advertisement_closed', 'button_type': 2}),
                (3205, (), string_field('返回'), {'action': 'exit_prompt_clicked', 'tag': '返回'})]:
            with self.subTest(mid=mid):
                self.assertEqual(self.call(self.a, mid, *args, tail=tail), ())
                self.assertEqual(self.a.last_event, event)

    def test_diagnostics_group_repeats_without_copying_content(self):
        raw = string_field('cashier') + string_field('preload')
        self.assertEqual(self.call(self.a, 1364, tail=raw), ())
        event = self.a.last_event.copy()
        self.assertEqual((event['category'], event['content_bytes']), ('cashier', 7))
        self.assertNotIn('preload', str(event))
        self.call(self.a, 1364, tail=raw)
        self.assertEqual(self.a.last_event, event)

    def test_private_text_delivery_and_blocked_recipient(self):
        from native946_friends import BLOCKED
        sender, peer = self.a.character['id'], self.b.character['id']
        tail = string_field('去长安组队') + string_field('{}')
        self.svc.drain(self.a)
        self.svc.drain(self.b)
        reply, = self.call(self.a, 111, 1, peer, tail=tail)
        self.assertEqual(reply[0], 94)
        self.assertEqual(self.svc.drain(self.b), (reply,))
        self.assertEqual(self.call(self.a, 111, 2, peer, tail=tail)[0][0], 98)
        self.assertEqual(self.call(self.a, 111, 1, peer, tail=string_field('物品') + string_field('{1}'))[0][0], 98)
        self.call(self.b, 599, sender, BLOCKED, 0)
        self.assertEqual(self.call(self.a, 111, 1, peer, tail=tail)[0][0], 98)
        self.assertEqual(self.svc.drain(self.b), ())

    def test_client_info_vectors_and_device_report(self):
        raw = bytes([2, 2, 3, 2]) + string_field('display') + string_field('')
        self.assertEqual(self.call(self.a, 1365, tail=raw), ())
        self.assertEqual(self.a.last_event['fields'], [{'type': 2, 'bytes': 7}, {'type': 3, 'bytes': 0}])
        self.assertEqual(self.call(self.a, 1365, tail=bytes([2, 2, 3, 1]) + string_field('bad'))[0][0], 98)
        raw = string_field('fixture') + string_field('folder') + string_field('id')
        self.assertEqual(self.call(self.a, 5459, tail=raw), ())
        self.assertEqual(self.a.last_event, {'action': 'client_device_report', 'info_bytes': 7,
                                           'has_directory': True, 'has_device_id': True})

    def test_facing_near_far_invalid_and_scene_snapshot(self):
        self.svc.drain(self.b)
        update = packet(1619, ['number', 'byte'], [self.a.character['id'], 3])
        self.call(self.a, 1649, tail=bytes([3]))
        self.assertEqual(self.svc.drain(self.b), (update,))
        self.assertIn(update, self.svc.scene_players(self.b))
        self.assertEqual(self.call(self.a, 1649, tail=bytes([8]))[0][0], 98)
        self.assertEqual(self.svc.drain(self.b), ())
        self.b.character['x'] += 150
        self.call(self.a, 1649, tail=bytes([5]))
        self.assertEqual(self.svc.drain(self.b), ())
        self.assertEqual(self.svc.scene_players(self.b), ())

    def test_flash_order_owner_fought_eligibility_and_combat(self):
        pets = [{'id': n, 'innate_skills': [{'stunt_id': skill}]} for n, skill in
                ((10, 4144), (20, 4630), (30, 222), (40, 4630))]
        def queue(first, last=()):
            return (packet(3760, [('array', 'number'), ('array', 'number')], [first, last]),)
        with patch.object(self.a.summons, 'snapshot', return_value=pets):
            self.assertEqual(self.call(self.a, 3761), queue([10, 20, 40]))
            self.assertEqual(self.call(self.a, 3762, 10, -1), queue([10, 20, 40]))
            self.assertEqual(self.call(self.a, 3762, 20, -1), queue([20, 10, 40]))
            self.assertEqual(self.call(self.a, 3762, 7000, 1), queue([20, 10, 40]))
            self.assertEqual(self.call(self.a, 3762, 10, 3)[0][0], 98)
            self.a.battle = {'participants': {10: {}}}
            self.assertEqual(self.call(self.a, 3761), queue([20, 40], [10]))
            self.assertEqual(self.call(self.a, 3762, 40, -1), queue([40, 20], [10]))
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual([p['id'] for p in combat_order(db, self.a.character['id'], pets)], [40, 10, 30, 20])
            self.assertEqual(combat_order(db, self.b.character['id'], pets), pets)


class OwnedRequestTests(TestCase):
    setUp = mounts.MountStuntTests.setUp
    send = mounts.MountStuntTests.send
    own_mount = mounts.MountStuntTests.own_mount
    bind = mounts.MountStuntTests.bind

    def test_flash_priority_drives_the_replacement_in_a_real_battle(self):
        from native946_role_battle import Runtime, solo_fighters
        from test_native946_innate_effects import AlwaysProc
        first = self.s.acquire(3356, 'order-first')
        second = self.s.acquire(3356, 'order-second')
        self.s.status(self.sid, 1)
        original_snapshot = self.s.snapshot
        def snapshot():
            rows = original_snapshot()
            for pet in rows:
                if pet['id'] in (first, second):
                    pet['innate_skills'] = [{'stunt_id': 4144}]
            return rows
        with patch.object(self.s, 'snapshot', side_effect=snapshot):
            self.send(3762, second, -1)
            self.g.begin_battle()
            fighters = solo_fighters(self.g)
            runtime = Runtime(fighters, {self.p.cid: self.g}, 1, AlwaysProc(), self.g.battle)
            with self.p.transaction() as db:
                runtime.db = db
                runtime.flash_guardian(fighters[self.sid])
            self.assertEqual(self.g.battle['pet']['id'], second)
            self.assertIn(second, self.g.battle['participants'])
            self.assertNotIn(first, self.g.battle['participants'])

    def test_active_guardian_tip_follows_binding_and_rest(self):
        from native946_mall_uses import DATA
        from native946_mount_growth import NAMES
        from native946_mount_stunts import DIRECTION, MOUNT
        self.s.status(self.sid, 1)
        empty = packet(2282, ['string'], [''])
        self.assertEqual(self.send(2320), empty)
        self.own_mount()
        self.bind(self.sid)
        expected = '#r管制坐骑：' + DATA['mounts'][MOUNT - 1]['name'] + '（' + NAMES[DIRECTION] + '）'
        self.assertEqual(self.send(2320), packet(2282, ['string'], [expected]))
        self.s.status(self.sid, 2)
        self.assertEqual(self.send(2320), empty)

    def test_artifact_tooltip_tracks_equipped_item(self):
        from native946_role_battle import description, LIULI_LAMP
        from native946_role_systems import save
        self.assertEqual(self.send(3014), packet(304, ['string'], ['']))
        with self.p.transaction() as db:
            item = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,47800,34,4,1)',
                              (self.p.cid,)).lastrowid
            save(db, self.p.cid, 'artifacts', {'item_progress': {str(item): {'grade': 3}}})
        text = '琉璃灯：' + description(LIULI_LAMP, {'role_artifacts': {'琉璃灯': 3}})
        self.assertEqual(self.send(3014), packet(304, ['string'], [text]))
        with self.p.transaction() as db:
            db.execute('UPDATE inventory SET page=1700 WHERE id=?', (item,))
        self.assertEqual(self.send(3014), packet(304, ['string'], ['']))
