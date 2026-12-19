"""Native session queries from the observed December 1 request inventory."""
import json
from pathlib import Path
from time import time
from unittest import TestCase
from unittest.mock import patch

from native946_codec import number, packet
from native946_game_login import message_id
from native946_login import MessageReader, string_field
from native946_observed_requests import TERRITORIES
from test_native946_mount_stunts import take_field
import test_native946_wilderness_party as fixture


def fields(frame, mid, types):
    prefix = message_id(mid)
    assert frame.startswith(prefix), (mid, frame[:8])
    reader = MessageReader(frame[len(prefix):])
    result = [take_field(reader, kind) for kind in types]
    reader.finish()
    return result


class ObservedWorldTests(TestCase):
    setUp = fixture.WildernessPartyTests.setUp
    call = fixture.WildernessPartyTests.call
    team = fixture.WildernessPartyTests.team

    def test_reports_are_one_way_and_validate_whole_frame(self):
        raw = string_field('operation') + number(-2) + string_field('sensitive') + bytes([1]) + string_field('private') + number(7)
        self.assertEqual(self.a.receive(3645, MessageReader(raw)), ())
        self.assertEqual(self.a.last_event, dict(action='client_sdk_report_received', operation_bytes=9,
                         report_id_present=True, message_count=1, client_result=-2, client_code=7))
        self.assertEqual(self.call(self.a, 3645, tail=raw[:-1])[0][0], 98)
        self.assertEqual(self.call(self.a, 917), ())
        self.assertEqual(self.a.last_event['character'], self.a.progression.cid)
        self.assertEqual(self.call(self.a, 917, 1)[0][0], 98)

    def test_map_queries_keep_unknown_territories_distinct(self):
        self.assertEqual(self.call(self.a, 2485, 2001), (packet(2476, ['number'] * 3 + ['string'], [2001, 0, 0, '']),))
        for scene in TERRITORIES | {-11}:
            self.assertEqual(self.call(self.a, 2485, scene)[0][0], 98)
        self.assertEqual(self.call(self.a, 2485, 2001, 42)[0][0], 98)

    def test_team_outside_instance(self):
        empty = packet(3870, [('array', 'pair_number')], [[]])
        self.assertEqual(self.call(self.a, 3875), (empty,))
        self.team()
        self.assertEqual(self.call(self.b, 3875), (empty,))
        self.b.character['map_id'] = 2442
        self.assertEqual(self.call(self.b, 3875)[0][0], 98)
        now = int(time())
        peer = self.b.progression.cid
        with self.b.progression.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(42,'对照帮','',?,?,1,100,0)", (peer,peer))
            db.execute('INSERT INTO native_guild_members(character_id,guild_id,joined) VALUES(?,42,?)',(peer,now-86400))
            db.execute('INSERT INTO native_guild_war_seasons VALUES(4,1,?,?,?,0,0)',(now-1000,now-500,now+1000))
            db.execute('INSERT INTO native_guild_war_signups VALUES(4,42,?,?)',(peer,now-750))
            db.execute('INSERT INTO native_guild_war_fixtures VALUES(4,42,?,1,8,8)',(now,))
        self.assertEqual(self.call(self.a, 3875)[0][0], 98)
        self.b.character['map_id'] = 2001
        self.assertEqual(self.call(self.a, 3875), (empty,))

    def test_four_reminder_types_and_daily_progress_bound_to_owner(self):
        from native946_npc_quests import day_key
        with self.a.progression.transaction() as db:
            db.execute('INSERT INTO native_npc_activity_progress(character_id,kind,day,completed) VALUES(?,?,?,?)',
                       (self.a.progression.cid, 'sanjie', day_key(), 3))
        for game, complete in ((self.a, '3'), (self.b, '0')):
            responses = [self.call(game, 1469, tail=string_field(kind))[0] for kind in ('Quit', 'ALL')]
            self.assertEqual(*responses)
            rows, _, _ = fields(responses[0], 1974, [('array', 'task_remind_info'), ('array', 'task_remind_extra_info'),
                                                        ('array', 'task_remind_extra_info')])
            self.assertEqual(next(r['complete_status'] for r in rows if r['name']=='三界令'), complete)
            daily = fields(self.call(game, 1469, tail=string_field('daily'))[0], 1291, ['string'] * 3)
            self.assertIn('今日完成 ' + complete + ' 环', daily[1])
            weekly = fields(self.call(game, 1469, tail=string_field('weekly'))[0], 1291, ['string'] * 3)
            self.assertIn('比武大会', weekly[1])
            self.assertNotIn('三界令', weekly[1])
        self.assertEqual(self.call(self.a, 1469, tail=string_field('unknown'))[0][0], 98)

    def test_exit_campaign_opt_in(self):
        filename = Path(self.temp.name)/'prompt.json'
        with patch('native946_observed_requests.PROMPT_FILE', filename):
            self.assertEqual(self.call(self.a, 3204), ())
            self.assertEqual(self.a.last_event['action'], 'exit_prompt_inactive')
            cfg = dict(tag='测试', interval=600, url_image='https://example.invalid/banner', url_web='https://example.invalid/news')
            filename.write_text(json.dumps(cfg), 'utf8')
            self.assertEqual(self.call(self.a, 3204), (packet(3203, ['string','number','string','string'], list(cfg.values())),))
            cfg['url_web']='file:///local'
            filename.write_text(json.dumps(cfg), 'utf8')
            self.assertEqual(self.call(self.a, 3204)[0][0], 98)

    def test_card_local_host_team_and_privacy(self):
        peer = self.b.progression.cid
        def card():
            return fields(self.call(self.a, 1404, peer, 0)[0], 1281, ['number','string','string','string','string',
                          'number','number','number','number','string','number','string','number','byte',
                          'number','number','number','number','number'])
        data = card()
        self.assertEqual((data[0], data[1], data[10], data[13], data[-1]), (peer, self.b.character['name'], 0, 1, 0))
        self.team()
        self.assertEqual(card()[-1], 1)
        self.call(self.b, 2044)
        self.assertEqual(card()[-1], 3)
        self.b._friend_visible=False
        self.assertEqual(card()[13], 0)
        self.assertEqual(self.call(self.a, 1404, peer, 9)[0][0], 98)
        self.assertEqual(self.call(self.a, 1404, 99999, 0)[0][0], 98)

    def test_own_profile_decodes_and_excludes_other_inventory(self):
        cid = self.a.progression.cid
        reply, = self.call(self.a, 3812, 0, cid)
        info, ride, gear, fashion = fields(reply, 3811, ['profile_info', 'crossrank_riderinfo',
                                          ('array','item_info'), ('array','item_info')])
        self.assertEqual((info['id'], info['name'], info['is_online']), (cid, self.a.character['name'], 1))
        self.assertEqual(info['level'], self.a.character['level'])
        self.assertEqual(ride['rider_shape'], 0)
        snap = self.a.progression.snapshot()
        self.assertEqual({i['id'] for i in gear}, {i['id'] for i in snap['items'] if i['page']==snap['equipment_page']})
        self.assertEqual({i['id'] for i in fashion}, {i['id'] for i in snap['items'] if i['page']==29})
        peer = self.b.progression.cid
        for game in (self.a, self.b):
            shown = fields(self.call(game, 3812, 0, peer)[0], 3811, ['profile_info','crossrank_riderinfo',
                           ('array','item_info'),('array','item_info')])
            self.assertEqual(shown[0]['name'], self.b.character['name'])
            self.assertEqual(shown[0]['hide_equip'], int(game is self.a))
            self.assertEqual(shown[0]['escore'], self.b.progression.attribute_values()['EquipScore'])
            if game is self.a:
                self.assertEqual(shown[2:], [[],[]])
        self.assertEqual(self.call(self.a, 3812, 15, cid)[0][0], 98)

    def test_assist_mode_entitlement_and_command_persistence(self):
        self.a.summons.claim_starter()
        sid = self.a.summons.snapshot()[0]['id']
        arr = ('array', 'number')
        def setcmd(game, normal, senior):
            payload = packet(3992, ['number', arr, arr], [sid, normal, senior])
            return self.call(game, 3992, tail=payload[len(message_id(3992)):])[0]
        def cmds(game=self.a):
            return fields(self.call(game, 3991, sid)[0], 3990, ['number', arr, arr, arr, 'number','number'])
        self.assertEqual(cmds()[2:4], [[], []])
        self.assertEqual(self.call(self.a, 3807, -1), (packet(3806, ['number']*2, [0,0]),))
        self.assertEqual(self.call(self.a, 3807, 1)[0][0], 98)
        self.assertEqual(self.call(self.b, 3991, sid)[0][0], 98)
        self.assertEqual(setcmd(self.b, [0], [])[0], 98)
        self.assertEqual(setcmd(self.a, [10], [-1]*5), self.call(self.a, 3991, sid)[0])
        self.assertEqual(setcmd(self.a, [10], [0])[0], 98)
        self.assertEqual(setcmd(self.a, [0, 10], [])[0], 98)
        with self.a.progression.transaction() as db:
            db.execute('INSERT INTO cosmetic_features VALUES(?,?,?,?)', (self.a.progression.cid,'auto_advanced',55577,int(time())+80000))
        self.assertEqual(self.call(self.a, 3807, 1), (packet(3806, ['number']*2, [1,1]),))
        setcmd(self.a, [0], [10,0,-1,10,-1])
        self.assertEqual(cmds()[2:4], [[0],[10,0,-1,10,-1]])
        self.assertEqual(setcmd(self.a, [999999], [])[0], 98)
        with self.a.progression.transaction() as db:
            db.execute("UPDATE cosmetic_features SET expires=1 WHERE character_id=? AND key='auto_advanced'",(self.a.progression.cid,))
        self.assertEqual(self.call(self.a, 3807, -1), (packet(3806, ['number']*2, [0,0]),))
        self.assertEqual(setcmd(self.a, [10], [0]*5)[0], 98)
        self.assertEqual(cmds()[2:4], [[0],[10,0,-1,10,-1]])
        from native946_gameplay import NativeGameplay
        reopened = NativeGameplay(dict(self.a.character), self.characters, lambda: ())
        self.assertEqual(cmds(reopened)[2:4], [[0],[10,0,-1,10,-1]])
