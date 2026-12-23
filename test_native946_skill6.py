"""Native post-sanctification skill training and persistent wash receipts."""

import ast
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from native946_game_login import message_id
from native946_role_battle import profile, mana_cost, snapshot as battle_effects
from native946_role_systems import save
from native946_skill6 import (ARGUMENTS, MANUAL, REQUESTS, TRAIN_EXP, train_gain,
                              saved, school_skills, skill_row)
import test_native946_campaign as fixtures


class Skill6Tests(unittest.TestCase):
    setUp = fixtures.CampaignTests.setUp
    send = fixtures.CampaignTests.send
    # 蜥王殿(18) 的圣心秘法顺序是 6105 死生契阔 → 6036 天地合，封圣先给第一条，
    # 所以默认研修对象取 6105，第二条要化境 1 境才解。
    skill = 6105

    def seed(self, *, sanctified=1, qi=1000):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=165 WHERE id=?', (self.p.cid,))
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=? WHERE character_id=?',
                       (sanctified, self.p.cid))
            save(db, self.p.cid, 'school', dict(school=18))
            save(db, self.p.cid, 'talent', dict(zhenqi=qi))

    def set_jing(self, level):
        from native946_role_growth import jing as jing_state
        from native946_role_systems import save as save_state, state as read_state

        with self.p.transaction() as db:
            data = read_state(db, self.p.cid, 'jing', dict(level=0, exp=0))
            data['level'] = level
            save_state(db, self.p.cid, 'jing', data)

    def action(self, mid, *args):
        return self.send(mid, ['number']*len(args), args)

    def contains(self, reply, mid):
        packets = (reply,) if isinstance(reply, bytes) else reply
        result = next((p for p in packets if isinstance(p, bytes) and p.startswith(message_id(mid))), None)
        self.assertIsNotNone(result, mid)
        return result

    def state(self):
        with self.p.transaction(write=False) as db:
            return saved(db, self.p.cid)

    def test_training_exchange_wash_keep_and_replay(self):
        self.seed()
        self.contains(self.action(1874), 1867)
        self.contains(self.action(1876, self.skill), 1868)
        self.assertTrue(self.action(1875, 6000).startswith(message_id(98)))
        for _ in range(4):
            self.contains(self.action(1875, self.skill), 1868)
        row = self.state()['skills'][str(self.skill)]
        # 前 40 次高额：每次 40000×1.5=60000；1 级门槛 (1+10)^6=1771561，4 次不足以升级。
        self.assertEqual((row['level'], row['exp']), (1, sum(train_gain(i) for i in range(1, 5))))
        # 撰写洗髓物品要求任意秘法 ≥3 级；新门槛下 4 次研习升不到 3 级，
        # 这里直接把等级置 3 继续验证洗髓流程（等级增长已由上面断言覆盖）。
        with self.p.transaction() as db:
            data = saved(db, self.p.cid)
            data['skills'][str(self.skill)]['level'] = 3
            data['skills'][str(self.skill)]['exp'] = 100  # 正好够写 1 个洗髓物品
            save(db, self.p.cid, 'skill6', data)
        self.contains(self.action(1879), 1870)
        self.action(1878, self.skill, MANUAL, 1)
        self.assertEqual(self.state()['skills'][str(self.skill)]['exp'], 0)
        self.contains(self.action(1881, self.skill), 1871)
        with patch('native946_skill6.randbelow', return_value=15):
            self.contains(self.action(1880, self.skill, MANUAL), 1872)
        self.assertTrue(self.action(1880, self.skill, MANUAL).startswith(message_id(98)))
        self.assertEqual(self.state()['skills'][str(self.skill)]['wash'], {})
        self.contains(self.action(1881, self.skill), 1872)
        self.contains(self.action(1877, self.skill, 0), 1869)
        self.assertTrue(self.action(1877, self.skill, 0).startswith(message_id(98)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=?',
                                        (self.p.cid, MANUAL)).fetchone()[0], 0)
            actor = battle_effects(db, self.p.cid)
        # level 也一起下发：圣心秘法的目标数按秘法等级算（base_spell_targets）。
        self.assertEqual(actor['role_feng'][self.skill], dict(mana=25, power=65, level=3))
        self.assertLess(mana_cost(actor, profile(self.skill)), mana_cost({}, profile(self.skill)))
        self.assertEqual(skill_row(self.skill, row, actor)['cost'],
                         '法力：' + str(mana_cost(actor, profile(self.skill))))

    def test_all_races_are_wired_and_unlock_one_spell_per_jing_stage(self):
        """全种族 24 条秘法都进 686，解锁条件按化境境数逐条放。"""
        from native946_codec import SCHEMAS
        from native946_login import MessageReader
        from native946_skill6 import all_feng_skills, unlocked_skills

        def listing():
            reply = next(p for p in self.p.skill_packets() if p.startswith(message_id(686)))
            reader = MessageReader(reply[3:])
            active = []
            for _ in range(reader.take(1)[0]):
                row = {}
                for name, field in SCHEMAS['feng_skill_info']:
                    row[name] = reader.string() if field == 'string' else reader.integer()
                active.append(row['skill_id'])
            for _ in range(reader.take(1)[0]):
                for _, field in SCHEMAS['passive_skill_info']:
                    reader.string() if field == 'string' else reader.integer()
            feng_flag, passive_flag = reader.integer(), reader.integer()
            more = [reader.integer() for _ in range(reader.take(1)[0])]
            reader.finish()
            return active, more, feng_flag, passive_flag

        self.seed()
        self.action(1874)
        snap = self.p.snapshot()
        # 人/妖/仙/新族 4 个门派各 6 条 + 魔西天 1 条，全部接进数据。
        self.assertEqual(len(all_feng_skills(snap)), 25)
        self.assertEqual(len(set(all_feng_skills(snap))), 25)
        # 排在最前的是本门派（蜥王殿 18）的两条。
        self.assertEqual(all_feng_skills(snap)[:2], (6105, 6036))
        # 0 境：封圣只给第 1 条，其余 24 条挂在第 5 段等解锁。
        active, more, feng_flag, passive_flag = listing()
        self.assertEqual(active, [6105])
        self.assertEqual(len(more), 24)
        self.assertIn(6036, more)
        self.assertEqual((feng_flag, passive_flag), (0, 0))
        self.assertEqual(set(self.state()['skills']), {'6105'})
        # 未解锁的第二条既不能领悟也不能研修。
        self.assertTrue(self.action(2817, 6036).startswith(message_id(98)))
        self.assertTrue(self.action(1876, 6036).startswith(message_id(98)))
        self.contains(self.action(1876, 6105), 1868)
        # 1 境：再解 1 条；贰境起同时放开 12 级上限与化境锁。
        self.set_jing(1)
        self.action(1874)
        active, more, _, _ = listing()
        self.assertEqual(active, [6105, 6036])
        self.assertEqual(set(self.state()['skills']), {'6105', '6036'})
        self.set_jing(2)
        self.action(1874)
        self.assertEqual(len(listing()[0]), 3)
        self.assertEqual(listing()[2], 1)
        self.assertEqual(len(unlocked_skills(dict(snap, jing_stage=15))), 16)
        self.assertTrue(set(unlocked_skills(dict(snap, jing_stage=15)))
                        <= set(all_feng_skills(snap)))

    def test_all_races_feng_panel_order_follows_race_and_sex(self):
        """全种族 686 面板 3 列 × 2 行：共有门派占前两列，性别专属门派占第三列。"""
        from native946_skill6 import all_feng_skills

        cases = {
            (1, 1, 1): (6002, 6024, 6006, 6026, 6000),    # 人男：方寸山→大唐官府→化生寺
            (1, 2, 2): (6002, 6024, 6006, 6026, 6004),    # 人女：方寸山→大唐官府→掖庭宫
            (2, 1, 9): (6008, 6028, 6014, 6030, 6010),    # 男妖：幽冥地府→白骨洞→黑风洞
            (2, 2, 11): (6008, 6028, 6014, 6030, 6012),   # 女妖：幽冥地府→白骨洞→盘丝洞
            (3, 1, 6): (6016, 6032, 6020, 6034, 6018),    # 仙男：瑶池→东海龙宫→五庄观
            (3, 2, 8): (6016, 6032, 6020, 6034, 6022),    # 仙女：瑶池→东海龙宫→普陀山
            (7, 1, 15): (6105, 6036, 6112, 6038, 6124),   # 巫男：蜥王殿→不周山→流光坛
            (7, 2, 16): (6105, 6036, 6112, 6038, 6133),   # 巫女：蜥王殿→不周山→东岚居
        }
        for (race, sex, own), expected in cases.items():
            character = dict(race=race, sex=sex, school=own, sanctification=1)
            ordered = all_feng_skills(character)
            self.assertEqual(ordered[:5], expected, (race, sex, own))
            self.assertEqual(len(set(ordered[:5])), 5)
            self.assertEqual(len(ordered), 25)
        # 魔西天占第三列（飞升后顶替男专属门派）。
        west = dict(race=1, sex=1, school=119, sanctification=1)
        self.assertEqual(all_feng_skills(west)[:5], (6002, 6024, 6006, 6026, 1710))

    def test_demon_feng_panel_order_matches_screenshots_and_old_unlock_survives(self):
        from native946_skill6 import all_feng_skills, available_skills, unlocked_skills

        female = dict(race=2, sex=2, school=12, sanctification=1, jing_stage=0)
        male = dict(race=2, sex=1, school=9, sanctification=1, jing_stage=0)
        self.assertEqual(all_feng_skills(female)[:5], (6008, 6028, 6014, 6030, 6012))
        self.assertEqual(all_feng_skills(male)[:5], (6008, 6028, 6014, 6030, 6010))
        # 解锁顺序跟原生 686 面板列序一致：0 境先解第一列门派（幽冥地府 6008），
        # 而不是本门派（男妖黑风洞 6010），否则客户端按首次出现建列会把黑风洞
        # 顶到第一列。
        self.assertEqual(unlocked_skills(male), (6008,))
        self.assertEqual(unlocked_skills(female), (6008,))
        # 旧版「本门派优先」留下的老存档记录（男妖 0 境已有 6010）继续放行，
        # 不能因为面板换序被判成未解锁，否则洗髓/战斗加成就失效。
        legacy = dict(skills={'6010': dict(level=3, exp=0, wash={})})
        self.assertEqual(available_skills(male, legacy), (6008, 6010))

    def test_native_client_columns_follow_panel_schools_at_every_stage(self):
        """模拟客户端 sub_panel_skill6 的建列逻辑：各化境境数下面板列序不错位。"""
        from native946_school import EXTRA_SKILLS
        from native946_skill6 import (PANEL_SCHOOLS, SCHOOL_FENG_SKILLS,
                                      all_feng_skills, unlocked_skills)

        school_of = {skill: school for school, ids in EXTRA_SKILLS.items()
                     for skill in ids if skill in SCHOOL_FENG_SKILLS}
        for race, (common, male_school, female_school) in PANEL_SCHOOLS.items():
            for sex, own, tail in ((1, male_school, (male_school,)),
                                   (2, female_school, (female_school,))):
                expected = list(common) + list(tail)
                for stage in range(0, 6):
                    character = dict(race=race, sex=sex, school=own,
                                     sanctification=1, jing_stage=stage)
                    ordered = all_feng_skills(character)
                    unlocked = set(unlocked_skills(character))
                    active = [s for s in ordered if s in unlocked]
                    more = [s for s in ordered if s not in unlocked]
                    # 客户端：先 ipairs(active) 再 ipairs(levar_more_skill_list)，
                    # 按 school_id 第一次出现的顺序分列，只画前 3 列。
                    columns = []
                    for skill in active + more:
                        school = school_of[skill]
                        if school not in columns:
                            columns.append(school)
                    self.assertEqual(columns[:3], expected, (race, sex, stage))

    def test_jing_second_stage_unlocks_level_12_and_fifth_stage_second_lingluo(self):
        """2014-08-20 公告：化境贰境「圣心秘法可研习 12 级」、伍境「同时用两个灵络秘法」。"""
        from native946_codec import SCHEMAS
        from native946_login import MessageReader

        def flags():
            reply = next(p for p in self.p.skill_packets() if p.startswith(message_id(686)))
            reader = MessageReader(reply[3:])
            for _ in range(reader.take(1)[0]):
                for _, field in SCHEMAS['feng_skill_info']:
                    reader.string() if field == 'string' else reader.integer()
            for _ in range(reader.take(1)[0]):
                for _, field in SCHEMAS['passive_skill_info']:
                    reader.string() if field == 'string' else reader.integer()
            return reader.integer(), reader.integer()

        self.seed()
        self.action(1874)
        self.assertEqual(flags(), (0, 0))
        self.set_jing(2)
        self.assertEqual(flags(), (1, 0))
        self.set_jing(5)
        self.assertEqual(flags(), (1, 1))

    def test_level_cap_follows_jing_stage(self):
        from native946_skill6 import JING_MAX_LEVEL, MAX_LEVEL, level_cap

        self.assertEqual(level_cap({}), MAX_LEVEL)
        self.assertEqual(level_cap({'jing_stage': 1}), MAX_LEVEL)
        self.assertEqual(level_cap({'jing_stage': 2}), JING_MAX_LEVEL)
        self.assertEqual(level_cap({'jing_stage': 15}), JING_MAX_LEVEL)

        self.seed(qi=100000)
        self.action(1874)
        # 10 级封顶：0 境时研修到 10 级后必须报满级。
        with self.p.transaction() as db:
            data = saved(db, self.p.cid)
            data['skills'][str(self.skill)] = dict(level=MAX_LEVEL, exp=0, wash={})
            data['train_day'], data['train_count'] = '', 0
            save(db, self.p.cid, 'skill6', data)
        self.assertTrue(self.action(1875, self.skill).startswith(message_id(98)))
        # 贰境解锁 12 级：把丹田气补到距 10 级门槛只差一次高额研习，再研修即升 11 级。
        self.set_jing(2)
        from native946_skill6 import train_threshold
        with self.p.transaction() as db:
            at_cap = saved(db, self.p.cid)
            at_cap['skills'][str(self.skill)]['exp'] = train_threshold(MAX_LEVEL) - train_gain(1)
            at_cap['train_day'], at_cap['train_count'] = '', 0
            save(db, self.p.cid, 'skill6', at_cap)
        self.contains(self.action(1875, self.skill), 1868)
        self.assertEqual(self.state()['skills'][str(self.skill)]['level'], 11)

    def test_stage_and_resource_gates_leave_state_unchanged(self):
        self.seed(sanctified=0)
        self.assertTrue(self.action(1874).startswith(message_id(98)))
        self.assertEqual(self.state()['skills'], {})
        self.seed(qi=0)
        self.action(1874)
        before = self.state()
        for req in ((1875, self.skill), (1878, self.skill, MANUAL, 1), (1880, self.skill, MANUAL)):
            self.assertTrue(self.action(*req).startswith(message_id(98)))
        self.assertEqual(self.state(), before)

    def test_native_passive_catalog_matches_race_training_and_second_slot(self):
        from native946_codec import SCHEMAS
        from native946_login import MessageReader

        self.seed()
        for race,school,active,first in ((1,2,6002,6051),(2,9,6010,6056),(3,5,6016,6061)):
            with self.subTest(race=race):
                with self.p.transaction() as db:
                    db.execute('UPDATE characters SET race=? WHERE id=?',(race,self.p.cid))
                    save(db,self.p.cid,'school',dict(school=school))
                    save(db,self.p.cid,'jing',dict(level=5,exp=0))
                    self.assertIn(active,school_skills(school))
                    row=saved(db,self.p.cid)
                    row['skills'][str(active)]=dict(level=5,exp=0,wash={})
                    save(db,self.p.cid,'skill6',row)
                reply=next(p for p in self.p.skill_packets() if p.startswith(message_id(686)))
                reader=MessageReader(reply[3:])
                def records(schema):
                    return [{name:(reader.string().decode('gb18030') if kind=='string' else reader.integer())
                             for name,kind in SCHEMAS[schema]} for _ in range(reader.take(1)[0])]
                records('feng_skill_info')
                rows=records('passive_skill_info')
                self.assertEqual([r['skill_id'] for r in rows],list(range(first,first+5)))
                # 化境 5 境起 5 个灵络格位全开（686 第 4 段 jing_flag_passiveskill），
                # 5 级秘法只按等级开 3 格的老口径已改。
                self.assertEqual([r['skill_status'] for r in rows],[1,1,1,1,1])
                self.assertIn('当前灵络属性',rows[0]['desc'])
                self.assertIn('7级',rows[-1]['desc'])
                if race==2:
                    self.assertIn('#R50000#n',rows[1]['desc'])
                reader.integer()
                self.assertEqual(reader.integer(),1)
                for _ in range(reader.take(1)[0]):
                    reader.integer()
                reader.finish()
                before=self.p.snapshot()
                response = self.action(1881, first)
                self.assertTrue(response.startswith(message_id(1871)))
                quote = MessageReader(response[3:])
                info = {name: quote.string() if kind == 'string' else quote.integer()
                        for name, kind in SCHEMAS['feng_skill_info']}
                self.assertEqual((info['skill_id'], info['skill_level'], info['skill_exp']), (first, 0, 0))
                self.assertEqual([quote.integer() for _ in range(quote.take(1)[0])], [45674, 45675])
                tip = quote.string().decode('gb18030')
                for phrase in ('每次使用一本', '洗髓心经同范围择优', '保留原效果需5000两'):
                    self.assertIn(phrase, tip)
                    self.assertIn(phrase, info['desc'].decode('gb18030'))
                quote.finish()
                for request in ((1880,first,MANUAL),(1880,first,45674),(1880,first,45675),
                                (1881,first+5),(1877,first,0)):
                    self.assertTrue(self.action(*request).startswith(message_id(98)))
                self.assertEqual(self.p.snapshot(),before)

    def test_passive_equip_toggles_native_slots_and_persists_without_consumables(self):
        from native946_codec import packet
        from native946_role_systems import give
        from native946_skill6 import current_passives

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=3,gold=10000 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=5))
            save(db, self.p.cid, 'jing', dict(level=4, exp=0))
            save(db, self.p.cid, 'skill6', dict(skills={'6016': dict(level=5, exp=0, wash={})}))
            give(db, self.p, MANUAL, 1)
            give(db, self.p, 45674, 1)
            give(db, self.p, 45675, 1)

        def toggle(skill, flag):
            return self.send(1882, ['number', 'byte'], [skill, flag])

        def check_toggle(skill, flag):
            response = self.contains(toggle(skill, flag), 1873)
            self.assertEqual(response, packet(1873, ['number', 'byte'], [skill, flag]))

        def inventory():
            with self.p.transaction(write=False) as db:
                return [tuple(row) for row in db.execute(
                    'SELECT * FROM inventory WHERE character_id=? ORDER BY id', (self.p.cid,))]

        before = inventory()
        check_toggle(6061, 2)
        self.assertEqual(self.p.snapshot()['role_lingluo'], {'seal_resist': 20})
        selected = self.state()
        check_toggle(6061, 2)
        for skill, flag in ((6062, 2), (6064, 2), (6051, 2), (6061, 0)):
            self.assertTrue(toggle(skill, flag).startswith(message_id(98)))
        self.assertEqual(self.state(), selected)
        check_toggle(6061, 1)
        check_toggle(6062, 2)
        with self.p.transaction() as db:
            save(db, self.p.cid, 'jing', dict(level=5, exp=0))
        check_toggle(6061, 2)
        self.assertTrue(toggle(6063, 2).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['role_lingluo'], {'seal_resist': 20, 'disorder_resist': 20})
        self.assertEqual(self.state()['passive_selections']['skills'], [6062, 6061])
        self.assertEqual([row['skill_status'] for row in current_passives(self.p.snapshot(), self.state())],
                         [2, 2, 1, 1, 1])
        self.assertEqual(inventory(), before)

    def test_lingluo_books_roll_real_values_and_keep_original_once(self):
        from native946_login import MessageReader

        def stock():
            items = self.p.snapshot()['items']
            return tuple(sum(item['amount'] for item in items if item['type'] == kind) for kind in (45674, 45675))

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=2,gold=4999 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=9))
            save(db, self.p.cid, 'skill6', dict(skills={'6010': dict(level=4, exp=600, wash={})}))
        catalog = MessageReader(self.contains(self.action(1879), 1870)[3:])
        self.assertEqual([catalog.integer() for _ in range(catalog.take(1)[0])], [MANUAL, 45674, 45675])
        self.assertEqual([catalog.integer() for _ in range(catalog.take(1)[0])], [100, 100, 200])
        self.action(1878, 6010, 45674, 2)
        self.action(1878, 6010, 45675, 2)
        self.assertEqual(stock(), (2, 2))
        self.assertEqual(self.state()['skills']['6010']['exp'], 0)

        for request in ((1880, 6058, 45674), (1880, 6057, MANUAL), (1877, 6057, 0)):
            self.assertTrue(self.action(*request).startswith(message_id(98)))
        self.contains(self.send(1882, ['number', 'byte'], [6057, 2]), 1873)
        self.assertEqual(self.p.snapshot()['role_lingluo']['retaliate_chance'], 750)

        with patch('native946_skill6.randbelow', side_effect=[100, 200]) as roll:
            regular = self.contains(self.action(1880, 6057, 45674), 1872)
        self.assertEqual(roll.call_count, 2)
        self.assertEqual(stock(), (1, 2))
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=850, retaliate_damage=1950))
        self.assertEqual(self.contains(self.action(1881, 6057), 1872), regular)
        with patch('native946_skill6.randbelow', side_effect=[0, 2250, 5250, 200]) as roll:
            premium = self.contains(self.action(1880, 6057, 45675), 1872)
        self.assertEqual(roll.call_count, 4)
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=3000, retaliate_damage=7000))
        self.assertEqual(self.contains(self.action(1881, 6057), 1872), premium)
        self.assertEqual(stock(), (1, 1))
        self.assertTrue(self.action(1877, 6057, 1).startswith(message_id(98)))
        self.assertTrue(self.action(1877, 6057, 0).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['role_lingluo']['retaliate_chance'], 3000)
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=10000 WHERE id=?', (self.p.cid,))
        self.contains(self.action(1877, 6057, 0), 1869)
        self.assertEqual(self.p.snapshot()['gold'], 5000)
        self.assertTrue(self.action(1877, 6057, 0).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['gold'], 5000)
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=850, retaliate_damage=1950))
        self.assertTrue(self.action(1881, 6057).startswith(message_id(1871)))
        self.assertEqual(stock(), (1, 1))

    def test_washed_lingluo_triggers_from_native_battle_orders_and_persists_vitals(self):
        from random import Random

        from native946_codec import packet
        from native946_gameplay import ENEMY_ID
        from native946_role_battle import nums, solo_fighters
        from native946_role_systems import give

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=2 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=9))
            save(db, self.p.cid, 'jing', dict(level=5, exp=0))
            save(db, self.p.cid, 'skill6', dict(skills={'6010': dict(level=5, exp=0, wash={})}))
            give(db, self.p, 45674, 1)
            give(db, self.p, 45675, 1)
        for skill, book in ((6056, 45674), (6057, 45675)):
            self.contains(self.send(1882, ['number', 'byte'], [skill, 2]), 1873)
            with patch('native946_skill6.randbelow', side_effect=lambda stop: stop - 1):
                self.contains(self.action(1880, skill, book), 1872)

        hero_id = self.p.cid
        counter = packet(2157, ['number', 'number', ('array', 'number'), 'number'],
                         [hero_id, ENEMY_ID, [ENEMY_ID], 6057])
        death, revive = nums(2142, hero_id, 2), nums(2145, hero_id)
        for seed, retaliates, revives in ((1, True, False), (2, True, True),
                                          (3, False, False), (6, False, True)):
            with self.subTest(retaliates=retaliates, revives=revives):
                self.p.set_vitals(1, 1)
                self.contains(self.g.begin_battle(), 2171)
                fighters = solo_fighters(self.g)
                hero = fighters[hero_id]
                fighters[ENEMY_ID].update(hp=100000, hpmax=130000, attack=10000, initiative=9999)
                with patch('native946_book_combat.local_rng', return_value=Random(seed)):
                    replies = self.action(2178, 1)
                self.assertIn(death, replies)
                self.assertEqual(replies.count(counter), int(retaliates))
                self.assertEqual(replies.count(revive), int(revives))
                if retaliates:
                    self.assertIn(nums(2164, ENEMY_ID, -50000, 1, 0), replies)
                    self.assertLess(replies.index(death), replies.index(counter))
                if revives:
                    self.assertLess(replies.index(counter if retaliates else death), replies.index(revive))
                hp = hero['hpmax'] * 60 // 100 if revives else 0
                mp = 1 + hero['mpmax'] * 60 // 100 if revives else 1
                self.assertEqual((self.g.battle['hp'], self.g.battle['mp'], self.g.battle['enemy_hp']),
                                 (hp, mp, 50000 if retaliates else 100000))
                snapshot = self.p.snapshot()
                self.assertEqual((snapshot['hp'], snapshot['mp']), (hp, mp))
                next_packets = self.action(2184)
                if revives:
                    self.assertEqual(self.g.battle['round'], 2)
                    self.contains(next_packets, 2151)
                    self.g.finish_battle(False)
                else:
                    self.assertIsNone(self.g.battle)
                    self.contains(next_packets, 2146)

    def test_lingluo_vitals_and_attack_follow_the_equipped_wash_state(self):
        from native946_role_systems import give

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=1 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=2))
            save(db, self.p.cid, 'skill6', dict(skills={'6002': dict(level=7, exp=0, wash={})}))
            give(db, self.p, 45674, 1)
        before = self.p.snapshot()
        self.contains(self.send(1882, ['number', 'byte'], [6055, 2]), 1873)
        fresh = self.p.snapshot()
        self.assertEqual((fresh['hpmax'], fresh['attack']), (before['hpmax'] + 750, max(1, before['attack'] - 80)))
        with patch('native946_skill6.randbelow', side_effect=[60, 2250]):
            self.contains(self.action(1880, 6055, 45674), 1872)
        washed = self.p.snapshot()
        self.assertEqual((washed['hpmax'], washed['attack']), (before['hpmax'] + 3000, before['attack'] - 20))
        with self.p.transaction() as db:
            db.execute('UPDATE progression SET hp=? WHERE character_id=?', (washed['hpmax'], self.p.cid))
        self.contains(self.send(1882, ['number', 'byte'], [6055, 1]), 1873)
        self.assertEqual(self.p.snapshot()['hp'], before['hpmax'])
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT hp FROM progression WHERE character_id=?', (self.p.cid,)).fetchone()[0],
                             before['hpmax'])

    def test_native_panel_text_matches_captured_skill_effect(self):
        """研修面板的技能效果栏按原端截图逐字还原文案。

        截图6（雷霆天伐术 7 级）：6 人雷击/5456、5 人 31.72% 水击/1452、
        降气血上限 342、血法加成 46.49%。本机计算器无圣心秘法公式，
        这些数值由实机截图录入，只用于面板展示，不改战斗结算。
        """
        from native946_skill6 import native_eff_text

        text = native_eff_text(6016, 7)
        self.assertIn('使得#G6#n人肯定受雷击，杀伤力为#G5456#n', text)
        self.assertIn('#G5#n人有#G31.72％#n机会受水击，杀伤力为#G1452#n', text)
        self.assertIn('降低气血上限#G342#n', text)
        self.assertIn('额外的#G46.49％#n效果加成', text)
        # 截图35（五行破魔阵 12 级）也按表格数值还原。
        self.assertIn('使对方#G6#n人混乱#G5#n个回合', native_eff_text(6000, 12))
        self.assertIn('#G32.43％#n机会令对方#G4#n人持续#G4#n回合损失气血',
                      native_eff_text(6000, 12))
        # 没截到的等级不编数值，回落本机预览。
        self.assertIsNone(native_eff_text(6016, 5))
        self.assertIsNone(native_eff_text(6004, 9))

    def test_panel_effect_always_uses_native_template_without_half_percent(self):
        """每条技能说明都用原生模板渲染，只用全角 ％，不含「—」占位符。"""
        from native946_skill6 import panel_effect_text, training_detail

# 8 级没有本档截图：按本机模型现算，不能拿 12 级数值顶替。
        text = panel_effect_text(6016, 8)
        self.assertIn('人肯定受雷击', text)
        self.assertIn('#G6#n', text)
        self.assertNotIn('12级实测', text)
        self.assertNotIn('—', text)
        self.assertNotIn('%', text)
        self.assertIn('％', text)
        # 1 级必须是 1 级的目标数（原端说明书 1 级 5 人），不是满级 6 人。
        low = panel_effect_text(6016, 1)
        self.assertIn('#G5#n人肯定受雷击', low)
        # 研修面板两栏都不能有半角 %，洗髓栏用原端口径。
        detail = training_detail(6016, dict(level=8, exp=200, wash={}))
        self.assertNotIn('%', detail['base_eff'])
        self.assertNotIn('%', detail['add_eff'])
        self.assertTrue(detail['add_eff'].startswith('洗髓后可以增强圣心秘法的效果'))
        # 有截图的档位照旧填精确数值。
        text = panel_effect_text(6016, 12)
        self.assertIn('#G5478#n', text)
        self.assertNotIn('—', text)

    def test_all_twelve_level_panel_values_render_without_placeholders(self):
        """2026-12-12「12级各种族圣心秘法说明」25 条数值全部逐字可还原。

        每条的数值个数必须与原生模板槽位一一对应，渲染后不能留 `— 待核实`。
        这批是 12-11 那批的更新版（角色属性不同），以这批为准；圣心魔影
        1710 本批未拍到，沿用旧值。
        """
        from native946_skill6 import native_eff_text
        from native946_feng_panel_data import FENG_PANEL_VALUES_12

        self.assertEqual(len(FENG_PANEL_VALUES_12), 25)
        for skill in FENG_PANEL_VALUES_12:
            text = native_eff_text(skill, 12)
            self.assertTrue(text, '秘法 %s 无 12 级面板文案' % skill)
            self.assertNotIn('待核实', text, '秘法 %s 槽位不匹配' % skill)
            self.assertNotIn('—', text, '秘法 %s 槽位不匹配' % skill)
        # 12 级雷霆天伐术用 12-12 新数值（6人5478/4人31.26%水击1421/上限341/46.49%）。
        text = native_eff_text(6016, 12)
        self.assertIn('使得#G6#n人肯定受雷击，杀伤力为#G5478#n', text)
        self.assertIn('#G4#n人有#G31.26％#n机会受水击，杀伤力为#G1421#n', text)
        self.assertIn('降低气血上限#G341#n', text)
        # 12 级九阴缠身缚（上批缺口之一）：7人51.07%/57.60%/29.82%掉法5人3回合1051。
        text = native_eff_text(6008, 12)
        self.assertIn('减少7人当前气血#G51.07％#n和当前法力#G57.60％#n', text)
        self.assertIn('#G29.82％#n机会令对方#G5#n人持续#G3#n回合损失法力#G1051#n', text)

    def test_level_four_targets_and_stage_progression(self):
        """4 级效果表（截图7）的单位数基准和 0/6/10 级递进口径。

        五行破魔阵 0 级不掉单位、6 级主效果 +1；其它秘法 0 级各减 1；
        红框特殊效果 10 级 +1。没有 4 级截图的秘法不推断。
        """
        from native946_feng_panel_data import feng_targets_at_level

        self.assertEqual(feng_targets_at_level(6000, 4), (5, 2))
        self.assertEqual(feng_targets_at_level(6000, 0), (5, 2))
        self.assertEqual(feng_targets_at_level(6000, 6), (6, 2))
        self.assertEqual(feng_targets_at_level(6000, 10), (6, 3))
        self.assertEqual(feng_targets_at_level(6016, 0), (5, 2))
        self.assertEqual(feng_targets_at_level(6016, 4), (6, 2))
        self.assertEqual(feng_targets_at_level(6016, 10), (6, 2))
        self.assertIsNone(feng_targets_at_level(6105, 4))

    def test_advanced_feng_spells_keep_four_targets_at_every_level(self):
        """2015 进阶八法作用单位固定 4：官网明确「作用单位有所减少」，
        12 级实机截图逐字为 4；老法 4→7 的曲线不能套到它们身上。"""
        from native946_role_battle import feng_target_count

        advanced = (6024, 6026, 6028, 6030, 6032, 6034, 6036)
        for sid in advanced:
            for level in (1, 4, 7, 10, 12):
                actor = {'role_feng': {sid: {'level': level}}}
                self.assertEqual(feng_target_count(actor, sid), 4, (sid, level))
        # 始混元是辅助增益，截图首值 7，仍走老 control 曲线。
        self.assertEqual(feng_target_count({'role_feng': {6038: {'level': 12}}}, 6038), 7)
        # 老秘法曲线不受影响；醉殇情灭语此前漏配，现归 control。
        self.assertEqual(feng_target_count({'role_feng': {6002: {'level': 12}}}, 6002), 7)
        self.assertEqual(feng_target_count({'role_feng': {6004: {'level': 12}}}, 6004), 7)
        self.assertEqual(feng_target_count({'role_feng': {6016: {'level': 12}}}, 6016), 6)

    def test_daily_train_times_and_high_reward_multiplier(self):
        """每天 80 次研习，前 40 次高额 ×1.5，之后基础值。"""
        from native946_skill6 import (DAILY_TRAIN, HIGH_REWARD_TIMES,
                                      HIGH_REWARD_MULTIPLIER, TRAIN_EXP,
                                      TRAIN_TIMES, train_gain, train_threshold)

        self.assertEqual(TRAIN_TIMES, 80)
        self.assertEqual(DAILY_TRAIN, 80)
        self.assertEqual(HIGH_REWARD_TIMES, 40)
        self.assertEqual(HIGH_REWARD_MULTIPLIER, 1.5)
        self.assertEqual(train_gain(1), 60000)
        self.assertEqual(train_gain(40), 60000)
        self.assertEqual(train_gain(41), 40000)
        self.assertEqual(train_gain(80), 40000)
        # 升级门槛 (等级+10)^6：真服 10 级 6400 万、11 级 85766121。
        self.assertEqual(train_threshold(10), 64000000)
        self.assertEqual(train_threshold(11), 85766121)

    def test_protocol_schemas_match_original_pto(self):
        import sys
        root = Path(__file__).parent
        sys.path.insert(0,str(root/'analysis/town-portals-20261125'))
        from client_archive import Archive
        from literal_schema import replay
        from build_world import plain

        registry = json.loads((root/'analysis/rare-guardian-sources-20261126/native-message-names.json').read_text('utf8'))
        archive = Archive(root/'client-946/bin_script.wdf')

        def fields(mid):
            rows = plain(replay(archive.read(registry[str(mid-2)]))[0])['arg_list']
            result = []
            for row in rows:
                if len(row)==2:
                    result.append(row[1])
                elif row[2]==0:
                    result.append(('array',row[1]))
                else:
                    result.append(('fixed_array',row[1],row[2]))
            return result

        source = root/'native946_skill6.py'
        checked = 0
        for node in ast.walk(ast.parse(source.read_text('utf8'))):
            if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='packet'
                    and isinstance(node.args[0],ast.Constant)):
                mid = node.args[0].value
                self.assertEqual(ast.literal_eval(node.args[1]),fields(mid),mid)
                checked += 1
        self.assertEqual(checked,9)
        self.assertEqual(REQUESTS,set(ARGUMENTS))
        for mid,count in ARGUMENTS.items():
            expected = fields(mid)
            self.assertEqual(count,len(expected),mid)
            self.assertTrue(all(kind=='number' for kind in expected[:-1]),mid)
            self.assertIn(expected[-1] if expected else 'number',('number','byte'),mid)

    def test_native_fixture_keeps_original_database_and_connection(self):
        from native946_cultivation_acceptance import run

        original = self.login.gameplay
        before = original.progression.snapshot()
        run(self.login, dict(action='cultivation_fixture_start'))
        self.addCleanup(lambda: run(self.login, dict(action='cultivation_fixture_restore'))
                        if getattr(self.login, '_cultivation_fixture', None) else None)
        sandbox = self.login.gameplay
        self.assertNotEqual(sandbox.characters.database, original.characters.database)
        self.assertEqual(sandbox.source_port, original.source_port)
        run(self.login, dict(action='cultivation_fixture_next'))
        self.assertEqual(sandbox.progression.snapshot()['level'], 98)
        run(self.login, dict(action='cultivation_fixture_restore'))
        self.assertIs(self.login.gameplay, original)
        self.assertEqual(original.progression.snapshot(), before)
