"""Regression coverage through the Classic 946 authenticated request dispatcher."""
import unittest

from native946_campaign import REVIEW_CHAPTERS
from native946_codec import packet
import test_native946_classified_requests as fixture
from test_native946_observed_requests import fields
from test_native946_wilderness_party import mid


class ScreenshotRequests(unittest.TestCase):
    setUp = fixture.ClassifiedRequests.setUp
    call = fixture.ClassifiedRequests.call
    wire = fixture.ClassifiedRequests.wire

    def test_friend_home_shows_live_furnace_grade_without_private_data(self):
        from native946_home_furnace import KEY, NAMES
        from native946_role_systems import save
        p, q = self.a.progression, self.b.progression
        result = ['number','string','number','string','number','number','string','string','string','number','number','string']
        def get():
            frame = next(f for f in self.call(self.a,736,q.cid) if mid(f)==691)
            return fields(frame,691,result)
        self.assertEqual(get()[-1],'')
        with p.transaction() as db:
            db.execute('INSERT INTO native_housing_lots(land,owner,expires,occupied) VALUES(4,?,0,1)',(q.cid,))
            save(db,q.cid,KEY,dict(grade=3,practice=1234,charge=6543,learned=[],job=None))
        home=get()
        self.assertEqual((home[0],home[2],home[-1]),(q.cid,4,NAMES[2]))
        self.assertNotIn('6543',str(home))
        with p.transaction() as db:
            db.execute('DELETE FROM native_housing_lots WHERE owner=?',(q.cid,))
        self.assertEqual(get()[-1],'')

    def test_growth_guide_two_ranked_roles_cooldown_hide_and_gear(self):
        from unittest.mock import patch
        from native946_lua_values import table
        from native946_growth_assessment import eligible_plans
        from native946_observed_requests import profile_details
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        self.assertEqual(mid(self.call(a,5122)[0]),98)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=140 WHERE id IN (?,?)',(p.cid,q.cid))
            for role in (p,q):
                db.execute('INSERT INTO cultivation_state(character_id,rebirth,ascension) VALUES(?,2,1) ON CONFLICT(character_id) DO UPDATE SET rebirth=2,ascension=1',(role.cid,))
            db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',('wild:guide',p.owner,p.cid,1,10,0,1800000000))
            db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',('wild:old-guide',p.owner,p.cid,1,10,0,1700000000))
            from native946_inventory import active_page
            db.execute('DELETE FROM inventory WHERE character_id=? AND page=? AND slot=1',(p.cid,active_page(db,p.cid)))
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,5000,?,1,1)',(p.cid,active_page(db,p.cid)))
        plans=eligible_plans(profile_details(a,0,p.cid,include_equipment=False)[0])
        self.assertTrue(plans)
        main=['profile_info','number','number']+['string']*4
        with patch('native946_growth_assessment.time',return_value=1800000000) as clock:
            for game in (a,b):
                _,plan,stamp,raw,top,_,_=fields(self.call(game,5122)[0],5121,main)
                self.assertIn(plan,plans)
                self.assertEqual(stamp,clock.return_value)
                self.assertEqual(table(raw)['TotalScore'],sum(sum(v.values()) for v in table(raw).values() if isinstance(v,dict)))
                self.assertIn('SchoolSkill',table(top))
            self.assertEqual(mid(self.call(a,5122)[0]),98)
            self.assertEqual(fields(self.call(a,5124,plan)[0],5121,main)[2],clock.return_value)
            ranktypes=['number']*4+[('array','string')]
            ranked=fields(self.call(a,5116,plan,1,10)[0],5114,ranktypes)
            self.assertEqual(ranked[:4],[plan,1,10,2])
            self.assertEqual({table(r)[2] for r in ranked[-1]},{p.cid,q.cid})
            line=fields(self.call(a,5117,plan)[0],5115,['number','string'])[1]
            self.assertEqual(table(line)[2],p.cid)
            for which in (plan,-1):
                own,other=fields(self.call(a,5119,which,q.cid,0)[0],5118,['guide_system_player_tbl']*2)
                self.assertEqual((own['id'],other['id']),(p.cid,q.cid))
            self.assertEqual(mid(self.call(a,5119,plan,q.cid,100)[0]),98)
            self.call(b,5125,1)
            masked=fields(self.call(a,5116,plan,1,10)[0],5114,ranktypes)[-1]
            hidden=next(table(r) for r in masked if table(r)[8])
            self.assertEqual((hidden[2],hidden[3],hidden[4],hidden[6]),(0,0,'******','******'))
            self.assertEqual(mid(self.call(a,5119,plan,q.cid,0)[0]),98)
            self.assertEqual(mid(self.call(a,5116,plan,1,11)[0]),98)
            equip=fields(self.call(a,5127,plan)[0],5128,['number','string','string'])
            self.assertEqual(equip[0],plan)
            self.assertIn('["DefAll"]=2',equip[1])
            self.assertIn('["TotalScore"]=101',equip[1])
            self.assertIn('["DefAll"]',equip[2])
            chart=fields(self.call(a,5123)[0],5120,['string','string'])
            self.assertEqual(sum(table(chart[0]).values()),1)
            self.assertEqual(sum(table(chart[1]).values()),0)
            clock.return_value+=600
            self.assertEqual(mid(self.call(a,5122)[0]),5121)

    def test_rank_snapshot_wallet_settlement_and_title_expiration(self):
        from unittest.mock import patch
        from native946_benefit_ranks import BEGIN,DAY,standing
        from native946_hero_titles import HeroTitles,current
        from native946_cosmetics import spend_currency
        a,b=self.a,self.b;p=a.progression;q=b.progression
        open_at=BEGIN+6*DAY
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=90 WHERE id IN (?,?)',(p.cid,q.cid))
            for role in (p,q):
                db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,10000) ON CONFLICT(owner) DO UPDATE SET yubo=10000',(role.owner,))
            with patch('native946_benefit_ranks.time',return_value=open_at):
                spend_currency(db,p.owner,'yubo',500,cid=p.cid)
                spend_currency(db,q.owner,'yubo',1000,cid=q.cid)
                with self.assertRaises(ValueError):spend_currency(db,p.owner,'yubo',50000,cid=p.cid)
            # Define the initial history as well, independently of the wall clock running the fixture.
            db.execute('UPDATE native_benefit_grades SET stamp=? WHERE cid IN (?,?) AND grade<90',(BEGIN,p.cid,q.cid))
            # Set exact arrival times in isolated history; a later level may change the next period only.
            db.execute('UPDATE native_benefit_grades SET stamp=? WHERE cid=? AND grade=90',(BEGIN+2*DAY,p.cid))
            db.execute('UPDATE native_benefit_grades SET stamp=? WHERE cid=? AND grade=90',(BEGIN+DAY,q.cid))
            db.execute('INSERT INTO native_benefit_grades(cid,grade,stamp) VALUES(?,?,?)',(p.cid,101,BEGIN+8*DAY))
        with patch('native946_server_benefits.time',return_value=open_at) as now:
            for request,native in ((3916,3915),(5392,5374)):
                packets=self.call(a,request)
                self.assertEqual(mid(packets[-1]),native)
            self.assertEqual(mid(self.call(a,5385)[0]),98)
            self.assertEqual(mid(self.call(a,3927)[0]),98)
            self.assertEqual(list(map(mid,self.call(a,5387,0))),[5376,5374])
            now.return_value=BEGIN+7*DAY
            self.assertIn(5374,list(map(mid,self.call(a,5385))))
            self.assertEqual(mid(self.call(a,5385)[0]),98)
            with p.transaction(write=False) as db:
                self.assertEqual(tuple(db.execute("SELECT period,position FROM native_benefit_rank_claims WHERE kind='featured' AND cid=?",(p.cid,)).fetchone()),(1,2))
                self.assertIn('登霄平云',[r['name'] for r in HeroTitles(a).rows(db)])
                self.assertEqual([r['cid'] for r in standing(db,'featured',1,int(now.return_value))][:2],[q.cid,p.cid])
            now.return_value=BEGIN+14*DAY
            for request,expected in ((3927,3915),(5385,5374)):
                self.assertIn(expected,list(map(mid,self.call(a,request))))
                self.assertEqual(mid(self.call(a,request)[0]),98)
            with p.transaction() as db:
                self.assertEqual(tuple(db.execute("SELECT period,position FROM native_benefit_rank_claims WHERE kind='new' AND cid=?",(p.cid,)).fetchone()),(1,2))
                self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=65659',(p.cid,)).fetchone()[0],1)
                self.assertEqual(db.execute('SELECT position FROM native_benefit_rank_claims WHERE kind=? AND period=2 AND cid=?',('featured',p.cid)).fetchone()[0],1)
                db.execute('INSERT OR REPLACE INTO native_hero_title_state VALUES(?,?,?)',(p.cid,'登霄平云',''))
                with patch('native946_hero_titles.time',return_value=BEGIN+14*DAY):
                    self.assertEqual(current(db,p.cid)['title'],'')
                    self.assertNotIn('登霄平云',[r['name'] for r in HeroTitles(a).rows(db)])
                    self.assertIn('凌绝云巅',[r['name'] for r in HeroTitles(a).rows(db)])
        with patch('native946_server_benefits.time',return_value=BEGIN+22*DAY):
            self.assertEqual(mid(self.call(b,3927)[0]),98)

    def test_featured_weekly_sale_tickets_activity_draw_and_reward_mail(self):
        from unittest.mock import patch
        from native946_weekly_blessing import FIRST_MONDAY,ROUND_TIMES,WEEK,RULES,maintain,online_bonus
        from native946_server_benefits import START,BOOKS
        from native946_login import string_field
        a,b=self.a,self.b;p=a.progression
        stamp=int(START.timestamp())+3600
        first=FIRST_MONDAY+ROUND_TIMES[0]
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=100 WHERE id IN (?,?)',(p.cid,b.progression.cid))
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,10000) ON CONFLICT(owner) DO UPDATE SET yubo=10000',(p.owner,))
        with patch('native946_server_benefits.time',return_value=stamp) as sale,patch('native946_weekly_blessing.time',return_value=stamp) as now:
            for icon,expected in ((100,3917),(151,5368),(152,5375)):
                self.assertEqual(mid(self.call(a,1390,icon)[0]),expected)
            self.assertEqual(mid(self.call(a,5384)[0]),5373)
            for _ in range(2):self.assertIn(5373,list(map(mid,self.call(a,5383,1))))
            self.assertEqual(mid(self.call(b,5383,3)[0]),98)
            self.assertEqual(mid(self.call(b,5371)[0]),5368)
            self.assertEqual(mid(self.call(a,5369)[0]),5366)
            self.assertEqual(mid(self.call(a,5370)[0]),5367)
            with p.transaction() as db:
                count=db.execute('SELECT cid,count(*) FROM native_blessing_tickets GROUP BY cid').fetchall()
                self.assertEqual([tuple(r) for r in count],[(p.cid,1)])
                price=BOOKS['featured']['GiftConfig'][0]['Gift1Cost']
                self.assertEqual(db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0],10000-price)
                # Real settled receipts across four days; each day caps this source at 250.
                for day in range(4):
                    for n in range(8):
                        db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',
                            (f'dungeon:blessing-{day}-{n}',b.progression.owner,b.progression.cid,1,50,0,stamp+86400*day))
                db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',
                    ('dungeon:after-cutoff',b.progression.owner,b.progression.cid,1,50,0,first+1))
            sale.return_value=now.return_value=first
            self.assertEqual(mid(self.call(a,5383,2)[0]),98)
            self.assertFalse(online_bonus(a,first))
            self.assertFalse(online_bonus(a,first+59))
            self.assertTrue(online_bonus(a,first+60))
            self.assertFalse(online_bonus(a,first+60))
            self.assertFalse(online_bonus(a,first+7206))
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT last_minute FROM native_blessing_online_minutes WHERE cid=?',(p.cid,)).fetchone()[0],1)
            # Only the first drawing is due; all later drawings are recovered after a gap.
            self.call(a,5371)
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM native_blessing_rounds WHERE result IS NOT NULL').fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM native_blessing_tickets WHERE cid=? AND kind='grade'",(b.progression.cid,)).fetchone()[0],0)
            # 750 weekly points in slot 6 above. One more real source puts the role over 1,000.
            # Use the following week to verify the threshold and the Sunday cutoff independently.
            sale.return_value=now.return_value=FIRST_MONDAY+WEEK+60
            maintain(a,now.return_value)
            self.assertEqual(mid(self.call(b,5371)[0]),5368)
            self.assertIn(5373,list(map(mid,self.call(a,5383,1))))
            with p.transaction() as db:
                old=db.execute('SELECT * FROM native_reward_mail WHERE recipient=? ORDER BY id',(p.cid,)).fetchall()
                self.assertEqual(len(old),10)
                self.assertEqual([r['item_type'] for r in old],[r['ItemType'] for r in RULES['DrawConfig']])
                self.assertTrue(all(r['template']==RULES['mail']['template'] for r in old))
                self.assertEqual(len({r['origin'] for r in old}),10)
                for day in range(3):
                    for n in range(10):
                        for typ in ('dungeon','local-dungeon'):
                            db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',
                               (f'{typ}:week2-{day}-{n}',b.progression.owner,b.progression.cid,1,50,0,int(now.return_value)+day*86400))
                first_mail=old[0]['id']
            self.call(a,4138,tail=string_field(str(first_mail)))
            self.call(a,4138,tail=string_field(str(first_mail)))
            now.return_value=FIRST_MONDAY+WEEK+3*86400
            self.call(b,5371);self.call(b,5371)
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM native_blessing_tickets WHERE week=? AND cid=? AND kind=?',(FIRST_MONDAY+WEEK,b.progression.cid,'grade')).fetchone()[0],1)
                self.assertEqual(db.execute('SELECT claimed FROM native_reward_mail WHERE id=?',(first_mail,)).fetchone()[0],1)
                self.assertEqual(db.execute('SELECT count(*) FROM native_reward_mail').fetchone()[0],10)

    def test_server_benefit_funds_sales_signin_and_account_debits(self):
        from unittest.mock import patch
        from native946_server_benefits import START,KEY,BOOKS,role
        from native946_realm_help import show
        a=self.a;p=a.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=100 WHERE id=?',(p.cid,))
            db.execute("INSERT OR REPLACE INTO cosmetic_features(character_id,key,value,expires) VALUES(?,'bag_item',3,0)",(p.cid,))
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,10000) ON CONFLICT(owner) DO UPDATE SET yubo=10000',(p.owner,))
        def balance():
            with p.transaction(write=False) as db:return db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0]
        def counts(kind):
            with p.transaction(write=False) as db:return db.execute('SELECT coalesce(sum(amount),0) FROM inventory WHERE character_id=? AND type=?',(p.cid,kind)).fetchone()[0]
        first=START.timestamp()+3600
        with patch('native946_server_benefits.time',return_value=first) as clock:
            self.assertEqual(mid(show(a,'new_benefits')),3917)
            self.assertEqual(mid(show(a,'featured_benefits')),5375)
            self.assertEqual(mid(self.call(a,3919,1)[0]),3918)
            self.assertEqual(mid(self.call(a,5386,1)[0]),5377)
            self.assertIn(3910,list(map(mid,self.call(a,3912,1))))
            self.assertEqual(counts(6782),5)
            self.assertEqual(counts(80476),0)
            self.call(a,3912,1)
            self.call(a,3913);self.call(a,3913)
            self.call(a,3912,1)
            self.assertEqual((counts(6782),counts(80476),balance()),(5,1,9000))
            self.call(a,5382,1);self.call(a,5381,1,1)
            self.assertEqual((counts(45213),balance()),(10,8020))
            self.assertEqual(mid(self.call(a,5382,2)[0]),98)
            self.assertEqual(mid(self.call(a,3912,3)[0]),98)
            self.assertEqual(mid(self.call(a,3920,2)[0]),3907)
            for _ in range(2):
                receipt=next(m for m in self.call(a,3908,1) if mid(m)==3906)
                self.assertEqual(list(fields(receipt,3906,['number','number'])),[1,1])
            self.assertEqual(balance(),7970)
            for _ in range(2):
                receipt=next(m for m in self.call(a,4280,1) if mid(m)==4278)
                self.assertEqual(list(fields(receipt,4278,['number','number'])),[1,1])
            self.assertEqual(balance(),5782)
            self.call(a,4382,1);self.call(a,4382,2)
            self.assertEqual(balance(),5482)
            self.assertEqual(mid(self.call(a,5387,4)[0]),5379)
            for mid_open,claim,unlock,expected in [(3920,4385,4386,4383),(5387,5388,5390,5378)]:
                self.assertEqual(mid(self.call(a,mid_open,5)[0]),expected)
                self.assertEqual(mid(self.call(a,claim,2)[0]),98)
                self.assertIn(expected,list(map(mid,self.call(a,claim,1))))
                self.call(a,unlock);self.call(a,claim,1)
            self.assertEqual(balance(),2906)
            clock.return_value=first+2*86400
            with patch('native946_liveness.total',return_value=240):
                self.assertIn(4383,list(map(mid,self.call(a,4384))))
                self.assertIn(5378,list(map(mid,self.call(a,5389))))
            with p.transaction(write=False) as db:
                self.assertEqual(role(db,p.cid,'new')['sign']['makeup'],[3])
                self.assertEqual(role(db,p.cid,'featured')['sign']['makeup'],[3])
            clock.return_value=first+31*86400
            self.assertEqual(mid(self.call(a,3913)[0]),98)
            self.assertEqual(balance(),2906)

    def test_old_team_board_join_rules_report_and_world_shout(self):
        from native946_team_history import KEY
        from native946_story_comments import table_wire
        from native946_role_systems import state
        from native946_realm_help import show
        from native946_legacy_team_platform import TASKS
        a,b=self.a,self.b;p=a.progression;q=b.progression
        self.assertEqual(len(TASKS),18)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=110 WHERE id IN (?,?)',(p.cid,q.cid))
        self.assertEqual(mid(show(a,'legacy_team_board')),3220)
        self.assertIn(3218,list(map(mid,self.call(a,3226,3,80,0))))
        service=a.party_service
        tid=service.team(p.cid)['id']
        def matches():
            frames=self.call(b,3224,3,1)
            return fields(next(f for f in frames if mid(f)==3220),3220,['number']*3+['string','number'])
        view=matches()
        self.assertIn('PlatformIdx',view[3]);self.assertIn(table_wire(a.character['name']),view[3])
        self.assertIn(3218,list(map(mid,self.call(a,3223,3,185,0))))
        self.assertEqual(mid(self.call(b,3225,tid)[0]),98)
        self.call(a,3223,3,0,300000)
        self.assertEqual(mid(self.call(b,3225,tid)[0]),98)
        self.call(a,3223,3,0,0)
        self.call(b,3225,tid)
        self.assertIn((p.cid,q.cid),service.applications)
        self.assertIsNone(service.team(q.cid))
        self.assertIn(95,list(map(mid,self.call(a,3229))))
        self.assertIn(95,list(map(mid,service.drain(b))))
        self.assertEqual(mid(self.call(a,3229)[0]),98)
        self.call(a,3221)
        self.assertNotIn('PlatformIdx',matches()[3])
        self.call(b,3227,3,0);self.assertIn(q.cid,service.legacy_team_waiters)
        self.call(b,3222);self.assertNotIn(q.cid,service.legacy_team_waiters)
        self.call(b,3227,3,1);self.call(a,3226,3,0,0)
        self.assertEqual(service.team(q.cid)['leader_id'],p.cid)
        self.assertNotIn((p.cid,q.cid),service.applications)
        self.assertNotIn(q.cid,service.legacy_team_waiters)
        frames=self.wire(b,4422,['number',('array','number')],[4,[]])
        history=fields(next(f for f in frames if mid(f)==4419),4419,['string'])[0]
        self.assertIn(table_wire(a.character['name']),history)
        self.assertEqual(mid(self.wire(b,4423,['number','number','string'],[123456,2,'登记'])[0]),98)
        for _ in range(2):
            self.assertIn(4419,list(map(mid,self.wire(b,4423,['number','number','string'],[p.cid,2,'登记']))))
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM native_team_reports').fetchone()[0],1)
            self.assertTrue(state(db,q.cid,KEY)['peers'][0]['reported'])

    def test_membership_account_points_and_renewal(self):
        from native946_realm_membership import on_login
        a,b=self.a,self.b
        p=a.progression
        self.assertEqual(self.call(a,4308),(packet(4307,['number'],[0]),))
        self.assertEqual(mid(self.call(a,1370,5)[0]),98)
        with p.transaction() as db:
            db.executemany("INSERT INTO battle_results VALUES(?,?,?,1,10,0,1)",
                           [('activity-'+str(i),p.owner,p.cid) for i in range(1200)])
        def panel(g):
            return fields(self.wire(g,1482,['byte'],[1])[0],1308,['byte','month_card_price_info']+['number']*3)
        from native946_gameplay import NativeGameplay
        sibling=NativeGameplay(self.characters.create(p.owner,'同账户测试',702),self.characters,lambda:())
        before=panel(sibling)
        self.assertEqual(before,panel(a))
        self.assertEqual(before[2:],[1200,0,0])
        self.assertEqual(before[1]['month_card_price'],600)
        self.assertEqual(mid(self.call(a,1370,5)[0]),1308)
        self.assertEqual(panel(a)[2:],[900,0,1])
        self.assertEqual(mid(self.call(a,1370,5)[0]),98)
        with p.transaction(write=False) as db:
            original_expiry=db.execute('SELECT expires FROM native_realm_memberships WHERE owner=?',(p.owner,)).fetchone()[0]
        self.assertEqual(mid(self.call(a,1370,6)[0]),1308)
        self.assertEqual(mid(self.call(a,1370,6)[0]),98)
        self.assertEqual(self.call(sibling,2431),self.call(a,2431))
        self.assertEqual(self.call(a,2431),(packet(2428,['number'],[600]),))
        self.assertEqual(self.call(b,2431),(packet(2428,['number'],[0]),))
        self.assertEqual(mid(self.call(a,1347,1)[0]),1308)
        with p.transaction() as db:
            self.assertEqual(db.execute('SELECT expires FROM native_realm_memberships WHERE owner=?',(p.owner,)).fetchone()[0],original_expiry)
            self.assertEqual(db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0],200)
            db.execute('UPDATE native_realm_memberships SET expires=0 WHERE owner=?',(p.owner,))
        on_login(a)
        on_login(a)
        self.assertEqual(panel(a)[2:],[0,1,0])
        self.assertEqual(self.call(a,2431),(packet(2428,['number'],[1200]),))

    def test_featured_signin_three_games_makeup_and_year_card(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_featured_signin import HK,load
        from native946_realm_membership import PRICES, YEAR
        a=self.a
        p=a.progression
        ts=int(datetime(2026,12,1,12,tzinfo=HK).timestamp())
        def panel():
            return fields(self.call(a,5505)[0],5509,['number']*4)
        def box(db):
            return [dict(r) for r in db.execute('SELECT * FROM native_reward_mail WHERE recipient=?',(p.cid,))]
        def rock(move):
            return self.wire(a,1495,['number','string'],[47,f'123,{move}'])
        def pick(index,session):
            return self.wire(a,1032,['byte','number'],[index,session])
        with patch('native946_featured_signin.now',return_value=ts) as clock, patch('native946_liveness.score',return_value={'ghost':240}):
            self.assertEqual(mid(self.call(a,5505)[0]),98)
            with p.transaction() as db:
                db.execute('UPDATE characters SET level=80,gold=20000 WHERE id=?',(p.cid,))
            self.assertEqual(panel(),[1,0,0,0])
            with patch('native946_featured_signin.randbelow',side_effect=[0,122,1]):
                self.assertEqual(mid(self.call(a,5506)[0]),1326)
                self.assertEqual(mid(self.call(a,5506)[0]),1326)
            self.assertEqual(mid(self.wire(a,5507,['number']*3+['string'],[123,1,2,''])[0]),98)
            self.assertIn(3269,list(map(mid,rock(1))))
            self.assertEqual(mid(rock(1)[0]),98)
            self.assertEqual(panel(),[1,1,1,0])
            self.assertTrue(self.characters.settle_battle(p.owner,p.cid,'signin:exp',True,experience=100,gold=0,advance_quest=False))
            self.assertFalse(self.characters.settle_battle(p.owner,p.cid,'signin:exp',True,experience=100,gold=0,advance_quest=False))
            self.assertTrue(self.characters.settle_battle(p.owner,p.cid,'signin:lost',False,experience=100,gold=0,advance_quest=False))
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute("SELECT experience FROM battle_results WHERE battle_id='signin:exp'").fetchone()[0],115)
            self.assertIn(packet(3269,['number','number'],[99985,0]),self.call(a,3270))
            clock.return_value=ts+2*86400
            self.assertEqual(panel(),[3,1,1,1])
            with patch('native946_featured_signin.randbelow',side_effect=[1,88,9,8,9,6]):
                self.assertEqual(mid(self.call(a,5506)[0]),1025)
            self.assertIn(5509,list(map(mid,pick(2,89))))
            self.assertEqual(panel(),[3,2,3,1])
            self.assertIn(5509,list(map(mid,self.call(a,5508))))
            self.assertEqual(mid(self.call(a,5508)[0]),98)
            self.assertEqual(panel(),[3,3,3,0])
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0],15000)
                self.assertFalse(box(db))
                db.executemany('INSERT INTO battle_results VALUES(?,?,?,1,10,0,1)',
                               [('point:'+str(i),p.owner,p.cid) for i in range(PRICES['year_card_price'])])
            with patch('native946_realm_membership.time',return_value=clock.return_value):
                self.assertEqual(mid(self.call(a,1370,YEAR)[0]),1308)
            panel()
            with p.transaction(write=False) as db:
                letters=box(db)
                self.assertEqual([(r['template'],r['item_type'],r['amount']) for r in letters],[(92,53001,1)])
            with patch('native946_reward_mail.time',return_value=clock.return_value):
                self.wire(a,4138,['string'],[str(letters[0]['id'])])
                self.wire(a,4138,['string'],[str(letters[0]['id'])])
            clock.return_value=ts+3*86400
            with patch('native946_featured_signin.randbelow',side_effect=[2,200,1,2,0]):
                self.assertEqual(mid(self.call(a,5506)[0]),1025)
            self.assertIn(5509,list(map(mid,pick(2,201))))
            self.assertEqual(panel(),[4,4,4,0])
            with p.transaction(write=False) as db:
                self.assertEqual(load(db,p.cid)['boosted'],[2,4])
                self.assertEqual(box(db)[0]['claimed'],1)
                for kind,count in [(53001,2),(47921,4)]:
                    self.assertEqual(db.execute('SELECT sum(i.amount) FROM inventory i JOIN cosmetic_expiry e ON e.item_id=i.id WHERE i.character_id=? AND i.type=?',(p.cid,kind)).fetchone()[0],count)
            clock.return_value=ts+30*86400
            self.assertEqual(mid(self.call(a,5505)[0]),98)

    def test_new_server_guardian_pool_cards_redeem_and_separate_points(self):
        from unittest.mock import patch
        from native946_new_guardian_lottery import NewGuardianLottery,START,END
        from native946_guardian_lottery import SEASON as ordinary
        a=self.a;p=a.progression;season=NewGuardianLottery.season
        with p.transaction() as db:
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,3000) ON CONFLICT(owner) DO UPDATE SET yubo=3000',(p.owner,))
        with patch('native946_new_guardian_lottery.time',return_value=START+3600):
            self.assertIn(3886,list(map(mid,self.call(a,1390,97))))
            self.assertEqual(self.call(a,3894),(packet(3887,['number'],[END]),))
            with patch('native946_guardian_lottery.randbelow',return_value=9999):
                draw=self.call(a,3888,1,1,1)
                self.assertIn(3882,list(map(mid,draw)))
                self.assertIn(3882,list(map(mid,self.call(a,3888,1,1,1))))
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0],2900)
                self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=45476',(p.cid,)).fetchone()[0],25)
                self.assertEqual(db.execute('SELECT count(*) FROM native_guardian_lottery_orders WHERE character_id=? AND season=?',(p.cid,season)).fetchone()[0],1)
            self.assertEqual(mid(self.call(a,3893)[0]),3885)
            self.assertEqual(mid(self.wire(a,3892,['string'],['{{1,1}}'])[0]),98)
            shop=fields(self.call(a,3890)[0],3884,['number','string'])
            self.assertEqual(shop[0],10)
            self.assertEqual(fields(self.call(a,3775)[0],3771,['number','number','string','string'])[0],0)
            with p.transaction() as db:
                db.execute('UPDATE native_guardian_lottery_account_points SET score=6000 WHERE season=? AND owner=?',(season,p.owner))
            self.assertIn(3884,list(map(mid,self.call(a,3889,6035,1))))
            self.assertEqual(fields(self.call(a,3890)[0],3884,['number','string'])[0],5990)
            bought=self.call(a,3889,6793,1)
            self.assertIn(3884,list(map(mid,bought)))
            self.call(a,3889,6793,1)
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=6793',(p.cid,)).fetchone()[0],1)
                db.executemany('INSERT INTO native_guardian_lottery_cards VALUES(?,?,?,1) ON CONFLICT(character_id,season,type) DO UPDATE SET amount=1',[(p.cid,season,3362),(p.cid,season,2614)])
            self.assertEqual(mid(self.call(a,3893)[0]),3885)
            service=NewGuardianLottery(a)
            flash=service.session.guardian_lottery_bag['types'].index(3362)+1
            normal=service.session.guardian_lottery_bag['types'].index(2614)+1
            self.wire(a,3892,['string'],['{{'+str(flash)+',1}}'])
            self.assertEqual(mid(self.call(a,3776,normal)[0]),98)
            self.assertEqual(mid(self.call(a,3891,normal)[0]),98)
            with p.transaction() as db:db.execute('UPDATE characters SET level=90 WHERE id=?',(p.cid,))
            redeemed=self.call(a,3891,normal)
            self.assertIn(3883,list(map(mid,redeemed)),[f.decode('gb18030','ignore') for f in redeemed])
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT amount FROM native_guardian_lottery_cards WHERE character_id=? AND season=? AND type=3362',(p.cid,season)).fetchone()[0],1)
                self.assertEqual(db.execute('SELECT count(*) FROM native_guardian_lottery_orders WHERE season=?',(ordinary,)).fetchone()[0],0)
        with patch('native946_new_guardian_lottery.time',return_value=END):
            self.assertEqual(mid(self.call(a,3888,1,1,0)[0]),98)

    def test_new_server_guardian_pity_threshold_does_not_spend_regular_pity(self):
        from unittest.mock import patch
        from native946_new_guardian_lottery import NewGuardianLottery,START
        from native946_guardian_lottery import GuardianLottery
        a=self.a;p=a.progression;regular=GuardianLottery(a);seasonal=NewGuardianLottery(a)
        with p.transaction() as db:
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,500) ON CONFLICT(owner) DO UPDATE SET yubo=500',(p.owner,))
            for service,pity in ((regular,83),(seasonal,399)):
                service._ensure(db)
                db.execute('UPDATE native_guardian_lottery_state SET pity=? WHERE character_id=? AND season=?',(pity,p.cid,service.season))
        with patch('native946_new_guardian_lottery.time',return_value=START+60),patch('native946_guardian_lottery.randbelow',return_value=9999):
            self.call(a,1390,97)
            self.assertIn(3882,list(map(mid,self.call(a,3888,1,1,1))))
        with p.transaction(write=False) as db:
            self.assertEqual((regular._state(db)['pity'],seasonal._state(db)['pity']),(83,0))
            self.assertIn(seasonal._cards(db)[0]['type'],seasonal.draw_pools[1][1]['SummonTbl'])

    def test_new_guardian_shop_all_twenty_and_permanent_binding(self):
        from native946_new_guardian_lottery import NewGuardianLottery
        from native946_inventory_features import give,PERMANENT_BINDING
        from native946_trade import Trade
        from native946_player_market import bag_slot
        from native946_guardian_lottery import GuardianLottery
        a=self.a;p=a.progression
        service=NewGuardianLottery(a)
        self.call(a,3890)
        with p.transaction() as db:
            service._ensure(db)
            db.execute('UPDATE native_guardian_lottery_account_points SET score=10000 WHERE season=? AND owner=?',(service.season,p.owner))
            db.execute("INSERT OR REPLACE INTO cosmetic_features(character_id,key,value,expires) VALUES(?,'bag_item',2,0)",(p.cid,))
            give(db,p,6035)
        for kind,rule in service.shop_rules.items():
            count=2 if kind==6035 else 1
            frames=self.call(a,3889,kind,count)
            self.assertIn(3884,list(map(mid,frames)),(kind,frames[0].decode('gb18030','replace')))
            with p.transaction(write=False) as db:
                items=db.execute('SELECT i.*,coalesce(e.expires,0) expiry FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id WHERE i.character_id=? AND i.type=?',(p.cid,kind)).fetchall()
                self.assertTrue(any(x['expiry']==(PERMANENT_BINDING if rule['NoTrade'] else 0) for x in items),kind)
        with p.transaction(write=False) as db:
            bones=db.execute('SELECT i.*,coalesce(e.expires,0) expiry FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id WHERE i.character_id=? AND i.type=6035 ORDER BY expiry',(p.cid,)).fetchall()
            bound,free=(dict(x) for x in bones)
            self.assertEqual((bound['amount'],free['amount']),(2,1))
            Trade.validate(db,p.cid,0,[free],realm=True)
            with self.assertRaises(ValueError):Trade.validate(db,p.cid,0,[bound],realm=True)
            GuardianLottery(a)._owned_reward_item(db,bound['id'],6035)
            page,slot=bag_slot(db,p.cid)
        p.split(bound['id'],page,slot,1)
        with p.transaction(write=False) as db:
            split=db.execute('SELECT * FROM inventory WHERE character_id=? AND page=? AND slot=?',(p.cid,page,slot)).fetchone()
            self.assertEqual(db.execute('SELECT expires FROM cosmetic_expiry WHERE item_id=?',(split['id'],)).fetchone()[0],PERMANENT_BINDING)
            with self.assertRaises(ValueError):Trade.validate(db,p.cid,0,[split],realm=True)

    def test_member_month_card_gifts_score_rewards_and_three_hour_exp(self):
        from unittest.mock import patch
        from native946_realm_membership import MONTH,YEAR,store
        from native946_gameplay import NativeGameplay
        from native946_membership_rewards import MONTHLY_ITEMS
        from time import time
        a=self.a;p=a.progression;now=int(time())
        sibling=NativeGameplay(self.characters.create(p.owner,'同账号礼物',702),self.characters,lambda:())
        def count(game,kind):
            with p.transaction(write=False) as db:
                return db.execute('SELECT coalesce(sum(amount),0) FROM inventory WHERE character_id=? AND type=?',(game.progression.cid,kind)).fetchone()[0]
        def view():
            return fields(self.call(a,2405)[0],2403,['number','number',('array','item_amount')])
        self.assertEqual(self.call(a,1390,11),self.call(a,2405))
        self.assertEqual(view()[:2],[0,0])
        self.assertEqual(mid(self.call(a,2404)[0]),98)
        for card,rank,can_claim in ((MONTH,1,1),(YEAR,2,1)):
            with p.transaction() as db:
                store(db,dict(owner=p.owner,spent=7000,card=card,expires=now+999999,auto=0))
            vip,button,preview=view()
            self.assertEqual((vip,button),(rank,can_claim))
            self.assertEqual({i['type'] for i in preview},set(MONTHLY_ITEMS))
            kind=preview[0]['type'];before=count(a,kind)
            self.assertIn(2403,list(map(mid,self.call(a,2404))))
            self.assertEqual(count(a,kind),before+1)
            self.assertEqual(mid(self.call(sibling,2404)[0]),98)
            self.assertEqual(view()[:2],[rank,0])
        before=count(a,47921)
        self.call(a,2429);self.call(sibling,2429)
        self.assertEqual(count(a,47921),before+6)
        self.assertEqual(count(sibling,47921),0)
        with patch('native946_membership_rewards.time',return_value=now),patch('native946_characters.time',return_value=now):
            self.call(a,2430);self.call(sibling,2430)
            for g,ident in [(a,'active'),(sibling,'other')]:
                self.assertTrue(self.characters.settle_battle(p.owner,g.progression.cid,ident,True,experience=100,gold=0,advance_quest=False))
                self.assertFalse(self.characters.settle_battle(p.owner,g.progression.cid,ident,True,experience=100,gold=0,advance_quest=False))
        with patch('native946_characters.time',return_value=now+10800):
            self.characters.settle_battle(p.owner,p.cid,'ended',True,experience=100,gold=0,advance_quest=False)
        with p.transaction(write=False) as db:
            self.assertEqual(dict(db.execute("SELECT battle_id,experience FROM battle_results WHERE battle_id IN ('active','other','ended')")),{'active':105,'other':100,'ended':100})

    def test_role_history_uses_completed_chapters_and_social_visibility(self):
        a,b=self.a,self.b
        cid=a.progression.cid
        self.assertIn(a.character['name'],fields(self.call(a,731)[0],689,['string'])[0])
        with a.progression.transaction() as db:
            db.execute("INSERT OR REPLACE INTO native_campaign_runs(character_id,chapter,node,state,version,changed) VALUES(?,'111600',1,'completed',1,1704067200)",(cid,))
        own=fields(self.call(a,731)[0],689,['string'])[0]
        self.assertIn('2024-01-01　通关《美猴王》',own)
        self.assertEqual(fields(self.call(b,735,cid)[0],690,['string'])[0],own)
        with a.progression.transaction() as db:
            db.execute("INSERT INTO native_contacts(character_id,target_id,group_id,alias) VALUES(?,?,2,'')",(cid,b.progression.cid))
        self.assertEqual(mid(self.call(b,735,cid)[0]),98)
        self.assertEqual(mid(self.call(b,735,99999999)[0]),98)

    def test_guild_structure_and_mute_enforcement(self):
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        with a.progression.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(42,'本服帮','',?,?,1,100,0)",(me,me))
            db.executemany('INSERT INTO native_guild_members(character_id,guild_id,joined,office,member_group) VALUES(?,42,0,?,?)',
                           [(me,2,21),(you,8,23)])
        arr=('fixed_array','number',3)
        self.assertEqual(self.call(a,1122)[0],packet(1073,[('array','org_core_member')]+[arr]*4,
            [[dict(id=me,icon=a.character['role_id'],name=a.character['name'],title=2)],[0,0,0],[0,1,0],[0,0,0],[0,0,0]]))
        public=lambda: self.wire(b,112,['number','string','string','number'],[3,'帮众报到','',0])
        self.assertEqual(mid(public()[0]),95)
        self.assertEqual(mid(self.call(b,1134,me,1)[0]),98)
        self.assertEqual(mid(self.call(a,1134,you,1)[0]),1087)
        self.assertEqual(mid(public()[0]),98)
        rows=fields(self.call(a,1131,26)[0],1084,['number',('array','org_member_info')])[1]
        self.assertEqual(next(r['muteorg'] for r in rows if r['id']==you),1)
        self.call(a,1134,you,0)
        self.assertEqual(mid(public()[0]),95)

    def test_guild_redpacks_membership_wallet_retry_and_expiry(self):
        from unittest.mock import patch
        from native946_guild_redpacks import CHAT_TYPES,DETAIL_TYPES,LIFETIME,on_login
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        def send(game,tier,count,msg):
            return self.wire(game,5156,['number','number','string'],[tier,count,msg])
        def access(game,request,key):
            return self.wire(game,request,['string'],[str(key)])
        def read(game,key):
            f,=access(game,5154,key)
            return fields(f,5157,DETAIL_TYPES)
        with p.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(62,'财源帮','',?,?,1,100,0)",(p.cid,p.cid))
            db.executemany('INSERT INTO native_guild_members(character_id,guild_id,joined,office,member_group) VALUES(?,62,0,?,?)',[(p.cid,2,21),(q.cid,19,19)])
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,1000) ON CONFLICT(owner) DO UPDATE SET yubo=1000',(p.owner,))
            start_gold={r[0]:r[1] for r in db.execute('SELECT id,gold FROM characters')}
        with patch('native946_guild_redpacks.time',return_value=1796112000) as clock:
            self.assertEqual(mid(self.call(b,5159)[0]),98)
            self.assertEqual(mid(send(a,1,2,'同喜')[0]),98)
            self.assertEqual(self.call(a,5159),(packet(695,['number','number'],[74,1000]),packet(5160,['number'],[2])))
            self.assertEqual(mid(send(a,4,2,'同喜')[0]),98)
            self.assertEqual(mid(send(a,1,3,'同喜')[0]),98)
            result=send(a,1,2,'同喜')
            msg=next(f for f in result if mid(f)==95)
            self.assertIn('OrgRedPackId',fields(msg,95,CHAT_TYPES)[-1])
            k=fields(next(f for f in result if mid(f)==5158),5158,['string','number','number','number'])[0]
            self.assertEqual(mid(send(a,1,2,'同喜')[0]),5157)
            self.assertIn(95,list(map(mid,on_login(b))))
            self.assertEqual(read(b,k)[5:8],[176000,2,'同喜'])
            self.assertIn(5158,list(map(mid,access(b,5155,k))))
            self.assertEqual(mid(access(b,5155,k)[0]),5157)
            self.assertIn(5158,list(map(mid,access(a,5155,k))))
            self.assertEqual(sum(v['amount'] for v in read(b,k)[-1]),176000)
            self.assertEqual(on_login(b),())
            self.call(a,5159)
            result=send(a,2,2,'百事如意')
            key2=fields(next(f for f in result if mid(f)==5158),5158,['string','number','number','number'])[0]
            with p.transaction() as db:
                db.execute('DELETE FROM native_guild_members WHERE character_id=?',(q.cid,))
            self.assertEqual(mid(access(b,5154,key2)[0]),98)
            clock.return_value+=LIFETIME
            self.assertIn(98,list(map(mid,access(a,5155,key2))))
            self.assertIn(98,list(map(mid,on_login(a))))
            self.assertEqual(on_login(a),())
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0],224)
            deltas=sum(r['gold']-start_gold[r['id']] for r in db.execute('SELECT id,gold FROM characters'))
            self.assertEqual(deltas,(88+688)*2000)
            self.assertEqual(db.execute('SELECT count(*) FROM native_guild_redpack_claims').fetchone()[0],2)

    def test_guild_rename_spends_once_and_members_can_read_history(self):
        from native946_story_comments import table_wire
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        change=lambda game,name:self.wire(game,3385,['string'],[name])
        with a.progression.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(42,'原本帮','',?,?,1,100,0)",(me,me))
            db.execute("INSERT INTO native_guilds VALUES(43,'旁边帮','',?,?,1,100,0)",(you,you))
            db.executemany('INSERT INTO native_guild_members(character_id,guild_id,joined,office,member_group) VALUES(?,42,0,?,?)',[(me,2,21),(you,8,23)])
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,47192,8,20,2)',(me,)).lastrowid
            db.execute("INSERT INTO native_object_locks VALUES(?,'item',?,1,0)",(me,iid))
        self.assertEqual(self.call(a,3384),(packet(3382,[],[]),))
        self.assertEqual(mid(self.call(b,3384)[0]),98)
        self.assertEqual(self.call(b,3386),(packet(3383,['string'],['{}']),))
        self.assertEqual(mid(change(a,'新的帮')[0]),98)
        with a.progression.transaction() as db:
            db.execute("DELETE FROM native_object_locks WHERE kind='item' AND object_id=?",(iid,))
        for game,name in ((a,'旁边帮'),(b,'新的帮'),(a,'坏#名')):
            self.assertEqual(mid(change(game,name)[0]),98)
        self.assertIn(3383,list(map(mid,change(a,'新的帮'))))
        self.assertEqual(mid(change(a,'新的帮')[0]),98)
        body=fields(self.call(b,3386)[0],3383,['string'])[0]
        self.assertIn(table_wire('原本帮'),body)
        self.assertIn(table_wire(a.character['name']),body)
        with a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT name FROM native_guilds WHERE id=42').fetchone()[0],'新的帮')
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?',(iid,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM native_guild_name_history').fetchone()[0],1)

    def test_equipment_atlas_both_npc_buttons_and_search_values(self):
        from native946_world import world
        from native946_equipment_atlas import fairy
        a=self.a
        for scene,nid,phrase,expected in [(2006,2507,'查看作坊装备图鉴',3993),(2039,1141,'查看仙器图鉴',5500)]:
            npc=world().npc(scene,nid)
            a.character.update(map_id=scene,x=npc['x']//20,y=npc['y']//20)
            frames=self.call(a,1034,nid)
            frame=next(f for f in frames if mid(f)==1025 and phrase.encode('gb18030') in f)
            args=fields(frame,1025,[('array','npc_chat'),('array','string'),'number','number'])
            clicked=self.wire(a,1032,['byte','number'],[args[1].index(phrase)+1,nid])
            self.assertIn(expected,list(map(mid,clicked)))
        args=['number','number','number','string']
        result=self.wire(a,5469,args,[1,13,1,'天魔血剑'])
        info=fields(result[0],5470,args)
        self.assertIn('DudsAttAll',info[3])
        self.assertIn('1260',info[3])
        wrong=self.wire(a,5469,args,[1,13,7,'天魔血剑'])
        self.assertEqual(fields(wrong[0],5470,args)[3],'{}')
        self.assertIn(98,list(map(mid,wrong)))
        args=['string','number','number']
        result=self.wire(a,5498,args,['幻羽',0,1])
        self.assertIn('DudsReWater',fields(result[0],5499,[*args,'string'])[3])
        result=self.wire(a,5498,args,['幻羽',0,6])
        self.assertIn('DudsDefAll',fields(result[0],5499,[*args,'string'])[3])
        self.assertEqual(fairy('幻羽',0,6)[1],0)
        self.assertEqual(mid(self.wire(a,5498,args,['幻羽',99,1])[0]),98)

    def test_fixed_recruit_publish_join_chat_invite_and_mode_isolation(self):
        from native946_fixed_recruit import FORM,group
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        def op(g,t,uid,txt=''):
            return self.wire(g,4941,['byte','byte','number','string'],[1,t,uid,txt])
        def listing(g,t,zone=0):
            return self.wire(g,4939,['byte','byte','number','number','byte',*['number']*5,('array','number')],
                [1,t,1,10,zone,0,0,0,0,0,[]])
        def post(g,t,title):
            return self.wire(g,4934,FORM,[1,t,title,0,0,2,1,[1,4],'周末组队'])
        def show(g,t,uid):
            return self.wire(g,4940,['byte','byte','number'],[1,t,uid])
        def pending(g,request):
            return fields(self.wire(g,request,['byte','number','number'],[1,1,10])[0],request-9,
                ['byte','number','number','number',('array','fixed_team_platform_join')])[4]
        detail=['byte','byte','number',('array','fixed_team_platform_user'),'byte','number']
        ranks=['byte','byte','number','number','number',('array','fixed_team_platform_rank')]
        self.assertEqual(mid(self.wire(a,4933,['byte']*3,[1,2,1])[0]),4925)
        self.assertEqual(fields(post(a,2,'本服巡游')[0],4931,detail)[3][0]['title'],'本服巡游')
        post(b,1,'愿做队员')
        self.assertEqual(fields(listing(b,2)[0],4930,ranks)[5][0]['id'],me)
        self.assertEqual(fields(listing(b,2,3)[0],4930,ranks)[4],0)
        self.assertEqual(fields(show(b,2,me)[0],4931,detail)[2],me)
        person=fields(self.wire(b,4938,['byte','byte','number'],[1,1,me])[0],4929,['byte','fixed_team_platform_user'])[1]
        self.assertEqual((person['id'],person['server_name']),(me,'本机接入'))
        self.assertEqual(mid(op(b,1,me,'申请')[0]),98)
        self.assertEqual([r['id'] for r in pending(a,4935)],[you])
        op(b,4,me)
        self.assertEqual(pending(a,4935),[])
        op(b,1,me)
        answer=op(a,2,you)
        self.assertEqual([x['id'] for x in fields(answer[0],4931,detail)[3]],[me,you])
        self.assertEqual(mid(op(a,2,you)[0]),98)
        self.assertEqual(fields(listing(a,1)[0],4930,ranks)[4],0)
        self.assertEqual(mid(self.wire(a,4942,['byte','string'],[1,'周末出发#1'])[0]),4943)
        self.assertTrue(any(mid(frame)==4943 for frame in a.party_service.drain(b)))
        self.wire(a,4942,['byte','string'],[1,'周末出发#1'])
        history=fields(self.wire(b,4944,['byte'],[1])[0],4945,['byte','number','string'])
        self.assertEqual(history[2].count('UserId'),1)
        self.assertEqual(mid(self.wire(b,4944,['byte'],[2])[0]),98)
        op(b,10,you)
        self.assertEqual(mid(self.wire(b,4944,['byte'],[1])[0]),98)
        with a.progression.transaction() as db:
            db.execute('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,1)',(me,you))
        friendtypes=['byte','number','number','string']
        found=self.wire(a,4936,friendtypes,[1,1,10,b.character['name']])
        self.assertEqual(fields(found[0],4927,['byte','number','number','number',('array','fixed_team_platform_join')])[4][0]['id'],you)
        op(a,13,you)
        self.assertIn(4932,list(map(mid,a.party_service.drain(b))))
        self.assertEqual([row['id'] for row in pending(b,4937)],[me])
        op(b,7,me)
        self.assertEqual(pending(b,4937),[])
        post(b,1,'愿意帮忙')
        op(a,5,you)
        self.assertEqual(mid(op(b,6,me)[0]),4931)
        self.assertEqual(mid(op(b,9,me)[0]),98)
        op(a,9,you)
        self.assertEqual(fields(show(a,2,me)[0],4931,detail)[3][0]['id'],me)
        op(a,12,2)
        self.assertEqual(fields(listing(b,2)[0],4930,ranks)[4],0)
        op(a,11,2)
        self.assertEqual(fields(listing(b,2)[0],4930,ranks)[4],1)
        op(a,10,me)
        with a.progression.transaction(write=False) as db:
            self.assertIsNone(group(db,1,me))
            self.assertEqual(db.execute('SELECT count(*) FROM native_fixed_chat').fetchone()[0],0)

    def test_chamber_market_search_partial_settlement_expiration_and_history(self):
        from unittest.mock import patch
        from native946_afei_society import CHAMBER,Chamber
        from native946_chamber_market import TERM,PAGE
        from native946_world import world
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        npc=world().npc(*CHAMBER)
        def shelf(g):
            return fields(self.call(g,1830)[0],1793,[('array','newshop_onsell_item')])[0]
        def sidcall(g,m,s,more=(),args=()):
            return self.wire(g,m,['string',*more],[s,*args])
        def buy(s,n,unit):
            return sidcall(b,1824,s,['number','number','byte'],[n,unit,0])
        def search(m,*extra):
            kinds={1833:[],1834:['adv_search_opt'],1835:[('array','pair_string_number')]}[m]
            data=self.wire(b,m,['number',('array','number'),'number','byte','byte',*kinds],[3,[4001],1,1,1,*extra])
            return fields(data[0],1798,[('array','newshop_search_result'),'number','number'])
        self.assertEqual(mid(self.call(a,1830)[0]),98)
        for game in (a,b):
            game.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
            chamber=Chamber(game)
            chamber.root()
            choice=next(x for x in game.dialog_actions if x.get('op')=='newshop')
            self.assertEqual(fields(chamber.execute(CHAMBER[1],choice),1796,['byte']),[0])
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=1000 WHERE id IN (?,?)',(p.cid,q.cid))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,4001,8,20,4)',(p.cid,)).lastrowid
        now=2_000_000_000
        with patch('native946_chamber_market.time',return_value=now) as clock:
            posted=self.call(a,1836,iid,200)
            self.assertEqual(mid(posted[-1]),1794,posted[-1])
            first=shelf(a)[0]['item_sid']
            self.assertEqual(mid(self.call(a,1836,iid,200)[0]),98)
            self.assertEqual(mid(sidcall(b,1825,first,['number'],[1])[0]),98)
            self.assertEqual(mid(sidcall(a,1825,first,['number'],[201])[-1]),1793)
            current=shelf(a)[0]['item_sid']
            self.assertNotEqual(first,current)
            for m,args in ((1833,()),(1834,({},)),(1835,([],))):
                hits,page,total=search(m,*args)
                self.assertEqual((len(hits),page,total),(1,1,1))
                self.assertEqual((hits[0]['item_sid'],hits[0]['amount'],hits[0]['price']),(current,4,201))
            self.assertEqual(fields(self.call(b,1829,4001)[0],1792,['number','number']),[4001,201])
            desc=fields(sidcall(b,1828,current)[0],1791,['string','string','number','number','number','carve_info'])
            self.assertTrue(desc[1])
            self.assertEqual(mid(buy(current,2,200)[0]),98)
            self.assertEqual(mid(buy(current,2,201)[-1]),1797)
            self.assertEqual(mid(buy(current,2,201)[0]),98)
            self.assertEqual(mid(sidcall(a,1826,current)[0]),98)
            left,=shelf(a)
            self.assertEqual(left['amount'],2)
            active=left['item_sid']
            self.assertEqual(mid(sidcall(a,1832,active,['number'],[50])[0]),98)
            clock.return_value+=TERM+1
            self.assertEqual(search(1833)[2],0)
            self.assertEqual(mid(buy(active,1,201)[0]),98)
            self.assertLess(shelf(a)[0]['time'],0)
            self.assertEqual(mid(sidcall(a,1832,active,['number'],[99])[-1]),1793)
            current=shelf(a)[0]['item_sid']
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT page FROM inventory WHERE id=?',(iid,)).fetchone()[0],PAGE)
                self.assertNotIn(iid,{x['id'] for x in p.inventory_rows(db)})
            self.assertEqual(mid(sidcall(a,1826,current)[-1]),1795)
            self.assertEqual(shelf(a),[])
            history=fields(self.call(a,1827)[0],1790,[('array','newshop_history')])[0]
            self.assertEqual([(r['item_num'],r['cash'],r['item_type']) for r in history],[(2,400,4001)])
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(q.cid,)).fetchone()[0],598)
            self.assertEqual(db.execute('SELECT balance FROM npc_bank_accounts WHERE character_id=?',(p.cid,)).fetchone()[0],400)
            self.assertEqual(db.execute('SELECT amount,page FROM inventory WHERE id=?',(iid,)).fetchone()[0],2)

    def test_chamber_market_remote_gear_and_full_bag_rollback(self):
        import sqlite3
        from native946_afei_society import CHAMBER,Chamber
        from native946_equipment import persist,records
        from native946_fairy_catalog import creation
        from native946_mall_bags import pages
        from native946_shops import change_liuguang
        from native946_world import world
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        npc=world().npc(*CHAMBER)
        a.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
        Chamber(a).execute(CHAMBER[1],dict(op='newshop'))
        kind=17571
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=500 WHERE id=?',(q.cid,))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,20,1)',(p.cid,kind)).lastrowid
            profile,props=creation(kind)
            persist(db,p.cid,iid,profile,props)
            db.execute('INSERT INTO native_glyph_item_levels VALUES(?,?,3)',(iid,p.cid))
            db.execute('INSERT INTO cosmetic_expiry VALUES(?,-1)',(iid,))
            change_liuguang(db,q.cid,300)
            db.execute('INSERT INTO cosmetic_features VALUES(?,?,?,0)',(q.cid,'mount:19',55140))
        self.assertEqual(mid(self.call(a,1836,iid,49)[0]),98)
        with p.transaction() as db:db.execute('DELETE FROM cosmetic_expiry WHERE item_id=?',(iid,))
        self.assertEqual(mid(self.call(a,1836,iid,49)[-1]),1794)
        with p.transaction() as db:
            with self.assertRaises(sqlite3.IntegrityError):db.execute('UPDATE inventory SET amount=3 WHERE id=?',(iid,))
        self.assertEqual(mid(self.call(b,1831)[0]),98)
        self.call(b,3682,19,327)
        self.call(b,1831)
        choices=b.dialog_actions
        selection=next(i for i,x in enumerate(choices,1) if x.get('op')=='newshop')
        self.assertEqual(fields(self.wire(b,1032,['byte','number'],[selection,q.cid])[-1],1796,['byte']),[1])
        self.assertEqual(mid(self.call(b,1836,iid,1)[0]),98)
        def advanced(part):
            packet=self.wire(b,1834,['number',('array','number'),'number','byte','byte','adv_search_opt'],
                            [21,[kind],1,2,1,dict(part=part,sex=1,race=1,limit=16,level=5)])[0]
            return fields(packet,1798,[('array','newshop_search_result'),'number','number'])[0]
        self.assertEqual(advanced(1),[])
        hit,=advanced(5)
        self.assertEqual(hit['level'],140)
        sid=hit['item_sid']
        def buy(flag):
            return self.wire(b,1824,['string','number','number','byte'],[sid,1,49,flag])
        self.assertEqual(mid(buy(0)[0]),98)
        with q.transaction() as db:
            for page in pages(db,q.cid):
                db.executemany('INSERT OR IGNORE INTO inventory(character_id,type,page,slot,amount) VALUES(?,4001,?,?,1)',
                               [(q.cid,page,slot) for slot in range(1,25)])
        self.assertEqual(mid(buy(1)[0]),98)
        with q.transaction() as db:
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(q.cid,)).fetchone()[0],500)
            self.assertEqual(db.execute('SELECT count(*) FROM native_chamber_sales').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM native_chamber_listings WHERE sid=?',(sid,)).fetchone()[0],1)
            db.execute('DELETE FROM inventory WHERE character_id=? AND page=8 AND slot=24',(q.cid,))
        self.assertEqual(mid(buy(1)[-1]),1797)
        self.assertEqual(mid(buy(1)[0]),98)
        with p.transaction(write=False) as db:
            self.assertNotIn(iid,records(db,p.cid))
            self.assertEqual(records(db,q.cid)[iid]['properties'],props)
            self.assertEqual(tuple(db.execute('SELECT character_id,level FROM native_glyph_item_levels WHERE item_id=?',(iid,)).fetchone()),(q.cid,3))
            self.assertEqual(db.execute('SELECT balance FROM npc_bank_accounts WHERE character_id=?',(p.cid,)).fetchone()[0],49)

    def test_merit_guardian_real_team_rewards_badge_redemption_and_retry(self):
        from native946_guardian_merit import BADGE,NPC,ledger
        from native946_world import world
        from native946_wilderness import WildBattle,DATA
        a,b=self.a,self.b;p,q=a.progression,b.progression
        seed_gold=7500
        with p.transaction() as db:
            for g,level in ((a,80),(b,40)):
                db.execute('UPDATE characters SET level=?,gold=? WHERE id=?',(level,seed_gold,g.character['id']))
                g.character['level']=level
        a.progression._cached_snapshot=None;b.progression._cached_snapshot=None
        for _ in range(5):
            battle=WildBattle(a,[a,b],DATA['zones'][0])
            for unit in battle.enemies():unit['hp']=0
            with p.transaction() as db:battle.settle(db,True)
            with p.transaction() as db:battle.settle(db,True)
            battle.close_battle(0)
        with p.transaction(write=False) as db:
            self.assertEqual(ledger(db,p.cid),dict(points=5,lifetime=5))
            self.assertEqual(ledger(db,q.cid)['points'],0)
            self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=?',(p.cid,BADGE)).fetchone()[0],1)
            funds=db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0]
        self.assertEqual(mid(self.call(a,1855,NPC[1],2624)[0]),98)
        npc=world().npc(*NPC)
        a.character.update(map_id=NPC[0],x=npc['x']//20,y=npc['y']//20)
        def offer():
            opened=self.call(a,1034,NPC[1])
            self.assertTrue(any(isinstance(act,dict) and act.get('kind')=='merit_recognition' for act in a.dialog_actions), (list(map(mid,opened)),a.dialog_actions,a.last_event))
            choice=next(i for i,act in enumerate(a.dialog_actions,1) if isinstance(act,dict) and act.get('kind')=='merit_recognition')
            selection=self.wire(a,1032,['byte','number'],[choice,NPC[1]])
            return fields(selection[-1],1823,['number',('array','gongde_sale_summon')])
        self.assertEqual(offer()[0],NPC[1])
        self.assertEqual(mid(self.call(a,1855,NPC[1],2627)[0]),98)
        with p.transaction() as db:db.execute('UPDATE characters SET gold=3 WHERE id=?',(p.cid,))
        self.assertEqual(mid(self.call(a,1855,NPC[1],2625)[0]),98)
        with p.transaction() as db:
            self.assertEqual(ledger(db,p.cid)['points'],5)
            self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=?',(p.cid,BADGE)).fetchone()[0],1)
            db.execute('UPDATE characters SET gold=? WHERE id=?',(funds,p.cid))
        self.assertIn(706,list(map(mid,self.call(a,1855,NPC[1],2625))))
        self.assertEqual(mid(self.call(a,1855,NPC[1],2625)[0]),98)
        with p.transaction(write=False) as db:
            self.assertEqual(ledger(db,p.cid),dict(points=0,lifetime=5))
            self.assertEqual(db.execute('SELECT count(*) FROM summons WHERE character_id=? AND type=2625',(p.cid,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=?',(p.cid,BADGE)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0],funds-5000)

    def test_whole_shop_cancellation_stale_quote_and_both_asset_transfers(self):
        from native946_afei_society import CHAMBER,Chamber
        from native946_guardian_chamber import GuardianChamber
        from native946_role_systems import save,state
        from native946_summons import STARTER_TYPE
        from native946_world import world
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        owner,buyer=p.cid,q.cid
        npc=world().npc(*CHAMBER)
        for game in (a,b):game.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
        pet=a.summons.acquire(STARTER_TYPE,'transfer-guardian')
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=80,gold=100 WHERE id IN (?,?)',(owner,buyer))
            db.execute('INSERT INTO native_afei_shops VALUES(?,1,77)',(owner,))
            db.execute('INSERT INTO native_guardian_shops VALUES(?,1,88)',(owner,))
            db.executemany('INSERT INTO native_counter_extra_pages VALUES(?,?,3)',[(owner,1),(owner,2)])
            db.execute('INSERT INTO native_afei_shop_goods(owner,kind,quantity,price,counter) VALUES(?,4001,3,10,3)',(owner,))
            db.execute('UPDATE summons SET fight=0,show=0 WHERE id=?',(pet,))
            db.execute('INSERT INTO native_guardian_shop_stock(owner,summon_id,price,counter) VALUES(?,?,900,3)',(owner,pet))
            save(db,owner,'item_shop_settings',dict(name='山水物品',description='核对说明'))
            save(db,owner,'guardian_shop_name',dict(text='山水守护'))
        def act(g,op,**args):
            return Chamber(g).execute(CHAMBER[1],dict(op='business_'+op,**args))
        def post(v):
            act(a,'confirm',venue=v,price=1000)
            Chamber(a).execute(CHAMBER[1],a.dialog_actions[0])
        def view(v):
            data=act(b,'list',venue=v)[-1]
            self.assertEqual(fields(data,1812,['number']*5+[('array','shop_info')])[1],1)
            detail=self.call(b,1845,owner,1)[0]
            header,funds,price,pg=fields(detail,1816,['shop_buy','number','number',('array','number')])
            self.assertEqual((header['type'],funds,price,pg),(v,77 if v==1 else 88,1000,[1,3]))
        for v,table in ((1,'native_afei_shops'),(2,'native_guardian_shops')):
            post(v)
            act(a,'root')
            cancel=next(x for x in a.dialog_actions if x['op']=='business_cancel')
            view(v)
            if v==1:
                header=Chamber(a).execute(CHAMBER[1],dict(op='native_item_owner'))[-1]
            else:
                header=GuardianChamber(a).execute(CHAMBER[1],dict(op='native_description'))[-1]
            self.assertEqual(fields(header,1818,['shop_setting',('array','counter_stat')])[0]['on_sale'],1)
            self.assertEqual(mid(self.call(a,1842,owner,5)[0]),98)
            Chamber(a).execute(CHAMBER[1],cancel)
            post(v)
            self.assertEqual(mid(self.call(b,1840,owner)[0]),98)
            view(v)
            data=self.call(b,1841,owner,3)[0]
            stock=fields(data,1811 if v==1 else 1819,['number','number',('array','shop_item' if v==1 else 'price_summon')])[2]
            self.assertEqual(len(stock),1)
            with p.transaction() as db:
                db.execute('UPDATE characters SET gold=1 WHERE id=?',(buyer,))
            self.assertEqual(mid(self.call(b,1840,owner)[0]),98)
            with p.transaction() as db:
                self.assertEqual(db.execute(f'SELECT open FROM {table} WHERE owner=?',(owner,)).fetchone()[0],0)
                db.execute('UPDATE characters SET gold=2000 WHERE id=?',(buyer,))
                if v==2:
                    db.execute('UPDATE summons SET show=1 WHERE id=?',(pet,))
            if v==2:
                self.assertEqual(mid(self.call(b,1840,owner)[0]),98)
                with p.transaction() as db:
                    self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(buyer,)).fetchone()[0],2000)
                    db.execute('UPDATE summons SET show=0 WHERE id=?',(pet,))
            self.assertIn(1812,[mid(x) for x in self.call(b,1840,owner)])
            self.assertEqual(mid(self.call(b,1840,owner)[0]),98)
            with p.transaction(write=False) as db:
                self.assertEqual(tuple(db.execute(f'SELECT open,proceeds FROM {table} WHERE owner=?',(buyer,)).fetchone()),(1,77 if v==1 else 88))
                self.assertIsNone(db.execute(f'SELECT 1 FROM {table} WHERE owner=?',(owner,)).fetchone())
                self.assertEqual(db.execute('SELECT balance FROM npc_bank_accounts WHERE character_id=?',(owner,)).fetchone()[0],1000*v)
                self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(buyer,)).fetchone()[0],1000)
                self.assertEqual(db.execute('SELECT count(*) FROM native_counter_extra_pages WHERE owner=? AND venue=? AND counter=3',(buyer,v)).fetchone()[0],1)
        with p.transaction(write=False) as db:
            self.assertEqual(state(db,buyer,'item_shop_settings')['description'],'核对说明')
            self.assertEqual(state(db,buyer,'guardian_shop_name')['text'],'山水守护')
            self.assertEqual(db.execute('SELECT character_id FROM summons WHERE id=?',(pet,)).fetchone()[0],buyer)
            self.assertEqual(db.execute('SELECT count(*) FROM native_guardian_trade_transfers WHERE sender=? AND receiver=?',(owner,buyer)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM native_counter_transfers WHERE status=1 AND lots=1 AND buyer=?',(buyer,)).fetchone()[0],2)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_dragon_spring_gathering_materials_wear_and_offline_reconnect(self):
        from unittest.mock import patch
        from native946_gathering import MASTER,ITEMS,TOOLS,tick,login,departing,teach,targets,levels
        from native946_realm_membership import account
        from native946_role_systems import state,save
        from native946_world import world
        g=self.a;p=g.progression
        npc=world().npc(*MASTER)
        x,y=npc['x']//20,npc['y']//20
        g.characters.change_scene(p.owner,p.cid,g.character['map_id'],MASTER[0],x,y)
        g.character.update(map_id=MASTER[0],x=x,y=y)
        with p.transaction() as db:
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,6129,8,20,1)',(p.cid,)).lastrowid
            db.executemany('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',
                           [(f'gather-credit-{i}',p.owner,p.cid,1,5,0,1700000000) for i in range(18)])
        self.assertEqual(mid(self.call(g,237,6129)[0]),98)
        teach(g,MASTER[1],dict(major=1))
        rows=fields(self.call(g,289)[0],230,[('array','zuofang_longquan'),('array','zuofang_business'),('array','zuofang_official')])[0]
        self.assertEqual([v['Id'] for v in rows],[1,2,3])
        self.assertEqual([v['Major'] for v in rows],[1,0,0])
        self.assertEqual(mid(self.call(g,237,6130)[0]),98)
        for k,v in ITEMS.items():
            self.assertIn(int(k),targets(v['tool'],v['scene'],v['rank']))
            self.assertNotIn(int(k),targets(v['tool'],v['scene'],v['rank']-1))
        self.assertEqual(levels({'major':1,'2':1000000},2),(3,0,0))
        self.assertEqual(len(ITEMS),42)
        def qty(db):
            return db.execute('SELECT coalesce(sum(amount),0) FROM inventory WHERE character_id=? AND type=2000',(p.cid,)).fetchone()[0]
        with patch('native946_gathering.time',return_value=1800000000) as stamp:
            start=stamp.return_value
            frame=self.call(g,807,0,iid)[0]
            self.assertEqual(fields(frame,212,['string','number','number','number','string','number'])[-2:],['青铜矿',1])
            self.assertEqual(mid(self.call(g,237,6129)[0]),212)
            stamp.return_value+=61
            self.assertIn(213,[mid(x) for x in tick(g)])
            self.assertEqual(tick(g),())
            with p.transaction(write=False) as db:
                self.assertEqual(qty(db),1)
                self.assertEqual(state(db,p.cid,'dragon_spring')['1'],100)
                self.assertEqual(db.execute('SELECT used FROM native_gather_wear WHERE iid=?',(iid,)).fetchone()[0],1)
            self.assertEqual(mid(self.call(g,268)[0]),213)
            self.assertEqual(mid(self.call(g,285)[0]),98)
            self.call(g,237,6129)
            offer=fields(self.call(g,285)[0],228,['number']*4)
            self.assertEqual((offer[0],offer[1],offer[3]),(18,18,1))
            self.assertEqual(mid(self.call(g,286,2)[0]),98)
            self.assertEqual(mid(self.call(g,286,1)[0]),213)
            self.assertEqual(mid(self.call(g,286,1)[0]),98)
            stamp.return_value+=1
            departing(p.database,p.cid)
            # A repeated disconnect must preserve the original timestamp.
            stamp.return_value+=650
            departing(p.database,p.cid)
            self.assertIn(98,[mid(x) for x in login(g)])
            self.assertEqual(login(g),())
            with p.transaction(write=False) as db:
                self.assertEqual(qty(db),11)
                self.assertEqual(account(db,p.owner)['spent'],1)
                self.assertEqual(db.execute('SELECT used FROM native_gather_wear WHERE iid=?',(iid,)).fetchone()[0],11)
            self.call(g,237,6129)
            g.character['x']+=1
            self.assertEqual([mid(x) for x in tick(g)],[213])
            self.assertEqual(mid(self.call(g,285)[0]),98)
            self.call(g,237,6129)
            with p.transaction() as db:db.execute('UPDATE native_gather_wear SET used=119 WHERE iid=?',(iid,))
            stamp.return_value+=120
            self.assertIn(213,[mid(x) for x in tick(g)])
            with p.transaction(write=False) as db:
                self.assertEqual(qty(db),12)
                self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?',(iid,)).fetchone())
                self.assertIsNone(db.execute('SELECT 1 FROM native_gather_jobs WHERE cid=?',(p.cid,)).fetchone())

    def test_independent_counter_pages_fee_sale_and_removal(self):
        from native946_afei_society import CHAMBER,Chamber
        from native946_counter_pages import EXPANSION_CASH
        from native946_guardian_chamber import GuardianChamber
        from native946_summons import STARTER_TYPE
        from native946_world import world
        a,b=self.a,self.b;p,q=a.progression,b.progression
        npc=world().npc(*CHAMBER)
        for game in (a,b):game.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
        pet=a.summons.acquire(STARTER_TYPE,'second-counter')
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=5000,level=80 WHERE id IN (?,?)',(p.cid,q.cid))
            db.execute('UPDATE summons SET fight=0,show=0 WHERE id=?',(pet,))
            db.execute('INSERT INTO native_afei_shops(owner,open) VALUES(?,1)',(p.cid,))
            db.execute('INSERT INTO native_guardian_shops(owner,open) VALUES(?,1)',(p.cid,))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,4001,8,20,2)',(p.cid,)).lastrowid
        self.assertEqual(EXPANSION_CASH,50)
        def browse(summon):
            if summon:GuardianChamber(b).execute(CHAMBER[1],dict(op='native_browse'))
            else:Chamber(b).execute(CHAMBER[1],dict(op='native_item_browse'))
        def goods(g,summon,page):
            data=self.call(g,1841,p.cid,page)[0]
            return fields(data,1819 if summon else 1811,['number','number',('array','price_summon' if summon else 'shop_item')])[2]
        for venue,asset in ((1,iid),(2,pet)):
            is_pet=venue==2
            if is_pet:panel=GuardianChamber(a).execute(CHAMBER[1],dict(op='native_description'))
            else:panel=Chamber(a).execute(CHAMBER[1],dict(op='native_item_owner'))
            hdr=fields(panel[-1],1818,['shop_setting',('array','counter_stat')])
            self.assertEqual((hdr[0]['point'],[v['counter_id'] for v in hdr[1]]),(100,[1]))
            self.assertEqual(mid(self.call(a,1837,p.cid)[0]),98)
            self.call(a,1842,p.cid,100)
            self.assertEqual(mid(self.call(a,1837,p.cid)[0]),1806)
            self.assertEqual(mid(self.call(a,1837,p.cid)[0]),98)
            self.assertEqual(goods(a,is_pet,2),[])
            self.call(a,1853,p.cid,2,asset,100)
            self.assertEqual(goods(a,is_pet,1),[])
            second,=goods(a,is_pet,2)
            self.assertEqual(mid(self.call(a,1852,p.cid,2)[0]),98)
            self.assertEqual(mid(self.call(a,1843,p.cid,1,second['id'],0)[0]),98)
            browse(is_pet)
            shop=self.call(b,1845,p.cid,0)
            self.assertEqual(fields(shop[0],1810,['shop_buy',('array','number')])[1],[1,2])
            self.assertEqual(goods(b,is_pet,1),[])
            self.assertEqual(goods(b,is_pet,2)[0]['id'],second['id'])
            self.assertEqual(mid(self.call(b,1852,p.cid,2)[0]),98)
            bought=self.call(b,1839,p.cid,second['id'],1,100)
            self.assertTrue(any(mid(x) in (1809,1819) for x in bought if isinstance(x,bytes)))
            if not is_pet:
                self.assertEqual(goods(a,False,2)[0]['amount'],1)
                self.call(a,1843,p.cid,2,second['id'],0)
            self.assertEqual(goods(a,is_pet,2),[])
            self.assertEqual(mid(self.call(a,1852,p.cid,2)[0]),1806)
            self.assertEqual(mid(self.call(a,1852,p.cid,2)[0]),98)
            self.assertEqual(mid(self.call(a,1841,p.cid,2)[0]),98)
            self.assertEqual(goods(a,is_pet,1),[])
            self.assertEqual(mid(self.call(a,1852,p.cid,1)[0]),98)
        with q.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(q.cid,)).fetchone()[0],4800)
            self.assertEqual(db.execute('SELECT proceeds FROM native_afei_shops WHERE owner=?',(p.cid,)).fetchone()[0],140)
            self.assertEqual(db.execute('SELECT proceeds FROM native_guardian_shops WHERE owner=?',(p.cid,)).fetchone()[0],140)
            self.assertEqual(db.execute('SELECT count(*) FROM native_counter_extra_pages').fetchone()[0],0)

    def test_counter_search_owner_hourly_min_and_both_ledgers(self):
        from time import time
        from unittest.mock import patch
        from native946_afei_society import CHAMBER,Chamber
        from native946_growth import species
        from native946_guardian_chamber import GuardianChamber
        from native946_lua_values import table
        from native946_summons import STARTER_TYPE
        from native946_world import world
        a,b=self.a,self.b;p,q=a.progression,b.progression
        npc=world().npc(*CHAMBER)
        for g in (a,b):
            g.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
            self.assertEqual(mid(Chamber(g).execute(CHAMBER[1],dict(op='counter_search'))[-1]),1804)
        self.assertEqual(mid(self.call(a,4024)[-1]),1814)
        pet=a.summons.acquire(STARTER_TYPE,'chamber-shelf-history')
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=2000,level=80 WHERE id IN (?,?)',(p.cid,q.cid))
            db.execute('INSERT INTO native_afei_shops(owner,open) VALUES(?,1)',(p.cid,))
            db.execute('INSERT INTO native_guardian_shops(owner,open) VALUES(?,1)',(p.cid,))
            lot=db.execute('INSERT INTO native_afei_shop_goods(owner,kind,quantity,price) VALUES(?,4001,4,404)',(p.cid,)).lastrowid
            db.execute('UPDATE summons SET fight=0,show=0 WHERE id=?',(pet,))
            db.execute('INSERT INTO native_guardian_shop_stock(owner,summon_id,price) VALUES(?,?,?)',(p.cid,pet,200))
            # This offer spans the hour boundary; a cheaper current-hour listing is excluded.
            hour=int(time())//3600*3600
            db.execute('UPDATE native_counter_price_times SET started=? WHERE lot=?',(hour-60,lot))
            db.execute('INSERT INTO native_afei_shop_goods(owner,kind,quantity,price) VALUES(?,4001,1,80)',(p.cid,))
        menu=self.call(a,4024)
        self.assertEqual(mid(menu[-1]),1025)
        self.assertEqual({act['op'] for act in a.dialog_actions},{'native_item_owner','guardian_owner'})
        Chamber(a).execute(CHAMBER[1],dict(op='native_item_owner'))
        tree=table(fields(self.call(b,1848)[0],1805,['string'])[0])
        self.assertEqual(tree[600]['Sub'][605]['Name'],'药品食品')
        with patch('native946_counter_queries.time',return_value=hour+300):
            self.assertEqual(fields(self.call(a,4026,4001)[0],4025,['number']*2),[4001,101])
            self.assertEqual(mid(self.call(b,4026,4001)[0]),98)
        def find(venue,kinds):
            return self.wire(b,1850,['number',('array','number')],[venue,kinds])[0]
        def advanced(venue,cat,kinds):
            result=self.wire(b,1838,['number',('array','number'),'number','number'],[cat,kinds,1,venue])
            return fields(result[0],1801,[('array','shop_advsearch_obj')])[0]
        listed=fields(find(1,[4001]),1799,[('array','search_item')])[0]
        self.assertEqual([r['price'] for r in listed],[80,101])
        self.assertEqual(advanced(1,800,[4001]),[])
        self.assertEqual(len(advanced(1,605,[4001])),2)
        self.assertIn(1809,list(map(mid,self.call(b,1839,p.cid,lot,2,101))))
        self.assertEqual(mid(self.call(b,1839,p.cid,lot,2,101)[0]),98)
        history=lambda:fields(self.call(a,3490,p.cid)[0],3489,['number','number',('array','shop_history')])
        self.assertEqual(mid(self.call(b,3490,p.cid)[0]),98)
        h=history()
        self.assertEqual((h[1],h[2][0]['num'],h[2][0]['cash'],h[2][0]['goods_name']),(1,2,202,'益气散'))
        self.assertGreater(h[2][0]['time'],0)
        pets=fields(find(2,[STARTER_TYPE]),1800,[('array','search_summon')])[0]
        self.assertEqual(pets[0]['id'],pet)
        matches=advanced(2,900,[STARTER_TYPE])
        self.assertEqual((matches[0]['id'],matches[0]['shop_type']),(pet,2))
        response=self.call(b,1839,p.cid,pet,1,200)
        if len(response)==1 and mid(response[0])==98:self.fail(fields(response[0],98,['string','string','number','number'])[0])
        GuardianChamber(a).execute(CHAMBER[1],dict(op='native_description'))
        h=history()
        self.assertEqual((h[1],h[2][0]['num'],h[2][0]['cash'],h[2][0]['goods_name']),(2,1,180,species(STARTER_TYPE)['name']))
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT character_id FROM summons WHERE id=?',(pet,)).fetchone()[0],q.cid)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(q.cid,)).fetchone()[0],1598)

    def test_fragmented_point_consignment_ledger_and_quote(self):
        from native946_consignment import LISTING_SECONDS,wallet
        from unittest.mock import patch
        a,b=self.a,self.b
        with a.progression.transaction() as db:
            for p in (a.progression,b.progression):
                db.execute('INSERT INTO native_card_accounts(username,consignment_points) VALUES(?,20)',(p.owner,))
        with patch('native946_consignment.time',return_value=1900000000) as clock:
            self.assertEqual(mid(self.call(a,1498,8,100)[0]),1302)
            self.assertEqual(mid(self.call(a,1498,13,100)[0]),98)
            rows=fields(self.call(b,1441,1)[0],1243,['number',('array','card_point')]+['number']*6)
            self.assertEqual((rows[1][0]['point'],rows[1][0]['avg_price'],rows[2]),(8,100,20))
            data=self.wire(b,1442,['number','byte','string','byte'],[3,1,'',0])
            self.assertEqual(fields(data[0],1244,['number']*3+['byte','string','byte'])[:3],[3,100,300])
            clock.return_value+=LISTING_SECONDS+1
            with a.progression.transaction(write=False) as db:
                self.assertEqual(wallet(db,a.progression.owner,int(clock.return_value)),20)
            self.assertEqual(fields(self.call(a,1479,1)[0],1302,[('array','card_point')]+['number']*3)[0],[])
            self.assertEqual(mid(self.call(a,1498,20,2)[0]),1302)

    def test_item_chamber_open_stock_cash_and_partial_sale(self):
        from native946_afei_society import CHAMBER,Chamber
        from native946_world import world
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        npc=world().npc(*CHAMBER)
        for g in (a,b):
            g.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
        def door(g,op):
            Chamber(g).execute(CHAMBER[1],dict(op=op))
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=55,gold=2000 WHERE id IN (?,?)',(p.cid,q.cid))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,6001,8,20,4)',(p.cid,)).lastrowid
        self.assertEqual(mid(self.wire(a,1847,['number','string'],[1,'云间物品'])[0]),98)
        door(a,'native_item_open')
        self.assertIn(1818,list(map(mid,self.wire(a,1847,['number','string'],[1,'云间物品']))))
        self.assertEqual(mid(self.wire(a,1847,['number','string'],[1,'云间物品'])[0]),98)
        self.assertEqual(mid(self.wire(a,1846,['number','string'],[p.cid,'四季商铺'])[0]),1813)
        self.wire(a,1851,['number','string'],[p.cid,'本服物品'])
        self.call(a,1842,p.cid,200)
        self.call(a,1842,p.cid,200)
        self.assertIn(1811,list(map(mid,self.call(a,1853,p.cid,1,iid,100))))
        self.assertEqual(mid(self.call(a,1853,p.cid,1,iid,100)[0]),98)
        stock_fields=['number','number',('array','shop_item')]
        stock=fields(self.call(a,1841,p.cid,1)[0],1811,stock_fields)[2]
        lot=stock[0]['id']
        self.assertEqual((stock[0]['price'],stock[0]['amount']),(100,4))
        door(b,'native_item_browse')
        self.assertIn('四季商铺'.encode('gb18030'),self.call(b,1849,1,1)[0])
        self.assertEqual(fields(self.call(b,1844,p.cid)[0],1807,['number','string'])[1],'本服物品')
        self.assertEqual(mid(self.call(b,1845,p.cid,0)[0]),1810)
        self.assertEqual(mid(self.call(b,1843,p.cid,1,lot,0)[0]),98)
        self.assertEqual(mid(self.call(b,1839,p.cid,lot,2,1)[0]),98)
        self.assertIn(1809,list(map(mid,self.call(b,1839,p.cid,lot,2,100))))
        self.assertEqual(mid(self.call(b,1839,p.cid,lot,2,100)[0]),98)
        self.call(a,1841,p.cid,1)
        self.assertIn(1811,list(map(mid,self.call(a,1843,p.cid,1,lot,0))))
        self.assertEqual(mid(self.call(a,1843,p.cid,1,lot,0)[0]),98)
        self.assertEqual(mid(self.call(b,1839,p.cid,lot,2,100)[0]),98)
        self.call(a,1854,p.cid,380,0)
        self.call(a,1854,p.cid,380,0)
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT proceeds FROM native_afei_shops WHERE owner=?',(p.cid,)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0],2179)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(q.cid,)).fetchone()[0],1800)
            for who in (p.cid,q.cid):
                self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=6001',(who,)).fetchone()[0],2)
        door(a,'native_item_open')
        self.assertIn(1818,list(map(mid,self.wire(a,1847,['number','string'],[2,'四季守护']))))
        door(b,'native_item_browse')
        self.assertEqual(mid(self.call(b,1849,2,1)[0]),1812)
        self.assertEqual(mid(self.call(b,1849,1,1)[0]),1812)

    def test_guardian_shop_owner_transactions(self):
        from native946_afei_society import CHAMBER
        from native946_guardian_chamber import GuardianChamber
        from native946_summons import STARTER_TYPE
        from native946_world import world
        a,b=self.a,self.b
        p=a.progression
        npc=world().npc(*CHAMBER)
        for g in (a,b):
            g.character.update(map_id=CHAMBER[0],x=npc['x']//20,y=npc['y']//20)
        with p.transaction() as db:
            db.execute('INSERT INTO native_guardian_shops(owner,open) VALUES(?,1)',(p.cid,))
            db.execute('UPDATE characters SET gold=5000 WHERE id=?',(p.cid,))
        sid=a.summons.acquire(STARTER_TYPE,'guardian-shop-test')
        owner=GuardianChamber(a)
        owner.execute(CHAMBER[1],dict(op='native_description'))
        GuardianChamber(b).execute(CHAMBER[1],dict(op='native_browse'))
        for g,expected in [(b,98),(a,1813)]:
            self.assertEqual(mid(self.wire(g,1846,['number','string'],[p.cid,'云栖守护'])[0]),expected)
        self.assertEqual(mid(self.call(b,1842,p.cid,300)[0]),98)
        self.call(a,1842,p.cid,300)
        self.call(a,1842,p.cid,300)
        self.call(a,1854,p.cid,100,0)
        self.call(a,1854,p.cid,100,0)
        self.assertEqual(mid(self.call(a,1854,p.cid,500,0)[0]),98)
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT proceeds FROM native_guardian_shops WHERE owner=?',(p.cid,)).fetchone()[0],200)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0],4800)
        self.assertEqual(mid(self.call(a,1853,p.cid,1,sid,600)[0]),98)
        self.assertEqual(mid(self.call(a,728,sid)[0]),684)
        self.assertEqual(mid(self.call(b,728,sid)[0]),98)
        a.summons.status(sid,2)
        a.summons.status(sid,4)
        self.assertEqual(mid(self.call(a,1853,p.cid,1,sid,600)[0]),1820)
        self.assertEqual(mid(self.call(a,1853,p.cid,1,sid,600)[0]),98)
        self.assertEqual(mid(self.call(b,728,sid)[0]),684)
        from unittest.mock import patch
        with patch.object(b.party_service,'online',return_value=None):
            self.assertEqual(mid(self.call(b,728,sid)[0]),684)
        catalog=self.call(b,1849,2,1)[0]
        self.assertIn('云栖守护'.encode('gb18030'),catalog)
        self.assertEqual(mid(self.call(a,1843,p.cid,1,sid,0)[0]),1808)
        self.assertEqual(mid(self.call(a,1843,p.cid,1,sid,0)[0]),98)
        self.assertEqual(a.summons.get(sid)['id'],sid)
        self.assertEqual(mid(self.call(b,728,sid)[0]),98)

    def test_legacy_transform_both_request_families(self):
        from native946_legacy_transform import CARDS, SYSTEM, album
        from native946_role_systems import save
        g=self.a
        p=g.progression
        first,second=6138,6139
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=10000,level=10 WHERE id=?',(p.cid,))
        for k in (2084,2089):
            self.assertEqual(mid(self.call(g,k)[0]),2070)
        self.assertEqual(fields(self.call(g,2080)[0],2072,['number']*4),[0,1,100,0])
        self.assertEqual(mid(self.call(g,2081,1)[0]),2071)
        self.assertEqual(mid(self.call(g,2081,1)[0]),98)
        self.assertEqual(mid(self.call(g,2077,first)[0]),2068)
        self.assertEqual(mid(self.call(g,2082,first,3)[0]),2067)
        self.assertEqual(mid(self.call(g,2082,first,3)[0]),98)
        self.assertEqual(fields(self.call(g,3142,first)[0],3141,['number','string','number','number','number'])[-1],3)
        self.assertEqual(mid(self.call(g,2083,first,1)[0]),2067)
        self.assertEqual([mid(x) for x in self.call(g,2086,second)],[2068,2075])
        self.assertEqual(mid(self.call(g,2087,second,2)[0]),2067)
        self.call(g,3142,second)
        self.assertEqual(mid(self.call(g,2088,second,1)[0]),2067)
        self.call(g,3142,second)
        self.assertEqual(mid(self.call(g,2090,second)[0]),2067)
        self.call(g,3142,first)
        self.assertEqual(mid(self.call(g,2085,first)[0]),2067)
        self.assertEqual(CARDS[first]['shape'],g.character['appearance']['shape'])
        secret=next(k for k,v in CARDS.items() if v['kind']==2)
        self.assertEqual(mid(self.call(g,2079,secret)[0]),2069)
        self.assertEqual(mid(self.call(g,2078,secret)[0]),98)
        with p.transaction() as db:
            record=album(db,p.cid)
            self.assertEqual(record['stamina'],95)
            self.assertEqual(record['stock'][str(first)],1)
            record['level']=225
            save(db,p.cid,SYSTEM,record)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',(p.cid,)).fetchone()[0],9900)
            ii=db.execute('SELECT id FROM inventory WHERE character_id=? AND type=?',(p.cid,second)).fetchone()[0]
        self.assertEqual(mid(self.call(g,2078,secret)[0]),2073)
        fresh=self.call(g,807,p.cid,ii)
        self.assertNotEqual(mid(fresh[0]),98)
        self.assertEqual(CARDS[second]['shape'],g.character['appearance']['shape'])
        self.assertEqual(p.attribute_values()['Tili'],95)
        from native946_gameplay import NativeGameplay
        rejoined=NativeGameplay(self.characters.list(p.owner)[0],self.characters,lambda:())
        self.assertEqual(self.call(rejoined,2089),self.call(g,2089))

    def test_946_farm_field_shop_visits_and_restart(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_farm import EXIT, HK, field, menu, peer_updates, visit
        from native946_gameplay import NativeGameplay
        from native946_trade import Trade
        a,b=self.a,self.b;p=a.progression;other=b.progression.cid
        stamp=int(datetime(2026,12,1,12,tzinfo=HK).timestamp())
        with patch('native946_farm.now',return_value=stamp) as clock:
            self.assertEqual(mid(self.call(a,5245,0)[0]),98)
            with p.transaction() as db:
                db.execute('UPDATE characters SET level=80')
            self.assertEqual(mid(self.call(a,5250)[0]),5234)
            self.assertTrue(any(mid(pkt)==5232 for pkt in self.call(a,5245,0)))
            self.assertEqual(a.character['map_id'],2461)
            self.assertEqual(mid(self.call(a,5244)[0]),5231)
            self.assertEqual(mid(self.call(a,5256)[0]),5241)
            self.assertEqual(mid(self.call(a,5246,2,1)[0]),5241)
            self.assertEqual(mid(self.call(a,5246,2,1)[0]),98)
            self.assertEqual(mid(self.call(a,5251,1,1)[0]),5242)
            self.assertEqual(mid(self.call(a,5251,1,1)[0]),98)
            self.assertEqual(mid(self.call(a,5248,1)[0]),98)
            self.assertEqual(mid(self.call(a,5252,1)[0]),5235)
            self.assertEqual(mid(self.call(a,5254,1)[0]),5238)
            self.assertEqual(mid(self.call(a,5254,2)[0]),5237)
            self.call(b,5245,0)
            self.assertNotIn(1590,[mid(pkt) for pkt in peer_updates(a)])
            self.assertEqual(mid(self.call(b,5253,1)[0]),5236)
            self.call(b,5245,p.cid)
            self.assertIn(1590,[mid(pkt) for pkt in peer_updates(a)])
            clock.return_value=stamp+1900
            self.assertEqual(mid(self.call(b,5248,1)[0]),98)
            self.assertEqual(mid(self.call(b,5257,1)[0]),5242)
            self.assertEqual(mid(self.call(b,5257,1)[0]),98)
            self.assertEqual(mid(self.call(b,5245,0)[0]),98)
            self.assertEqual(mid(self.call(a,5243,other)[0]),98)
            with p.transaction(write=False) as db:
                self.assertEqual(visit(db,other)['pocket'],0)
                credits=field(db,p.cid,clock.return_value)['earned']
                self.assertGreater(credits,0)
            self.assertEqual(mid(self.call(a,5248,1)[0]),5242)
            self.assertEqual(mid(self.call(a,5248,1)[0]),98)
            self.assertEqual(mid(self.call(a,5249)[0]),5233)
            self.assertEqual(mid(self.call(a,5255,1)[0]),5240)
            self.assertEqual(mid(self.call(a,5255,2)[0]),5239)
            with p.transaction() as db:
                from native946_farm import store
                data=field(db,p.cid,clock.return_value)
                self.assertEqual(data['earned'],credits*10)
                data['total']=80000
                store(db,p.cid,data)
            self.assertEqual(mid(self.call(a,5247,2)[0]),5234)
            self.assertEqual(mid(self.call(a,5247,2)[0]),98)
            with p.transaction(write=False) as db:
                row=dict(db.execute('SELECT * FROM inventory WHERE character_id=? AND type=47663',(p.cid,)).fetchone())
                self.assertEqual(p.item_records(db,[row])[0]['can_trade'],0)
                with self.assertRaises(ValueError):
                    Trade.validate(db,p.cid,0,[row])
            fresh=NativeGameplay(self.characters.list(p.owner)[0],self.characters,lambda:())
            self.assertEqual(self.call(fresh,5250)[0],self.call(a,5250)[0])
            self.call(b,5245,0)
            b.character.update(x=82,y=91)
            menu(b,EXIT)
            self.wire(b,1032,['byte','number'],[1,EXIT])
            self.assertEqual(b.character['map_id'],2001)

    def test_farm_clock_across_close_and_unclaimed_pocket(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_farm import HK, active_seconds, crop_info, field, visit
        from native946_map import load_map
        a,b=self.a,self.b;p=a.progression
        def at(day,hour,minute):
            return int(datetime(2026,12,day,hour,minute,tzinfo=HK).timestamp())
        start=at(1,21,55)
        plant=dict(id=1,at=start,taken=0)
        self.assertEqual(active_seconds(start,at(2,10,24)),29*60)
        self.assertEqual(crop_info(1,plant,at(2,10,24))['is_mature'],0)
        self.assertEqual(crop_info(1,plant,at(2,10,25))['is_mature'],1)
        with patch('native946_farm.now',return_value=start) as clock:
            with p.transaction() as db:
                db.execute('UPDATE characters SET level=80')
            for g in (a,b):self.call(g,5245,0)
            self.call(a,5251,1,1)
            clock.return_value=at(2,8,0)
            self.assertEqual(mid(self.call(a,5248,1)[0]),98)
            clock.return_value=at(2,10,26)
            self.call(b,5245,p.cid)
            self.call(b,5257,1)
            with p.transaction(write=False) as db:
                due=visit(db,b.progression.cid)['pocket']
                self.assertGreater(due,0)
            clock.return_value+=6
            self.call(b,5245,0)
            self.call(b,5245,0)
            with p.transaction(write=False) as db:
                self.assertEqual(field(db,b.progression.cid,clock.return_value)['earned'],due)
                self.assertEqual(visit(db,b.progression.cid)['pocket'],0)
            self.assertTrue(load_map(2461).walkable(98,94))

    def test_farm_rank_reward_mail_late_login_and_claim(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_farm import HK, camp, field, store, deposit
        from native946_farm_settlement import check
        from native946_mail import initial_packets
        a,b=self.a,self.b
        p=a.progression
        def at(day,hour):
            return int(datetime(2026,12,day,hour,tzinfo=HK).timestamp())
        def post(g,mid,key):
            return self.wire(g,mid,['string'],[str(key)])
        def earn(g,points,stamp):
            with patch('native946_farm.now',return_value=stamp),p.transaction() as db:
                farm=field(db,g.character['id'],stamp)
                deposit(farm,points)
                store(db,g.character['id'],farm)
        for g in (a,b):
            earn(g,50,at(1,12))
        self.assertNotEqual(camp(p.cid,at(1,12)),camp(b.progression.cid,at(1,12)))
        earn(a,90,at(2,12))
        earn(b,40,at(2,12))
        born=at(2,22)
        with patch('native946_farm.now',return_value=born),patch('native946_reward_mail.time',return_value=born):
            inbox=[x for x in initial_packets(a) if mid(x)==4136]
            self.assertEqual(len(inbox),1)
            types=['string']+['number']*5+['string']*3
            info=fields(inbox[0],4136,types)
            key=info[0]
            self.assertEqual(info[1:6],[0,0,born,born+7*86400,68])
            self.assertIn('47833',info[7])
            self.assertEqual(check(a),())
            self.assertFalse(any(mid(x)==4136 for x in initial_packets(b)))
            post(b,4138,key)
            self.assertIn(4136,[mid(x) for x in post(a,4137,key)])
            post(a,4139,key)
            with patch('native946_player_market.bag_slot',side_effect=ValueError('背包已满')):
                self.assertEqual(mid(post(a,4138,key)[0]),98)
            self.assertIn(4136,[mid(x) for x in post(a,4138,-1)])
            post(a,4138,key)
            with p.transaction(write=False) as db:
                row=db.execute('SELECT seen,claimed FROM native_reward_mail WHERE id=?',(key,)).fetchone()
                self.assertEqual(tuple(row),(1,1))
                self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=47833',(p.cid,)).fetchone()[0],1)
                self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=47833',(b.progression.cid,)).fetchone()[0],0)
            self.assertEqual(mid(post(a,4137,-1)[0]),4135)
            self.assertFalse(any(mid(x)==4136 for x in initial_packets(a)))
        late=at(16,12)
        with patch('native946_farm.now',return_value=late),patch('native946_reward_mail.time',return_value=late):
            total=[x for x in initial_packets(a) if mid(x)==4136]
            self.assertEqual(len(total),1)
            self.assertEqual(fields(total[0],4136,types)[5],67)
            self.assertIn('48135',fields(total[0],4136,types)[7])
            other=[x for x in initial_packets(b) if mid(x)==4136]
            self.assertIn('48136',fields(other[0],4136,types)[7])
            self.assertEqual(len([x for x in initial_packets(a) if mid(x)==4136]),1)
        with patch('native946_reward_mail.time',return_value=at(25,12)):
            post(a,4138,fields(total[0],4136,types)[0])
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=48135',(p.cid,)).fetchone()[0],0)
            self.assertEqual(mid(post(a,4137,-1)[0]),4135)

    def test_forum_publication_donation_election_and_permissions(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_forum import TZ
        a,b=self.a,self.b;p=a.progression;q=b.progression
        sf=lambda g,n,v:self.wire(g,n,['string'],[v])
        route=self.call
        with patch('native946_forum.time',return_value=int(datetime(2026,12,1,12,tzinfo=TZ).timestamp())) as clock:
            self.call(a,5312)
            self.wire(a,1032,['byte','number'],[8,p.cid])
            self.assertEqual(mid(self.wire(a,1032,['byte','number'],[1,p.cid])[0]),563)
            self.assertEqual(mid(route(a,566,0)[0]),555)
            created=self.wire(a,567,['string','string'],['装备交换','欢迎讨论'])
            specs=['number','string','number','string','string','number','string','string','string',('array','donateinfo'),'number']
            ident=fields(created[0],562,specs)[0]
            self.assertEqual(mid(self.wire(a,567,['string','string'],['装备交换','欢迎讨论'])[0]),562)
            self.assertEqual(mid(route(a,566,ident)[0]),555)
            self.assertEqual(mid(route(a,575,1)[0]),559)
            self.assertEqual(mid(route(b,574,1)[0]),558)
            self.assertEqual(mid(route(b,580,1)[0]),563)
            self.assertEqual(fields(route(b,577,ident)[0],562,specs)[7],'欢迎讨论')
            self.wire(b,578,['number','string'],[ident,'有新回复'])
            self.wire(b,578,['number','string'],[ident,'有新回复'])
            result=fields(route(a,572,ident,1)[0],561,['number','number',('array','reply_info')])
            self.assertEqual([(x['index'],x['autherid'],x['content']) for x in result[2]],[(1,q.cid,'有新回复')])
            edit=lambda g,n,floor,s:self.wire(g,n,['number','number','string'],[ident,floor,s])
            self.assertEqual(mid(edit(a,571,1,'他人的回复')[0]),98)
            self.assertEqual(mid(edit(b,571,1,'编辑回复')[0]),562)
            self.assertEqual(mid(edit(b,569,0,'删他人的帖')[0]),98)
            with p.transaction() as db:
                db.execute('UPDATE characters SET gold=500 WHERE id IN (?,?)',(p.cid,q.cid))
            self.assertEqual(mid(route(b,576,ident)[0]),562)
            donate=lambda g,x:self.wire(g,570,['number','number','string'],[ident,x,'支持'])
            self.assertEqual(mid(donate(a,5)[0]),98)
            self.assertEqual(mid(donate(b,501)[0]),98)
            self.assertEqual(fields(donate(b,100)[0],562,specs)[5],100)
            self.assertEqual(fields(donate(b,100)[0],562,specs)[5],100)
            with p.transaction(write=False) as db:
                self.assertEqual(dict(db.execute('SELECT id,gold FROM characters WHERE id IN (?,?)',(p.cid,q.cid)).fetchall()),
                                 {p.cid:600,q.cid:400})
            self.assertEqual(mid(sf(a,568,'提前修改')[0]),98)
            self.assertEqual(mid(sf(a,579,'我来管理论坛')[0]),564)
            self.assertEqual(fields(route(b,573,p.cid)[0],565,['string']),['我来管理论坛'])
            self.assertEqual(mid(route(a,581,p.cid)[0]),98)
            self.assertEqual(mid(route(b,581,p.cid)[0]),564)
            self.assertEqual(fields(route(b,581,p.cid)[0],564,[('array','forum_vote_info')])[0][0]['votecount'],1)
            clock.return_value+=7*86400
            self.assertEqual(mid(sf(a,568,'新任版主已上任')[0]),563)
            self.assertEqual(mid(sf(b,568,'冒名修改')[0]),98)
            self.assertEqual(mid(edit(a,569,1,'违反版规')[0]),562)
            self.assertEqual(mid(edit(a,569,0,'本人删帖')[0]),563)
            self.assertEqual(mid(route(b,577,ident)[0]),98)

    def test_needle_mount_order_is_used_on_guardian_death(self):
        from native946_role_battle import Runtime,solo_fighters
        from test_native946_innate_effects import AlwaysProc
        from native946_summons import STARTER_TYPE
        a,b=self.a,self.b;p=a.progression
        self.assertEqual(mid(self.call(a,3124)[0]),98)
        sid=a.summons.acquire(STARTER_TYPE,'needle-test-active')
        first=a.summons.acquire(STARTER_TYPE,'needle-test-first')
        second=a.summons.acquire(STARTER_TYPE,'needle-test-second')
        with p.transaction() as db:
            db.execute("INSERT INTO cosmetic_features VALUES(?, 'mount:28',0,0)",(p.cid,))
        move=lambda g,i,d:self.wire(g,3126,['number','byte'],[i,d])
        self.assertEqual(fields(self.call(a,3124)[0],3123,[('array','number')])[0], [sid,first,second])
        self.assertEqual(fields(move(a,second,0)[0],3125,[('array','number')])[0],[sid,second,first])
        self.assertEqual(fields(move(a,second,1)[0],3125,[('array','number')])[0],[sid,first,second])
        move(a,second,0)
        self.assertEqual(mid(move(b,second,0)[0]),98)
        self.assertEqual(mid(move(a,second,2)[0]),98)
        a.summons.status(sid,1)
        self.call(a,2308,28,4,1,sid)
        self.assertNotIn('needle_entry_rate',a.summons.get(sid))
        self.wire(a,2307,['number','number',('array','number'),('array','number')],[28,4,[],[4301,4307]])
        self.assertEqual(a.summons.get(sid)['needle_entry_rate'],200)
        a.begin_battle()
        fighters=solo_fighters(a)
        runtime=Runtime(fighters,{p.cid:a},1,AlwaysProc(),a.battle)
        self.assertEqual(mid(move(a,second,1)[0]),98)
        with p.transaction() as db:
            runtime.db=db
            fighters[sid]['hp']=0
            runtime.flash_guardian(fighters[sid])
        self.assertEqual(a.battle['pet']['id'],second)
        self.assertNotIn(first,a.battle['participants'])

    def test_old_postbox_uses_owned_snapshot_across_arrivals(self):
        a,b=self.a,self.b
        p=a.progression
        types=['byte','byte','string','string','number','string']
        slot=lambda g,i: self.wire(g,1520,['byte'],[i])
        delete=lambda g,ids: self.wire(g,1518,[('array','byte')],[ids])
        def deliver(body):
            with p.transaction() as db:
                db.execute('INSERT INTO native_player_mail(sender,receiver,kind,content,sent) VALUES(?,?,1,?,41)',
                           (b.progression.cid,p.cid,body))
        deliver('第一封')
        self.assertEqual(mid(slot(b,1)[0]),98)
        self.assertEqual(self.call(b,1519)[0],packet(1516,[('array','post_info')],[[]]))
        records=fields(self.call(a,1519)[0],1516,[('array','post_info')])[0]
        self.assertEqual((records[0]['type'],records[0]['icon'],records[0]['read']),(2,b.character['role_id'],0))
        deliver('第二封')
        self.assertEqual(fields(slot(a,1)[0],1517,types)[-1],'第一封')
        self.assertEqual(mid(delete(a,[1,2])[0]),98)
        rows=fields(self.call(a,1519)[0],1516,[('array','post_info')])[0]
        self.assertEqual([r['read'] for r in rows],[0,1])
        self.assertEqual(mid(delete(a,[2])[0]),1183)
        self.assertEqual(mid(delete(a,[2])[0]),98)
        self.call(a,1519)
        self.assertEqual(fields(slot(a,1)[0],1517,types)[-1],'第二封')

    def test_native_world_actions_and_tianpeng_progress(self):
        from time import time
        a,b=self.a,self.b
        p=a.progression
        action=packet(1277,['number','number'],[p.cid,1])
        self.assertEqual(self.call(a,1459,1),(action,))
        self.assertIn(action,a.party_service.drain(b))
        b.character['map_id']+=1
        self.assertEqual(self.call(a,1459,13)[0],packet(1277,['number','number'],[p.cid,13]))
        self.assertEqual(a.party_service.drain(b),())
        self.assertEqual(mid(self.call(a,1459,15)[0]),98)
        a.character.setdefault('appearance',{})['mount_shape']=123
        self.assertEqual(mid(self.call(a,1459,1)[0]),98)
        self.assertEqual(mid(self.call(a,4167)[0]),98)
        with p.transaction() as db:
            db.execute("INSERT INTO native_dungeon_runs VALUES('tp-local',?,26,'test','entered',?)",(p.cid,int(time())+86400))
            db.execute("INSERT INTO native_dungeon_route_progress VALUES('tp-local',?,0)",(p.cid,))
        self.assertEqual(self.call(a,4167)[0],packet(4161,['number'],[1]))
        self.assertEqual(mid(self.call(b,4167)[0]),98)
        with p.transaction() as db:
            db.execute("UPDATE native_dungeon_route_progress SET stage=1 WHERE character_id=?",(p.cid,))
            db.execute("INSERT INTO native_tianpeng_puzzles VALUES('tp-local',?,8627,'{1,2,3}',1,2,3,0)",(p.cid,))
        self.assertEqual(self.call(a,4167)[0],packet(4161,['number'],[13]))
        with p.transaction() as db:
            db.execute("UPDATE native_tianpeng_puzzles SET solved=1 WHERE character_id=?",(p.cid,))
        self.assertEqual(self.call(a,4167)[0],packet(4161,['number'],[16]))

    def test_guardian_food_uses_one_owned_stack(self):
        from native946_summons import STARTER_TYPE
        g=self.a
        p=g.progression
        sid=g.summons.acquire(STARTER_TYPE,'guardian-meal')
        with p.transaction() as db:
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,6005,8,21,2)',(p.cid,)).lastrowid
            db.execute('UPDATE summons SET honesty=96 WHERE id=?',(sid,))
        args=['number','byte']
        self.assertEqual(mid(self.wire(g,2794,args,[6006,1])[0]),98)
        self.assertNotEqual(mid(self.wire(g,2794,args,[6005,1])[0]),98)
        self.assertEqual(mid(self.wire(g,2794,args,[6005,1])[0]),98)
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?',(iid,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT honesty FROM summons WHERE id=?',(sid,)).fetchone()[0],100)

    def test_achievement_rank_and_owned_history(self):
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        types=['number','achieve_show_info','number','number',('array','achieve_top_list_info')]
        def ranked(tab,owner):
            return fields(self.call(a,16,tab,owner,1)[0],10,types)
        self.call(a,12,you,1)
        self.assertEqual([row['user_id'] for row in ranked(2,me)[-1]],[you])
        self.assertEqual([row['user_id'] for row in ranked(3,you)[-1]],[me])
        self.assertEqual(sorted(row['sort_index'] for row in ranked(1,me)[-1]),[1,2])
        self.assertIn(a.character['name'],fields(self.call(a,14,0)[0],8,['string','string'])[0])
        self.assertEqual(mid(self.call(a,16,5,me,1)[0]),98)

    def test_local_help_and_account_privacy(self):
        a,b=self.a,self.b
        me=a.progression.cid
        self.assertEqual([mid(x) for x in self.call(a,3538)],[1183,1025])
        self.assertEqual(mid(self.call(a,5312)[0]),1025)
        self.assertIn('本服账号可用游戏点'.encode('gb18030'), self.wire(a,1032,['byte','number'],[1,me])[0])
        self.assertIn('摘星袋'.encode('gb18030'),self.wire(a,1380,['string','number'],['哪里领取掉落',1])[0])
        self.wire(a,2786,['string','string'],['条目','这是本服收藏'])
        self.wire(a,2786,['string','string'],['条目','这是本服收藏'])
        self.assertIn('这是本服收藏'.encode('gb18030'),self.wire(a,1032,['byte','number'],[6,me])[0])
        self.call(b,5312)
        self.assertNotIn('这是本服收藏'.encode('gb18030'),self.wire(b,1032,['byte','number'],[6,b.progression.cid])[0])
        self.assertEqual(mid(self.wire(a,1379,['string','string','number'],['月卡','本服游戏点',1])[0]),98)

    def test_battle_terrain_and_atomic_discard(self):
        from native946_temp_inventory import PAGE
        from native946_world import world
        g=self.a
        p=g.progression
        with p.transaction() as db:
            bagid=db.execute('SELECT id FROM inventory WHERE character_id=? LIMIT 1',(p.cid,)).fetchone()[0]
            ids=[db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                            (p.cid,10010,PAGE,slot)).lastrowid for slot in (1,2)]
            db.execute("INSERT INTO native_object_locks VALUES(?,'item',?,1,0)",(p.cid,ids[1]))
        def discard(values):
            return self.wire(g,800,[('array','number')],[values])
        for invalid in ((ids[0],bagid),ids,(ids[0],ids[0])):
            self.assertEqual(mid(discard(invalid)[0]),98)
        with p.transaction() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE page=? AND character_id=?',(PAGE,p.cid)).fetchone()[0],2)
            db.execute("DELETE FROM native_object_locks WHERE kind='item' AND object_id=?",(ids[1],))
        discard(ids)
        self.assertEqual(mid(discard(ids)[0]),98)
        self.assertEqual(mid(self.call(g,2174)[0]),98)
        g.begin_battle()
        scene=g.character['map_id']
        msg=fields(self.call(g,2174)[0],2132,['string'])[0]
        self.assertIn(world().scene(scene)['scene_name'],msg)
        self.assertIn(str(world().battle_map(scene)),msg)

    def test_matchmaker_forms_gifts_and_marriage_experience(self):
        from datetime import datetime
        from unittest.mock import patch
        from native946_dating import TZ,celebrate,maintain
        from native946_lua_values import table
        a,b=self.a,self.b
        p,q=a.progression,b.progression
        sex=b.character['sex']
        form=['number','number','string','string','string']
        choices='{{1,3},{2},{3},{4}}'
        with patch('native946_dating.now',return_value=datetime(2026,12,2,12,tzinfo=TZ)) as clock:
            self.assertEqual(mid(self.call(a,937,sex,q.cid)[0]),98)
            self.assertIn('已登记',fields(self.wire(b,936,form,[28,1,'昌平区',choices,'愿遇知音'])[0],98,['string','string','number','number'])[0])
            self.assertEqual(mid(self.wire(b,936,form,[28,1,'昌平区','{{13},{2},{3},{4}}','愿遇知音'])[0]),98)
            types=[('array','mf_rank_info'),'string','number','number','number']
            row=fields(self.call(a,937,sex,q.cid)[0],932,types)[0][0]
            self.assertEqual((row['id'],row['district'],row['love_announce'],table(row['character_tbl'])[1][2]),(q.cid,'昌平区','愿遇知音',3))
            self.assertEqual(fields(self.wire(a,939,['number','string','number'],[sex,'Unmarried',1])[0],932,types)[0][0]['id'],q.cid)
            self.assertEqual(mid(self.call(a,938,sex,q.cid,4)[0]),98)
            with p.transaction() as db:
                db.execute('INSERT INTO cultivation_state(character_id,sanctification) VALUES(?,1) ON CONFLICT(character_id) DO UPDATE SET sanctification=1',(p.cid,))
                db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,10) ON CONFLICT(owner) DO UPDATE SET yubo=10',(p.owner,))
            panel=['string']+['number']*4+[('array','string'),('array','mf_richranking_info')]+['number']*3
            self.assertEqual(fields(self.call(a,941,sex,q.cid)[0],935,panel)[7:9],[3,1])
            self.assertEqual(mid(self.call(a,938,sex,q.cid,99)[0]),98)
            self.assertIn('送出5朵',fields(self.call(a,938,sex,q.cid,5)[-1],98,['string','string','number','number'])[0])
            self.assertEqual(mid(self.call(a,938,sex,q.cid,5)[0]),98)
            flower=fields(self.call(a,941,sex,q.cid)[0],935,panel)
            self.assertEqual((flower[3],flower[6][0]['id'],flower[7]),(5,p.cid,0))
            self.assertEqual(fields(self.call(a,940,1)[0],934,[('array','mf_richranking_info'),'number','number'])[0][0]['count'],5)
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(p.owner,)).fetchone()[0],8)
                celebrate(db,[q.cid]);celebrate(db,[q.cid])
                self.assertEqual(db.execute('SELECT pending FROM native_dating_wedding_xp WHERE cid=?',(p.cid,)).fetchone()[0],500)
                db.execute('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,2)',(q.cid,p.cid))
            self.assertEqual(mid(self.call(a,937,sex,q.cid)[0]),98)
            self.assertEqual(mid(self.call(a,938,sex,q.cid,1)[0]),98)
            clock.return_value=datetime(2027,1,1,6,5,tzinfo=TZ)
            maintain(a)
            with p.transaction(write=False) as db:self.assertEqual(db.execute('SELECT settled FROM native_dating_months').fetchone()[0],0)
            clock.return_value=datetime(2027,1,1,7,tzinfo=TZ)
            maintain(a);maintain(b)
            with p.transaction(write=False) as db:
                titles=dict(db.execute("SELECT name,character_id FROM native_hero_titles WHERE name LIKE '红娘%'"))
                self.assertEqual(titles,{'红娘一掷千金':p.cid,'红娘人气淑女':q.cid})
            self.assertEqual(fields(self.call(b,940,1)[0],934,[('array','mf_richranking_info'),'number','number'])[0],[])

    def test_classic_nine_rankings_and_hero_rank_pages(self):
        from native946_old_rankings import NAMES
        from native946_song_fireworks import METEOR_ITEM,open_panel
        from native946_friends import NORMAL
        from native946_lua_values import table
        g,h=self.a,self.b
        p,q=g.progression,h.progression
        def classic(index):
            return fields(self.call(g,22,index)[0],20,['number',('array','billboard_info')])[1]
        def header(index):
            return fields(self.call(g,1535,index)[0],1533,['number','number','string','number'])
        def lines(index,page=1):
            raw=fields(self.call(g,1536,index,page)[0],1534,['number']*3+[('array','string')])
            return [table(row) for row in raw[3]]
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=200,level=80 WHERE id=?',(p.cid,))
            db.execute('UPDATE characters SET gold=100,level=100 WHERE id=?',(q.cid,))
            db.execute('INSERT OR REPLACE INTO npc_bank_accounts VALUES(?,300)',(q.cid,))
            for n,(role,victory) in enumerate([(p,1),(q,0),(p,1)]):
                db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',(f'wild:bill:{n}',role.owner,role.cid,victory,0,0,1800000000))
            from native946_characters import ROLES
            human_role=next(int(key) for key,role in ROLES.items() if role['race']==1)
            db.execute('UPDATE characters SET role_id=?,race=1 WHERE id=?',(human_role,p.cid))
            db.execute('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,?)',(p.cid,q.cid,NORMAL))
            item=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,19,1)',(p.cid,METEOR_ITEM)).lastrowid
        for i in range(1,10):
            self.assertIsInstance(classic(i),list)
        self.assertEqual([r['id'] for r in classic(1)],[q.cid,p.cid])
        self.assertEqual([r['id'] for r in classic(2)],[p.cid])
        self.assertEqual(classic(5)[0]['score'],'400两')
        self.assertEqual([(r['id'],r['score']) for r in classic(6)],[(p.cid,'2胜')])
        self.assertEqual(mid(self.call(g,22,10)[0]),98)
        for index in NAMES:
            self.assertEqual(header(index)[0],index)
            self.assertIsInstance(lines(index),list)
        self.assertEqual(header(4)[1],2)
        with p.transaction() as db:db.execute('UPDATE characters SET gold=500 WHERE id=?',(p.cid,))
        self.assertEqual(lines(4)[0]['userid'],q.cid)
        self.assertEqual(header(4)[1],1)
        self.assertEqual(lines(4)[0]['info'][5],'500')
        self.assertEqual(mid(self.call(g,1536,4,2)[0]),98)
        self.assertEqual(header(7)[1],0)
        self.assertEqual(lines(7),[])
        open_panel(g,item)
        self.wire(g,428,['number','number','string'],[2,q.cid,'相聚长安'])
        self.assertEqual(g.last_event['action'],'song_firework_released')
        self.wire(g,428,['number','number','string'],[2,q.cid,'相聚长安'])
        for index,who in [(10,p.cid),(11,p.cid),(12,q.cid)]:
            header(index)
            self.assertEqual([(r['userid'],r['info'][5]) for r in lines(index)],[(who,1)])

    def test_replay_native_download_and_bookmarks(self):
        import sys
        import threading
        from functools import partial
        from pathlib import Path
        from urllib.parse import urlsplit
        from urllib.request import urlopen
        from http.server import ThreadingHTTPServer
        from unittest.mock import patch
        from Crypto.Cipher import ARC4
        import server
        from native946_replays import publish
        from native946_lua_values import table
        g,peer=self.a,self.b
        p=g.progression
        args=['number','byte','number','number']
        def listing():
            return fields(self.wire(g,4114,args,[101,1,1,8])[0],4110,args+['number',('array','oci_replay')])
        self.assertEqual(listing()[-2:],[0,[]])
        sample=next((Path(__file__).parent/'analysis/battle-backgrounds-20261127').rglob('flower-background.wrec'))
        with p.transaction() as db:
            rid=publish(db,sample,p.cid,101,'测试对手',1,3)
            self.assertEqual(publish(db,sample,p.cid,101,'测试对手',1,3),rid)
        row=listing()[-1][0]
        self.assertEqual(row['ReplayId'],rid)
        self.assertEqual(table(row['Attacker'])['Name'],g.character['name'])
        for _ in range(2):
            self.assertEqual(mid(self.wire(peer,4116,['number','number','byte'],[101,rid,1])[0]),4112)
        def mine(actor,tab):
            wiretypes=['byte','number','number']
            return fields(self.wire(actor,4115,wiretypes,[tab,1,8])[0],4111,wiretypes+['number',('array','oci_replay')])
        self.assertEqual(mine(peer,1)[-2],1)
        self.assertEqual(mine(peer,2)[-2],0)
        self.assertEqual(mine(g,2)[-2],1)
        self.assertEqual(mid(self.call(g,4117,501,rid)[0]),98)
        with ThreadingHTTPServer(('127.0.0.1',0),server.UpdateHandler) as http:
            port=http.server_address[1]
            with patch.object(server.UpdateHandler,'routes',server.UpdateHandler.routes.copy()), patch.object(server,'BASE_URL',f'http://127.0.0.1:{port}'), patch.object(server,'record'):
                worker=threading.Thread(target=http.serve_forever,daemon=True)
                worker.start()
                try:
                    from native946_replays import CLASSIC_NPC,classic_home,compression,schema
                    from native946_world import world
                    npc=world().npc(*CLASSIC_NPC)
                    g.character.update(map_id=CLASSIC_NPC[0],x=npc['x']//20,y=npc['y']//20)
                    with p.transaction() as db:
                        self.assertEqual(publish(db,sample,p.cid,101,'测试对手',1,3,classic_type='联赛录象',classic_name='长安演武'),rid)
                    panel=classic_home(g,CLASSIC_NPC[1])[-1]
                    self.assertEqual(fields(panel,624,[('array','rec_info')])[0][0]['rectype'],'联赛录象')
                    def classic(request,term):
                        args=['string','number' if request==626 else 'string']
                        row=self.wire(g,request,args,['联赛录象',term])[0]
                        return fields(row,625,['string','number','number',('array','rec_info')])[-1]
                    result,=classic(626,1)
                    self.assertEqual(result['name'],'长安演武')
                    self.assertEqual(classic(627,'演武'),[result])
                    self.assertEqual(classic(627,'不存在'),[])
                    self.assertEqual(classic(626,1),[])
                    self.assertTrue(result['url'].endswith('.wrec'))
                    with urlopen(result['url'],timeout=3) as raw_old:self.assertEqual(raw_old.read(),sample.read_bytes())
                    with p.transaction() as db:
                        db.execute('DELETE FROM native_classic_recordings WHERE replay=?',(rid,))
                        schema(db)
                    with urlopen(result['url'],timeout=3) as old:
                        legacy=old.read()
                    restored=table(compression().decompress(legacy[10:],int(legacy[:8],16)).decode('gb18030'))
                    self.assertEqual(restored['version'],946)
                    self.assertEqual(restored['commands'][1]['name'],'do_war_start')
                    _,_,seed,url=fields(self.call(g,4117,101,rid)[0],4113,['number','number','string','string'])
                    with urlopen(url,timeout=3) as response:
                        raw=response.read()
                    self.assertEqual(urlsplit(url).port,port)
                    recovered=ARC4.new(seed.encode('ascii')).decrypt(raw[raw.index(b'@')+2:]).decode('ascii')
                    obj=table(recovered)
                    self.assertEqual(obj['commands'][1]['name'],'do_war_start')
                    self.assertEqual(obj['version'],946)
                finally:
                    http.shutdown()
                    worker.join()
        self.assertEqual(listing()[-1][0]['Click'],1)
        self.wire(peer,4116,['number','number','byte'],[101,rid,0])
        self.assertEqual(mine(peer,1)[-2],0)

    def test_friend_signature_and_local_add(self):
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        msg,=self.call(a,601)
        token=fields(msg,1023,[('array','npc_chat'),('array','string'),('array','number'),'number','number'])[-2]
        self.assertEqual(mid(self.wire(a,1033,[('array','string'),'number'],[['祝你好运'],token])[0]),1183)
        self.assertEqual(mid(self.call(b,4946,me,7,1,0)[0]),98)
        result=self.call(b,4946,me,0,1,0)
        self.assertEqual(fields(result[0],583,['friend_info'])[0]['signature'],'祝你好运')
        self.assertEqual(fields(self.call(b,609,me)[0],590,['friend_info'])[0]['signature'],'祝你好运')
        self.assertEqual(mid(self.call(b,4946,you,0,1,0)[0]),98)

    def test_guild_messages_and_client_reports(self):
        a,b=self.a,self.b
        me,you=a.progression.cid,b.progression.cid
        post=['number','string','string']
        with a.progression.transaction() as db:
            db.execute("INSERT INTO native_guilds VALUES(42,'对照帮','',?,?,1,100,0)",(me,me))
            db.execute('INSERT INTO native_guild_members(character_id,guild_id,joined) VALUES(?,42,0)',(me,))
        self.assertEqual(mid(self.wire(a,1132,post,[you,'冒名','不能发布'])[0]),98)
        saved=self.wire(a,1132,post,[me,'约战','周末集合'])
        self.assertEqual(fields(saved[0],1085,[('array','org_msg')])[0][0]['title'],'约战')
        self.assertEqual(mid(self.call(b,1133,me)[0]),98)
        with a.progression.transaction() as db:
            db.execute('INSERT INTO native_guild_members(character_id,guild_id,joined) VALUES(?,42,0)',(you,))
        self.assertEqual(fields(self.call(b,1133,me)[0],1086,['number','string']),[me,'周末集合'])
        self.wire(a,1132,post,[me,'约战','今晚集合'])
        self.assertEqual(fields(self.call(b,1133,me)[0],1086,['number','string']),[me,'今晚集合'])
        for num,kinds,values,event in [(1406,['byte','byte','number','number'],[1,0,10,20],'client_display_report'),
                (2955,['number','string'],[5,'公告'],'spirit_mail_click'),(2956,['string'],['公告'],'spirit_mail_click'),
                (4585,['string','string'],['127.0.0.1','::1'],'client_address_report'),
                (3459,['number'],[3],'guide_panel_visit'),(3631,['string'],['本机错误'],'battle_client_traceback')]:
            self.assertEqual(self.wire(a,num,kinds,values),())
            self.assertEqual(a.last_event['action'],event)
            self.assertEqual(mid(self.call(a,num,tail=b'')[0]),98)

    def test_chapter_comment_reply_scores_and_retry(self):
        from native946_story_comments import table_wire
        a, b = self.a, self.b
        chapter = next(iter(REVIEW_CHAPTERS))
        other = next(k for k in REVIEW_CHAPTERS if k != chapter)
        initial = self.call(a,5455)
        self.assertEqual(initial,(packet(5456,['string','string'],['{}','{}']),))
        self.assertEqual(fields(self.call(a,5442,chapter)[0],5443,['number','string','number','number']),[chapter,'{}',0,0])
        msg = '这段剧情很好看'
        posted = self.wire(a,4341,['number','string'],[chapter,msg])
        _, key, text = fields(posted[0],5449,['number','string','string'])
        self.assertEqual(text,msg)
        self.assertEqual(posted,self.wire(a,4341,['number','string'],[chapter,msg]))
        self.assertEqual(mid(self.wire(b,4342,['number','string'],[other,key])[0]),98)
        like = self.wire(b,4342,['number','string'],[chapter,key])
        self.assertEqual(like,self.wire(b,4342,['number','string'],[chapter,key]))
        self.assertEqual(fields(like[0],5441,['number','string','number'])[-1],1)
        top = fields(self.call(b,5442,chapter)[0],5443,['number','string','number','number'])
        self.assertEqual(top[2:],[1,1])
        self.assertIn(table_wire(msg),top[1])
        self.assertIn('TotalReply',top[1])
        self.assertEqual(mid(self.wire(b,5437,['number','string','string','number'],[chapter,'我也很喜欢',key,99999])[0]),98)
        reply = self.wire(b,5437,['number','string','string','number'],[chapter,'我也很喜欢',key,a.progression.cid])
        listed = self.wire(a,5435,['number','string','number','number'],[chapter,key,0,5])
        self.assertEqual(mid(reply[0]),5434)
        self.assertEqual(mid(listed[0]),5434)
        page = fields(self.call(a,4343,chapter,1)[0],4338,['number','string','string',('array','string'),'number','number'])
        self.assertEqual(page[-2:],[1,1])
        args=['number','string',('array','number')]
        self.assertEqual(mid(self.wire(a,5436,args,[chapter,'',[10,6]])[0]),98)
        with a.progression.transaction() as db:
            db.execute("INSERT OR REPLACE INTO native_campaign_runs VALUES(?,?,0,'completed',1,0)",(a.progression.cid,REVIEW_CHAPTERS[chapter]['id']))
        self.assertEqual(mid(self.wire(a,5436,args,[chapter,'',[9,6]])[0]),98)
        rated=self.wire(a,5436,args,[chapter,'',[10,6]])
        self.assertEqual([mid(f) for f in rated],[5448,5456])
        self.assertEqual(rated,self.wire(a,5436,args,[chapter,'',[10,6]]))
        self.assertEqual(mid(self.wire(a,5436,args,[chapter,'',[8,8]])[0]),98)
        self.assertIn(b'9.2',self.call(b,5455)[0])
        self.assertEqual(fields(self.call(b,5439,a.progression.cid,chapter)[0],5440,['number']*4+['string'])[2:],[10,6,''])
        with a.progression.transaction(write=False) as db:
            self.assertEqual(tuple(db.execute('SELECT (SELECT count(*) FROM native_story_comments),(SELECT count(*) FROM native_story_likes),(SELECT count(*) FROM native_story_scores)').fetchone()),(2,1,1))
