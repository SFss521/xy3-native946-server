"""946 friend settings and the opt-in local character directory."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from time import time
import json

from native946_codec import packet, text_notice

REGIONS = json.loads(Path(__file__).with_name('native946_friend_city_provinces.json').read_text('utf8'))
EDIT_FEE = 10000
EDIT_TERMS = '本服交友资料首次登记免费，更改须间隔五天，每次消耗一万两现金。'
ALL_CITIES = 65535  # The 946 selector writes -1 through a word.


def schema(db):
    from native946_friend_recommendation import schema as referral_schema
    referral_schema(db)
    from native946_dating import schema as dating_schema
    dating_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_friend_directory(
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        sex INTEGER NOT NULL, birth TEXT NOT NULL, sheng INTEGER NOT NULL,
        shi INTEGER NOT NULL, submitted INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_friend_region ON native_friend_directory(sheng,sex,shi)')


def location(sheng, shi):
    if not 1 <= sheng <= 39 or (shi != ALL_CITIES and REGIONS.get(str(shi)) != sheng):
        raise ValueError('省市组合不在本版地区表内。')


def today():
    return datetime.now(timezone(timedelta(hours=8))).date()


def own(row):
    if row is None:
        return packet(688,['mfriend_info'],[{}])
    birth = date.fromisoformat(row['birth'])
    return packet(688,['mfriend_info'],[dict(year=birth.year,month=birth.month,day=birth.day,
                                           sex=row['sex'],sheng=row['sheng'],shi=row['shi'])])


def history(friends,db,mid,reader):
    from native946_achievements import progress_profile
    from native946_campaign import QUESTS
    from native946_guilds import _membership
    from native946_tasks import grade_number,grade_label
    owner=reader.integer() if mid==735 else friends.cid
    reader.finish()
    role=friends.target(db,owner)
    if owner!=friends.cid and db.execute('SELECT 1 FROM native_contacts WHERE group_id=2 AND '
            '((character_id=? AND target_id=?) OR (character_id=? AND target_id=?))',
            (owner,friends.cid,friends.cid,owner)).fetchone():
        raise ValueError('当前无法查看该角色的历程。')
    def day(stamp):
        return datetime.fromtimestamp(stamp,timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
    char=friends.record(db,role)
    level=grade_label(grade_number(char['level'],char['rei'],char['fly'],char['feng']))
    info,claimed,pending=progress_profile(db,owner)
    lines=[f"{day(role['created_at'])}　{role['name']}初入三界。",f"当前等级　{level}",
           f"已达成殊勋　{len(claimed|pending)}项，殊勋值{info['achieve_value']}。"]
    m=_membership(db,owner)
    if m and m['joined']>0:lines.append(f"{day(m['joined'])}　加入{m['name']}。")
    for chapter,changed in db.execute("SELECT chapter,changed FROM native_campaign_runs WHERE character_id=? AND state='completed' ORDER BY changed,chapter",(owner,)):
        if chapter in QUESTS:lines.append(f"{day(changed)}　通关《{QUESTS[chapter]['name']}》。")
    return packet(689 if mid==731 else 690,['string'],['#r'.join(lines)])


def receive(friends, db, mid, reader):
    cid = friends.cid
    current = db.execute('SELECT * FROM native_friend_directory WHERE cid=?',(cid,)).fetchone()
    if mid == 730:
        reader.finish()
        return own(current), text_notice(EDIT_TERMS)
    if mid == 612:
        year = int.from_bytes(reader.take(2),'little')
        sex,month,sheng,day = reader.take(4)
        shi = int.from_bytes(reader.take(2),'little')
        reader.finish()
        location(sheng,shi)
        try:
            birth = date(year,month,day)
        except ValueError:
            raise ValueError('请填写有效的出生日期。') from None
        if sex not in (1,2) or birth > today() or year > 2030:
            raise ValueError('请检查性别与出生日期。')
        values = (sex,birth.isoformat(),sheng,shi)
        if current:
            if values == tuple(current[k] for k in ('sex','birth','sheng','shi')):
                return own(current)
            if time()-current['submitted'] < 5*86400:
                raise ValueError('重新提交个人资料需间隔五天。')
            from native946_progression import DATA, numbers
            debit = db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',(EDIT_FEE,cid,EDIT_FEE))
            if not debit.rowcount:
                raise ValueError('修改交友资料需一万两现金，当前余额不足。')
            db.execute('UPDATE native_friend_directory SET sex=?,birth=?,sheng=?,shi=?,submitted=? WHERE cid=?',(*values,int(time()),cid))
            updated = db.execute('SELECT * FROM native_friend_directory WHERE cid=?',(cid,)).fetchone()
            balance = db.execute('SELECT gold FROM characters WHERE id=?',(cid,)).fetchone()[0]
            return own(updated), numbers(695,int(DATA['attributes']['Cash']),balance), text_notice('交友资料已更新，消耗一万两现金。')
        db.execute('INSERT INTO native_friend_directory VALUES(?,?,?,?,?,?)',(cid,*values,int(time())))
        return own(db.execute('SELECT * FROM native_friend_directory WHERE cid=?',(cid,)).fetchone())

    sex,low,high,sheng = reader.take(4)
    shi = int.from_bytes(reader.take(2),'little')
    reader.finish()
    location(sheng,shi)
    if not current:
        raise ValueError('请先在好友个人设置中登记资料。')
    if sex not in (1,2) or not 0 <= low <= high <= 150:
        raise ValueError('请检查查找的性别与年龄范围。')
    now = today()
    rows = db.execute('''SELECT c.* FROM native_friend_directory d JOIN characters c ON c.id=d.cid
        WHERE d.cid<>? AND d.sex=? AND d.sheng=? AND (?=65535 OR d.shi=?)
        AND (? - CAST(substr(d.birth,1,4) AS INTEGER) - (substr(d.birth,6)>?)) BETWEEN ? AND ?
        AND NOT EXISTS(SELECT 1 FROM native_contacts f WHERE f.group_id=2 AND
            ((f.character_id=? AND f.target_id=d.cid) OR (f.target_id=? AND f.character_id=d.cid)))
        ORDER BY d.cid LIMIT 254''',(cid,sex,sheng,shi,shi,now.year,now.strftime('%m-%d'),low,high,cid,cid))
    from native946_friends import visible
    from native946_tasks import grade_label, grade_number
    result = []
    for row in rows:
        r = friends.record(db,row)
        result.append(dict(state=visible(friends.service.online(r['id'])), name=r['name'],showid=r['showid'],
                           id=r['id'],icon=r['icon'],grade=grade_label(grade_number(r['level'],r['rei'],r['fly'],r['feng'])),
                           signature=r['signature']))
    return packet(594,[('array','mfriend_result')],[result])
