# -*- coding: utf-8 -*-
"""队伍面板：派遣的助战守护应作为成员卡显示在站位 2~5。"""
import unittest

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_gameplay import NativeGameplay
from native946_login import MessageReader as LoginReader
from native946_party import service
from native946_storage import transaction
from tempfile import TemporaryDirectory
from pathlib import Path


def mid(p):
    return int.from_bytes(p[1:3], 'little') if p[0] == 0 else p[0]


class PartyHelpMembersTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'fixture.sqlite3'
        accounts = LocalAccounts(path)
        self.characters = Characters(path)
        accounts.register(dict(username='hero1', password='fixture-password'))
        char = self.characters.create('hero1', '助战队长', 702)
        self.g = NativeGameplay(char, self.characters, lambda: ())
        self.svc = self.g.party_service
        # 单人也要有队伍记录，view() 才会走正常发包分支
        with transaction(path, write=True) as db:
            db.execute('INSERT INTO native_teams(id,leader_id,lineup,cure_flag,direct_ids) VALUES(1,?,0,0,\'[]\')',
                       (char['id'],))
            db.execute('INSERT INTO native_team_members VALUES(?,1,1,0)', (char['id'],))

    def _add_pets(self, count):
        """造出 count 只守护并派遣到助战位 2..count+1。"""
        p = self.g.progression
        ids = []
        with p.transaction() as db:
            base = db.execute('SELECT * FROM summons LIMIT 1').fetchone()
            if base is None:
                self.g.summons.claim_starter()
                base = db.execute('SELECT * FROM summons LIMIT 1').fetchone()
            saved = dict(base)
        for i in range(count):
            row = dict(saved); row.pop('id', None)
            row.update(grant_key='fixture:help%d' % i, name='助战%d' % i, fight=0, show=0)
            with p.transaction() as db:
                cols = ','.join(row)
                sid = db.execute('INSERT INTO summons(' + cols + ') VALUES(' +
                                 ','.join('?' for _ in row) + ')', tuple(row.values())).lastrowid
                db.execute('INSERT INTO native_summon_help VALUES(?,?,?)',
                           (self.g.character['id'], 2 + i, sid))
            ids.append(sid)
        return ids

    def _view_records(self):
        packets = self.svc.view(self.g)
        roster = next(p for p in packets if mid(p) == 3228)
        body = LoginReader(roster[3:])
        body.integer()                       # selected lineup
        body.take(1)                         # known-lineup string length
        # 成员数组：数量字节 + 每条 team_player_info 组装；这里只验证发包结构里
        # 含 5 个 id，用字节出现次数近似判断（守护 id 是唯一大数）。
        return roster

    def test_help_guards_are_placed_on_team_slots_2_to_5(self):
        ids = self._add_pets(4)
        rec = self.svc.help_member_record(
            dict(id=self.g.character['id'], name='x', role_id=311, race=3,
                 appearance={}, level=1, position=1, away=0),
            dict(id=ids[0], type=3334, name='助战0', level=21, direction=2,
                 rebirth=0, ascension=0, sanctification=0), 2)
        self.assertEqual(rec['position'], 2)
        # 守护在 HUD 头像条上不出图（原生如此），icon 就是造型 id，
        # 队伍卡的「icon>=1000」分支照旧按造型画。
        self.assertEqual(rec['icon'], 3334)
        self.assertEqual(rec['show_icon'], 3334)
        self.assertEqual(rec['name'], '助战0')
        self.assertEqual(rec['level'], 21)
        # 守护卡必须带 type=3，客户端才会走「种族-方向」+「N转N级」分支，
        # 否则按玩家口径显示「未设置-无门派 / 壹境拾天」。
        from native946_growth import species
        self.assertEqual(rec['type'], 3)
        self.assertEqual(rec['race'], species(3334)['race'])
        self.assertEqual(rec['school'], 2)
        self.assertEqual(rec['jing'], 0)
        # 字段齐全：客户端 team_player_info 需要的字段守护记录都要有
        native_fields = set('server_id rei is_weapon2 return_state fly autocure_validity '
                            'icon cloak_id feng jing color2 autotask_validity name position '
                            'server_name weapon_color autoheal_validity race suit_id '
                            'charm_shoulder type level id showid hat_id color1 weapon_idx '
                            'charm_nimbus color3 show_icon school team_frame charm_head '
                            'speed_validity'.split())
        self.assertTrue(native_fields.issubset(set(rec)),
                        '守护卡缺字段: %s' % sorted(native_fields - set(rec)))

    def test_view_packet_contains_help_guards(self):
        ids = self._add_pets(4)
        roster = self._view_records()
        # 3228 包里应带上 4 个守护 id（以 number 编码出现）
        from native946_codec import number
        raw = roster
        for sid in ids:
            self.assertIn(number(sid), raw, '队伍面板缺少助战守护 id=%d' % sid)

    def test_team_desc_excludes_help_guards(self):
        """2029 team_desc 只放真实队伍成员，助战守护一条都不能有。

        客户端 dlg_hud_team 对每条 desc 都无条件建「头像框00.tcp」再拼
        photo/40x40/<icon>.jpg，desc 有几条就画几格，没有任何字段能关掉
        某一格的框。原生头像条只有组队玩家（有头像有框），助战守护不在
        上面；把助战塞进 desc 就会出现「有框没脸」。队伍面板的助战卡读的是
        3228 team_player_info，不依赖 desc，所以这里必须为空。
        """
        ids = self._add_pets(4)
        packets = self.svc.view(self.g)
        desc = next(p for p in packets if mid(p) == 2029)
        from native946_codec import number
        for sid in ids:
            self.assertNotIn(number(sid), desc, '头像条不该出现助战守护 id=%d' % sid)
        # 补充：3228 仍然要带助战，队伍面板才有卡片。
        roster = next(p for p in packets if mid(p) == 3228)
        for sid in ids:
            self.assertIn(number(sid), roster, '队伍面板缺少助战守护 id=%d' % sid)

    def test_help_guard_name_colour_uses_jing_steps(self):
        """助战卡的昵称颜色和「封圣185级柒境陆天」都由 jing 决定。

        jing=0 时客户端 get_name_font 返回粉色（和守护面板的紫色不同框），
        get_jing_str 也画不出「柒境陆天」——所以这里必须发化境天数。
        """
        rec = self.svc.help_member_record(
            dict(id=self.g.character['id'], name='x', role_id=311, race=3,
                 appearance={}, level=1, position=1, away=0),
            dict(id=901, type=3334, name='助战', level=185, direction=2,
                 rebirth=3, ascension=0, sanctification=1, jing_steps=66), 2)
        self.assertEqual(rec['jing'], 66)
        self.assertEqual(rec['rei'], 3)
        self.assertEqual(rec['feng'], 1)
        self.assertEqual(rec['level'], 185)

    def test_help_guard_has_no_portrait_on_hud(self):
        """守护在 HUD 头像条上不出图：icon 保持造型 id，不去借别人的脸。

        客户端 HUD 拿 icon 拼 ``photo/40x40/<icon>.jpg``，40x40 资源里只有
        人物与战斗 NPC、没有守护造型（3xxx），所以拼出来就是空——这是原生
        表现。若把 icon 换成某张 NPC 头像，头像条会冒出别的脸，属于伪造。
        """
        rec = self.svc.help_member_record(
            dict(id=self.g.character['id'], name='x', role_id=311, race=3,
                 appearance={}, level=1, position=1, away=0),
            dict(id=903, type=3355, show_type=3355, name='境·霸王', level=1,
                 direction=2, rebirth=0, ascension=0, sanctification=0), 3)
        self.assertEqual(rec['icon'], 3355)
        self.assertEqual(rec['show_icon'], 3355)

    def test_help_guard_icon_follows_show_type(self):
        """戴化形饰品时 icon 跟着 show_type 走（和队伍卡的造型一致）。"""
        rec = self.svc.help_member_record(
            dict(id=self.g.character['id'], name='x', role_id=311, race=3,
                 appearance={}, level=1, position=1, away=0),
            dict(id=902, type=3334, show_type=3401, name='助战', level=1,
                 direction=2, rebirth=0, ascension=0, sanctification=0), 3)
        self.assertEqual(rec['icon'], 3401)
        self.assertEqual(rec['show_icon'], 3401)

    def test_character_team_desc_icon_uses_current_portrait(self):
        """2029 team_desc.icon 用人物当前头像（show_icon），不是 role_id。

        之前这里发的是 role_id：玩家换过头像后，小头像条还画基础脸，
        就是「人物头像不同步」的原因。守护没有当前头像，show_icon 即造型 id。
        """
        cid = self.g.character['id']
        role = int(self.g.character['role_id'])
        # 当前头像必须是本角色可选的头像之一（ROLE_PORTRAITS）。
        from native946_mall_portraits import ROLE_PORTRAITS
        icon = ROLE_PORTRAITS[role][2]
        with transaction(self.g.progression.database, write=True) as db:
            for key in ('portrait:%d' % icon, 'portrait_current'):
                db.execute('INSERT INTO cosmetic_features(character_id,key,value,expires) '
                           'VALUES(?,?,?,0)', (cid, key, icon))
        record = self.svc.member_record(dict(character_id=cid, position=1, away=0))
        self.assertEqual(record['icon'], role)         # 队伍卡造型仍按 role_id
        self.assertEqual(record['show_icon'], icon)    # 小头像条用当前头像
        packets = self.svc.view(self.g)
        desc = next(p for p in packets if mid(p) == 2029)
        from native946_codec import number
        self.assertIn(number(icon), desc, 'team_desc 没带当前头像编号')

    def test_character_portrait_frame_reaches_team_desc(self):
        """人物面板换过的头像框要出现在 2029 team_desc.icon_frame。

        team_player_info 没有 icon_frame 字段（客户端读 2029 那份），所以队伍卡
        的小头像外框只能靠 team_desc 带过去。
        """
        cid = self.g.character['id']
        with transaction(self.g.progression.database, write=True) as db:
            for key, value in (('iconframe:12', 12), ('iconframe_current', 12)):
                db.execute('INSERT INTO cosmetic_features(character_id,key,value,expires) '
                           'VALUES(?,?,?,0)', (cid, key, value))
        packets = self.svc.view(self.g)
        desc = next(p for p in packets if mid(p) == 2029)
        from native946_codec import number
        # team_desc 的记录体第一项就是 icon_frame，所以「数组计数 1 + 框号」紧跟着包头。
        self.assertIn(b'\x01' + number(12), desc, 'team_desc 没带人物头像框')
        record = self.svc.member_record(dict(character_id=cid, position=1, away=0))
        self.assertEqual(record['icon_frame'], 12)

    def test_view_pushes_help_list_with_team_panel(self):
        """队伍面板必须带着助战名单（3554）。

        客户端 dlg_team_list_3 点守护卡时用 SUMMON_D.get_help_pos(mem.id) 判断
        这张卡在不在助战位，而它只由 c_summon_help_list 填充。名单以前只在派遣/
        召回后回一次，重登后缓存为空：点空位能进助战页，点已派遣的守护形象没
        反应；助战位占满时整页就进不去了。这里断言队伍面板同时推名单。
        """
        import native946_summon_help as M
        ids = self._add_pets(4)
        packets = self.svc.view(self.g)
        mids = [mid(p) for p in packets]
        self.assertIn(M.LIST_MID, mids, '队伍面板没有携带助战名单')
        roster = next(p for p in packets if mid(p) == M.LIST_MID)
        self.assertEqual(roster[0], 0, '3554 是双字节消息号，包头应为 0x00')
        body = LoginReader(roster[3:])
        count = body.take(1)[0]
        self.assertEqual(count, 4, '助战名单条数与派遣数量不符')
        pairs = [(body.integer(), body.integer()) for _ in range(count)]
        body.finish()
        self.assertEqual(pairs, [(2, ids[0]), (3, ids[1]), (4, ids[2]), (5, ids[3])])

    def test_no_team_view_still_pushes_help_list(self):
        """没有队伍的空队伍回包也要带助战名单。

        助战位属于角色本人、与队伍无关：解散/离队后名单不能丢，否则客户端
        缓存被清掉，再进队伍点守护形象又会没反应。
        """
        import native946_summon_help as M
        ids = self._add_pets(1)
        with transaction(self.g.progression.database, write=True) as db:
            db.execute('DELETE FROM native_team_members')
            db.execute('DELETE FROM native_teams')
        packets = self.svc.view(self.g)
        roster = next(p for p in packets if mid(p) == M.LIST_MID)
        body = LoginReader(roster[3:])
        self.assertEqual(body.take(1)[0], 1)
        self.assertEqual((body.integer(), body.integer()), (2, ids[0]))
        body.finish()


if __name__ == '__main__':
    unittest.main()
