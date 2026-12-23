# -*- coding: utf-8 -*-
"""曾知（云游仙人）原生对话与各服务入口的回归。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number
from native946_gameplay import NativeGameplay
from native946_login import MessageReader as LoginReader, string_field
from native946_storage import transaction
import native946_zengzhi as zengzhi


def mid(packet):
    return int.from_bytes(packet[1:3], 'little') if packet[0] == 0 else packet[0]


def body(packet):
    return LoginReader(packet[3:])


NPC = dict(scene_id=2001, npc_id=4775, name='曾知', title='云游仙人', npc_type=5)


class ZengzhiTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(path)
        self.characters = Characters(path)
        accounts.register(dict(username='hero1', password='fixture-password'))
        self.g = NativeGameplay(self.characters.create('hero1', '神武尊神', 702), self.characters,
                                lambda: ())

    def _character_row(self):
        with self.g.progression.transaction(write=False) as db:
            return dict(db.execute('SELECT name,role_id,race,sex FROM characters WHERE id=?',
                                   (self.g.character['id'],)).fetchone())

    def test_menu_lists_all_services(self):
        reply = zengzhi.menu(self.g, NPC)
        reader = body(reply)
        chats = [dict(chat_msg=reader.string().decode('gb18030'), speaker=reader.integer())
                 for _ in range(reader.take(1)[0])]
        options = [reader.string().decode('gb18030') for _ in range(reader.take(1)[0])]
        callback, flag = reader.integer(), reader.integer()
        reader.finish()
        self.assertIn('重置属性点数', chats[0]['chat_msg'])
        self.assertEqual(callback, 4775)
        self.assertEqual(len(options), 8)
        for label in ('我要重置人物属性点', '请帮我重置转生修正点', '请帮我更换门派',
                      '我要更换角色造型或者种族', '请帮我重置守护属性点',
                      '请帮我重置守护凝神丹', '我要改名字', '我要极品靓号'):
            self.assertIn(label, options)
        self.assertEqual([action['op'] for action in self.g.dialog_actions],
                         ['attribute', 'resistance', 'school', 'role', 'guardian', 'ningshen',
                          'rename', 'nice_id'])

    def test_attribute_panel_and_reset_point(self):
        packets = zengzhi.open_attribute(self.g, 4775)
        panel = packets[0] if mid(packets[0]) == zengzhi.ATTRIBUTE_PANEL else packets[1]
        self.assertEqual(mid(panel), 1292)
        reader = body(panel)
        point, token = reader.integer(), reader.integer()
        rest = [reader.integer() for _ in range(3)]
        reader.finish()
        self.assertEqual(len(rest), 3)
        self.assertEqual(point, self.g.progression.snapshot()['points'])
        self.assertEqual(token, self.g.zengzhi_attribute['token'])
        # 洗点：把 cor 挪 1 点到 speed，总和不变
        snap = self.g.progression.snapshot()
        attrs = [snap['cor'] + 2, snap['mag'], snap['strength'], snap['speed']]
        payload = b''.join(number(value) for value in (*attrs, token))
        result = zengzhi.receive(self.g, 1470, LoginReader(payload))
        self.assertTrue(result)
        after = self.g.progression.snapshot()
        self.assertEqual((after['cor'], after['mag'], after['strength'], after['speed']), tuple(attrs))
        self.assertEqual(after['points'], snap['points'] - 2)
        self.assertIsNone(self.g.zengzhi_attribute)

    def test_reset_point_rejects_extra_points(self):
        zengzhi.open_attribute(self.g, 4775)
        snap = self.g.progression.snapshot()
        token = self.g.zengzhi_attribute['token']
        payload = b''.join(number(value) for value in (snap['cor'] + 5, snap['mag'],
                                                        snap['strength'], snap['speed'], token))
        with self.assertRaises(ValueError):
            zengzhi.receive(self.g, 1470, LoginReader(payload))

    def _last_dialog_actions(self):
        return [action.get('op') for action in self.g.dialog_actions]

    def _confirm_dialog(self, op):
        reply = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op=op))
        reader = body(reply)
        chats = [dict(chat_msg=reader.string().decode('gb18030'), speaker=reader.integer())
                 for _ in range(reader.take(1)[0])]
        options = [reader.string().decode('gb18030') for _ in range(reader.take(1)[0])]
        reader.integer(); reader.integer()
        reader.finish()
        self.assertEqual(options, ['确定', '取消'])
        self.assertEqual(len(self.g.dialog_actions), 2)
        return chats[0]['chat_msg']

    def test_attribute_confirm_dialog_resets_points_directly(self):
        self.g.progression.allocate([2, 1, 0, 1])
        before = self.g.progression.snapshot()
        text = self._confirm_dialog('attribute')
        self.assertIn('人物属性点', text)
        self.assertIn('确定要现在重置点数', text)
        result = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='attribute_confirm'))
        self.assertTrue(result)
        after = self.g.progression.snapshot()
        level = before['level']
        self.assertEqual((after['cor'], after['mag'], after['strength'], after['speed']),
                         (level, level, level, level))
        self.assertEqual(after['points'], before['points'] + 4)

    def test_resistance_confirm_dialog_clears_resistance_points(self):
        cid = self.g.progression.cid
        with self.g.progression.transaction() as db:
            db.execute('INSERT INTO cultivation_state(character_id,earned_points) VALUES(?,30) '
                       'ON CONFLICT(character_id) DO UPDATE SET earned_points=30', (cid,))
            db.execute('INSERT INTO resistance_points VALUES(?,?,?)',
                       (cid, 'FirePoint', 12))
            db.execute('INSERT INTO resistance_points VALUES(?,?,?)',
                       (cid, 'PoisonPoint', 8))
        text = self._confirm_dialog('resistance')
        self.assertIn('转生修正点', text)
        result = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='resistance_confirm'))
        self.assertTrue(result)
        with self.g.progression.transaction(write=False) as db:
            left = db.execute('SELECT count(*) FROM resistance_points WHERE character_id=?',
                              (cid,)).fetchone()[0]
        self.assertEqual(left, 0)
        self.assertIn('ResistPoint', b''.join(result).decode('gb18030', 'ignore'))

    def test_guardian_pick_confirm_dialog_resets_guardian_attrs(self):
        sid = self.g.summons.claim_starter()
        self.g.summons.allocate(sid, [2, 1, 0, 1])
        before = self.g.summons.get(sid)
        zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='guardian'))
        self.assertIn('guardian_pick', self._last_dialog_actions())
        # 选守护后弹确认框（guardian_pick 需要 summon 参数）
        reply = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='guardian_pick', summon=sid))
        reader = body(reply)
        chats = [dict(chat_msg=reader.string().decode('gb18030'), speaker=reader.integer())
                 for _ in range(reader.take(1)[0])]
        options = [reader.string().decode('gb18030') for _ in range(reader.take(1)[0])]
        reader.integer(); reader.integer()
        reader.finish()
        self.assertEqual(options, ['确定', '取消'])
        self.assertIn('守护属性点', chats[0]['chat_msg'])
        self.assertEqual(self._last_dialog_actions(), ['guardian_confirm', 'cancel'])
        result = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='guardian_confirm',
                                                    summon=sid))
        self.assertTrue(result)
        after = self.g.summons.get(sid)
        level = after['level']
        self.assertEqual((after['cor'], after['mag'], after['strength'], after['speed']),
                         (level, level, level, level))
        self.assertEqual(after['points'], before['points'] + 4)

    def test_rename_input_and_reply(self):
        zengzhi.rename_start(self.g, 4775)
        token = self.g.zengzhi_rename['token']
        payload = bytes([1]) + string_field('新的名字') + number(token)
        result = zengzhi.receive(self.g, 1033, LoginReader(payload))
        self.assertTrue(result)
        row = self._character_row()
        self.assertEqual(row['name'], '新的名字')
        self.assertIsNone(self.g.zengzhi_rename)

    def test_rename_rejects_duplicate(self):
        self.characters.create('hero1', '已经有人', 702)
        zengzhi.rename_start(self.g, 4775)
        token = self.g.zengzhi_rename['token']
        payload = bytes([1]) + string_field('已经有人') + number(token)
        with self.assertRaises(ValueError):
            zengzhi.receive(self.g, 1033, LoginReader(payload))

    def test_change_role_panel_and_answer(self):
        packets = zengzhi.open_change_role(self.g, 4775)
        panel = packets[0] if mid(packets[0]) == zengzhi.CHANGE_ROLE_PANEL else packets[1]
        reader = body(panel)
        token, reason = reader.integer(), reader.integer()
        reader.finish()
        self.assertEqual(reason, 3)
        self.assertEqual(token, self.g.zengzhi_role['token'])
        # 原生提交格式：s_change_role_answer(session_id, _role_id)，两个 number。
        # 选另一个角色：204（宓罗，race 2，sex 2）
        payload = number(token) + number(204)
        result = zengzhi.receive(self.g, 1357, LoginReader(payload))
        self.assertTrue(result)
        row = self._character_row()
        from native946_characters import ROLES
        expect = ROLES['204']
        self.assertEqual((row['role_id'], row['race'], row['sex']),
                         (204, expect['race'], expect['sex']))
        self.assertIsNone(self.g.zengzhi_role)
        # 1330 c_welcome_change_role_success 的参数是角色造型编号，不是角色 id。
        successes = [p for p in result if mid(p) == zengzhi.ROLE_SUCCESS]
        self.assertEqual(len(successes), 1)
        reader = body(successes[0])
        self.assertEqual(reader.integer(), 204)
        reader.finish()

    def test_school_change_resets_school_skills(self):
        from native946_role_growth import save, school, school_choices
        from native946_school import SCHOOL_SKILLS

        with self.g.progression.transaction() as db:
            choices = school_choices(db, self.g.progression.cid)
            self.assertTrue(choices)
            save(db, self.g.progression.cid, 'school', dict(school=choices[0]))
            skill = next(iter(SCHOOL_SKILLS))
            db.execute('INSERT INTO learned_skills(character_id,skill_id,rank) VALUES(?,?,1)',
                       (self.g.progression.cid, skill))
        target = choices[1] if len(choices) > 1 else choices[0]
        zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='school_do', school=target))
        with self.g.progression.transaction(write=False) as db:
            self.assertEqual(school(db, self.g.progression.cid), target)
            left = db.execute('SELECT count(*) FROM learned_skills WHERE character_id=? AND skill_id=?',
                              (self.g.progression.cid, skill)).fetchone()[0]
            self.assertEqual(left, 0)

    def test_guardian_menu_lists_carried_pets(self):
        self.g.summons.claim_starter()
        reply = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='guardian'))
        self.assertTrue(reply)
        self.assertTrue(any(action.get('op') == 'guardian_pick'
                            for action in self.g.dialog_actions))

    def test_ningshen_reports_missing_data(self):
        reply = zengzhi.execute(self.g, 4775, dict(kind='zengzhi', op='ningshen'))
        self.assertTrue(reply)
        text = b''.join(reply) if isinstance(reply, tuple) else reply
        self.assertIn('凝神丹'.encode('gb18030'), text)


if __name__ == '__main__':
    unittest.main()