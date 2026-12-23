import unittest
from unittest.mock import patch

from native946_guardian_jade import equipped_jades, stones
from native946_neidan import installed
from native946_role_systems import save
from test_native946_skillbooks import BasicBookTests


def message_ids(result):
    packets=(result,) if isinstance(result,bytes) else result
    return [int.from_bytes(packet[1:3],'little') for packet in packets]


class GuardianCultivationTests(unittest.TestCase):
    setUp=BasicBookTests.setUp
    item=BasicBookTests.item
    send=BasicBookTests.send

    def test_new_neidan_install_advance_refresh_settle_and_return(self):
        before=self.s.get(self.sid)
        item=self.item(91001,2)
        self.assertIn(716,message_ids(self.send(807,self.sid,item)))
        self.assertGreater(self.s.get(self.sid)['mpmax'],before['mpmax'])
        self.assertIn(5224,message_ids(self.send(5228,self.sid,236)))
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET experience=? WHERE id=?',(800000000,self.sid))
        self.assertIn(5224,message_ids(self.send(5227,self.sid,236)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(installed(db,self.sid)[0]['advance'],2)
        self.assertEqual(self.s.get(self.sid)['experience'],0)
        self.s.settle(self.sid,'new-pill-test',100,30,True)
        self.s.settle(self.sid,'new-pill-test',100,30,True)
        with self.p.transaction(write=False) as db:
            self.assertEqual(installed(db,self.sid)[0]['energy'],5995)
        energy=self.item(6128,1)
        self.assertIn(716,message_ids(self.send(807,self.sid,energy)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(installed(db,self.sid)[0]['energy'],6000)
        self.assertIn(716,message_ids(self.send(755,self.sid,236)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(installed(db,self.sid),[])
            self.assertEqual(db.execute('SELECT sum(amount) FROM inventory WHERE character_id=? AND type=91001',(self.p.cid,)).fetchone()[0],1)

    def test_pill_bag_and_installed_skill_names_follow_separate_946_tables(self):
        from native946_login import MessageReader
        from test_native946_skillbooks import decode_record

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET ascension=1 WHERE id=?',(self.sid,))
        for item,kind,bag_name,skill_name in ((91009,244,'低级内丹·定神思','守灵台'),
                                             (91010,245,'低级内丹·守灵台','定神思'),
                                             (91508,283,'高级内丹·潜形匿迹','潜龙在渊')):
            with self.subTest(item=item):
                iid=self.item(item,1)
                self.assertTrue(any(bag_name.encode('gb18030') in msg for msg in self.p.item_packets(item_ids={iid})))
                replies=self.send(807,self.sid,iid)
                reader=MessageReader(next(msg[3:] for msg in replies if msg[1:3]==(716).to_bytes(2,'little')))
                self.assertEqual(reader.integer(),self.sid)
                self.assertEqual(reader.take(1),b'\x01')
                record=decode_record(reader,'neidan_info')
                reader.finish()
                self.assertEqual((record['neidan_id'],record['name']),(kind,skill_name))
                self.assertIn(716,message_ids(self.send(755,self.sid,kind)))

    def test_guardian_panel_reports_local_reactions_and_labels_full_level_references(self):
        from native946_gameplay import ENEMY_ID
        from native946_login import MessageReader
        from native946_role_battle import nums
        from test_native946_skillbooks import decode_record

        sid = self.s.acquire(3362, 'cultivation:bangbo-tooltips')
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET level=180,rebirth=2,ascension=1 WHERE id=?', (sid,))
        for skill in (4807, 4808):
            self.assertIn(722, message_ids(self.send(763, sid, skill)))

        def descriptions():
            reply = self.send(761, sid)
            self.assertEqual(message_ids(reply), [722])
            reader = MessageReader(reply[3:])
            self.assertEqual(reader.integer(), sid)
            rows = [decode_record(reader, 'stunt_info') for _ in range(reader.take(1)[0])]
            return {row['stunt_id']: row['desc'] for row in rows}

        initial = descriptions()
        for skill, current, reference in (
            (4141, '立即隐身#G4#n回合', '飞升180级截图显示入场隐身概率#G102.32％#n'),
            (4807, '入场攻击力的#G100％#n', '满级参考为当前气血7.00％'),
            (4808, '连击率提高#G25.00％#n', '满级参考为敌方守护基础气血20.00％'),
        ):
            with self.subTest(skill=skill):
                self.assertIn(current, initial[skill])
                self.assertIn(reference, initial[skill])

        with self.p.transaction() as db:
            db.execute('UPDATE native_innate_training SET level=180,rebirth=2,ascension=1 '
                       'WHERE summon_id=? AND skill IN (4807,4808)', (sid,))
            db.execute('UPDATE summons SET fight=0 WHERE character_id=?', (self.p.cid,))
            db.execute('UPDATE summons SET fight=1 WHERE id=?', (sid,))
        full = descriptions()
        self.assertEqual(full[4807], '{7,300}')
        self.assertEqual(full[4808], '{20,3,40.0,300}')

        from test_native946_innate_effects import AlwaysProc

        class NoCombo(AlwaysProc):
            def randrange(self, *args):
                return 400 if args == (1000,) else super().randrange(*args)

        self.g.begin_battle()
        before = self.g.battle['enemy_hp']
        self.send(2178, 1)
        with patch('native946_book_combat.local_rng', return_value=NoCombo()):
            replies = self.send(2181, 3, ENEMY_ID)
        pet = self.g.battle['pet']
        damage = []
        for reply in replies:
            if int.from_bytes(reply[1:3], 'little') == 2164:
                reader = MessageReader(reply[3:])
                if reader.integer() == ENEMY_ID:
                    damage.append(-reader.integer())
        normal, extra = damage
        self.assertGreater(extra, 0)
        self.assertEqual(extra, min((before - normal) * 7 // 100, 3 * pet['unmodified_attack']))
        self.assertIn(nums(2158, ENEMY_ID, 2, before - extra // 4), replies)
        self.assertEqual(pet['role_combo_chance'], 400)

    def test_guardian_panel_reports_pill_values_at_battle_precision(self):
        from native946_login import MessageReader
        from native946_neidan_legacy import effect, raw_list
        from test_native946_skillbooks import decode_record

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET level=180,rebirth=2,ascension=1 WHERE id=?', (self.sid,))
            db.executemany('INSERT INTO legacy_neidan (summon_id,kind,level,rebirth,energy) VALUES (?,?,100,2,?)',
                           [(self.sid, 231, 10), (self.sid, 232, 0), (self.sid, 235, 10)])
            db.execute('INSERT INTO native_new_neidan (summon_id,kind,level,stage) VALUES (?,283,179,3)',
                       (self.sid,))
        pet = self.s.get(self.sid)
        with self.p.transaction(write=False) as db:
            effects = {row['kind']: effect(row, pet) for row in raw_list(db, self.sid)}

        reply = self.send(760, self.sid)
        self.assertEqual(message_ids(reply), [716])
        reader = MessageReader(reply[3:])
        self.assertEqual(reader.integer(), self.sid)
        rows = [decode_record(reader, 'neidan_info') for _ in range(reader.take(1)[0])]
        reader.finish()
        descriptions = {row['neidan_id']: row['desc'] for row in rows}
        self.assertIn(f'目标法力上限的#G{effects[231]["ratio"]:.2f}％#n', descriptions[231])
        self.assertIn(f'反击率降低#G{effects[232]["ignore"]:.2f}#n个百分点', descriptions[232])
        self.assertIn('元气已耗尽', descriptions[232])
        self.assertIn(f'自身攻击力的#G{effects[235]["ratio"]:.2f}％#n', descriptions[235])
        self.assertEqual(pet['new_neidan_power'][283], 995)
        self.assertEqual(descriptions[283], '{9.90}')

    def test_new_neidan_stops_at_corrected_caps_and_uses_them_for_stage_changes(self):
        from native946_neidan import grow, threshold

        self.send(807, self.sid, self.item(91001, 1))
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET rebirth=2,ascension=1 WHERE id=?', (self.sid,))
        for stage, cap in enumerate((100, 120, 140, 180)):
            with self.subTest(stage=stage):
                self.assertEqual(grow(dict(stage=stage, level=cap-1, experience=0),
                                      threshold(cap-1, stage)+1)['level'], cap)
                with self.p.transaction() as db:
                    db.execute('UPDATE native_new_neidan SET stage=?,level=? WHERE summon_id=?',
                               (stage, cap-1, self.sid))
                request = 767 if stage < 2 else 766
                if stage < 3:
                    self.send(request, self.sid, 236)
                    self.assertIn('阶段', self.g.last_event['reason'])
                with self.p.transaction() as db:
                    db.execute('UPDATE native_new_neidan SET level=? WHERE summon_id=?', (cap, self.sid))
                self.send(753, self.sid, 236)
                self.assertIn('上限', self.g.last_event['reason'])
                if stage < 3:
                    self.assertIn(716, message_ids(self.send(request, self.sid, 236)))
                    with self.p.transaction(write=False) as db:
                        row = installed(db, self.sid)[0]
                    self.assertEqual((row['stage'], row['level'], row['experience']), (stage+1, 1, 0))

    def test_resonance_preview_and_confirmation_charge_once(self):
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET ascension=1,experience=800000000 WHERE id=?',(self.sid,))
        material=self.item(91506,2)
        self.send(807,self.sid,material)
        self.send(807,self.sid,self.item(91001,1))
        with self.p.transaction() as db:
            db.execute('UPDATE native_new_neidan SET advance=3 WHERE summon_id=? AND kind=281',(self.sid,))
        with patch('native946_neidan.choice',return_value=236):
            self.assertIn(5225,message_ids(self.send(5226,self.sid,281,1,0)))
        self.send(5226,self.sid,281,1,0)
        self.assertIn('确认或放弃',self.g.last_event['reason'])
        self.assertEqual(self.s.get(self.sid)['experience'],0)
        self.assertIn(5225,message_ids(self.send(5226,self.sid,281,1,1)))
        from native946_login import MessageReader
        preview=MessageReader(self.send(5228,self.sid,236)[3:])
        for _ in range(6):preview.integer()
        self.assertEqual(preview.string(),b'{18,18,1,1}')
        self.assertEqual(preview.string(),b'{27,18,2,1}')
        preview.finish()
        with self.p.transaction(write=False) as db:
            high=next(row for row in installed(db,self.sid) if row['kind']==281)
            self.assertNotIn('pending',high['resonance'])

    def test_jade_forge_inlay_upgrade_and_remove(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=120,gold=1000000 WHERE id=?',(self.p.cid,))
            db.execute('UPDATE cultivation_state SET sanctification=1 WHERE character_id=?',(self.p.cid,))
        self.item(47655,1)
        self.item(47664,1)
        self.item(47663,2)
        self.assertIn(3981,message_ids(self.send(3946,1)))
        iid=next(item['id'] for item in self.p.snapshot()['items'] if item['type']==47659)
        before=self.s.get(self.sid)['score']
        self.assertIn(3944,message_ids(self.send(3947,self.sid,1,iid)))
        from native946_login import MessageReader
        reader=MessageReader(self.send(3978,self.sid)[3:])
        self.assertEqual(reader.integer(),self.sid)
        self.assertEqual(reader.take(1),b'\1')
        self.assertEqual(reader.integer(),1)
        reader.finish()
        self.assertGreater(self.s.get(self.sid)['score'],before)
        for _ in range(2):self.assertIn(3944,message_ids(self.send(3958,self.sid,1,1)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(equipped_jades(db,self.sid)[0]['level'],2)
        self.assertIn(3944,message_ids(self.send(3951,self.sid,1)))
        self.assertEqual(self.s.get(self.sid)['score'],before)

    def test_old_stones_unlock_nine_stars_and_apply_bonuses(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=1000000 WHERE id=?',(self.p.cid,))
            save(db,self.p.cid,'tianji',{'active':[103]})
        ordinary=self.item(1058,10)
        star=self.item(42354,1)
        self.send(950,self.sid,star,1)
        self.assertIn('开孔条件',self.g.last_event['reason'])
        for slot in range(1,11):
            self.assertIn(3040,message_ids(self.send(3042,self.sid,ordinary,slot)))
        defense=self.s.get(self.sid)['defense']
        self.assertIn(948,message_ids(self.send(950,self.sid,star,1)))
        self.assertEqual(self.s.get(self.sid)['defense'],defense+120)
        with self.p.transaction(write=False) as db:
            self.assertEqual(len(stones(db,self.sid,0)),10)
            self.assertEqual(stones(db,self.sid,1),{1:42354})

    def test_local_combat_jade_debuff_and_elemental_penetration(self):
        from native946_role_battle import Runtime
        from test_native946_innate_effects import AlwaysProc, fighter

        pet=fighter(1,4,(4628,))
        pet.update(mag=694,jade_skills={13:600,15:200})
        pet['innate_skills'][0].update(grade=180,fly=1)
        target=fighter(2,3)
        target['ImmAbsorbDegree']=300
        hero=fighter(3,4)
        hero['kind']='hero'
        runtime=Runtime({actor['id']:actor for actor in (pet,target,hero)}, {}, 1, AlwaysProc(), {})
        self.assertEqual(runtime.owner_jade_bonus(hero,13),416)
        self.assertEqual(runtime.damage(pet,target,1000,'fire'),721)
        for _ in range(4):
            runtime.apply_jade_spell_debuff(pet,[target])
        self.assertEqual(target['role_heal_reduce'],300)
        self.assertEqual(runtime.heal(target,target,1000),700)
        pet['hp']=0
        self.assertEqual(runtime.owner_jade_bonus(hero,13),0)

    def test_zhongling_stays_within_water_fire_panel_cap(self):
        from native946_innate_effects import ACTIVE, target_count
        from test_native946_innate_effects import fighter

        pet=fighter(1,4,(4539,4762))
        pet['mpmax']=55785
        self.assertEqual(target_count(pet,4539,ACTIVE[4539]),5)
        pet['mpmax']=30000
        self.assertEqual(target_count(pet,4539,ACTIVE[4539]),5)
        pet['innate_skills'].pop()
        self.assertEqual(target_count(pet,4539,ACTIVE[4539]),4)

    def test_selected_tai_sui_uses_native_description_arguments(self):
        from native946_innate_training import schema
        from native946_login import MessageReader
        from test_native946_skillbooks import decode_record

        sid=self.s.acquire(3374,'cultivation:description')
        with self.p.transaction() as db:
            schema(db)
            db.execute('UPDATE summons SET strength=1429,level=180,cor=1,rebirth=2,ascension=1 WHERE id=?',(sid,))
            db.execute('INSERT INTO native_innate_training '
                       '(summon_id,skill,level,rebirth,ascension,sanctification,experience) VALUES(?,?,?,?,?,?,?)',
                       (sid,4906,180,2,1,0,0))
        reply=self.send(761,sid)
        reader=MessageReader(reply[3:])
        self.assertEqual(reader.integer(),sid)
        self.assertEqual(reader.take(1),b'\1')
        skill=decode_record(reader,'stunt_info')
        self.assertEqual(skill['stunt_id'],4906)
        self.assertEqual(skill['desc'],'{152.88,7281,7281,7281}')
        self.assertEqual(skill['cost'],'{100}')

    def test_equipped_jade_blocks_guardian_sale_until_removed(self):
        from native946_guardian_chamber import validate_stock

        sid=self.s.acquire(3268,'cultivation:jade-sale')
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=120,gold=1000000 WHERE id=?',(self.p.cid,))
            db.execute('UPDATE cultivation_state SET sanctification=1 WHERE character_id=?',(self.p.cid,))
        self.item(47655,1)
        self.item(47664,1)
        self.send(3946,1)
        iid=next(item['id'] for item in self.p.snapshot()['items'] if item['type']==47659)
        self.send(3947,sid,1,iid)
        with self.p.transaction(write=False) as db:
            with self.assertRaisesRegex(ValueError,'卸下.*宝玉'):
                validate_stock(db,self.p.cid,self.s._owned(db,sid))
        self.send(3951,sid,1)
        with self.p.transaction(write=False) as db:
            validate_stock(db,self.p.cid,self.s._owned(db,sid))
        self.assertIn(iid,[item['id'] for item in self.p.snapshot()['items']])

    def test_spell_piercing_book_syncs_and_teaches_with_native_item(self):
        sid=self.s.acquire(3268,'cultivation:pierce-book')
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET level=102,ascension=1 WHERE id=?',(sid,))
        iid=self.item(47591,2)
        self.assertTrue(self.p.item_packets())
        self.assertIn(722,message_ids(self.send(807,sid,iid)))
        self.assertIn(4628,[entry['stunt_id'] for entry in self.s.get(sid)['innate_skills']])
        self.send(807,sid,iid)
        self.assertIn('已拥有',self.g.last_event['reason'])
        self.assertEqual(next(item['amount'] for item in self.p.snapshot()['items'] if item['id']==iid),1)

    def test_guangze_can_learn_echo_and_dragon_war(self):
        sid=self.s.acquire(3352,'cultivation:guangze')
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET level=120,rebirth=2,ascension=1 WHERE id=?',(sid,))
        for skill in (4618,4619):
            self.assertIn(722,message_ids(self.send(763,sid,skill)))
        entries={row['stunt_id']:row for row in self.s.get(sid)['innate_skills']}
        self.assertTrue({4618,4619}<=entries.keys())

    def test_echo_charges_once_and_dragon_can_revive_once(self):
        from native946_innate_effects import cast
        from native946_role_battle import Runtime
        from test_native946_innate_effects import AlwaysProc, fighter

        pet=fighter(1,4,(346,4618,4619))
        for entry in pet['innate_skills']:
            entry.update(grade=180,fly=1)
        target=fighter(2,3)
        runtime=Runtime({1:pet,2:target},{},1,AlwaysProc(),{})
        mana=pet['mp']
        with patch.object(runtime,'damage',wraps=runtime.damage) as damage:
            self.assertTrue(cast(runtime,self.g,pet,2,346))
        # 水火无情固定三段：火（狂暴时首段 1200→1800）、水、火（首段的 2 倍）。
        # 之后 4618 回响按 600‰ 复制同样三段。
        self.assertEqual([call.args[2] for call in damage.call_args_list],[1800,1200,2400,1080,720,1440])
        self.assertEqual(pet['mp'],mana-120)
        for number in range(1,6):
            runtime.round=number
            runtime.begin_round()
        self.assertEqual(pet['role_dragon_rounds'],4)
        # 三段打完目标已掉到四成血以下，会吃到低血减伤规则；这里回满血只核对龙威加成。
        target['hp']=target['hpmax']
        self.assertEqual(runtime.damage(pet,target,1000,'fire'),1600)
        runtime.damage(target,pet,100000,'physical')
        self.assertEqual(pet['hp'],pet['hpmax'])
        self.assertEqual(pet['role_dragon_rounds'],4)
        runtime.damage(target,pet,100000,'physical')
        self.assertEqual(pet['hp'],0)

    def test_bell_followup_requires_an_active_kill(self):
        from native946_role_battle import Runtime
        from test_native946_innate_effects import AlwaysProc, fighter

        pet=fighter(1,4,(4908,))
        dying=fighter(2,3)
        dying.update(hp=10,role_dots=[dict(kind='poison',source=1,skill=4615,damage=100,until=3)])
        target=fighter(3,3)
        other=fighter(4,3)
        runtime=Runtime({1:pet,2:dying,3:target,4:other},{},2,AlwaysProc(),{})
        with patch.object(runtime,'attack',wraps=runtime.attack) as attacks:
            runtime.begin_round()
            self.assertEqual(dying['hp'],0)
            attacks.assert_not_called()
            runtime.damage(pet,target,100000,'physical')
            self.assertEqual(attacks.call_count,1)
            self.assertIs(attacks.call_args.args[1],other)

    def test_jing_book_and_special_artifact_use_real_item_requests(self):
        from native946_innate_training import schema

        sid=self.s.acquire(3268,'cultivation:jing')
        with self.p.transaction() as db:
            schema(db)
            db.execute('UPDATE summons SET rebirth=2,ascension=1,level=150 WHERE id=?',(sid,))
            db.execute('INSERT INTO native_innate_training(summon_id,skill,level,experience,rebirth,ascension,sanctification) '
                       'VALUES(?,302,183,15,2,1,1)',(sid,))
        self.assertIn(722,message_ids(self.send(807,sid,self.item(46585,1))))
        row, = self.s.get(sid)['innate_skills']
        self.assertEqual((row['stunt_id'],row['fly'],row['feng'],row['grade']),(4147,1,0,150))
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1,level=185 WHERE id=?',(sid,))
        row, = self.s.get(sid)['innate_skills']
        self.assertEqual((row['stunt_id'],row['fly'],row['feng'],row['grade'],row['stuntexp']),(4147,1,1,183,15))
        self.send(756,sid,4147)
        self.assertIn(302,[row['stunt_id'] for row in self.s.get(sid)['innate_skills']])
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET level=140,sanctification=1 WHERE id=?',(self.sid,))
        ordinary=[self.item(kind,1) for kind in (42030,42031,42032,42036)]
        special=self.item(42041,1)
        self.send(807,self.sid,special)
        self.assertIn('万象浊灵',self.g.last_event['reason'])
        self.assertIn(706,message_ids(self.send(807,self.sid,self.item(46518,1))))
        for iid in [*ordinary,special]:self.assertIn(706,message_ids(self.send(807,self.sid,iid)))
        pet=self.s.get(self.sid)
        self.assertEqual(pet['guardian_4046_bonus'],110)
        self.assertEqual(pet['guardian_4539_bonus'],770)
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_guardian_equipment WHERE summon_id=?',(self.sid,)).fetchone()[0],5)

    def test_jing_panel_opens_and_bonus_reaches_stats(self):
        from native946_guardian_jing import write as jing_write

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, level=185 WHERE id=?', (self.sid,))
        base = self.s.get(self.sid)
        with self.p.transaction(write=False) as db:
            plain = dict(db.execute('SELECT cor,mag,strength,speed FROM summons WHERE id=?',
                                    (self.sid,)).fetchone())
        with self.p.transaction() as db:
            jing_write(db, self.sid, 10, 0)
            # 这里的断言只看「每天 +0.5%」那部分：把化境自动加的四维点数还原、
            # 记成已发放，避免加点本身改变气血/法力，混进这组比例。
            db.execute('UPDATE summons SET cor=?,mag=?,strength=?,speed=? WHERE id=?',
                       (plain['cor'], plain['mag'], plain['strength'], plain['speed'], self.sid))
            db.execute('UPDATE native_guardian_jing SET awarded=100 WHERE summon_id=?', (self.sid,))
        boosted = self.s.get(self.sid)
        # 10 境 0 天 = 100 天，每 1 天 +0.5%，四项基础属性 +50%。
        self.assertEqual(boosted['hpmax'], base['hpmax'] * 1500 // 1000)
        self.assertEqual(boosted['mpmax'], base['mpmax'] * 1500 // 1000)
        self.assertIn(2808, message_ids(self.send(2811, self.sid)))

    def test_jing_awards_attribute_and_resist_points(self):
        # 每级按面板底部提示发 4~8 点守护属性、1~2 点抗性，并直接落到四项/十项上。
        from native946_guardian_jing import advance, record, write as jing_write
        from native946_level_exp import jing_step_cost

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=?, points=0 WHERE id=?',
                       (jing_step_cost(0), self.sid))
            jing_write(db, self.sid, 0, 0)
        before = self.s.get(self.sid)
        with self.p.transaction() as db:
            advance(db, self.sid, self.s.get(self.sid))
            row = record(db, self.sid)
            points = db.execute('SELECT points FROM summons WHERE id=?',
                                (self.sid,)).fetchone()[0]
        after = self.s.get(self.sid)
        gained = sum(int(after[key]) - int(before[key])
                     for key in ('cor', 'mag', 'strength', 'speed'))
        self.assertGreaterEqual(gained, 4)
        self.assertLessEqual(gained, 8)
        self.assertEqual(points, 0, '化境点数应落到属性上，不再留在可分配池')
        resists = sum(row['resist'].values())
        self.assertGreaterEqual(resists, 1)
        self.assertLessEqual(resists, 2)
        # 抗性点折算到 Re* 上，守护实际抗性随之提高（随机落位，看十项合计）。
        keys = ('ReFire', 'ReWater', 'ReWind', 'ReThunder', 'RePoison',
                'ReSeal', 'ReDisorder', 'ReFaint', 'ReGushu', 'ReMpAbsorb')
        self.assertGreater(sum(int(after.get(key, 0)) for key in keys),
                           sum(int(before.get(key, 0)) for key in keys))
        self.assertIn(2808, message_ids(self.send(2811, self.sid)))

    def test_legacy_jing_pool_migrates_into_attributes(self):
        """旧存档的分只在 summons.points 池里：迁移后要落到四行上，池里剩下的留给加点。"""
        from native946_guardian_jing import panel_data, record, schema

        with self.p.transaction() as db:
            schema(db)
            db.execute('UPDATE summons SET sanctification=1, level=185, cor=185, mag=185, '
                       'strength=185, speed=185, points=1480 WHERE id=?', (self.sid,))
            db.execute('INSERT INTO native_guardian_jing(summon_id,level,day,credited,resist,'
                       'awarded,migrated) VALUES(?,7,6,66,?,0,0)',
                       (self.sid, '{"Fire":115,"Water":83}'))
            schema(db)
            data = panel_data(db, self.sid)
            points = db.execute('SELECT points FROM summons WHERE id=?',
                                (self.sid,)).fetchone()[0]
            row = record(db, self.sid)
        self.assertEqual(data['attr_total'], 660)
        self.assertEqual(sum(data['attrs']), 660)
        self.assertEqual(points, 820, '迁移只挪旧口径的化境部分（66*10），不抢升级加点')
        self.assertEqual(data['resist_total'], 198)
        self.assertEqual(row['awarded'], 66)

    def test_jing_panel_uses_client_row_keys_and_sums(self):
        """2808 的行键名必须是客户端 init 里认的 Cor/FirePoint…，且总点数=各行之和。"""
        from native946_guardian_jing import write as jing_write
        from native946_login import MessageReader

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=100000, points=0 WHERE id=?',
                       (self.sid,))
            jing_write(db, self.sid, 5, 0)
        reply = self.send(2811, self.sid)
        packets = reply if isinstance(reply, (list, tuple)) else (reply,)
        panel = next(p for p in packets if int.from_bytes(p[1:3], 'little') == 2808)
        self.assertNotIn('根骨'.encode('gb18030'), panel, '中文行键客户端取不到值')
        reader = MessageReader(panel[3:])
        for _ in range(5):
            reader.integer()
        attr_total = reader.string().decode('ascii')
        attrs = [(reader.string().decode('ascii'), reader.integer()) for _ in range(4)]
        resist_total = reader.string().decode('ascii')
        resists = [(reader.string().decode('ascii'), reader.integer()) for _ in range(10)]
        reader.finish()
        self.assertEqual({key for key, _ in attrs}, {'Cor', 'Mag', 'Str', 'Spe'})
        self.assertEqual({key for key, _ in resists},
                         {'FirePoint', 'WaterPoint', 'WindPoint', 'ThunderPoint',
                          'PoisonAttPoint', 'SealPoint', 'DisorderPoint', 'FaintPoint',
                          'GushuPoint', 'AbsorbPoint'})
        # 总点数按实机面板写成「已获得/上限」，前半必须等于各行之和。
        self.assertEqual(attr_total.split('/')[0], str(sum(value for _, value in attrs)))
        self.assertEqual(resist_total.split('/')[0], str(sum(value for _, value in resists)))
        self.assertGreater(sum(value for _, value in attrs), 0)
        self.assertGreater(sum(value for _, value in resists), 0)

    def test_jing_panel_opens_inside_dispatch_read_transaction(self):
        """收包路径被包在只读事务里：面板只读，不能再开写事务，否则客户端报「操作未能执行」。"""
        from native946_codec import packet
        from native946_guardian_jing import write as jing_write
        from native946_login import MessageReader

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=100000, points=0 WHERE id=?',
                       (self.sid,))
            jing_write(db, self.sid, 12, 3)
        with self.p.transaction(write=False) as db:
            reply = self.g.receive(2811, MessageReader(
                packet(2811, ['number'], [self.sid])[3:]))
            del db
        packets = reply if isinstance(reply, (list, tuple)) else (reply,)
        panel = next(p for p in packets if int.from_bytes(p[1:3], 'little') == 2808)
        self.assertGreater(len(panel), 10)

    def test_jing_daily_cap_is_two_realms_and_ten_days(self):
        # 实机要求：每天最多 30 天（贰境拾天）。
        from native946_guardian_jing import DAILY_STEPS, advance, write as jing_write

        self.assertEqual(DAILY_STEPS, 30)
        with self.p.transaction() as db:
            # 一天平均 2.55 亿，30 天合计 76.5 亿，取 80 亿够用到今日上限。
            db.execute('UPDATE summons SET sanctification=1, experience=8000000000 WHERE id=?',
                       (self.sid,))
            jing_write(db, self.sid, 0, 0)
        for _ in range(30):
            with self.p.transaction() as db:
                advance(db, self.sid, self.s.get(self.sid))
        with self.p.transaction() as db:
            with self.assertRaisesRegex(ValueError, '今日化境已提升30天'):
                advance(db, self.sid, self.s.get(self.sid))

    def test_jing_upgrade_spends_experience_and_reports_panel(self):
        from native946_guardian_jing import record as jing_record, write as jing_write
        from native946_level_exp import jing_step_cost

        cost = jing_step_cost(0)  # 第 1 天 1.1 亿
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=? WHERE id=?',
                       (cost + 5000, self.sid))
            jing_write(db, self.sid, 0, 0)
        reply = self.send(2810, self.sid)
        self.assertIn(2808, message_ids(reply))
        # 守护属性页的「等级」是客户端用 c_summon(706) 的 Jing 拼的，
        # 只回 2808 的话那张卡还停在提升前的天数（化到 4 境 6 天仍写「壹境陆天」）。
        self.assertIn(706, message_ids(reply))
        # 706 的 Jing 段就是守护属性页「等级」后面的「X境Y天」，必须跟着提升后的
        # 天数走（stats 里的 jing_steps 就是这一段的来源）。
        self.assertEqual(self.s.get(self.sid)['jing_steps'], 1)
        with self.p.transaction(write=False) as db:
            self.assertEqual(jing_record(db, self.sid)['day'], 1)
            self.assertEqual(db.execute('SELECT experience FROM summons WHERE id=?', (self.sid,)).fetchone()[0], 5000)
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET experience=0 WHERE id=?', (self.sid,))
        from native946_guardian_jing import advance
        with self.p.transaction() as db:
            with self.assertRaisesRegex(ValueError, '经验不足'):
                advance(db, self.sid, self.s.get(self.sid))

    def test_skill_targets_follow_official_panels_not_proficiency(self):
        from native946_innate_effects import ACTIVE, target_count
        from native946_guardian_skill_details import local_detail

        quota = dict(mpmax=40000, mag=2000, level=185)
        # 官方面板的目标数只由技能本身和法力档决定，熟练度不再加目标。
        for level in (99, 100, 160):
            with self.subTest(level=level):
                self.assertEqual(target_count(dict(quota, innate_training={346: {'level': level}}),
                                              346, ACTIVE[346]), 3)
        # 榜面固定 5 目标的境·水火无情同样不随熟练度变化。
        self.assertEqual(target_count(dict(quota, innate_training={4539: {'level': 160}}), 4539, ACTIVE[4539]), 5)
        detail = local_detail(dict(quota, innate_training={346: {'level': 160}}), 346)
        self.assertNotIn('额外作用', detail or '')

    def test_staged_skill_description_lists_mechanics(self):
        from native946_guardian_stunts import description

        pet = dict(level=185, hpmax=60000, mpmax=40000, attack=12000, mag=2000, amity=0,
                   innate_training={330: {'level': 160}})
        text = description(pet, 330)
        # 官方固定目标数，不再按熟练度追加。
        self.assertIn('最多作用3个友方单位', text)
        self.assertIn('受到的治疗提高20%', text)
        self.assertIn('持续3回合', text)

    def test_jing_panel_sends_experience_bar_instead_of_days(self):
        """2808 的 Exp/ExpNext 是经验条两侧的数字：守护经验 / 下一天所需经验。"""
        from native946_guardian_jing import write as jing_write
        from native946_level_exp import jing_step_cost
        from native946_login import MessageReader

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=159793713 WHERE id=?',
                       (self.sid,))
            jing_write(db, self.sid, 4, 2)
        reply = self.send(2811, self.sid)
        packets = reply if isinstance(reply, (list, tuple)) else (reply,)
        panel = next(p for p in packets if int.from_bytes(p[1:3], 'little') == 2808)
        reader = MessageReader(panel[3:])
        reader.integer()  # summon_id
        self.assertEqual(reader.integer(), 32)  # 4 境 2 天 = 32 天
        self.assertEqual(reader.integer(), 33)
        self.assertEqual(reader.integer(), 159793713)
        self.assertEqual(reader.integer(), jing_step_cost(32))

    def test_jing_reset_point_rerolls_with_item_and_keeps_totals(self):
        """s_summon_jing_reset_point(2809)：消耗1个境悟重生，重排化境点数，总数不变。"""
        from native946_guardian_jing import record as jing_record, write as jing_write

        with self.p.transaction() as db:
            db.execute('UPDATE summons SET sanctification=1, experience=100000, points=0, '
                       'cor=level, mag=level, strength=level, speed=level WHERE id=?', (self.sid,))
            jing_write(db, self.sid, 3, 0)
        before = self.s.get(self.sid)
        base = int(before['level']) * 4
        attr_total = sum(int(before[key]) for key in ('cor', 'mag', 'strength', 'speed')) - base
        with self.p.transaction(write=False) as db:
            saved = jing_record(db, self.sid)
        resist_total = sum(saved['resist'].values())
        awarded = saved['awarded']
        self.assertGreater(attr_total, 0)
        self.assertEqual(sum(saved['attrs']), attr_total, '面板点数应等于化境实际加的四维点数')
        self.assertGreater(resist_total, 0)
        # 没有道具时保持原样，并提示要消耗境悟重生。
        denied = self.send(2809, self.sid, 1)
        denied = (denied,) if isinstance(denied, bytes) else denied
        self.assertIn('境悟重生'.encode('gb18030'), b''.join(denied))
        after = self.s.get(self.sid)
        self.assertEqual(sum(int(after[key]) for key in ('cor', 'mag', 'strength', 'speed')),
                         attr_total + base)
        iid = self.item(46574, 1)
        reply = self.send(2809, self.sid, 1)
        self.assertIn(2808, message_ids(reply))
        after = self.s.get(self.sid)
        self.assertEqual(sum(int(after[key]) for key in ('cor', 'mag', 'strength', 'speed')),
                         attr_total + base, '重悟只重排化境点数，总数不变')
        with self.p.transaction(write=False) as db:
            self.assertEqual(sum(jing_record(db, self.sid)['attrs']), attr_total)
            self.assertEqual(sum(jing_record(db, self.sid)['resist'].values()), resist_total)
            self.assertEqual(jing_record(db, self.sid)['awarded'], awarded)
            self.assertEqual(db.execute('SELECT coalesce(sum(amount),0) FROM inventory '
                                        'WHERE character_id=? AND id=?',
                                        (self.p.cid, iid)).fetchone()[0], 0)
        iid = self.item(46574, 1)
        reply = self.send(2809, self.sid, 2)
        self.assertIn(2808, message_ids(reply))
        with self.p.transaction(write=False) as db:
            self.assertEqual(sum(jing_record(db, self.sid)['resist'].values()), resist_total)
            self.assertEqual(db.execute('SELECT coalesce(sum(amount),0) FROM inventory '
                                        'WHERE character_id=? AND id=?',
                                        (self.p.cid, iid)).fetchone()[0], 0)
