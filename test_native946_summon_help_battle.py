# -*- coding: utf-8 -*-
"""守护助战：派遣记录 -> 战斗单位 -> 回合指令 的离线单元测试。"""
import unittest
from contextlib import contextmanager

import native946_summon_help as M


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None


class _DB:
    def __init__(self, rows, summon_ids=()):
        self.rows = rows
        self.summon_ids = set(summon_ids)

    def execute(self, sql, params=()):
        if 'FROM native_summon_help' in sql:
            return _Rows(dict(slot=s, summon_id=i) for s, i in self.rows)
        if 'FROM summons' in sql:
            return _Rows(dict(id=s) for s in self.summon_ids if s == params[-1])
        raise AssertionError(sql)


class _Progress:
    def __init__(self, rows, summon_ids=(), cid=7):
        self.rows = rows
        self.summon_ids = summon_ids
        self.cid = cid

    @contextmanager
    def transaction(self, write=True):
        yield _DB(self.rows, self.summon_ids)


class _Summons:
    def __init__(self, pets):
        self.pets = pets

    def get(self, sid):
        return self.pets.get(sid)


class _Game:
    def __init__(self, cid, rows, pets):
        self.character = dict(id=cid, name='测试')
        self.progression = _Progress(rows, tuple(pets))
        self.summons = _Summons(pets)


class _Battle:
    def __init__(self, games):
        self.games = {g.character['id']: g for g in games}
        self.state = dict(fighters={}, round=1)
        self.state['fighters'][100] = dict(id=100, kind='enemy', camp=3, hp=50, hpmax=50, removed=False)


PET = dict(id=9001, type=3101, name='小狐妖', hp=200, hpmax=200, mp=100, mpmax=100,
           initiative=10, honesty=80, level=60)


class SummonHelpBattleTest(unittest.TestCase):
    def test_dispatch_joins_battle_as_ally_companion(self):
        game = _Game(7, [(2, 9001)], {9001: dict(PET)})
        battle = _Battle([game])
        added = M.battle_attach(battle)
        self.assertEqual(len(added), 1)
        fighter = added[0]
        self.assertIn(fighter['id'], battle.state['fighters'])
        self.assertEqual(fighter['kind'], 'companion')
        self.assertEqual(fighter['camp'], 4)
        self.assertEqual(fighter['owner'], 7)
        self.assertEqual(fighter['help_slot'], 2)
        # 助战就是补位的队员：战斗 slot 与队伍面板一致，落在 2~5。
        # 客户端 do_init_fighter 只把这几个位当己方队员列；发 7~10 会被塞进
        # 守护区、四只挤在中场，正是「助战站位错误」的原因。
        self.assertEqual(fighter['slot'], 2)
        # 助战守护不能占用玩家操作位
        self.assertNotIn(fighter['id'], battle.state.get('participants', {}))

    def test_no_dispatch_no_fighter(self):
        game = _Game(7, [], {})
        battle = _Battle([game])
        self.assertEqual(M.battle_attach(battle), [])

    def test_four_helpers_take_the_four_member_slots(self):
        """4 只助战必须落在 2/3/4/5 四个不同位上，和队伍面板一致。"""
        pets = {sid: dict(PET, id=sid, name='助战%d' % sid) for sid in (9001, 9002, 9003, 9004)}
        game = _Game(7, [(2, 9001), (3, 9002), (4, 9003), (5, 9004)], pets)
        battle = _Battle([game])
        # 队长/人物占 1 号位，助战不能顶掉他
        battle.state['fighters'][500] = dict(id=500, kind='hero', camp=4, slot=1,
                                             hp=100, hpmax=100, removed=False)
        added = M.battle_attach(battle)
        self.assertEqual([f['slot'] for f in sorted(added, key=lambda f: f['slot'])],
                         [2, 3, 4, 5])

    def test_helper_never_stacks_on_occupied_slot(self):
        pets = {sid: dict(PET, id=sid) for sid in (9001, 9002)}
        game = _Game(7, [(2, 9001), (3, 9002)], pets)
        battle = _Battle([game])
        battle.state['fighters'][501] = dict(id=501, kind='hero', camp=4, slot=2,
                                             hp=100, hpmax=100, removed=False)
        added = M.battle_attach(battle)
        slots = sorted(f['slot'] for f in added)
        self.assertEqual(slots, [3, 4])

    def test_fainted_pet_is_skipped(self):
        pet = dict(PET, hp=0)
        game = _Game(7, [(3, 9001)], {9001: pet})
        self.assertEqual(M.battle_attach(_Battle([game])), [])

    def test_liangyi_battle_opts_out(self):
        game = _Game(7, [(2, 9001)], {9001: dict(PET)})
        battle = _Battle([game])
        battle.help_summons_disabled = True
        self.assertEqual(M.battle_attach(battle), [])

    def test_orders_fall_back_to_plain_attack(self):
        game = _Game(7, [(2, 9001)], {9001: dict(PET)})
        battle = _Battle([game])
        fighter = M.battle_attach(battle)[0]
        fighter['mp'] = 0
        orders = M.companion_orders(battle, fighter)
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]['kind'], 'attack')
        self.assertEqual(orders[0]['target'], 100)
        self.assertNotIn('skill_id', orders[0])

    def test_orders_empty_without_enemy(self):
        game = _Game(7, [(2, 9001)], {9001: dict(PET)})
        battle = _Battle([game])
        fighter = M.battle_attach(battle)[0]
        battle.state['fighters'][100]['hp'] = 0
        self.assertEqual(M.companion_orders(battle, fighter), [])

    def test_getcmds_skill_array_length_within_native_limit(self):
        # 客户端 update_summon_help_cmds 解包技能数组要求长度 1~5；空数组会
        # 触发 unpack protocol error，助战指令框打不开。
        from native946_login import MessageReader
        game = _Game(7, [], {9001: dict(PET)})
        packet = M.cmds_packet(game, _DB([], {9001}), 9001)
        reader = MessageReader(packet[3:])
        self.assertEqual(reader.integer(), 9001)          # sid
        count = reader.take(1)[0]                          # array 长度是裸字节
        self.assertTrue(1 <= count <= 5, '技能数组长度须在 1~5，实际 %d' % count)

    def test_companion_uses_guardian_warrior_type(self):
        # 助战守护入场必须按守护造型（3）发；发成 NPC/魔神（2）会导致
        # 「5 个助战只显示 2 个」的显示异常。
        self.assertEqual(M.fighter_warrior_type('companion'), 3)
        self.assertEqual(M.fighter_warrior_type('pet'), 3)
        self.assertEqual(M.fighter_warrior_type('enemy'), 2)
        self.assertEqual(M.fighter_warrior_type('hero'), 1)

    def test_spell_order_uses_guardian_skill_key(self):
        # 守护特技 id 不在人物技能表里；用 skill_id 会让 play_round 走
        # role_battle.cast() 抛「原生技能定义不存在」，整轮结算崩溃。
        pet = dict(PET, mp=1000, mpmax=1000,
                   learned_books=[{'skill': 338, 'level': 10}])
        game = _Game(7, [(2, 9001)], {9001: pet})
        battle = _Battle([game])
        fighter = M.battle_attach(battle)[0]
        orders = M.companion_orders(battle, fighter)
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]['guardian_skill'], 338)
        self.assertNotIn('skill_id', orders[0])


if __name__ == '__main__':
    unittest.main()
