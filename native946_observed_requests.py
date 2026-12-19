"""Original 946 in-world queries observed on the December 1 native client."""
import json
from pathlib import Path
from time import time
from urllib.parse import urlsplit

from native946_codec import packet, text_notice

REQUESTS = {917, 1404, 1469, 2485, 3204, 3645, 3807, 3812, 3875, 3991, 3992}
WRITES = {3807, 3992}
MEMORY_ONLY = {917, 2485, 3204, 3645}
TERRITORIES = {2027, 2357, 2256, 2236, 2009, 2414, 2416}
PROMPT_FILE = Path(__file__).with_name('native946_exit_prompt.json')


def exit_prompt(game):
    try:
        campaign = json.loads(PROMPT_FILE.read_text('utf-8-sig'))
    except FileNotFoundError:
        campaign = None
    if campaign is None:
        game.last_event = {'action': 'exit_prompt_inactive'}
        return ()
    if not isinstance(campaign, dict):
        raise ValueError('退出公告配置格式有误。')
    tag, seconds = campaign.get('tag'), campaign.get('interval')
    urls = [campaign.get(key) for key in ('url_image', 'url_web')]
    if (not isinstance(tag, str) or not tag.strip() or len(tag.encode('gb18030')) > 128
            or type(seconds) is not int or not 0 <= seconds < 2**40
            or any(not isinstance(u, str) or len(u) > 2048 or not u.isascii()
                   or not all(c.isprintable() and not c.isspace() for c in u)
                   or urlsplit(u).scheme != 'https' or not urlsplit(u).hostname
                   or urlsplit(u).username is not None for u in urls)):
        raise ValueError('退出公告的标识、间隔或地址无效。')
    return packet(3203, ['string', 'number', 'string', 'string'], [tag, seconds, *urls])


def team_energy(game):
    # GuildWars._preflight does not yet admit players to a live instance.
    # A scheduled fixture does not put a player standing in town in that war.
    with game.progression.transaction(write=False) as db:
        team = game.party_service.team(game.progression.cid, db)
        for member in team['members'] if team else (game.character,):
            online = game.party_service.online(member['id'])
            scene = online.character['map_id'] if online else member['map_id']
            if scene in (2285, 2442):
                return text_notice('战场内的队员行动力尚未同步。')
    return packet(3870, [('array', 'pair_number')], [[]])


def assist_mode(game, mode):
    from native946_mall_uses import features
    from native946_role_systems import save, state
    if mode not in (-1, 0, 1):
        raise ValueError('守护助战自动模式无效。')
    p = game.progression
    with p.transaction(write=mode != -1) as db:
        expiry = features(db, p.cid).get('auto_advanced', {}).get('expires', 0)
        days = max(0, (expiry - int(time()) + 86399) // 86400)
        prefs = state(db, p.cid, 'guardian_assist_mode')
        if mode == 1 and not days:
            raise ValueError('九枢权益尚未开启或已经到期。')
        if mode in (0, 1):
            prefs = {'advanced': mode}
            save(db, p.cid, 'guardian_assist_mode', prefs)
    return packet(3806, ['number', 'number'], [int(bool(days and prefs.get('advanced'))), days])


def assist_commands(game, sid, change=None):
    from native946_guardian_magic import combat_skills
    from native946_mall_uses import features
    from native946_mount_stunts import load_controls
    from native946_role_systems import save, state
    p = game.progression
    pet = game.summons.get(sid)
    skills = list(dict.fromkeys(row['skill_id'] for row in combat_skills(pet)))
    allowed = {-1, 0, 10, *skills}  # blank, defend, attack, or a currently available skill
    with p.transaction(write=change is not None) as db:
        key = f'guardian_assist_commands:{sid}'
        prefs = state(db, p.cid, key)
        normal = [v if v in allowed else -1 for v in prefs.get('normal', [])]
        senior = [v if v in allowed else -1 for v in prefs.get('senior', [])]
        if change is not None:
            new_normal, new_senior = change
            if (len(new_normal) > 1 or len(new_senior) > 5
                    or any(v not in allowed for v in new_normal + new_senior)):
                raise ValueError('守护助战的指令数量或技能无效。')
            # The native panel pads both arrays with -1 before editing either.
            if (new_senior + [-1] * (5 - len(new_senior)) != senior + [-1] * (5 - len(senior))
                    and 'auto_advanced' not in features(db, p.cid)):
                raise ValueError('设置高级指令需要有效的九枢权益。')
            normal, senior = new_normal, new_senior
            save(db, p.cid, key, {'normal': normal, 'senior': senior})
        link = load_controls(db, p.cid).get(sid, {})
    array = ('array', 'number')
    return packet(3990, ['number', array, array, array, 'number', 'number'],
                  [sid, skills, normal, senior, link.get('mount', 0), link.get('direction', 0)])


def reminders(game, kind):
    from datetime import timedelta
    from native946_activities import RECORDS, calendar_day, calendar_records
    from native946_npc_quests import day_key
    from native946_progression import lua_data
    if kind not in ('daily', 'weekly', 'ALL', 'Quit'):
        raise ValueError('任务提醒类别无效。')
    with game.progression.transaction(write=False) as db:
        progress = dict(db.execute('SELECT kind,completed FROM native_npc_activity_progress '
                                   'WHERE character_id=? AND day=?', (game.progression.cid, day_key())))
    today = calendar_day()
    if kind in ('daily', 'weekly'):
        rows = []
        for row in RECORDS.values():
            weekday = row['weekday']
            if (weekday == 10) != (kind == 'daily'):
                continue
            when = {1:'周一', 2:'周二', 3:'周三', 4:'周四', 5:'周五', 6:'周六',
                    7:'周日', 10:'每日', 11:'月历轮换'}.get(weekday, '以月历为准')
            desc = when + ' ' + row['period']
            if row['reference_kind']:
                desc += '　今日完成 ' + str(progress.get(row['reference_kind'], 0)) + ' 环'
            if row['implementation'] == 'missing_server_flow':
                desc += '（待开放）'
            rows.append({'Name': row['name'], 'Desc': desc})
        return packet(1291, ['string'] * 3, [kind, lua_data(rows), '{}'])

    def extra(day):
        return [dict(name=source['name'].strip(), time_range=source['tips'],
                     desc=row['tips'] if row else source['tips'], suggestion=row['suggestion'] if row else '',
                     member_limit=row['count'] if row else '')
                for source, row in calendar_records(day)]

    current = [dict(name=r['name'], current_status=1,
                    complete_status=str(progress.get(r['reference_kind'], 0)))
               for r in RECORDS.values() if r['reference_kind'] and r['weekday'] in (10, today.isoweekday())]
    events = extra(today)
    for row in events:
        if all(r['name'] != row['name'] for r in current):
            current.append(dict(name=row['name'], current_status=1, complete_status=''))
    return packet(1974, [('array', 'task_remind_info'), ('array', 'task_remind_extra_info'),
                         ('array', 'task_remind_extra_info')], [current, events, extra(today + timedelta(days=1))])


def player_card(game, target, host):
    from native946_fashion import score
    from native946_fashion_shop import current_frame
    from native946_friends import Friends, visible
    from native946_guilds import _membership
    from native946_mall_uses import features
    from native946_role_honors import totals
    from native946_role_systems import DATA
    from native946_tasks import grade_label, grade_number
    if host != 0:  # world entry c_server_tag (904) publishes host 0
        raise ValueError('跨服角色名片尚未同步。')
    friends = Friends(game)
    with game.progression.transaction(write=False) as db:
        person = friends.record(db, friends.target(db, target))
        guild = _membership(db, target)
        team = game.party_service.team(target, db)
        status = 0
        if team:
            member = next(m for m in team['members'] if m['character_id'] == target)
            status = 2 if team['leader_id'] == target else 3 if member['away'] else 1
        cosmetics = features(db, target)
        selected = cosmetics.get('namecard_current', {}).get('value', 0)
        if f'namecard:{selected}' not in cosmetics:
            selected = 0
        school = DATA['school_talent_config']['SchoolConfig'].get(str(person['school']), {}).get('Name', '')
        grade = grade_label(grade_number(person['level'], person['rei'], person['fly'], person['feng']))
        # The 946 panel requests the target's actual medal showcase separately.
        return packet(1281, ['number', 'string', 'string', 'string', 'string', 'number', 'number',
                             'number', 'number', 'string', 'number', 'string', 'number', 'byte',
                             'number', 'number', 'number', 'number', 'number'],
                      [target, person['name'], school, grade, person['relation'], person['icon'],
                       current_frame(db, target), person['showid'], person['jing'], guild['name'] if guild else '',
                       0, '本机接入', 0, visible(game.party_service.online(target)),
                       score(db, target), 0, selected, int(bool(totals(db, target))), status])


def profile_details(game, host, target, *, include_equipment):
    from native946_cosmetics import WEAR_PAGE, appearance
    from native946_equipment import records
    from native946_equipment_score import equipped_total
    from native946_fashion import score
    from native946_fashion_shop import current_frame
    from native946_friends import Friends, visible
    from native946_guardian_score import highest_score
    from native946_guilds import _membership
    from native946_inventory import active_page
    from native946_progression import GEAR, cultivation_evaluation
    from native946_role_honors import totals
    from native946_tasks import grade_number
    p = game.progression
    if host != 0:
        raise ValueError('跨服人物简介尚未同步。')
    with p.transaction(write=False) as db:
        friends = Friends(game)
        person = friends.record(db, friends.target(db, target))
        page = active_page(db, target)
        items = [dict(row) for row in db.execute('SELECT * FROM inventory WHERE character_id=? AND page=? ORDER BY slot',
                                                 (target, page))]
        stats = dict(equipment_page=page, items=items, equipment=records(db, target))
        evaluated = cultivation_evaluation(row[0] for row in db.execute(
            'SELECT level FROM cultivated_skills WHERE character_id=?', (target,)))
        look = appearance(db, target)
        guild = _membership(db, target)
        info = dict(look, id=target, name=person['name'], showid=person['showid'], school=person['school'],
                    race=person['race'], sex=person['sex'], server_name='本机接入', server_id=0,
                    org=guild['name'] if guild else '', icon=person['icon'], icon_frame=current_frame(db,target),
                    level=person['level'], flyreigrade=grade_number(person['level'], person['rei'],
                    person['fly'], person['feng']), uscore=evaluated, escore=equipped_total(db,target,stats,GEAR),
                    summon_score=highest_score(db,target), fashion_score=score(db,target),
                    is_online=visible(game.party_service.online(target)), hide_equip=int(target != p.cid),
                    match_space=int(bool(totals(db, target))))
        rider = dict(rider_shape=look.get('mount_shape', 0),
                     **{k:look.get(k, 0) for k in ('hcolor1', 'hcolor2', 'hcolor3')})
        equipment, fashion = [], []
        if include_equipment and target == p.cid:
            inventory = p.inventory_rows(db)
            equipment, fashion = (p.item_records(db, [i for i in inventory if i['page'] == section])
                                  for section in (page, WEAR_PAGE))
    return info, rider, equipment, fashion


def player_profile(game, host, target):
    return packet(3811, ['profile_info', 'crossrank_riderinfo', ('array', 'item_info'), ('array', 'item_info')],
                  profile_details(game, host, target, include_equipment=True))


def receive(game, mid, reader):
    if mid == 3812:
        host, target = reader.integer(), reader.integer()
        reader.finish()
        return player_profile(game, host, target)
    if mid == 1469:
        kind = reader.string().decode('ascii')
        reader.finish()
        return reminders(game, kind)
    if mid == 1404:
        target, host = reader.integer(), reader.integer()
        reader.finish()
        return player_card(game, target, host)
    if mid == 3645:
        operation = reader.string()
        result = reader.integer()
        report = reader.string()
        count = reader.take(1)[0]
        for _ in range(count):
            reader.string()
        code = reader.integer()
        reader.finish()
        game.last_event = {'action': 'client_sdk_report_received', 'operation_bytes': len(operation),
                           'report_id_present': bool(report), 'message_count': count,
                           'client_result': result, 'client_code': code}
        # An empty reply batch lets the connection recorder flush the event
        # immediately without sending any frame to the client.
        return ()
    if mid == 917:
        reader.finish()
        game.last_event = {'action': 'client_new_player_login_report', 'character': game.progression.cid}
        return ()
    if mid == 2485:
        from native946_world import world
        scene = reader.integer()
        reader.finish()
        world().scene(scene)
        if scene in TERRITORIES:
            return text_notice('该领地的占领帮派与建筑耐久尚未同步。')
        return packet(2476, ['number', 'number', 'number', 'string'], [scene, 0, 0, ''])
    if mid == 3875:
        reader.finish()
        return team_energy(game)
    if mid == 3204:
        reader.finish()
        return exit_prompt(game)
    if mid == 3807:
        mode = reader.integer()
        reader.finish()
        return assist_mode(game, mode)
    if mid in (3991, 3992):
        sid = reader.integer()
        change = None
        if mid == 3992:
            change = tuple([reader.integer() for _ in range(reader.take(1)[0])] for _ in range(2))
        reader.finish()
        return assist_commands(game, sid, change)
    raise ValueError('请求编号无效。')
