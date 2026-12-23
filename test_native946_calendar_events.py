"""四个特殊活动（科举、画像、宝图、夺镖）的本机闭环回归。"""

import unittest
from datetime import datetime
from unittest.mock import patch

from native946_codec import packet
from native946_login import MessageReader
from native946_map import load_map
import test_native946_tasks as fixtures


def packets(value):
    if isinstance(value, bytes):
        return [value]
    if isinstance(value, (tuple, list)):
        return [packet for item in value for packet in packets(item)]
    return []


def mid(value):
    return int.from_bytes(value[1:3], 'little') if value[0] == 0 else value[0]


def text(reply):
    result = []
    for value in packets(reply):
        if mid(value) != 1025:
            continue
        reader = MessageReader(value[3:])
        for _ in range(reader.take(1)[0]):
            result.append(reader.string().decode('gb18030'))
            reader.integer()
    return '#r'.join(result)


def notice(reply):
    result = []
    for value in packets(reply):
        if mid(value) != 98:
            continue
        result.append(MessageReader(value[1:]).string().decode('gb18030'))
    return '#r'.join(result)


def moment(label):
    from native946_calendar_activities import HK

    return datetime.strptime(label, '%Y-%m-%d %H:%M').replace(tzinfo=HK)


class CalendarEventTests(unittest.TestCase):
    setUp = fixtures.TaskJournalTests.setUp
    send = fixtures.TaskJournalTests.send

    def choose(self, op, **fields):
        index = next(i for i, a in enumerate(self.g.dialog_actions, 1)
                     if a['op'] == op and all(a.get(k) == v for k, v in fields.items()))
        return self.login.receive(packet(1032, ['byte', 'number'], [index, self.g.dialog_npc]))

    def ops(self):
        return [action['op'] for action in self.g.dialog_actions]

    def clock(self, label):
        return patch('native946_calendar_activities.clock', lambda: moment(label))

    def qualify(self, level=180):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (level, self.p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=1,ascension=1,sanctification=1 '
                       'WHERE character_id=?', (self.p.cid,))
        self.g.character['level'] = level
        hero = self.p.snapshot()
        self.p.set_vitals(hero['hpmax'], hero['mpmax'])

    def stand_at(self, scene, x, y):
        character = self.g.character
        revision = self.characters.change_scene(character['owner'], character['id'], character['map_id'],
                                                scene, x, y, character.get('position_revision', 0))
        character.update(map_id=scene, x=x, y=y, position_revision=revision)
        self.g.grid = load_map(scene)
        self.g.npc_position = None

    def stand_at_npc(self, scene, npc):
        from native946_world import world

        row = world().npc(scene, npc)
        self.assertIsNotNone(row, f'{scene}:{npc} 不存在')
        self.stand_at(scene, row['x'] // 20, row['y'] // 20)
        return row

    def play_wave(self):
        hero = self.p.snapshot()
        self.p.set_vitals(hero['hpmax'], hero['mpmax'])
        self.choose('escort_fight')
        battle = self.g._wild_battle
        self.assertIsNotNone(battle)
        for _ in range(40):
            if not self.g.battle:
                self.assertTrue(battle.state['victory'])
                return
            if battle.state['phase'] == 'drawing':
                self.send(2184)
            else:
                self.send(2177, 3, battle.enemies()[0]['id'])
        self.fail('截镖战斗没有结束')

    def answer_current(self, correct=True):
        """回答当前题目：correct=True 选正确项，否则挑一个错误项。"""
        from native946_calendar_events import _exam_seed, _exam_state, presented

        action = next(a for a in self.g.dialog_actions if a['op'] == 'exam_answer')
        question = action['question']
        with self.p.transaction(write=False) as db:
            value = _exam_state(db, self.p.cid)
        _, options, answer = presented(question, _exam_seed(value))
        choice = answer if correct else next(i for i in range(len(options)) if i != answer)
        return self.choose('exam_answer', question=question, choice=choice)

    def play_town(self, correct=True):
        """按官方乡试流程走完十位考官：每位选一类考题，答满 6 道。"""
        from native946_calendar_events import EXAM, EXAM_OFFICERS, _exam_officer_count

        for index, (scene, npc) in enumerate(EXAM_OFFICERS):
            self.stand_at_npc(scene, npc)
            self.send(1034, npc)
            self.choose('exam_officer_pick', category=EXAM['officer_categories'][index][0])
            for _ in range(_exam_officer_count()):
                self.answer_current(correct=correct)

    def test_exam_registration_talks_through_the_native_examiners(self):
        from native946_calendar_events import (EXAM, EXAM_OFFICERS, PALACE, PROVINCIAL,
                                               _exam_provincial_count, _exam_state)

        self.qualify()
        with self.clock('2026-12-26 11:00'):
            giver = self.stand_at_npc(2026, 1953)
            self.send(1034, giver['npc_id'])
            self.assertIn('exam_register', self.ops())
            self.assertIn('已报名', notice(self.choose('exam_register', difficulty='普通')))
            with self.p.transaction(write=False) as db:
                self.assertEqual(_exam_state(db, self.p.cid)['stage'], 'town_pick')
            # 乡试：十位考官，每位选一类考题答满六道
            scene, examiner = EXAM_OFFICERS[0]
            self.stand_at_npc(scene, examiner)
            self.assertIn('科举·乡试', text(self.send(1034, examiner)))
            self.play_town()
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual(value['stage'], 'province_pick')
            self.assertEqual(len(value['officers']), len(EXAM_OFFICERS))
            self.assertEqual(value['town_score'], len(EXAM_OFFICERS) * 6)
            # 省试：虞世南处自选八类之一，答完该类别全部题目
            self.stand_at_npc(*PROVINCIAL)
            self.send(1034, PROVINCIAL[1])
            category = next(a['category'] for a in self.g.dialog_actions if a['op'] == 'exam_pick')
            self.assertIn('exam_pick', self.ops())
            self.choose('exam_pick', category=category)
            for _ in range(_exam_provincial_count(category)):
                self.answer_current()
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual(value['stage'], 'palace')
            # 官方：省试单类全对给对应称谓并直通殿试
            self.assertEqual(value['province_title'], EXAM['province_titles'][category])
        with self.clock('2026-12-26 21:10'):
            # 殿试：宫城李世民处答 30 题
            self.stand_at_npc(*PALACE)
            self.send(1034, PALACE[1])
            for _ in range(int(EXAM['palace_questions'])):
                self.answer_current()
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual(value['stage'], 'passed')
            self.assertEqual(value['title'], '新科状元')
        with self.clock('2026-12-26 22:30'):
            start = self.p.snapshot()
            self.stand_at_npc(2001, 4706)
            self.send(1034, 4706)
            reply = notice(self.choose('exam_board'))
            self.assertIn('状元', reply)
            self.assertIn('用时', reply)
            after = self.p.snapshot()

            self.assertEqual(after['experience'] - start['experience'], EXAM['experience'])
            self.assertEqual(after['gold'] - start['gold'], EXAM['gold'])
            with self.p.transaction(write=False) as db:
                self.assertEqual(_exam_state(db, self.p.cid)['stage'], 'done')

    def test_exam_streak_grants_bonus_experience(self):
        from native946_calendar_events import EXAM, EXAM_OFFICERS

        self.qualify()
        with self.clock('2026-12-26 11:00'):
            self.stand_at_npc(2026, 1953)
            self.send(1034, 1953)
            self.choose('exam_register', difficulty='普通')
            scene, examiner = EXAM_OFFICERS[0]
            self.stand_at_npc(scene, examiner)
            self.send(1034, examiner)
            self.choose('exam_officer_pick', category=EXAM['officer_categories'][0][0])
            before = self.p.snapshot()['experience']
            for _ in range(3):
                self.answer_current()
            gained = self.p.snapshot()['experience'] - before
        self.assertEqual(gained, int(EXAM['streak_experience']) * 3)

    def test_exam_bank_merges_valid_official_rows(self):
        from native946_calendar_events import _validate_exam_rows

        rows = _validate_exam_rows([
            dict(category='行记', text='测试题干', options=['甲', '乙'], answer=1, source='官方题库'),
            dict(category='不存在的类别', text='越界类别', options=['甲', '乙'], answer=0),
            dict(category='行记', text='', options=['甲', '乙'], answer=0),
            dict(category='行记', text='答案越界', options=['甲', '乙'], answer=5),
            dict(category='行记', text='选项不足', options=['甲'], answer=0),
            dict(category='行记', text='选项重复', options=['甲', '甲'], answer=0),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['answer'], rows[0]['source']), (1, '官方题库'))

    def test_exam_allows_three_attempts_and_charges_repeated_difficulty(self):
        from native946_calendar_events import _exam_state

        self.qualify()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=5000 WHERE id=?', (self.p.cid,))
        with self.clock('2026-12-26 11:00'):
            def fail_once(difficulty):
                from native946_calendar_events import EXAM_OFFICERS

                self.stand_at_npc(2026, 1953)
                self.send(1034, 1953)
                self.choose('exam_register', difficulty=difficulty)
                self.stand_at_npc(*EXAM_OFFICERS[0])
                self.send(1034, EXAM_OFFICERS[0][1])
                self.choose('exam_quit')

            fail_once('简单')
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual((value['stage'], value['used']), ('failed', ['简单']))
            gold = self.p.snapshot()['gold']
            self.stand_at_npc(2026, 1953)
            self.assertIn('1000 两', text(self.send(1034, 1953)))
            fail_once('简单')
            self.assertEqual(self.p.snapshot()['gold'], gold - 1000)
            fail_once('普通')
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual(value['used'], ['简单', '简单', '普通'])
            self.stand_at_npc(2026, 1953)
            self.assertIn('次数已用完', text(self.send(1034, 1953)))
            self.assertNotIn('exam_register', self.ops())

    def test_exam_fails_after_too_many_wrong_answers(self):
        from native946_calendar_events import _exam_state

        self.qualify()
        with self.clock('2026-12-26 11:00'):
            self.stand_at_npc(2026, 1953)
            self.send(1034, 1953)
            self.choose('exam_register', difficulty='简单')
            self.play_town(correct=False)
            with self.p.transaction(write=False) as db:
                value = _exam_state(db, self.p.cid)
            self.assertEqual((value['stage'], value['town_score']), ('failed', 0))
            start = self.p.snapshot()
            self.stand_at_npc(2026, 1953)
            self.assertIn('剩余', text(self.send(1034, 1953)))
            self.assertEqual(self.p.snapshot()['experience'], start['experience'])

    def test_exam_town_officers_answer_one_at_a_time(self):
        from native946_calendar_events import EXAM, EXAM_OFFICERS, _exam_officer_count, _exam_state

        self.qualify()
        with self.clock('2026-12-26 11:00'):
            self.stand_at_npc(2026, 1953)
            self.send(1034, 1953)
            self.choose('exam_register', difficulty='普通')
            first, second = EXAM_OFFICERS[0], EXAM_OFFICERS[1]
            self.stand_at_npc(*first)
            self.assertIn(f'第 1/{len(EXAM_OFFICERS)} 位考官', text(self.send(1034, first[1])))
            self.assertNotIn('exam_answer', self.ops())
            self.choose('exam_officer_pick', category=EXAM['officer_categories'][0][1])
            self.answer_current()
            # 未答完当前考官时不能换到别的考官
            self.stand_at_npc(*second)
            self.assertIn('请先答完第 1 位考官', text(self.send(1034, second[1])))
            self.stand_at_npc(*first)
            self.send(1034, first[1])
            for _ in range(_exam_officer_count() - 1):
                self.answer_current()
            with self.p.transaction(write=False) as db:
                self.assertEqual(_exam_state(db, self.p.cid)['officers'], [0])
            # 已考过的考官不再出题
            self.stand_at_npc(*first)
            self.assertIn('已经考过', text(self.send(1034, first[1])))

    def test_exam_palace_and_province_follow_official_counts(self):
        from native946_calendar_events import (EXAM, _exam_palace_picks, _exam_pool,
                                               _exam_provincial_count, _exam_province_picks)

        picks = _exam_palace_picks(20261222)
        self.assertEqual(len(picks), int(EXAM['palace_questions']))
        self.assertEqual(len(set(picks)), len(picks))
        for category in EXAM['categories']:
            self.assertEqual(_exam_provincial_count(category), len(_exam_pool(category)))
            province = _exam_province_picks(dict(cid=7, category=category))
            self.assertEqual(len(province), len(_exam_pool(category)))
            self.assertEqual(len(set(province)), len(province))

    def test_exam_bank_covers_all_fourteen_categories(self):
        from collections import Counter

        from native946_calendar_events import EXAM

        rows = EXAM['questions']
        counts = Counter(row['category'] for row in rows)
        self.assertEqual(set(counts), set(EXAM['categories']))
        self.assertTrue(all(count >= 12 for count in counts.values()), counts)
        self.assertGreaterEqual(len(rows), 160)
        self.assertEqual(sum(1 for row in rows if row['source'] == '官方样题'), 5)
        texts = [row['text'] for row in rows]
        self.assertEqual(len(texts), len(set(texts)))
        for row in rows:
            self.assertGreaterEqual(len(row['options']), 2)
            self.assertEqual(len(row['options']), len(set(row['options'])))
            self.assertTrue(0 <= row['answer'] < len(row['options']))

    def test_official_sample_answers_match_the_news_article(self):
        from native946_calendar_events import EXAM

        expected = [('广寒宫', 2), ('满神牌', 1), ('最细小的动物', 3), ('杀破狼', 0), ('符文', 1)]
        samples = [row for row in EXAM['questions'] if row['source'] == '官方样题']
        self.assertEqual(len(samples), 5)
        for needle, answer in expected:
            row = next(item for item in samples if needle in item['text'])
            self.assertEqual(row['answer'], answer, row['text'])
            self.assertEqual(len(row['options']), 4)
        self.assertEqual({row['answer'] for row in samples}, {0, 1, 2, 3})

    def test_exam_bank_answers_are_evenly_distributed(self):
        from collections import Counter

        from native946_calendar_events import EXAM

        counts = Counter(row['answer'] for row in EXAM['questions'])
        self.assertEqual(set(counts), {0, 1, 2, 3})
        self.assertTrue(all(count >= 40 for count in counts.values()), counts)
        self.assertLessEqual(max(counts.values()) - min(counts.values()), 2, counts)

    def test_exam_bank_facts_match_946_world_table(self):
        import json
        from pathlib import Path

        from native946_calendar_events import EXAM

        world = json.loads((Path(__file__).resolve().parent / 'native946_world_data.json').read_text('utf8'))
        scenes, npcs = world['scene_catalog'], world['npcs']

        def point(scene, name):
            npc = next(row for row in npcs[str(scene)] if row.get('name') == name)
            return f"{npc['x'] // 20}，{npc['y'] // 20}"

        rows = EXAM['questions']

        def answer_of(needle):
            row = next(item for item in rows if needle in item['text'])
            return row['options'][row['answer']]

        expected = {
            '1 号考官若曦': point(2027, '若曦'),
            '2 号考官月之伪暗': point(2027, '月之伪暗'),
            '4 号考官猪猪宝': point(2001, '猪猪宝'),
            '10 号考官独鲤': point(2002, '独鲤'),
            '花十娘': point(2089, '花十娘'),
            '长安城中负责管理仓库的 NPC 是？': next(
                row['name'] for row in npcs['2001']
                if row.get('title') == '仓库总管' and row.get('name')),
        }
        for needle, answer in expected.items():
            self.assertEqual(answer_of(needle), answer, needle)
        self.assertEqual(answer_of('金邦所在的场景'), scenes['2026']['scene_name'])
        # 方向题取自 946 长安(2001) 传送点：皇城在东北、大唐东在东南。
        width, height = scenes['2001']['width'], scenes['2001']['height']
        portals = {p['to']: p for p in world['portals'] if p.get('from') == 2001}

        def direction(portal):
            x, y = portal['from_pos']
            return ('东' if x >= width / 2 else '西') + ('北' if y <= height / 2 else '南')

        self.assertEqual(answer_of('皇城位于长安'), direction(portals[2002]))
        self.assertEqual(answer_of('长安通往大唐东的传送点'), direction(portals[2027]))

    def test_exam_bank_reports_external_file_status(self):
        import json
        from pathlib import Path
        from unittest.mock import patch

        import native946_calendar_events as events

        target = Path(r'E:\AI\_tmp\exam_bank_test.json')
        try:
            target.write_text('{bad json', encoding='utf8')
            with patch.object(events, 'EXAM_BANK_PATH', target):
                rows = events._exam_questions()
                self.assertTrue(events.EXAM_BANK_STATUS['error'])
                self.assertEqual(len(rows), len(events.EXAM['questions']))
            builtin = events.EXAM['questions'][0]
            payload = [
                dict(category='行记', text='外挂题', options=['甲', '乙'], answer=0),
                dict(category='行记', text='外挂题', options=['甲', '乙'], answer=1),
                dict(category='行记', text='选项重复', options=['甲', '甲'], answer=0),
                dict(category=builtin['category'], text=builtin['text'],
                     options=list(builtin['options']), answer=builtin['answer']),
            ]
            target.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
            with patch.object(events, 'EXAM_BANK_PATH', target):
                texts = [row['text'] for row in events._exam_questions()]
                self.assertEqual(texts.count('外挂题'), 1)
                self.assertEqual(events.EXAM_BANK_STATUS['loaded'], 1)
                self.assertEqual(events.EXAM_BANK_STATUS['skipped'], 3)
                status = events._exam_bank_status_text()
                self.assertIn('已并入官方题库 1 题', status)
                self.assertIn('忽略无效或重复 3 题', status)
        finally:
            if target.exists():
                target.unlink()

    def test_exam_option_order_differs_between_attempts(self):
        from native946_calendar_events import presented

        first = presented(0, '简单:1:town')
        second = presented(0, '普通:1:town')
        self.assertEqual(first[0], second[0])
        self.assertEqual(set(first[1]), set(second[1]))
        self.assertNotEqual(first[1], second[1])

    def test_portrait_collection_records_an_original_card(self):
        from native946_calendar_events import _portrait_book, _today, PORTRAIT_DAY

        self.qualify()
        with self.clock('2026-12-27 10:00'):
            giver = self.stand_at_npc(2003, 2158)
            self.send(1034, giver['npc_id'])
            self.assertIn('portrait_draw', self.ops())
            start = self.p.snapshot()
            first = notice(self.choose('portrait_draw'))
            self.assertIn('获得画像', first)
            after = self.p.snapshot()
            self.assertEqual(after['experience'] - start['experience'], 200)
            with self.p.transaction(write=False) as db:
                book = _portrait_book(db, self.p.cid)
                self.assertEqual(len(book), 1)
                self.assertEqual(_today(db, self.p.cid, PORTRAIT_DAY)['name'], book[0])
                from native946_calendar_events import _bag_count, _portrait_cards

                card = next(row for row in _portrait_cards() if row['name'] == book[0])
                self.assertEqual(_bag_count(db, self.p.cid, card['kind']), 1)
            self.send(1034, giver['npc_id'])
            self.assertIn('今日已领取画像', text(self.send(1034, giver['npc_id'])))
            self.assertIn('portrait_show', self.ops())
            shown = notice(self.choose('portrait_show'))
            self.assertIn(book[0], shown)

    def test_treasure_map_dig_grants_an_item(self):
        from native946_calendar_events import SPOT_NPC, _treasure_state

        self.qualify()
        with self.clock('2026-12-26 14:40'):
            giver = self.stand_at_npc(2089, 3432)
            self.send(1034, giver['npc_id'])
            self.assertIn('treasure_draw', self.ops())
            reply = notice(self.choose('treasure_draw'))
            self.assertIn('天宝图指向', reply)
            with self.p.transaction(write=False) as db:
                value = _treasure_state(db, self.p.cid)
            self.assertFalse(value['dug'])
            self.stand_at(int(value['scene']), int(value['x']), int(value['y']))
            start = self.p.snapshot()
            self.send(1034, SPOT_NPC)
            self.assertIn('treasure_dig', self.ops())
            dug = notice(self.choose('treasure_dig'))
            self.assertIn('挖出', dug)
            self.assertEqual(self.p.snapshot()['experience'] - start['experience'], 800)
            with self.p.transaction(write=False) as db:
                self.assertTrue(_treasure_state(db, self.p.cid)['dug'])
                kind = _treasure_state(db, self.p.cid)['item']
                self.assertGreater(db.execute('SELECT count(*) FROM inventory WHERE type=? '
                                              'AND character_id=?', (kind, self.p.cid)).fetchone()[0], 0)

    def test_escort_route_battle_grants_a_dragon_box_and_opens_it(self):
        from native946_calendar_events import ESCORT, SQUAD_NPC, _bag_count, _escort_rebirth, \
            _escort_scene, _escort_state
        from native946_map import load_map

        self.qualify()
        with self.clock('2026-12-28 14:40'):
            giver = self.stand_at_npc(2001, 1047)
            self.send(1034, giver['npc_id'])
            self.assertIn('escort_accept', self.ops())
            entry = packets(self.choose('escort_accept'))
            self.assertEqual(self.g.character['map_id'], _escort_scene(_escort_rebirth(self.g)))
            self.assertIn(1589, [mid(value) for value in entry])
            start = self.p.snapshot()
            wins = int(ESCORT['wins_per_box'])
            for _ in range(wins):
                self.send(1034, SQUAD_NPC)
                self.play_wave()
                self.send(1034, SQUAD_NPC)
            with self.p.transaction(write=False) as db:
                self.assertEqual(_escort_state(db, self.p.cid)['wins'], wins)
                self.assertEqual(_bag_count(db, self.p.cid, ESCORT['box_kind']), 1)
            self.assertEqual(self.p.snapshot()['experience'] - start['experience'],
                             ESCORT['experience'] * wins)
            self.assertEqual(self.p.snapshot()['gold'] - start['gold'], ESCORT['gold'] * wins)
            self.stand_at_npc(2001, 1047)
            self.send(1034, 1047)
            self.assertIn('escort_bury', self.ops())
            self.assertIn('五龙箱', notice(self.choose('escort_bury')))
        with self.clock('2026-12-28 15:45'):
            self.g.change_scene(dict(to=int(ESCORT['box_scene']),
                                     arrival=load_map(int(ESCORT['box_scene'])).nearest_walkable(60, 60),
                                     id=-int(ESCORT['box_scene'])), ('escort-dig',))
            gold = self.p.snapshot()['gold']
            self.stand_at_npc(2001, 1047)
            self.send(1034, 1047)
            self.assertIn('escort_box', self.ops())
            self.assertIn('五龙箱', notice(self.choose('escort_box')))
            self.assertEqual(self.p.snapshot()['gold'] - gold, int(ESCORT['box_max_gold']))

    def test_escort_squad_is_visible_on_monday_morning_without_accepting(self):
        from native946_calendar_activities import arrival
        from native946_calendar_events import ESCORT, SQUAD_NPC, _escort_state, _escort_window_text

        self.qualify()
        self.assertEqual(_escort_window_text(), '每周一 09:00-21:30')
        with self.clock('2026-12-28 09:30'):
            self.stand_at(2011, *arrival(2011))
            spawned = self.g.scene_objects()
            self.assertTrue(any(mid(value) == 1589
                                and '镖队'.encode('gb18030') in value
                                for value in spawned))
            self.send(1034, SQUAD_NPC)
            self.assertIn('escort_fight', self.ops())
            self.play_wave()
            with self.p.transaction(write=False) as db:
                value = _escort_state(db, self.p.cid)
            self.assertEqual((value['scene'], value['wins']), (2011, 1))
            self.assertEqual(int(ESCORT['wins_per_box']), 5)
        with self.clock('2026-12-28 21:31'):
            self.stand_at(2011, *arrival(2011))
            spawned = self.g.scene_objects()
            self.assertFalse(any(mid(value) == 1589
                                 and '镖队'.encode('gb18030') in value
                                 for value in spawned))

    def test_closed_windows_block_all_four(self):
        from native946_calendar_events import _escort_state, _exam_state, _treasure_state, _today, \
            PORTRAIT_DAY

        self.qualify()
        with self.clock('2026-12-22 09:10'):
            self.stand_at_npc(2026, 1953)
            self.send(1034, 1953)
            self.assertIn('未开放', notice(self.choose('exam_register')))
            self.stand_at_npc(2003, 2158)
            self.send(1034, 2158)
            self.assertIn('未开放', notice(self.choose('portrait_draw')))
            self.stand_at_npc(2089, 3432)
            self.send(1034, 3432)
            self.assertIn('未开放', notice(self.choose('treasure_draw')))
            self.stand_at_npc(2001, 1047)
            self.send(1034, 1047)
            self.assertIn('未开放', notice(self.choose('escort_accept')))
        with self.p.transaction(write=False) as db:
            self.assertFalse(_exam_state(db, self.p.cid))
            self.assertFalse(_today(db, self.p.cid, PORTRAIT_DAY))
            self.assertFalse(_treasure_state(db, self.p.cid))
            self.assertFalse(_escort_state(db, self.p.cid))


if __name__ == '__main__':
    unittest.main()
