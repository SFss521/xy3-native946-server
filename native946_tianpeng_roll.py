"""Native 946 roll reveal for the local Tianpeng Wenqing completion bonus."""
from secrets import SystemRandom, randbelow
from time import time

from native946_codec import packet, text_notice
from native946_dungeon_routes import read_run
from native946_role_systems import state, save
from native946_story_comments import table_wire

KEY = 'tianpeng_completion_roll'
RULE = dict(source='本服规则。奖励种类来自946副本26的展示清单。', item=47778, first=2, other=1,
            max_party=5, max_score=100, reveal_seconds=30)


def room_packet(room, finished):
    rewards = {row['cid']:[RULE['item'],row['amount'],row['icon'],row['name'],row['score']]
               for row in room['players']}
    # The original panel sorts items by priority, then assigns descending dice to them.
    values = [table_wire(rewards), table_wire([row['score'] for row in room['players']])]
    if finished:
        return packet(4170, ['string','string'], values)
    return packet(4169, ['string','string','number'], [*values,room['id']])


def load_room(db, cid):
    ticket = state(db, cid, KEY)
    if not ticket:
        return None
    room = state(db, ticket['host'], KEY+'_room')
    return room if room.get('id') == ticket['id'] else None


def all_revealed(room):
    return len(room['seen']) == len(room['players']) or time() >= room['until']


def present(service, room, recipients, *, refresh=False):
    final = all_revealed(room)
    frame = room_packet(room, final)
    for cid in recipients:
        peer = service.online(cid)
        if peer:
            peer._tianpeng_roll_panel = None if final else room
            packets = [frame]
            if refresh:
                peer.progression._cached_snapshot = None
                packets.extend(peer.progression.item_packets())
                packets.append(text_notice('天蓬问情通关加奖已发放。背包满时转入摘星袋或候补。'))
            service.enqueue(peer,*packets)
    return ()


def tick(game):
    room = getattr(game,'_tianpeng_roll_panel',None)
    if room and (game.battle or getattr(game,'_war_view',None)):
        game._tianpeng_roll_panel = None
    elif room and all_revealed(room):
        game._tianpeng_roll_panel = None
        return (room_packet(room,True),)
    return ()


def open_room(route, nid, inside):
    game, p = route.g, route.p
    service = game.party_service
    from native946_temp_inventory import award
    with p.transaction() as db:
        run = read_run(db,p.cid,26)
        if not run or run['state'] != 'completed':
            raise ValueError('请先领取当天天蓬问情的通关奖励。')
        room = load_room(db,p.cid)
        if room and room['period']==run['period_id']:
            return game.defer_packets(lambda:present(service,room,[p.cid]))
        team = service.team(p.cid,db)
        if team and (team['leader_id'] != p.cid or inside):
            raise ValueError('组队加奖请全队到天宫猪八戒处，由队长发起。')
        members = team['members'] if team else [dict(character_id=p.cid,away=False)]
        if not 1 <= len(members) <= RULE['max_party']:
            raise ValueError('原版面板一次最多容纳五名成员。')
        scores = SystemRandom().sample(range(1,RULE['max_score']+1),len(members))
        top = max(scores)
        rows = []
        games = {}
        for member,score in zip(members,scores):
            cid = member['character_id']
            peer = service.online(cid)
            if member['away'] or not peer or peer.battle or getattr(peer,'_war_view',None) or peer.character['map_id'] != game.character['map_id']:
                raise ValueError('所有成员须在同一领取人附近，结束战斗并归队。')
            from native946_dungeon_routes import DungeonRoute
            DungeonRoute(peer).validate(26,nid)
            cleared = read_run(db,cid,26)
            if not cleared or cleared['state'] != 'completed' or cleared['period_id'] != run['period_id']:
                raise ValueError('全队都须已领取当天天蓬问情通关奖励。')
            if state(db,cid,KEY).get('period') == run['period_id']:
                raise ValueError('队伍中已有成员参加过今日加奖。')
            rows.append(dict(cid=cid,name=peer.character['name'],icon=peer.character['role_id'],score=score,
                             amount=RULE['first'] if score==top and len(members)>1 else RULE['other']))
            games[cid] = peer
        room = dict(id=randbelow(2**30)+1,host=p.cid,period=run['period_id'],players=rows,seen=[],
                    until=int(time())+RULE['reveal_seconds'])
        for row in rows:
            cid = row['cid']
            award(db,games[cid].progression,'tianpeng-roll:'+room['period'],{RULE['item']:row['amount']})
            save(db,cid,KEY,dict(host=p.cid,id=room['id'],period=room['period']))
        save(db,p.cid,KEY+'_room',room)
    return game.defer_packets(lambda:present(service,room,list(games),refresh=True))


def reveal(game, reader):
    index = reader.integer()
    reader.finish()
    cid = game.character['id']
    from native946_storage import transaction
    with transaction(game.characters.database,write=True) as db:
        room = load_room(db,cid)
        if not room or room['id'] != index or not any(row['cid']==cid for row in room['players']):
            raise ValueError('本次掷点记录与角色不符。')
        if all_revealed(room):
            game._tianpeng_roll_panel = None
            return room_packet(room,True)
        if cid in room['seen']:
            return packet(4176,['number'],[cid])
        room['seen'].append(cid)
        save(db,room['host'],KEY+'_room',room)
    result = packet(4176,['number'],[cid])
    final = all_revealed(room)
    game._tianpeng_roll_panel = None if final else room
    frames = (result,room_packet(room,True)) if final else (result,)
    for row in room['players']:
        peer = game.party_service.online(row['cid'])
        active = getattr(peer,'_tianpeng_roll_panel',None)
        if active and active['id']==index and row['cid']!=cid and not peer.battle and not getattr(peer,'_war_view',None):
            peer._tianpeng_roll_panel = None if final else room
            game.party_service.enqueue(peer,*frames)
    return frames
