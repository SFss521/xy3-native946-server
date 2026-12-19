"""The nine billboard records and the earlier hero ranking window use separate native row formats."""
from datetime import datetime,timedelta
from time import monotonic
import json

from native946_codec import packet
from native946_nice_ids import identity
from native946_story_comments import table_wire
from native946_server_benefits import TZ

NPC=(2001,6171)
NAMES={1:'全服装备榜（本服）',3:'等级排行榜',4:'富豪榜',7:'帮派积分榜（本服季度先锋赛）',8:'殊勋排行榜',10:'一周祝福榜',11:'历史祝福榜',
       12:'接收祝福榜',13:'装备评价榜',14:'孩子排行榜'}
PAGE=10

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_rank_blessings(
        day TEXT NOT NULL,sender INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        recipient INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        count INTEGER NOT NULL,PRIMARY KEY(day,sender,recipient))''')

def sent_blessing(db,sender,recipient):
    today=datetime.now(TZ).date().isoformat()
    db.execute('INSERT INTO native_rank_blessings VALUES(?,?,?,1) ON CONFLICT(day,sender,recipient) DO UPDATE SET count=count+1',
               (today,sender,recipient))

def base_rows(db):
    return db.execute("""SELECT c.id,c.name,c.level,c.experience,c.race,c.role_id,c.gold+coalesce(b.balance,0) AS cash,
        coalesce(s.rebirth,0) AS rb,coalesce(s.ascension,0) AS asc,coalesce(s.sanctification,0) AS holy,coalesce(g.name,'') AS guild
        FROM characters c LEFT JOIN cultivation_state s ON s.character_id=c.id LEFT JOIN npc_bank_accounts b ON b.character_id=c.id
        LEFT JOIN native_guild_members m ON m.character_id=c.id LEFT JOIN native_guilds g ON g.id=m.guild_id""").fetchall()

def progression_order(c):
    return c['holy'],c['asc'],c['rb'],c['level'],c['experience']

def level_text(c):
    label=(f"{c['holy']}封" if c['holy'] else f"{c['asc']}飞" if c['asc'] else f"{c['rb']}转" if c['rb'] else '')
    return label+str(c['level'])+'级'

def old_records(db,index):
    if not 1<=index<=9:raise ValueError('请选择原版九个榜单之一。')
    source=base_rows(db)
    race=index-1 if index in (2,3,4) else index-6 if index in (7,8,9) else None
    if race:source=[c for c in source if c['race']==race]
    if index<=4:
        ordered=sorted(source,key=lambda c:(progression_order(c),-c['id']),reverse=True)
        score=lambda c:level_text(c)+' '+str(c['experience'])+'经验'
    elif index==5:
        ordered=sorted(source,key=lambda c:(-c['cash'],c['id']))
        score=lambda c:str(c['cash'])+'两'
    else:
        wins=dict(db.execute('SELECT character_id,count(*) FROM battle_results WHERE victory=1 GROUP BY character_id'))
        ordered=sorted((c for c in source if c['id'] in wins),key=lambda c:(-wins[c['id']],c['id']))
        score=lambda c:str(wins[c['id']])+'胜'
    return [dict(id=c['id'],showid=identity(db,c['id'])['showid'],name=c['name'],score=score(c)) for c in ordered[:100]]

def menu(game,nid):
    from native946_npc_services import NpcServices
    if (NpcServices(game).validate(nid)['scene_id'],nid)!=NPC:raise ValueError('请到长安的京城一榜查看。')
    return packet(1183,['string'],['dlg_npc_chat']),packet(1326,['number','string'],[1,'{}'])

def equipped(db,cid):
    from native946_inventory import active_page
    from native946_equipment import records
    from native946_equipment_score import equipped_total
    from native946_progression import GEAR
    page=active_page(db,cid)
    items=[dict(r) for r in db.execute('SELECT id,type,page,slot FROM inventory WHERE character_id=? AND page=?',(cid,page))]
    return equipped_total(db,cid,dict(equipment_page=page,items=items,equipment=records(db,cid)),GEAR)

def modern(db,index,limit=100):
    from native946_achievements import progress_profile
    if index not in NAMES:raise ValueError('这项排行尚无已接入的本服结算记录。')
    if index==7:
        from native946_guild_war_duels import guild_standings
        return [(row[1],dict(userid=row[1],sid=0,info=[row[0],*row[2:]])) for row in guild_standings(db,limit)]
    rows=[]
    if index in (10,11,12):
        start=datetime.now(TZ).date()
        monday=(start-timedelta(days=start.weekday())).isoformat()
        source='recipient' if index==12 else 'sender'
        sql='SELECT '+source+',SUM(count) FROM native_rank_blessings'+(' WHERE day>=?' if index==10 else '')+' GROUP BY '+source
        blessings=dict(db.execute(sql,(monday,) if index==10 else ()))
    for c in base_rows(db):
        cid=c['id'];name=c['name'];show=identity(db,cid)['showid'];guild=c['guild'];sid=0
        if index==3:
            key=progression_order(c);cols=[name,show,guild,level_text(c)]
        elif index==4:
            key=(c['cash'],);cols=[name,show,guild,str(c['cash'])]
        elif index in (1,13):
            value=equipped(db,cid)
            if not value:continue
            from native946_characters import ROLES
            key=(value,);cols=(['本服'] if index==1 else [])+[name,show,ROLES[str(c['role_id'])]['name'],value]
        elif index==8:
            data,claimed,pending=progress_profile(db,cid)
            key=(data['achieve_value'],data['fans_num'])
            from native946_achievements import REWARDS
            earned=claimed|pending
            best=max(earned,key=lambda a:(REWARDS[a]['achieve_value'],a)) if earned else None
            cols=[name,guild,REWARDS[best]['name'] if best else '',*key]
        elif index==14:
            for child in db.execute('SELECT id,value FROM native_babies WHERE character_id=?',(cid,)):
                from native946_role_battle import child_values
                b=json.loads(child['value'])
                values=child_values(b).values()
                direction=max(1,min(4,b.get('main',1)))
                val=sum(values)
                rows.append(((val,b['grade']),cid,child['id'],[b['name'],name,['气质','内力','耐力','墨意'][direction-1],b['grade'],val]))
            continue
        else:
            value=blessings.get(cid,0)
            if not value:continue
            key=(value,);cols=[name,show,guild,value]
        rows.append((key,cid,sid,cols))
    rows.sort(key=lambda r:(r[0],-r[1],-r[2]),reverse=True)
    return [(cid,dict(userid=cid,sid=sid,info=[pos,*cols])) for pos,(_,cid,sid,cols) in enumerate(rows[:limit],1)]

def receive(game,mid,r):
    index=r.integer();page=r.integer() if mid==1536 else 1;r.finish()
    p=game.progression
    with p.transaction(write=False) as db:
        if mid==22:return packet(20,['number',('array','billboard_info')],[index,old_records(db,index)])
        owner=p.cid
        if index==7:
            from native946_guilds import _membership
            member=_membership(db,p.cid)
            owner=member['guild_id'] if member else None
        saved=getattr(game,'_old_rank_page',None)
        if mid==1535 or not saved or saved[0]!=index or saved[1]<=monotonic():
            rows=modern(db,index)
            game._old_rank_page=(index,monotonic()+30,rows)
        else:rows=saved[2]
    maximum=max(1,(len(rows)+PAGE-1)//PAGE)
    if mid==1535:
        place=next((i for i,(cid,_) in enumerate(rows,1) if cid==owner),0)
        header=NAMES[index]+('，您当前排名第'+str(place)+'。' if place else '，您当前未上榜。')
        return packet(1533,['number','number','string','number'],[index,place,header,maximum])
    if not 1<=page<=maximum:raise ValueError('排行榜页码超出范围。')
    body=[table_wire(row) for _,row in rows[(page-1)*PAGE:page*PAGE]]
    return packet(1534,['number','number','number',('array','string')],[index,maximum,page,body])
