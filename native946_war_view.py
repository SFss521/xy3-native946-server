"""Stream public local pioneer matches and play their recorded rounds through the 946 observer."""
import json
from zlib import compress, decompress

from native946_battle_actions import QUEUED_BATTLE_EXIT, numbers, round_start_packets
from native946_codec import text_notice
from native946_role_battle import control_status_packets

LOCAL_SERVER = 0
HISTORY_LIMIT = 16
MAX_BYTES = 512 * 1024
MAX_ROUNDS = 100


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_public_war_rounds(
        fixture INTEGER PRIMARY KEY REFERENCES native_war_squad_fixtures(id) ON DELETE CASCADE,
        rounds INTEGER NOT NULL, recording BLOB NOT NULL)''')


def same_guild(db, viewer, fighter):
    return db.execute('''SELECT 1 FROM native_guild_members a JOIN native_guild_members b ON a.guild_id=b.guild_id
        WHERE a.character_id=? AND b.character_id=?''',(viewer,fighter)).fetchone() is not None


def opening(battle, side, *, live=False):
    game = battle.games[side]
    packets = []
    for unit in battle.state['fighters'].values():
        if unit.get('removed'):
            continue
        if unit['kind'] == 'shadow':
            from native946_codec import packet
            packets.append(packet(2129,['number','number','string','string','number','number','number'],
                                  [unit['id'],unit['shadow_owner'],unit['name'],'魔影',unit['type'],0,0]))
        else:
            kind = {'hero':1, 'pet':3, 'enemy':2}[unit['kind']]
            packets.append(game.fighter(unit['id'], unit['type'], unit['name'], battle.client_camp(side, unit),
                                        kind, unit['slot'], unit['level']))
        if not live or unit['camp'] == battle.state['fighters'][side]['camp']:
            packets.append(game.battle_vitals_packet(unit))
        packets.extend(control_status_packets(unit, battle.state['round']))
    return packets


def begin_recording(battle):
    # Keep the initial appearance and vitals, before either side issues an order.
    battle.public_record = dict(scene=battle.zone['battle_map'], sides={}, size=0)
    for side in battle.games:
        packets = opening(battle, side)
        battle.public_record['sides'][str(side)] = dict(start=[p.hex() for p in packets], rounds=[])
        battle.public_record['size'] += sum(map(len, packets))


def viewers(battle):
    for game in tuple(battle.service.games.values()):
        state = getattr(game, '_war_view', None)
        if state and state.get('battle') is battle and battle.service.online(game.character['id']) is game:
            yield game, state


def live_frames(battle, side, frames):
    from native946_login import MessageReader
    from native946_game_login import message_id
    hp_messages = (message_id(2148),message_id(2158))
    allies = battle.state['fighters'][side]['camp']
    for frame in frames:
        if frame[:3] in hp_messages:
            fighter = battle.state['fighters'].get(MessageReader(frame[3:]).integer())
            if fighter is None or fighter['camp'] != allies:
                continue
        yield frame


def round_sent(battle, packets):
    if not hasattr(battle,'guild_fixture_id'):
        return
    number = battle.state['round']
    if not packets or packets[-1] != numbers(2167):
        return
    # Input previews and private player packets take a different delivery path.
    by_side = {side:tuple(battle.translate_fighter_entry(side,p) for p in packets) for side in battle.games}
    for game, state in viewers(battle):
        with game.progression.transaction(write=False) as db:
            allowed = same_guild(db,game.progression.cid,state['side'])
        if not allowed:
            stop(game)
            continue
        if number >= state['next']:
            battle.service.enqueue(game, *round_start_packets(number), *live_frames(battle,state['side'],by_side[state['side']]))
            state['next'] = number + 1
    rec = getattr(battle,'public_record',None)
    if rec is None:
        return
    rec['size'] += sum(sum(map(len, frames)) for frames in by_side.values())
    if number > MAX_ROUNDS or rec['size'] > MAX_BYTES:
        battle.public_record = None
        return
    for side, frames in by_side.items():
        rounds = rec['sides'][str(side)]['rounds']
        if len(rounds) != number - 1:
            battle.public_record = None
            return
        rounds.append([p.hex() for p in frames])


def save_recording(db, battle):
    rec = getattr(battle,'public_record',None)
    if not rec or not all(len(side['rounds']) == battle.state['round'] for side in rec['sides'].values()):
        return
    data = compress(json.dumps(rec,separators=(',',':')).encode('ascii'))
    db.execute('INSERT OR IGNORE INTO native_public_war_rounds VALUES(?,?,?)',
               (battle.guild_fixture_id,battle.state['round'],data))
    db.execute('DELETE FROM native_public_war_rounds WHERE fixture NOT IN '
               '(SELECT fixture FROM native_public_war_rounds ORDER BY fixture DESC LIMIT ?)', (HISTORY_LIMIT,))


def stop(game):
    if not getattr(game,'_war_view',None):
        return ()
    game._war_view = None
    svc = game.party_service
    svc.enqueue(game,*QUEUED_BATTLE_EXIT)
    svc.refresh_battle_scene(game)
    return ()


def finish(battle):
    for game, state in viewers(battle):
        stop(game)


def available(game):
    from native946_player_market import stall_open
    svc, cid = game.party_service, game.progression.cid
    if (game.battle or getattr(game,'_war_view',None) or svc.team(cid) or stall_open(game) or
            cid in getattr(svc,'trades',{})):
        raise ValueError('请先结束战斗、观战、队伍或交易再入场观看。')


def start(game, host, target):
    available(game)
    if host != LOCAL_SERVER:
        raise ValueError('本服观战仅提供本地公开赛。')
    battle = game.party_service.battles.get(target)
    if not battle or not hasattr(battle,'guild_fixture_id') or target not in battle.games:
        raise ValueError('该角色当前没有进行中的本服公开先锋赛。')
    if battle.state['victory'] or battle.state.get('defeat'):
        raise ValueError('本场已决出胜负，稍后可在帮战管理员处回看。')
    with game.progression.transaction(write=False) as db:
        if not same_guild(db,game.progression.cid,target):
            raise ValueError('实时观战须选择本帮先锋的视角。')
    frames = opening(battle,target,live=True)
    # A viewer arriving mid-draw receives the post-turn snapshot. Start with the next full turn.
    turn = battle.state['round'] + int(battle.state['phase']=='drawing')
    game._war_view = dict(battle=battle,side=target,next=turn)
    return (game.close_npc_dialogue(),numbers(2154,battle.zone['battle_map'],0,0,-1),*frames,numbers(2139,2))


def replay_step(game):
    state = getattr(game,'_war_view',None)
    if not state or 'rounds' not in state:
        return ()
    index = state['next']
    if index >= len(state['rounds']):
        return stop(game)
    state['next'] += 1
    return (*round_start_packets(index+1),*(bytes.fromhex(s) for s in state['rounds'][index]))


def at_npc(svc,nid,action):
    from native946_guild_war import WAR_NPCS
    game = svc.g
    if (svc.validate(nid)['scene_id'],nid) not in WAR_NPCS:
        raise ValueError('请前往阳关的帮战管理员处。')
    mode = action.get('op')
    if mode == 'live':
        return start(game,LOCAL_SERVER,action['side'])
    with game.progression.transaction(write=False) as db:
        if mode == 'replay':
            available(game)
            row = db.execute('SELECT recording FROM native_public_war_rounds WHERE fixture=?',(action['fixture'],)).fetchone()
            if not row:
                raise ValueError('该场次已移出近期回放。')
            rec = json.loads(decompress(row[0]))
            side = rec['sides'][str(action['side'])]
            game._war_view = dict(rounds=side['rounds'],next=0)
            return (game.close_npc_dialogue(),numbers(2154,rec['scene'],0,0,len(side['rounds'])),
                    *(bytes.fromhex(s) for s in side['start']),*replay_step(game))
        choices = []
        for bid,battle in sorted(game.party_service.battles.items()):
            if (hasattr(battle,'guild_fixture_id') and bid in battle.games and not battle.state['victory']
                and not battle.state.get('defeat') and same_guild(db,game.progression.cid,bid)):
                choices.append(('观战·'+battle.games[bid].character['name'],dict(kind='public_war',op='live',side=bid)))
        recordings = db.execute('''SELECT p.fixture,s.cid,s.name,f.red_name,f.blue_name FROM native_public_war_rounds p
            JOIN native_war_squad_fixtures f ON f.id=p.fixture JOIN native_war_squad_scores s ON s.fixture=p.fixture
            ORDER BY f.ended DESC,p.fixture DESC,s.side''').fetchall()
        for row in recordings:
            choices.append((f"回看·{row['red_name']}对{row['blue_name']}·{row['name']}",
                            dict(kind='public_war',op='replay',fixture=row['fixture'],side=row['cid'])))
    if not choices:
        return text_notice('当前没有可从本帮视角观看的先锋赛，也没有近期回放。')
    # Page both live matches and the two perspectives of each recent recording.
    page = action.get('page',0)
    if page and page*8 >= len(choices):
        page = 0
    selected = choices[page*8:page*8+8]
    if page:
        selected.append(('上一页',dict(kind='public_war',page=page-1)))
    if (page+1)*8 < len(choices):
        selected.append(('下一页',dict(kind='public_war',page=page+1)))
    return svc._menu(nid,'选择本服公开先锋赛及观看视角。',selected)
