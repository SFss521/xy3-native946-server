"""Durable 946 palace errands, including the original message-errand save format."""
from secrets import choice, randbelow, token_hex
from time import time

from native946_codec import packet, text_notice
from native946_daily_contracts import append, detail, encounter, entry, has_item, issue, location, near, progress_packet, remove
from native946_map import load_map
from native946_navigation import npc_auto_trace
from native946_role_systems import day, save, state

GIVER = (2003, 1355)
CONTACTS = (2154, 2159, 2160, 2186, 2194)
RECIPIENT = (2001, 1053)
CAPTURE_NPC = 8995630
PLOT_NPC = 8995631
KEY = 'palace_errand'
QID = 94001355
NAMES = dict(visit='传话', send='送物', capture='捕捉', weed='锄草', water='浇花')
SECONDS = 30 * 60
CANCEL_COOLDOWN = 120
DOUBLE_DAILY_ROUNDS = 30
LOCAL_EXPERIENCE_PER_LEVEL = 10
TOOLS = dict(weed=8023, water=8024)
PARCEL = 8150


def progress(db, cid):
    saved = state(db, cid, KEY, {})
    if saved.get('day') != day():
        saved.update(day=day(), completed=0)
    return saved


def active(saved):
    task = saved.get('task')
    return task if task and task['expires'] > time() else None


def draw_branch():
    return choice(tuple(NAMES))


def field_point(scene, x, y, nid, name):
    x, y = load_map(scene).nearest_walkable(x, y)
    return scene, x, y, nid, name


def capture_point():
    return field_point(2008, 130, 130, CAPTURE_NPC, '待捕捉的猴儿精')


def target(task):
    if task['reported']:
        return location(GIVER)
    branch = task.get('branch', 'visit')
    if branch == 'capture':
        return capture_point()
    if branch in TOOLS:
        return field_point(2003, *task['plot'], PLOT_NPC, '宫廷花圃')
    if branch == 'send' and task['stage'] == 'delivery':
        return location(RECIPIENT)
    return location((GIVER[0], task['target']))


def details(task):
    if not task or task['expires'] <= time():
        return None
    point = target(task)
    branch = task.get('branch', 'visit')
    if task['reported']:
        text = '差事已办妥，请回易公公处交差领奖。'
    elif branch == 'visit':
        text = f'向{point[4]}传达易公公的口信。'
    elif branch == 'send':
        text = f'请向{point[4]}领取礼盒。' if task['stage'] == 'pickup' else f'把礼盒交给长安的{point[4]}。'
    elif branch == 'capture':
        text = '前往任务地点，在战斗中使用捕捉捉到猴儿精。'
    elif branch == 'weed':
        text = '在指定花圃使用铲子锄草。'
    else:
        text = '在指定花圃使用水壶栽花。' if task['stage'] == 'plant' else '在原地再次使用水壶浇花。'
    return detail('宫廷任务·' + NAMES[branch], text, '单人限时30分钟，办妥后返回易公公处领奖。', point)


def append_records(task, trace, listing):
    append(QID, details(task), trace, listing)


def option(label, op, task=None):
    return label, dict(kind=KEY, op=op, token=task['token'] if task else '')


def menu(services, npc):
    where = npc['scene_id'], npc['npc_id']
    if where != RECIPIENT and (where[0] != GIVER[0] or where[1] not in (*CONTACTS, GIVER[1])):
        return None
    with services.p.transaction(write=False) as db:
        saved = progress(db, services.p.cid)
    nid = npc['npc_id']
    task = active(saved)
    if where == GIVER:
        text = f'宫廷差事限时30分钟。今日已完成{saved["completed"]}次，前{DOUBLE_DAILY_ROUNDS}次经验翻倍。'
        if not task:
            return services._menu(nid, text, [option('领取宫廷任务', 'take')], speaker=nid)
        choices = ([option('回禀易公公并领奖', 'claim', task)] if task['reported']
                   else [option('前往任务地点', 'trace', task)])
        return services._menu(nid, text, [*choices, option('放弃宫廷任务', 'cancel', task)], speaker=nid)
    if task and not task['reported'] and where == (target(task)[0], target(task)[3]):
        branch = task.get('branch', 'visit')
        action = ('传达易公公的口信', 'visit') if branch == 'visit' else (
            ('交付礼盒', 'deliver') if where == RECIPIENT else ('领取要送的礼盒', 'pickup'))
        return services._menu(nid, details(task)['text'], [option(*action, task)], speaker=nid)
    return None


def scene_nodes(game):
    scene = game.character['map_id']
    if scene not in (2003, 2008):
        return {}
    with game.progression.transaction(write=False) as db:
        task = active(progress(db, game.progression.cid))
    if not task or task['reported'] or task.get('branch') not in ('capture', *TOOLS):
        return {}
    actual, x, y, nid, name = target(task)
    if actual != scene:
        return {}
    return {nid: dict(id=nid, name=name, title='宫廷任务', type=3197 if nid==CAPTURE_NPC else 2507,
                      x=x*20, y=y*20, class_type=1, dir=4, layer=1, member_click=1)}


def look_dynamic(game, nid):
    from native946_daily_contracts import menu as contract_menu
    scene_node = scene_nodes(game).get(nid)
    if not scene_node:
        return None
    if nid==PLOT_NPC:
        return contract_menu(game, nid, KEY, '请走到标记处，右键使用本次宫廷任务工具。', [])
    if near(game, capture_point()):
        return contract_menu(game, nid, KEY, '请在战斗中捕捉猴儿精。', [entry('开始捕捉', 'capture')])
    return None


def solo(game, db):
    if game.battle or game.party_service.team(game.progression.cid, db):
        raise ValueError('宫廷差事请在非战斗状态下单人办理。')


def new_task(db, p):
    branch = draw_branch()
    stage = dict(send='pickup', capture='search', weed='dig', water='plant').get(branch, 'visit')
    task = dict(branch=branch, stage=stage, target=choice(CONTACTS), token=token_hex(12),
                reported=False, expires=int(time())+SECONDS)
    if branch in TOOLS:
        task.update(plot=choice(((40, 38), (52, 48))), pests=randbelow(3)==0)
        task['item'] = issue(db, p, TOOLS[branch], task['expires'])
    return task


def cleanup(db, p, saved):
    if task := saved.pop('task', None):
        remove(db, p.cid, task)


def execute(services, nid, action):
    game, p = services.g, services.p
    op = action['op']
    if op == 'capture':
        return start_capture(game)
    where = services.validate(nid)['scene_id'], nid
    with p.transaction() as db:
        solo(game, db)
        saved = progress(db, p.cid)
        task = active(saved)
        if op == 'take' and where == GIVER:
            if task:
                raise ValueError('请先完成当前宫廷差事。')
            if saved.get('cancelled_until', 0) > time():
                raise ValueError('放弃后须等待两分钟才能重新领取。')
            cleanup(db, p, saved)
            task = new_task(db, p)
            saved['task'] = task
        elif not task or task['token'] != action['token']:
            raise ValueError('这项宫廷差事已失效。')
        elif where == GIVER and op == 'trace':
            return packet(1183, ['string'], ['dlg_npc_chat']), npc_auto_trace(*target(task))
        elif where == GIVER and op == 'cancel':
            cleanup(db, p, saved)
            saved['cancelled_until'] = int(time()) + CANCEL_COOLDOWN
        elif where == GIVER and op == 'claim' and task['reported']:
            xp = reward(db, game, saved)
        elif not task['reported'] and where == (target(task)[0], target(task)[3]):
            work(db, p, task, op)
        else:
            raise ValueError('当前阶段不能办理这项宫廷差事。')
        save(db, p.cid, KEY, saved)
    if op == 'claim':
        def rewards():
            game.auto_level()
            return (packet(1183, ['string'], ['dlg_npc_chat']), packet(1966, ['number'], [QID]),
                    *game.sync_progression(), *game.summons.sync(), text_notice(f'宫廷差事已完成，获得{xp}点人物经验。'))
        return game.defer_packets(rewards)
    if op == 'cancel':
        return progress_packet(game, text='已放弃宫廷差事。', removed=QID, close=True)
    return progress_packet(game, target(task), close=True)


def work(db, p, task, op):
    branch = task.get('branch', 'visit')
    if branch == 'visit' and op == 'visit':
        task['reported'] = True
    elif branch == 'send' and op == 'pickup' and task['stage'] == 'pickup':
        task['item'] = issue(db, p, PARCEL, task['expires'])
        task['stage'] = 'delivery'
    elif branch == 'send' and op == 'deliver' and task['stage'] == 'delivery':
        if not has_item(db, p.cid, task):
            raise ValueError('请把本次礼盒放在可用背包中再交付。')
        remove(db, p.cid, task)
        task['reported'] = True
    else:
        raise ValueError('当前阶段不能办理这项宫廷差事。')


def reward(db, game, saved):
    p = game.progression
    level = db.execute('SELECT level FROM characters WHERE id=?', (p.cid,)).fetchone()[0]
    completed = saved['completed']
    xp = level * LOCAL_EXPERIENCE_PER_LEVEL * (10 + completed%10) // 10
    if completed < DOUBLE_DAILY_ROUNDS:
        xp *= 2
    db.execute('UPDATE characters SET experience=experience+? WHERE id=?', (xp, p.cid))
    if pet := game.summons.active():
        game.summons.add_experience(db, pet['id'], xp)
    saved['completed'] += 1
    cleanup(db, p, saved)
    return xp


def use_tool(game, iid, kind, actor):
    p = game.progression
    with p.transaction() as db:
        solo(game, db)
        saved = progress(db, p.cid)
        task = active(saved)
        if (actor not in (0, p.cid) or not task or task.get('branch') not in TOOLS or
            kind != TOOLS[task['branch']] or iid != task.get('item') or task['reported'] or
            not has_item(db, p.cid, task) or not near(game, target(task), 4)):
            raise ValueError('请在本次宫廷花圃指定位置使用任务工具。')
        if task['stage'] == 'plant':
            task['stage'] = 'water'
            message = '花已栽好，请在这里再次使用水壶浇水。'
        elif task['pests']:
            return start_battle(game, task)
        else:
            remove(db, p.cid, task)
            task['reported'] = True
            message = '花圃差事已办妥，请回易公公处交差。'
        save(db, p.cid, KEY, saved)
    return progress_packet(game, target(task), message)


def start_capture(game):
    with game.progression.transaction(write=False) as db:
        solo(game, db)
        task = active(progress(db, game.progression.cid))
        if not task or task.get('branch') != 'capture' or task['reported'] or not near(game, capture_point()):
            raise ValueError('请到本次宫廷任务指定地点捕捉。')
    return start_battle(game, task)


def start_battle(game, task):
    capture = task['branch'] == 'capture'
    enemies = [(3197, '猴儿精', 3197)] if capture else [(3197, '捣乱的猴儿精', 0)]

    def finish(db, victory):
        p = game.progression
        saved = progress(db, p.cid)
        row = active(saved)
        if not row or row['token'] != task['token']:
            return '本次宫廷差事已超时或失效。'
        if not victory:
            return '未能捉到指定猴儿精，可在时限内重试。' if capture else '未能赶走小动物，可在时限内重新使用工具。'
        remove(db, p.cid, row)
        row['reported'] = True
        save(db, p.cid, KEY, saved)
        return '宫廷差事已办妥，请回易公公处交差。'

    level = 1 if capture else min(120, game.progression.snapshot()['level'])
    return encounter(game, [game], '宫廷任务·' + NAMES[task['branch']], level, enemies, finish, capture=capture)


def cancel(game):
    p = game.progression
    with p.transaction() as db:
        solo(game, db)
        saved = progress(db, p.cid)
        if not saved.get('task'):
            raise ValueError('当前没有可放弃的宫廷差事。')
        cleanup(db, p, saved)
        saved['cancelled_until'] = int(time()) + CANCEL_COOLDOWN
        save(db, p.cid, KEY, saved)
    return progress_packet(game, text='已放弃宫廷差事。', removed=QID)
