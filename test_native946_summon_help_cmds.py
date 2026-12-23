# -*- coding: utf-8 -*-
"""助战指令：getcmds 解包形态、setcmds 记录形态、派遣后队伍面板补推。

这些断言直接对应客户端 data_format.cpp:140 的
`assert(data_t->len > 0 && data_t->len < 6)`：getcmds 里三张表
（技能表 / 普通指令 / 高级指令）都必须是 1~5 项的 array。
"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import native946_summon_help as M
from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number
from native946_gameplay import NativeGameplay
from native946_login import MessageReader as LoginReader
from native946_storage import transaction


def mid(packet):
    return int.from_bytes(packet[1:3], 'little') if packet[0] == 0 else packet[0]


def body(packet):
    return LoginReader(packet[3:])


def skey():
    # 守护技能书里只有这 4 个是主动仙法（300~309/365~371 都是被动）。
    from native946_guardian_magic import SKILLS
    return sorted(k for k, rule in SKILLS.items() if rule.get('active'))


class SummonHelpCommandsTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(path)
        self.characters = Characters(path)
        accounts.register(dict(username='hero1', password='fixture-password'))
        char = self.characters.create('hero1', '指令队长', 702)
        self.g = NativeGameplay(char, self.characters, lambda: ())
        self.cid = char['id']
        self.sid = self._one_pet()

    def _one_pet(self):
        p = self.g.progression
        with p.transaction() as db:
            base = db.execute('SELECT * FROM summons LIMIT 1').fetchone()
            if base is None:
                self.g.summons.claim_starter()
                base = db.execute('SELECT * FROM summons LIMIT 1').fetchone()
            row = dict(base); row.pop('id', None)
            row.update(grant_key='fixture:cmds', name='指令守护', fight=0, show=0)
            cols = ','.join(row)
            sid = db.execute('INSERT INTO summons(' + cols + ') VALUES(' +
                             ','.join('?' for _ in row) + ')', tuple(row.values())).lastrowid
            M.schema(db)
            db.execute('INSERT INTO native_summon_help VALUES(?,?,?)', (self.cid, 2, sid))
            # 助战指令只认这只守护真会放的仙法，所以测试守护要先学会技能书。
            # 主动仙法（336~339）只能装在 tier=1 的 8~11 号技能槽。
            for slot, skill in enumerate(skey()):
                db.execute('INSERT INTO native_guardian_books'
                           '(summon_id, skill, position, level, expnext, tier) VALUES(?,?,?,?,?,1)',
                           (sid, skill, 8 + slot, 10, 40))
        return sid

    def _send(self, mid_value, payload):
        return M.receive(self.g, mid_value, LoginReader(payload))

    def _cmds_fields(self, response):
        """解 getcmds 回包：id, 技能表, 普通表, 高级表, 种类, 方向。"""
        self.assertEqual(mid(response), M.CMDS_MID)
        reader = body(response)
        sid = reader.integer()
        arrays = []
        for _ in range(3):
            count = reader.take(1)[0]
            arrays.append((count, [reader.integer() for _ in range(count)]))
        kind = reader.integer()
        direction = reader.integer()
        reader.finish()
        return sid, arrays, kind, direction

    # --- getcmds -----------------------------------------------------------
    def test_getcmds_arrays_are_never_empty(self):
        """三张表都必须是 1~5 项，否则客户端整包解包失败（指令框打不开）。"""
        response = self._send(M.GETCMDS, number(self.sid))
        sid, arrays, kind, direction = self._cmds_fields(response)
        self.assertEqual(sid, self.sid)
        for index, (count, _values) in enumerate(arrays):
            self.assertGreaterEqual(count, 1, '第 %d 张表为空，客户端会 unpack 失败' % (index + 1))
            self.assertLessEqual(count, 6 - 1, '第 %d 张表超过 5 项' % (index + 1))

    def test_getcmds_keeps_configured_order(self):
        """玩家配过的指令要留在包里，否则重开面板下拉会跳回「默认」。"""
        values = skey()[:2]
        payload = number(self.sid) + bytes([len(values)]) + b''.join(number(v) for v in values)
        self._send(M.SETCMDS, payload)
        response = self._send(M.GETCMDS, number(self.sid))
        _sid, arrays, _kind, _direction = self._cmds_fields(response)
        self.assertEqual(arrays[1][1], values)
        for value in values:
            self.assertIn(value, arrays[0][1], '技能表里缺少已配置的指令 %d' % value)

    # --- setcmds -----------------------------------------------------------
    def test_setcmds_form_a_stores_both_tables(self):
        """(id, 普通表, 高级表)：指令框正常保存的形态。"""
        keys = skey()
        normal, senior = keys[:2], keys[2:4]
        payload = (number(self.sid) + bytes([len(normal)]) +
                   b''.join(number(v) for v in normal) + bytes([len(senior)]) +
                   b''.join(number(v) for v in senior))
        response = self._send(M.SETCMDS, payload)
        self.assertEqual(mid(response), M.CMDS_MID)
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(M.commands(db, self.cid, self.sid), normal)
            self.assertEqual(M.commands(db, self.cid, self.sid, senior=True), senior)

    def test_setcmds_form_b_idlist_with_pair_number(self):
        """原端 pto 形态 (idlist, pair_number)：idlist 里混着指令标记 0/1/2。"""
        keys = skey()
        idlist = [0, keys[0], 1, keys[1]]
        payload = bytes([len(idlist)]) + b''.join(number(v) for v in idlist) + number(2)
        self._send(M.SETCMDS, payload)
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(M.commands(db, self.cid, self.sid), keys[:2])

    def test_setcmds_drops_unknown_markers(self):
        """指令标记（0/1/2）和守护技能表里没有的 id 都不该落库。"""
        keys = skey()
        payload = (number(self.sid) + bytes([3]) +
                   b''.join(number(v) for v in (0, keys[0], 999999)))
        self._send(M.SETCMDS, payload)
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(M.commands(db, self.cid, self.sid), [keys[0]])

    def test_setcmds_without_id_falls_back_to_first_help_slot(self):
        payload = bytes([1]) + number(skey()[0]) + number(1)
        self._send(M.SETCMDS, payload)
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(M.commands(db, self.cid, self.sid), skey()[:1])

    # --- 派遣 / 召回 之后补推队伍面板 ---------------------------------------
    def test_lineup_returns_team_roster_packets(self):
        """派遣只回助战名单时客户端不刷新队伍面板，看起来「点了没反应」。"""
        with transaction(self.g.progression.database, write=True) as db:
            db.execute('INSERT INTO native_teams(id,leader_id,lineup,cure_flag,direct_ids) '
                       "VALUES(1,?,0,0,'[]')", (self.cid,))
            db.execute('INSERT INTO native_team_members VALUES(?,1,1,0)', (self.cid,))
        packets = self._send(M.LINEUP, number(2) + number(self.sid))
        mids = [mid(p) for p in packets]
        self.assertIn(M.LIST_MID, mids)
        self.assertIn(3228, mids, '派遣后没有补推队伍名单')
        self.assertIn(2029, mids, '派遣后没有补推队伍成员详情')

    def test_linedown_returns_team_roster_packets(self):
        with transaction(self.g.progression.database, write=True) as db:
            db.execute('INSERT INTO native_teams(id,leader_id,lineup,cure_flag,direct_ids) '
                       "VALUES(1,?,0,0,'[]')", (self.cid,))
            db.execute('INSERT INTO native_team_members VALUES(?,1,1,0)', (self.cid,))
        packets = self._send(M.LINEDOWN, number(self.sid))
        mids = [mid(p) for p in packets]
        self.assertIn(M.LIST_MID, mids)
        self.assertIn(3228, mids)
        self.assertIn(2029, mids)


if __name__ == '__main__':
    unittest.main()
