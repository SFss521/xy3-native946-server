"""Team leader's prepared guardian-assist positions, consumed by 946 SUMMON_D."""
from native946_codec import packet, text_notice
from native946_growth import species

REQUESTS = {3555, 3556}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_team_guardian_assists(
        team_id INTEGER NOT NULL REFERENCES native_teams(id) ON DELETE CASCADE,
        owner_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        slot INTEGER NOT NULL CHECK(slot BETWEEN 2 AND 5),
        summon_id INTEGER NOT NULL UNIQUE, PRIMARY KEY(team_id,slot))''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_assist_new_member
        AFTER INSERT ON native_team_members BEGIN
        DELETE FROM native_team_guardian_assists WHERE team_id=NEW.team_id AND slot <=
            (SELECT COUNT(*) FROM native_team_members WHERE team_id=NEW.team_id); END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_assist_new_leader
        AFTER UPDATE OF leader_id ON native_teams WHEN NEW.leader_id<>OLD.leader_id BEGIN
        DELETE FROM native_team_guardian_assists WHERE team_id=NEW.id; END''')


def rows(db, cid):
    from native946_guardian_chamber import AVAILABLE
    return [dict(key=row[0],value=row[1]) for row in db.execute(
        '''SELECT a.slot,s.id FROM native_team_guardian_assists a
           JOIN native_teams t ON t.id=a.team_id AND t.leader_id=a.owner_id
           JOIN summons s ON s.id=a.summon_id AND s.character_id=a.owner_id
           WHERE a.owner_id=? AND s.fight=0 AND s.id IN
           (SELECT id FROM summons WHERE character_id=? AND '''+AVAILABLE+''')
           ORDER BY a.slot''',(cid,cid))]


def bind_guardian_lifecycle(db):
    # Called when a real guardians table, chamber and team are all present.
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_assist_guardian_changed
        AFTER UPDATE OF fight,character_id ON summons WHEN NEW.fight=1 OR NEW.character_id<>OLD.character_id
        BEGIN DELETE FROM native_team_guardian_assists WHERE summon_id=NEW.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS native_assist_guardian_deleted
        AFTER DELETE ON summons BEGIN DELETE FROM native_team_guardian_assists WHERE summon_id=OLD.id; END''')
    for table_name in ('native_guardian_releases','native_guardian_shop_stock'):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS native_assist_{table_name}
            AFTER INSERT ON {table_name} BEGIN DELETE FROM native_team_guardian_assists
            WHERE summon_id=NEW.summon_id; END''')


def updates(game, *, force=False):
    with game.progression.transaction(write=False) as db:
        from native946_summon_help import pairs as help_pairs
        current = [dict(key=slot, value=value) for slot, value in help_pairs(db, game.progression.cid)]
    visible = tuple((row['key'],row['value']) for row in current)
    if not force and visible == getattr(game,'_visible_guardian_assists',()):
        return ()
    game._visible_guardian_assists = visible
    return (packet(3554,[('array','pair_number')],[current]),)


def receive(game, mid, reader):
    slot = reader.integer() if mid == 3556 else None
    sid = reader.integer()
    reader.finish()
    if game.battle is not None:
        raise ValueError('请先结束战斗再调整助战守护。')
    p = game.progression
    with p.transaction() as db:
        team = game.party_service.team(p.cid,db)
        if not team or team['leader_id'] != p.cid:
            raise ValueError('请先担任本队队长再调整助战阵位。')
        pet = game.summons.get(sid)
        if mid == 3555:
            db.execute('DELETE FROM native_team_guardian_assists WHERE team_id=? AND owner_id=? AND summon_id=?',
                       (team['id'],p.cid,sid))
        else:
            if slot not in range(len(team['members'])+1,6):
                raise ValueError('请选择没有玩家占用的队伍阵位。')
            if pet['fight'] or species(pet['type'])['kind'] in (9,10,11,12,14) or game.summons.list_record(pet).get('Canjun',0):
                raise ValueError('请选择休息中的普通守护。')
            bind_guardian_lifecycle(db)
            db.execute('DELETE FROM native_team_guardian_assists WHERE summon_id=? OR (team_id=? AND slot=?)',
                       (sid,team['id'],slot))
            db.execute('INSERT INTO native_team_guardian_assists VALUES(?,?,?,?)',(team['id'],p.cid,slot,sid))
    return (*updates(game,force=True), text_notice('已更新本队助战阵位。活动中的助战出场与结算尚待接通。'))
