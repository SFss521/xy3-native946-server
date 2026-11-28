# -*- coding: utf-8 -*-
"""三界令传送使 传送链路端到端验证（真实 NativeGameplay + 临时账号库，不碰线上库）。

流程：长安齐冠旁建角色 → world_npc_look(4198) 取对话选项（七档传送 + 离开）→
按客户端上行格式提交 1032（选项 1，callback 4198）→ 断言场景切到宫城、落点 [60,164]、
角色位置已落库；再逐档核对七档落点（含火焰山·破除邪阵）。
运行：runtime\\python.exe -B -X utf8 verify_npc_teleport_live.py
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


temp = TemporaryDirectory(prefix='npc-teleport-', ignore_cleanup_errors=True)
path = Path(temp.name) / 'fixture.sqlite3'
try:
    LocalAccounts(path).register(dict(username='nptele', password='nptele123'))
    characters = Characters(path)
    created = characters.create('nptele', '传送验收', 702)
    with characters.connect() as db:
        db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2001, 598, 56, created['id']))
    character = characters.enter('nptele', created['id'])
    ok('L1 角色落在长安齐冠旁 (598,56)', character['map_id'] == 2001 and character['x'] == 598
       and character['y'] == 56, (character['map_id'], character['x'], character['y']))

    game = NativeGameplay(character, characters, lambda *args: ())
    npc = world().npc(2001, 4198)
    reply = game.world_npc_look(4198)
    raw = reply if isinstance(reply, bytes) else b''.join(x for x in reply if isinstance(x, bytes))
    expect = ['御前比武（40~49级）', '捉拿刺客（50~59级）', '长安驱邪（60~69级）',
              '扬威西域（70~79级）', '收服叛军（80~89级）', '武林盟主（90~99级）',
              '破除邪阵（100级以上）', '离开']
    ok('L2 点齐冠弹八项对话（七档传送 + 离开）',
       all(text.encode('gb18030') in raw for text in expect)
       and '没有可用的传送目的地'.encode('gb18030') not in raw,
       [text for text in expect if text.encode('gb18030') not in raw])

    payload = bytes([1, 4]) + (4198).to_bytes(2, 'little')
    game._receive(1032, MessageReader(payload))
    ok('L3 选「御前比武」后切到宫城 2003，落点 [60,164]',
       game.character['map_id'] == 2003 and (game.character['x'], game.character['y']) == (60, 164),
       (game.character['map_id'], game.character['x'], game.character['y']))
    ok('L4 对话已关闭、动作清空', game.dialog_open is False and game.dialog_actions == [],
       (game.dialog_open, game.dialog_actions))
    with characters.connect() as db:
        row = db.execute('SELECT map_id,x,y FROM characters WHERE id=?', (created['id'],)).fetchone()
    ok('L5 新位置已落库', tuple(row) == (2003, 60, 164), tuple(row))
    ok('L6 事件记录 npc_teleport', game.last_event.get('npc_teleport', {}).get('branch') == '御前比武',
       game.last_event)

    # 回到长安再走其余六档，确认七档都能切场景
    with characters.connect() as db:
        db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2001, 598, 56, created['id']))
    character = characters.enter('nptele', created['id'])
    game = NativeGameplay(character, characters, lambda *args: ())
    for choice, scene, cell in ((2, 2003, (7, 135)), (3, 2001, (326, 38)),
                                (4, 2006, (42, 86)), (5, 2027, (416, 178)),
                                (6, 2001, (524, 274)), (7, 2256, (143, 62))):
        with characters.connect() as db:
            db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2001, 598, 56, created['id']))
        game.character.update(map_id=2001, x=598, y=56)
        game.grid = __import__('native946_map', fromlist=['load_map']).load_map(2001)
        game.world_npc_look(4198)
        game._receive(1032, MessageReader(bytes([choice, 4]) + (4198).to_bytes(2, 'little')))
        ok('L7.%d 选项 %d 传送到场景 %d 落点 %s' % (choice, choice, scene, cell),
           game.character['map_id'] == scene and (game.character['x'], game.character['y']) == cell,
           (game.character['map_id'], game.character['x'], game.character['y']))

    # 离开：不改变场景
    with characters.connect() as db:
        db.execute('UPDATE characters SET map_id=?,x=?,y=? WHERE id=?', (2001, 598, 56, created['id']))
    game.character.update(map_id=2001, x=598, y=56)
    game.world_npc_look(4198)
    game._receive(1032, MessageReader(bytes([6, 4]) + (4198).to_bytes(2, 'little')))
    ok('L8 选第 6 项「离开」留在长安且对话关闭',
       game.character['map_id'] == 2001 and game.dialog_open is False,
       (game.character['map_id'], game.dialog_open))
finally:
    temp.cleanup()

print('\n结果：%d PASS / %d FAIL' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)