"""Team mentor points, the 946 warmhearted badge, and the native guardian offer window."""
import json
from pathlib import Path
from secrets import token_hex
from time import monotonic
from native946_codec import packet,text_notice

RULE=json.loads(Path(__file__).with_name('native946_guardian_merit_rules.json').read_text('utf8'))
NPC=tuple(RULE['npc'])
BADGE=RULE['badge']['id']
ITEMS={str(BADGE):{k:v for k,v in RULE['badge'].items() if k!='id'}}
OFFERS={r['Type']:r for r in RULE['offers']}

def ledger(db,cid):
    from native946_role_systems import state
    return state(db,cid,'mentor_merit',dict(points=0,lifetime=0))

def award_victory(db,battle,cid,drops):
    """Called only inside a newly inserted outdoor victory receipt, before inventory settlement."""
    from native946_role_systems import save
    from native946_mentorship import share_win
    share_win(db,battle,cid)
    if cid!=battle.leader or len(battle.games)<2 or battle.sparring:return 0
    fighters=battle.state['fighters']
    leader=fighters[cid]
    if leader['level']<RULE['leader_level']:return 0
    owner=battle.games[cid].progression.owner
    trainees={g.progression.owner for other,g in battle.games.items() if other!=cid and g.progression.owner!=owner
              and RULE['novice_min']<=fighters[other]['level']<=leader['level']-RULE['level_gap']
              and fighters[other]['cultivation_state']['rebirth']<=RULE['novice_max_rebirth']}
    amount=len(trainees)
    if amount:
        value=ledger(db,cid)
        new=value['lifetime']+amount
        badges=new//RULE['badge_points']-value['lifetime']//RULE['badge_points']
        value.update(points=value['points']+amount,lifetime=new)
        save(db,cid,'mentor_merit',value)
        if badges:drops[BADGE]=drops.get(BADGE,0)+badges
    return amount

def open_shop(game,nid):
    from native946_npc_services import NpcServices
    npc=NpcServices(game).validate(nid)
    if game.battle or (npc['scene_id'],nid)!=NPC:raise ValueError('请与灵兽大仙当面交谈。')
    game._merit_shop=(token_hex(12),monotonic()+180)
    with game.progression.transaction(write=False) as db:points=ledger(db,game.progression.cid)['points']
    return (packet(1183,['string'],['dlg_npc_chat']),text_notice(
        f'本服功德 {points}。达到{RULE["leader_level"]}级的队长，带不同账号、至少{RULE["novice_min"]}级、低自己{RULE["level_gap"]}级及以上且至多一转的队员在练功区取胜。每个符合条件的账号加1功德，每累计{RULE["badge_points"]}功德得1枚热心腰牌。'),
        packet(695,['number','number'],[37,points]),packet(1823,['number',('array','gongde_sale_summon')],[nid,RULE['offers']]))

def buy(game,r):
    from native946_npc_services import NpcServices
    from native946_mall_bags import pages
    from native946_inventory_features import consume
    from native946_inventory_locks import records
    from native946_player_market import cash
    from native946_role_systems import save
    nid,kind=r.integer(),r.integer();r.finish()
    token,until=getattr(game,'_merit_shop',('',0))
    if not token or monotonic()>=until or nid!=NPC[1] or game.battle or kind not in OFFERS:
        raise ValueError('请重新向灵兽大仙选择在售守护。')
    if NpcServices(game).validate(nid)['scene_id']!=NPC[0]:raise ValueError('请与灵兽大仙当面交谈。')
    p=game.progression;cost=OFFERS[kind]
    with p.transaction() as db:
        value=ledger(db,p.cid)
        if value['points']<cost['Gongde']:raise ValueError('认领所需功德不足。')
        want=cost['YaoPai']
        if want:
            slots=pages(db,p.cid);locked=records(db,p.cid)
            for item in db.execute('SELECT * FROM inventory WHERE character_id=? AND type=? ORDER BY page,slot',(p.cid,BADGE)):
                if item['page'] not in slots or item['id'] in locked:continue
                used=min(want,item['amount'])
                consume(db,p.cid,item['id'],used)
                want-=used
                if not want:break
            if want:raise ValueError('请在背包备足可用的热心腰牌。')
        cash(db,p.cid,-cost['Price'])
        sid=game.summons.acquire(kind,'merit-shop:'+token)
        value['points']-=cost['Gongde']
        save(db,p.cid,'mentor_merit',value)
    game._merit_shop=('',0)
    return game.defer_packets(lambda:(*p.attribute_packets(),*p.item_packets(),*game.summons.sync(),
                                       *game.summons.info_packets(sid),text_notice('功德守护已加入携带栏。')))
