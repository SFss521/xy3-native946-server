import unittest

from native946_codec import SCHEMAS
from native946_login import MessageReader
import test_native946_wilderness_party as fixtures
from test_native946_wilderness_party import mid


def payload(message):
    return message[1:] if message[0] else message[3:]


def read_record(reader, kind):
    out = {}
    for name, field_type in SCHEMAS[kind]:
        if field_type == 'string':
            out[name] = reader.string().decode('gb18030')
        elif field_type == 'byte':
            out[name] = reader.take(1)[0]
        elif field_type == 'number':
            out[name] = reader.integer()
        else:
            raise AssertionError(field_type)
    return out


class ChatLinkTests(unittest.TestCase):
    setUp = fixtures.WildernessPartyTests.setUp
    call = fixtures.WildernessPartyTests.call

    def first_item(self, game, kind=None):
        cid = game.character['id']
        with game.progression.transaction(write=False) as db:
            if kind is None:
                row = db.execute('SELECT * FROM inventory WHERE character_id=? ORDER BY id LIMIT 1', (cid,)).fetchone()
            else:
                row = db.execute('SELECT * FROM inventory WHERE character_id=? AND type=? LIMIT 1',
                                 (cid, kind)).fetchone()
        return dict(row)

    def test_new_chat_item_string_returns_tooltip_for_other_players_item(self):
        item = self.first_item(self.a)
        replies = self.call(self.b, 110, item['id'])
        self.assertEqual([mid(p) for p in replies], [92])
        r = MessageReader(payload(replies[0]))
        info = read_record(r, 'item_info')
        self.assertEqual((info['id'], info['amount'], info['type']), (item['id'], item['amount'], item['type']))
        self.assertTrue(info['name'])
        self.assertTrue(r.string())
        self.assertEqual(r.integer(), 0)
        self.assertGreaterEqual(r.integer(), 0)
        self.assertEqual(r.take(1)[0], 0)
        self.assertEqual(r.string(), b'')
        self.assertEqual(r.integer(), -1)
        carve = read_record(r, 'carve_info')
        self.assertEqual(set(carve), {'level_num', 'eff', 'ctype', 'cname', 'content', 'ctime'})
        r.finish()

    def test_legacy_chat_item_string_returns_six_field_reply(self):
        item = self.first_item(self.b)
        replies = self.call(self.a, 107, item['id'])
        self.assertEqual([mid(p) for p in replies], [89])
        r = MessageReader(payload(replies[0]))
        info = read_record(r, 'item_info')
        self.assertEqual(info['id'], item['id'])
        self.assertTrue(r.string())
        self.assertEqual(r.integer(), 0)
        self.assertGreaterEqual(r.integer(), 0)
        self.assertEqual(r.integer(), -1)
        carve = read_record(r, 'carve_info')
        self.assertIn('ctype', carve)
        r.finish()

    def test_missing_item_link_returns_notice(self):
        replies = self.call(self.a, 110, 99999999)
        self.assertEqual([mid(p) for p in replies], [98])

    def test_guardian_link_can_be_viewed_by_another_player(self):
        sid = self.a.summons.claim_starter()
        mine = self.call(self.a, 727, sid)
        other = self.call(self.b, 727, sid)
        self.assertEqual([mid(p) for p in other], [684])
        self.assertEqual(other, mine)

    def test_guardian_link_from_offline_owner_can_be_viewed(self):
        # 归属角色不在线时按 characters.owner 新建只读 Progression，
        # 不能再依赖 native946_chat_links 的新增导出（热更旧进程可能没有）。
        sid = self.b.summons.claim_starter()
        mine = self.call(self.b, 727, sid)
        self.svc.detach(self.b.character['id'])
        other = self.call(self.a, 727, sid)
        self.assertEqual([mid(p) for p in other], [684])
        self.assertEqual(other, mine)


if __name__ == '__main__':
    unittest.main()
