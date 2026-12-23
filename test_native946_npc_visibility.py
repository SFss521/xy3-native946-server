"""Task-only NPCs stay hidden; town NPCs keep one stable facing."""

from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import SCHEMAS, number
from native946_game_login import NativeGameLogin, message_id
from native946_login import MessageReader
from native946_map import DIRECTIONS, load_map
from native946_npc_visibility import gated_in_scene, gated_pairs, hidden_in_scene
from native946_sessions import LEASES
from native946_world import DEFAULT_NPC_DIRECTION, world


def read_npc(payload):
    reader = MessageReader(payload[3:])
    row = {}
    for name, kind in SCHEMAS['oci_npc']:
        if kind == 'string':
            value = reader.string().decode('gb18030')
        elif kind == 'number':
            value = reader.integer()
        elif kind == 'byte':
            value = reader.take(1)[0]
        else:
            value = unpack('<H', reader.take(2))[0]
        row[name] = value
    reader.finish()
    return row


def npc_ids(packets, message):
    return [read_npc(p)['id'] for p in packets if p.startswith(message_id(message))]


def removed_ids(packets):
    prefix = message_id(1604)
    result = []
    for payload in packets:
        if payload.startswith(prefix):
            reader = MessageReader(payload[len(prefix):])
            result.append(reader.integer())
            reader.finish()
    return result


class GatedTargetTests(unittest.TestCase):
    def test_sanjie_and_lotus_targets_are_the_task_only_npcs(self):
        pairs = gated_pairs()
        self.assertIn((2001, 4125), pairs)          # 河朔第一剑客周威
        self.assertIn((2003, 2150), pairs)          # 李天佑
        self.assertIn((2220, 4551), pairs)          # 巡山妖
        # 三界令 service NPCs next to the task giver stay residents.
        for npc_id in (4101, 4102, 5500, 4198):
            self.assertNotIn((2001, npc_id), pairs)

    def test_scene_lookup_only_returns_that_scene(self):
        self.assertEqual(len(gated_in_scene(2001)), 10)
        self.assertEqual(gated_in_scene(2002), frozenset())
        self.assertTrue(gated_in_scene(2256).issubset(gated_in_scene(2256)))

    def test_only_the_named_target_stays_visible(self):
        hidden = hidden_in_scene(2001, [{'scene': 2001, 'npc': 4125}])
        self.assertNotIn(4125, hidden)
        self.assertIn(4126, hidden)
        self.assertEqual(len(hidden_in_scene(2001, [])), 10)
        # Rows from another scene must not unlock this one.
        self.assertIn(4125, hidden_in_scene(2001, [{'scene': 2003, 'npc': 4125}]))

    def test_formation_member_follows_its_task_target(self):
        # 四绝阵队长剑绝李无锋被任务点名时，同阵的刀绝陈昂一起出现。
        hidden = hidden_in_scene(2001, [{'scene': 2001, 'npc': 4129}])
        self.assertNotIn(4129, hidden)
        self.assertNotIn(4130, hidden)
        # 其它任务不会连带显示陈昂。
        self.assertIn(4130, hidden_in_scene(2001, [{'scene': 2001, 'npc': 4125}]))
        self.assertIn(4130, hidden_in_scene(2001, []))


class FacingTests(unittest.TestCase):
    def test_standalone_server_table_overrides_native_dir(self):
        # Java npctable.dir=3 must pass through ManimgAttribute.dirtiao() -> 5
        # before it reaches the 1589 packet. Sending the raw 3 renders wrong.
        self.assertEqual(world().directions(2001)[4102], 5)     # 宋寒
        self.assertEqual(world().directions(2001)[4101], 5)     # 吕毅
        self.assertEqual(world().directions(2001)[5500], 5)     # 吕风

    def test_facing_table_is_loaded_for_many_scenes(self):
        from native946_world import NPC_FACINGS
        self.assertGreater(len(NPC_FACINGS), 50)
        self.assertGreater(sum(len(v) for v in NPC_FACINGS.values()), 1000)

    def test_npcs_absent_from_the_table_fall_back_to_default(self):
        catalog = world()
        # 羽浩 is not in the standalone npctable match; native default stands.
        self.assertEqual(read_npc(catalog.npc_packet(2001, 4536))['dir'], DEFAULT_NPC_DIRECTION)

    def test_facing_is_stable_across_repeated_packets(self):
        first = world().npc_packet(2001, 4102)
        self.assertEqual(first, world().npc_packet(2001, 4102))
        self.assertEqual(read_npc(first)['dir'], 5)

    def test_head_ani_is_published_as_player_ani(self):
        # The 946 renderer only draws the manual head icon from oci_npc.player_ani.
        catalog = world()
        checked = 0
        for sid, rows in catalog.npcs.items():
            for nid in rows:
                row = catalog.npc(sid, nid)
                expected = max(0, int(row.get('head_ani', -1)))
                self.assertEqual(read_npc(catalog.npc_packet(sid, nid))['player_ani'], expected,
                                 f'head_ani mismatch at {sid}/{nid}')
                checked += 1
        self.assertGreater(checked, 4000)


class HiddenTargetSceneTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'town.sqlite3'
        LocalAccounts(self.path).register({'username': 'town_owner', 'password': '123456789'})
        self.characters = Characters(self.path)
        row = self.characters.create('town_owner', '城镇测试', 702)
        self.login = NativeGameLogin(321, None, number, None, self.characters)
        self.login.username = 'town_owner'
        self.addCleanup(lambda: LEASES.release_port(self.path, 321))
        self.login.receive(message_id(915) + number(row['id']))
        self.game = self.login.gameplay

    def place(self, sid, point):
        c = self.game.character
        revision = self.characters.change_scene(c['owner'], c['id'], c['map_id'], sid, *point,
                                                c.get('position_revision', 0))
        c.update(map_id=sid, x=point[0], y=point[1], position_revision=revision)
        self.game.grid = load_map(sid)
        self.game._arrival_guard = None
        self.game._last_transition = None
        self.game._world_bucket = None
        self.game._world_visible = set()

    def test_task_target_is_sent_only_while_the_task_names_it(self):
        npc = world().npc(2001, 4125)
        self.place(2001, (npc['x'] // 20, npc['y'] // 20 + 1))

        self.assertNotIn(4125, npc_ids(self.game.sync_static_npcs(force=True), 1589))
        self.assertNotIn(4125, self.game._world_visible)

        self.game.hidden_quest_npcs = lambda sid: frozenset()
        added = npc_ids(self.game.sync_static_npcs(), 1589)
        self.assertIn(4125, added)
        sent = read_npc(next(p for p in self.game.sync_static_npcs(force=True)
                             if p.startswith(message_id(1589)) and read_npc(p)['id'] == 4125))
        self.assertEqual(sent['dir'], world().directions(2001).get(4125, DEFAULT_NPC_DIRECTION))

        self.game.hidden_quest_npcs = lambda sid: frozenset({4125})
        removed = self.game.sync_static_npcs()
        self.assertIn(4125, removed_ids(removed))
        self.assertNotIn(4125, self.game._world_visible)

    def test_hidden_target_closes_its_dialog(self):
        npc = world().npc(2001, 4126)
        self.place(2001, (npc['x'] // 20, npc['y'] // 20 + 1))
        self.game.hidden_quest_npcs = lambda sid: frozenset()
        self.game.sync_static_npcs(force=True)
        self.game.dialog_npc = 4126
        self.game.dialog_open = True
        self.game.hidden_quest_npcs = lambda sid: frozenset({4126})
        self.assertIn(1183, [p[0] if p[0] else int.from_bytes(p[1:3], 'little')
                             for p in self.game.sync_static_npcs()])


if __name__ == '__main__':
    unittest.main()
