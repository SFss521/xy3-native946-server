"""946 character-owned panel settings and the local realm directory."""
from native946_codec import packet
from native946_role_systems import save, state

REQUESTS = {77,107,108,110,114,1360, 1376, 1646, 1749, 2622, 3828, 4277, 5125}
WRITES = {114,1360,1749, 4277, 5125}
# info/info_replay_hall.lua, outer ReplayConfig keys; child IDs are used only for browsing.
REPLAY_GROUPS = {100, 200, 300, 400, 500}


def saved_packets(game):
    with game.progression.transaction(write=False) as db:
        prefs = state(db, game.progression.cid, 'native_panel_settings')
    result = [packet(105,['byte'],[1])]
    game._chat_muted_channels=set(prefs.get('chat_muted_channels',()))
    if 'chat_muted_channels' in prefs:
        result.append(packet(1175,[('array','number')],[sorted(game._chat_muted_channels)]))
    if 'community_icon' in prefs:
        result.append(packet(1731, ['byte'], [1-prefs['community_icon']]))
    return tuple(result)


def receive(game, mid, reader):
    if mid==114:
        from native946_chat_links import report_action
        return report_action(game,reader)
    if mid in (107,108,110):
        from native946_chat_links import receive as chat_link
        return chat_link(game,mid,reader)
    if mid==1360:
        channels=[reader.integer() for _ in range(reader.take(1)[0])]
        reader.finish()
        if not set(channels)<={1,2,3,4,5,6,7,8,9,10,12,14,15,16,17} or len(channels)!=len(set(channels)):
            raise ValueError('聊天频道设置无效。')
        with game.progression.transaction() as db:
            prefs=state(db,game.progression.cid,'native_panel_settings')
            prefs['chat_muted_channels']=channels
            save(db,game.progression.cid,'native_panel_settings',prefs)
        game._chat_muted_channels=set(channels)
        return packet(1175,[('array','number')],[channels])
    if mid==2622:
        page=reader.integer()
        reader.finish()
        if page<1:
            raise ValueError('好友助威页码无效。')
        p=game.progression
        with p.transaction(write=False) as db:
            friends=db.execute('''SELECT c.id,c.name FROM native_contacts f JOIN characters c ON c.id=f.target_id
                    WHERE f.character_id=? AND (f.group_id=1 OR f.group_id BETWEEN 3 AND 31)
                    AND NOT EXISTS(SELECT 1 FROM native_contacts blocked WHERE blocked.character_id=c.id
                        AND blocked.target_id=? AND blocked.group_id=2) ORDER BY c.id''',(p.cid,p.cid)).fetchall()
        # b82da269 displays nine contacts and only enables cheering for an eligible match.
        maximum=max(1,(len(friends)+8)//9)
        page=min(page,maximum)
        rows=[dict(id=r['id'],name=r['name'],rank=0,encourage=0,encouraged=0) for r in friends[(page-1)*9:page*9]]
        return packet(2614,['number','number',('array','friend_pk_friend')],[page,maximum,rows])
    if mid==1646:
        from zlib import crc32
        from native946_codec import record
        from native946_characters import scene_player, scene_actor_packet
        from native946_party import INSTANCE_SCENES, in_team_range
        cid=reader.integer()
        reader.integer()  # Cached client-side actor version.
        reader.finish()
        with game.party_service.lock:
            peer=game.party_service.online(cid)
            if (peer is None or peer is game or peer.battle or game.battle or
                game.character['map_id'] in INSTANCE_SCENES or not in_team_range(game,peer,96)):
                raise ValueError('当前视野内没有该玩家。')
            if peer.character.get('appearance',{}).get('mount_shape'):
                return scene_actor_packet(peer.character)
            values=scene_player(peer.character)
            revision=crc32(record('oci_player',values)) & 0x7fffffff
            return packet(1615,['oci_player','number'],[values,revision])
    if mid in (77, 1376):
        reader.finish()
        # Both public login groups terminate at this same game endpoint (server.native_ticket_reply).
        # No remote chat realm or paid-transfer destination is configured.
        if mid == 77:
            return packet(68, [('array', 'server_name_port_pair')], [[]])
        return packet(1187, [('array', 'host_pair')], [[]])
    p = game.progression
    if mid == 3828:
        host, target, item_id = reader.integer(), reader.integer(), reader.integer()
        reader.finish()
        if host != 0 or target != p.cid:
            raise ValueError('只能查看本服人物简介中已向你展示的装备。')
        return p.item_description(item_id, profile=True)
    if mid == 4277:
        mode = reader.take(1)[0]
        choices = [reader.integer() for _ in range(reader.take(1)[0])]
        reader.finish()
        if mode not in (1, 2) or (mode == 1 and choices) or not set(choices) <= REPLAY_GROUPS or len(set(choices)) != len(choices):
            raise ValueError('录像收录类型无效。')
        with p.transaction(write=mode == 2) as db:
            prefs = state(db, p.cid, 'native_panel_settings')
            if mode == 2:
                prefs['replay_groups'] = choices
                save(db, p.cid, 'native_panel_settings', prefs)
            if 'replay_groups' not in prefs:
                # The native panel has already opened using the client's own initial choices.
                return None
            return packet(4276, [('array', 'number')], [prefs['replay_groups']])
    flag = reader.integer()
    reader.finish()
    if flag not in (0, 1):
        raise ValueError('开关参数无效。')
    key, reply, kind = ('community_icon', 1731, 'byte') if mid == 1749 else ('guide_rank_hidden', 5126, 'number')
    with p.transaction() as db:
        prefs = state(db, p.cid, 'native_panel_settings')
        prefs[key] = flag
        save(db, p.cid, 'native_panel_settings', prefs)
    return packet(reply, [kind], [1-flag if mid==1749 else flag])
