# -*- coding: utf-8 -*-
"""三界令·七档全链路端到端验证（真实 NativeGameplay + 临时账号库，不碰线上库）。

流程：长安宋寒旁建角色（120级、临时队伍）→ world_npc_look(4102) 取首层五项 →
点「好吧，我愿意接受大唐的任务」→ 核对七档列表 → 选「破除邪阵」接取 →
核实任务落库（目标=洞渊蛟/造型=蛟龙）→ 传送到火焰山点枯木阵 →
对话出现「任务： [破除邪阵]」→ 点任务进战斗 → 核对敌方阵容。

运行：python -B -X utf8 verify_sanjie_live.py
"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from native946_sqlite_runtime import bootstrap

bootstrap(strict=True)

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_gameplay import NativeGameplay
from native946_login import MessageReader
from native946_world import world

PASS = FAIL = 0


def ok(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS  ' + name)
    else:
        FAIL += 1
        print('FAIL  ' + name + ('  :: ' + str(extra) if extra else ''))


def tap(game, option, npc_id):
    """按客户端上行格式提交对话选项（1032）。"""
    return game._receive(1032, MessageReader(bytes([option, 4]) + npc_id.to_bytes(2, 'little')))


def text_of(reply):
    raw = reply if isinstance(reply, bytes) else b''.join(x for x in reply if isinstance(x, bytes))
    return raw.decode('gb18030', 'ignore')


temp = TemporaryDirectory(prefix='sanjie-live-', ignore_cleanup_errors=True)
path = Path(temp.name) / 'fixture.sqlite3'
try:
    LocalAccounts(path).register(dict(username='sjlive', password='sjlive123'))
    characters = Characters(path)
    created = characters.create('sjlive', '三界验收', 702)
    cid = created['id']
    with characters.connect() as db:
        db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2001, 606, 57, cid))
    # 先上线一次，让 progression/队伍等表按需建好，再写等级与临时队伍
    character = characters.enter('sjlive', cid)
    game = NativeGameplay(character, characters, lambda *args: ())
    game.progression.snapshot()
    with characters.connect() as db:
        db.execute('UPDATE characters SET level=? WHERE id=?', (120, cid))
        db.execute('INSERT INTO native_teams(leader_id) VALUES(?)', (cid,))
        team_id = db.execute('SELECT id FROM native_teams WHERE leader_id=?', (cid,)).fetchone()[0]
        db.execute('INSERT INTO native_team_members(character_id,team_id,position) VALUES(?,?,0)', (cid, team_id))
        db.execute('DELETE FROM native_sanjie_branch_progress WHERE character_id=?', (cid,))
    character = characters.enter('sjlive', cid)
    game = NativeGameplay(character, characters, lambda *args: ())

    print('\n===== [L] 宋寒对话 → 七档 → 接取 =====')
    first = text_of(game.world_npc_look(4102))
    ok('L1 宋寒首层五项对话', len(game.dialog_actions) >= 5
       and game.dialog_actions[0]['op'] == 'sanjie_tiers', game.dialog_actions)
    ok('L1b 对话正文是唐王任命的任务发布使', '我是唐王任命的大唐任务发布使' in first, first[:80])
    tiers_text = text_of(tap(game, 1, 4102))  # 好吧，我愿意接受大唐的任务
    ok('L2 二级菜单标题「选择任务：」且列出七档',
       '选择任务：' in tiers_text and len(game.dialog_actions) == 8, len(game.dialog_actions))
    branches = [a.get('branch') for a in game.dialog_actions if a.get('op') == 'accept']
    ok('L3 七档齐全按流程表顺序', branches == list(range(7)), branches)
    staged = tap(game, 7, 4102)               # 第七档：破除邪阵
    with characters.connect() as db:
        row = db.execute("SELECT q.id,q.branch,q.scene,q.npc,q.name,q.shape,m.ring FROM native_npc_quests q "
                         "JOIN native_npc_quest_members m ON m.task_id=q.id "
                         "WHERE q.kind='sanjie' AND m.state='active'").fetchone()
    ok('L4 任务落库到第一场（洞渊蛟@火焰山）',
       row is not None and (row['branch'], row['scene'], row['npc'], row['name'], row['shape'], row['ring'])
       == (6, 2256, 6025, '洞渊蛟', 2030, 1), row and tuple(row))
    accept_text = text_of(staged or ())
    ok('L5 领取提示带档位与场次',
       '破除邪阵' in accept_text and '第1/5场' in accept_text, accept_text[-120:])
    with characters.connect() as db:
        held = db.execute('SELECT COALESCE(SUM(amount),0) FROM inventory '
                          'WHERE character_id=? AND type=6902 AND page=8', (cid,)).fetchone()[0]
        slots = db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=6902',
                           (cid,)).fetchone()[0]
    # 【流程表·道具门槛】破除邪阵使用道具触发：接取时按 5 场发 5 把五行剑
    ok('L6 接取破除邪阵发 5 把五行剑（每场 1 把，各占一格）',
       int(held) == 5 and int(slots) == 5, (held, slots))

    print('\n===== [M] 火焰山点枯木阵 =====')
    with characters.connect() as db:
        db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2256, 143, 62, cid))
    character = characters.enter('sjlive', cid)
    game = NativeGameplay(character, characters, lambda *args: ())
    look = text_of(game.world_npc_look(6025))
    ok('M1 目标对话框三行（使用五行剑（任务： [破除邪阵]） / 其他事 / 离开）',
       '使用五行剑（任务： [破除邪阵]）' in look and '<我找你有其他事>' in look
       and '离开' in look, look[-200:])
    ok('M2 第一行绑 sanjie_stage（点了就开打）',
       game.dialog_actions and game.dialog_actions[0]['op'] == 'sanjie_stage', game.dialog_actions)

    print('\n===== [N] 点任务进战斗 =====')
    tap(game, 1, 6025)
    battle = game.battle
    ok('N1 战斗已开启', battle is not None, type(battle))
    ok('N2 战斗包带回合与血量', int(battle.get('round') or 0) == 1
       and int(battle.get('hpmax') or 0) > 0 and int(battle.get('enemy_hpmax') or 0) > 0,
       dict((k, battle.get(k)) for k in ('kind', 'phase', 'round', 'hpmax', 'enemy_hpmax')))
    ok('N3 指挥官本人只有一只敌（护阵使者单人关）', int(battle.get('enemy_hp') or 0) > 0,
       battle.get('enemy_hp'))
    with characters.connect() as db:
        left = db.execute('SELECT COALESCE(SUM(amount),0) FROM inventory '
                          'WHERE character_id=? AND type=6902', (cid,)).fetchone()[0]
    ok('N4 开战消耗 1 把五行剑（剩 4 把）', int(left) == 4, left)

    print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
finally:
    temp.cleanup()

sys.exit(1 if FAIL else 0)
