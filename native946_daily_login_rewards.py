"""Attendance and a small daily experience reward for the local realm."""
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from time import time

from native946_codec import packet, text_notice

CLAIM = 1397
NEWS_QUERY, NEWS_SIGN = 3938, 2738
NEWS_REQUESTS = {NEWS_QUERY, NEWS_SIGN}
NEWS_MIN_LEVEL = 80
NO_SIGN, CAN_SIGN, SIGNED = 0, 1, 3
ZONE = timezone(timedelta(hours=8))
MAX_REWARD_DAY = 7
XP_PER_DAY = 1_000
PANEL_LAYOUT = [
    'byte', 'byte', ('fixed_array', 'string', 7),
    ('fixed_array', 'number', 2), ('fixed_array', 'number', 2),
]


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_daily_login_rewards (
        owner TEXT PRIMARY KEY NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
        login_day INTEGER NOT NULL,
        streak INTEGER NOT NULL CHECK(streak > 0),
        claimed_day INTEGER NOT NULL DEFAULT 0 CHECK(claimed_day <= login_day)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_daily_login_claim_days (
        owner TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
        day INTEGER NOT NULL,
        PRIMARY KEY(owner,day)
    )''')
    db.execute('''INSERT OR IGNORE INTO native_daily_login_claim_days(owner,day)
                  SELECT owner,claimed_day FROM native_daily_login_rewards WHERE claimed_day>0''')


def today():
    return datetime.fromtimestamp(time(), ZONE).date().toordinal()


def attendance(db, owner):
    return db.execute('SELECT login_day, streak, claimed_day FROM native_daily_login_rewards WHERE owner=?',
                      (owner,)).fetchone()


def on_login(game):
    p = game.progression
    day = today()
    with p.transaction(write=False) as db:
        row = attendance(db, p.owner)
        if row and row['login_day'] >= day:
            return
    with p.transaction() as db:
        db.execute('''INSERT INTO native_daily_login_rewards(owner, login_day, streak) VALUES(?, ?, 1)
            ON CONFLICT(owner) DO UPDATE SET login_day=excluded.login_day,
                streak=CASE WHEN native_daily_login_rewards.login_day=excluded.login_day-1
                            THEN native_daily_login_rewards.streak+1 ELSE 1 END
            WHERE native_daily_login_rewards.login_day<excluded.login_day''', (p.owner, day))


def reward(streak):
    return min(streak, MAX_REWARD_DAY) * XP_PER_DAY


def panel(row, day):
    login_day, streak, claimed = tuple(row) if row else (0, 0, 0)
    ready = login_day == day and claimed < day
    if login_day != day:
        streak = 0
    return packet(1256, PANEL_LAYOUT,
                  [0, int(ready), ['{}'] * 7, [streak, streak + 1], [reward(streak), reward(streak + 1)]])


def open_panel(game):
    p = game.progression
    day = today()
    with p.transaction(write=False) as db:
        row = attendance(db, p.owner)
    game.daily_login_reward_day = day
    close = game.close_npc_dialogue()
    if row is None or row['login_day'] != day:
        return close, panel(row, day), text_notice('今日重新进入游戏后可领取登录经验。')
    return close, panel(row, day)


def news_panel(db, game, day):
    owner = game.progression.owner
    current = date.fromordinal(day)
    first = current.replace(day=1).toordinal()
    row = attendance(db, owner)
    status = NO_SIGN
    if row and row['login_day'] == day:
        if row['claimed_day'] == day:
            status = SIGNED
        elif game.character['level'] >= NEWS_MIN_LEVEL:
            status = CAN_SIGN
    counter = db.execute('''SELECT count(*) FROM native_daily_login_claim_days
                            WHERE owner=? AND day BETWEEN ? AND ?''', (owner, first, day)).fetchone()[0]
    # No solar-term campaign is configured. The stock renderer accepts an absent
    # current term and leaves its collection and completion cells empty.
    return packet(3939, ['number', ('array','number'), 'number', 'string', 'number', 'string'],
                  [status, [counter, monthrange(current.year,current.month)[1]], 0, '{}', 0, '{}'])


def news(game, mid, reader):
    day = today()
    if mid == NEWS_QUERY:
        reader.finish()
        with game.progression.transaction(write=False) as db:
            reply = news_panel(db, game, day)
        game.news_reward_day = day
        return reply
    panel_type = reader.take(1)[0]
    reader.finish()
    if panel_type != 1 or getattr(game, 'news_reward_day', None) != day:
        raise ValueError('请先打开今天的最新动态签到。')
    if game.character['level'] < NEWS_MIN_LEVEL:
        raise ValueError('人物达到80级后可以从最新动态签到。')
    return award(game, day, lambda db,row: news_panel(db, game, day))


def claim(game, reader):
    panel_type = reader.take(1)[0]
    reader.finish()
    if panel_type != 1:
        raise ValueError('登录领奖类型无效。')
    day = today()
    if getattr(game, 'daily_login_reward_day', None) != day:
        raise ValueError('请先打开今日的连续登录领奖面板。')
    return award(game, day, lambda db,row: panel(row,day))


def award(game, day, view):
    if game.battle is not None:
        raise ValueError('请在战斗结束后再领取登录经验。')
    p = game.progression
    with p.transaction() as db:
        row = attendance(db, p.owner)
        if row is None or row['login_day'] != day:
            raise ValueError('请在今日重新进入游戏后领取。')
        if row['claimed_day'] == day:
            return view(db,row), text_notice('今日登录经验已由本账号领取。')
        amount = reward(row['streak'])
        db.execute('UPDATE characters SET experience=experience+? WHERE id=?', (amount, p.cid))
        db.execute('UPDATE native_daily_login_rewards SET claimed_day=? WHERE owner=?', (day, p.owner))
        db.execute('INSERT INTO native_daily_login_claim_days(owner,day) VALUES(?,?)',(p.owner,day))
        reply = view(db,attendance(db,p.owner))
    message = text_notice(f'已领取连续登录第{row["streak"]}天的奖励，获得{amount}点人物经验。')

    def sync():
        game.auto_level()
        stats = p.snapshot(fields=('level', 'experience'))
        game.character.update(stats)
        return reply, *p.attribute_packets(), message

    return game.defer_packets(sync, fallback=(reply, message))
