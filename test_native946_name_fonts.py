"""战斗名牌配色：0 转玩家绿、怪物/守护黄。

背景（三次实测）：客户端的战斗单位一律按 `HERO_{转生档}_{品阶}` 从字体表取色，
不按单位类别换 `NPC_`/`SUMMON_` 前缀。所以 0 转玩家和 0 档怪物共用同一把键，
只改 `HERO_0_0` 只能一起变色。12-13 试过借「转生 2 + 品阶 3」，截图取色是
30EEFF（= HERO_2_0），说明非玩家单位的品阶只会落 0/1/2，挪不动；最终改成借
第 3 转档（服务端 rebirth 上限 2，玩家走不到），把 HERO_3_0 染成黄色。
"""
import re
from pathlib import Path
import unittest

from native946_client_stage import patch_font_colors
from native946_gameplay import (FIGHTER_TYPES, NON_PLAYER_NAME_GRADE,
                                NON_PLAYER_NAME_TIER, NativeGameplay)
from native946_login import MessageReader

ROOT = Path(__file__).resolve().parent
CONFIGS = ROOT / 'client-946' / 'resource' / 'configs.wdf'
FONT_CHUNK_OFFSET = 0x60645D
HEX6 = re.compile(rb'[0-9A-Fa-f]{6}')


class _NoRow:
    def execute(self, *args):
        return self

    def fetchone(self):
        return None


class _Transaction:
    def __enter__(self):
        return _NoRow()

    def __exit__(self, *exc):
        return False


class _Progression:
    def transaction(self, write=False):
        return _Transaction()


def _game():
    game = object.__new__(NativeGameplay)
    game.character = {'id': 1}
    game.progression = _Progression()
    return game


def _fighter_fields(warrior_type):
    encoded = _game().fighter(901000, 2007, '擂台稻草人', 3, warrior_type)
    reader = MessageReader(encoded[3:])
    head = [reader.integer() for _ in range(3)]
    name = reader.string()
    tail = [reader.integer() for _ in range(3)]
    reader.take(6)                      # 武器/外观字节 + 三色
    stats = [reader.integer() for _ in range(6)]   # 11..16
    reader.take(1)                      # 光环（byte）
    rest = [reader.integer() for _ in range(6)]    # 18..23
    reader.finish()
    return head, name, tail, stats, rest


class NameFontTierTests(unittest.TestCase):
    def test_enemies_and_guardians_use_the_player_unreachable_tier(self):
        for warrior_type in (2, 3):
            with self.subTest(warrior_type=warrior_type):
                _, name, tail, stats, _ = _fighter_fields(warrior_type)
                self.assertEqual(name, '擂台稻草人'.encode('gb18030'))
                camp, slot, tier = tail
                self.assertEqual(camp, 3)
                self.assertEqual(slot, 1)
                # 第 7 位是名牌档位，第 16 位是品阶（0 起的 14~16 是 fly/feng/jing）。
                self.assertEqual(tier, NON_PLAYER_NAME_TIER)
                self.assertEqual(stats[4], NON_PLAYER_NAME_GRADE)
                self.assertEqual((stats[3], stats[5]), (0, 0))

    def test_tier_is_the_rebirth_players_cannot_reach(self):
        # 玩家转生上限是 2（native946_neidan 的 0<=rebirth<=2），第 3 档空着。
        # 品阶对非玩家单位无效，必须留 0，否则会被客户端折算回 0 档的颜色。
        self.assertEqual(NON_PLAYER_NAME_TIER, 3)
        self.assertEqual(NON_PLAYER_NAME_GRADE, 0)
        self.assertEqual(FIGHTER_TYPES[6], 'number')
        self.assertEqual(FIGHTER_TYPES[15], 'number')


@unittest.skipUnless(CONFIGS.exists(), '本机没有 946 客户端资源')
class NameFontTableTests(unittest.TestCase):
    def _colors(self, blob):
        from native946_battle_ui import archive_rows

        _, _, rows = archive_rows(blob)
        offset, size = next((row[1], row[2]) for row in rows if row[1] == FONT_CHUNK_OFFSET)
        raw = blob[offset:offset + size]
        mask = raw[0] ^ 0x1B
        text = bytes(value ^ mask for value in raw)
        colors = {}
        for key in (b'HERO_0_0', b'HERO_1_0', b'HERO_2_2', b'HERO_2_3', b'HERO_3_0', b'NPC_0_0'):
            hit = text.find(key + b'\x00')
            found = HEX6.search(text, hit + len(key), hit + len(key) + 24) if hit >= 0 else None
            colors[key] = found.group(0) if found else None
        return colors

    def test_zero_rebirth_is_green_and_the_dummy_tier_is_yellow(self):
        blob = CONFIGS.read_bytes()
        patched = patch_font_colors(blob)
        colors = self._colors(patched)
        self.assertEqual(colors[b'HERO_0_0'], b'00FF00', '0 转玩家名牌应为绿色')
        self.assertEqual(colors[b'HERO_3_0'], b'FFFF00', '怪物/守护用的第 3 转档应为黄色')
        # 玩家其它档位保持原色，不能被顺带改掉。
        self.assertEqual(colors[b'HERO_1_0'], b'FF9933')
        self.assertEqual(colors[b'HERO_2_2'], b'c30dff')
        self.assertEqual(colors[b'HERO_2_3'], b'ff1388', '2 转化境不该被染黄')
        # 等长替换：不动归档与块长度。
        self.assertEqual(len(patched), len(blob))
        # 幂等：再跑一次不再变化。
        self.assertEqual(patch_font_colors(patched), patched)


if __name__ == '__main__':
    unittest.main()
