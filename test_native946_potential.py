from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import number
from native946_gameplay import NativeGameplay
from native946_login import MessageReader
from native946_potential import capacity, stored


class PotentialExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / 'characters.sqlite3'
        LocalAccounts(self.database).register({'username': 'owner946', 'password': '123456789'})
        self.characters = Characters(self.database)
        self.character = self.characters.create('owner946', '潜能测试', 702)
        self.game = NativeGameplay(self.character, self.characters, lambda: (), practice_trainer=True)

    def set_stage(self, *, level=185, rei=0, fly=0, feng=0, jing=0, experience=1000):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE characters SET level=?,experience=? WHERE id=?',
                       (level, experience, self.character['id']))
            db.execute('INSERT INTO cultivation_state(character_id,rebirth,ascension,sanctification) '
                       'VALUES(?,?,?,?) ON CONFLICT(character_id) DO UPDATE SET rebirth=excluded.rebirth,'
                       'ascension=excluded.ascension,sanctification=excluded.sanctification',
                       (self.character['id'], rei, fly, feng))
        self.character.update(level=level, experience=experience, rei=rei, fly=fly, feng=feng, jing=jing)

    def attribute(self, packets, attr_id):
        for packet in packets:
            if packet[1:3] != b'\xb7\x02':
                continue
            reader = MessageReader(packet[3:])
            values = [reader.integer(), reader.integer()]
            if values[0] == attr_id:
                return values[1]
        return None

    def test_capacity_follows_stage_and_level(self):
        self.assertEqual(capacity(dict(level=100)), 20_000_000)
        self.assertEqual(capacity(dict(level=120, rei=1)), 50_000_000)
        self.assertEqual(capacity(dict(level=140, rei=2)), 90_000_000)
        self.assertEqual(capacity(dict(level=180, fly=1)), 120_000_000)
        self.assertEqual(capacity(dict(level=185, feng=1)), 9_999_999_999)
        self.assertEqual(capacity(dict(level=185, jing=1)), 9_999_999_999)

    def test_exchange_deducts_experience_saves_potential_and_refreshes_attributes(self):
        self.set_stage(experience=1000)
        packets = self.game.receive(738, MessageReader(number(100)))
        with closing(sqlite3.connect(self.database)) as db, db:
            experience = db.execute('SELECT experience FROM characters WHERE id=?',
                                    (self.character['id'],)).fetchone()[0]
            pote = stored(db, self.character['id'])
        self.assertEqual(experience, 800)
        self.assertEqual(pote, 100)
        self.assertEqual(self.game.last_event['action'], 'hero_exchange_pote')
        self.assertEqual(self.attribute(packets, 19), 100)
        self.assertEqual(self.attribute(packets, 20), 20_000_000)
        self.assertEqual(self.attribute(packets, 11), 800)

    def test_exchange_rejects_insufficient_experience(self):
        self.set_stage(experience=100)
        self.game.receive(738, MessageReader(number(100)))
        with closing(sqlite3.connect(self.database)) as db, db:
            self.assertEqual(db.execute('SELECT experience FROM characters WHERE id=?',
                                        (self.character['id'],)).fetchone()[0], 100)
            self.assertEqual(stored(db, self.character['id']), 0)
        self.assertEqual(self.game.last_event['action'], 'action_rejected')

    def test_exchange_rejects_amount_over_stage_cap(self):
        self.set_stage(level=100, experience=1000)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('INSERT INTO native_hero_potential(character_id,pote) VALUES(?,?)',
                       (self.character['id'], 20_000_000))
        self.game.receive(738, MessageReader(number(1)))
        with closing(sqlite3.connect(self.database)) as db, db:
            self.assertEqual(db.execute('SELECT experience FROM characters WHERE id=?',
                                        (self.character['id'],)).fetchone()[0], 1000)
            self.assertEqual(stored(db, self.character['id']), 20_000_000)
        self.assertEqual(self.game.last_event['reason'], '本次兑换超过当前阶段潜能上限。')


if __name__ == '__main__':
    unittest.main()
