"""Local weekly pioneer matches, settled from the server's real battle outcome."""
from time import monotonic, time
from native946_codec import packet, text_notice
from native946_guild_war_teams import PAGE_SIZE, roster, week_start
from native946_nice_ids import identity
from native946_player_market import cash, stall_open
from native946_role_systems import require
from native946_storage import transaction
from native946_world import INSTANCE_SCENES

# 本服周赛：两支已报名队伍配对，一场实际完成的先锋单挑决胜。
# 双方都进入本场并应战。开场即退、断线、拒绝和过期都不产生赛果或收益。
WIN_SCORE, LOSS_SCORE = 3, 1
WIN_CASH, LOSS_CASH = 1000, 250
WIN_EXP, LOSS_EXP = 10000, 2500
CHALLENGE_TIMEOUT = 30
CHALLENGE_INTERVAL = 600
REQUESTS = {2375,2376,2377,2378,2379,2383,2391,2422,3674,3675}
WRITES = {2391,3674}
LIVE = {2375,2376,2377}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squad_fixtures (
        id INTEGER PRIMARY KEY AUTOINCREMENT, week INTEGER NOT NULL, red INTEGER NOT NULL, blue INTEGER NOT NULL,
        red_name TEXT NOT NULL, blue_name TEXT NOT NULL, winner INTEGER, ended INTEGER,
        UNIQUE(week,red), UNIQUE(week,blue), CHECK(red!=blue))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squad_scores (
        fixture INTEGER NOT NULL REFERENCES native_war_squad_fixtures(id) ON DELETE CASCADE,
        cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, name TEXT NOT NULL,
        nice_id INTEGER NOT NULL, guild INTEGER NOT NULL, guild_name TEXT NOT NULL,
        squad INTEGER NOT NULL, slot INTEGER NOT NULL, office INTEGER NOT NULL, side INTEGER NOT NULL,
        score INTEGER NOT NULL, xp INTEGER NOT NULL, money INTEGER NOT NULL, kills INTEGER NOT NULL,
        deaths INTEGER NOT NULL, claimed INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(fixture,cid))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squad_milestones (
        cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 6),
        claimed_at INTEGER NOT NULL, PRIMARY KEY(cid,tier))''')
    from native946_war_view import schema as view_schema
    view_schema(db)
    db.execute('CREATE INDEX IF NOT EXISTS native_war_squad_unclaimed ON native_war_squad_scores(cid,claimed)')
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_squad_cancel_unplayed AFTER DELETE ON native_war_squads
                  BEGIN DELETE FROM native_war_squad_fixtures WHERE ended IS NULL AND (red=OLD.id OR blue=OLD.id); END''')


def pair_registered(db, week):
    waiting = db.execute('''SELECT s.id,s.name FROM native_war_squads s WHERE s.signed_week=? AND NOT EXISTS
        (SELECT 1 FROM native_war_squad_fixtures f WHERE f.week=? AND s.id IN (f.red,f.blue)) ORDER BY s.id''',
        (week,week)).fetchall()
    for red,blue in zip(waiting[::2],waiting[1::2]):
        db.execute('INSERT INTO native_war_squad_fixtures(week,red,blue,red_name,blue_name) VALUES(?,?,?,?,?)',
                   (week,red['id'],blue['id'],red['name'],blue['name']))


def team_for(db, cid):
    return db.execute('''SELECT s.* FROM native_war_squads s JOIN native_war_squad_members m ON m.squad=s.id
                         WHERE m.cid=?''',(cid,)).fetchone()


def fixture_for(db, team, week):
    if not team:
        return None
    return db.execute('SELECT * FROM native_war_squad_fixtures WHERE week=? AND ? IN (red,blue)',
                      (week,team['id'])).fetchone()


def representative(db, squad):
    row = db.execute('''SELECT coalesce((SELECT cid FROM native_war_squad_members WHERE squad=s.id AND pioneer=1),
                              s.captain) FROM native_war_squads s WHERE s.id=?''',(squad,)).fetchone()
    return row[0] if row else None


def bracket(db, week, step, page):
    require(step==1,'本服本周先锋赛只有一轮。')
    rows = db.execute('SELECT * FROM native_war_squad_fixtures WHERE week=? ORDER BY id',(week,)).fetchall()
    total = max(1,(len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
    require(1<=page<=total,'对阵页码无效。')
    data = [dict(last_vs_node=0,att_name=r['red_name'],def_name=r['blue_name'],winner=r['winner'] or 0)
            for r in rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE]]
    return packet(2374,['number',('array','vs_info'),'number','number','byte'],[1,data,page,total,0])


def score_rows(db, fixture):
    if fixture is None:
        return []
    return [dict(monster=0,office=r['office'],kill=r['kills'],user_nice_id=r['nice_id'],
                 in_fight_scene=0,user_id=r['cid'],user_name=r['name'],boss=0,pkwin=int(r['score']==WIN_SCORE),
                 org_name=r['guild_name'],score=r['score'],org_side=r['side'],die=r['deaths'])
            for r in db.execute('SELECT * FROM native_war_squad_scores WHERE fixture=? ORDER BY score DESC,cid',(fixture,))]


def standings(db, member, slot, page, last):
    require(page==1,'当前战报只有一页。')
    cid,guild=member['character_id'],member['guild_id']
    if last:
        require(slot in (1,2),'战队位置无效。')
        row=db.execute('''SELECT s.fixture FROM native_war_squad_scores s JOIN native_war_squad_fixtures f ON f.id=s.fixture
                          WHERE s.guild=? AND s.slot=? ORDER BY f.ended DESC,f.id DESC LIMIT 1''',(guild,slot)).fetchone()
        return packet(3504,['byte',('array','org_rank2021'),'number','number'],
                      [slot,score_rows(db,row[0] if row else None),1,1])
    team=team_for(db,cid)
    f=fixture_for(db,team,week_start(int(time())))
    data=score_rows(db,f['id'] if f else None)
    mine=next(((pos,r) for pos,r in enumerate(data,1) if r['user_id']==cid),None)
    rank,r=mine if mine else (0,{})
    won=r.get('pkwin',0)
    xp=(WIN_EXP if won else LOSS_EXP) if mine else 0
    return packet(3505,['number']*4+[('array','org_rank2021')]+['number']*5,
                  [r.get('kill',0),r.get('die',0),rank,xp,data,1,1,0,0,won])


def available(db, service, game):
    from native946_guilds import _membership
    cid=game.progression.cid
    require(service.online(cid) is game and not game.battle and not getattr(game,'_war_view',None) and game.character['map_id'] not in INSTANCE_SCENES,
            '请在普通场景结束其他战斗或副本后进入。')
    require(not service.team(cid,db) and cid not in getattr(service,'trades',{}) and not stall_open(game),
            '请先退出普通队伍、收摊并结束交易。')
    require(_membership(db,cid),'当前帮派已失效。')


def live(game, mid, flag):
    """Both clients may switch scene or disconnect after the challenge was sent."""
    from native946_sparring import SparringBattle
    from native946_wilderness import enter_shared_battle
    svc=game.party_service
    cid=game.progression.cid
    with svc.lock:
        with transaction(svc.database,write=False) as db:
            available(db,svc,game)
            team=team_for(db,cid)
            match=fixture_for(db,team,week_start(int(time())))
            require(match and match['ended'] is None,'本周尚未配对或这场比赛已经结束。')
            match_id=match['id']
            side=1 if match['red']==team['id'] else 2
            own=representative(db,team['id'])
            if mid==2376:
                require(flag in (0,1),'帮战类型无效。')
                game._pioneer_ring=match_id
                return (packet(2365,['byte','number','number','byte'],[side,0,0,int(cid==own)]),
                        text_notice('本服每周由两队先锋各出一人决胜，未指定先锋由队长出场。双方须在线进入本场。'))
            require(cid==own and getattr(game,'_pioneer_ring',None)==match_id,'请由本队先锋先进入本场。')
            other_id=representative(db,match['blue'] if side==1 else match['red'])
            if mid==2375:
                challenge=getattr(game,'_pioneer_challenge',None)
                require(challenge and challenge[:2]==(match_id,other_id) and challenge[2]>monotonic(),'挑战已失效。')
                require(flag in (1,2),'应战选择无效。')
                if flag==2:
                    game._pioneer_challenge=None
                    challenger=svc.online(other_id)
                    if challenger:svc.enqueue(challenger,text_notice('对方已婉拒本场挑战。'))
                    return (text_notice('已拒绝应战。'),)
            other=svc.online(other_id)
            require(other is not None and getattr(other,'_pioneer_ring',None)==match_id,'对方先锋尚未在线进入本场。')
            available(db,svc,other)
            require(game.character['owner']!=other.character['owner'],'本服周赛须由两个不同账号出战。')
            if mid==2377:
                previous=getattr(game,'_pioneer_challenge_sent',None)
                require(not previous or previous[0]!=match_id or previous[1]<=monotonic(),'同一场挑战每十分钟可发起一次。')
                other._pioneer_challenge=(match_id,cid,monotonic()+CHALLENGE_TIMEOUT)
                game._pioneer_challenge_sent=(match_id,monotonic()+CHALLENGE_INTERVAL)
                svc.enqueue(other,packet(2366,['number'],[CHALLENGE_TIMEOUT]))
                return (text_notice('先锋挑战已送达。'),)
        def build():
            battle=SparringBattle(other,game)
            battle.guild_fixture_id=match_id
            from native946_war_view import begin_recording
            begin_recording(battle)
            return battle
        enter_shared_battle((other,game),build)
        game._pioneer_challenge=other._pioneer_challenge=None
        return svc.drain(game)


def settle(battle):
    """The ordinary battle engine determined a surviving camp; leaving alone earns nothing."""
    winning_camp=battle.state.get('winning_camp')
    if winning_camp is None or not (battle.state.get('victory') or battle.state.get('defeat')):
        return
    with transaction(battle.service.database,write=True) as db:
        f=db.execute('SELECT * FROM native_war_squad_fixtures WHERE id=?',(battle.guild_fixture_id,)).fetchone()
        if not f or f['ended'] is not None:
            return
        entrants=[]
        for cid,game in battle.games.items():
            team=team_for(db,cid)
            if not team or team['id'] not in (f['red'],f['blue']) or representative(db,team['id'])!=cid:
                return
            guild=db.execute('SELECT name FROM native_guilds WHERE id=?',(team['guild'],)).fetchone()
            win=battle.state['fighters'][cid]['camp']==winning_camp
            side=1 if team['id']==f['red'] else 2
            pioneer=db.execute('SELECT pioneer FROM native_war_squad_members WHERE cid=?',(cid,)).fetchone()[0]
            office=int(team['captain']==cid)+2*pioneer
            opposing=next(player for player in battle.games if player!=cid)
            kills=int(battle.state['fighters'][opposing]['hp']<=0)
            deaths=int(battle.state['fighters'][cid]['hp']<=0)
            entrants.append((f['id'],cid,game.character['name'],identity(db,cid)['showid'],team['guild'],guild[0],
                             team['id'],team['slot'],office,side,WIN_SCORE if win else LOSS_SCORE,
                             WIN_EXP if win else LOSS_EXP,WIN_CASH if win else LOSS_CASH,kills,deaths))
        if len({row[9] for row in entrants})!=2:
            return
        side=next(row[9] for row in entrants if row[10]==WIN_SCORE)
        db.execute('UPDATE native_war_squad_fixtures SET winner=?,ended=? WHERE id=?',(side,int(time()),f['id']))
        db.executemany('''INSERT INTO native_war_squad_scores
            (fixture,cid,name,nice_id,guild,guild_name,squad,slot,office,side,score,xp,money,kills,deaths) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',entrants)
        from native946_war_view import save_recording
        save_recording(db,battle)


# dlg_new_org_fight_reward, 946 archive 8da783bd. Experience and the Tongbao amount are local.
# (wins required, experience, tongbao, item id, amount). The last three use the best streak.
MILESTONES = ((3,30000,3000,0,0),(5,50000,0,46988,1),(10,100000,0,47020,1),
              (3,30000,0,47022,1),(5,50000,0,47020,1),(8,80000,0,47022,5))


def milestone_record(db,cid):
    wins=best=current=0
    for row in db.execute('''SELECT s.score FROM native_war_squad_scores s JOIN native_war_squad_fixtures f ON f.id=s.fixture
                             WHERE s.cid=? ORDER BY f.ended,f.id''',(cid,)):
        if row['score']==WIN_SCORE:
            wins+=1
            current+=1
            best=max(current,best)
        else:
            current=0
    taken={r[0] for r in db.execute('SELECT tier FROM native_war_squad_milestones WHERE cid=?',(cid,))}
    return (wins,best),taken


def milestone_panel(record):
    counts,taken=record
    return packet(3673,[('array','number'),('array','number')],[counts,[int(i in taken) for i in range(1,7)]])


def claim_milestone(game,db,index):
    from native946_inventory_features import give
    p=game.progression
    require(1<=index<=len(MILESTONES),'胜场奖励档位无效。')
    counts,taken=milestone_record(db,p.cid)
    if index in taken:
        return milestone_panel((counts,taken))
    need,xp,tongbao,item,amount=MILESTONES[index-1]
    require(counts[int(index>3)]>=need,'未达到这一档的实际胜场或连胜要求。')
    if item:
        give(db,p,item,amount,bound=True)
    if tongbao:
        db.execute('INSERT INTO cultivation_state(character_id,tongbao) VALUES(?,?) ON CONFLICT(character_id) '
                   'DO UPDATE SET tongbao=tongbao+excluded.tongbao',(p.cid,tongbao))
    db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(xp,p.cid))
    db.execute('INSERT INTO native_war_squad_milestones VALUES(?,?,?)',(p.cid,index,int(time())))
    reply=milestone_panel((counts,taken|{index}))
    return game.defer_packets(lambda:(*p.attribute_packets(),*p.item_packets(),reply),fallback=(reply,))


def guild_standings(db,limit):
    from datetime import datetime, timedelta, timezone
    # This realm ranks actual squad matches within each local calendar quarter.
    moment=datetime.fromtimestamp(time(),timezone(timedelta(hours=8)))
    start=int(moment.replace(month=1+3*((moment.month-1)//3),day=1,hour=0,minute=0,second=0,microsecond=0).timestamp())
    results=db.execute('''SELECT g.id,g.name,c.name captain,g.grade,sum(s.score) points,count(DISTINCT f.id) fights
              FROM native_war_squad_scores s JOIN native_war_squad_fixtures f ON f.id=s.fixture
              JOIN native_guilds g ON g.id=s.guild JOIN characters c ON c.id=g.master
              WHERE f.ended BETWEEN ? AND ? GROUP BY g.id ORDER BY points DESC,fights DESC,g.id LIMIT ?''',
              (start,int(moment.timestamp()),limit))
    return [[pos,*row] for pos,row in enumerate(results,1)]


def receive(game,mid,reader):
    flag=reader.take(1)[0] if mid in (2375,2376,2422) else None
    index=reader.integer() if mid==3674 else None
    step=reader.integer() if mid==2379 else None
    page=reader.integer() if mid in (2378,2379,2383,2422) else None
    if mid==2379:
        require(reader.take(1)[0] in (0,1),'对阵图类型无效。')
    reader.finish()
    if mid in LIVE:
        return game.defer_packets(lambda:live(game,mid,flag))
    p=game.progression
    week=week_start(int(time()))
    with p.transaction(write=mid in WRITES) as db:
        if mid==3675:
            return milestone_panel(milestone_record(db,p.cid))
        if mid==3674:
            require(not game.battle,'请先结束当前战斗。')
            return claim_milestone(game,db,index)
        if mid==2391:
            require(not game.battle,'请先结束当前战斗。')
            rewards=db.execute('SELECT coalesce(sum(xp),0),coalesce(sum(money),0) FROM native_war_squad_scores '
                               'WHERE cid=? AND claimed=0',(p.cid,)).fetchone()
            xp,money=rewards
            require(xp or money,'尚无已完成且可领取的本服先锋赛奖励。')
            cash(db,p.cid,money)
            db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(xp,p.cid))
            db.execute('UPDATE native_war_squad_scores SET claimed=1 WHERE cid=? AND claimed=0',(p.cid,))
            result=text_notice(f'已领取本服先锋赛奖励：{xp}点经验、{money}两。')
            return game.defer_packets(lambda:(*p.attribute_packets(),result),fallback=(result,))
        from native946_guilds import _membership
        member=_membership(db,p.cid)
        require(member,'请先加入帮派。')
        if mid==2379:return bracket(db,week,step,page)
        if mid in (2383,2422):return standings(db,member,flag,page,mid==2422)
        team=team_for(db,p.cid)
        require(team,'你尚未加入战队。')
        return roster(db,team,p.cid,page,False,week)
