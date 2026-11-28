"""Daily NPC tasks with durable ownership and reward receipts."""
from datetime import datetime,timedelta,timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from random import Random
from secrets import token_hex
from time import time,monotonic
import json
import sqlite3
from collections import deque

REFERENCE_WIRE_VERSION=12

from native946_codec import packet, screen_notice, text_notice
from native946_sanjie_items import (BRANCH_ITEM as SANJIE_ITEM_BRANCH,
                                    ITEMS as SANJIE_ITEMS,
                                    branch_name as sanjie_item_name,
                                    consume as consume_sanjie_item,
                                    count as count_sanjie_item,
                                    grant as grant_sanjie_item,
                                    quest_item as sanjie_quest_item)
from native946_equipment import DATA
from native946_map import load_map
from native946_navigation import task_trace_title
from native946_world import world
from native946_wilderness import WildBattle,POLICY as WILD_POLICY,enter_shared_battle
from native946_school import (MASTERS, TASK_LEVEL, TASK_LIMIT, OBJECTIVE_NAMES, PATROL_MAPS, PATROL_RADIUS, VISIT_TARGETS,
                              MEDICINE_SUPPLY_AMOUNT, SUPPLY_MEDICINES, School, add_contribution, base_school, draw_objective)
from native946_school_daily import completion_packets, record_completion, reward_packets

GIVERS={tuple(v['giver']):k for k,v in DATA['activities'].items() if v.get('giver')}
ACTIVITIES=dict(DATA['activities'],school=dict(name='师门任务',level=TASK_LEVEL,ascension=0,
    team=False,limit=TASK_LIMIT,pet_factor=1))
from native946_daily_content import DATA as DAILY_CONTENT
TREASURE=DAILY_CONTENT['treasure']
ACTIVITIES['treasure']=dict(name='普通藏宝图',level=TREASURE['level'],ascension=0,team=False,
                            limit=TREASURE['limit'],giver=TREASURE['giver'],maps=TREASURE['maps'])
TTL=1200
ENCOUNTERS=json.loads(Path(__file__).with_name('native946_quest_encounter_data.json').read_text('utf8'))
# 【2026-11-27 真服三界令流程】绿/红光圈、两段对话、回合增援、战后台词的数据源
DUEL=json.loads(Path(__file__).with_name('native946_sanjie_duel_data.json').read_text('utf8'))


def duel_script(nid):
    return DUEL['opponents'].get(str(nid), {})


def ensure_target_phase_table(db):
    # 在线老会话不会重新跑 progression 的 schema()，这里按需建表，避免刚上线时 500。
    db.execute('CREATE TABLE IF NOT EXISTS native_sanjie_target_phase ('
               'task_id INTEGER NOT NULL REFERENCES native_npc_quests(id),'
               'character_id INTEGER NOT NULL REFERENCES characters(id),'
               "phase TEXT NOT NULL CHECK(phase IN ('ready','engaged')),"
               'PRIMARY KEY(task_id,character_id))')


def target_phase(db, task_id, cid):
    # scene_packets 走只读事务（query_only=ON），这里不能建表；旧库缺表就按准备态显示。
    try:
        row=db.execute("SELECT phase FROM native_sanjie_target_phase WHERE task_id=? AND character_id=?",
                       (task_id,cid)).fetchone()
    except sqlite3.OperationalError as error:
        if 'no such table' in str(error):return 'ready'
        raise
    return row['phase'] if row else 'ready'


def set_target_phase(db, task_id, cid, phase):
    ensure_target_phase_table(db)
    db.execute('INSERT INTO native_sanjie_target_phase(task_id,character_id,phase) VALUES(?,?,?) '
               'ON CONFLICT(task_id,character_id) DO UPDATE SET phase=excluded.phase',
               (task_id,cid,phase))


def sanjie_tier_label(tier):
    return tier.get('task_open') or tier['branch']


def sanjie_tier_hint(tier):
    low,high=tier.get('level_range',(tier['level'],None))
    span=str(low)+'-'+str(high)+'级' if high else str(low)+'级以上'
    return tier['branch']+span+'/每日'+str(tier['limit'])+'次'


def lotus_grade(s):
    """真服 grade 口径：grade + 转*1000 + 飞升*10000 + 封圣*100000（与 native946_tasks.grade_number 一致）。"""
    return int(s.get('level') or 0)+int(s.get('rebirth') or 0)*1000+int(s.get('ascension') or 0)*10000+int(s.get('sanctification') or 0)*100000


def sanjie_targets(tier):
    """三界令一环内的目标链（官服世界表真实 NPC，按击杀顺序）。

    【真服口径】一轮 = 一环；一环要连续击杀 N 个指定目标，进度 display 为
    「第 k/N 个目标」。tier['targets'] 是权威数据，opponents 只是旧字段兼容。
    """
    nodes=tier.get('targets') or tier.get('opponents') or []
    return [n for n in nodes if n.get('npc_id')]


def quest_rings(kind,branch=0):
    """三界令一环内的目标数（不是环数：一轮就是一环）；莲花洞差事 8 环；其他任务固定 10 环。"""
    meta=ACTIVITIES.get(kind) or {};tiers=meta.get('tiers') or []
    if kind=='sanjie' and type(branch) is int and 0<=branch<len(tiers):
        return int(tiers[branch].get('rings') or 10)
    # 【2026-11-27 莲花洞差事】真服 set133 八环 16794-16801
    if kind=='lotus':return int(meta.get('rings') or 8)
    if kind=='lotus_help':return 1
    return 10


def numbers(mid,*values):return packet(mid,['number']*len(values),values)
def notice(text):return text_notice(text)


def sanjie_reward_text(value):
    # 【真服】战斗结算即时飘字：一环内每清掉一个目标都给经验与现金；
    # 三界令只在清完一环最后一个目标时以「枚」发放，不是每个目标的积分。
    lines=['您获得#G'+str(value.get('experience',0))+'#n经验']
    if value.get('gold'):lines.append('您获得#G'+str(value['gold'])+'#n两现金')
    if value.get('points'):lines.append('您获得#G'+str(value['points'])+'#n枚三界令')
    elif value.get('token_capped'):lines.append('今日三界令已达上限')
    return '#r'.join(lines)


def day_key(now=None):
    return (datetime.fromtimestamp(time() if now is None else now,timezone.utc)+timedelta(hours=-4)).date().isoformat()


def day_start_epoch(now=None):
    """与 day_key 同一口径（GMT-4）的当天起点时间戳。"""
    stamp=int(time() if now is None else now)-4*3600
    return stamp//86400*86400+4*3600


# 【流程表】每日三界令上限（按转生/等级）：0转40~102级4枚；1转30~102级5枚；
# 1转103~122级6枚；2转45~122级7枚；2转123~142级8枚。
TOKEN_CAP_STEPS=((0,40,102,4),(1,30,102,5),(1,103,122,6),(2,45,122,7),(2,123,142,8))


def sanjie_token_cap(snapshot):
    rebirth=int(snapshot.get('rebirth') or 0);level=int(snapshot.get('level') or 1)
    for rebirth_need,low,high,cap in TOKEN_CAP_STEPS:
        if rebirth==rebirth_need and low<=level<=high:return cap
    return TOKEN_CAP_STEPS[-1][3]


def spawn_position(scene,rng):
    catalog=world();grid=load_map(scene)
    anchors=[tuple(r['arrival']) for r in catalog.data['portals']+catalog.data['npc_transports']
             if r['to']==scene and grid.walkable(*r['arrival'])]
    if not anchors:raise ValueError('此场景没有已核对的任务落点。')
    return rng.choice(encounter_cells(scene, rng.choice(anchors)))


@lru_cache(maxsize=128)
def encounter_cells(scene, anchor):
    grid=load_map(scene)
    seen={anchor};queue=deque([(anchor,0)]);choices=[]
    while queue:
        (x,y),distance=queue.popleft()
        if distance>=4:choices.append((x,y))
        if distance==12:continue
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            other=x+dx,y+dy
            if other not in seen and grid.walkable(*other):seen.add(other);queue.append((other,distance+1))
    if not choices:raise ValueError('此场景暂时没有可达的任务目标位置。')
    return tuple(choices)


def school_patrol_cells(scene, giver):
    npc = world().npc(scene, giver)
    anchor = load_map(scene).nearest_walkable(npc['x']//20, npc['y']//20)
    return encounter_cells(scene, anchor)


def schema(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS native_npc_quests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,token TEXT NOT NULL UNIQUE,kind TEXT NOT NULL,
        branch INTEGER NOT NULL,leader_id INTEGER NOT NULL REFERENCES characters(id),
        created INTEGER NOT NULL,expires INTEGER NOT NULL,scene INTEGER NOT NULL,
        x INTEGER NOT NULL,y INTEGER NOT NULL,npc INTEGER NOT NULL,name TEXT NOT NULL,
        shape INTEGER NOT NULL,dynamic INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS native_npc_quest_members (
        task_id INTEGER NOT NULL REFERENCES native_npc_quests(id),character_id INTEGER NOT NULL REFERENCES characters(id),
        ring INTEGER NOT NULL CHECK(ring BETWEEN 1 AND 10),state TEXT NOT NULL,
        PRIMARY KEY(task_id,character_id));
      CREATE INDEX IF NOT EXISTS native_npc_quest_owner ON native_npc_quest_members(character_id,state);
      CREATE TABLE IF NOT EXISTS native_npc_activity_progress (
        character_id INTEGER NOT NULL REFERENCES characters(id),kind TEXT NOT NULL,day TEXT NOT NULL,
        accepted INTEGER NOT NULL DEFAULT 0,completed INTEGER NOT NULL DEFAULT 0,
        next_ring INTEGER NOT NULL DEFAULT 1 CHECK(next_ring BETWEEN 1 AND 10),
        PRIMARY KEY(character_id,kind));
      CREATE TABLE IF NOT EXISTS native_npc_quest_rewards (
        task_id INTEGER NOT NULL REFERENCES native_npc_quests(id),character_id INTEGER NOT NULL REFERENCES characters(id),
        battle_id TEXT NOT NULL,experience INTEGER NOT NULL,gold INTEGER NOT NULL,pet_experience INTEGER NOT NULL,
        points INTEGER NOT NULL,drops TEXT NOT NULL,rule_version TEXT NOT NULL,
        PRIMARY KEY(task_id,character_id));
      CREATE TABLE IF NOT EXISTS native_npc_quest_wallet (
        character_id INTEGER PRIMARY KEY REFERENCES characters(id),sanjie INTEGER NOT NULL DEFAULT 0 CHECK(sanjie>=0));
      CREATE TABLE IF NOT EXISTS native_sanjie_target_phase (
        task_id INTEGER NOT NULL REFERENCES native_npc_quests(id),character_id INTEGER NOT NULL REFERENCES characters(id),
        phase TEXT NOT NULL CHECK(phase IN ('ready','engaged')),PRIMARY KEY(task_id,character_id));
      CREATE TABLE IF NOT EXISTS native_sanjie_branch_progress (
        character_id INTEGER NOT NULL REFERENCES characters(id),branch INTEGER NOT NULL CHECK(branch BETWEEN 0 AND 6),
        day TEXT NOT NULL,accepted INTEGER NOT NULL DEFAULT 0,completed INTEGER NOT NULL DEFAULT 0,
        next_ring INTEGER NOT NULL DEFAULT 1 CHECK(next_ring BETWEEN 1 AND 10),
        PRIMARY KEY(character_id,branch));
      CREATE TABLE IF NOT EXISTS native_npc_pending_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,task_id INTEGER NOT NULL REFERENCES native_npc_quests(id),
        character_id INTEGER NOT NULL REFERENCES characters(id),reference_type INTEGER NOT NULL,amount INTEGER NOT NULL CHECK(amount>0),
        UNIQUE(task_id,character_id,reference_type));
      CREATE TABLE IF NOT EXISTS native_school_supply_tasks (
        task_id INTEGER PRIMARY KEY REFERENCES native_npc_quests(id),
        item_type INTEGER NOT NULL CHECK(item_type>0));
      CREATE TABLE IF NOT EXISTS native_school_quest_details (
        task_id INTEGER PRIMARY KEY REFERENCES native_npc_quests(id),
        objective TEXT NOT NULL CHECK(objective IN ('visit','supply','patrol')),
        amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 3));
      CREATE TABLE IF NOT EXISTS native_school_patrol_progress (
        task_id INTEGER NOT NULL, character_id INTEGER NOT NULL, first_battle TEXT NOT NULL,
        PRIMARY KEY(task_id,character_id),
        FOREIGN KEY(task_id,character_id) REFERENCES native_npc_quest_members(task_id,character_id));
      CREATE TABLE IF NOT EXISTS native_school_milestones (
        character_id INTEGER PRIMARY KEY REFERENCES characters(id), earned_day TEXT NOT NULL);
    ''')
    # 【2026-11-28 七档迁移】旧库的 native_sanjie_branch_progress 只容纳少量档位
    # （CHECK 分别写成 0 AND 3 / 0 AND 4）。流程表重建后是七档（0..6），
    # CREATE TABLE IF NOT EXISTS 不会改旧表，这里按 PRAGMA 读到的建表 SQL 检测并重建，
    # 保留所有已有点数记录。
    ddl = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='native_sanjie_branch_progress'").fetchone()
    old_sql = ddl[0] if ddl else ''
    if old_sql and 'BETWEEN 0 AND 6' not in old_sql:
        rows = [dict(r) for r in db.execute('SELECT * FROM native_sanjie_branch_progress')]
        db.execute('DROP TABLE native_sanjie_branch_progress')
        db.executescript('''CREATE TABLE native_sanjie_branch_progress (
          character_id INTEGER NOT NULL REFERENCES characters(id),branch INTEGER NOT NULL CHECK(branch BETWEEN 0 AND 6),
          day TEXT NOT NULL,accepted INTEGER NOT NULL DEFAULT 0,completed INTEGER NOT NULL DEFAULT 0,
          next_ring INTEGER NOT NULL DEFAULT 1 CHECK(next_ring BETWEEN 1 AND 10),
          PRIMARY KEY(character_id,branch));''')
        for r in rows:
            db.execute('INSERT INTO native_sanjie_branch_progress(character_id,branch,day,accepted,completed,next_ring) '
                       'VALUES(?,?,?,?,?,?)', (r['character_id'], r['branch'], r['day'], r['accepted'],
                                                r['completed'], r.get('next_ring', 1)))
    db.execute("INSERT OR IGNORE INTO native_school_milestones SELECT character_id,day "
               "FROM native_npc_activity_progress WHERE kind='school' AND completed>=?", (TASK_LIMIT,))


def active_records(db,cid,now=None):
    rows = [dict(r) for r in db.execute('SELECT q.*,m.ring,s.item_type AS supply_item, '
                "coalesce(d.objective,CASE WHEN s.item_type IS NOT NULL THEN 'supply' END) AS school_objective, "
                'coalesce(d.amount,1) AS supply_amount, p.first_battle AS patrol_first_battle FROM native_npc_quests q '
                'JOIN native_npc_quest_members m ON m.task_id=q.id LEFT JOIN native_school_supply_tasks s ON s.task_id=q.id '
                'LEFT JOIN native_school_quest_details d ON d.task_id=q.id '
                'LEFT JOIN native_school_patrol_progress p ON p.task_id=q.id AND p.character_id=m.character_id '
                'WHERE m.character_id=? AND m.state=\'active\' AND q.expires>? ORDER BY q.id',
                (cid,int(time() if now is None else now)))]
    # 【历史脏行自愈】旧版 advance_sanjie 的 INSERT 把 kind/branch 写反，库里会留下
    # kind='0'、branch='sanjie' 这种行；一旦被读出来就会在 ACTIVITIES[整数] 处爆 KeyError。
    # 这里在读取入口原位纠正，无法识别的直接跳过，不让一条脏数据拖垮整段对话。
    result=[]
    for row in rows:
        kind=row.get('kind')
        if kind not in ACTIVITIES:
            branch=row.get('branch')
            if branch in ACTIVITIES:
                row['kind']=branch
                try:row['branch']=int(kind)
                except (TypeError,ValueError):row['branch']=0
            else:
                continue
        result.append(row)
    rows=result
    # Apply the medicine rule to accepted tasks saved with an older quantity.
    for row in rows:
        if row['supply_item'] in SUPPLY_MEDICINES:
            row['supply_amount'] = MEDICINE_SUPPLY_AMOUNT
    return rows


def reward(kind,level,ring,rng,branch=0,*,rare_available=True):
    if kind not in ACTIVITIES or type(level) is not int or level<1 or type(ring) is not int or not 1<=ring<=quest_rings(kind,branch):
        raise ValueError('任务奖励参数无效。')
    meta=ACTIVITIES[kind];drops={};points=0
    if kind=='ghost':xp=level*level*(10+ring)//10+rng.randint(500,2000);cash=1+ring*10+rng.randint(1,10)
    elif kind=='king':xp=level*level*ring//4;cash=1+ring*50+rng.randint(1,10)
    elif kind=='heaven':xp=level*level*(40+ring)//40;cash=1+ring*10+rng.randint(1,50)
    elif kind=='treasure':
        return dict(experience=0,gold=0,guardian_experience=0,points=0,
                    drops={TREASURE['reference_item']:1},rare=False,policy=TREASURE['version'],victory=True)
    elif kind=='school':
        xp=level*level*(30+ring)//30
        return dict(experience=xp,gold=1+ring*3,guardian_experience=xp,points=0,drops={},
                    rare=False,policy='school-local-v1',victory=True)
    else:
        if type(branch) is not int or not 0<=branch<len(meta['targets']):raise ValueError('三界令分支无效。')
        target=meta['targets'][branch];den=target['denominator'];xp=level*level*(den+ring)//den
        cash=1+ring*10
        # 【真服】一轮为一环：只有清掉环内最后一个目标才发放三界令，中途只给经验与现金。
        last=ring==quest_rings(kind,branch)
        # 【流程表】三界令枚数按档位写死：40御前4 / 50捉拿4 / 60长安驱邪5 / 70扬威5 / 80收服6 / 90武林6 / 100破除7。
        tier=(meta.get('tiers') or [{}])[branch] if kind=='sanjie' else {}
        points=int(tier.get('token_points') or target['points']) if last else 0
        if last:xp*=2;cash*=2
    rare=False
    if kind=='sanjie':
        if ring==quest_rings(kind,branch) and rng.randint(1,1000)<=500:drops[rng.choice(meta['pools'][0])]=rng.randint(1,5)
    elif (kind!='ghost' or ring%2==0) and (kind!='king' or rng.randint(1,100)<=50):
        roll=rng.randint(1,1000);pools=meta['pools']
        if kind=='king' and roll==1 and rare_available:drops[rng.choice(pools[0])]=1;rare=True
        elif kind in ('ghost','heaven') and roll<=(1 if kind=='ghost' else 3) and rare_available:drops[2015]=1;rare=True
        elif roll<=100:drops[rng.choice(pools[1] if kind=='king' else pools[0])]=1
        elif roll<=300:drops[rng.choice(pools[2] if kind=='king' else pools[1])]=1
        else:drops[rng.choice(pools[3] if kind=='king' else pools[2])]=rng.randint(1,7 if kind=='heaven' else 3)
    return dict(experience=xp,gold=cash,guardian_experience=xp*meta['pet_factor'],points=points,drops=drops,rare=rare,
                policy=DATA['version'],victory=True)


def settle_reward(db, game, task, ring, receipt_id, value):
    from native946_experience_charm import reward_experience
    cid = game.progression.cid
    value['experience'] = reward_experience(db, cid, value['experience'], int(time()))
    db.execute('INSERT INTO native_npc_quest_rewards VALUES(?,?,?,?,?,?,?,?,?)',
               (task['id'],cid,receipt_id,value['experience'],value['gold'],value['guardian_experience'],
                value['points'],json.dumps(value['drops']),value.get('policy',DATA['version'])))
    # 【流程表·每日上限】按转生/等级封顶每日三界令枚数（默认关闭，rules.daily_token_cap=true 才生效）。
    if task['kind']=='sanjie' and value.get('points') and ACTIVITIES['sanjie'].get('daily_token_cap'):
        cap=sanjie_token_cap(game.progression.snapshot())
        earned=db.execute('SELECT coalesce(sum(r.points),0) FROM native_npc_quest_rewards r '
                          "JOIN native_npc_quests q ON q.id=r.task_id WHERE r.character_id=? "
                          "AND q.kind='sanjie' AND q.created>=?",(cid,day_start_epoch())).fetchone()[0]
        allowed=max(0,cap-(int(earned)-int(value['points'])))
        if allowed!=int(value['points']):
            value['points']=allowed;value['token_capped']=True
            db.execute('UPDATE native_npc_quest_rewards SET points=? WHERE task_id=? AND character_id=?',
                       (allowed,task['id'],cid))
    db.execute("UPDATE native_npc_quest_members SET state='completed' WHERE task_id=? AND character_id=?",
               (task['id'],cid))
    next_ring = ring % quest_rings(task['kind'],task.get('branch') or 0) + 1
    if task['kind']=='school':
        day = day_key()
        rollover = db.execute("UPDATE native_npc_activity_progress SET day=?,accepted=1,completed=0 "
                              "WHERE character_id=? AND kind='school' AND day<>?", (day,cid,day)).rowcount
        if rollover:
            next_ring = 2
    sanjie_final = task['kind']=='sanjie' and ring>=quest_rings('sanjie',task.get('branch') or 0)
    db.execute('UPDATE native_npc_activity_progress SET completed=completed+?,next_ring=? WHERE character_id=? AND kind=?',
               (1 if task['kind']!='sanjie' or sanjie_final else 0,next_ring,cid,task['kind']))
    if task['kind']=='sanjie':
        # 【真服】一轮为一环：只有清完一环内最后一个目标才 +1 轮，中途只推进目标序号。
        db.execute('UPDATE native_sanjie_branch_progress SET completed=completed+?,next_ring=? '
                   'WHERE character_id=? AND branch=?',(1 if sanjie_final else 0,next_ring,cid,task['branch']))
    if task['kind']=='school':
        add_contribution(db,cid,10)
        value.update(record_completion(db,cid,day))
    else:
        db.execute('INSERT INTO native_npc_quest_wallet(character_id,sanjie) VALUES(?,?) '
                   'ON CONFLICT(character_id) DO UPDATE SET sanjie=sanjie+excluded.sanjie',(cid,value['points']))
    game.characters.settle_battle(game.character['owner'],cid,'npcquest:'+str(task['id'])+':'+str(cid),True,
                                  experience=value['experience'],gold=value['gold'],advance_quest=False)
    game.auto_level()


def deliver(progression,db):
    cid=progression.cid;delivered=[]
    for row in db.execute('SELECT * FROM native_npc_pending_items WHERE character_id=? ORDER BY id',(cid,)).fetchall():
        if row['reference_type']==TREASURE['reference_item']:
            mapped=TREASURE['item'];maximum=1
        else:
            mapped=DATA['reward_map'].get(str(row['reference_type']))
            if mapped is None:continue
            native=mapped['type'] if isinstance(mapped,dict) else mapped
            maximum=1 if isinstance(mapped,dict) else DATA['reward_metadata'][str(native)]['max_stack']
        kind=mapped['type'] if isinstance(mapped,dict) else mapped
        remaining=row['amount']
        if maximum>1:
            for stack in db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND page=8 AND type=? AND amount<? ORDER BY id',(cid,kind,maximum)).fetchall():
                add=min(maximum-stack['amount'],remaining);remaining-=add
                db.execute('UPDATE inventory SET amount=amount+? WHERE id=?',(add,stack['id']))
                if not remaining:break
        while remaining:
            occupied={r[0] for r in db.execute('SELECT slot FROM inventory WHERE character_id=? AND page=8',(cid,))}
            slot=next((n for n in range(1,25) if n not in occupied),None)
            if slot is None:break
            amount=min(maximum,remaining);remaining-=amount
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,?)',(cid,kind,slot,amount)).lastrowid
            if isinstance(mapped,dict):
                if 'neidan' in mapped:db.execute('INSERT INTO legacy_neidan_items(item_id,kind) VALUES(?,?)',(iid,mapped['neidan']))
                elif 'equipment' in mapped:
                    from native946_equipment import persist
                    profile=DATA['rare_equipment'][str(mapped['equipment'])]
                    persist(db,cid,iid,profile,profile['fixed_properties'])
                else:raise ValueError('任务奖励实例类型未核定。')
        if remaining:db.execute('UPDATE native_npc_pending_items SET amount=? WHERE id=?',(remaining,row['id']))
        else:db.execute('DELETE FROM native_npc_pending_items WHERE id=?',(row['id'],))
        if remaining!=row['amount']:delivered.append((row['reference_type'],row['amount']-remaining))
    progression._cached_snapshot=None
    return delivered


class Quests:
    def __init__(self,game):self.g=game;self.p=game.progression

    def active(self,kind=None):
        with self.p.transaction(write=False) as db:rows=active_records(db,self.p.cid)
        return next((r for r in rows if r['kind']==kind),None) if kind else rows

    def pending_text(self,db):
        rows=db.execute('SELECT reference_type,sum(amount) amount FROM native_npc_pending_items WHERE character_id=? GROUP BY reference_type',(self.p.cid,)).fetchall()
        return '、'.join(DATA['reference_items'].get(str(r['reference_type']),{}).get('name','参考物品'+str(r['reference_type']))+'×'+str(r['amount']) for r in rows) or '无'

    # ---- 莲花洞差事（真服 set133 八环 + set183 寻求帮助）----
    def lotus_doing(self):
        return self.active('lotus')

    def lotus_ring_text(self,row):
        meta=ACTIVITIES['lotus'];ring=int(row['ring'])
        targets=meta['ring_targets'];texts=meta['task_texts']
        node=targets[(ring-1)%len(targets)]
        text=texts[(ring-1)%len(texts)].replace('{目标}',node['name'])
        return text+'#r当前这一环要找的是#Y'+node['name']+'#W。',node

    def lotus_menu(self,npc):
        nid=npc['npc_id']
        doing=self.lotus_doing()
        if doing:
            ring=int(doing['ring']);total=quest_rings('lotus')
            text,node=self.lotus_ring_text(doing)
            body=('大王的差事还没办完呢——第'+str(ring)+'/'+str(total)+'环。#r'+text+
                  '#r要是办不动，也可以花#Y5000两#W请太上老君帮个忙。')
            choices=[('前往当前任务目标',dict(kind='npc_quest',op='navigate',task=doing['id'])),
                     ('寻求帮助',dict(kind='npc_quest',op='lotus_help')),
                     ('取消当前任务',dict(kind='npc_quest',op='cancel',task=doing['id'])),
                     ('算了，这就去办差事',dict(kind='npc_quest',op='close'))]
            return self._menu(nid,body,choices)
        body=('我是这莲花洞看炉子的小鬼。精细鬼替大王派下差事，按吩咐去办。'
              '上交#Y10个三界令#W，我就把大王的差事交给你，共八环，环环有赏。')
        choices=[('我要接莲花洞差事（上交10个三界令）',dict(kind='npc_quest',op='accept',activity='lotus',branch=0)),
                 ('了解如何做任务',dict(kind='npc_quest',op='lotus_rules')),
                 ('算了，这就去办差事',dict(kind='npc_quest',op='close'))]
        return self._menu(nid,body,choices)

    def menu(self,npc):
        location=(npc['scene_id'],npc['npc_id'])
        if location==tuple(TREASURE['giver']):
            current=self.active('treasure')
            if current:
                choices=[('前往强盗所在处',dict(kind='npc_quest',op='navigate',task=current['id'])),
                         ('取消挖宝任务',dict(kind='npc_quest',op='cancel',task=current['id']))]
            else:
                choices=[('领取挖宝任务',dict(kind='npc_quest',op='accept',activity='treasure'))]
            choices.append(('领取暂存任务奖励',dict(kind='npc_quest',op='claim',activity='treasure')))
            return self._menu(npc['npc_id'],'50级起可单人领取挖宝任务。击败强盗获得普通藏宝图。'
                              +'#r本机任务限时30分钟，每日最多10次。右键使用宝图获取地点提示，到点再次使用挖宝。',choices)
        kind=GIVERS.get(location)
        # 【2026-11-27 莲花洞差事 · 真服 set133/set183 抓包 1:1】精细鬼（莲花洞 4544）
        # 原版 npcway=13300 一点就上交 10 个三界令接差事；这里改为对话确认后接取，
        # 正在做差事时可「寻求帮助」花 5000 两请兜率宫太上老君。八环目标/台词全用真服原文。
        if kind=='lotus' or location==tuple(ACTIVITIES['lotus']['giver']):
            return self.lotus_menu(npc)
        if not kind:return None
        current=next((r for r in self.active() if r['npc']==npc['npc_id'] and r['scene']==npc['scene_id']),None)
        if current:
            choices=[('挑战任务目标',dict(kind='npc_quest',op='fight',task=current['id']))]
            return self._menu(npc['npc_id'],'这是'+ACTIVITIES[current['kind']]['name']+'的第'+str(current['ring'])+'环目标。',choices)
        if not kind:return None
        from native946_workshops import TASK_GIVERS
        rule=TASK_GIVERS[(npc['scene_id'],npc['npc_id'])]['description']
        choices=[('了解任务规则',dict(kind='npc_quest',op='rules',activity=kind))]
        current = self.active(kind)
        if kind=='sanjie':
            if current:
                choices=[('前往当前任务目标',dict(kind='npc_quest',op='navigate',task=current['id'])),
                         ('取消当前任务',dict(kind='npc_quest',op='cancel',task=current['id'])),
                         ('查询队员完成三界令任务情况',dict(kind='npc_quest',op='sanjie_team',activity=kind)),
                         ('算了，让我再考虑一下',dict(kind='npc_quest',op='close'))]
                # 【流程表·道具门槛】长安驱邪/破除邪阵用的是消耗型任务道具，
                # 失败或丢光了要能补，否则这一轮就卡死在原地。
                item=sanjie_quest_item(current['branch'])
                if item:
                    choices.insert(1,('补领'+SANJIE_ITEMS[item]['name'],
                                      dict(kind='npc_quest',op='sanjie_kit',activity=kind)))
                return self._menu(npc['npc_id'],'你还有三界令任务在进行中。',choices)
            # 【真服截图一比一 · 2026-11-27】首层 5 选项逐字对齐截图（含标点）
            choices=[('好吧，我愿意接受大唐的任务',dict(kind='npc_quest',op='sanjie_tiers',activity=kind)),
                     ('了解如何做任务',dict(kind='npc_quest',op='sanjie_rules',activity=kind)),
                     ('查询队员完成三界令任务情况',dict(kind='npc_quest',op='sanjie_team',activity=kind)),
                     ('我要雇佣侠客帮我完成任务',dict(kind='npc_quest',op='sanjie_hire',activity=kind)),
                     ('算了，让我再考虑一下',dict(kind='npc_quest',op='close'))]
            return self._menu(npc['npc_id'],
                              '我是唐王任命的大唐任务发布使，完成我的任务有助于提高你在大唐的地位，你愿意接受这些任务吗？',
                              choices)
        if current:
            choices.extend([('前往当前任务目标',dict(kind='npc_quest',op='navigate',task=current['id'])),
                            ('取消当前任务',dict(kind='npc_quest',op='cancel',task=current['id']))])
        else:choices.append(('领取下一环',dict(kind='npc_quest',op='accept',activity=kind,branch=0)))
        if kind=='ghost':
            from native946_afei_expansion import ghost_options
            choices.extend(ghost_options(self.g))
        choices.append(('领取暂存任务奖励',dict(kind='npc_quest',op='claim',activity=kind)))
        tip='#r每10环一轮，限时20分钟完成当前任务。'
        return self._menu(npc['npc_id'],rule+tip,choices)

    def sanjie_team_menu(self,nid):
        games=self.g.party_service.participants(self.g)
        lines=[]
        with self.p.transaction(write=False) as db:
            for g in games:
                cid=g.character['id']
                rows=db.execute('SELECT branch,accepted,completed FROM native_sanjie_branch_progress '
                                'WHERE character_id=? AND day=?',(cid,day_key())).fetchall()
                done=sum(r['completed'] for r in rows)
                branches=len([r for r in rows if r['accepted'] or r['completed']])
                lines.append('#r'+g.character['name']+'：今日完成 '+str(done)+' 环，已领 '+str(branches)+' 档')
        text='三界令任务完成情况：'+((''.join(lines)) if lines else '#r当前没有队员。')
        return self._menu(nid,text,[('查看可领取档位',dict(kind='npc_quest',op='sanjie_tiers',activity='sanjie')),
                                    ('算了，让我再考虑一下',dict(kind='npc_quest',op='close'))])

    def _menu(self,nid,text,choices):
        self.g.dialog_actions=[action for label,action in choices]
        return self.g.menu(text,[label for label,action in choices],nid)

    def validate_giver(self,nid,kind):
        meta=ACTIVITIES.get(kind);c=self.g.character
        if kind=='school':
            master=MASTERS.get((c['map_id'],nid))
            if not master or master!=base_school(self.p.snapshot()['school']):
                raise ValueError('请向自己门派的师父领取或办理师门任务。')
        elif not meta or [c['map_id'],nid]!=meta['giver']:raise ValueError('任务领取人不匹配。')
        npc=world().npc(c['map_id'],nid)
        if max(abs(npc['x']//20-c['x']),abs(npc['y']//20-c['y']))>12:raise ValueError('请走近任务领取人。')

    def target(self,row):
        c=self.g.character
        if c['map_id']!=row['scene'] or max(abs(c['x']-row['x']),abs(c['y']-row['y']))>12:
            raise ValueError('请走到当前任务目标附近。')

    def execute(self,nid,action):
        op=action['op']
        # 【真服】关闭对话不受战斗状态影响：三界令战后结算刚发完台词框，
        # 玩家点「离开」时 battle 可能还没完全收尾，这里必须永远能关。
        if op=='close':
            # 只回 dlg_npc_chat，让客户端收掉对话框。以前这里回一个空正文、
            # 零选项的 1025，客户端会再画一个空白对话框，得关两次。
            self.g.dialog_actions=[];self.g.dialog_open=False;self.g.dialog_npc=None
            return packet(1183,['string'],['dlg_npc_chat'])
        if self.g.battle:raise ValueError('请先结束当前战斗。')
        if op=='sanjie_tiers':
            self.validate_giver(nid,'sanjie')
            tiers=ACTIVITIES['sanjie']['tiers']
            choices=[(sanjie_tier_label(t),dict(kind='npc_quest',op='accept',activity='sanjie',branch=i))
                     for i,t in enumerate(tiers)]
            choices.append(('算了，让我再考虑一下',dict(kind='npc_quest',op='close')))
            # 【真服截图一比一】二级菜单标题就是「选择任务：」
            return self._menu(nid,'选择任务：',choices)
        if op=='sanjie_rules':
            # 【真服截图一比一】「了解如何做任务」专属说明；红字标签 #R…#W 与截图一致
            # 【流程表】门槛 40 级、每日 20 次、七档按等级匹配
            self.validate_giver(nid,'sanjie')
            text=('凡是等级达到或超过40级的玩家每天可以组队（三人或三人以上）在我这领取'
                  '#R三界令任务#W，然后根据任务提示完成任务，我将会给与你们一定的奖励。#r'
                  '任务按自身等级自动匹配档次：40御前比武、50捉拿刺客、60长安驱邪、70扬威西域、'
                  '80收服叛军、90武林盟主、100破除邪阵。#r'
                  '#R每个号#W每天的前20次任务都可以获得特殊奖励——#R三界令#W，'
                  '使用一定数量的三界令，就可以在三界令兑换使那里兑换到各种强大的装备。')
            return self._menu(nid,text,[('好吧，我愿意接受大唐的任务',
                                         dict(kind='npc_quest',op='sanjie_tiers',activity='sanjie')),
                                        ('算了，让我再考虑一下',dict(kind='npc_quest',op='close'))])
        if op=='sanjie_kit':
            # 【流程表·道具门槛】补领驱邪水/五行剑：按本轮剩余场次数补足，够用就不重复发。
            self.validate_giver(nid,'sanjie')
            row=self.active('sanjie')
            if row is None:raise ValueError('当前没有进行中的三界令任务。')
            item=sanjie_quest_item(row['branch'])
            if not item:raise ValueError('这一档不用道具，直接去目标处开战即可。')
            name=SANJIE_ITEMS[item]['name']
            total=quest_rings('sanjie',row['branch']);ring=max(1,int(row['ring'] or 1))
            with self.p.transaction() as db:
                have=count_sanjie_item(db,self.p.cid,item)
                need=total-ring+1
                if have>=need:
                    return notice('你身上的'+name+'还有'+str(have)+'件，够打完剩下的'+str(need)+'场了。')
                want=need-have
                grant_sanjie_item(db,self.p.cid,item,want)
                items=self.p.item_packets()
            return self.g.defer_packets(lambda:(*items,
                                               notice('已补领'+name+'×'+str(want)+'，任务道具栏已更新。')))
        if op=='sanjie_team':
            self.validate_giver(nid,'sanjie')
            return self.sanjie_team_menu(nid)
        if op=='sanjie_hire':
            self.validate_giver(nid,'sanjie')
            return self._menu(nid,'雇佣侠客的功能还没有开放，这些任务你可以自己完成，奖励一样丰厚。',
                              [('查看可领取档位',dict(kind='npc_quest',op='sanjie_tiers',activity='sanjie')),
                               ('算了，让我再考虑一下',dict(kind='npc_quest',op='close'))])
        if op=='lotus_rules':
            self.validate_giver(nid,'lotus')
            text=('莲花洞差事一共#R八环#W，找人带话也好，降妖除怪也罢，按提示一环环去办就行。'
                  '#r每环都要上交#R10个三界令#W中的一环份额来领，办完一环接着领下一环。'
                  '#r办到一半若实在过不去，可花#R5000两#W请兜率宫太上老君出手，'
                  '斗智斗勇都成，这笔钱要你出。')
            return self._menu(nid,text,[('好吧，我愿意接差事',dict(kind='npc_quest',op='accept',activity='lotus',branch=0)),
                                        ('算了，这就去办差事',dict(kind='npc_quest',op='close'))])
        if op=='lotus_help':
            self.validate_giver(nid,'lotus')
            if not self.lotus_doing():
                raise ValueError('你身上还没有大王的差事，帮什么忙？先接了差事再说。')
            cost=ACTIVITIES['lotus_help']['cost_gold']
            with self.p.transaction() as db:
                char=db.execute('SELECT gold FROM characters WHERE id=?',(self.p.cid,)).fetchone()
                if not char or char['gold']<cost:
                    raise ValueError('请老君出手要5000两打点，你身上的银两不够。')
                db.execute('UPDATE characters SET gold=gold-? WHERE id=?',(cost,self.p.cid))
            result=self.accept('lotus_help',0,giver=nid)
            self.g.last_event=dict(action='lotus_help',cost=cost)
            return result
        if op in ('rules','accept','claim','exchange_location'):
            kind=action['activity'];self.validate_giver(nid,kind)
            if op=='exchange_location':
                if kind!='sanjie':raise ValueError('请找大唐任务发布使查询三界令兑换。')
                from native946_navigation import npc_auto_trace
                merchant=world().npc(2001,4101)
                return npc_auto_trace(2001,merchant['x']//20,merchant['y']//20,4101,merchant['name'])
            if op=='accept':return self.accept(kind,action.get('branch',0),giver=nid)
            if op=='claim':
                with self.p.transaction() as db:
                    items=deliver(self.p,db);pending=self.pending_text(db);inventory=self.p.item_packets()
                return self.g.defer_packets(lambda:(*inventory,self.g.menu('已领取可交付奖励。仍暂存：'+pending,npc_id=nid)),
                                           fallback=(*inventory,notice('奖励已保存。仍暂存：'+pending)))
            from native946_workshops import Workshops,TASK_GIVERS
            text=TASK_GIVERS[tuple(ACTIVITIES[kind]['giver'])]['description']
            with self.p.transaction(write=False) as db:
                pending=self.pending_text(db)
                wallet=db.execute('SELECT sanjie FROM native_npc_quest_wallet WHERE character_id=?',(self.p.cid,)).fetchone()
                text+='#r三界令：'+str(wallet[0] if wallet else 0)+'枚'
            cadence=('一轮为一环，清完环内全部目标才结算三界令。' if kind=='sanjie'
                     else '每10环一轮。')
            return Workshops.tip(ACTIVITIES[kind]['name'],text+'#r限时20分钟，'+cadence+'取消、超时不会退回当日领取次数。#r暂存奖励：'+pending)
        row=next((r for r in self.active() if r['id']==action['task']),None)
        if row is None:raise ValueError('任务已经完成、取消或超时。')
        if op=='lotus_talk':
            # 【莲花洞差事】交谈环：与目标对话即完成本环，走与战斗一致的结算/环推进
            if row['kind']!='lotus' or nid!=row['npc']:
                raise ValueError('请与本环指定的联系人交谈。')
            nodes=ACTIVITIES['lotus']['ring_targets'];ring=int(row['ring'])
            if nodes[(ring-1)%len(nodes)].get('mode')!='talk':
                raise ValueError('这一环要与目标交手，不能只靠传话。')
            self.target(row)
            with self.p.transaction() as db:
                current=next((r for r in active_records(db,self.p.cid) if r['id']==row['id']),None)
                if current is None:raise ValueError('这一环已经办完了。')
                value=reward('lotus',self.g.progression.snapshot()['level'],ring,
                             Random(current['token']+':talk'),current['branch'])
                value['ring']=ring
                settle_reward(db,self.g,current,ring,'lotus-talk:'+str(current['id'])+':'+str(ring),value)
                ends=ACTIVITIES['lotus']['task_ends'];reply=ends[(ring-1)%len(ends)]
            self.g.progression._cached_snapshot=None
            return self.g.defer_packets(lambda:(*self.p.task_packets(),*self.scene_packets(),
                                                notice(reply+' 经验'+str(value['experience'])+'，现金'+str(value['gold'])+'。')))
        if op in ('visit','visit_other'):
            if row['school_objective']!='visit' or nid!=row['npc']:
                raise ValueError('请找本环指定的联系人。')
            self.target(row)
            if op=='visit_other':
                return self.g.world_npc_look(nid,include_school_visit=False)
            with self.p.transaction() as db:
                row=next((r for r in active_records(db,self.p.cid) if r['id']==action['task']),None)
                if row is None:
                    raise ValueError('找人任务已完成、取消或超时。')
                school=School(self.g)
                value=school.settle_errand(db,row,'visit')
            return school.errand_reply('visit','dlg_npc_chat',value)
        if op=='sanjie_stage':
            # 【真服三界令】点对话第一行「任务：[御前比武]」即接受挑战，直接进入战斗。
            if row['kind']!='sanjie' or nid!=row['npc']:
                raise ValueError('请与目标本人对话。')
            self.target(row)
            with self.p.transaction() as db:set_target_phase(db,row['id'],self.p.cid,'engaged')
            self.g.last_event=dict(action='sanjie_target_engaged',task_id=row['id'],npc=row['npc'])
            return self.start(row)
        if op=='sanjie_other':
            # 【真服三界令】「<我找你有其他事>」只是窗口里的常规入口，不触发战斗。
            if row['kind']!='sanjie' or nid!=row['npc']:
                raise ValueError('请与目标本人对话。')
            self.target(row)
            self.g.last_event=dict(action='sanjie_target_other',task_id=row['id'],npc=row['npc'])
            return text_notice('眼下你只有御前比武这一件事，点上面那行任务就能开始。')
        if op=='fight':
            if nid!=row['npc']:raise ValueError('任务目标不匹配。')
            if row['school_objective'] is not None:
                raise ValueError('请按师门任务所示方式完成。')
            self.target(row)
            return self.start(row)
        self.validate_giver(nid,row['kind'])
        if op=='navigate':
            from native946_navigation import npc_auto_trace
            return npc_auto_trace(row['scene'],row['x'],row['y'],row['npc'],row['name'])
        if op=='cancel':
            self.cancel(row['id'])
            return self.g.defer_packets(lambda:(*self.p.task_packets(),*self.scene_packets(),notice('任务已取消，当日领取次数不返还。')))
        raise ValueError('任务选项无效。')

    def cancel(self,task_id):
        if self.g.battle:raise ValueError('战斗中不能放弃任务。')
        with self.p.transaction() as db:
            changed=db.execute("UPDATE native_npc_quest_members SET state='cancelled' WHERE task_id=? AND character_id=? AND state='active'",(task_id,self.p.cid)).rowcount
            if not changed:raise ValueError('没有这项可以放弃的任务。')
            if db.execute("SELECT 1 FROM native_npc_quests WHERE id=? AND kind='school'", (task_id,)).fetchone():
                self.g._auto_school = None

    def accept(self,kind,branch=0,*,giver=None):
        if kind not in ACTIVITIES or self.g.battle:raise ValueError('当前不能领取该任务。')
        meta=ACTIVITIES[kind]
        if kind=='school':
            if MASTERS.get((self.g.character['map_id'],giver))!=branch:
                raise ValueError('师门任务领取人不匹配。')
            self.validate_giver(giver,kind)
        elif type(branch) is not int or not 0<=branch<(len(meta['targets']) if kind=='sanjie' else 1):raise ValueError('任务分支无效。')
        if kind=='ghost' and getattr(self.g,'_auto_ghost_until',0) > monotonic():
            raise ValueError('请先停止自动抓鬼。')
        if kind=='treasure':
            self.validate_giver(giver,kind)
            if self.g.party_service.team(self.p.cid) is not None:
                raise ValueError('普通藏宝图任务请单人领取。')
        games=self.g.party_service.participants(self.g)
        if not games:raise ValueError('请由队长领取任务，或先暂离队伍。')
        if kind=='school':games=[self.g]
        if meta['team'] and self.g.party_service.team(self.p.cid) is None:raise ValueError('该任务需要先建立队伍。')
        # 【流程表】三界令官服要求 3 人以上组队；本机默认 team_min=1 放宽（单人也能刷），
        # 把 reference_rules.json 的 activities.sanjie.team_min 改成 3 即按官服校验。
        minimum=int(meta.get('team_min') or 0)
        if kind=='sanjie' and minimum>1 and len(games)<minimum:
            raise ValueError('三界令任务需要'+str(minimum)+'人以上组队才能领取。')
        token=token_hex(24);rng=Random(token);now=int(time());day=day_key(now)
        tier=meta['tiers'][branch] if kind=='sanjie' else None
        # 【莲花洞差事】真服 taskOpen：上交 10 个三界令（本机为 wallet.sanjie 积分）
        if kind=='lotus' and meta.get('cost_sanjie'):
            cost=meta['cost_sanjie']
            with self.p.transaction() as db:
                if not db.execute('UPDATE native_npc_quest_wallet SET sanjie=sanjie-? '
                                  'WHERE character_id=? AND sanjie>=?',
                                  (cost,self.p.cid,cost)).rowcount:
                    raise ValueError('接大王的差事要上交10个三界令，你的三界令不够。先去做做三界令任务。')
        with self.p.transaction() as db:
            rings={}
            for g in games:
                db.execute("UPDATE native_npc_quest_members SET state='expired' WHERE character_id=? AND state='active' AND task_id IN (SELECT id FROM native_npc_quests WHERE expires<=?)",(g.character['id'],now))
                s=g.progression._snapshot(db)
                if kind=='school' and base_school(s['school'])!=branch:
                    raise ValueError('请向自己门派的师父领取任务。')
                required_level=tier['level'] if tier else meta['level']
                if s['level']<required_level or s['ascension']<meta['ascension']:
                    raise ValueError(g.character['name']+'尚未满足此任务的客户端等级条件（'+str(required_level)+'级）。')
                # 【莲花洞差事】真服 lvl=2100（2转100级）用 grade 口径校验
                if meta.get('min_grade') and lotus_grade(s)<meta['min_grade']:
                    raise ValueError(g.character['name']+'尚未达到莲花洞差事的门槛（2转100级）。')
                if any(r['kind']==kind for r in active_records(db,g.character['id'],now)):raise ValueError(g.character['name']+'已经有此类任务。')
                cid=g.character['id']
                if tier:
                    db.execute('INSERT OR IGNORE INTO native_sanjie_branch_progress(character_id,branch,day) VALUES(?,?,?)',(cid,branch,day))
                    db.execute('UPDATE native_sanjie_branch_progress SET day=?,accepted=0,completed=0,next_ring=1 WHERE character_id=? AND branch=? AND day<>?',(day,cid,branch,day))
                    db.execute('INSERT OR IGNORE INTO native_npc_activity_progress(character_id,kind,day) VALUES(?,?,?)',(cid,kind,day))
                    db.execute('UPDATE native_npc_activity_progress SET day=?,accepted=0,completed=0 WHERE character_id=? AND kind=? AND day<>?',(day,cid,kind,day))
                    progress=db.execute('SELECT * FROM native_sanjie_branch_progress WHERE character_id=? AND branch=?',(cid,branch)).fetchone()
                    daily_limit=tier['limit']
                else:
                    db.execute('INSERT OR IGNORE INTO native_npc_activity_progress(character_id,kind,day) VALUES(?,?,?)',(cid,kind,day))
                    reset_ring = ",next_ring=1" if kind == 'school' else ''
                    db.execute(f'UPDATE native_npc_activity_progress SET day=?,accepted=0,completed=0{reset_ring} WHERE character_id=? AND kind=? AND day<>?',(day,cid,kind,day))
                    progress=db.execute('SELECT * FROM native_npc_activity_progress WHERE character_id=? AND kind=?',(cid,kind)).fetchone()
                    daily_limit=meta['limit']
                if daily_limit and progress['accepted']>=daily_limit:raise ValueError(g.character['name']+'已达到当日领取上限。')
                step=int(progress['next_ring'] or 1)
                if kind=='sanjie':
                    # 【一环一档迁移】旧库里按 10 环存下的序号可能超出本档目标数，
                    # 领任务时归一到 1..N，避免奖励公式拿到越界环数直接报错。
                    total=quest_rings('sanjie',branch)
                    if not 1<=step<=total:
                        step=1
                        db.execute('UPDATE native_sanjie_branch_progress SET next_ring=1 '
                                   'WHERE character_id=? AND branch=?',(cid,branch))
                rings[cid]=step
            objective,target_id,amount = None,None,1
            if kind == 'school':
                previous = db.execute('SELECT a.item_type FROM native_school_supply_tasks a '
                                      'JOIN native_npc_quest_members m ON m.task_id=a.task_id '
                                      'WHERE m.character_id=? ORDER BY a.task_id DESC LIMIT 1',
                                      (self.p.cid,)).fetchone()
                objective,target_id,amount = draw_objective(s['level'],rng,previous[0] if previous else None)
            supply_item=target_id if objective=='supply' else None
            if objective in ('supply','visit'):
                scene,nid=(self.g.character['map_id'],giver) if supply_item else target_id
                npc=world().npc(scene,nid)
                x,y=load_map(scene).nearest_walkable(npc['x']//20,npc['y']//20)
                name,shape,dynamic,selected=npc['name'],npc['shape'],0,branch
            elif kind=='treasure':
                scene=rng.choice(meta['maps'])
                x,y=spawn_position(scene,rng)
                name,shape,nid,dynamic,selected='强盗',TREASURE['bandit_shape'],0,1,0
            elif kind in ('ghost','king','school'):
                if objective == 'patrol' and getattr(self.g, '_auto_school', None):
                    scene = self.g.character['map_id']
                    x,y = rng.choice(school_patrol_cells(scene, giver))
                else:
                    scene=rng.choice(PATROL_MAPS[branch] if objective=='patrol' else meta['maps'])
                    x,y=spawn_position(scene,rng)
                from native946_wilderness import DATA as NATIVE_WILD
                allowed=[r for r in NATIVE_WILD['species'].values() if r['name'].partition('(')[0] in ('赌鬼','酒鬼','猴刀兵','巡海夜叉','龟丞相')]
                if not allowed:raise ValueError('缺少当前客户端可以显示的任务造型。')
                shape=rng.choice(allowed)['type']
                name='可疑行人' if objective=='patrol' else rng.choice(['子时','午时','戌时'])+('鬼王' if kind=='king' else '游魂')
                nid,dynamic,selected=0,1,branch if kind=='school' else 0
            else:
                selected=branch if kind=='sanjie' else rng.randrange(len(meta['targets']));target=meta['targets'][selected]
                if kind=='sanjie' and tier and sanjie_targets(tier):
                    nodes=sanjie_targets(tier);ring=rings.get(self.p.cid,1)
                    node=nodes[(ring-1)%len(nodes)]
                    native=world().npc(node['scene_id'],node['npc_id'])
                    # 破除邪阵的护阵使者落在火焰山的「修罗X阵」实体上，造型按流程表口径覆写。
                    target=dict(scene_id=node['scene_id'],npc_id=node['npc_id'],name=node.get('name') or native['name'],
                                shape=node.get('shape') or native['shape'],x=native['x'],y=native['y'])
                # 【莲花洞差事】按环取真服目标（真 NPC 坐标/造型，名字用真服 taskText 口径）
                if kind in ('lotus','lotus_help'):
                    ring=rings.get(self.p.cid,1)
                    if kind=='lotus':
                        nodes=meta['ring_targets'];node=nodes[(ring-1)%len(nodes)]
                        native=world().npc(node['scene_id'],node['npc_id'])
                        target=dict(scene_id=node['scene_id'],npc_id=node['npc_id'],name=node.get('name') or native['name'],
                                    shape=node.get('shape') or native['shape'],x=native['x'],y=native['y'])
                        selected=(ring-1)%len(nodes)
                    else:
                        target=meta['targets'][0]
                        native=world().npc(target['scene_id'],target['npc_id'])
                        target=dict(target,x=native['x'],y=native['y'],shape=native['shape'])
                        selected=0
                scene=target['scene_id'];grid=load_map(scene);x,y=grid.nearest_walkable(target['x']//20,target['y']//20)
                nid=target['npc_id'];shape=target['shape'];name=target['name'];dynamic=0
            lifetime=TREASURE['minutes']*60 if kind=='treasure' else TTL
            qid=db.execute('INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (token,kind,selected,self.p.cid,now,now+lifetime,scene,x,y,nid,name,shape,dynamic)).lastrowid
            if supply_item:db.execute('INSERT INTO native_school_supply_tasks VALUES(?,?)',(qid,supply_item))
            if objective:db.execute('INSERT INTO native_school_quest_details VALUES(?,?,?)',(qid,objective,amount))
            if dynamic:db.execute('UPDATE native_npc_quests SET npc=? WHERE id=?',(940000+qid,qid))
            for cid,ring in rings.items():
                db.execute('INSERT INTO native_npc_quest_members VALUES(?,?,?,\'active\')',(qid,cid,ring))
                db.execute('UPDATE native_npc_activity_progress SET accepted=accepted+1 WHERE character_id=? AND kind=?',(cid,kind))
                # 【流程表·每日次数】三界令按档位单独计次（每档每日 limit 次），
                # 之前只加总表，档位表的 accepted 一直是 0，导致上限校验与"今日已领N次"都不准。
                if kind=='sanjie':
                    db.execute('UPDATE native_sanjie_branch_progress SET accepted=accepted+1 '
                               'WHERE character_id=? AND branch=?',(cid,branch))
                    # 【流程表·道具门槛】长安驱邪发驱邪水、破除邪阵发五行剑。
                    # 官服是「使用道具后点击NPC触发战斗」，这里按本档场次各发一件，
                    # 开战时逐场消耗；丢光了可以回宋寒处补领，不会把任务卡死。
                    if sanjie_quest_item(branch):
                        grant_sanjie_item(db,cid,sanjie_quest_item(branch),quest_rings('sanjie',branch))
        def publish():
            result=[]
            for g in games:
                g.progression._cached_snapshot=None
                task_type=' '+OBJECTIVE_NAMES[objective] if objective else ''
                step=('第'+str(rings[g.character['id']])+'/'+str(quest_rings(kind,branch))+'场'
                      if kind=='sanjie' else '第'+str(rings[g.character['id']])+'环')
                # 三界令要带档位名，否则玩家只看到「已领取三界令 第1/5个目标」不知道接的是哪一档。
                title=(meta['name'] if kind!='sanjie'
                       else '【'+ACTIVITIES['sanjie']['tiers'][branch]['branch']+'】')
                replies=(*g.progression.task_packets(),*Quests(g).scene_packets(),notice('已领取'+title+step+task_type+'。'))
                if g is self.g:result.extend(replies)
                else:g.party_service.enqueue(g,*replies)
            return tuple(result)
        self.g.last_event=dict(action='npc_quest_accepted',task_id=qid,activity=kind,participants=list(rings))
        return self.g.defer_packets(publish)

    def relocate_auto_patrol(self, row, scene, giver):
        cells = school_patrol_cells(scene, giver)
        if row['scene'] == scene and (row['x'], row['y']) in cells:
            return row, ()
        x,y = Random(row['token']).choice(cells)
        with self.p.transaction() as db:
            current = next((task for task in active_records(db,self.p.cid) if task['id']==row['id']),None)
            if current is None or current['school_objective'] != 'patrol':
                raise ValueError('巡逻任务已完成、取消或超时。')
            db.execute('UPDATE native_npc_quests SET scene=?,x=?,y=? WHERE id=?', (scene,x,y,row['id']))
        self.p._cached_snapshot = None
        visible = getattr(self.g, '_quest_visible', set())
        removed = (numbers(1604,row['npc']),) if row['npc'] in visible else ()
        visible.discard(row['npc'])
        return dict(row, scene=scene, x=x, y=y), (*removed,*self.p.task_packets(),*self.scene_packets())

    def scene_packets(self,force=False):
        c=self.g.character;rows=[r for r in self.active() if r['dynamic'] and r['scene']==c['map_id'] and max(abs(r['x']-c['x']),abs(r['y']-c['y']))<=72]
        now={r['npc'] for r in rows};before=set() if force else getattr(self.g,'_quest_visible',set());result=[numbers(1604,nid) for nid in before-now]
        for row in rows:
            if row['npc'] not in before:result.append(packet(1589,['oci_npc'],[dict(id=row['npc'],name=row['name'],title='巡逻区域' if row['school_objective']=='patrol' else '任务目标',type=row['shape'],
                   class_type=1,x=row['x']*20,y=row['y']*20,dir=4,layer=1,member_click=1)]))
        self.g._quest_visible=now
        # 【真服三界令】静态目标头顶小光圈：准备阶段绿色，选中任务后红色。
        # 用同一 id 的 oci_npc 覆盖包刷新客户端已有 NPC，不能放进 _quest_visible，
        # 否则任务结束时会用 1604 把真服场景 NPC 一并删掉。
        # 【三界令】当前目标的场景包覆盖：只保证名字/造型与任务一致，
        # 不再下发 effect —— 客户端 effect 是服务端特效编号，填错会让 NPC 头顶出现怪光效。
        overrides=[]
        for row in self.active():
            if row['kind']!='sanjie' or row['scene']!=c['map_id']:continue
            if max(abs(row['x']-c['x']),abs(row['y']-c['y']))>72:continue
            npc=world().npc(row['scene'],row['npc']) or {}
            value=dict(id=row['npc'],name=row['name'] or npc.get('name',''),title=npc.get('title',''),
                       type=row['shape'] or npc.get('shape',0),class_type=1,x=row['x']*20,y=row['y']*20,
                       dir=npc.get('dir',4),layer=1,member_click=1)
            overrides.append(packet(1589,['oci_npc'],[value]))
        return tuple(result)+tuple(overrides)

    def look(self,nid):
        row=next((r for r in self.active() if r['school_objective'] not in ('supply','visit') and r['npc']==nid and r['scene']==self.g.character['map_id']),None)
        if row is None:return None
        self.target(row)
        if row['school_objective']=='patrol':
            return self._menu(nid,'在这一带走动即可巡逻。',[])
        # 【真服三界令·御前比武】对话窗口三行全部是可点选项（截图配色：任务项绿、其他事绿、离开灰）：
        # 第一行「任务：[档位]」就是任务条目本身，点它即接受挑战、直接进入战斗；
        # 第二行「<我找你有其他事>」只是窗口里的常规入口，不再触发战斗；
        # 第三行「离开」关闭窗口。正文必须留空，否则会多出一行点不动的重复文案。
        if row['kind']=='sanjie':
            tiers=ACTIVITIES['sanjie']['tiers']
            tier=tiers[row['branch']] if 0<=row['branch']<len(tiers) else {}
            name=tier.get('branch') or '御前比武'
            # 【流程表·道具门槛】长安驱邪(驱邪水)、破除邪阵(五行剑)：没有道具不给开打，
            # 第一行提示改成「使用X（任务：[档位]）」，与官服「使用道具后点击NPC触发」一致。
            item=sanjie_quest_item(row['branch'])
            if item:
                item_name=SANJIE_ITEMS[item]['name']
                with self.p.transaction(write=False) as db:
                    have=count_sanjie_item(db,self.p.cid,item)
                if not have:
                    return self._menu(nid,'缺少'+item_name+'。#r回长安找宋寒「补领任务道具」后再来。',
                                      [('回长安找宋寒补领'+item_name,dict(kind='npc_quest',op='close')),
                                       ('离开',dict(kind='npc_quest',op='close'))])
                return self._menu(nid,'',
                                  [('使用'+item_name+'（任务： ['+name+']）',
                                    dict(kind='npc_quest',op='sanjie_stage',task=row['id'])),
                                   ('<我找你有其他事>',dict(kind='npc_quest',op='sanjie_other',task=row['id'])),
                                   ('离开',dict(kind='npc_quest',op='close'))])
            return self._menu(nid,'',
                              [('任务： ['+name+']',dict(kind='npc_quest',op='sanjie_stage',task=row['id'])),
                               ('<我找你有其他事>',dict(kind='npc_quest',op='sanjie_other',task=row['id'])),
                               ('离开',dict(kind='npc_quest',op='close'))])
        # 【莲花洞差事】真服前四环是找人带话，点目标交谈即完成，不必战斗
        if row['kind']=='lotus':
            nodes=ACTIVITIES['lotus']['ring_targets'];ring=int(row['ring'])
            node=nodes[(ring-1)%len(nodes)]
            if node.get('mode')=='talk':
                ends=ACTIVITIES['lotus']['task_ends']
                return self._menu(nid,ends[(ring-1)%len(ends)],
                                  [('把话带到（完成本环）',dict(kind='npc_quest',op='lotus_talk',task=row['id']))])
        meta=ACTIVITIES.get(row['kind']) or dict(name='任务')
        return self._menu(nid,'这是'+meta['name']+'第'+str(row['ring'])+'环任务目标。',
                          [('挑战任务目标',dict(kind='npc_quest',op='fight',task=row['id']))])

    def visit_menu(self,nid):
        from native946_npc_services import NpcServices

        c=self.g.character
        key=(c['map_id'],nid)
        if key not in VISIT_TARGETS:return None
        row=self.active('school')
        if row is None or row['school_objective']!='visit' or (row['scene'],row['npc'])!=key:return None
        self.target(row)
        return NpcServices(self.g)._menu(nid,'我在等这封书信。',[
            ('送交师父的书信',dict(kind='npc_quest',op='visit',task=row['id'])),
            ('查看其他对话',dict(kind='npc_quest',op='visit_other',task=row['id'])),
        ],speaker=nid)

    def patrol_moved(self,scene,x,y):
        row=self.active('school')
        if row is None or row['school_objective']!='patrol' or row['scene']!=scene:return False
        if max(abs(x-row['x']),abs(y-row['y']))>PATROL_RADIUS:return False
        snapshot=self.p.snapshot()
        if not snapshot['hp'] or row['branch']!=base_school(snapshot['school']) or not self.g.party_service.participants(self.g):
            return False
        self.start(row)
        return True

    def start(self,row):
        if row['kind']=='treasure' and self.g.party_service.team(self.p.cid) is not None:
            raise ValueError('普通藏宝图任务请单人完成。')
        if row.get('supply_item'):raise ValueError('请向领取任务的师父交付寻物。')
        games=self.g.party_service.participants(self.g)
        games=[g for g in games if any(r['id']==row['id'] for r in Quests(g).active())]
        if not games:raise ValueError('当前没有可以参加此任务战斗的队员。')
        # 【流程表·道具门槛】长安驱邪要驱邪水、破除邪阵要五行剑：
        # 官服是「使用道具后点击NPC触发战斗」，所以没道具不许开打，开战即消耗一件。
        refresh=()
        if row['kind']=='sanjie':
            kind=sanjie_quest_item(row['branch'])
            if kind:
                name=SANJIE_ITEMS[kind]['name']
                with self.p.transaction() as db:
                    if any(count_sanjie_item(db,g.progression.cid,kind)<=0 for g in games):
                        raise ValueError('没有'+name+'了，请回长安找宋寒「补领任务道具」。')
                    for g in games:
                        consume_sanjie_item(db,g.progression.cid,kind,1)
                refresh=tuple(p for g in games for p in g.progression.item_packets())
        result=enter_quest_battle(self.g,games,lambda:QuestBattle(self.g,games,row))
        return (refresh,result) if refresh else result


def enter_quest_battle(game,games,build):
    if any(g.battle or g.progression.snapshot()['hp']<=0 for g in games):raise ValueError('请先恢复队员状态，或结束现有战斗。')
    return game.defer_packets(lambda: enter_shared_battle(games,build))


def advance_sanjie(game, task):
    """真服三界令：一环内打完一个目标，自动切到下一个目标，头顶恢复绿色准备态。"""
    if task['kind']!='sanjie':return ()
    cid=game.progression.cid;branch=task['branch']
    tiers=ACTIVITIES['sanjie']['tiers']
    if not 0<=branch<len(tiers):return ()
    nodes=sanjie_targets(tiers[branch])
    if not nodes:return ()
    # 一环最后一个目标打完就收尾：下一轮要回发布使重新领取，不能无限自动续目标
    if int(task.get('ring') or 0)>=quest_rings('sanjie',branch):return ()
    with game.progression.transaction() as db:
        row=db.execute('SELECT next_ring FROM native_sanjie_branch_progress '
                       'WHERE character_id=? AND branch=?',(cid,branch)).fetchone()
        if row is None:return ()
        ring=int(row['next_ring'])
        total=quest_rings('sanjie',branch)
        if not 1<=ring<=total:
            # 旧 10 环口径留下的越界序号，归一回到本环第 1 个目标，别把任务链卡死。
            ring=1
            db.execute('UPDATE native_sanjie_branch_progress SET next_ring=1 '
                       'WHERE character_id=? AND branch=?',(cid,branch))
        if db.execute("SELECT 1 FROM native_npc_quest_members WHERE task_id=? AND character_id=? "
                      "AND state='active'",(task['id'],cid)).fetchone():return ()
        node=nodes[(ring-1)%len(nodes)]
        npc=world().npc(node['scene_id'],node['npc_id'])
        if npc is None:return ()
        scene=node['scene_id'];x,y=load_map(scene).nearest_walkable(npc['x']//20,npc['y']//20)
        now=int(time());        qid=db.execute(
            'INSERT INTO native_npc_quests(token,kind,branch,leader_id,created,expires,scene,x,y,npc,name,shape,dynamic) '
            "VALUES(?,'sanjie',?,?,?,?,?,?,?,?,?,?,0)",
            (token_hex(24),branch,cid,now,now+TTL,scene,x,y,node['npc_id'],
             node.get('name') or npc['name'],node.get('shape') or npc['shape'])).lastrowid
        db.execute("INSERT INTO native_npc_quest_members VALUES(?,?,?,'active')",(qid,cid,ring))
    game.progression._cached_snapshot=None
    game.last_event=dict(action='sanjie_ring_advanced',task_id=qid,branch=branch,ring=ring)
    return (*game.progression.task_packets(),*Quests(game).scene_packets())


def reference_roster(task, party_size):
    encounter=ENCOUNTERS['encounters'].get(task['kind'])
    if not encounter:
        return []
    count=4 if party_size<=3 else 7 if party_size==4 else 8
    rng=Random(task['token'])
    roster=[]
    for index in range(count):
        row=encounter['roster'][index] if 'roster' in encounter else encounter['stats']
        stats={key:row[key] for key in ('hpmax','mpmax','attack','initiative','defense','mag',
                                       'reference_element_resist','reference_element_power') if key in row}
        for key in ('attack','initiative'):
            if isinstance(stats[key],list):
                stats[key]=rng.randint(*stats[key])
        if 'models' in encounter:
            name,shape=rng.choice(tuple(encounter['models'].items()))
            name+='恶鬼'
        else:
            name,shape=row['name'],row['type']
        has_spells=rng.randint(1,100)<(100 if task['kind']=='ghost' else 40)
        stats.update(skills=dict.fromkeys(ENCOUNTERS['skills'],1) if has_spells else {},
                     enemy_spell_percent=80, reference_monster=row.get('reference_id'))
        roster.append(dict(type=shape,name=name,guardian_type=0,combat_stats=stats))
    return roster


class QuestBattle(WildBattle):
    charge_guardian_participation_on_retreat = False

    def __init__(self,leader,games,task):
        self.task=dict(task)
        level=max(1,sum(g.progression.snapshot()['level'] for g in games)//len(games))
        roster=reference_roster(task,len(games))
        if roster:
            level=50 if task['kind']=='ghost' else 40
            if task['kind']=='sanjie':
                # 【三界令】阵容按真服截图配置（duel 数据的 party）：
                # 张涛 5 人、武大智 3 人、南宫不忧 2 人、李天佑 1 人、尉迟敬德单人。
                # 一律清掉 combat_stats.reference_monster，让客户端按 type 造型建模；
                # 怪物气血/攻击保持参考原值，不按角色属性缩放。
                base=dict(roster[0].get('combat_stats') or {})
                base.pop('reference_monster',None)
                party=duel_script(task['npc']).get('party') or [dict(name=task['name'],shape=task['shape'])]
                roster=[dict(roster[0],name=unit.get('name') or task['name'],
                             type=unit.get('shape') or task['shape'],combat_stats=dict(base))
                        for unit in party]
        buzhou_patrol = task.get('school_objective') == 'patrol' and task['scene'] == 2360
        if buzhou_patrol:
            # The captured Buzhou patrol has two distinct models. Keep the
            # saved patrol shape and use another model from the native pool.
            shapes = (task['shape'], 3150 if task['shape'] != 3150 else 3151)
            roster = [dict(type=shape, name='捣乱的宵小', guardian_type=0) for shape in shapes]
        zone=dict(scene_name=ACTIVITIES[task['kind']]['name'],levels=[level,level],
                  enemies=roster or [dict(type=task['shape'],name=task['name'],guardian_type=0)],
                  fixed_roster=bool(roster))
        if task.get('school_objective') == 'patrol':
            # 946 xyscene.load_war_map uses the current scene for a zero
            # resource ID. Patrol fights keep the terrain at the encounter.
            zone['battle_map'] = 0
        super().__init__(leader,games,zone)
        if task['kind']=='school':
            hero=self.state['fighters'][self.leader]
            enemies = self.enemies()
            if not buzhou_patrol:
                for enemy in enemies[1:]:
                    self.state['fighters'].pop(enemy['id'])
                enemies = enemies[:1]
            hp=max(15,hero['attack']*3)
            for enemy in enemies:
                enemy.update(hp=hp,hpmax=hp,attack=max(1,hero['hpmax']//14),initiative=1,defense=0)
            self.project()

    def _summon(self, runtime, summon):
        # 增援单位与 runtime 共用 fighters，必须走 prepare/fighter/bars，
        # 否则客户端不会建模、血条也不会出现。
        if not summon:return
        flags=self.state.setdefault('sanjie_reinforced',set())
        if 'summon' in flags or not self.enemies():return
        flags.add('summon')
        # 【真服】任务怪喊话要在战斗场景里显示（居中条），不是只进系统频道。
        # 系统频道(text_notice/98)战斗中不显示，战斗内提示统一走 screen_notice(100)。
        if summon.get('notice'):runtime.out.append(screen_notice(summon['notice']))
        ref=self.enemies()[0]
        hp=max(1,ref['hpmax']//3);attack=max(1,ref.get('attack',10)//2)
        level=int(ref.get('level') or 1);initiative=max(1,int(ref.get('initiative') or 100)//2)
        standing={f['slot'] for f in self.enemies()}
        preferred=[int(n) for n in (summon.get('slots') or ()) if int(n) not in standing]
        fid=max(f['id'] for f in self.state['fighters'].values() if f['camp']==3)
        game=self.games[self.leader]
        for unit in summon.get('units',()):
            for _ in range(int(unit.get('count',1))):
                slot=preferred.pop(0) if preferred else next((n for n in range(1,11) if n not in standing),None)
                if slot is None:break
                standing.add(slot);fid+=1
                enemy=dict(id=fid,name=unit['name'],type=unit['shape'],guardian_type=0,kind='enemy',camp=3,
                           slot=slot,hp=hp,hpmax=hp,mp=0,mpmax=0,level=level,attack=attack,
                           initiative=initiative,defense=0,captured=False,removed=False,exit_on_defeat=False)
                runtime.fighters[fid]=enemy
                runtime.prepare(enemy)
                runtime.out.append(game.fighter(fid,enemy['type'],enemy['name'],3,2,slot,level,mid=2128))
                runtime.bars(enemy,initialize=True)

    def _summon_script(self):
        if self.task['kind']!='sanjie':return {}, {}
        script=duel_script(self.task['npc'])
        return script, (script.get('summon') or {})

    def on_round_start(self, runtime):
        # 【真服三界令·李天佑】玩家与宠物指令一提交（回合刚开始、任何动作尚未结算）
        # 对面立刻召唤禁卫军；召唤动画先放，随后人物与召唤兽的法术再依次释放。
        script, summon = self._summon_script()
        if not summon or summon.get('trigger')!='party':return
        if int(runtime.round)!=int(summon.get('round',1)):return
        if 'summon' in self.state.get('sanjie_reinforced',()):return
        if script.get('buff_notice'):runtime.out.append(screen_notice(script['buff_notice']))
        self._summon(runtime, summon)

    def after_round(self, runtime):
        # 【真服三界令】南宫不忧：撑到第 2 回合（两人都还活着）才丢出小怪。
        script, summon = self._summon_script()
        if not summon or summon.get('trigger')=='party':return
        if int(runtime.round)!=int(summon.get('round',1)):return
        if 'summon' in self.state.get('sanjie_reinforced',()):return
        if script.get('buff_notice'):runtime.out.append(screen_notice(script['buff_notice']))
        self._summon(runtime, summon)

    def entry_notice(self):
        return '任务战斗已开始。'

    def settle(self,db,victory):
        if self.state['settled']:return
        from native946_double_time import TASKS, award_captain, experience_rates

        rare_available=True
        double_time = self.task['kind'] in TASKS
        now = int(time())
        for cid,g in self.games.items():
            existing=db.execute('SELECT * FROM native_npc_quest_rewards WHERE task_id=? AND character_id=?',(self.task['id'],cid)).fetchone()
            if existing:
                value=dict(experience=existing['experience'],gold=existing['gold'],guardian_experience=existing['pet_experience'],points=existing['points'],drops=json.loads(existing['drops']),victory=True)
            else:
                member=db.execute('SELECT ring,state FROM native_npc_quest_members WHERE task_id=? AND character_id=?',(self.task['id'],cid)).fetchone()
                valid=victory and member is not None and member['state']=='active' and self.task['expires']>time()
                if valid and self.task.get('school_objective')=='patrol':
                    stage = db.execute('SELECT first_battle FROM native_school_patrol_progress '
                                       'WHERE task_id=? AND character_id=?', (self.task['id'],cid)).fetchone()
                    if not stage or stage['first_battle']==self.id:
                        if not stage:
                            db.execute('INSERT INTO native_school_patrol_progress VALUES(?,?,?)',
                                       (self.task['id'],cid,self.id))
                        for pet in self.state['participants'][cid].values():
                            g.summons.settle(pet['id'],self.id,pet['hp'],pet['mp'],False,experience=0)
                        self.state.setdefault('rewards',{})[cid] = {'patrol_remaining': 1}
                        continue
                ring_no=int(member['ring']) if member is not None else 1
                if self.task['kind']=='sanjie':
                    # 旧库可能留着 10 环口径的越界序号，结算前先归一到本档目标数，
                    # 否则 reward() 会抛 ValueError，战斗线程静默断线。
                    ring_no=max(1,min(ring_no,quest_rings('sanjie',self.task['branch'])))
                value=reward(self.task['kind'],g.progression.snapshot()['level'],ring_no,Random(self.task['token']+':'+str(cid)),
                             self.task['branch'],rare_available=rare_available) if valid else dict(experience=0,gold=0,guardian_experience=0,points=0,drops={},victory=False)
                base_guardian = value['guardian_experience']
                neidan_rate = 1
                if valid:
                    if self.task['kind']=='sanjie':value['ring']=ring_no
                    if self.task['kind']=='school' and not self.state['participants'][cid]:
                        value['guardian_experience']=0
                    if double_time:
                        hero_rate, guardian_rate, neidan_rate = experience_rates(db, cid, now)
                        value['experience'] = value['experience'] * hero_rate // 100
                        value['guardian_experience'] *= guardian_rate
                    if value['rare']:rare_available=False
                    settle_reward(db,g,self.task,ring_no,self.id,value)
                    if double_time and cid == self.leader and len(self.games) == 5:
                        award_captain(db, cid, now)
                    for ref,amount in value['drops'].items():db.execute('INSERT INTO native_npc_pending_items(task_id,character_id,reference_type,amount) VALUES(?,?,?,?)',(self.task['id'],cid,ref,amount))
                    deliver(g.progression,db)
                for pet in self.state['participants'][cid].values():
                    g.summons.settle(pet['id'], self.id, pet['hp'], pet['mp'], valid,
                                     experience=value['guardian_experience'], neidan_experience=base_guardian * neidan_rate,
                                     stunt_experience=base_guardian)
            self.state.setdefault('rewards',{})[cid]=value
        self.state['settled']=True

    def finish(self,victory):
        if self.state['phase']=='finished':return
        self.close_battle(WILD_POLICY['encounter_cooldown_seconds'])
        for cid,g in self.games.items():
            value=self.state.get('rewards',{}).get(cid,{})
            if value.get('patrol_remaining'):
                auto = getattr(g, '_auto_school', None)
                if auto:
                    auto['next'] = monotonic() + 1.5
                self.service.refresh_battle_scene(g)
                self.service.enqueue(g, screen_notice('你已完成1场战斗，还差1场完成任务。'))
                g.last_event=dict(action='school_patrol_first_win',task_id=self.task['id'],remaining=1)
                continue
            text=(ACTIVITIES[self.task['kind']]['name']+'完成：经验'+str(value.get('experience',0))+'，现金'+str(value.get('gold',0))+'。') if value.get('victory') else '已离开任务战斗，本次未结算奖励。'
            if value.get('victory') and self.task['kind']=='treasure':
                text='击败强盗，获得普通藏宝图。背包满时可找陈小知领取暂存奖励。'
            dialogue=None
            if value.get('victory') and self.task['kind']=='sanjie':
                # 【真服三界令】战后弹目标台词窗口，再指出一环内的下一个目标（绿光圈）
                script=duel_script(self.task['npc']);reply=script.get('defeat')
                if not reply:
                    tiers=ACTIVITIES['sanjie']['tiers']
                    tier=tiers[self.task['branch']] if 0<=self.task['branch']<len(tiers) else {}
                    reply=tier.get('task_end_final') if value.get('ring')==quest_rings('sanjie',self.task['branch']) else tier.get('task_end')
                if reply:
                    dialogue=reply
            # 【莲花洞差事】战斗/交谈完成用真服 taskEnd 台词
            if value.get('victory') and self.task['kind'] in ('lotus','lotus_help'):
                meta=ACTIVITIES[self.task['kind']]
                ring=int(value.get('ring') or self.task.get('ring') or 1)
                if self.task['kind']=='lotus':
                    ends=meta['task_ends'];reply=ends[(ring-1)%len(ends)]
                else:reply=meta['task_end']
                if reply:text=reply+' 经验'+str(value.get('experience',0))+'，现金'+str(value.get('gold',0))+'。'
            if value.get('points'):text+='三界令+'+str(value['points'])+'枚。'
            self.service.refresh_battle_scene(g)
            if value.get('victory') and self.task['kind']=='sanjie':
                # 【真服】结算只弹一个对话框（目标台词），经验/现金/三界令是
                # 即时到账的屏幕飘字（#G 数字），不写进对话正文。
                replies=advance_sanjie(g,self.task)
                packets=[screen_notice(sanjie_reward_text(value))]
                if dialogue:
                    g.dialog_open=True;g.dialog_npc=self.task['npc']
                    g.dialog_actions=[dict(kind='npc_quest',op='close')]
                    packets.append(g.menu(dialogue,['离开'],npc_id=self.task['npc']))
                self.service.enqueue(g,*packets,*replies)
            elif value.get('victory') and self.task['kind']=='school':
                guardians = [pet['name'] for pet in self.state['participants'][cid].values()]
                self.service.enqueue(g,*reward_packets('巡逻',value,guardians),
                                     *completion_packets(value),*School(g).after_task(value))
            else:
                self.service.enqueue(g,screen_notice(text) if value.get('victory') else notice(text))
            g.last_event=dict(action='npc_quest_battle_finished',task_id=self.task['id'],victory=value.get('victory',False),reward=value)


def task_details(row):
    title=ACTIVITIES.get(row['kind'],{}).get('name','任务')+' 第'+str(row['ring'])+'环'
    # 【莲花洞差事】追踪面板用真服 taskText（含目标名），地点由 row 的 scene/x/y 下发
    if row['kind'] in ('lotus','lotus_help'):
        meta=ACTIVITIES[row['kind']];ring=int(row['ring'])
        scene_name=world().scene(row['scene'])['scene_name']
        if row['kind']=='lotus':
            nodes=meta['ring_targets'];texts=meta['task_texts']
            node=nodes[(ring-1)%len(nodes)]
            text=texts[(ring-1)%len(texts)].replace('{目标}',row['name'] or node['name'])
            total=quest_rings('lotus')
        else:
            text=meta['task_text'].replace('{目标}',row['name'])
            total=1
        return dict(title='【'+meta['name']+'】第'+str(ring)+'/'+str(total)+'环',
                    text=text+'（'+scene_name+' '+str(row['x'])+'，'+str(row['y'])+'）',
                    description='按任务提示找到'+row['name']+'，交谈或将其击败后回来领下一环。',
                    **{key:row[key] for key in ('scene','x','y','npc')})
    if row['kind']=='sanjie':
        tiers=ACTIVITIES['sanjie']['tiers']; branch=row.get('branch')
        if type(branch) is int and 0<=branch<len(tiers):
            tier=tiers[branch];accepted=int(row.get('branch_accepted') or 0)
            rings=quest_rings('sanjie',branch)
            nodes=sanjie_targets(tier)
            node=nodes[(int(row['ring'])-1)%len(nodes)] if nodes else {}
            label=node.get('label') or ''
            note=node.get('note') or ''
            drops='、'.join(tier.get('drops') or [])
            # 【流程表·道具门槛】本档要用的任务道具写进追踪，玩家知道该带什么去
            item=sanjie_quest_item(branch)
            item_line=('需带'+SANJIE_ITEMS[item]['name']+'，开战消耗1件；用完了回宋寒处补领。' if item else '')
            description=(((note+'。') if note else '')
                         +'本档共'+str(rings)+'场，按顺序清完才结算'+str(tier.get('token_points') or '')+'枚三界令'
                         +((('；可能掉落：'+drops) if drops else ''))
                         +'。'+(item_line+'#r' if item_line else '')
                         +'今日已领'+str(accepted)+'次。')
            return dict(title='【三界令】'+tier['branch'],
                        # 【真服截图】任务追踪里的目标 NPC 名字是红字（#R…#n）
                        # 【流程表】一轮为一环，环内按场次顺序逐个清掉目标
                        text='第'+str(row['ring'])+'/'+str(rings)+'场'
                             +(('·'+label) if label else '')+'：与#R'+row['name']+'#n对话。'
                             +(('（使用'+SANJIE_ITEMS[item]['name']+'）') if item else ''),
                        description=description,
                        **{key:row[key] for key in ('scene','x','y','npc')})
    if row.get('supply_item'):
        from native946_school import supply_text
        title+=' · 寻物'
        text,description=supply_text(row)
    elif row.get('school_objective')=='visit':
        title+=' · 找人'
        text='前往'+world().scene(row['scene'])['scene_name']+'，向'+row['name']+'送交书信。'
        description='找到联系人后选择送交师父的书信。'
    elif row.get('school_objective')=='patrol':
        title+=' · 巡逻'
        done = int(bool(row.get('patrol_first_battle')))
        text=f'在{world().scene(row["scene"])["scene_name"]}（{row["x"]}，{row["y"]}）附近巡逻（{done}/2场）。'
        description='在标记附近走动，完成两场巡逻战斗。'
    else:
        text='前往'+world().scene(row['scene'])['scene_name']+'挑战'+row['name']+'（'+str(row['x'])+'，'+str(row['y'])+'）。'
        description='30分钟内击败强盗，胜利后获得普通藏宝图（6020）。' if row['kind']=='treasure' else '20分钟内完成任务战斗。'
    return dict(title=title,text=text,description=description,
                **{key:row[key] for key in ('scene','x','y','npc')})


def append_task_records(snapshot,trace,listing):
    for row in snapshot.get('npc_quests',[]):
        if row['expires']<=time():continue
        qid=930000+row['id'];details=task_details(row)
        deadline=datetime.fromtimestamp(row['expires'],timezone(timedelta(hours=8))).strftime('%H:%M')
        text=details['text']+'截止时间 '+deadline+'。'
        trace_title, trace_text = details['title'], text
        objective = row.get('school_objective')
        if objective == 'visit':
            trace_title = task_trace_title('师门', '寻人')
            scene = world().scene(row['scene'])['scene_name']
            npc = world().npc(row['scene'], row['npc'])
            x, y = (npc['x'] // 20, npc['y'] // 20) if npc else (row['x'], row['y'])
            trace_text = f'去拜访#R{scene}（{x}，{y}）#n的#u#R{row["name"]}#n。'
        elif objective == 'patrol':
            trace_title = task_trace_title('师门', '巡逻')
            trace_text = '在这附近来回走动，可遇到前来偷窃的宵小之辈。'
        trace.append(dict(id=qid,title=trace_title,txt=trace_text,scene=row['scene'],x=row['x'],y=row['y'],tracetime=0))
        listing['其他'][qid]=dict(n=details['title'],t=text,d=details['description'],tr=1,scene_id=row['scene'],x=row['x'],y=row['y'],npc_id=row['npc'],auto_path=0)
