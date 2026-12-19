"""Classic guardian storage managed at a town warehouse, distinct from sale counters."""
from time import monotonic
from native946_codec import packet
from native946_story_comments import table_wire


def capacity(db,cid):
    from native946_npc_services import DATA
    rule=DATA['guardian_storage']
    row=db.execute("SELECT value FROM cosmetic_features WHERE character_id=? AND key='guardian_storage_slots'",(cid,)).fetchone()
    return max(rule['initial_slots'],min(rule['maximum_slots'],row[0])) if row else rule['initial_slots']


def listing(game,db):
    from native946_guardian_chamber import NOT_RELEASED
    from native946_canjun_roster import helpers
    from native946_guardian_ui import marks
    from native946_trade import guardian_block
    cid=game.progression.cid
    carried=[]
    stored=[]
    for pet in db.execute('''SELECT summons.*,w.summon_id stored FROM summons
            LEFT JOIN native_guardian_storage w ON w.summon_id=summons.id
            WHERE character_id=? AND NOT EXISTS(SELECT 1 FROM native_guardian_shop_stock WHERE summon_id=summons.id)
            AND NOT EXISTS(SELECT 1 FROM native_canjun_slots a WHERE a.helper=summons.id)
            AND '''+NOT_RELEASED+' ORDER BY summons.id',(cid,)):
        row=dict(Id=pet['id'],Type=pet['type'],Name=pet['name'],Mark=marks(db,pet['id']),
                 ArmyList={slot:dict(Type=h['type']) for slot,h in helpers(db,pet['id']).items()},CanTrade=int(not guardian_block(db,pet)))
        (stored if pet['stored'] else carried).append(row)
    return packet(4597,['string','string','number'],[table_wire(carried),table_wire(stored),capacity(db,cid)])


def open_at(game,nid):
    from native946_npc_services import NpcServices
    npc=NpcServices(game).validate(nid,'storage')
    with game.progression.transaction(write=False) as db:
        panel=listing(game,db)
    game.npc_service_session=dict(kind='guardian_storage',npc=nid,scene=npc['scene_id'],expires=monotonic()+600)
    return game.close_npc_dialogue(),panel


def validate_session(game):
    from native946_npc_services import NpcServices
    return NpcServices(game)._session('guardian_storage')


def validate_expansion(game,db,page,line):
    from native946_npc_services import DATA
    validate_session(game)
    current=capacity(db,game.progression.cid)
    if page!=0 or line!=current+1 or line>DATA['guardian_storage']['maximum_slots']:
        raise ValueError('仓库格数已变化或已达上限，请重新打开。')
    return current


def receive(game,mid,r):
    from native946_canjun import property_packet, progress
    from native946_canjun_roster import helpers, leader
    from native946_guardian_chamber import carried_count
    from native946_guardian_ui import GuardianUI
    from native946_mall_bags import summon_limit
    from native946_player_market import is_held
    operation=r.take(1)[0]
    sid=r.integer()
    army_index=r.integer() if mid==4599 else None
    r.finish()
    validate_session(game)
    cid=game.progression.cid
    with game.progression.transaction(write=mid==4600) as db:
        saved=db.execute('''SELECT s.id FROM summons s JOIN native_guardian_storage w ON w.summon_id=s.id
                            WHERE s.id=? AND s.character_id=?''',(sid,cid)).fetchone()
        if mid==4599:
            if not saved:raise ValueError('请选择本人已寄存的守护。')
            if operation==2 and army_index==0:return GuardianUI(game).public_information(sid)
            if operation==3 and army_index in (1,2):
                pet=helpers(db,sid).get(army_index)
                if not pet:raise ValueError('此位置没有已登记的参军。')
                return property_packet(sid,pet['type'],pet['type'],pet,stage=progress(db,cid)['stage'])
            raise ValueError('守护仓库查看方式无效。')
        if operation==1:
            pet=game.summons._owned(db,sid)
            if leader(db,sid):raise ValueError('参军随主守护一同寄存。')
            if pet['fight'] or pet['show']:
                raise ValueError('请先让守护休息并取消展示。')
            if is_held(db,2,sid):
                raise ValueError('请先撤回该守护的交易挂牌。')
            if db.execute('SELECT 1 FROM native_team_guardian_assists WHERE summon_id=?',(sid,)).fetchone():
                raise ValueError('请先将该守护撤出队伍助战位。')
            from native946_mount_stunts import load_controls
            if sid in load_controls(db,cid):
                raise ValueError('请先解除该守护的坐骑管制。')
            used=db.execute('''SELECT count(*) FROM native_guardian_storage w JOIN summons s ON s.id=w.summon_id
                               WHERE s.character_id=?''',(cid,)).fetchone()[0]
            if used>=capacity(db,cid):raise ValueError('守护仓库已满。')
            db.execute('INSERT INTO native_guardian_storage(summon_id) VALUES(?)',(sid,))
        elif operation==2:
            if not saved:raise ValueError('请选择本人已寄存的守护。')
            if carried_count(db,cid)+1+len(helpers(db,sid))>summon_limit(db,cid):raise ValueError('守护携带栏剩余位置不足。')
            db.execute('DELETE FROM native_guardian_storage WHERE summon_id=?',(sid,))
        else:
            raise ValueError('守护仓库存取操作无效。')
    update=packet(4598,['byte','number'],[operation,sid])
    return game.defer_packets(lambda:(update,*game.summons.sync()),fallback=(update,))
