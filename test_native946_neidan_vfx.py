"""内丹触发特效 — 原生 2156 光效映射测试（客户端逆向对齐）。"""
import unittest

from native946_codec import packet
from native946_neidan_vfx import (
    RESOURCE_ID, C_N_PLAY_FIGHTER_EFFECT, effect_resource, vfx_packet,
)
from native946_neidan_legacy import KINDS


class NeidanVfxTests(unittest.TestCase):
    def test_every_legacy_kind_has_native_vfx_resource(self):
        """17 种旧内丹都必须映射到原生 INFO_NEIDAN_RESOURCE_ID 资源号。"""
        self.assertEqual(set(KINDS), set(RESOURCE_ID))
        for kind in KINDS:
            for rebirth in range(4):
                with self.subTest(kind=kind, rebirth=rebirth):
                    resource = effect_resource(kind, rebirth)
                    self.assertIsNotNone(resource)
                    self.assertTrue(1300 <= resource <= 1320)

    def test_four_series_have_distinct_vfx(self):
        """四个内丹系列各有独立光效（附法/法术/浩然隔山/牺牲）。"""
        samples = {211: effect_resource(211, 0), 221: effect_resource(221, 0),
                   231: effect_resource(231, 0), 201: effect_resource(201, 0)}
        self.assertEqual(len(set(samples.values())), 4, samples)

    def test_vfx_changes_with_rebirth_stage(self):
        """光效按内丹转生阶段变化（原生每转生一次换一种造型）。"""
        stages = [effect_resource(235, r) for r in range(4)]
        self.assertEqual(stages, [1304, 1305, 1306, 1315])
        self.assertEqual(len(set(stages)), 4)

    def test_vfx_packet_wire_format(self):
        """2156 c_play_fighter_effect(fighter_id, effect) 线格式。"""
        expected = packet(2156, ['number', 'number'], [7, 1304])
        self.assertEqual(vfx_packet(7, 231, 0), expected)
        self.assertEqual(C_N_PLAY_FIGHTER_EFFECT, 2156)

    def test_unknown_kind_returns_none(self):
        self.assertIsNone(effect_resource(999, 0))
        self.assertIsNone(vfx_packet(7, 999, 0))


if __name__ == '__main__':
    unittest.main()
