"""Local guild league calendar, scored bouts and season standings."""
from datetime import datetime, timedelta, timezone
from time import monotonic, time

from native946_codec import text_notice
from native946_sparring import SparringBattle
from native946_storage import StorageBusy, transaction

ZONE = timezone(timedelta(hours=8))
FIRST_MONTH = datetime(2026, 12, 1, tzinfo=ZONE)
ROUND_MINUTES = 45
CHECK_IN_MINUTES = 15
WIN_SCORE, LOSS_SCORE = 100, 25
WIN_POINTS, DRAW_POINTS = 3, 1
ENTRY_XP, WIN_XP = 5_000, 10_000
MIN_BOUT_SECONDS = 90


def schema(db):
    for statement in (
        """CREATE TABLE IF NOT EXISTS native_league_seasons (
            season INTEGER PRIMARY KEY REFERENCES native_guild_war_seasons(id),
            paired INTEGER NOT NULL DEFAULT 0,
            settled INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS native_league_matches (
            id INTEGER PRIMARY KEY, season INTEGER NOT NULL REFERENCES native_league_seasons(season),
            starts INTEGER NOT NULL, ends INTEGER NOT NULL CHECK(ends>starts),
            red INTEGER NOT NULL, blue INTEGER NOT NULL CHECK(red<>blue),
            red_name TEXT NOT NULL, blue_name TEXT NOT NULL,
            winner INTEGER, settled INTEGER,
            UNIQUE(season,starts,red), UNIQUE(season,starts,blue))""",
        """CREATE TABLE IF NOT EXISTS native_league_scores (
            match_id INTEGER NOT NULL REFERENCES native_league_matches(id),
            cid INTEGER NOT NULL, owner TEXT NOT NULL, guild INTEGER NOT NULL,
            name TEXT NOT NULL, score INTEGER NOT NULL, win INTEGER NOT NULL, loss INTEGER NOT NULL,
            kills INTEGER NOT NULL, battle TEXT NOT NULL, ended INTEGER NOT NULL,
            PRIMARY KEY(match_id,cid), UNIQUE(match_id,owner))""",
        """CREATE TABLE IF NOT EXISTS native_league_standings (
            season INTEGER NOT NULL REFERENCES native_league_seasons(season),
            guild INTEGER NOT NULL, name TEXT NOT NULL, rank INTEGER NOT NULL,
            points INTEGER NOT NULL, net INTEGER NOT NULL, score INTEGER NOT NULL,
            wins INTEGER NOT NULL, losses INTEGER NOT NULL, played INTEGER NOT NULL,
            PRIMARY KEY(season,guild), UNIQUE(season,rank))""",
        """CREATE TABLE IF NOT EXISTS native_league_claims (
            cid INTEGER NOT NULL, match_id INTEGER NOT NULL REFERENCES native_league_matches(id),
            kind INTEGER NOT NULL, experience INTEGER NOT NULL, claimed INTEGER NOT NULL,
            PRIMARY KEY(cid,match_id,kind))""",
        """CREATE TABLE IF NOT EXISTS native_league_season_claims (
            owner TEXT NOT NULL, cid INTEGER NOT NULL, season INTEGER NOT NULL REFERENCES native_league_seasons(season),
            experience INTEGER NOT NULL, claimed INTEGER NOT NULL,
            PRIMARY KEY(owner,season))""",
        'CREATE INDEX IF NOT EXISTS league_matches_season ON native_league_matches(season,starts,id)',
        'CREATE INDEX IF NOT EXISTS league_scores_character ON native_league_scores(cid,match_id)',
        'CREATE INDEX IF NOT EXISTS league_scores_guild ON native_league_scores(guild,match_id)',
    ):
        db.execute(statement)


def local_season(db, now):
    return db.execute('''SELECT s.* FROM native_guild_war_seasons s JOIN native_league_seasons l ON l.season=s.id
                         WHERE s.signup_at<=? AND s.ends_at>? ORDER BY s.signup_at DESC LIMIT 1''',
                      (now, now)).fetchone()


def schedule(season):
    start = datetime.fromtimestamp(season['signup_at'], ZONE)
    first = start + timedelta(days=(4-start.weekday()) % 7)
    while int(first.timestamp()) < season['ends_at']:
        stamp = int(first.replace(hour=20, minute=30, second=0).timestamp())
        if season['signup_until'] <= stamp and stamp + ROUND_MINUTES*60 <= season['ends_at']:
            yield stamp
        first += timedelta(days=7)


def ensure_month(db, now):
    point = datetime.fromtimestamp(now, ZONE)
    opening = point.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if opening < FIRST_MONTH:
        return
    end = (opening+timedelta(days=32)).replace(day=1)
    first = opening+timedelta(days=(4-opening.weekday()) % 7)
    close = first.replace(hour=20, minute=0)
    sid = opening.year*100 + opening.month
    current = db.execute('''SELECT id FROM native_guild_war_seasons
                            WHERE signup_at<? AND ends_at>? LIMIT 1''',
                         (int(end.timestamp()), int(opening.timestamp()))).fetchone()
    if current is not None:
        return
    db.execute('INSERT INTO native_guild_war_seasons VALUES(?,1,?,?,?,0,0)',
               (sid, int(opening.timestamp()), int(close.timestamp()), int(end.timestamp())))
    db.execute('INSERT INTO native_league_seasons(season) VALUES(?)', (sid,))


def pair_month(db, season):
    rows = db.execute('''SELECT g.id,g.name FROM native_guild_war_signups s
                         JOIN native_guilds g ON g.id=s.guild_id
                         WHERE s.season_id=? ORDER BY g.id''', (season['id'],)).fetchall()
    clubs = [tuple(row) for row in rows]
    if len(clubs) % 2:
        clubs.append(None)
    if len(clubs) >= 2:
        for week, start in enumerate(schedule(season)):
            for home, away in zip(clubs[:len(clubs)//2], reversed(clubs[len(clubs)//2:])):
                if home and away:
                    if week % 2:
                        home, away = away, home
                    db.execute('''INSERT INTO native_league_matches
                        (season,starts,ends,red,red_name,blue,blue_name) VALUES(?,?,?,?,?,?,?)''',
                        (season['id'], start, start+ROUND_MINUTES*60, *home, *away))
            clubs[1:] = clubs[-1:] + clubs[1:-1]
    db.execute('UPDATE native_league_seasons SET paired=1 WHERE season=?', (season['id'],))


def totals(db, match_id):
    return {r['guild']: dict(r) for r in db.execute('''SELECT guild,count(*) AS count,
        sum(score) AS score,sum(win) AS wins,sum(kills) AS kills FROM native_league_scores
        WHERE match_id=? GROUP BY guild''', (match_id,))}


def standings(db, sid):
    saved = db.execute('SELECT * FROM native_league_standings WHERE season=? ORDER BY rank', (sid,)).fetchall()
    if saved:
        return [dict(row) for row in saved]
    rows = db.execute('''WITH totals AS (
        SELECT match_id,guild,sum(score) AS score FROM native_league_scores GROUP BY match_id,guild
    ), sides AS (
        SELECT id,red AS guild,blue AS other,red_name AS name,winner FROM native_league_matches
          WHERE season=? AND settled IS NOT NULL AND winner IS NOT NULL
        UNION ALL
        SELECT id,blue AS guild,red AS other,blue_name AS name,winner FROM native_league_matches
          WHERE season=? AND settled IS NOT NULL AND winner IS NOT NULL
    ) SELECT s.guild,max(s.name) AS name,
        sum(CASE WHEN s.winner=s.guild THEN ? WHEN s.winner=0 THEN ? ELSE 0 END) AS points,
        sum(coalesce(a.score,0)-coalesce(b.score,0)) AS net,sum(coalesce(a.score,0)) AS score,
        sum(s.winner=s.guild) AS wins,sum(s.winner=s.other) AS losses,count(*) AS played
      FROM sides s LEFT JOIN totals a ON a.match_id=s.id AND a.guild=s.guild
                   LEFT JOIN totals b ON b.match_id=s.id AND b.guild=s.other
      GROUP BY s.guild ORDER BY points DESC,net DESC,score DESC,s.guild''',
      (sid, sid, WIN_POINTS, DRAW_POINTS))
    return [dict(row, rank=index) for index, row in enumerate(rows, 1)]


def sync(db, now):
    ensure_month(db, now)
    for season in db.execute('''SELECT s.* FROM native_guild_war_seasons s
        JOIN native_league_seasons l ON l.season=s.id WHERE l.paired=0 AND s.signup_until<=?''', (now,)).fetchall():
        pair_month(db, season)
    for row in db.execute('SELECT * FROM native_league_matches WHERE settled IS NULL AND ends<=?', (now,)).fetchall():
        scores = totals(db, row['id'])
        red = scores.get(row['red'], {}).get('score', 0)
        blue = scores.get(row['blue'], {}).get('score', 0)
        winner = None if not scores else row['red'] if red>blue else row['blue'] if blue>red else 0
        db.execute('UPDATE native_league_matches SET settled=ends,winner=? WHERE id=?', (winner, row['id']))
    for row in db.execute('''SELECT l.season FROM native_league_seasons l JOIN native_guild_war_seasons s ON l.season=s.id
                            WHERE l.settled=0 AND s.ends_at<=?''', (now,)).fetchall():
        sid = row['season']
        db.executemany('''INSERT INTO native_league_standings VALUES
            (:season,:guild,:name,:rank,:points,:net,:score,:wins,:losses,:played)''',
            [dict(value, season=sid) for value in standings(db, sid)])
        db.execute('UPDATE native_league_seasons SET settled=1 WHERE season=?', (sid,))


def maintain(game):
    svc = game.party_service
    now = monotonic()
    if now < getattr(svc, 'league_refresh_at', 0):
        return
    try:
        with transaction(svc.database, write=True) as db:
            sync(db, int(time()))
    except StorageBusy:
        svc.league_refresh_at = now + 1
    else:
        svc.league_refresh_at = now + 30


def match_for(db, guild, sid, now, *, today=False):
    if today:
        start = int(datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        return db.execute('''SELECT * FROM native_league_matches WHERE season=? AND (? IN (red,blue))
                            AND starts>=? AND starts<?''', (sid, guild, start, start+86400)).fetchone()
    return db.execute('''SELECT * FROM native_league_matches WHERE season=? AND (? IN (red,blue))
             ORDER BY (ends>?) DESC, CASE WHEN ends>? THEN starts ELSE -starts END LIMIT 1''',
                      (sid, guild, now, now)).fetchone()


def result_rows(db, match_id):
    return db.execute('SELECT * FROM native_league_scores WHERE match_id=? ORDER BY score DESC,kills DESC,cid',
                      (match_id,)).fetchall()


def nearby_admin(game):
    from native946_guild_war import WAR_NPCS
    from native946_world import world
    role = game.character
    for scene, nid in WAR_NPCS:
        if role['map_id'] == scene:
            npc = world().npc(scene, nid)
            if npc and max(abs(role[key] - npc[key]//20) for key in ('x','y')) <= 12:
                return True
    return False


def entrant(db, game, now):
    from native946_guild_war import MIN_MEMBERSHIP_DAYS, MIN_PLAYER_LEVEL
    from native946_guilds import _membership
    from native946_player_market import stall_open
    svc = game.party_service
    cid = game.progression.cid
    member = _membership(db, cid)
    if member is None or not nearby_admin(game):
        raise ValueError('请到阳关帮战管理员处，以本帮成员身份报到。')
    if game.character['level'] < MIN_PLAYER_LEVEL or now-member['joined'] < MIN_MEMBERSHIP_DAYS*86400:
        raise ValueError('要求达到80级且已入帮至少2天。')
    if (game.battle or getattr(game,'_war_view',None) or svc.team(cid,db)
            or svc.online(cid) is not game or cid in getattr(svc,'trades',{}) or stall_open(game)):
        raise ValueError('请先离开队伍、结束战斗、观战或交易并收摊。')
    return member['guild_id']


class LeagueBattle(SparringBattle):
    def __init__(self, red, blue, match):
        super().__init__(red, blue)
        self.league_match = dict(match)

    def tick(self, now=None):
        if int(time()) >= self.league_match['ends']:
            self.finish(False)
            return
        super().tick(now)

    def finish(self, victory):
        if self.state['phase'] == 'finished':
            return
        now = int(time())
        winning = self.state.get('winning_camp')
        decided = self.state.get('victory') or self.state.get('defeat')
        scored = bool(decided and now < self.league_match['ends'] and self.record(now, winning))
        super().finish(victory)
        for game in self.games.values():
            game.league_ready = None
            if scored:
                self.service.enqueue(game,text_notice('帮战战功已记录。可查看战报，场次结束后领取奖励。'))
            else:
                self.service.enqueue(game,text_notice('本场小局未完成有效结算，可在比赛时段重新报到。'))

    def record(self, now, winning):
        from native946_guilds import _membership
        match = self.league_match
        with transaction(self.database, write=True) as db:
            current = db.execute('SELECT settled FROM native_league_matches WHERE id=?', (match['id'],)).fetchone()
            if current is None or current['settled'] is not None:
                return False
            result = []
            for game, guild in zip(self.games.values(), (match['red'], match['blue'])):
                cid = game.progression.cid
                member = _membership(db, cid)
                if member is None or member['guild_id'] != guild or already_scored(db, match['id'], game):
                    return False
                camp = self.state['fighters'][cid]['camp']
                win, loss = int(camp == winning), int(winning is not None and camp != winning)
                kills = int(any(f['kind']=='hero' and f['camp']!=camp and f['hp']<=0
                                for f in self.state['fighters'].values()))
                result.append((match['id'], cid, game.progression.owner, guild, game.character['name'],
                               WIN_SCORE if win else LOSS_SCORE, win, loss, kills, self.id, now))
            db.executemany('INSERT INTO native_league_scores VALUES(?,?,?,?,?,?,?,?,?,?,?)', result)
        return True


def already_scored(db, match_id, game):
    return db.execute('SELECT 1 FROM native_league_scores WHERE match_id=? AND (cid=? OR owner=?)',
                      (match_id, game.progression.cid, game.progression.owner)).fetchone() is not None


def check_in(game, db, now, season):
    from native946_wilderness import enter_shared_battle
    svc = game.party_service
    guild = entrant(db, game, now)
    match = match_for(db, guild, season['id'], now, today=True)
    if not match or match['settled'] is not None or not match['starts']-CHECK_IN_MINUTES*60 <= now < match['ends']:
        raise ValueError('本帮当前没有可报到的对阵。周五20:15开始报到，20:30开战，21:15结束。')
    if already_scored(db, match['id'], game):
        raise ValueError('本账号本场已经记录过一局战功。')
    if now > match['ends']-MIN_BOUT_SECONDS:
        raise ValueError('本场即将结束，已停止开启新对局。')
    mine = (match['id'], guild)
    if now < match['starts']:
        game.league_ready = mine
        return text_notice('已报到。20:30起任一方再次点击前往赛场，即可与已报到的对手入局。')
    opponent = match['blue'] if guild == match['red'] else match['red']
    for other in tuple(svc.games.values()):
        if getattr(other,'league_ready',None) != (match['id'],opponent):
            continue
        if other.progression.owner == game.progression.owner or already_scored(db, match['id'], other):
            continue
        try:
            if entrant(db, other, now) != opponent:
                continue
        except ValueError:
            continue
        fighters = (game, other) if guild == match['red'] else (other, game)
        enter_shared_battle(fighters, lambda: LeagueBattle(*fighters, match))
        game.league_ready = other.league_ready = None
        return text_notice('本服帮战开始。完成本局后才计入战功。')
    game.league_ready = mine
    return text_notice('已报到并等待对方成员。离开帮战管理员附近后须重新报到。')
