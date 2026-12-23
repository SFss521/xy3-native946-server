"""凝神丹孔位原生资源与 MixPillStr 字符表的回归。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name('.tmp_tools')))

import native946_ningshen_icons as icons


class PathHashTests(unittest.TestCase):
    def test_ascii_paths_match_reference_hash(self):
        from wdfhash import hash_path
        for path in ('emote/001.tcp', 'emote/906.tcp', 'item40/5215.tcp'):
            self.assertEqual(icons.path_hash(path), hash_path(path), path)


class DigitTableTests(unittest.TestCase):
    def test_digit_table_matches_client_chunk(self):
        # 0x0110EE1D 常量表：'0'→906、'1'→905 … '9'→897。
        self.assertEqual(icons.DIGIT_ICONS['0'], 906)
        self.assertEqual(icons.DIGIT_ICONS['1'], 905)
        self.assertEqual(icons.DIGIT_ICONS['9'], 897)
        self.assertEqual(sorted(icons.DIGIT_ICONS.values()), list(range(897, 907)))


class NativeResourceTests(unittest.TestCase):
    def test_icons_and_effects_resolve_in_native_volume(self):
        found = icons.verify_ui_icons()
        for icon in icons.ICON_IDS:
            self.assertEqual(found['emote/%d.tcp' % icon], 'ui.wd2')
        for path in icons.EFFECT_PATHS:
            self.assertEqual(found[path], 'ui.wd2')

    def test_icon_frames_are_13_square(self):
        archive_list = icons.open_volumes()
        for icon in (897, 900, 904, 905, 906):
            _, blob = icons.find_resource('emote/%d.tcp' % icon, archive_list)
            frame = next(f for f in icons._decode_sp(blob)['frames'] if f)
            self.assertEqual((frame[1], frame[2]), (13, 13), icon)

    def test_ui_wdf_stays_native(self):
        # 孔位图标只来自 ui.wd2 卷；ui.wdf 保持官方原样，不再写入补丁美术。
        volume = icons.Volume(icons.ROOT / 'resource' / 'ui.wdf')
        for icon in icons.ICON_IDS:
            self.assertIsNone(volume.read('emote/%d.tcp' % icon), icon)


if __name__ == '__main__':
    unittest.main()
