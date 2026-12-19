"""Reference reward text and actual native MessageBox geometry regressions."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'analysis/chat-popup-display-20261202'))
from verify_layout import replay, prototype
from native946_battle_ui import archive_rows
from native946_client_stage import ARCHIVE, prepare
from native946_login import MessageReader
from native946_mount_growth import battle_notice_lines


class NoticeDisplayTests(unittest.TestCase):
    def test_unequal_native_popup_heights_never_overlap_after_animation(self):
        for heights in ((5, 1, 1), (1, 5, 1), (1, 1, 5), (6, 2, 4, 1)):
            texts = ['#r'.join([f'提示{i}'] * h) for i, h in enumerate(heights)]
            for burst in (False, True):
                with self.subTest(heights=heights, burst=burst):
                    result = replay(texts, staged=True, burst=burst)
                    self.assertEqual(result['overlaps'], [])
                    self.assertTrue(result['messages_once'])

    def test_staging_is_idempotent_and_preserves_other_archive_entries(self):
        original = ARCHIVE.read_bytes()
        updated = prepare(original)
        self.assertEqual(prepare(updated), updated)
        old_rows = {row[0]: row[1:] for row in archive_rows(original)[2]}
        new_rows = {row[0]: row[1:] for row in archive_rows(updated)[2]}
        self.assertEqual(old_rows.keys(), new_rows.keys())
        for key, (at, size, _) in old_rows.items():
            if key == 0x3aa8c131:
                continue
            new_at, new_size, _ = new_rows[key]
            self.assertEqual(original[at:at + size], updated[new_at:new_at + new_size], hex(key))
        before, after = (prototype(blob, 0x3aa8c131) for blob in (original, updated))
        for i in range(1, len(before['children'])):
            self.assertEqual(before['children'][i]['code'], after['children'][i]['code'])
            self.assertEqual(before['children'][i]['constants'], after['children'][i]['constants'])
        self.assertEqual(before['children'][0]['children'][0]['code'],
                         after['children'][0]['children'][0]['code'])

    def test_talisman_growth_is_white_attributed_and_split_by_actual_credit(self):
        award = dict(mount=11, direction=1, opened=False, experience=350, practice=3,
                     guardian_name='小龙人')
        expected = ['你的守护小龙人的汗血宝马-力量符得到了350点经验',
                    '你的守护小龙人的汗血宝马-力量符得到了3点熟练度']
        self.assertEqual(battle_notice_lines(award), expected)
        self.assertEqual(battle_notice_lines(dict(award, experience=0)), expected[1:])
        self.assertEqual(battle_notice_lines(dict(award, practice=0)), expected[:1])
        self.assertEqual(battle_notice_lines(dict(award, experience=0, practice=0)), [])
        legacy = {key: value for key, value in award.items() if key != 'guardian_name'}
        self.assertEqual(battle_notice_lines(legacy, {'name': '小龙人'}), expected)
        self.assertEqual(battle_notice_lines(award, {'name': '另一只守护'}), expected)

    def test_real_victory_formats_growth_and_logs_one_persistent_award(self):
        from test_native946_mount_growth import MountGrowthTests
        from native946_wilderness import WildBattle
        fixture = MountGrowthTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.claim_horse_talisman()
        sid = fixture.game.summons.claim_starter()
        fixture.send(2308, 11, 1, 1, sid)
        fixture.game.summons.status(sid, 1)
        game = fixture.game
        game.character['map_id'] = 2008
        enemy = dict(name='海盗', type=2624, guardian_type=2624,
                     combat_stats=dict(hpmax=1, attack=1, defense=0, initiative=0))
        battle = WildBattle(game, [game], dict(scene_name='傲来国', levels=[1, 1],
                                             fixed_roster=True, enemies=[enemy]))
        for enemy in battle.enemies():
            enemy['hp'] = 0
        with battle.atomic() as db:
            battle.settle(db, True)
        cid = game.character['id']
        award = battle.state['rewards'][cid]['mount']
        self.assertEqual((award['experience'], award['practice']), (350, 3))
        messages = battle.finish_messages(cid, True)
        texts = [MessageReader(p[1:]).string().decode('gb18030') for p in messages if p[0] == 100]
        expected = battle_notice_lines(award, game.summons.get(sid))
        self.assertTrue(any(text.endswith('#r'.join(expected)) for text in texts))
        state = fixture.read(11, 1)
        with battle.atomic() as db:
            battle.settle(db, True)
        self.assertEqual(fixture.read(11, 1), state)
        with game.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_encounter_rewards WHERE character_id=?',
                                        (cid,)).fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
