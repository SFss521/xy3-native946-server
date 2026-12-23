"""商会交易平台（物品商铺）：1812 列表打开面板，1845 开货架，1841 刷柜台，1839 购买。"""
import unittest

from native946_afei_society import CHAMBER
from native946_codec import number
from native946_inventory_features import give
from native946_login import MessageReader
from native946_map import load_map
from native946_world import world
import test_native946_daily_content as base
from test_native946_npc_services import menu, mid


def shelf_rows(payload):
    """解析 1819：shop、柜台号、price_item 数组。"""
    reader = MessageReader(payload[3:])
    shop, counter = reader.integer(), reader.integer()
    rows = []
    for _ in range(reader.take(1)[0]):
        listing, kind, amount, price = (reader.integer() for _ in range(4))
        rows.append(dict(listing=listing, kind=kind, amount=amount, price=price))
    return shop, counter, rows


class ShopTradeTests(unittest.TestCase):
    setUp = base.DailyContentTests.setUp
    call = base.DailyContentTests.call
    position = base.DailyContentTests.position
    buff = base.DailyContentTests.buff

    def near(self, game, scene, nid):
        npc = world().npc(scene, nid)
        self.position(game, scene, *load_map(scene).nearest_walkable(npc['x'] // 20, npc['y'] // 20))

    def send(self, game, kind, *args):
        return game.receive(kind, MessageReader(b''.join(number(a) for a in args)))

    def choose(self, game, nid, choice):
        reply = game.receive(1032, MessageReader(bytes([choice]) + number(nid)))
        return reply if isinstance(reply, tuple) else (reply,) if reply else ()

    def label(self, game, nid, prefix, *, replies=None):
        if replies is None:
            replies = self.call(game, 1034, nid)
        options = menu(next(p for p in replies if mid(p) == 1025))[1]
        return next(i for i, s in enumerate(options, 1) if s.startswith(prefix))

    def open_shop(self, game):
        """章嘉处开一间物品商铺（50 级、1 现金）。"""
        nid = CHAMBER[1]
        self.near(game, *CHAMBER)
        self.buff(game)
        with game.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=gold+1000 WHERE id=?', (game.progression.cid,))
        replies = self.call(game, 1034, nid)
        shop = self.choose(game, nid, self.label(game, nid, '我想申请开店', replies=replies))
        self.choose(game, nid, self.label(game, nid, '开设物品商铺', replies=shop))

    def stock(self, game, kind):
        nid = CHAMBER[1]
        with game.progression.transaction() as db:
            give(db, game.progression, kind, 2)
        replies = self.call(game, 1034, nid)
        shop = self.choose(game, nid, self.label(game, nid, '我想申请开店', replies=replies))
        bag = self.choose(game, nid, self.label(game, nid, '选择背包物品', replies=shop))
        option = next(i for i, action in enumerate(game.dialog_actions, 1)
                      if action.get('item') == self.item_id(game, kind))
        pricing = self.choose(game, nid, option)
        self.choose(game, nid, self.label(game, nid, '100现金', replies=pricing))

    def item_id(self, game, kind):
        with game.progression.transaction(write=False) as db:
            return db.execute('SELECT id FROM inventory WHERE character_id=? AND type=? ORDER BY id',
                              (game.progression.cid, kind)).fetchone()[0]

    def test_buy_entry_opens_shop_list(self):
        """点「我要来买点东西」：先 1812 商铺列表，客户端据此打开原生面板。"""
        nid = CHAMBER[1]
        self.near(self.a, *CHAMBER)
        replies = self.choose(self.a, nid, self.label(self.a, nid, '我要来买点东西'))
        self.assertEqual([mid(p) for p in replies], [1183, 1812])
        self.assertTrue(all(isinstance(p, bytes) and p for p in replies),
                        '回包必须是扁平 bytes，嵌套元组会让服务端编码抛错并断线')
        reader = MessageReader(replies[1][3:])
        npc, _zero, shop_type = reader.integer(), reader.integer(), reader.integer()
        page, maximum = reader.integer(), reader.integer()
        self.assertEqual((npc, shop_type, page), (nid, 1, 1))
        self.assertGreaterEqual(maximum, 1)

    def test_catalog_request_returns_item_shop_list(self):
        nid = CHAMBER[1]
        self.open_shop(self.b)
        self.stock(self.b, 6106)
        self.near(self.a, *CHAMBER)
        self.choose(self.a, nid, self.label(self.a, nid, '我要来买点东西'))
        reply = self.send(self.a, 1849, 1, 1)
        self.assertEqual(mid(reply), 1812)
        reader = MessageReader(reply[3:])
        reader.integer()
        reader.integer()
        reader.integer()
        reader.integer()
        reader.integer()
        self.assertGreaterEqual(reader.take(1)[0], 0)  # 分页记录数（本机可为 0）

    def test_choose_shop_returns_header_and_shelf(self):
        nid = CHAMBER[1]
        self.open_shop(self.b)
        self.stock(self.b, 6106)
        self.near(self.a, *CHAMBER)
        self.choose(self.a, nid, self.label(self.a, nid, '我要来买点东西'))
        replies = self.send(self.a, 1845, self.b.progression.cid, 0)
        self.assertEqual([mid(p) for p in replies], [1810, 1819])
        self.assertTrue(all(isinstance(p, bytes) and p for p in replies),
                        '回包必须是扁平 bytes，嵌套元组会让服务端编码抛错并断线')
        shop, counter, rows = shelf_rows(replies[1])
        self.assertEqual((shop, counter), (self.b.progression.cid, 1))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 6106)

    def test_buy_through_trade_panel_moves_item_and_cash(self):
        nid = CHAMBER[1]
        self.open_shop(self.b)
        self.stock(self.b, 6106)
        self.near(self.a, *CHAMBER)
        with self.a.progression.transaction() as db:
            db.execute('UPDATE characters SET gold=1000 WHERE id=?', (self.a.progression.cid,))
        self.choose(self.a, nid, self.label(self.a, nid, '我要来买点东西'))
        self.send(self.a, 1845, self.b.progression.cid, 0)
        shelf = self.send(self.a, 1841, self.b.progression.cid, 1)
        self.assertEqual(mid(shelf), 1819)
        shop, _counter, rows = shelf_rows(shelf)
        row = rows[0]
        replies = self.send(self.a, 1839, shop, row['listing'], row['amount'], row['price'])
        self.assertIn(1819, [mid(p) for p in replies])
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?',
                                        (self.a.progression.cid,)).fetchone()[0], 900)
            self.assertEqual(db.execute('SELECT coalesce(sum(amount),0) FROM inventory '
                                        'WHERE character_id=? AND type=?',
                                        (self.a.progression.cid, row['kind'])).fetchone()[0], row['amount'])


if __name__ == '__main__':
    unittest.main()