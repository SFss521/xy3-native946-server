"""Client wiring for the 3rd and 4th Five-Realms breakthroughs.

2014-09-10 五蕴化境公告的突破表：
  叁境界 天机可研习至 220 级    -> c_open_jgs_panel(854) 第八段 jing_flag_jgs
  肆境界 开放 4 级的人物修抗   -> s_hero_skill_list(699) 第十段 jing_flag_resis
两条都只由客户端的一个 jing_flag 控制，等级/上限仍由服务端给值。
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_codec import SCHEMAS
from native946_game_login import message_id
from native946_login import MessageReader
from native946_progression import Progression
from native946_role_arts import JGS_GRADE_CAP, JGS_GRADE_CAP_JING, jgs_grade_cap, jgs_point_cap, tianji, tianji_panel
from native946_role_growth import save as save_state
from native946_hero_resistance import JING_STAGE, records as resistance_records


def read_record(reader, schema):
    fields = {}
    for name, kind in SCHEMAS[schema]:
        fields[name] = reader.string().decode('gb18030') if kind == 'string' else reader.integer()
    return fields


class JingBreakthroughTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'game.sqlite3'
        LocalAccounts(self.path).register({'username': 'jing946', 'password': '123456789'})
        self.characters = Characters(self.path)
        self.character = self.characters.create('jing946', '化境突破', 702)
        self.p = Progression(self.path, 'jing946', self.character['id'])

    def set_jing(self, level):
        with self.p.transaction() as db:
            save_state(db, self.p.cid, 'jing', dict(level=level, exp=0))

    def resistance_flags(self):
        reply = next(value for value in self.p.skill_packets() if value.startswith(message_id(699)))
        reader = MessageReader(reply[3:])
        reader.integer()
        for _ in range(reader.take(1)[0]): read_record(reader, 'fly_stunt_info')
        for _ in range(reader.take(1)[0]): read_record(reader, 'hero_skill_info')
        for _ in range(3):
            reader.integer()
            for _ in range(reader.take(1)[0]): read_record(reader, 'resistant')
        flags = (reader.integer(), reader.integer())
        reader.finish()
        return flags

    def master_fourth(self):
        with self.p.transaction(write=False) as db:
            snapshot = self.p._snapshot(db)
            return resistance_records(db, self.p.cid, snapshot)[1][3]

    def test_fourth_stage_unlocks_resistance_flag(self):
        self.assertEqual(JING_STAGE, 4)
        self.assertEqual(self.resistance_flags(), (0, 0))
        self.set_jing(3)
        self.assertEqual(self.resistance_flags()[0], 0)
        self.set_jing(4)
        self.assertEqual(self.resistance_flags()[0], 1)

    def test_fourth_master_resistance_needs_fourth_stage(self):
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_hero_resist_groups VALUES(?,1,2)', (self.p.cid,))
            for skill in (2001, 2002, 2003):
                db.execute('INSERT INTO native_hero_resist_levels VALUES(?,1,?,10)', (self.p.cid, skill))
        row = self.master_fourth()
        self.assertEqual((row['Pos'], row['Enable']), (4, 0))
        self.assertIn('肆境界', row['Desc'])
        self.set_jing(4)
        row = self.master_fourth()
        self.assertEqual(row['Enable'], 1)
        self.assertNotIn('肆境界', row['Desc'])

    def test_tianji_grade_cap_follows_third_stage(self):
        self.assertEqual((JGS_GRADE_CAP, JGS_GRADE_CAP_JING), (200, 220))
        self.assertEqual((jgs_grade_cap(0), jgs_point_cap(0)), (200, 3980))
        self.assertEqual((jgs_grade_cap(2), jgs_point_cap(2)), (200, 3980))
        self.assertEqual((jgs_grade_cap(3), jgs_point_cap(3)), (220, 4380))

    def tianji_fields(self, jing, total=0):
        with self.p.transaction(write=False) as db:
            s = tianji(db, self.p.cid)
        s = dict(s, total=[total] + [0] * 5)
        raw = tianji_panel(s, jing)
        reader = MessageReader(raw[3:])
        for _ in range(6): reader.integer()
        amounts = (reader.integer(), reader.integer(), reader.integer())
        read_record(reader, 'jgs_exp_info')
        reader.string()
        reader.integer()
        flags = (reader.integer(), reader.integer())
        reader.finish()
        return amounts, flags

    def test_tianji_panel_sends_jing_flag_and_capped_grade(self):
        amounts, flags = self.tianji_fields(0)
        self.assertEqual(amounts, (0, 1, 0))
        self.assertEqual(flags[0], 0)
        amounts, flags = self.tianji_fields(3, total=3980)
        self.assertEqual(amounts[1], 200)
        self.assertEqual(flags[0], 1)
        _, flags = self.tianji_fields(2, total=3980)
        self.assertEqual(flags[0], 0)


if __name__ == '__main__':
    unittest.main()
