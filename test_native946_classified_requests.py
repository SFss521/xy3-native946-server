"""Regression tests for the December 1 per-request catalog repairs."""
import unittest

from native946_codec import packet
from native946_game_login import message_id
from native946_guild_preferences import MATERIALS, serialized
from native946_login import string_field
from native946_panel_settings import saved_packets
from native946_role_systems import state
from test_native946_observed_requests import fields
import test_native946_wilderness_party as fixture
from test_native946_wilderness_party import mid


class ClassifiedRequests(unittest.TestCase):
    setUp = fixture.WildernessPartyTests.setUp
    call = fixture.WildernessPartyTests.call
    team = fixture.WildernessPartyTests.team

    def wire(self, game, request, types, values):
        return self.call(game,request,tail=packet(request,types,values)[len(message_id(request)):])

    def test_panel_settings_are_personal_and_restore(self):
        self.assertEqual(self.call(self.a,77), (packet(68,[('array','server_name_port_pair')],[[]]),))
        self.assertEqual(self.call(self.a,1376), (packet(1187,[('array','host_pair')],[[]]),))
        self.assertEqual(self.call(self.a,1749,1), (packet(1731,['byte'],[0]),))
        friend_icon=packet(105,['byte'],[1])
        self.assertEqual(saved_packets(self.a),(friend_icon,packet(1731,['byte'],[0])))
        self.assertEqual(saved_packets(self.b),(friend_icon,))
        self.assertEqual(mid(self.call(self.a,1749,2)[0]),98)
        types=['byte',('array','number')]
        self.assertEqual(self.wire(self.a,4277,types,[1,[]]),())
        self.assertEqual(self.wire(self.a,4277,types,[2,[300,100]]), (packet(4276,[types[1]],[[300,100]]),))
        self.assertEqual(self.wire(self.a,4277,types,[1,[]]),(packet(4276,[types[1]],[[300,100]]),))
        self.assertEqual(mid(self.wire(self.a,4277,types,[2,[123]])[0]),98)
        self.assertEqual(self.wire(self.b,4277,types,[1,[]]),())
        self.assertEqual(self.call(self.a,5125,1),(packet(5126,['number'],[1]),))
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(state(db,self.a.progression.cid,'native_panel_settings')['guide_rank_hidden'],1)
        self.assertEqual(self.wire(self.a,1363,[('array','number')],[[1,-2,3]]),())
        self.assertEqual(self.a.last_event,{'action':'client_configuration_received','fields':3})

    def test_profile_only_visible_worn_equipment(self):
        g=self.a
        snap=g.progression.snapshot()
        with g.progression.transaction() as db:
            row=db.execute('SELECT id FROM inventory WHERE character_id=? LIMIT 1',(g.progression.cid,)).fetchone()
            self.assertTrue(row)
            gear=row[0]
            db.execute('UPDATE inventory SET page=?,slot=99 WHERE id=?',(snap['equipment_page'],gear))
        cid=g.progression.cid
        frame,=self.call(g,3828,0,cid,gear)
        self.assertEqual(mid(frame),3827)
        self.assertEqual(mid(self.call(self.b,3828,0,cid,gear)[0]),98)
        self.assertEqual(mid(self.call(g,3828,1,cid,gear)[0]),98)
        with g.progression.transaction() as db:
            db.execute('UPDATE inventory SET page=0 WHERE id=?',(gear,))
        self.assertEqual(mid(self.call(g,3828,0,cid,gear)[0]),98)

    def test_guild_settings_publish_only_finished_catalog(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        self.assertEqual(mid(self.call(self.b,3372)[0]),98)
        with self.a.progression.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(42,'对照帮','',?,?,1,100,0)",(a,a))
            db.executemany('INSERT INTO native_guild_members(character_id,guild_id,joined) VALUES(?,42,0)',[(a,),(b,)])
        arr=('array','pair_number')
        pair=[dict(key=31,value=2)]
        self.assertEqual(mid(self.wire(self.b,2640,[arr],[pair])[0]),98)
        self.assertEqual(mid(self.wire(self.a,2640,[arr],[pair])[0]),2633)
        rows,=fields(self.call(self.b,2632)[0],2633,[arr])
        self.assertEqual(rows[0],pair[0])
        ids=sorted(MATERIALS)[:130]
        self.assertEqual(self.call(self.a,3375,1),())
        self.assertEqual(self.call(self.a,3373,tail=string_field(serialized(ids[:128]))),())
        self.assertEqual(self.call(self.a,3372),(packet(3371,['number'],[0]),))
        self.assertEqual(self.call(self.a,3373,tail=string_field(serialized(ids[128:]))),())
        outputs=self.call(self.a,3372)
        self.assertEqual([mid(i) for i in outputs],[3374,3374,3371])
        self.assertEqual(outputs[0],packet(3374,['string'],[serialized(ids[:128])]))
        self.assertEqual(outputs[-1],packet(3371,['number'],[1]))
        self.assertEqual(self.call(self.b,3372),(packet(3371,['number'],[0]),))
        self.assertEqual(mid(self.call(self.a,3373,tail=string_field('{}'))[0]),98)
        self.call(self.a,3375,0)
        self.assertEqual(mid(self.call(self.a,3373,tail=string_field('{[99999999]=true}'))[0]),98)
        self.assertEqual(self.call(self.a,3372),outputs)

    def test_team_assists_move_clear_and_invalidate(self):
        from native946_summons import STARTER_TYPE
        arr=('array','pair_number')
        sid=self.a.summons.acquire(STARTER_TYPE,'assist-fixture')
        self.a.summons.status(sid,2)
        self.assertEqual(mid(self.call(self.a,3556,2,sid)[0]),98)
        self.call(self.a,2042,self.a.progression.cid)
        def slots(slot):
            return fields(self.call(self.a,3556,slot,sid)[0],3554,[arr])[0]
        self.assertEqual(slots(2),[dict(key=2,value=sid)])
        self.assertEqual(slots(4),[dict(key=4,value=sid)])
        self.assertEqual(fields(self.call(self.a,3555,sid)[0],3554,[arr]),[[]])
        self.assertEqual(slots(2),[dict(key=2,value=sid)])
        self.call(self.a,2039,self.b.progression.cid)
        self.call(self.b,2038,self.a.progression.cid)
        self.assertEqual(mid(self.call(self.a,3556,2,sid)[0]),98)
        self.assertEqual(mid(self.call(self.b,3556,3,sid)[0]),98)
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_team_guardian_assists').fetchone()[0],0)

    def test_achievement_focus_persists_and_preview_is_single_claim(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        target=packet(4,['number','number'],[b,1])
        self.assertEqual(self.call(self.a,12,b,1),(target,))
        self.assertEqual(self.call(self.a,12,b,1),(target,))
        page=self.call(self.a,3483,b)[0]
        profile,follow,_,_=fields(page,3479,['achieve_show_info','number','string','string'])
        self.assertEqual((profile['fans_num'],follow),(1,1))
        self.assertEqual(mid(self.call(self.a,12,a,1)[0]),98)
        self.assertEqual(self.call(self.a,15,b,0,0),(packet(3480,['number']*4,[2,b,0,0]),))
        self.assertEqual(self.call(self.a,12,b,0),(packet(4,['number','number'],[b,0]),))
        from native946_achievements import TRANSFORM_REQUIREMENTS
        aid=2449801
        with self.a.progression.transaction() as db:
            db.execute('INSERT INTO native_transform_levels VALUES(?,1,?,0)',(a,TRANSFORM_REQUIREMENTS[aid]))
        self.assertEqual(mid(self.call(self.a,11,aid)[0]),98)
        preview,=self.call(self.a,13,aid)
        got,items=fields(preview,3,['number',('array','fresh_award_item')])
        self.assertEqual(got,aid)
        self.assertTrue(items[0]['Amount'])
        self.assertIn(6,[mid(f) for f in self.call(self.a,11,aid)])
        self.assertEqual(mid(self.call(self.a,11,aid)[0]),98)
        self.assertEqual(mid(self.call(self.a,13,aid)[0]),6)

    def test_friend_directory_opt_in_filter_and_checked_edits(self):
        dates=dict(year=2000,month=1,day=1,sheng=30,shi=1,sex=2)
        a=self.a
        b=self.b
        args=['byte']*4+['word']
        search=[2,0,150,30,65535]
        self.assertEqual(mid(self.wire(a,613,args,search)[0]),98)
        self.assertEqual(self.call(a,730)[0],packet(688,['mfriend_info'],[{}]))
        def submit(g,v):
            return self.wire(g,612,['mfriend_info'],[v])
        self.assertEqual(submit(a,dict(dates,sex=1)), (packet(688,['mfriend_info'],[dict(dates,sex=1)]),))
        self.assertEqual(fields(self.wire(a,613,args,search)[0],594,[('array','mfriend_result')]),[[]])
        self.assertEqual(submit(b,dates),self.call(b,730)[:1])
        self.assertEqual(submit(b,dates),self.call(b,730)[:1])
        result,=fields(self.wire(a,613,args,search)[0],594,[('array','mfriend_result')])
        self.assertEqual([r['id'] for r in result],[b.progression.cid])
        self.assertEqual(fields(self.wire(a,613,args,[2,1,2,30,1])[0],594,[('array','mfriend_result')]),[[]])
        self.assertEqual(mid(submit(b,dict(dates,shi=40000))[0]),98)
        self.assertEqual(mid(submit(b,dict(dates,day=2))[0]),98)
        self.assertEqual(self.call(b,730)[0],packet(688,['mfriend_info'],[dates]))
        with b.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=9999 WHERE id=?',(b.progression.cid,))
            db.execute('UPDATE native_friend_directory SET submitted=0 WHERE cid=?',(b.progression.cid,))
        self.assertEqual(mid(submit(b,dict(dates,day=2))[0]),98)
        self.assertEqual(self.call(b,730)[0],packet(688,['mfriend_info'],[dates]))
        with b.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=10000 WHERE id=?',(b.progression.cid,))
        edited=dict(dates,day=2)
        self.assertEqual(list(map(mid,submit(b,edited))),[688,695,98])
        self.assertEqual(submit(b,edited),self.call(b,730)[:1])
        self.assertEqual(fields(self.call(b,730)[0],688,['mfriend_info'])[0],edited)
        with b.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(b.progression.cid,)).fetchone()[0],0)

    def test_3960_reconnect_order_and_4260_real_guardian(self):
        from native946_summons import STARTER_TYPE
        g=self.a
        ids=[g.summons.acquire(STARTER_TYPE,'order-'+str(i)) for i in range(2)]
        self.assertEqual(self.call(g,3960,ids[1],1),())
        frame=next(f for f in g.summons.sync() if mid(f)==713)
        self.assertEqual([s['Id'] for s in fields(frame,713,[('array','summon_list')])[0]],ids[::-1])
        self.assertEqual(mid(self.call(g,3960,ids[0],3)[0]),98)
        self.assertEqual(mid(self.call(self.b,3960,ids[1],1)[0]),98)
        sid,data=fields(self.call(g,4260,ids[1])[0],4259,['number','summon_info'])
        self.assertEqual((sid,data['RecordId'],data['Type']),(ids[1],ids[1],STARTER_TYPE))
        self.assertEqual(mid(self.call(self.b,4260,ids[1])[0]),98)

    def test_4621_outfit_is_chosen_once_per_day(self):
        from native946_fashion_selection import on_login
        from native946_role_systems import day,save
        p=self.a.progression
        with p.transaction() as db:
            outfit=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,55000,25,1,1)',
                              (p.cid,)).lastrowid
        args=['number','number',('array','number')]
        self.assertEqual(self.wire(self.a,4621,args,[2,1,[55000]]),())
        self.assertEqual(self.call(self.a,4622,2),(packet(4620,args,[2,1,[55000]]),))
        self.assertEqual(mid(self.wire(self.b,4621,args,[2,1,[55000]])[0]),98)
        on_login(self.a)
        with p.transaction() as db:
            self.assertEqual(db.execute('SELECT page FROM inventory WHERE id=?',(outfit,)).fetchone()[0],25)
            cfg=state(db,p.cid,'fashion_show_selection')
            cfg['last_day']='2020-01-01'
            save(db,p.cid,'fashion_show_selection',cfg)
        on_login(self.a)
        with p.transaction() as db:
            self.assertEqual(tuple(db.execute('SELECT page,slot FROM inventory WHERE id=?',(outfit,)).fetchone()),(29,2))
            self.assertEqual(state(db,p.cid,'fashion_show_selection')['last_day'],day())
        self.assertEqual(self.wire(self.a,4621,args,[2,0,[]]),())
        self.assertEqual(self.call(self.a,4622,2),(packet(4620,args,[2,0,[]]),))

    def test_national_day_window_uses_published_deadline(self):
        from datetime import timedelta
        from native946_codec import number
        from native946_login import MessageReader
        from native946_national_day_painting import receive, START, END
        def message(mid,now):
            buf=number(1)*2 if mid==5452 else b''
            return fields(receive(self.a,mid,MessageReader(buf),now=now),98,['string','string','number','number'])[0]
        for request in (5451,5452,5453,5454):
            self.assertIn('08:30',message(request,START-timedelta(seconds=1)))
            self.assertIn('80级',message(request,START))
            self.assertIn('23:59',message(request,END))
            self.assertIn('23:59',fields(self.call(self.a,request,*((1,1) if request==5452 else ()))[0],98,['string','string','number','number'])[0])

    def test_local_scene_details_check_visibility(self):
        a,b=self.a,self.b
        b.character.update(map_id=a.character['map_id'],x=a.character['x'],y=a.character['y'])
        query=lambda: self.call(a,1646,b.progression.cid,0)[0]
        values,version=fields(query(),1615,['oci_player','number'])
        self.assertEqual((values['id'],values['name']),(b.progression.cid,b.character['name']))
        self.assertEqual(query(),self.call(a,1646,b.progression.cid,version)[0])
        b.character['x']+=100
        self.assertEqual(mid(query()),98)
        self.assertEqual(mid(self.call(a,1646,a.progression.cid,0)[0]),98)

    def test_guardian_shop_description_edit_and_public_view(self):
        from native946_afei_society import CHAMBER
        from native946_guardian_chamber import GuardianChamber
        from native946_world import world
        a,b=self.a,self.b
        actor=world().npc(*CHAMBER)
        for g in (a,b):
            g.character.update(map_id=CHAMBER[0],x=actor['x']//20,y=actor['y']//20)
        cid=a.progression.cid
        with a.progression.transaction() as db:
            db.execute('INSERT INTO native_guardian_shops(owner,open) VALUES(?,1)',(cid,))
        self.assertEqual(mid(GuardianChamber(a).execute(CHAMBER[1],dict(op='native_description'))[-1]),1818)
        GuardianChamber(b).execute(CHAMBER[1],dict(op='native_browse'))
        response=packet(1807,['number','string'],[cid,'猴儿精专柜'])
        self.assertEqual(self.call(a,1851,cid,tail=string_field('猴儿精专柜')),(response,))
        self.assertEqual(self.call(b,1844,cid),(response,))
        self.assertEqual(mid(self.call(b,1851,cid,tail=string_field('替换'))[0]),98)
        self.assertEqual(mid(self.call(a,1841,cid,1)[0]),1819)
        with a.progression.transaction() as db:
            db.execute('UPDATE native_guardian_shops SET open=0 WHERE owner=?',(cid,))
        self.assertEqual(mid(self.call(b,1844,cid)[0]),98)
        self.assertEqual(self.call(a,1844,cid),(response,))

    def test_competition_contacts_and_verifiable_service_windows(self):
        from unittest.mock import patch
        from datetime import datetime
        from native946_local_queries import CN_TIME
        reader_types=['number','number',('array','friend_pk_friend')]
        cid=self.b.progression.cid
        with self.a.progression.transaction() as db:
            db.execute('INSERT INTO native_contacts VALUES(?,?,1,?)',(self.a.progression.cid,cid,''))
        page,total,rows=fields(self.call(self.a,2622,1)[0],2614,reader_types)
        self.assertEqual((page,total,rows[0]['id'],rows[0]['encourage']),(1,1,cid,0))
        with self.a.progression.transaction() as db:
            db.execute('UPDATE native_contacts SET group_id=2 WHERE target_id=?',(cid,))
        self.assertEqual(fields(self.call(self.a,2622,1)[0],2614,reader_types),[1,1,[]])
        self.assertEqual(mid(self.call(self.a,2622,0)[0]),98)
        for hour,needle in ((18,'19:00'),(19,'跨服周常大厅'),(21,'跨服周常大厅'),(22,'19:00')):
            with patch('native946_local_queries.datetime') as clock:
                clock.now.return_value=datetime(2026,12,1,hour,tzinfo=CN_TIME)
                msg=fields(self.call(self.a,5501)[0],98,['string','string','number','number'])[0]
                self.assertIn(needle,msg)
        self.assertEqual(self.call(self.a,5420,2),())
        self.assertEqual(self.a.last_event,dict(action='client_download_channel',channel=2))
