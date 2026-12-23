"""商会总管章嘉：真服对话形态 + 坐骑/灵兽面板发包。"""
import unittest

from native946_codec import number
from native946_login import MessageReader
from native946_world import world
import test_native946_npcs as fixtures


def mid(p): return int.from_bytes(p[1:3], 'little') if p[0] == 0 else p[0]


def menu(p):
    r = MessageReader(p[3:]); chat = []
    for _ in range(r.take(1)[0]):
        chat.append((r.string().decode('gb18030'), r.integer()))
    options = [r.string().decode('gb18030') for _ in range(r.take(1)[0])]
    session, close = r.integer(), r.integer(); r.finish()
    return chat, options, session, close


CHIEF = (2001, 1153)
GREETING = '我是管理商会的总管，有什么事情需要我帮忙吗？'
OPTIONS = ['我要来买点东西', '我想申请开店', '我只是路过']


class MerchantChiefTests(unittest.TestCase):
    setUp = fixtures.NpcGameplayTests.setUp
    approach = fixtures.NpcGameplayTests.approach

    def send(self, kind, *args):
        return self.game.receive(kind, MessageReader(b''.join(number(a) for a in args)))

    def choose(self, nid, choice):
        return self.game.receive(1032, MessageReader(bytes([choice]) + number(nid)))

    def test_chief_is_chang_an_merchant_chief_npc(self):
        npc = world().npc(*CHIEF)
        self.assertEqual((npc['name'], npc['title']), ('章嘉', '商会总管'))

    def test_chief_dialogue_matches_retail_form(self):
        """真服商会总管：一句话 + 买东西/申请开店/只是路过三项。"""
        self.approach(*CHIEF)
        chat, options, session, close = menu(self.send(1034, CHIEF[1]))
        self.assertEqual(chat, [(GREETING, CHIEF[1])])
        self.assertEqual(options, OPTIONS)
        self.assertEqual(session, CHIEF[1])
        self.assertEqual(close, 1)

    def test_buy_entry_opens_trade_panel(self):
        """「我要来买点东西」先发 1812 商铺列表，客户端据此打开原生商会交易平台。"""
        self.approach(*CHIEF)
        self.send(1034, CHIEF[1])
        replies = self.choose(CHIEF[1], OPTIONS.index('我要来买点东西') + 1)
        self.assertEqual([mid(p) for p in replies], [1183, 1812])

    def test_mount_panel_packets_stay_available_outside_chief_menu(self):
        """坐骑面板发码保留（2280 列表 + 2265 两字段），但不再挂在商会总管菜单里。"""
        from native946_mount_beast import panel
        replies = panel(self.game, 'mount')
        self.assertEqual([mid(p) for p in replies], [1183, 2280, 2265])
        listing = MessageReader(replies[1][3:])
        owned = [listing.integer() for _ in range(listing.take(1)[0])]
        index = listing.integer()
        self.assertTrue(all(type(row) is int for row in owned))
        self.assertTrue(index == 0 or index in owned)
        show = MessageReader(replies[2][3:])
        self.assertEqual((show.integer(), show.integer()), (1, index))

    def test_beast_panel_packets_stay_available_outside_chief_menu(self):
        from native946_mount_beast import panel
        replies = panel(self.game, 'beast')
        self.assertEqual([mid(p) for p in replies], [1183, 2280, 2265, 2261])
        reader = MessageReader(replies[-1][3:])
        mount, direction = reader.integer(), reader.integer()
        self.assertTrue(0 <= mount)
        self.assertEqual(direction, 1)

    def test_beast_page_answers_for_mount_without_bichu_stunt_mount(self):
        """没有避水金睛兽时，灵兽页仍返回 2261，而不是报「请先取得避水金睛兽」。"""
        self.approach(*CHIEF)
        reply = self.send(2294, 19, 1, -1)
        ids = reply if isinstance(reply, tuple) else (reply,)
        self.assertEqual([mid(p) for p in ids], [2261])
        reader = MessageReader(reply[3:])
        mount, direction = reader.integer(), reader.integer()
        self.assertEqual((mount, direction), (19, 1))

    def test_mount_info_answers_without_bichu_stunt_mount(self):
        """打开坐骑窗口时客户端取坐骑信息（2293），无避水金睛兽也要回 2260 而不是报错。"""
        self.approach(*CHIEF)
        reply = self.send(2293, 19)
        ids = reply if isinstance(reply, tuple) else (reply,)
        self.assertEqual([mid(p) for p in ids], [2260])
        reader = MessageReader(reply[3:])
        mount, riding = reader.integer(), reader.integer()
        self.assertEqual((mount, riding), (19, 0))


if __name__ == '__main__':
    unittest.main()