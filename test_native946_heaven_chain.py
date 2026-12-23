"""天庭除妖：领取一次连打四天王、逐场传送/台词/奖励与追踪格式。"""
import unittest

from native946_npc_quests import (ACTIVITIES, HEAVEN_ARRIVALS, HEAVEN_ENDINGS,
                                  Quests, append_task_records, task_details)
from test_native946_npc_quests import NpcQuestTests as _NpcQuestTests
from test_native946_npc_services import menu
from test_native946_wilderness_party import mid

NAMES = ('广目天王', '多闻天王', '持国天王', '增长天王')


def chat_lines(replies):
    return [chat for p in replies if mid(p) == 1025 for chat, _ in menu(p)[0]]


class HeavenChainTests(unittest.TestCase):
    # 只借用固件方法，不继承 NpcQuestTests 的几十条无关用例。
    setUp = _NpcQuestTests.setUp
    call = _NpcQuestTests.call
    team = _NpcQuestTests.team
    buff = _NpcQuestTests.buff
    fight = _NpcQuestTests.fight
    ready = _NpcQuestTests.ready
    position = _NpcQuestTests.position
    visit = _NpcQuestTests.visit
    accept = _NpcQuestTests.accept
    start = _NpcQuestTests.start
    count = _NpcQuestTests.count

    def test_accept_teleports_to_guangmu_and_trace_uses_red_underline(self):
        self.ready()
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        row = Quests(self.a).active('heaven')
        self.assertEqual(row['name'], NAMES[0])
        self.assertEqual((self.a.character['map_id'], self.a.character['x'], self.a.character['y']),
                         (2015, *HEAVEN_ARRIVALS[0]))
        details = task_details(row)
        self.assertEqual(details['title'], '天庭除妖')
        self.assertIn('#u#R%s#n' % NAMES[0], details['text'])
        self.assertIn('当前第 1 次', details['text'])
        self.assertNotIn('截止时间', details['text'])
        trace, listing = [], {'其他': {}}
        append_task_records(self.a.progression.snapshot(), trace, listing)
        entry = next(r for r in trace if r['id'] == 930000 + row['id'])
        self.assertEqual(entry['title'], '天庭除妖')
        self.assertEqual(entry['txt'], details['text'])

    def test_clicking_heaven_target_starts_battle_without_extra_option(self):
        self.ready()
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        row = Quests(self.a).active('heaven')
        self.position(self.a, row['scene'], row['x'], row['y'])
        self.assertIsNotNone(Quests(self.a).look(row['npc']))
        self.svc.drain(self.a)
        self.assertIn(self.a.character['id'], self.svc.battles)
        battle = self.svc.battles[self.a.character['id']]
        self.assertEqual(battle.enemies()[0]['name'], NAMES[0])

    def test_one_acceptance_runs_four_kings_then_needs_reacceptance(self):
        self.ready()
        before = len(ACTIVITIES['heaven']['targets'])
        self.assertEqual(before, 4)
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        accepted = None
        with self.a.progression.transaction(write=False) as db:
            accepted = db.execute("SELECT accepted FROM native_npc_activity_progress "
                                  "WHERE character_id=? AND kind='heaven'",
                                  (self.a.character['id'],)).fetchone()[0]
        for stage in range(1, 5):
            row = Quests(self.a).active('heaven')
            self.assertIsNotNone(row, stage)
            self.assertEqual((row['ring'], row['name'], row['branch']), (stage, NAMES[stage - 1], stage - 1))
            details = task_details(row)
            self.assertIn('#u#R%s#n' % NAMES[stage - 1], details['text'])
            self.assertIn('当前第 1 次', details['text'])
            battle = self.start(row)
            self.assertEqual(battle.enemies()[0]['name'], NAMES[stage - 1])
            # 结算走真实战斗对象，但不驱动回合：这条用例只验证一轮四场的流程编排。
            with self.a.progression.transaction() as db:
                battle.settle(db, True)
            battle.finish(True)
            replies = self.svc.drain(self.a)
            texts = chat_lines(replies)
            self.assertTrue(any(HEAVEN_ENDINGS[stage - 1][:12] in text for text in texts), texts)
            if stage < 4:
                nxt = Quests(self.a).active('heaven')
                self.assertIsNotNone(nxt)
                self.assertEqual((nxt['ring'], nxt['name']), (stage + 1, NAMES[stage]))
                self.assertEqual((self.a.character['x'], self.a.character['y']), HEAVEN_ARRIVALS[stage])
            else:
                # 第四位打完不传送，留在增长天王身边直接弹台词和奖励。
                self.assertIsNone(Quests(self.a).active('heaven'))
        with self.a.progression.transaction(write=False) as db:
            row = db.execute("SELECT accepted,next_ring FROM native_npc_activity_progress "
                             "WHERE character_id=? AND kind='heaven'",
                             (self.a.character['id'],)).fetchone()
            self.assertEqual((row['accepted'], row['next_ring']), (accepted, 1))
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        again = Quests(self.a).active('heaven')
        self.assertEqual(again['name'], NAMES[0])
        self.assertIn('当前第 2 次', task_details(again)['text'])
        self.assertEqual((self.a.character['x'], self.a.character['y']), HEAVEN_ARRIVALS[0])

    def test_heaven_battle_round_resolves_with_native_skill_proficiency(self):
        self.ready()
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        row = Quests(self.a).active('heaven')
        self.position(self.a, row['scene'], row['x'], row['y'])
        self.assertIsNotNone(Quests(self.a).look(row['npc']))
        self.svc.drain(self.a)
        battle = self.svc.battles[self.a.character['id']]
        # 阵容技能必须带熟练度；None 会让怪物出手时 int(None) 中断整轮结算。
        for enemy in battle.enemies():
            self.assertTrue(all(value is not None for value in enemy.get('skills', {}).values()))
        replies = self.call(self.a, 2177, 3, 0)
        self.assertEqual(battle.state['phase'], 'drawing')
        self.assertIn(2167, [mid(p) for p in replies])
        self.call(self.a, 2184)
        self.assertNotEqual(battle.state['phase'], 'drawing')

    def test_giver_dialogue_matches_reference_options(self):
        self.ready()
        from native946_world import world
        from native946_npc_quests import Quests
        reply = Quests(self.a).menu(world().npc(2011, 2615))
        chats, labels = menu(reply)[0], menu(reply)[1]
        self.assertEqual([c[0] for c in chats], [
            '大圣受了天庭的气，我们这些小的都忿忿不平，决定与天庭势不两立！'
            '对付他们很容易，不过我们比较喜欢小打小闹，即使这样仍缺一些人手，'
            '不知你们是否愿意……'])
        self.assertEqual(labels, ['当然愿意', '查询队员完成天庭任务情况',
                                  '我要雇佣游侠帮我完成任务', '当然不愿意'])

    def test_completion_dialog_has_no_leave_option(self):
        self.ready()
        Quests(self.a).accept('heaven')
        self.svc.drain(self.a)
        row = Quests(self.a).active('heaven')
        battle = self.start(row)
        with self.a.progression.transaction() as db:
            battle.settle(db, True)
        battle.finish(True)
        replies = self.svc.drain(self.a)
        for p in replies:
            if mid(p) == 1025:
                self.assertNotIn('离开', menu(p)[1])


# 别让 unittest 的模块级发现把借来的固件类也当成一条测试套件。
del _NpcQuestTests

if __name__ == '__main__':
    unittest.main(verbosity=2)
