# -*- coding: utf-8 -*-
"""对话弹窗立绘：1025 的 chat.speaker 必须跟随当前对话 NPC。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_gameplay import NativeGameplay
from native946_login import MessageReader as LoginReader


def mid(packet):
    return int.from_bytes(packet[1:3], 'little') if packet[0] == 0 else packet[0]


def chats_of(packet):
    reader = LoginReader(packet[3:])
    rows = [dict(chat_msg=reader.string().decode('gb18030'), speaker=reader.integer())
            for _ in range(reader.take(1)[0])]
    options = [reader.string().decode('gb18030') for _ in range(reader.take(1)[0])]
    callback, flag = reader.integer(), reader.integer()
    reader.finish()
    return rows, options, callback, flag


class NpcPortraitTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(path)
        self.characters = Characters(path)
        accounts.register(dict(username='hero1', password='fixture-password'))
        self.g = NativeGameplay(self.characters.create('hero1', '神武尊神', 702), self.characters,
                                lambda: ())

    def test_npc_menu_speaker_follows_npc_id(self):
        # 皇城外车夫全海 4002 / 三界令任务使宋寒 4102 / 袁天罡 1201
        for nid in (4002, 4102, 1201):
            reply = self.g.menu('请选择要前往的地方：', ('离开',), nid)
            chats, _, callback, _ = chats_of(reply)
            self.assertEqual(chats[0]['speaker'], nid, 'npc_id=%d 没带 speaker' % nid)
            self.assertEqual(callback, nid)

    def test_default_menu_reuses_dialog_npc_for_speaker(self):
        self.g.menu('第一句', ('继续',), 4002)
        reply = self.g.menu('第二句', ('继续',))          # 不传 npc_id：沿用当前对话 NPC
        chats, _, callback, _ = chats_of(reply)
        self.assertEqual(callback, 4002)
        self.assertEqual(chats[0]['speaker'], 4002)

    def test_player_self_dialogue_has_no_portrait(self):
        cid = self.g.character['id']
        reply = self.g.menu('本人开口', ('确定',), cid)
        packet = reply[-1] if isinstance(reply, tuple) else reply
        chats, _, callback, _ = chats_of(packet)
        self.assertEqual(callback, cid)
        self.assertEqual(chats[0]['speaker'], 0)

    def test_explicit_narration_keeps_speaker_zero(self):
        reply = self.g.menu('旁白', ('确定',), 4002, speaker=0)
        chats, _, _, _ = chats_of(reply)
        self.assertEqual(chats[0]['speaker'], 0)

    def test_zengzhi_menu_carries_portrait(self):
        import native946_zengzhi as zengzhi
        reply = zengzhi.menu(self.g, dict(scene_id=2001, npc_id=4775, name='曾知',
                                         title='云游仙人', npc_type=5))
        chats, options, callback, _ = chats_of(reply)
        self.assertEqual(chats[0]['speaker'], 4775)
        self.assertEqual(callback, 4775)
        self.assertIn('我要极品靓号', options)


if __name__ == '__main__':
    unittest.main()