from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from native946_codec import packet
from native946_fashion_compose import recipe
from native946_local_queries import CN_TIME
from native946_login import MessageReader
from native946_role_systems import save
from test_native946_observed_requests import fields
from test_native946_mount_stunts import take_field
import test_native946_wilderness_party as fixture


class LocalQueryTests(unittest.TestCase):
    setUp = fixture.WildernessPartyTests.setUp
    call = fixture.WildernessPartyTests.call

    def put(self, kind, amount=1):
        p=self.a.progression
        with p.transaction() as db:
            page,slot=p.free_bag_slot()
            return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                              (p.cid,kind,page,slot,amount)).lastrowid

    def fashion_page(self, game, page):
        raw=self.call(game,2522,page)[0]
        self.assertEqual(raw[:3], bytes([0,205,9]))
        r=MessageReader(raw[3:])
        self.assertEqual(r.string(),b'')
        self.assertEqual((r.integer(),r.integer()),(page,2))
        r.string()
        rows=[take_field(r,'fashion_merge_info') for _ in range(3)]
        r.finish()
        return rows

    def test_all_roles_recipes_and_fixed_fields(self):
        from native946_characters import ROLES
        from native946_fashion_refinement import ITEMS
        products=set()
        for role,person in ROLES.items():
            for page in (1,2):
                for _,kind in recipe({'role_id':int(role)},page):
                    self.assertEqual(ITEMS[str(kind)]['role'],person['name'])
                    products.add(kind)
        self.assertEqual(len(products),180)
        for page in (1,2):
            rows=self.fashion_page(self.a,page)
            self.assertEqual([row['equip_type'] for row in rows],[k for _,k in recipe(self.a.character,page)])
            self.assertTrue(all(r['tamount']==10 and r['amount']==0 for r in rows))
        for args in [(0,),(-1,),(3,),(1,2)]:
            self.assertEqual(self.call(self.a,2522,*args)[0][0],98)

    def test_vouchers_show_bag_and_cannot_spend_or_issue(self):
        p=self.a.progression
        voucher,kind=recipe(self.a.character,2)[0]
        iid=self.put(voucher,12)
        self.put(voucher,1)
        self.assertEqual(self.call(self.b,807,0,iid)[0][0],98)
        self.assertEqual(self.call(self.a,807,77,iid)[0][0],98)
        for _ in range(2):
            panel,notice=self.call(self.a,807,0,iid)
            self.assertEqual(panel,packet(2510,['number','number'],[1,2]))
            self.assertIn('13张',fields(notice,98,['string','string','number','number'])[0])
            self.assertEqual(self.fashion_page(self.a,2)[0]['amount'],0)
            self.assertEqual(self.call(self.a,2521,kind,2)[0][0],98)
        for args in [(kind,1),(kind,2,9)]:
            self.assertEqual(self.call(self.a,2521,*args)[0][0],98)
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=?',
                                        (p.cid,voucher)).fetchone()[0],13)
            self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=?',
                                        (p.cid,kind)).fetchone()[0],0)

    def test_tower_index_and_canjun_status(self):
        self.assertEqual(fields(self.call(self.a,3026)[0],3020,['number']*4),[1,0,0,100])
        self.assertEqual(fields(self.call(self.a,3023)[0],3018,['string']),['{}'])
        pet=self.a.summons.claim_starter()
        status=fields(self.call(self.a,3023)[0],3018,['string'])[0]
        self.assertIn(str(pet),status)
        self.a.summons.status(pet,2)
        from native946_canjun import CATALOG
        from native946_lua_values import table
        expected={} if CATALOG.get(self.a.summons.get(pet)['type'],{}).get('floor')==1 else {pet:{1:5}}
        self.assertEqual(table(fields(self.call(self.a,3023)[0],3018,['string'])[0]) or {},expected)
        self.assertEqual(self.call(self.a,3026,1)[0][0],98)

    def test_moonlight_box_verified_preview_only(self):
        title,guide=fields(self.call(self.a,4403)[0],227,['string','string'])
        self.assertIn('七彩月匣',title)
        for text in ('万妖塔30','捉鬼任务25','两仪幻境1','宝象国任务60','仅供查看'):
            self.assertIn(text,guide)
        self.assertEqual(self.call(self.a,4403,1)[0][0],98)

    def test_guide_and_global_topic(self):
        for game in (self.a,self.b):
            info,plan,stamp,*values=fields(self.call(game,5124,-1)[0],5121,
                           ['profile_info','number','number']+['string']*4)
            self.assertEqual((info['id'],plan,stamp),(game.progression.cid,-1,0))
            self.assertEqual(values,['{}']*4)
        self.assertEqual(self.call(self.a,5124,55555)[0][0],98)
        with patch('native946_local_queries.datetime') as clock:
            for day in [datetime(2026,6,17,tzinfo=CN_TIME),datetime(2026,6,21,23,59,59,tzinfo=CN_TIME)]:
                clock.now.return_value=day
                self.assertEqual(self.call(self.a,5149)[0][0],98)
            clock.now.return_value=datetime(2026,12,1,tzinfo=CN_TIME)
            self.assertEqual(fields(self.call(self.a,5149)[0],5148,
                               ['number']*3+['string']+['number']*2),[0,0,0,'{}',0,0])

    def test_liveness_old_history_and_real_weekly_claims(self):
        from native946_liveness import SYSTEM,award,balances
        p=self.a.progression
        monday=datetime(2026,11,30,tzinfo=CN_TIME)
        wed=monday+timedelta(days=2)
        with p.transaction() as db:
            save(db,p.cid,SYSTEM,dict(points=30,day=wed.date().isoformat(),claimed=[60]))
            self.assertIsNone(balances(db,p.cid,wed)['week_points'])
            self.assertEqual(balances(db,p.cid,monday+timedelta(days=7))['week_points'],0)
            save(db,p.cid,SYSTEM,dict(points=30,day=monday.date().isoformat(),claimed=[60]))
            self.assertEqual(balances(db,p.cid,wed)['week_points'],5)
            with patch('native946_liveness.score',return_value={'school':60}):
                award(db,p.cid,wed,60)
                award(db,p.cid,wed,60)
            self.assertEqual(balances(db,p.cid,wed)['week_points'],10)
        with patch('native946_liveness.day_start',return_value=wed):
            self.assertEqual(fields(self.call(self.a,3548)[0],3545,['string','number','number']),['{}',10,35])
            self.assertEqual(fields(self.call(self.b,3548)[0],3545,['string','number','number']),['{}',0,0])
