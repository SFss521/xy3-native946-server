"""Exercise old 946 mentorship through its real two-role dispatcher."""
import unittest
from native946_mentorship import NPC,at_registrar
from native946_role_systems import state
from native946_world import world
from test_native946_observed_requests import fields
from test_native946_wilderness_party import mid
import test_native946_classified_requests as fixture

class MentorshipTests(unittest.TestCase):
    setUp=fixture.ClassifiedRequests.setUp
    call=fixture.ClassifiedRequests.call
    wire=fixture.ClassifiedRequests.wire
    def test_registry_consent_progress_graduation_and_rewards(self):
        a,b=self.a,self.b;p,q=a.progression,b.progression
        npc=world().npc(*NPC)
        for g in (a,b):g.character.update(map_id=NPC[0],x=npc['x']//20,y=npc['y']//20)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=120 WHERE id=?',(p.cid,))
            db.execute('UPDATE cultivation_state SET ascension=1,rebirth=2 WHERE character_id=?',(p.cid,))
            db.execute('UPDATE characters SET level=25 WHERE id=?',(q.cid,))
        def reg(g,op=1,txt='周末带新'):
            return self.wire(g,1786,['byte','string'],[op,txt])
        def apply():return self.call(b,1780,p.cid)
        self.assertEqual(mid(reg(b)[0]),98)
        self.assertEqual(mid(reg(a,1,'汉'*26)[0]),98)
        self.assertEqual(fields(reg(a)[0],1774,['byte']),[1])
        listing=fields(self.call(b,1788,1)[0],1776,['number','number',('array','shitu_master_info')])
        self.assertEqual((listing[2][0]['id'],listing[2][0]['info']),(p.cid,'周末带新'))
        self.assertEqual(fields(self.call(b,1787)[0],1775,[('array','shitu_master_info')])[0][0]['id'],p.cid)
        self.assertEqual(mid(self.call(b,1788,2)[0]),98)
        self.assertEqual(mid(apply()[0]),98)
        self.assertEqual(mid(self.call(b,1779)[0]),1777)
        at_registrar(a,NPC[1],{})
        act=next(row for row in a.dialog_actions if row.get('op')=='accept')
        at_registrar(a,NPC[1],act)
        with self.assertRaises(ValueError):at_registrar(a,NPC[1],act)
        self.assertEqual(mid(self.call(a,1779)[0]),1773)
        self.assertEqual(mid(self.call(b,1779)[0]),1770)
        self.assertEqual(mid(self.call(b,1783,q.cid,0)[0]),98)
        import test_native946_wilderness_party as wild
        from native946_wilderness import WildBattle,DATA as wilderness
        self.call(a,2042,p.cid);self.call(a,2039,q.cid);self.call(b,2038,p.cid)
        fight=WildBattle(a,[a,b],wilderness['zones'][0]);wild.WildernessPartyTests.fight(self,fight)
        with p.transaction(write=False) as db:self.assertEqual(state(db,p.cid,'mentor_tuition')['points'],1)
        def breakoff(g,mode):return self.wire(g,1781,['number','number','byte'],[q.cid,p.cid,mode])
        self.assertEqual(mid(breakoff(b,1)[0]),98)
        self.assertEqual(mid(self.call(a,1784,q.cid)[0]),98)
        aid=1110301
        self.assertEqual(mid(self.call(a,1782,q.cid,aid)[0]),98)
        with p.transaction() as db:db.execute('UPDATE characters SET level=30 WHERE id=?',(q.cid,))
        detail=fields(self.call(a,1783,q.cid,0)[0],1769,['number','shitu_disciple_detail',('array','shitu_achievement_info'),('array','string')])
        self.assertEqual(next(r['status'] for r in detail[2] if r['id']==aid),1)
        self.assertEqual(mid(self.call(a,1782,q.cid,aid)[0]),1768)
        self.assertEqual(mid(self.call(a,1782,q.cid,aid)[0]),98)
        self.assertEqual(mid(breakoff(b,2)[0]),98)
        self.assertEqual(mid(self.call(b,1779)[0]),1777)
        apply();at_registrar(a,NPC[1],{})
        at_registrar(a,NPC[1],next(row for row in a.dialog_actions if row.get('op')=='accept'))
        self.assertEqual(mid(self.call(a,1782,q.cid,aid)[0]),98)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=140 WHERE id=?',(q.cid,))
            db.execute('UPDATE cultivation_state SET rebirth=2 WHERE character_id=?',(q.cid,))
        grads=fields(self.call(a,1785,1)[0],1772,['number','number','number',('array','shitu_graduate_info')])
        self.assertEqual((grads[2],grads[3][0]['id'],grads[3][0]['award_shide']),(1,q.cid,50))
        self.assertEqual(fields(self.call(a,1784,q.cid)[0],1771,['number','number']),[q.cid,0])
        self.assertEqual(mid(self.call(a,1784,q.cid)[0]),98)
        at_registrar(a,NPC[1],{})
        redeem=next(row for row in a.dialog_actions if row.get('op')=='redeem')
        at_registrar(a,NPC[1],redeem)
        with self.assertRaises(ValueError):at_registrar(a,NPC[1],redeem)
        with p.transaction(write=False) as db:
            self.assertEqual(state(db,p.cid,'mentor_tuition')['points'],42)
        reg(a,0,'')
        self.assertEqual(fields(self.call(b,1787)[0],1775,[('array','shitu_master_info')])[0],[])
