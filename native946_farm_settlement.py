"""Close farm score periods from durable scores, including the first login after downtime."""
from datetime import datetime

from native946_reward_mail import issue, letters
from native946_storage import StorageBusy, transaction

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_farm_scores (
        day INTEGER NOT NULL, cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        points INTEGER NOT NULL CHECK(points>0), PRIMARY KEY(day,cid))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_farm_periods (
        kind TEXT NOT NULL, start INTEGER NOT NULL, closes INTEGER NOT NULL,
        settled INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(kind,start))""")
    db.execute('CREATE INDEX IF NOT EXISTS native_farm_due ON native_farm_periods(settled,closes)')

def season(day):
    from native946_farm import HK, LOCAL
    start=int(datetime.fromisoformat(LOCAL['season_start']).replace(tzinfo=HK).timestamp())
    span=LOCAL['season_days']*86400
    return start+((day-start)//span)*span

def score(db,cid,data,stamp):
    from native946_farm import BASE, LOCAL
    day=data['day']
    close=day+BASE['CloseHour']*3600
    if not data['earned'] or not day<=stamp<close:
        return
    first=season(day)
    db.executemany('INSERT OR IGNORE INTO native_farm_periods(kind,start,closes) VALUES(?,?,?)',
        [('daily',day,close),('season',first,first+(LOCAL['season_days']-1)*86400+BASE['CloseHour']*3600)])
    db.execute("""INSERT INTO native_farm_scores VALUES(?,?,?) ON CONFLICT(day,cid)
                DO UPDATE SET points=excluded.points WHERE excluded.points>points""",(day,cid,data['earned']))

def settle(db,stamp):
    from native946_farm import BASE, DATA, LOCAL, camp
    due=db.execute('SELECT * FROM native_farm_periods WHERE settled=0 AND closes<=? ORDER BY closes,kind',(stamp,)).fetchall()
    for period in due:
        kind,start,end=period['kind'],period['start'],period['closes']
        scores=db.execute("""SELECT cid,sum(points) AS total FROM native_farm_scores
                    WHERE day BETWEEN ? AND ? GROUP BY cid ORDER BY total DESC,cid""",(start,end)).fetchall()
        if kind=='daily':
            totals={1:0,2:0}
            for row in scores:
                totals[camp(row['cid'],start)]+=row['total']
            winner=1 if totals[1]>totals[2] else 2 if totals[2]>totals[1] else 0
            scores=[r for r in scores if camp(r['cid'],start)==winner]
            template=BASE['DailyRankMailId']
            rules=DATA['DailyRankRewardConfig']
        else:
            template=BASE['RankMailId']
            rules=DATA['RankRewardConfig']
        for rank,row in enumerate(scores,1):
            reward=next((r for r in rules if r['MinRank']<=rank<=r['MaxRank']),None)
            if reward:
                issue(db,row['cid'],f'farm-{kind}-{start}',template,rank,end,LOCAL['mail_days']*86400,reward,LOCAL['reward_days'])
        db.execute('UPDATE native_farm_periods SET settled=1 WHERE kind=? AND start=?',(kind,start))

def check(game,*,login=False):
    from native946_farm import now
    stamp=now()
    if not login and stamp<getattr(game,'_reward_mail_check',0):
        return ()
    database=game.characters.database
    try:
        with transaction(database) as db:
            due=db.execute('SELECT 1 FROM native_farm_periods WHERE settled=0 AND closes<=? LIMIT 1',(stamp,)).fetchone()
        if due:
            with transaction(database,write=True) as db:
                settle(db,stamp)
        with transaction(database) as db:
            packets=letters(game,db,0 if login else getattr(game,'_reward_mail_cursor',0))
    except StorageBusy:
        return ()
    game._reward_mail_check=stamp-stamp%60+60
    return packets
