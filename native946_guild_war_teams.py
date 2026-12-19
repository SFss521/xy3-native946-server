"""Weekly guild squads opened by the classic 946 帮派争霸 tab."""
from time import time

from native946_codec import packet, text_notice
from native946_guild_construction import resources
from native946_guild_exchange import membership, roster_credits
from native946_guilds import CORE_GROUP, guild_name
from native946_nice_ids import identity
from native946_role_systems import grade, require
from native946_tasks import grade_label

# 本服规则。建队从帮派资金扣款，周一零点换期，报名后当周锁定名单。
SETUP_FUND = 1000
CAPACITY = 100  # 2014 帮派争霸赛说明。每帮两支战队，每队最多一百人。
PAGE_SIZE = 10  # dlg_org_team_members_new
WRITES = {2382, 2389, 2393, 2394, 2395, 2397, 2399, 2400, 2421, 2423}
REQUESTS = WRITES | {2382, 2390, 2392, 2396, 2398}


def week_start(now):
    day = (now + 8 * 3600) // 86400
    return (day - (day + 3) % 7) * 86400 - 8 * 3600


def schema(db):
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_guild_member_identity ON native_guild_members(guild_id,character_id)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, slot INTEGER NOT NULL CHECK(slot IN (1,2)),
        name TEXT NOT NULL, captain INTEGER NOT NULL UNIQUE, signed_week INTEGER,
        UNIQUE(guild,slot), UNIQUE(guild,name), UNIQUE(id,guild),
        FOREIGN KEY(guild,captain) REFERENCES native_guild_members(guild_id,character_id) ON DELETE CASCADE)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squad_members (
        cid INTEGER PRIMARY KEY, squad INTEGER NOT NULL, guild INTEGER NOT NULL,
        pioneer INTEGER NOT NULL DEFAULT 0 CHECK(pioneer IN (0,1)),
        FOREIGN KEY(squad,guild) REFERENCES native_war_squads(id,guild) ON DELETE CASCADE,
        FOREIGN KEY(guild,cid) REFERENCES native_guild_members(guild_id,character_id) ON DELETE CASCADE)''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS native_squad_one_pioneer ON native_war_squad_members(squad) WHERE pioneer=1')
    db.execute('''CREATE TABLE IF NOT EXISTS native_war_squad_requests (
        squad INTEGER NOT NULL, guild INTEGER NOT NULL, cid INTEGER NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('invite','apply')), week INTEGER NOT NULL,
        PRIMARY KEY(squad,cid,kind),
        FOREIGN KEY(squad,guild) REFERENCES native_war_squads(id,guild) ON DELETE CASCADE,
        FOREIGN KEY(guild,cid) REFERENCES native_guild_members(guild_id,character_id) ON DELETE CASCADE)''')


def panel(db, member):
    cid, guild = member['character_id'], member['guild_id']
    teams = []
    leading = 0
    for r in db.execute('''SELECT s.*,c.name captain_name,
            (SELECT count(*) FROM native_war_squad_members WHERE squad=s.id) member_count,
            (SELECT p.name FROM native_war_squad_members m JOIN characters p ON p.id=m.cid
             WHERE m.squad=s.id AND m.pioneer=1) pioneer_name
            FROM native_war_squads s JOIN characters c ON c.id=s.captain WHERE guild=? ORDER BY slot''', (guild,)):
        teams.append(dict(team_id=r['slot'], num=r['member_count'], team_name=r['name'],
                          leader_name=r['captain_name'], fight_leader_name=r['pioneer_name'] or '', max_num=CAPACITY))
        if r['captain'] == cid:
            leading = r['slot']
    return packet(2370, [('array','team_data'),'byte','byte','byte'], [teams,leading,0,1])


def pending_invites(db, cid, now):
    return tuple(packet(2387,['byte','string'],[r['slot'],r['name']]) for r in db.execute(
        '''SELECT s.slot,s.name FROM native_war_squad_requests p JOIN native_war_squads s ON s.id=p.squad
           WHERE p.cid=? AND p.kind='invite' AND p.week=? AND s.signed_week IS NOT ?
           ORDER BY s.slot''',(cid,week_start(now),week_start(now))))


def push_invites(game, recipients, invitation, reply):
    def deliver():
        service = game.party_service
        with service.lock:
            for cid in recipients:
                peer = service.online(cid)
                if peer is not None:
                    service.enqueue(peer, invitation)
        return (reply,)
    return game.defer_packets(deliver, fallback=(reply,))


def add_member(db, team, cid):
    require(not db.execute('SELECT 1 FROM native_war_squad_members WHERE cid=?',(cid,)).fetchone(),
            '这位成员已有战队。')
    require(db.execute('SELECT count(*) FROM native_war_squad_members WHERE squad=?',(team['id'],)).fetchone()[0] < CAPACITY,
            '战队人数已满。')
    db.execute('INSERT INTO native_war_squad_members(cid,squad,guild) VALUES(?,?,?)',(cid,team['id'],team['guild']))
    db.execute('DELETE FROM native_war_squad_requests WHERE cid=?',(cid,))


def ask(db, team, cid, kind, week):
    db.execute('''INSERT INTO native_war_squad_requests VALUES(?,?,?,?,?) ON CONFLICT(squad,cid,kind)
                  DO UPDATE SET week=excluded.week''',(team['id'],team['guild'],cid,kind,week))


def display(db, row):
    cid = row['id']
    return dict(id=cid, nice_id=identity(db,cid)['showid'], name=row['name'], grade_str=grade_label(grade(db,cid)))


def invite_list(db, team):
    rows = db.execute('''SELECT c.* FROM native_guild_members m JOIN characters c ON c.id=m.character_id
                         WHERE m.guild_id=? AND NOT EXISTS(SELECT 1 FROM native_war_squad_members s WHERE s.cid=c.id)
                         ORDER BY c.id LIMIT 254''',(team['guild'],))
    return packet(2385,['byte',('array','team_invite')],[team['slot'],[display(db,row) for row in rows]])


def roster(db, team, cid, page, applications, week):
    leader = team['captain'] == cid
    if applications:
        require(leader, '仅队长可查看入队申请。')
        query = """SELECT c.*,0 pioneer FROM native_war_squad_requests p JOIN characters c ON c.id=p.cid
                   WHERE p.squad=? AND p.kind='apply' AND p.week=? ORDER BY p.rowid"""
        rows = db.execute(query,(team['id'],week)).fetchall()
    else:
        rows = db.execute('''SELECT c.*,m.pioneer FROM native_war_squad_members m JOIN characters c ON c.id=m.cid
                             WHERE m.squad=? ORDER BY c.id=? DESC,m.pioneer DESC,c.id''',
                          (team['id'],team['captain'])).fetchall()
    total = max(1,(len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
    require(1 <= page <= total, '战队名单页码无效。')
    scores = roster_credits(db,team['guild'])
    previous = {r[0] for r in db.execute('''SELECT s.cid FROM native_war_squad_scores s
        JOIN native_war_squad_fixtures f ON f.id=s.fixture WHERE s.squad=? AND f.week=?''',
        (team['id'],week-7*86400))}
    members = []
    for row in rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE]:
        # 946 draws the 帅 and 锋 badges for bits represented as values 1,2,3.
        member = display(db,row)
        member.update(race=row['race'],sex=row['sex'],contribution=scores.get(row['id'],(0,0))[0],
                      office=int(team['captain']==row['id'])+2*row['pioneer'],last_join=int(row['id'] in previous))
        members.append(member)
    types = ['byte',('array','team_member'),'number','number']
    args = [team['slot'],members,page,total]
    if applications:
        return packet(3507,types,args)
    return packet(3508,[*types,'byte'],[*args,int(leader)])


def create(db, member, slot, raw_name, team):
    cid, guild = member['character_id'], member['guild_id']
    require(member['master']==cid or member['member_group']==CORE_GROUP, '仅帮主或者核心成员可以创建战队。')
    if raw_name is None:
        require(team is None, '该位置已有战队。')
        return packet(2386,['byte','number','number'],[slot,SETUP_FUND,resources(db,guild)['fund']])
    name = guild_name(raw_name)
    if team is not None:
        require(team['captain']==cid and team['name']==name, '该位置已有战队。')
        return panel(db,member)
    require(not db.execute('SELECT 1 FROM native_war_squad_members WHERE cid=?',(cid,)).fetchone(),'请先退出当前战队。')
    require(not db.execute('SELECT 1 FROM native_war_squads WHERE guild=? AND name=?',(guild,name)).fetchone(),
            '本帮已有同名战队。')
    require(db.execute('UPDATE native_guild_resources SET fund=fund-? WHERE guild_id=? AND fund>=?',
                       (SETUP_FUND,guild,SETUP_FUND)).rowcount,'帮派资金不足。')
    key = db.execute('INSERT INTO native_war_squads(guild,slot,name,captain) VALUES(?,?,?,?)',
                     (guild,slot,name,cid)).lastrowid
    add_member(db,dict(id=key,guild=guild),cid)
    return panel(db,member)


def receive(game, mid, reader):
    slot = reader.take(1)[0]
    page = reader.integer() if mid in (2390,2392) else 1
    target = reader.integer() if mid in (2394,2395) else None
    action = reader.take(1)[0] if mid in (2394,2395,2397) else None
    raw_name = reader.string() if mid==2399 else None
    recipients = []
    if mid==2393:
        count = reader.take(1)[0]
        require(0<count<=CAPACITY, '请选择一至一百名帮众。')
        recipients = list(dict.fromkeys(reader.integer() for _ in range(count)))
    reader.finish()
    if action is not None:
        require(action in (1,2),'战队操作无效。')
    week = week_start(int(time()))
    with game.progression.transaction(write=mid in WRITES) as db:
        member = membership(game,db)
        cid,guild = member['character_id'],member['guild_id']
        if mid==2382:
            from native946_guild_war_duels import fixture_for, pair_registered, team_for
            require(slot in (0,1),'帮战类型无效。')
            current=team_for(db,cid)
            if current and current['signed_week']==week:
                pair_registered(db,week)
                if fixture_for(db,current,week):
                    return packet(2371,['number'],[1])
            return panel(db,member)
        require(slot in (1,2),'战队位置无效。')
        team = db.execute('SELECT * FROM native_war_squads WHERE guild=? AND slot=?',(guild,slot)).fetchone()
        if mid in (2398,2399):
            return create(db,member,slot,raw_name,team)
        require(team,'请先创建战队。')
        leader = cid==team['captain']
        if mid in (2390,2392):
            return roster(db,team,cid,page,mid==2390,week)
        if mid in (2393,2394,2395,2396,2400,2421):
            require(leader,'只有本队队长可执行此操作。')
        if mid==2400:
            from native946_guild_war_duels import pair_registered
            db.execute('UPDATE native_war_squads SET signed_week=? WHERE id=?',(week,team['id']))
            pair_registered(db,week)
            return (panel(db,member),text_notice('战队已报名本周本服帮派争霸，名单已锁定。'))
        require(team['signed_week']!=week,'战队本周已报名，名单已锁定。')
        if mid==2396:
            return invite_list(db,team)
        if mid==2393:
            for target in recipients:
                require(db.execute('''SELECT 1 FROM native_guild_members m WHERE guild_id=? AND character_id=?
                        AND NOT EXISTS(SELECT 1 FROM native_war_squad_members WHERE cid=m.character_id)''',
                        (guild,target)).fetchone(),'只能邀请本帮尚无战队的成员。')
                ask(db,team,target,'invite',week)
            return push_invites(game,recipients,packet(2387,['byte','string'],[slot,team['name']]),
                                text_notice('战队邀请已发出。'))
        if mid==2389:
            require(not db.execute('SELECT 1 FROM native_war_squad_members WHERE cid=?',(cid,)).fetchone(),'你已有战队。')
            ask(db,team,cid,'apply',week)
            return text_notice('入队申请已提交。')
        if mid in (2394,2397):
            target,kind = (target,'apply') if mid==2394 else (cid,'invite')
            count = db.execute('DELETE FROM native_war_squad_requests WHERE squad=? AND cid=? AND kind=? AND week=?',
                               (team['id'],target,kind,week)).rowcount
            require(count,'申请或邀请已失效。')
            if action==1:
                add_member(db,team,target)
            return roster(db,team,cid,1,True,week) if mid==2394 else text_notice('已加入战队。' if action==1 else '已谢绝战队邀请。')
        if mid==2421:
            db.execute('DELETE FROM native_war_squads WHERE id=?',(team['id'],))
            return panel(db,member)
        if mid==2423:
            require(not leader,'队长请使用解散战队。')
            require(db.execute('DELETE FROM native_war_squad_members WHERE squad=? AND cid=?',(team['id'],cid)).rowcount,
                    '你不在这支战队。')
            return panel(db,member)
        require(db.execute('SELECT 1 FROM native_war_squad_members WHERE squad=? AND cid=?',(team['id'],target)).fetchone(),
                '目标不是本队成员。')
        if action==1:
            db.execute('UPDATE native_war_squad_members SET pioneer=0 WHERE squad=? AND pioneer=1',(team['id'],))
            db.execute('UPDATE native_war_squad_members SET pioneer=1 WHERE squad=? AND cid=?',(team['id'],target))
        else:
            require(target!=cid,'不可移出队长。')
            db.execute('DELETE FROM native_war_squad_members WHERE squad=? AND cid=?',(team['id'],target))
        return roster(db,team,cid,1,False,week)
