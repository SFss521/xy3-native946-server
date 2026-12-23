"""946 dialogue, battle, item and persistence checks for the Afei features."""
from datetime import datetime
from time import time
import unittest
from unittest.mock import patch

from native946_afei_expansion import AfeiWorld, AutoGhostBattle, CALENDAR_EVENTS, EVENTS, HK, STAR_EVENTS, ghost_tick, spawn, window
from native946_afei_society import CHAMBER, DIVORCE_CASH, MARRY_CASH
from native946_inventory_features import give
from native946_login import MessageReader
from native946_codec import number
from native946_combat_control import blocked
from native946_map import load_map
from native946_npc_quests import ACTIVITIES
from native946_ordinary_treasure import ADVANCED, destination
from native946_world import world
import test_native946_daily_content as base
from test_native946_npc_services import menu, mid


class AfeiExpansionTests(unittest.TestCase):
    setUp = base.DailyContentTests.setUp
    call = base.DailyContentTests.call
    buff = base.DailyContentTests.buff
    fight = base.DailyContentTests.fight
    position = base.DailyContentTests.position
    team = base.DailyContentTests.team

    def near(self, game, scene, nid):
        npc = world().npc(scene, nid)
        self.position(game, scene, *load_map(scene).nearest_walkable(npc['x']//20, npc['y']//20))

    def choose(self, game, nid, option):
        reply = game.receive(1032, MessageReader(bytes([option]) + number(nid)))
        return reply if isinstance(reply, tuple) else (reply,) if reply else ()

    def label(self, game, nid, prefix, *, look=True, replies=()):
        replies = self.call(game, 1034, nid) if look else replies
        options = menu(next(p for p in replies if mid(p) == 1025))[1]
        return next(i for i, s in enumerate(options, 1) if s.startswith(prefix))

    def enter_shop(self, game, nid):
        """商会总管一级菜单：先进「商会」二级菜单，再取商会功能选项。"""
        replies = self.call(game, 1034, nid)
        option = self.label(game, nid, '我想申请开店', look=False, replies=replies)
        return self.choose(game, nid, option)

    def shop_label(self, game, nid, prefix):
        replies = self.enter_shop(game, nid)
        return self.label(game, nid, prefix, look=False, replies=replies)

    def gold(self, game):
        with game.progression.transaction(write=False) as db:
            return db.execute('SELECT gold FROM characters WHERE id=?', (game.progression.cid,)).fetchone()[0]

    def items(self, game, kind):
        with game.progression.transaction(write=False) as db:
            return [tuple(row) for row in db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=? ORDER BY id',
                                                     (game.progression.cid, kind))]

    def test_all_activity_sites_and_windows_use_reachable_946_tiles(self):
        self.assertEqual(len(CALENDAR_EVENTS), 14)
        self.assertEqual(len(STAR_EVENTS), 69)
        self.assertEqual({int(EVENTS[i]['name'].split('级')[0]) for i in STAR_EVENTS}, set(range(1, 17)))
        for event_id, event in enumerate(EVENTS):
            with self.subTest(event=event['name']):
                for rule in event['timing']:
                    for day in rule['days']:
                        start = int(datetime(2026, 11, 23+day, rule['hours'][0], rule['minutes'][0], tzinfo=HK).timestamp())
                        self.assertEqual(window(event, start), start)
                        if day == rule['days'][0]:
                            for scene in event['scenes']:
                                spot = spawn(event_id, scene, start)
                                self.assertTrue(load_map(scene).walkable(spot['x'], spot['y']))

    def test_high_star_uses_afei_spawn_slot_for_settlement(self):
        index = next(i for i in STAR_EVENTS if EVENTS[i]['name'] == '13级地勇星')
        event = EVENTS[index]
        start = int(datetime(2026, 11, 27, 10, 0, tzinfo=HK).timestamp())
        scene = event['scenes'][0]
        spot = spawn(index, scene, start)
        self.buff(self.a)
        with self.a.progression.transaction() as db:
            db.execute('UPDATE progression SET cor=30000,strength=5000,speed=3000 WHERE character_id=?',
                       (self.a.progression.cid,))
        state = self.a.progression.snapshot()
        self.a.progression.set_vitals(state['hpmax'], state['mpmax'])
        self.position(self.a, scene, spot['x'], spot['y'])
        cash = self.gold(self.a)
        with patch('native946_afei_expansion.time', return_value=start+1):
            self.choose(self.a, spot['npc'], self.label(self.a, spot['npc'], '开始挑战'))
            battle = self.svc.battles[self.a.progression.cid]
            self.assertEqual(event['reference_encounter'], 100072)
            self.assertEqual(len(battle.enemies()), len(event['roster']))
            cid = self.a.progression.cid
            for _ in range(45):
                if battle.state['phase'] == 'finished':
                    break
                if battle.state['phase'] == 'input':
                    if cid not in battle.required():
                        battle.tick(battle.state['deadline'] + 1)
                    elif blocked(battle.state['fighters'][cid], battle.state['round']):
                        self.call(self.a, 2178, 1)
                    else:
                        self.call(self.a, 2177, 3, 0)
                if battle.state['phase'] == 'drawing':
                    self.call(self.a, 2184)
        self.assertEqual(self.gold(self.a)-cash, 200*event['star_slot'])

    def test_world_boss_dialog_settlement_persists_and_cannot_replay(self):
        event_id = next(i for i, e in enumerate(EVENTS) if e['reference_encounter'] == 150001)
        event = EVENTS[event_id]
        scene = event['scenes'][0]
        start = int(datetime(2026, 11, 27, 10, 15, tzinfo=HK).timestamp())
        spot = spawn(event_id, scene, start)
        self.buff(self.a)
        self.position(self.a, scene, spot['x'], spot['y'])
        self.position(self.b, scene, spot['x'], spot['y'])
        gold = self.gold(self.a)
        with patch('native946_afei_expansion.time', return_value=start+1):
            self.assertIn(1589, [mid(p) for p in AfeiWorld(self.a).scene_packets(force=True)])
            option = self.label(self.a, spot['npc'], '开始挑战')
            self.choose(self.a, spot['npc'], option)
            battle = self.svc.battles[self.a.progression.cid]
            other = self.label(self.b, spot['npc'], '开始挑战')
            self.choose(self.b, spot['npc'], other)
            self.assertNotIn(self.b.progression.cid, self.svc.battles)
            self.fight(battle)
            self.choose(self.a, spot['npc'], option)
            self.assertFalse(any(s['key'] == spot['key'] for s in AfeiWorld(self.b).spots(scene)))
        self.assertEqual(self.gold(self.a), gold+event['cash'])
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_encounter_rewards WHERE battle_id=?', (spot['key'],)).fetchone()[0], 1)

    def test_cave_claim_is_private_to_character(self):
        index = next(i for i, event in enumerate(EVENTS) if event.get('mode') == 'personal_daily')
        scene = EVENTS[index]['scenes'][0]
        left = AfeiWorld(self.a).spots(scene)[0]
        right = AfeiWorld(self.b).spots(scene)[0]
        self.assertEqual(left['npc'], right['npc'])
        self.assertNotEqual(left['key'], right['key'])
        self.buff(self.a)
        self.position(self.a, scene, left['x'], left['y'])
        self.choose(self.a, left['npc'], self.label(self.a, left['npc'], '开始挑战'))
        self.fight(self.svc.battles[self.a.progression.cid])
        self.assertEqual(AfeiWorld(self.a).spots(scene), [])
        self.assertEqual(AfeiWorld(self.b).spots(scene)[0]['key'], right['key'])

    def test_owned_advanced_map_hints_and_digs_one_native_stone(self):
        with self.a.progression.transaction() as db:
            give(db,self.a.progression,ADVANCED['item'])
        iid, amount = self.items(self.a, ADVANCED['item'])[0]
        self.assertEqual(amount,1)
        self.call(self.a, 807, self.a.progression.cid, iid)
        self.assertEqual(self.items(self.a, ADVANCED['item']), [(iid, 1)])
        self.position(self.a, *destination(iid))
        before = sum(len(self.items(self.a, kind)) for kind in ADVANCED['drops'])
        self.call(self.a, 807, self.a.progression.cid, iid)
        self.call(self.a, 807, self.a.progression.cid, iid)
        self.assertEqual(self.items(self.a, ADVANCED['item']), [])
        self.assertEqual(sum(len(self.items(self.a, kind)) for kind in ADVANCED['drops']), before+1)

    def test_auto_ghost_progresses_native_daily_counter_and_stops(self):
        scene, nid = ACTIVITIES['ghost']['giver']
        self.buff(self.a)
        self.near(self.a, scene, nid)
        with patch('native946_afei_expansion.monotonic', return_value=1000) as clock:
            choice = self.label(self.a, nid, '开启1小时自动抓鬼')
            self.choose(self.a, nid, choice)
            clock.return_value += 5
            ghost_tick(self.a)
            battle = self.svc.battles[self.a.progression.cid]
            self.assertIsInstance(battle, AutoGhostBattle)
            self.fight(battle)
            self.assertGreater(self.a._auto_ghost_until, clock.return_value)
            clock.return_value += 5
            ghost_tick(self.a)
            battle = self.svc.battles[self.a.progression.cid]
            self.assertEqual(battle.ring, 2)
            battle.finish(False)
            self.assertEqual(self.a._auto_ghost_until, 0)
        with self.a.progression.transaction(write=False) as db:
            row = db.execute("SELECT accepted,completed,next_ring FROM native_npc_activity_progress WHERE kind='ghost'").fetchone()
        self.assertEqual(tuple(row), (1, 1, 2))

    def test_shop_stock_and_proceeds_move_once(self):
        scene, nid = CHAMBER
        self.near(self.a, scene, nid)
        self.near(self.b, scene, nid)
        with self.a.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=1000')
            give(db, self.a.progression, 6106, 2)
        self.choose(self.a, nid, self.shop_label(self.a, nid, '开设物品商铺'))
        self.assertEqual(self.gold(self.a), 1000)
        self.buff(self.a)
        self.choose(self.a, nid, self.shop_label(self.a, nid, '开设物品商铺'))
        bag = self.choose(self.a, nid, self.shop_label(self.a, nid, '选择背包物品'))
        bag_option = next(i for i, action in enumerate(self.a.dialog_actions, 1)
                          if action.get('item') == self.items(self.a, 6106)[0][0])
        self.assertIn(1025, [mid(p) for p in bag])
        pricing = self.choose(self.a, nid, bag_option)
        self.choose(self.a, nid, self.label(self.a, nid, '100现金', look=False, replies=pricing))
        self.assertEqual(self.items(self.a, 6106), [])
        offers = self.choose(self.b, nid, self.shop_label(self.b, nid, '查看在售物品'))
        self.assertIn(1025, [mid(p) for p in offers])
        self.choose(self.b, nid, 1)
        self.choose(self.b, nid, 1)
        self.assertEqual(self.items(self.b, 6106)[0][1], 2)
        self.assertEqual(self.gold(self.b), 900)
        self.choose(self.a, nid, self.shop_label(self.a, nid, '提取商铺收入'))
        self.assertEqual(self.gold(self.a), 1099)

    def test_housing_deed_registration_visiting_and_private_gate(self):
        from native946_community import CITY,CLERK,DEED,GUIDE,MERCHANT,SCENE,SIGN_BASE,sign_point
        from test_native946_observed_requests import fields
        from native946_mount_spaces import space_kind
        a,b=self.a,self.b
        self.near(a,CITY,MERCHANT)
        with a.progression.transaction() as db:
            db.execute('UPDATE characters SET level=65')
            db.execute('INSERT OR REPLACE INTO native_npc_quest_wallet VALUES(?,100)',(a.progression.cid,))
        self.choose(a,MERCHANT,self.label(a,MERCHANT,'100三界令兑换人间房契'))
        self.assertEqual(len(self.items(a,DEED)),1)
        self.near(a,CITY,CLERK);self.near(b,CITY,CLERK)
        packet=self.choose(a,CLERK,self.label(a,CLERK,'选择家园住址'))[-1]
        self.assertEqual(fields(packet,1723,['number',('array','shequ'),'number','number'])[1][0]['maxnum'],60)
        self.assertEqual(mid(self.call(a,1744,1)[-1]),1725)
        self.call(a,1742,1,8)
        self.assertEqual(mid(self.call(b,1742,1,8)[-1]),98)
        self.assertEqual(mid(self.call(a,1742,1,8)[-1]),1025)
        self.choose(a,CLERK,self.label(a,CLERK,'房屋搬迁并入住'))
        self.assertEqual(self.items(a,DEED),[])
        self.assertEqual(mid(self.call(a,1759,1)[-1]),1723)
        self.near(b,CITY,GUIDE)
        self.choose(b,GUIDE,self.label(b,GUIDE,'查找社区并进入'))
        result=self.call(b,1746,a.progression.cid)[-1]
        view=['number',('array','shequ'),'number','number','number','string']
        self.assertIn('8号',fields(result,1724,view)[-1])
        self.assertEqual(fields(self.call(b,1760,1)[-1],1724,view)[4],a.progression.cid)
        self.assertEqual(fields(self.call(b,1745)[-1],1724,view)[4],0)
        self.assertIn(1719,[mid(k) for k in self.call(b,1740,1)])
        self.assertEqual(b.character['map_id'],SCENE)
        lots=fields(self.call(b,1755)[-1],1736,[('array','land'),'number','string','string'])[0]
        self.assertEqual([(r['id'],r['ownerid']) for r in lots],[(8,a.progression.cid)])
        data=self.call(b,736,a.progression.cid)[-1]
        self.assertEqual(fields(data,691,['number','string','number','string','number','number','string','string','string','number','number','string'])[2],8)
        self.call(b,1751,a.progression.cid)
        self.assertNotEqual((b.character['x'],b.character['y']),sign_point(8))
        with a.progression.transaction() as db:
            give(db,a.progression,45219);give(db,b.progression,45219)
        self.call(b,1751,a.progression.cid)
        self.assertEqual(self.items(b,45219),[])
        self.assertEqual((b.character['x'],b.character['y']),sign_point(8))
        self.call(b,1757,1,8)
        self.assertEqual(menu(self.call(b,1034,SIGN_BASE+8)[-1])[1],[])
        self.call(a,1757,1,8)
        self.assertEqual((a.character['x'],a.character['y']),sign_point(8))
        self.choose(a,SIGN_BASE+8,self.label(a,SIGN_BASE+8,'进入自己的庭院'))
        self.assertEqual(space_kind(a.character['map_id']),'home')
        with a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT owner FROM native_mount_spaces WHERE scene=?',(a.character['map_id'],)).fetchone()[0],a.progression.cid)

    def test_housing_reselection_sea_deed_and_reservation_migration(self):
        from native946_community import CITY,CLERK,DEED,DAY,schema
        a=self.a;p=a.progression;self.near(a,CITY,CLERK)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=65,gold=49999 WHERE id=?',(p.cid,))
        with patch('native946_community.time',return_value=1800000000):
            self.call(a,1742,1,8)
            def state():
                with p.transaction(write=False) as db:
                    return tuple(db.execute('SELECT land,occupied,expires FROM native_housing_lots WHERE owner=?',(p.cid,)).fetchone())
            self.assertEqual(state(),(8,0,1800000000+2*DAY))
            self.choose(a,CLERK,self.label(a,CLERK,'房屋搬迁并入住'))
            self.assertEqual(state()[1],0)
            with p.transaction() as db:give(db,p,6102)
            self.choose(a,CLERK,self.label(a,CLERK,'房屋搬迁并入住'))
            self.assertEqual((state()[1],self.items(a,6102)),(1,[]))
            self.call(a,1742,1,9);self.choose(a,CLERK,2)
            self.assertEqual((self.gold(a),state()[:2],self.items(a,DEED)),(49999,(8,1),[]))
            with p.transaction() as db:db.execute('UPDATE characters SET gold=50000 WHERE id=?',(p.cid,))
            self.call(a,1742,1,9);self.choose(a,CLERK,2);self.choose(a,CLERK,2)
            self.assertEqual((self.gold(a),state(),len(self.items(a,DEED))),(0,(9,0,1800000000+2*DAY),1))
            with p.transaction() as db:
                db.execute('DROP TABLE native_housing_history')
                db.execute('UPDATE native_housing_lots SET expires=expires-?',(DAY,))
                schema(db);schema(db)
                self.assertEqual(db.execute('SELECT count(*) FROM native_housing_history WHERE owner=?',(p.cid,)).fetchone()[0],1)
            self.assertEqual(state(),(9,0,1800000000+2*DAY))

    def test_native_garden_lifecycle_and_friend_privacy(self):
        from native946_community import CITY,SCENE,SIGN_BASE,sign_point
        from native946_garden import RULE,ENTITY_BASE,keeper_point,grid
        from native946_mount_spaces import transfer
        from native946_role_systems import state,save
        from test_native946_observed_requests import fields
        a,b=self.a,self.b;p=a.progression;other=b.progression
        with p.transaction() as db:
            db.execute('INSERT INTO native_housing_lots(land,owner,expires,occupied) VALUES(8,?,0,1)',(p.cid,))
            db.execute('UPDATE characters SET gold=100000')
            give(db,other,45219)
            give(db,p,45176,3);give(db,p,45191,2);give(db,p,45181,1);give(db,p,45179,1)
        self.near(a,CITY,4671)
        catalog=self.choose(a,4671,self.label(a,4671,'购买庭院种子'))
        self.choose(a,4671,self.label(a,4671,'甘草种子',look=False,replies=catalog))
        self.assertEqual(self.items(a,45176)[0][1],4)
        sid_before=a.character['map_id'];transfer(a,'home');sid=a.character['map_id']
        self.assertNotEqual(sid,sid_before)
        self.assertEqual(fields(self.call(a,1747)[-1],1726,[('array','number')]),[[1,2]])
        with patch('native946_garden.time',return_value=1800000000) as clock:
            iid=self.items(a,45176)[0][0]
            self.call(a,807,1,iid);self.assertEqual(self.items(a,45176)[0][1],4)
            self.position(a,sid,*keeper_point(a,915001))
            self.call(a,807,1,iid);self.call(a,807,1,iid)
            self.assertEqual(self.items(a,45176)[0][1],3)
            self.call(a,807,2,iid);self.call(a,807,3,iid)
            self.assertEqual(self.items(a,45176)[0][1],2)
            ay=ax=None
            for x in range(22,38):
                for y in range(20,34):
                    if grid(x*20+10,y*20+10) and load_map(sid).walkable(x,y):ax,ay=x,y;break
                if ax is not None:break
            self.position(a,sid,ax,ay)
            chicken=self.items(a,45181)[0][0];self.call(a,807,5,chicken)
            self.assertEqual(len(self.items(a,45181)),1)
            self.call(a,807,ax*1000+ay,chicken);self.assertFalse(self.items(a,45181))
            with p.transaction() as db:
                r=db.execute('SELECT * FROM native_garden_species WHERE owner=? AND place=1',(p.cid,)).fetchone()
                nid=ENTITY_BASE+r['id']
                db.execute('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,1),(?,?,1)',(p.cid,other.cid,other.cid,p.cid))
            self.call(b,1757,1,8)
            self.choose(b,SIGN_BASE+8,self.label(b,SIGN_BASE+8,'进好友庭院帮忙照料'))
            self.assertEqual(b.character['map_id'],sid)
            for game in (a,b):self.position(game,sid,*load_map(sid).nearest_walkable(r['x']//20,r['y']//20))
            self.assertEqual(mid(self.call(b,1743,nid)[-1]),1721)
            self.call(b,1741,nid,6);self.call(b,1741,nid,1);self.call(b,1741,nid,1)
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT cares,quality FROM native_garden_species WHERE id=?',(r['id'],)).fetchone()[:],(1,115))
                self.assertEqual(state(db,other.cid,'tianji')['vim'],100)
            fertilizer=self.items(a,45191)[0][0];self.call(a,807,nid,fertilizer);self.call(a,807,nid,fertilizer)
            self.assertEqual(self.items(a,45191)[0][1],1)
            clock.return_value+=2*RULE['stage_seconds']
            self.call(b,1741,nid,5)
            with p.transaction() as db:self.assertEqual(db.execute('SELECT count(*) FROM native_garden_store').fetchone()[0],0)
            self.call(a,1741,nid,5);self.call(a,1741,nid,5)
            with p.transaction() as db:
                stored=db.execute('SELECT * FROM native_garden_store').fetchone()
                self.assertEqual((stored['owner'],stored['quality']),(p.cid,115))
            self.position(a,sid,*keeper_point(a,915001))
            self.assertEqual(mid(self.choose(a,915001,self.label(a,915001,'查看培养产物'))[-1]),1737)
            self.call(a,1756,1,stored['id']);self.call(a,3447,1)
            self.assertEqual(len(self.items(a,45195)),1)
            self.near(a,CITY,5094)
            self.assertEqual(mid(self.choose(a,5094,self.label(a,5094,'加工庭院产物'))[-1]),1733)
            iid=self.items(a,45195)[0][0]
            preview=fields(self.call(a,1748,iid,0)[-1],1727,['number']*4)
            self.assertEqual(preview[1],5);self.call(a,1748,iid,1);self.call(a,1748,iid,1)
            self.assertEqual(self.items(a,preview[0])[0][1],5)
            self.assertEqual(self.items(a,45195),[])
            with p.transaction() as db:db.execute('UPDATE native_contacts SET group_id=2 WHERE character_id=?',(p.cid,))
            self.assertEqual(mid(self.call(b,1743,nid+1)[-1]),98)
            with p.transaction() as db:
                db.execute('UPDATE native_contacts SET group_id=1 WHERE character_id=?',(p.cid,))
                save(db,p.cid,'human_garden',dict(plant_xp=150))
            self.position(a,sid,*keeper_point(a,915001))
            for i in range(3):
                self.choose(a,915001,self.label(a,915001,'查看种植数量'))
                before=self.gold(a);self.call(a,1758);self.call(a,1758)
                self.assertEqual(self.gold(a),before-(i+2)*RULE['till_cash_per_grade'])
            self.assertEqual(fields(self.call(a,1747)[-1],1726,[('array','number')])[0],[1,3,4,5,6,7,8])
            opts=self.call(a,237,45179);self.assertEqual(mid(opts[-1]),1025)
            self.choose(a,p.cid,1);self.assertEqual(self.items(a,45179),[])
            clock.return_value+=RULE['golden_seconds']
            self.position(b,sid,*load_map(sid).nearest_walkable(57,46))
            self.call(b,1741,nid+1,5)
            self.call(a,3446,1);self.call(a,3446,1)
            with p.transaction() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM native_garden_store WHERE owner=?',(p.cid,)).fetchone()[0],0)
                self.assertEqual(state(db,other.cid,'human_garden')['kindness'],2)

    def test_all_garden_species_and_atomic_store_capacity(self):
        from native946_garden import SPECIES,keeper_point,DATA,ENTITY_BASE
        from native946_mount_spaces import transfer
        from native946_role_systems import save
        from native946_mall_bags import pages
        from test_native946_observed_requests import fields
        a=self.a;p=a.progression
        with p.transaction() as db:
            db.execute('INSERT INTO native_housing_lots(land,owner,expires,occupied) VALUES(4,?,0,1)',(p.cid,))
            save(db,p.cid,'human_garden',dict(plant_xp=350,animal_xp=350,tilled=8))
            for k in SPECIES:give(db,p,k)
        transfer(a,'home');sid=a.character['map_id']
        for k,s in SPECIES.items():
            with self.subTest(k=k):
                x,y=keeper_point(a,915000+s['category']);self.position(a,sid,x,y)
                if k in (45179,47058,47060,47061):
                    opts=self.call(a,237,k)
                    self.assertEqual(mid(opts[-1]),1025)
                    self.choose(a,p.cid,1)
                else:
                    self.call(a,807,1 if s['category']==1 else x*1000+y,self.items(a,k)[0][0])
                self.assertEqual(self.items(a,k),[])
                with p.transaction() as db:
                    row=db.execute('SELECT * FROM native_garden_species WHERE owner=?',(p.cid,)).fetchone()
                    self.assertEqual(row['seed'],k)
                    db.execute('UPDATE native_garden_species SET mature=? WHERE id=?',(int(time())-2,row['id']))
                self.position(a,sid,*load_map(sid).nearest_walkable(row['x']//20,row['y']//20))
                self.call(a,1741,ENTITY_BASE+row['id'],5)
        with p.transaction() as db:
            rows=db.execute('SELECT crop,quality FROM native_garden_store WHERE owner=?',(p.cid,)).fetchall()
            self.assertEqual({r['crop'] for r in rows},{s['crop'] for s in SPECIES.values()})
            self.assertTrue(all(r['quality']==100 for r in rows))
            bagpages=sorted(pages(db,p.cid));used={tuple(r) for r in db.execute('SELECT page,slot FROM inventory WHERE character_id=?',(p.cid,))}
            free=[(q,j) for q in bagpages for j in range(1,25) if (q,j) not in used]
            fill=[db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,45170,?,?,1)',(p.cid,q,j)).lastrowid for q,j in free[1:]]
        self.position(a,sid,*keeper_point(a,915001));self.call(a,3447,1)
        with p.transaction() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_garden_store WHERE owner=?',(p.cid,)).fetchone()[0],14)
            self.assertEqual(db.execute('SELECT count(*) FROM native_garden_quality').fetchone()[0],0)
            db.executemany('DELETE FROM inventory WHERE id=?',[(i,) for i in fill])
        self.assertEqual(fields(self.call(a,3447,1)[-1],1737,[('array','shequ_store_item'),'number']),[[],1])
        self.position(a,sid,*keeper_point(a,915002));self.call(a,3446,2)
        with p.transaction() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_garden_store WHERE owner=?',(p.cid,)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM native_garden_quality').fetchone()[0],7)

    def test_public_yard_events_kindness_and_house_notes(self):
        from native946_garden import ENTITY_BASE,keeper_point
        from native946_community import CITY,CLERK,SCENE,SIGN_BASE,sign_point
        from native946_mount_spaces import transfer
        from native946_codec import packet
        from native946_role_systems import state,save
        from test_native946_observed_requests import fields
        a,b=self.a,self.b;p=a.progression;visitor=b.progression
        with p.transaction() as db:
            db.execute('INSERT INTO native_housing_lots(land,owner,expires,occupied) VALUES(8,?,0,1)',(p.cid,))
            give(db,p,45176);give(db,visitor,45219)
            save(db,visitor.cid,'human_garden',dict(kindness=99))
        transfer(a,'home');sid=a.character['map_id']
        self.position(a,sid,*keeper_point(a,915001));self.call(a,807,1,self.items(a,45176)[0][0])
        panel=['number']*5+[('array','shequ_event_item')]+['number']*3
        fresh=fields(self.call(b,1754,1,1)[-1],1732,panel)
        self.assertEqual((fresh[3],fresh[4],fresh[5][0]['userid'],fresh[5][0]['eventid']),(99,100,p.cid,1))
        self.assertEqual(fields(self.call(b,1754,2,1)[-1],1732,panel)[5],[])
        self.assertEqual(fields(self.call(b,1750)[-1],1728,[('array','shequ_friend_event')]),[[]])
        self.call(b,1757,1,8);self.assertFalse(self.items(b,45219))
        self.choose(b,SIGN_BASE+8,self.label(b,SIGN_BASE+8,'进庭院帮忙处理社区事件'))
        self.assertEqual(b.character['map_id'],sid)
        self.position(b,sid,*keeper_point(b,915001))
        with p.transaction(write=False) as db:nid=ENTITY_BASE+db.execute('SELECT id FROM native_garden_species').fetchone()[0]
        self.call(b,1741,nid,1)
        self.assertEqual(fields(self.call(b,1754,1,1)[-1],1732,panel)[3],100)
        self.call(b,1752);self.call(b,1752)
        self.assertEqual(len(self.items(b,45191))+len(self.items(b,45192)),1)
        with p.transaction() as db:
            self.assertEqual(state(db,visitor.cid,'human_garden')['kindness'],0)
            db.execute('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,1),(?,?,1)',(p.cid,visitor.cid,visitor.cid,p.cid))
            db.execute('UPDATE native_garden_species SET care_at=0')
        friends=fields(self.call(b,1750)[-1],1728,[('array','shequ_friend_event')])[0]
        self.assertEqual(friends,[dict(friendid=p.cid,creaturetype=1,event=2)])
        self.assertEqual(fields(self.call(b,1754,2,1)[-1],1732,panel)[5][0]['userid'],p.cid)
        for g in (b,a):self.position(g,SCENE,*sign_point(8))
        def body(g,mid_,kinds,args):
            data=packet(mid_,kinds,args)
            return g.receive(mid_,MessageReader(data[3:]))
        menu=self.choose(b,SIGN_BASE+8,self.label(b,SIGN_BASE+8,'写门牌留言'))[-1]
        formats=[('array','npc_chat'),('array','string'),('array','number'),'number','number']
        token=fields(menu,1023,formats)[3]
        body(b,1033,[('array','string'),'number'],[['已帮忙浇水。'],token])
        notes=[('array','shequ_message'),'number','number','number']
        view=fields(self.choose(a,SIGN_BASE+8,self.label(a,SIGN_BASE+8,'查看门牌留言簿'))[-1],1729,notes)
        self.assertEqual((view[0][0]['content'],view[3]),('已帮忙浇水。',1))
        delete=['number','number',('array','number')];args=[1,8,[view[0][0]['time']]]
        body(b,1753,delete,args);body(a,1753,delete,args);body(a,1753,delete,args)
        with p.transaction(write=False) as db:self.assertEqual(db.execute('SELECT count(*) FROM native_housing_notes').fetchone()[0],0)
        self.near(a,CITY,CLERK);self.call(a,1742,1,8);self.choose(a,CLERK,2)
        with p.transaction(write=False) as db:
            until=db.execute('SELECT reopen FROM native_housing_cooldowns WHERE land=8').fetchone()[0]
            self.assertTrue(6*3600-2<=until-int(time())<=24*3600)
        self.near(b,CITY,CLERK)
        self.call(b,1742,1,8)
        with p.transaction(write=False) as db:self.assertEqual(db.execute('SELECT count(*) FROM native_housing_lots').fetchone()[0],0)
        with patch('native946_community.time',return_value=until):self.call(b,1742,1,8)
        with p.transaction(write=False) as db:self.assertEqual(db.execute('SELECT owner FROM native_housing_lots WHERE land=8').fetchone()[0],visitor.cid)

    def test_housing_auction_refunds_outbid_then_settles_once(self):
        from native946_community import CITY,CLERK,DEED,FENG,DAY,expire
        a,b=self.a,self.b
        for g in (a,b):
            self.near(g,CITY,CLERK)
            with g.progression.transaction() as db:
                db.execute('UPDATE characters SET level=80,gold=50000 WHERE id=?',(g.progression.cid,))
                give(db,g.progression,DEED)
        with patch('native946_community.time',return_value=1800000000) as clock:
            self.assertEqual(mid(self.choose(a,CLERK,self.label(a,CLERK,'竞拍四十一号风水宝地'))[-1]),1722)
            self.call(a,1761,1,FENG,10000)
            self.assertEqual(self.gold(a),40000)
            self.call(b,1761,1,FENG,12000)
            self.assertEqual((self.gold(a),self.gold(b)),(50000,38000))
            self.call(b,1761,1,FENG,12000)
            self.assertEqual(self.gold(b),38000)
            self.call(b,1761,1,FENG,13000)
            self.assertEqual(self.gold(b),37000)
            self.call(b,1742,1,1)
            clock.return_value+=DAY
            with b.progression.transaction() as db:
                expire(db,int(clock.return_value));expire(db,int(clock.return_value))
                row=db.execute('SELECT owner,land,deposit FROM native_housing_lots').fetchone()
                self.assertEqual(tuple(row),(b.progression.cid,FENG,13000))
            clock.return_value+=2*DAY
            with b.progression.transaction() as db:
                expire(db,int(clock.return_value));expire(db,int(clock.return_value))
            self.assertEqual(self.gold(b),50000)

    def test_marriage_both_confirm_and_offline_divorce_clears_both(self):
        scene, nid = 2081, 6753
        self.near(self.a, scene, nid)
        self.near(self.b, scene, nid)
        with self.a.progression.transaction() as db:
            self.b.character['sex'] = 3-self.a.character['sex']
            db.execute('UPDATE characters SET sex=? WHERE id=?', (self.b.character['sex'], self.b.progression.cid))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (3_000_000,self.a.progression.cid))
            db.execute('INSERT INTO native_dating_flowers VALUES(?,?,?,?,?,0)',('2026-12-01',self.a.progression.cid,self.b.progression.cid,5,3))
        self.team()
        self.choose(self.a, nid, self.label(self.a, nid, '发出结婚请求'))
        self.assertEqual(self.gold(self.a), 3_000_000)
        self.choose(self.b, nid, self.label(self.b, nid, '确认对方请求'))
        self.assertEqual(self.gold(self.a), 3_000_000-MARRY_CASH)
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_afei_marriage').fetchone()[0], 2)
            before=db.execute('SELECT experience FROM characters WHERE id=?',(self.a.progression.cid,)).fetchone()[0]
        self.near(self.a,scene,1043)
        self.choose(self.a,1043,self.label(self.a,1043,'领取送花喜庆经验'))
        self.choose(self.a,1043,self.label(self.a,1043,'领取送花喜庆经验'))
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT experience FROM characters WHERE id=?',(self.a.progression.cid,)).fetchone()[0],before+500)
        self.svc.detach(self.b.progression.cid)
        nid = 6755
        self.near(self.a, scene, nid)
        confirmation = self.choose(self.a, nid, self.label(self.a, nid, '申请强制离婚'))
        option = self.label(self.a, nid, '确认强制离婚', look=False, replies=confirmation)
        self.choose(self.a, nid, option)
        self.choose(self.a, nid, option)
        self.assertEqual(self.gold(self.a), 3_000_000-MARRY_CASH-DIVORCE_CASH)
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_afei_marriage').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM native_hero_titles WHERE name LIKE '%的夫君' OR name LIKE '%的娘子'").fetchone()[0], 0)
