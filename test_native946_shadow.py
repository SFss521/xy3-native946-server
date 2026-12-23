"""魔影入场回归：946 客户端里魔影必须是正式参战者（c_add_fighter 2128）。

旧 2129 c_add_lackey 创建的是 genban 跟班 NPC：
- 站位换算落在召唤者原格（与人物重叠）；
- genban NPC 没有 Fighter 方法，2157 行动包一到就
  runtime_error（init_power_ui / update_power_ui / set_is_double 均为 nil），
  魔影站着不动。

修复后：魔影走 2128 → 客户端 do_init_fighter（与守护同一套阵位/动作机制）。
站位（12-17 截图像素级验证）：ally_team=0 时敌方在左上，slot1-5=人物排（右下），
slot6-10 靠敌方（守护前排），slot11/12/13/16=人物后排再后一排（援护位，
pos14/15=(0,0) 无效）。魔影落本体身后一排：按与身后点（2*本体-本体+5）
距离取 11/12/13/16 中最近空位。
"""
import struct
import unittest

from native946_role_battle import Runtime, fighter_vitals_packet


class AlwaysProc:
    def randrange(self, *args):
        return 0

    def randint(self, low, high):
        return low

    def random(self):
        return 0


class StubGame:
    """记录 game.fighter(...) 调用参数的最小游戏对象。"""

    def __init__(self):
        self.calls = []

    def fighter(self, fid, role, name, camp, warrior_type, slot=1, level=1, *, mid=2147, **kw):
        self.calls.append(dict(fid=fid, role=role, name=name, camp=camp,
                               warrior_type=warrior_type, slot=slot, level=level, mid=mid))
        return ('fighter-packet', fid, mid)


def hero(fid=7, slot=1, camp=4):
    return dict(id=fid, owner=fid, kind='hero', camp=camp, slot=slot, type=711,
                name='铭行者', level=185, hp=5000, hpmax=5000, mp=1000, mpmax=1000,
                attack=4000, defense=0, initiative=100, role_cooldowns={},
                role_talents={}, role_buffs=[], role_shields={}, role_stacks={},
                role_dots=[], controls={})


def has_2129(out):
    for item in out:
        if isinstance(item, (bytes, bytearray)):
            # message_id = bytes([mid]) 或 b'\x00'+LE16(mid)；2129>255 走两字节形式
            if len(item) >= 3 and item[0] == 0 and struct.unpack_from('<H', item, 1)[0] == 2129:
                return True
            if len(item) >= 1 and item[0] == 2129:
                return True
    return False


class ShadowFighterEntryTests(unittest.TestCase):
    def test_shadow_enters_as_real_fighter_behind_the_summoner(self):
        game = StubGame()
        a = hero()
        runtime = Runtime({7: a}, {7: game}, 1, AlwaysProc(), {})
        runtime.shadow(a)
        sid = 930000007
        self.assertEqual(len(game.calls), 1, '只允许一次 c_add_fighter 调用')
        call = game.calls[0]
        self.assertEqual(call['fid'], sid)
        self.assertEqual(call['role'], 711, '魔影使用召唤者同造型')
        self.assertEqual(call['warrior_type'], 3, '与守护同档（3），不能落到 NPC 档')
        self.assertEqual(call['camp'], 4)
        self.assertEqual(call['slot'], 11, '召唤者 slot1 身后一排 = 援护位 11（守护的 6 在靠敌方一侧）')
        self.assertEqual(call['mid'], 2128, 'c_add_fighter，不再是 2129 c_add_lackey')
        self.assertEqual(runtime.fighters[sid]['slot'], 11)
        self.assertFalse(has_2129(runtime.out), '任何路径都不应再发 2129 跟班包')
        # 血条初始化（fighter_vitals_packet / 2148）必须跟随 fighter 包
        self.assertIn(fighter_vitals_packet(runtime.fighters[sid]), runtime.out)
        self.assertIn(sid, runtime.sent_power, 'prepare() 已把魔影纳入血量同步')

    def test_shadow_slot_skips_occupied_aux_cell(self):
        game = StubGame()
        a = hero()
        other = dict(hero(8, slot=11), id=8, kind='shadow', shadow_owner=99)
        runtime = Runtime({7: a, 8: other}, {7: game}, 1, AlwaysProc(), {})
        runtime.shadow(a)
        self.assertEqual(game.calls[0]['slot'], 13, '11 被占时取身后点次近的援护位 13')

    def test_shadow_of_slot2_lands_behind_slot2(self):
        game = StubGame()
        a = hero(7, slot=2)
        runtime = Runtime({7: a}, {7: game}, 1, AlwaysProc(), {})
        runtime.shadow(a)
        self.assertEqual(game.calls[0]['slot'], 13, 'slot2 的身后一排 = 13（按身后点距离）')


if __name__ == '__main__':
    unittest.main()
