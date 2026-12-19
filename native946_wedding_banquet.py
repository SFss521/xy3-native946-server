"""Classic 946 First Pavilion wedding bookings, invitations and locally funded envelopes."""
from datetime import datetime, timezone, timedelta
import json
from time import time
from native946_codec import packet, text_notice

CLERK=(2001,1152)
HOSTESS=(2090,1529)
MALL=(2001,5657)
TZ=timezone(timedelta(hours=8))
HOUR=3600
GUEST_LIMIT=30
DAYS_AHEAD=7
MIN_FUND=500000
FEE_PERCENT=10
REQUESTS=frozenset(range(2198,2205))|{2358}
ARRAY_NUM=('array','number')
ARRAY_STR=('array','string')
CARD_LINES=('fixed_array','string',3)


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_banquets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES characters(id),
        partner INTEGER NOT NULL REFERENCES characters(id), start INTEGER NOT NULL UNIQUE,
        fund INTEGER NOT NULL CHECK(fund>=500000), words TEXT NOT NULL DEFAULT '["","",""]',
        closed INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_banquet_ends ON native_banquets(closed,start)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_banquet_guests (
        room INTEGER NOT NULL REFERENCES native_banquets(id) ON DELETE CASCADE,
        cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        invited INTEGER NOT NULL DEFAULT 0, paid INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(room,cid))''')


def stamp():
    return int(time())


def check_npc(game,place):
    from native946_npc_services import NpcServices
    if game.character['map_id']!=place[0]:raise ValueError('请到对应的婚宴经办人处。')
    NpcServices(game).validate(place[1])


def travel(game,place):
    from native946_map import load_map
    from native946_world import world
    npc=world().npc(*place)
    if not npc:raise ValueError('婚宴目的地未开放。')
    team=game.party_service.team(game.progression.cid)
    if team and team['leader_id']!=game.progression.cid and not next(m['away'] for m in team['members'] if m['character_id']==game.progression.cid):
        raise ValueError('请先暂离队伍或请队长带队前往。')
    dest=load_map(place[0]).nearest_walkable(npc['x']//20,npc['y']//20+1)
    return game.change_scene(dict(to=place[0],arrival=dest,id='wedding_banquet'),('wedding_banquet',*place))


def role(db,cid):
    return db.execute('SELECT * FROM characters WHERE id=?',(cid,)).fetchone()


def mine(db,cid):
    return db.execute('SELECT * FROM native_banquets WHERE closed=0 AND start>? AND (owner=? OR partner=?) ORDER BY start LIMIT 1',(stamp()-HOUR,cid,cid)).fetchone()


def require_host(db,cid):
    from native946_afei_society import spouse
    row=mine(db,cid)
    partner=spouse(db,cid)
    if not row or not partner or partner['partner'] not in (row['owner'],row['partner']):
        raise ValueError('仅预订婚宴的当前夫妻可办理。')
    if row['start']<=stamp():raise ValueError('婚宴已开始，宾客名册与喜帖已确定。')
    return row


def scheduled(db,mid):
    rows=[dict(r) for r in db.execute('''SELECT b.owner user_id,b.partner marry_id,a.name user_name,c.name marry_name,b.start time
        FROM native_banquets b JOIN characters a ON a.id=b.owner JOIN characters c ON c.id=b.partner
        WHERE b.closed=0 AND b.start>? ORDER BY b.start''',(stamp(),))]
    return packet(mid,[('array','wedding_info')],[rows])


def applicants(db,room,accepted):
    from native946_nice_ids import identity
    rows=db.execute('SELECT g.cid,c.name FROM native_banquet_guests g JOIN characters c ON c.id=g.cid WHERE g.room=? AND g.invited=? ORDER BY g.cid',(room,accepted)).fetchall()
    ids=[r['cid'] for r in rows]
    names=[r['name'] for r in rows]
    shown=[identity(db,c)['showid'] for c in ids]
    if accepted:return packet(2193,[ARRAY_NUM,ARRAY_STR,ARRAY_NUM],[ids,names,shown])
    sent=db.execute('SELECT count(*) FROM native_banquet_guests WHERE room=? AND invited=1',(room,)).fetchone()[0]
    return packet(2191,[ARRAY_NUM,ARRAY_STR,'number','number',ARRAY_NUM],[ids,names,sent,GUEST_LIMIT-sent,shown])


def card(db,row,editing):
    names=[role(db,row[field])['name'] for field in ('owner','partner')]
    return packet(2192,['byte','number','number','string','string',CARD_LINES],[int(editing),row['owner'],row['start'],*names,json.loads(row['words'])])


def budget(row):
    return row['fund']*(100-FEE_PERCENT)//100


def settle(db,now):
    for row in db.execute('SELECT * FROM native_banquets WHERE closed=0 AND start<=?',(now-HOUR,)).fetchall():
        paid=db.execute('SELECT coalesce(sum(paid),0) FROM native_banquet_guests WHERE room=?',(row['id'],)).fetchone()[0]
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(budget(row)-paid,row['owner']))
        db.execute('UPDATE native_banquets SET closed=1 WHERE id=?',(row['id'],))


def maintain(game):
    from native946_storage import StorageBusy
    now=stamp()
    if now<getattr(game,'_banquet_check_after',0):return
    p=game.progression
    try:
        with p.transaction(write=False) as db:
            due=db.execute('SELECT 1 FROM native_banquets WHERE closed=0 AND start<=? LIMIT 1',(now-HOUR,)).fetchone()
        if due:
            with p.transaction() as db:settle(db,now)
    except StorageBusy:return
    game._banquet_check_after=now+60


def roster_ids(reader):
    count=reader.take(1)[0]
    if not 1<=count<=GUEST_LIMIT:raise ValueError('请选择有效数量的申请人。')
    ids=[reader.integer() for _ in range(count)]
    if len(set(ids))!=len(ids):raise ValueError('宾客名单有重复。')
    return ids


def menu(game):
    from native946_npc_services import NpcServices
    check_npc(game,CLERK)
    choices=[('预订第一楼婚宴','prepare'),('查看已订场次','query'),('申请参加喜宴','select'),
             ('管理待邀请名单','applicants'),('查看受邀宾客','guests'),('填写喜帖','write'),
             ('查看收到的喜帖','letters'),('出席当前喜宴','attend'),('新婚礼包推荐','mall')]
    return NpcServices(game)._menu(CLERK[1],f'本服可预订今后{DAYS_AHEAD}天的整点场次，每场一小时，至多{GUEST_LIMIT}位宾客。红包至少50万两，其中一成作酒席开销，其余均分给受邀宾客，到场可领，散席后余款退还预订人。',
        [(label,dict(kind='banquet',op=op)) for label,op in choices])


def action(game,op,room=None):
    from native946_afei_society import spouse
    from native946_npc_services import NpcServices
    from native946_dating import public_role
    p=game.progression
    if op=='entry':return menu(game)
    if op=='exit':
        check_npc(game,HOSTESS)
        return travel(game,CLERK)
    check_npc(game,HOSTESS if op=='claim' else CLERK)
    with p.transaction(write=op in ('attend','claim')) as db:
        if op=='prepare':
            partner=spouse(db,p.cid)
            if not partner:raise ValueError('请先和伴侣结婚。')
            a=role(db,p.cid);b=role(db,partner['partner'])
            args=[a['id'],a['name'],public_role(game,db,a)['icon'],b['id'],b['name'],public_role(game,db,b)['icon'],a['gold']]
            return packet(2195,['number','string','number','number','string','number','number'],args)
        if op in ('query','select'):return scheduled(db,2194 if op=='query' else 2196)
        if op in ('write','guests','applicants'):
            row=require_host(db,p.cid)
            return card(db,row,True) if op=='write' else applicants(db,row['id'],int(op=='guests'))
        if op=='mall':return packet(2197,[],[])
        if op in ('letters','read'):
            rows=db.execute('''SELECT b.*,a.name FROM native_banquet_guests g JOIN native_banquets b ON b.id=g.room
                 JOIN characters a ON a.id=b.owner WHERE g.cid=? AND g.invited=1 AND b.closed=0 AND b.start>? ORDER BY b.start''',(p.cid,stamp()-HOUR)).fetchall()
            if not rows:raise ValueError('当前没有收到喜帖。')
            if op=='read':
                row=next((r for r in rows if r['id']==room),None)
                if not row:raise ValueError('这份喜帖已过期。')
                return card(db,row,False)
            offset=max(0,int(room or 0))
            choices=[(datetime.fromtimestamp(r['start'],TZ).strftime('%m月%d日 %H时 ')+r['name'],dict(kind='banquet',op='read',room=r['id'])) for r in rows[offset:offset+6]]
            if offset:choices.append(('上一页',dict(kind='banquet',op='letters',room=offset-6)))
            if offset+6<len(rows):choices.append(('下一页',dict(kind='banquet',op='letters',room=offset+6)))
            return NpcServices(game)._menu(CLERK[1],'选择要查看的喜帖。',choices)
        if op in ('attend','claim'):
            now=stamp()
            row=db.execute('SELECT * FROM native_banquets WHERE closed=0 AND start<=? AND start>?',(now,now-HOUR)).fetchone()
            if not row:raise ValueError('当前没有正在举行的婚宴。')
            guest=db.execute('SELECT * FROM native_banquet_guests WHERE room=? AND cid=? AND invited=1',(row['id'],p.cid)).fetchone()
            if not guest and p.cid not in (row['owner'],row['partner']):raise ValueError('你未受邀参加这个场次。')
            team=game.party_service.team(p.cid,db)
            if op=='attend' and team and team['leader_id']==p.cid:
                allowed={r[0] for r in db.execute('SELECT cid FROM native_banquet_guests WHERE room=? AND invited=1',(row['id'],))}
                allowed.update((row['owner'],row['partner']))
                if any(not m['away'] and m['character_id'] not in allowed for m in team['members']):
                    raise ValueError('请让未受邀的队友先暂离，再带队入席。')
            amount=0
            if guest and not guest['paid']:
                n=db.execute('SELECT count(*) FROM native_banquet_guests WHERE room=? AND invited=1',(row['id'],)).fetchone()[0]
                amount=budget(row)//n
                db.execute('UPDATE native_banquet_guests SET paid=? WHERE room=? AND cid=?',(amount,row['id'],p.cid))
                db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(amount,p.cid))
            travel_packets=travel(game,HOSTESS) if op=='attend' else ()
            return game.defer_packets(lambda:(*travel_packets,*p.attribute_packets(),text_notice(f'已入席，领取红包{amount}两。' if amount else '已入席。')))
    raise ValueError('婚宴选项无效。')


def receive(game,mid,reader):
    from native946_afei_society import spouse,spend_cash
    from native946_dating import blocked
    p=game.progression
    if mid==2358:
        from native946_wedding import SCENE,MATCHMAKER
        reader.finish()
        check_npc(game,(SCENE,MATCHMAKER))
        with p.transaction(write=False) as db:
            if not spouse(db,p.cid):raise ValueError('请在婚礼结束后使用新婚指南。')
        return travel(game,CLERK)
    check_npc(game,CLERK)
    with p.transaction(write=mid!=2199) as db:
        if mid==2199:
            reader.finish()
            return scheduled(db,2194)
        if mid==2204:
            reader.finish()
            return travel(game,MALL)
        if mid==2200:
            owner,year,month,hour,day,minute,fund=[reader.integer() for _ in range(7)]
            reader.finish()
            rel=spouse(db,p.cid)
            if owner!=p.cid or not rel:raise ValueError('仅已婚预订人可为本人预订。')
            start=int(datetime(year,month,day,hour,minute,tzinfo=TZ).timestamp())
            now=stamp()
            if minute or not now<start<=now+DAYS_AHEAD*86400 or fund<MIN_FUND:
                raise ValueError('请选择未来七天的整点场次，红包至少50万两。')
            if mine(db,p.cid) or mine(db,rel['partner']) or db.execute('SELECT 1 FROM native_banquets WHERE start=?',(start,)).fetchone():
                raise ValueError('夫妻已有婚宴，或该场次已被预订。')
            spend_cash(db,p.cid,fund)
            room=db.execute('INSERT INTO native_banquets(owner,partner,start,fund) VALUES(?,?,?,?)',(p.cid,rel['partner'],start,fund)).lastrowid
            result=card(db,db.execute('SELECT * FROM native_banquets WHERE id=?',(room,)).fetchone(),True)
            return game.defer_packets(lambda:(*p.attribute_packets(),result))
        if mid==2202:
            host=reader.integer();reader.finish()
            row=db.execute('SELECT * FROM native_banquets WHERE owner=? AND closed=0 AND start>? ORDER BY start LIMIT 1',(host,stamp())).fetchone()
            if not row or p.cid in (host,row['partner']) or blocked(db,p.cid,host):raise ValueError('无法申请该场婚宴。')
            if not db.execute('SELECT 1 FROM native_banquet_guests WHERE room=? AND cid=?',(row['id'],p.cid)).fetchone():
                if db.execute('SELECT count(*) FROM native_banquet_guests WHERE room=? AND invited=0',(row['id'],)).fetchone()[0]>=200:
                    raise ValueError('待审核名册已满。')
                db.execute('INSERT INTO native_banquet_guests(room,cid) VALUES(?,?)',(row['id'],p.cid))
            return text_notice('已提交参加喜宴的申请。')
        row=require_host(db,p.cid)
        if mid==2203:
            host=reader.integer();lines=[reader.string().decode('gb18030') for _ in range(3)];reader.finish()
            if host!=row['owner'] or not any(x.strip() for x in lines) or any(len(x)>36 or any(c=='#' or not c.isprintable() for c in x) for x in lines):
                raise ValueError('请按原版喜帖填写三行，每行最多36字。')
            db.execute('UPDATE native_banquets SET words=? WHERE id=?',(json.dumps(lines,ensure_ascii=False),row['id']))
            return text_notice('喜帖已保存。')
        ids=roster_ids(reader);reader.finish()
        current={g['cid']:g['invited'] for g in db.execute('SELECT * FROM native_banquet_guests WHERE room=?',(row['id'],))}
        if any(cid not in current for cid in ids):raise ValueError('名单已变化，请重新查看。')
        if mid==2198:
            if sum(current.values())+sum(not current[cid] for cid in ids)>GUEST_LIMIT:raise ValueError('受邀人数超过本服本场上限。')
            for cid in ids:
                db.execute('UPDATE native_banquet_guests SET invited=1 WHERE room=? AND cid=?',(row['id'],cid))
            notify=[cid for cid in ids if not current[cid]]
            result=applicants(db,row['id'],1)
            def deliver():
                for cid in notify:
                    peer=game.party_service.online(cid)
                    if peer:game.party_service.enqueue(peer,text_notice('收到婚宴喜帖，可在长安冯孝学处查看并按时入席。'))
                return result
            return game.defer_packets(deliver)
        if any(current[cid] for cid in ids):raise ValueError('只能拒绝尚未受邀的申请人。')
        db.executemany('DELETE FROM native_banquet_guests WHERE room=? AND cid=?',[(row['id'],cid) for cid in ids])
        return applicants(db,row['id'],0)
