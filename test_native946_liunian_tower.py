"""Five locally authenticated characters exercise the native tower requests."""
import unittest
from unittest.mock import patch
from local_accounts import LocalAccounts
from native946_gameplay import NativeGameplay
from native946_liunian_tower import BASE,KEY,NPC,DATA,profile,scene_packets
from native946_lua_values import table
from native946_role_systems import save
from native946_server_benefits import START
from test_native946_observed_requests import fields
import test_native946_wilderness_party as fixture
from test_native946_wilderness_party import mid

class TowerTests(unittest.TestCase):
    setUp=fixture.WildernessPartyTests.setUp
    call=fixture.WildernessPartyTests.call
    def test_full_five_role_battle_first_claim_sweep_and_ranking(self):
        now=int(START.timestamp())+3600
        with patch('native946_liunian_tower.time',return_value=now) as clock:
            for i in range(2,5):
                owner=f'towertest{i}'
                LocalAccounts(self.path).register(dict(username=owner,password='fixture-password'))
                char=self.characters.create(owner,'妖塔队员'+str(i),702)
                g=NativeGameplay(char,self.characters,lambda:())
                g.source_port=30000+i
                self.games.append(g)
            for g in self.games:
                x,y=BASE['EntryNpcPos'];g.characters.change_scene(g.progression.owner,g.progression.cid,g.character['map_id'],2001,x,y)
                g.character.update(map_id=2001,x=x,y=y)
                fixture.WildernessPartyTests.buff(self,g)
                self.assertIn(1589,map(mid,scene_packets(g,True)))
            a=self.a;p=a.progression
            self.assertEqual(mid(self.call(a,1034,NPC)[0]),1025)
            self.assertEqual(mid(self.call(a,5402)[0]),5401)
            self.assertEqual(mid(self.call(a,5403,1)[0]),98)
            self.call(a,2042,p.cid)
            for g in self.games[1:]:
                self.call(a,2039,g.progression.cid);self.call(g,2038,p.cid)
            self.assertEqual(len(self.svc.team(p.cid)['members']),5)
            self.assertEqual(mid(self.call(a,5403,1)[0]),98)
            with p.transaction() as db:
                db.execute('UPDATE cultivation_state SET rebirth=1')
            self.assertEqual(mid(self.call(self.b,5403,1)[0]),98)
            self.assertEqual(mid(self.call(a,5403,2)[0]),98)
            self.call(a,5403,1)
            battle=self.svc.battles[p.cid]
            self.assertEqual(len(battle.games),5)
            self.assertEqual(battle.enemies()[0]['name'],DATA['NpcConfig'][0]['Name'])
            fixture.WildernessPartyTests.fight(self,battle)
            with p.transaction(write=False) as db:
                self.assertEqual([(profile(db,g.progression.cid,now)['floor'],profile(db,g.progression.cid,now)['spent']) for g in self.games],[(1,1)]*5)
                self.assertEqual(db.execute("SELECT count(*) FROM battle_results WHERE battle_id LIKE 'lnyt:%' AND victory=1").fetchone()[0],5)
                self.assertTrue(all(db.execute('SELECT tongbao FROM cultivation_state WHERE character_id=?',(g.progression.cid,)).fetchone()[0]>=10 for g in self.games))
            wire=fields(self.call(a,5405)[0],5406,['string','string'])
            self.assertEqual(table(wire[0])['pass_count'],1)
            self.assertEqual(len(table(wire[1])),5)
            self.assertEqual(mid(self.call(a,5404,2)[0]),98)
            self.assertIn(5401,map(mid,self.call(a,5404,1)))
            self.assertEqual(mid(self.call(a,5404,1)[0]),98)
            with p.transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM inventory i JOIN cosmetic_expiry e ON e.item_id=i.id WHERE character_id=? AND type=53001 AND expires=-1',(p.cid,)).fetchone()[0],1)
            self.assertEqual(mid(self.call(a,5510)[0]),98)
            with p.transaction() as db:
                for n,kind in enumerate(['king']*20+['ghost']*47):
                    qid=db.execute('INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic) '
                                   'VALUES(?,?,0,?,?,?,2001,100,100,1,\'测试\',311,1)',(f'tower-live-{n}',kind,p.cid,now,now+1200)).lastrowid
                    ref=f'npcquest:{qid}:{p.cid}'
                    db.execute("INSERT INTO native_npc_quest_rewards VALUES(?,?,?,0,0,0,0,'{}','fixture')",(qid,p.cid,ref))
                    db.execute('INSERT INTO battle_results VALUES(?,?,?,?,?,?,?)',(ref,p.owner,p.cid,1,0,0,now))
            self.assertEqual(fields(self.call(a,5402)[0],5401,['string','string','number'])[2],301)
            self.assertIn(5401,map(mid,self.call(a,5510)))
            self.assertEqual(mid(self.call(a,5510)[0]),98)
            for _ in range(3):self.call(a,5402);self.call(a,5510)
            self.call(a,5402);self.assertEqual(mid(self.call(a,5510)[0]),98)
            with p.transaction(write=False) as db:self.assertEqual(profile(db,p.cid,now)['spent'],5)
            clock.return_value+=86400
            with p.transaction(write=False) as db:self.assertEqual(profile(db,p.cid,clock.return_value)['spent'],0)
            self.call(a,5403,2)
            battle=self.svc.battles[p.cid]
            with battle.atomic() as db:battle.settle(db,False)
            battle.finish(False)
            with p.transaction(write=False) as db:self.assertEqual(profile(db,p.cid,clock.return_value)['spent'],0)
            clock.return_value+=30*86400
            self.assertEqual(mid(self.call(a,5403,2)[0]),98)
            self.assertNotIn(1589,map(mid,scene_packets(a,True)))
            self.assertIn(5401,map(mid,self.call(self.b,5404,1)))
