"""任务面板「取消任务」对日志条目的真实清追踪与进度放弃。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number, packet
from native946_game_login import NativeGameLogin
from native946_local_guides import MOUNT_QID
from native946_role_systems import save, state
from native946_sessions import LEASES

import native946_field_trials as field
import native946_liangyi as liangyi


class TaskCancelTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'cancel.sqlite3'
        LocalAccounts(self.db).register(dict(username='cancel_owner', password='fixture-password'))
        self.characters = Characters(self.db)
        row = self.characters.create('cancel_owner', '取消测试', 702)
        self.login = NativeGameLogin(19261, None, number, None, self.characters)
        self.login.username = 'cancel_owner'
        self.addCleanup(lambda: LEASES.release_port(self.db, 19261))
        self.login.receive(packet(915, ['number'], [row['id']]))
        self.g = self.login.gameplay
        self.p = self.g.progression
        self.g.ensure_progression()

    def send(self, qid):
        return self.login.receive(packet(1980, ['number'], [qid]))

    def assert_cleared(self, reply, qid):
        self.assertIn(packet(1966, ['number'], [qid]), reply)
        self.assertEqual(self.p.snapshot()['task_preferences'].get(qid), 0)
        packet_text = b''.join(part[3:] for part in self.p.task_packets())
        self.assertNotIn(('id=' + str(qid)).encode('ascii'), packet_text)

    def test_relic_trial_cancel_drops_current_run(self):
        with self.p.transaction() as db:
            value = state(db, self.p.cid, field.SYSTEM, field.DEFAULTS)
            value['runs']['relic'] = {'stage': 1, 'completed': False}
            save(db, self.p.cid, field.SYSTEM, value)
        self.p._cached_snapshot = None
        qid = field.RELIC_TASK_BASE + 1
        reply = self.send(qid)
        self.assert_cleared(reply, qid)
        self.assertIsNone(field._relic_run(self.g))

    def test_visitor_cancel_drops_current_run(self):
        with self.p.transaction() as db:
            value = state(db, self.p.cid, field.SYSTEM, field.DEFAULTS)
            value['runs']['visitor'] = {'stage': 0, 'difficulty': '普通'}
            save(db, self.p.cid, field.SYSTEM, value)
        self.p._cached_snapshot = None
        reply = self.send(field.VISITOR_TASK_ID)
        self.assert_cleared(reply, field.VISITOR_TASK_ID)
        with self.p.transaction(write=False) as db:
            value = state(db, self.p.cid, field.SYSTEM, field.DEFAULTS)
        self.assertFalse(value.get('runs') or {})

    def test_liangyi_cancel_keeps_cleared_progress(self):
        with self.p.transaction() as db:
            record = state(db, self.p.cid, liangyi.ACTION, {'roster': []})
            record['yang_next'] = 2
            record['yang_best'] = 1
            record['roster'] = [101]
            save(db, self.p.cid, liangyi.ACTION, record)
        self.p._cached_snapshot = None
        qid = liangyi.LIANGYI_TASK_ID + 1
        reply = self.send(qid)
        self.assert_cleared(reply, qid)
        with self.p.transaction(write=False) as db:
            record = state(db, self.p.cid, liangyi.ACTION, {'roster': []})
        # 放弃只撤下任务条目，进度不前移也不倒推，否则下一帧重算又会把前一场
        # 生成回来，玩家永远点不完。
        self.assertEqual(record['yang_next'], 2)
        self.assertEqual(record['yang_best'], 1)
        self.assertEqual(record['roster'], [])
        self.assertEqual(record['yang_dismissed'], list(range(2, len(liangyi.YANG['steps']))))

    def test_local_guide_is_hidden_without_losing_progress(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=60 WHERE id=?', (self.p.cid,))
        self.p._cached_snapshot = None
        reply = self.send(MOUNT_QID)
        self.assert_cleared(reply, MOUNT_QID)
        with self.p.transaction(write=False) as db:
            record = state(db, self.p.cid, 'local_quest_guides', dict(mount_step=0, practice_claimed=False))
        self.assertEqual(record['mount_step'], 0)


if __name__ == '__main__':
    unittest.main()
