"""长安任务接引小童王翼（2001/4192）走原生传送菜单与原生传送包。"""
import unittest

from native946_codec import number
from native946_game_login import message_id
from native946_login import MessageReader
from native946_map import load_map
from native946_world import world
import test_native946_npcs as fixtures
from test_native946_npcs import read_npc


def mid(p): return int.from_bytes(p[1:3], 'little') if p[0] == 0 else p[0]


def menu(p):
    r = MessageReader(p[3:]); chat = []
    for _ in range(r.take(1)[0]):
        chat.append((r.string().decode('gb18030'), r.integer()))
    options = [r.string().decode('gb18030') for _ in range(r.take(1)[0])]
    session, close = r.integer(), r.integer(); r.finish()
    return chat, options, session, close


ROUTES = [
    (2008, 2005, (308, 149), '天姥(坐骑培养任务)'),
    (2027, 2018, (381, 207), '垂云叟'),
    (2089, 3444, (34, 26), '陆任颐(任务链)'),
    (2001, 1052, (233, 187), '赵妈(夫妻任务)'),
    (2001, 1056, (258, 175), '无花(购买“金兰花种”)'),
    (2028, 1699, (66, 24), '灵吉菩萨(领取法宝)'),
    (2236, 5473, (78, 16), '小菩提(领取菩提札记)'),
    (2221, 4544, (80, 57), '精细鬼（领取莲花洞任务）'),
]


class WangYiTransportTests(unittest.TestCase):
    setUp = fixtures.NpcGameplayTests.setUp
    approach = fixtures.NpcGameplayTests.approach

    def send(self, kind, *args):
        return self.game.receive(kind, MessageReader(b''.join(number(a) for a in args)))

    def choose(self, nid, choice):
        return self.game.receive(1032, MessageReader(bytes([choice]) + number(nid)))

    def stored(self):
        return self.characters.list(self.game.character['owner'])[0]

    def test_world_data_has_eight_native_routes_for_wang_yi(self):
        rows = world().available_transports(2001, 4192, self.game.character)
        self.assertEqual([r['trans_index'] for r in rows], list(range(1, 9)))
        labels = [world().transport_label(r) for r in rows]
        self.assertEqual(labels, [label for *_, label in ROUTES])
        for row, (scene, npc, arrival, _label) in zip(rows, ROUTES, strict=True):
            with self.subTest(index=row['trans_index']):
                self.assertEqual((row['to'], row['to_npc'], tuple(row['arrival'])),
                                 (scene, npc, arrival))
                self.assertTrue(load_map(scene).walkable(*arrival))
        # desc 写「陆任颐(任务链)」，world 数据里同名 NPC 为「陆仁颐」，按坐标与称号对应。
        self.assertEqual(world().npc(2089, 3444)['title'], '长信镖头')

    def test_wang_yi_is_visible_as_scene_object_in_changan(self):
        self.approach(2001, 4192)
        rows = [read_npc(payload) for payload in self.game.scene_objects()
                if payload.startswith(message_id(1589))]
        mine = next((r for r in rows if r['id'] == 4192), None)
        self.assertIsNotNone(mine)
        self.assertEqual((mine['x'], mine['y']), (5480, 520))
        self.assertEqual((mine['name'], mine['title']), ('王翼', '任务接引小童'))

    def test_click_wang_yi_opens_native_transport_menu_with_eight_options(self):
        self.approach(2001, 4192)
        chat, options, session, close = menu(self.send(1034, 4192))
        self.assertEqual(chat, [('请选择要前往的地方：', 4192)])
        self.assertEqual(options, [label for *_, label in ROUTES])
        self.assertNotIn('#R', str(options))
        self.assertEqual((session, close), (4192, 1))
        self.assertEqual(self.game.dialog_actions, list(range(1, 9)))

    def test_every_option_lands_on_its_native_destination(self):
        for choice, (scene, npc, arrival, label) in enumerate(ROUTES, 1):
            with self.subTest(option=label):
                self.approach(2001, 4192)
                self.send(1034, 4192)
                replies = self.choose(4192, choice)
                self.assertEqual([mid(p) for p in replies[:2]],
                                 [1183, 1606 if scene == 2001 else 1597])
                saved = self.stored()
                self.assertEqual((saved['map_id'], saved['x'], saved['y']), (scene, *arrival))
                self.assertTrue(self.game.grid.walkable(*arrival))
                self.assertIsNone(self.send(1645, 4192, choice))

    def test_out_of_range_choice_keeps_player_in_place(self):
        self.approach(2001, 4192)
        self.send(1034, 4192)
        before = dict(self.stored())
        reply = self.choose(4192, 9)
        replies = reply if isinstance(reply, tuple) else (reply,)
        # 原生拒绝帧是 98（选项不可用），不是对话提示；玩家位置不变。
        self.assertEqual([mid(p) for p in replies], [98])
        self.assertEqual(self.stored(), before)


if __name__ == '__main__':
    unittest.main()