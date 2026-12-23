"""好友私聊（s_private_chat 111 / c_private_chat 94 / c_public_chat 95）回归。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number
from native946_gameplay import NativeGameplay
from native946_login import MessageReader, string_field
from native946_friend_chat import pending_packets


class FriendChatTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(self.path)
        self.characters = Characters(self.path)
        self.games = []
        for i in range(2):
            owner = 'chat' + str(i)
            accounts.register(dict(username=owner, password='fixture-password'))
            char = self.characters.create(owner, '好友聊天' + str(i), 702)
            game = NativeGameplay(char, self.characters, lambda: ())
            game.source_port = 30000 + i
            self.games.append(game)
        self.a, self.b = self.games
        from native946_friend_chat import schema
        with self.a.progression.transaction() as db:
            schema(db)

    def call(self, game, kind, *args, tail=b''):
        result = game.receive(kind, MessageReader(b''.join(number(n) for n in args) + tail))
        return result if isinstance(result, tuple) else (result,) if result is not None else ()

    def say(self, game, target, text, *, channel=1, links='{}'):
        # 客户端 for_caller.s_private_chat(channel, target_id, msg, item_links)
        tail = string_field(text) + string_field(links)
        return self.call(game, 111, channel, target, tail=tail)

    @staticmethod
    def mid(pkt):
        return int.from_bytes(pkt[1:3], 'little') if pkt[0] == 0 else pkt[0]

    def inbox(self, game):
        return [self.mid(pkt) for pkt in game._party_inbox]

    def record(self, target):
        with self.a.progression.transaction(write=False) as db:
            return db.execute('SELECT sender_id,target_id,text,links,delivered FROM native_friend_chat '
                              'WHERE target_id=? ORDER BY id', (target,)).fetchall()

    def test_online_friend_receives_private_chat_line(self):
        replies = self.say(self.a, self.b.character['id'], '你好')
        # 客户端聊天面板按 c_private_chat(94) 的 target_id 归档会话。
        self.assertEqual(self.inbox(self.b), [94])
        rows = self.record(self.b.character['id'])
        self.assertEqual([(r['sender_id'], r['text'], r['delivered']) for r in rows],
                         [(self.a.character['id'], '你好', 1)])
        # 客户端不本地回显，服务端把同一行回给发言者。
        self.assertEqual([self.mid(pkt) for pkt in replies], [94])
        pkt = MessageReader(replies[0][1:])
        self.assertEqual(pkt.integer(), 1)  # PRIVATE_CHANNEL
        self.assertEqual(pkt.integer(), self.a.character['id'])
        pkt.string()  # 发送者名字
        self.assertEqual(pkt.integer(), self.b.character['id'])
        pkt.string()  # 目标名字
        self.assertEqual(pkt.string(), '你好'.encode('gb18030'))

    def test_offline_message_is_replayed_on_login(self):
        self.b._party_connected = False
        self.b.party_service.games.pop(self.b.character['id'], None)
        self.say(self.a, self.b.character['id'], '离线消息')
        rows = self.record(self.b.character['id'])
        self.assertEqual([(r['text'], r['delivered']) for r in rows], [('离线消息', 0)])
        packets = pending_packets(self.b)
        self.assertEqual([self.mid(pkt) for pkt in packets], [94])
        self.assertEqual(pending_packets(self.b), ())
        self.assertEqual([r['delivered'] for r in self.record(self.b.character['id'])], [1])

    def test_invalid_private_chat_is_rejected(self):
        # 校验失败由 gameplay 统一转成 c_sys_message(98) 提示，不写存档。
        for target, text in ((self.a.character['id'], '给自己'),
                             (self.b.character['id'] + 500, '不存在的角色'),
                             (self.b.character['id'], '   '),
                             (self.b.character['id'], 'x' * 600)):
            self.assertEqual([self.mid(pkt) for pkt in self.say(self.a, target, text)], [98])
        self.assertEqual(self.record(self.b.character['id']), [])

    def test_blocked_target_rejects_message(self):
        with self.a.progression.transaction() as db:
            db.execute('INSERT OR REPLACE INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,2)',
                       (self.b.character['id'], self.a.character['id']))
        self.assertEqual([self.mid(pkt) for pkt in self.say(self.a, self.b.character['id'], '被屏蔽')], [98])
        self.assertEqual(self.record(self.b.character['id']), [])

    @staticmethod
    def private_links(pkt):
        """c_private_chat(94) 第 7 字段 ItemLinks。"""
        reader = MessageReader(pkt[1:])
        reader.integer(); reader.integer(); reader.string()
        reader.integer(); reader.string(); reader.string()
        return reader.string()

    def test_private_chat_forwards_item_links(self):
        # 客户端插入守护/道具/武器后 s_private_chat 的 item_links 形如
        # "{['1']='s100014',}"，正文是 [链接1:名称]，必须原样透传到 94 第 7 字段。
        links = "{['1']='s100014',['2']='w200001',}"
        text = '[链接1:龙纹剑][链接2:护身符]'
        replies = self.say(self.a, self.b.character['id'], text, links=links)
        self.assertEqual([self.mid(pkt) for pkt in replies], [94])
        self.assertEqual(self.private_links(replies[0]), links.encode('gb18030'))
        incoming = list(self.b._party_inbox)
        self.assertEqual([self.mid(pkt) for pkt in incoming], [94])
        self.assertEqual(self.private_links(incoming[0]), links.encode('gb18030'))
        rows = self.record(self.b.character['id'])
        self.assertEqual([(r['text'], r['links'], r['delivered']) for r in rows],
                         [(text, links, 1)])

    def test_offline_message_replays_item_links(self):
        self.b._party_connected = False
        self.b.party_service.games.pop(self.b.character['id'], None)
        links = "{['1']='s100014',}"
        self.say(self.a, self.b.character['id'], '[链接1:龙纹剑]', links=links)
        packets = pending_packets(self.b)
        self.assertEqual([self.mid(pkt) for pkt in packets], [94])
        self.assertEqual(self.private_links(packets[0]), links.encode('gb18030'))

    def test_invalid_private_chat_links_rejected(self):
        bad_links = ('oops', '{bad', '{' + 'x' * 3000 + '}')
        for links in bad_links:
            with self.subTest(links=links[:12]):
                self.assertEqual([self.mid(pkt) for pkt in
                                  self.say(self.a, self.b.character['id'], '坏链接', links=links)], [98])
        self.assertEqual(self.record(self.b.character['id']), [])


if __name__ == '__main__':
    unittest.main()