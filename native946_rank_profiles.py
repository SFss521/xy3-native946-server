"""Native modern player rankings and their three drill-down requests."""
from native946_codec import packet
from native946_nice_ids import identity

PLAYER_BOARDS={1,3,4,8,10,11,12,13,18,19,29}
LIMIT=200


def dependent_rows(db,board):
    from native946_old_rankings import modern
    if board==14:
        result=[]
        for owner,child in modern(db,14,limit=LIMIT):
            rank,name,parent,direction,grade,score=child['info']
            result.append([rank,name,child['sid'],owner,identity(db,owner)['showid'],parent,grade,score,direction])
        return result
    from native946_guardian_chamber import AVAILABLE
    from native946_guardian_score import base_score,skill_score,equipment_score
    from native946_growth import species
    result=[]
    for row in db.execute('SELECT summons.*,c.name AS parent FROM summons JOIN characters c ON c.id=summons.character_id WHERE '+AVAILABLE):
        pet=dict(row)
        base=base_score(pet)
        skills=skill_score(db,pet)
        equipment=equipment_score(db,pet)
        owner=pet['character_id']
        result.append([0,str(pet['id']),pet['name'],species(pet['type'])['name'],owner,identity(db,owner)['showid'],
                       pet['parent'],base+skills+equipment,base,skills,equipment])
    result.sort(key=lambda row:(-row[7],row[4],int(row[1])))
    result=result[:LIMIT]
    for rank,row in enumerate(result,1):
        row[0]=rank
    return result


def rows(game,board):
    from native946_friends import Friends
    from native946_old_rankings import modern
    from native946_guardian_score import highest_score
    from native946_guilds import _membership
    from native946_progression import cultivation_evaluation
    from native946_tasks import grade_number
    if board in (14,28):
        with game.progression.transaction(write=False) as db:
            return dependent_rows(db,board)
    if board==7:
        from native946_guild_war_duels import guild_standings
        with game.progression.transaction(write=False) as db:
            return guild_standings(db,LIMIT)
    if board not in PLAYER_BOARDS:raise ValueError('当前榜单尚无本服排行。')
    with game.progression.transaction(write=False) as db:
        if board in (18,19):
            scores=db.execute('SELECT c.id,c.name,sum(u.score) score FROM native_fashion_used u '
                              'JOIN characters c ON c.id=u.character_id GROUP BY c.id ORDER BY score DESC,c.id LIMIT ?',(LIMIT,))
            return [[i,r['id'],identity(db,r['id'])['showid'],r['name'],*([0,'本机接入'] if board==19 else []),r['score']]
                    for i,r in enumerate(scores,1)]
        if board==29:
            ranked=[(r[0],highest_score(db,r[0])) for r in db.execute('SELECT DISTINCT character_id FROM summons')]
            ranked=sorted(((cid,score) for cid,score in ranked if score),key=lambda pair:(-pair[1],pair[0]))[:LIMIT]
        else:
            ranked=[(cid,record['info']) for cid,record in modern(db,board,limit=LIMIT)]
        result=[]
        friends=Friends(game)
        for position,(cid,values) in enumerate(ranked,1):
            character=friends.target(db,cid)
            person=friends.record(db,character)
            fields=[position,cid,person['showid'],person['name']]
            grade=grade_number(person['level'],person['rei'],person['fly'],person['feng'])
            if board==1:
                evaluation=cultivation_evaluation(r[0] for r in db.execute('SELECT level FROM cultivated_skills WHERE character_id=?',(cid,)))
                fields.extend((0,'本机接入',person['school'],person['icon'],grade,person['jing'],values[-1],evaluation,values[-1]))
            elif board in (13,29):
                fields.extend((person['icon'],values if board==29 else values[-1]))
            else:
                guild=_membership(db,cid)
                fields.extend((guild['guild_id'],guild['name']) if guild else (0,''))
                if board==3:fields.extend((grade,person['jing'],character['experience']))
                elif board==8:fields.extend((values[-2],values[-1],values[-3]))
                else:fields.append(int(values[-1]))
            result.append(fields)
        return result


def public_child(game,reader):
    from native946_role_society import baby,baby_property
    name=reader.string().decode('gb18030')
    owner=reader.integer()
    sid=reader.integer()
    reader.finish()
    with game.progression.transaction(write=False) as db:
        parent=db.execute('SELECT name FROM characters WHERE id=?',(owner,)).fetchone()
        if not parent or (name and parent['name']!=name):
            raise ValueError('榜单角色和孩子资料不匹配。')
        child=baby(db,owner,sid)
        if owner!=game.progression.cid:
            team=game.party_service.team(game.progression.cid,db)
            teammate=team and any(member['character_id']==owner for member in team['members'])
            if not teammate and not any(row[2]==sid and row[3]==owner for row in dependent_rows(db,14)):
                raise ValueError('该孩子未在公开排行或当前队伍中。')
        return baby_property(db,owner,child,shared=True)


def receive(game,mid,reader):
    from native946_observed_requests import profile_details
    from native946_progression import lua_data
    board,host,cid=reader.integer(),reader.integer(),reader.integer()
    item=reader.integer() if mid==3736 else None
    reader.finish()
    # The original friend window also calls get_user_detail with board 104.
    if board not in PLAYER_BOARDS and board!=104:raise ValueError('该榜单不提供人物资料。')
    if host!=0:raise ValueError('本服排行榜仅提供本服人物资料。')
    if mid==3736:
        if cid!=game.progression.cid:raise ValueError('该角色未公开装备明细。')
        return game.progression.item_description(item,profile=True,rank_board=board)
    info,rider,equipment,_=profile_details(game,host,cid,include_equipment=mid==3735)
    if mid==3735:
        return packet(3730,['number']*3+['profile_info',('array','crossrank_equipinfo')],[board,host,cid,info,equipment])
    ranking=next((row for row in rows(game,board) if row[1]==cid),[]) if board in PLAYER_BOARDS else []
    return packet(3734,['number']*3+['profile_info','crossrank_riderinfo','string'],[board,host,cid,info,rider,lua_data(ranking)])
