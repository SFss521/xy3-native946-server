"""946 queries and reward claims backed by the local guild league."""
from datetime import datetime, timedelta

from native946_codec import packet, text_notice
from native946_guild_war_league import (
    CHECK_IN_MINUTES, ENTRY_XP, WIN_XP, ZONE, local_season, match_for, result_rows, standings,
)
from native946_story_comments import table_wire

REQUESTS = {3848, 3851, 3852, 3858, 3859, 3871, 3872, 3873, 3878, 3880, 4172}
SERVER_BOARD, DAILY_REWARD, OPEN_REWARDS = 4, 4, 3
CAN_GET = 1
LEAGUE_TYPE = 1
REWARD_DAYS = 35
SEASON_PRIZES = {1:30_000,2:20_000,3:10_000}


def page(rows, first, last):
    if not 1 <= first <= last or last-first >= 20:
        raise ValueError('帮战查询页码无效。')
    return rows[first-1:last]


def status_for(row, guild):
    return (1 if row['winner']==guild else 2) if row['winner'] else None


def board_row(row):
    return dict(Rank=row['rank'], KRank=0, OrgId=row['guild'], OrgName=row['name'], ServerName='本服',
                GroupType=1, Count=row['played'], Win=row['wins'], Lose=row['losses'], Score=row['points'],
                NetScore=row['net'], XScore=row['score'], AnnualScore=0)


def recent_season(db, now):
    return local_season(db, now) or db.execute('''SELECT s.* FROM native_guild_war_seasons s
       JOIN native_league_seasons l ON l.season=s.id WHERE s.signup_at<=? ORDER BY s.signup_at DESC LIMIT 1''',
       (now,)).fetchone()


def ranked_season(db, sid):
    if not db.execute('SELECT 1 FROM native_league_matches WHERE season=? AND settled IS NOT NULL LIMIT 1', (sid,)).fetchone():
        previous = db.execute('''SELECT season FROM native_league_seasons WHERE settled=1 AND season<?
                             ORDER BY season DESC LIMIT 1''', (sid,)).fetchone()
        if previous:
            return previous['season']
    return sid


def matchup(db, guild, season, now, tab, first, last):
    if tab not in (1, 2, 3):
        raise ValueError('帮战日期标签无效。')
    local = datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    day = local + timedelta(days=4-local.weekday()+tab-1)
    stamp = int(day.timestamp())
    rows = db.execute('''SELECT * FROM native_league_matches WHERE season=? AND starts>=? AND starts<?
                        ORDER BY starts,id''', (season['id'], stamp, stamp+86400)).fetchall()
    data, mine = [], {}
    ranks = {row['guild']:row['rank'] for row in standings(db, season['id'])}
    for row in rows:
        pair = [dict(OrgName=row[side+'_name'], OrgId=row[side], ServerName='本服',
                     IsWin=status_for(row,row[side]), SRank=ranks.get(row[side],0)) for side in ('red','blue')]
        data.append(pair)
        if guild in (row['red'],row['blue']):
            mine = pair
    return packet(3846,['byte','byte','number','number','number','string','string'],
                  [tab,LEAGUE_TYPE,first,last,len(data),table_wire(page(data,first,last)),table_wire(mine)])


def league_main(db, member, season, now):
    from native946_guild_war import _signed
    guild = member['guild_id']
    ranked = {r['guild']:r for r in standings(db,season['id'])}
    rank = ranked.get(guild)
    signed = _signed(db,season['id'],guild)
    opening = season['signup_at'] <= now < season['signup_until']
    button = 0
    if opening and member['master']==member['character_id'] and member['grade']>=2:
        button = 2 if signed else 1
    match = match_for(db,guild,season['id'],now)
    count = db.execute('SELECT count(*) FROM native_guild_members WHERE guild_id=?',(guild,)).fetchone()[0]
    own = dict(OrgId=guild,OrgName=member['name'],OrgCount=count,Rank=rank['rank'] if rank else 0,
               Score=rank['points'] if rank else 0,ServerName='本服')
    foe = {}
    title = '本服帮战 · 周五20:30开战'
    if match:
        side = 'blue' if guild==match['red'] else 'red'
        foe_count = db.execute('SELECT count(*) FROM native_guild_members WHERE guild_id=?',(match[side],)).fetchone()[0]
        foe_rank = ranked.get(match[side])
        foe = dict(OrgId=match[side],OrgName=match[side+'_name'],OrgCount=foe_count,
                   Rank=foe_rank['rank'] if foe_rank else 0,Score=foe_rank['points'] if foe_rank else 0,ServerName='本服')
        title = datetime.fromtimestamp(match['starts'],ZONE).strftime('本服帮战 · %m月%d日 %H:%M')
        if match['starts']-CHECK_IN_MINUTES*60 <= now < match['ends']:
            button = 3
    cid = member['character_id']
    reward = CAN_GET if pending_rewards(db,cid,now) or season_prizes(db,cid,now) else 0
    return packet(3845,['byte','byte','string','string','string','byte','byte','byte','byte'],
                  [1,LEAGUE_TYPE,title,table_wire(own),table_wire(foe),int(opening),button,reward,0])


def combat_row(row, index, guild):
    return dict(Rank=index, Id=row['cid'], id=row['cid'], OrgId=guild, Name=row['name'],
                Score=row['score'], Win=row['win'], Lose=row['loss'], Kill=row['kills'],
                ResPoint=0, Tili=0)


def match_view(game, db, guild, season, now, order):
    cid = game.progression.cid
    match = db.execute('''SELECT * FROM native_league_matches WHERE season=? AND ? IN (red,blue)
                         AND starts<=? ORDER BY starts DESC LIMIT 1''',(season['id'],guild,now)).fetchone()
    match = match or match_for(db,guild,season['id'],now)
    if match is None:
        raise ValueError('本帮当前没有可查看的帮战对阵。')
    rows = result_rows(db,match['id'])
    if order == 3:
        rows = sorted(rows,key=lambda row:(-row['kills'],-row['score'],row['cid']))
    if order == 4:
        rows = sorted(rows,key=lambda row:(-row['win'],-row['score'],row['cid']))
    sides = []
    myself = {}
    svc = game.party_service
    active = {match['red']: set(), match['blue']: set()}
    if match['starts'] <= now < match['ends']:
        from native946_guild_war_league import nearby_admin
        for peer in tuple(svc.games.values()):
            ready = getattr(peer, 'league_ready', None)
            if ready and ready[0]==match['id'] and ready[1] in active and nearby_admin(peer):
                active[ready[1]].add(peer.progression.cid)
        for battle in set(svc.battles.values()):
            staged = getattr(battle, 'league_match', None)
            if staged and staged['id']==match['id']:
                for fighter, side in zip(battle.games, ('red','blue')):
                    active[match[side]].add(fighter)
    for side in ('red','blue'):
        selected = [row for row in rows if row['guild']==match[side]]
        rankdata = [combat_row(row,i,match[side]) for i,row in enumerate(selected,1)]
        own = next((r for r in rankdata if r['id']==cid),None)
        if own:
            myself = own
        sides.append(dict(OrgName=match[side+'_name'],OrgId=match[side],ServerName='本服',Rank=0,
            FightType=LEAGUE_TYPE,Score=sum(r['score'] for r in selected),Win=sum(r['win'] for r in selected),
            Lose=sum(r['loss'] for r in selected),Kill=sum(r['kills'] for r in selected),Count=len(active[match[side]]),
            MemberCount=len(selected),OrgSize=len(selected),IsWin=status_for(match,match[side]),ResPoint=0,
            rankdata=rankdata,total=len(rankdata)))
    for i, side in enumerate(sorted(sides,key=lambda r:(-r['Score'],r['OrgId'])),1):
        side['Rank'] = i
    if sides[0]['OrgId']!=guild:
        sides.reverse()
    return sides, myself


def past_seasons(db,guild):
    rows = db.execute('''SELECT * FROM native_league_standings WHERE guild=? ORDER BY season DESC''',(guild,))
    return [dict(Season=row['season'],Rank=row['rank'], Score=row['points'], Win=row['wins'],
                 Kill=guild_kills(db,guild,row['season']),GroupType=1) for row in rows]


def guild_kills(db,guild,sid):
    return db.execute('''SELECT coalesce(sum(s.kills),0) FROM native_league_scores s
                  JOIN native_league_matches m ON m.id=s.match_id WHERE m.season=? AND s.guild=?''',
                       (sid,guild)).fetchone()[0]


def history(db, guild, mode, season):
    if mode != 1:
        raise ValueError('本服帮战历程供查询。')
    group = db.execute('''SELECT g.name,c.name AS master FROM native_guilds g
                          JOIN characters c ON c.id=g.master WHERE g.id=?''',(guild,)).fetchone()
    hist = past_seasons(db,guild)
    current = next((row for row in standings(db,season['id']) if row['guild']==guild),None)
    if group is None and not hist:
        raise ValueError('找不到该帮派的本服历程。')
    rank = current['rank'] if current else 0
    points = current['points'] if current else 0
    wins = current['wins'] if current else 0
    kills = guild_kills(db,guild,season['id'])
    info = dict(all_win=wins,is_cross=0,score=points,all_count=current['played'] if current else 0,
                group_type=1,now_rank=rank,now_score=points,rank=rank)
    return packet(3866,['number','byte','string','string','number','number','number','string','byte','org_flag_info'],
                  [guild,mode,group['master'] if group else '', '本服',points,wins,kills,'',0,info])


def match_history(db,guild,sid):
    rows = db.execute('''SELECT * FROM native_league_matches WHERE season=? AND ? IN (red,blue)
                         AND settled IS NOT NULL AND winner IS NOT NULL ORDER BY starts,id''',(sid,guild)).fetchall()
    return [dict(VSIndex=i,TarOrgName=row['blue_name'] if row['red']==guild else row['red_name'],
                 IsWin=status_for(row,guild),Score=sum(r['score'] for r in result_rows(db,row['id']) if r['guild']==guild))
            for i,row in enumerate(rows,1)]


def records(db, guild, season, now, op):
    if not 0 <= op <= 4:
        raise ValueError('帮战战报类型无效。')
    if op == 0:
        selected = db.execute('''SELECT s.cid,max(s.name) AS name,sum(s.win) AS win,sum(s.loss) AS loss,
              sum(s.kills) AS kills,sum(s.score) AS score,count(*) AS bouts FROM native_league_scores s
              JOIN native_league_matches m ON m.id=s.match_id WHERE m.season=? AND s.guild=?
              GROUP BY s.cid ORDER BY score DESC,kills DESC,s.cid LIMIT 254''',(season['id'],guild)).fetchall()
    else:
        match = db.execute('''SELECT id FROM native_league_matches WHERE season=? AND ? IN (red,blue)
            AND settled IS NOT NULL ORDER BY starts DESC LIMIT 1 OFFSET ?''',
                           (season['id'],guild,op-1)).fetchone()
        selected = [r for r in result_rows(db,match['id']) if r['guild']==guild] if match else []
    from native946_role_systems import grade
    rows = [dict(id=r['cid'],name=r['name'],count=r['bouts'] if op==0 else 1,win=r['win'],lose=r['loss'],
                 kill=r['kills'],score=r['score'],flyreigrade=grade(db,r['cid']) if db.execute(
                     'SELECT 1 FROM characters WHERE id=?',(r['cid'],)).fetchone() else 0,offline_time='',
                 wincombo=0,respoint=0,collect_blessing=0,capture_flag=0) for r in selected]
    return packet(3868,['byte',('array','orgfight2023_rec')],[op,rows[:254]])


def pending_rewards(db,cid,now):
    return db.execute('''SELECT s.* FROM native_league_scores s JOIN native_league_matches m ON m.id=s.match_id
       WHERE s.cid=? AND m.settled IS NOT NULL AND m.settled>?
       AND NOT EXISTS(SELECT 1 FROM native_league_claims c WHERE c.cid=s.cid AND c.match_id=s.match_id AND c.kind=4)
       ORDER BY m.ends,s.match_id''',(cid,now-REWARD_DAYS*86400)).fetchall()


def season_prizes(db,cid,now):
    rows = db.execute('''SELECT p.season,min(p.rank) AS rank FROM native_league_scores s
         JOIN native_league_matches m ON m.id=s.match_id
         JOIN native_league_standings p ON p.season=m.season AND p.guild=s.guild
         JOIN native_guild_war_seasons season ON season.id=p.season
         WHERE s.cid=? AND p.rank<=3 AND season.ends_at>?
         AND NOT EXISTS(SELECT 1 FROM native_league_season_claims c WHERE c.season=p.season AND c.owner=s.owner)
         GROUP BY p.season,p.guild HAVING count(*)*2>=max(p.played)
         ORDER BY p.season,p.rank''', (cid,now-REWARD_DAYS*86400)).fetchall()
    prizes = {}
    for row in rows:
        prizes.setdefault(row['season'], SEASON_PRIZES[row['rank']])
    return prizes


def reward_view(db,cid,sid):
    progress = db.execute('''SELECT coalesce(sum(s.win),0),coalesce(sum(s.score),0) FROM native_league_scores s
       JOIN native_league_matches m ON m.id=s.match_id WHERE s.cid=? AND m.season=? AND m.settled IS NOT NULL''',
                          (cid,sid)).fetchone()
    return packet(3877,['number','number',('array','pair_number'),('array','pair_number')],[*progress,[],[]])


def claim(game, db, member, season, now, kind, index):
    cid = game.progression.cid
    if kind == OPEN_REWARDS and index == 0:
        return (reward_view(db,cid,season['id']),text_notice(
            '本服参赛和赛季奖励从帮战主界面领取。赛季前三名帮派中，实际参赛达到该帮已决场次一半的成员可领赛季经验。'))
    if kind != DAILY_REWARD or index != 0:
        raise ValueError('本服常规帮战奖励从主界面领取。')
    rows = pending_rewards(db,cid,now)
    prizes = season_prizes(db,cid,now)
    if not rows and not prizes:
        raise ValueError('没有尚未领取的本服帮战奖励。')
    earned = [ENTRY_XP+WIN_XP*row['win'] for row in rows]
    db.executemany('INSERT INTO native_league_claims VALUES(?,?,?,?,?)',
                   [(cid,row['match_id'],kind,value,now) for row,value in zip(rows,earned)])
    db.executemany('INSERT INTO native_league_season_claims VALUES(?,?,?,?,?)',
                   [(game.progression.owner,cid,sid,value,now) for sid,value in prizes.items()])
    amount = sum(earned)+sum(prizes.values())
    db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(amount,cid))
    notices = (league_main(db,member,season,now),text_notice(f'已领取本服帮战奖励，人物经验增加{amount}。'))

    def reply():
        game.auto_level()
        game.character.update(game.progression.snapshot(fields=('level','experience')))
        return (*game.progression.attribute_packets(),*notices)

    return game.defer_packets(reply,fallback=notices)


def receive(game, mid, reader, db, member, now):
    season = recent_season(db,now)
    if season is None:
        raise ValueError('本服暂无帮战赛季。')
    cid, guild = game.progression.cid, member['guild_id']
    if mid in (3848,3851):
        kind,first,last = reader.take(1)[0],reader.integer(),reader.integer()
        reader.finish()
        if mid==3848:
            return matchup(db,guild,season,now,kind,first,last)
        if kind!=SERVER_BOARD:
            raise ValueError('请选择本服帮战榜。')
        rows = standings(db,ranked_season(db,season['id']))
        return packet(3849,['byte','number','number','number',('array','string'),'byte'],
                      [kind,first,last,len(rows),[table_wire(board_row(row)) for row in page(rows,first,last)],0])
    if mid==3852:
        kind = reader.take(1)[0]
        reader.finish()
        if kind!=SERVER_BOARD:
            raise ValueError('请选择本服帮战榜。')
        row = next((v for v in standings(db,ranked_season(db,season['id'])) if v['guild']==guild),None)
        return packet(3850,['byte','string','string'],[kind,table_wire(board_row(row) if row else {}),'{}'])
    if mid in (3858,3859,4172):
        kind = reader.take(1)[0] if mid!=3859 else 1
        if mid==4172:
            target, first, last = reader.integer(),reader.integer(),reader.integer()
        reader.finish()
        if kind not in (1,2,3,4,5):
            raise ValueError('本服战报类型无效。')
        sides, mine = match_view(game,db,guild,season,now,kind)
        if mid==4172:
            side = next((s for s in sides if s['OrgId']==target),None)
            if side is None:
                raise ValueError('只能查询本场对阵中的帮派。')
            rows = sorted(sides,key=lambda row:row['Rank']) if kind==5 else side['rankdata']
            return packet(4171,['byte']+['number']*4+[('array','string')],
                          [kind,target,first,last,len(rows),[table_wire({k:v for k,v in row.items() if k!='rankdata'})
                                                             for row in page(rows,first,last)]])
        if kind==5:
            mine = {key:value for key,value in sides[0].items() if key!='rankdata'}
        for side in sides:
            side['rankdata'] = side['rankdata'][:20] if mid==3858 and kind!=5 else []
        values = [table_wire(side) for side in sides]
        if mid==3859:
            return packet(3857,['string','string'],values)
        return packet(3856,['byte','string','string','string'],[kind,*values,table_wire(mine)])
    if mid==3871:
        target,mode = reader.integer(),reader.take(1)[0]
        reader.string()
        reader.finish()
        return history(db,target,mode,season)
    if mid in (3872,3880):
        target = reader.integer()
        requested = reader.integer() if mid==3880 else 0
        first,last = reader.integer(),reader.integer()
        reader.finish()
        history_rows = past_seasons(db,target)
        if mid==3872:
            return packet(3867,['number','number','number','number',('array','string')],
                          [target,first,last,len(history_rows),[table_wire(dict(row,Season=row['Season']*10))
                                                              for row in page(history_rows,first,last)]])
        sid = requested//10 if requested else (history_rows[0]['Season'] if history_rows else season['id'])
        rows = match_history(db,target,sid)
        return packet(3879,['number']*5+[('array','string'),('array','string')],
                      [target,sid*10,first,last,len(rows),[table_wire(dict(r,Season=r['Season']*10)) for r in history_rows[:60]],
                       [table_wire(row) for row in page(rows,first,last)]])
    if mid==3873:
        op = reader.take(1)[0]
        reader.finish()
        return records(db,guild,season,now,op)
    kind,index = reader.take(1)[0],reader.integer()
    reader.finish()
    return claim(game,db,member,season,now,kind,index)
