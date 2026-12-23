"""Native star realm, gold body, realm points and school talents."""
import json,random,re,secrets
from time import time
from native946_role_systems import DATA,RULES,state,save,wire,text,notice,require,number,character,grade,pay,take,count,counter

def gold(db,cid):return state(db,cid,'goldbody',dict(ranks=[0]*10,exp=0,forge={},eff_time=0,colors={}))
def color_packet(game,skill):
    with game.progression.transaction(write=False) as db:colors=gold(db,game.progression.cid)['colors']
    if str(skill) not in colors:return ()
    from native946_codec import packet
    # 3167 is queued as actor_skill_color inside the current native action.
    # The client forwards it to its own mulmagic renderer; no invented spell
    # IDs or replacement visual files are required.
    return (packet(3167,['number'],[colors[str(skill)]]),)
def jing(db,cid):return state(db,cid,'jing',dict(level=0,exp=0))
def jing_days(s):
    """化境已提升的天数（0-150）。老存档只记境数，按「N 境 = N×10 天」折算。"""
    total=int(RULES['jing_max_level'])*int(RULES.get('jing_days_per_level',10))
    if 'days' not in s:return min(int(s.get('level') or 0)*int(RULES.get('jing_days_per_level',10)),total)
    return min(max(0,int(s['days'])),total)
def jing_level_of(days):
    """天数折算境数：第 1-10 天是壹境，第 11 天进贰境。"""
    return 0 if days<=0 else (int(days)-1)//int(RULES.get('jing_days_per_level',10))+1
def talents(db,cid):return state(db,cid,'talent',dict(levels={},switches=0,zhenqi=0))
def school(db,cid):
    return int(state(db,cid,'school',{}).get('school',0))
def cfg():return DATA['school_talent_config']
def talent_levels(db,cid):
    sid=school(db,cid);rows=cfg()['SchoolTalentConfig'].get(str(sid),[]);s=talents(db,cid)
    return {m['SkillId']:s['levels'].get(str(m['TalentIndex']),0) for m in rows}


# Classic 3.0.904 publishes the level-10 bonuses by equipment attribute.
EQUIPMENT_TALENT_BONUSES = {
    7010: dict(cor=20, mag=20, hpmax=20, mpmax=20, strength=10, speed=10, attack=10, initiative=10),
    7013: dict(cor=10, mag=10, hpmax=10, mpmax=10, strength=20, speed=15, attack=20, initiative=15),
}


def boost_equipment(db,cid,core,direct,secondary):
    levels=talent_levels(db,cid);rate=max(levels.get(7010,0),levels.get(7013,0))*10
    full_ranks = [bonuses for skill, bonuses in EQUIPMENT_TALENT_BONUSES.items() if levels.get(skill,0)>=10]
    for mapping in (core,direct):
        for key,value in mapping.items():
            if mapping is core or key in ('hpmax','mpmax','attack','initiative'):
                per_mille=max((rate,*(bonuses.get(key,0)*10 for bonuses in full_ranks)))
                mapping[key]=value+value*per_mille//1000
    for skill,prefixes in ((7002,('AddSeal','AddDisorder','AddFaint','IgSeal','IgDisorder','IgFaint')),(7006,('AddFire','AddWater','AddWind','AddThunder','IgFire','IgWater','IgWind','IgThunder'))):
        rate=levels.get(skill,0)*10
        if rate:
            for key,value in secondary.items():
                if key.startswith(prefixes):secondary[key]=value+value*rate//1000
def school_choices(db,cid):
    c=character(db,cid)
    return {
        (1,1):[1,2,4], (1,2):[2,3,4],
        (2,1):[9,10,12], (2,2):[10,11,12],
        (3,1):[5,6,7], (3,2):[5,7,8],
        (7,1):[15,17,18], (7,2):[16,17,18],
    }.get((c['race'],c['sex']),[])

WEST_SECONDARY_SCHOOLS = {1:(4,2), 2:(10,12), 3:(7,5), 7:(17,18)}


def west_school(db,cid):
    from native946_training import state as training_state

    c=character(db,cid)
    stage=training_state(db,cid)
    if c['sex']!=1 or not (stage['ascension'] or stage['sanctification']):return 0
    school_id=c['race']*100+19
    return school_id if str(school_id) in cfg()['SchoolConfig'] else 0


def learning_schools(db,cid):
    sid=school(db,cid)
    if sid in (19,119,219,319,719):
        return (19,*WEST_SECONDARY_SCHOOLS[character(db,cid)['race']])
    return school_choices(db,cid)
def choose_school(game,index):
    require(game.battle is None,'请先结束战斗。');cid=game.progression.cid
    with game.progression.transaction() as db:
        require(index in school_choices(db,cid),'所选门派与当前种族不匹配。');require(school(db,cid)==0,'已经加入门派。');save(db,cid,'school',dict(school=index))
        out=talent_panel(db,cid,talents(db,cid))
    game.dialog_open=False
    return game.defer_packets(lambda:(out,*game.progression.sync()))
def unlocked(db,cid,index,s):
    m=cfg()['TalentConfig'][index-1]
    if grade(db,cid)<m['UnlockUserGrade']:return False
    previous={2:[1],3:[2],4:[2],5:[3,4],6:[5],7:[6],8:[6]}.get(index,[])
    return not previous or max(s['levels'].get(str(n),0) for n in previous)>=m.get('UnlockPreGrade',0)
def talent_desc(school_id,index,level):
    entry=cfg()['SchoolTalentConfig'][str(school_id)][index-1]
    desc=cfg()['SkillDescConfig'].get(str(entry['SkillId']),{}).get('Desc','')
    return entry['TalentName']+' '+str(level)+'级#r'+desc+'#r本机培养：属性按等级线性成长；效果以服务器结算为准。'
def talent_infos(db,cid,s,sid):
    result={}
    for i in range(1,9):
        lv=s['levels'].get(str(i),0);other={3:4,4:3,7:8,8:7}.get(i,0)
        status=4 if lv>=10 else 3 if lv else 2 if unlocked(db,cid,i,s) else 1
        if other and s['levels'].get(str(other),0):status=1
        result[i]=dict(Status=status,Grade=lv,Desc=talent_desc(sid,i,lv),UnlockMsg=cfg()['TalentConfig'][i-1].get('UnlockMsg',''),SwitchIndex=other if lv else 0)
    return result
def talent_panel(db,cid,s):
    sid=school(db,cid);require(str(sid) in cfg()['SchoolConfig'],'尚未加入门派，请先拜师后修习门派天赋。')
    return wire(5019,sid,text(talent_infos(db,cid,s,sid)),character(db,cid)['experience'],s['zhenqi'],1)
def talent_upgrade(db,cid,index,s):
    sid=school(db,cid);require(str(sid) in cfg()['SchoolConfig'],'请先加入门派。');number(index,1,8,'天赋序号')
    lv=s['levels'].get(str(index),0)
    from native946_training import state as training_state
    return wire(5021,sid,index,lv,character(db,cid)['experience'],s['zhenqi'],training_state(db,cid)['tongbao']+character(db,cid)['gold'],talent_desc(sid,index,lv),talent_desc(sid,index,min(10,lv+1)))

def conditions(db,cid,row):
    from native946_hero_extra_points import values
    c=character(db,cid);t=talents(db,cid);o=state(db,cid,'official',{});l=state(db,cid,'lingyou',dict(unlocked=[]))
    f=state(db,cid,'lineup',dict(levels={}));g=gold(db,cid);facts=state(db,cid,'milestones',{})
    extra=sum(values(db,cid).values())
    children=[json.loads(r[0]) for r in db.execute('SELECT value FROM native_babies WHERE character_id=?',(cid,))]
    def check(desc):
        n=re.search(r'\d+',desc);n=int(n[0]) if n else 0
        if desc.startswith('飞升'):return grade(db,cid)>=12000+n
        if desc.startswith('封圣'):return grade(db,cid)>=112000+n
        if desc.startswith('人物附加'):return extra>=n
        if desc.startswith('灵佑卡'):return len(l['unlocked'])>=n
        if desc.startswith('子女悟性'):return max([b.get('wuxing',0) for b in children]+[0])>=n
        if desc.startswith('官职系统'):
            title=desc.removeprefix('官职系统达到');names=['预备役','从九品','正九品','从八品','正八品','从七品','正七品','从六品','正六品','从五品','正五品','从四品','正四品','从三品','正三品','从二品','正二品','从一品','正一品']
            return title in names and o.get('level',0)>=names.index(title)+1
        if desc.startswith('1个进阶阵法'):return max([v for k,v in f['levels'].items() if int(k)>=9]+[0])>=int(re.search(r'(\d+)级',desc)[1])
        if desc.startswith('六脉修炼'):
            levels=[r[0] for r in db.execute('SELECT level FROM cultivated_skills WHERE character_id=?',(cid,))]
            return len(levels)>=6 and min(levels)>=n
        if desc.startswith('门派天赋'):
            layers={'二':2,'四':4,'六':6};limit=next((v for k,v in layers.items() if k in desc),0)
            return all(max([t['levels'].get(str(i),0) for i,m in enumerate(cfg()['TalentConfig'],1) if m['TalentLayer']==layer]+[0])>=10 for layer in range(1,limit+1))
        if desc.startswith('金身解锁'):
            nums={'一':1,'五':5,'十':10};rank=next((v for k,v in nums.items() if k+'境' in desc),10)
            return g['ranks'][rank-1]>=int(re.search(r'(\d+)层',desc)[1])
        if desc.startswith('华丽度达到') and n:
            from native946_fashion import score
            return score(db,cid)>=n
        # Other systems publish their actual earned milestones to this ledger.
        # An absent fact remains locked rather than silently bypassing a gate.
        if desc.startswith('达到') and '10天' in desc:
            realm={'一':1,'三':3,'五':5,'七':7,'九':9};r=next((v for k,v in realm.items() if k+'境' in desc),99)
            reached=state(db,cid,'star',dict(reached={}))['reached'].get(str(r))
            return bool(reached) and reached<=int(time())-864000
        return bool(facts.get(desc,False))
    return [int(check(row.get('CheckCondDesc'+str(i),''))) for i in range(1,5)]
def star_panel(db,cid,s):
    rows=DATA['xingqiongzhijing']['LevelConfig'];n=min(s['level'],len(rows)-1)
    today=s.get('study',0) if s.get('study_day')==__import__('native946_role_systems').day() else 0
    return wire(5110,s['level'],s['exp'],conditions(db,cid,rows[n]),today)
GOLDBODY_PRACTICE_GRADE = 2101  # Existing local practice requirement.
GOLDBODY_RANK_MAX = 10
GOLDBODY_UNTRAINED_DISPLAY = -1


def gold_panel(s, can_practice):
    ranks = s['ranks'].copy()
    if can_practice:
        for index, level in enumerate(ranks):
            if level < GOLDBODY_RANK_MAX:
                # The 946 panel disables zero entries. Send an enabled value
                # for the accessible, untrained realm and keep level zero in
                # the stored ranks and in the practice detail reply.
                if level == 0:
                    ranks[index] = GOLDBODY_UNTRAINED_DISPLAY
                break
    return wire(3177, ranks, max(0, s['eff_time']))


def gold_practice(db,cid,rank,s):
    number(rank,1,10,'金身境位');lv=s['ranks'][rank-1];race=str(character(db,cid)['race']);rows=DATA['god_body_buff_config']['info'].get(race,DATA['god_body_buff_config']['info']['1']);desc=rows[rank-1]['desc']
    cost=RULES['goldbody_practice_exp']*(lv+1)*rank
    return wire(3178,rank,lv,desc+'#r当前按满级效果的'+str(lv*10)+'%生效。',desc+'#r本机线性培养：下一级'+str(min(100,(lv+1)*10))+'%。',str(RULES['goldbody_practice_cash']*rank),str(RULES['goldbody_user_exp']*rank),'凝气经验 '+str(cost),s['exp'],cost)
JING_ATTR_KEYS = ('Cor', 'Mag', 'Str', 'Spe')
JING_ATTR_NAMES = {'Cor': '根骨', 'Mag': '灵性', 'Str': '力量', 'Spe': '敏捷'}
# 人物抗性点落位用的是 resistance_points 里原生认的九项（AbsorbPoint 只在守护那边有）。
JING_RESIST_KEYS = ('FirePoint', 'WaterPoint', 'WindPoint', 'ThunderPoint', 'FaintPoint',
                    'SealPoint', 'DisorderPoint', 'PoisonPoint', 'GushuPoint')
JING_RESIST_NAMES = {'FirePoint': '抗火', 'WaterPoint': '抗水', 'WindPoint': '抗风',
                     'ThunderPoint': '抗雷', 'FaintPoint': '抗震慑',
                     'SealPoint': '抗封', 'DisorderPoint': '抗混乱',
                     'PoisonPoint': '抗毒伤害', 'GushuPoint': '抗遗忘'}
# 面板十行：最后一行抗吸本地人物不加点，固定发 0。
JING_PANEL_RESIST_KEYS = JING_RESIST_KEYS + ('AbsorbPoint',)
# 化境面板底部提示（实机截图 2026-12-17）：每升一级（一天）可得 8~10 点人物属性、
# 1~3 点抗性，点数自动落到四项属性与十项抗性上，重悟只重排这些点。
JING_ATTR_PER_DAY = (8, 10)
JING_RESIST_PER_DAY = (1, 3)
JING_RESIST_CAP = 115


def credit_jing(db, cid, s):
    """按化境天数补发人物属性点与抗性点（幂等），并记下化境自己的分配。

    `jing` 里记 days（已提升天数）、awarded（已记账天数）、attrs（化境发到四项上的
    分配）、resists（化境发到十项抗性上的分配）。面板与重悟只看 attrs/resists，
    封圣 185 级之前升级加的属性点不会混进来。

    老存档没有 awarded：当年按 100 点/境直接放进待分配池，抗性按 30 点/境轮转落位。
    这里把池里属于化境的那部分收回来，按新口径 8~10 点/天落到四维；抗性沿用存档
    里已经落好的分配，不重复发放。
    """
    days = jing_days(s)
    s['days'] = days
    s['level'] = jing_level_of(days) or int(s.get('level') or 0)
    awarded = s.get('awarded')
    if awarded is None:
        s['attrs'] = {}
        s['resists'] = {}
        if days > 0:
            row = db.execute('SELECT points FROM progression WHERE character_id=?',
                             (cid,)).fetchone()
            pool = int(row[0]) if row else 0
            reclaim = min(pool, int(s.get('credited') or 0) * int(RULES['jing_point_per_level']))
            if reclaim:
                db.execute('UPDATE progression SET points=points-? WHERE character_id=?',
                           (reclaim, cid))
            totals = [0, 0, 0, 0]
            for _ in range(days):
                increments, _count = _roll_day()
                for index, value in enumerate(increments):
                    totals[index] += value
            _add_attrs(db, cid, totals)
            s['attrs'] = dict(zip(JING_ATTR_KEYS, totals))
            _adopt_resists(db, cid, s, days)
        s['awarded'] = days
        save(db, cid, 'jing', s)
        return s
    # 记账了却没有任何抗性分配（旧版重悟清空过、或迁移中途写入）：按已获得点数补一次。
    if days > 0 and not s.get('resists'):
        _adopt_resists(db, cid, s, days)
        save(db, cid, 'jing', s)
    if days <= int(awarded):
        return s
    attrs = {key: int((s.get('attrs') or {}).get(key, 0)) for key in JING_ATTR_KEYS}
    previous = {key: int(value) for key, value in (s.get('resists') or {}).items()
                if key in JING_RESIST_KEYS and int(value) > 0}
    resists = dict(previous)
    totals = [0, 0, 0, 0]
    gained = 0
    for _ in range(days - int(awarded)):
        increments, count = _roll_day()
        for index, value in enumerate(increments):
            totals[index] += value
        for _ in range(count):
            key = _pick_resist(resists)
            if not key:
                break
            resists[key] = resists.get(key, 0) + 1
            gained += 1
    _add_attrs(db, cid, totals)
    for index, key in enumerate(JING_ATTR_KEYS):
        attrs[key] += totals[index]
    if gained:
        db.execute('INSERT OR IGNORE INTO cultivation_state(character_id,earned_points) '
                   'VALUES(?,0)', (cid,))
        db.execute('UPDATE cultivation_state SET earned_points=earned_points+? '
                   'WHERE character_id=?', (gained, cid))
        _write_resist(db, cid, previous, resists)
    s['attrs'] = attrs
    s['resists'] = resists
    s['awarded'] = days
    save(db, cid, 'jing', s)
    return s


def _adopt_resists(db, cid, s, days):
    """老存档抗性落位：沿用十项里已有的分配，再把只记账没落位的部分补上。"""
    current = {r['attribute']: int(r['value']) for r in db.execute(
        'SELECT attribute,value FROM resistance_points WHERE character_id=?', (cid,))}
    adopted = {key: current[key] for key in JING_RESIST_KEYS if current.get(key)}
    row = db.execute('SELECT earned_points FROM cultivation_state WHERE character_id=?',
                     (cid,)).fetchone()
    have = int(row[0]) if row else 0
    resists = dict(adopted)
    cap = days * JING_RESIST_PER_DAY[1]
    pending = min(max(0, have - sum(adopted.values())), max(0, cap - sum(adopted.values())))
    for _ in range(pending):
        key = _pick_resist(resists)
        if not key:
            break
        resists[key] = resists.get(key, 0) + 1
    s['resists'] = resists
    if pending:
        _write_resist(db, cid, adopted, resists)
    filled = sum(resists.values())
    if have < filled:
        # 化境抗性点算已获得点数，修炼面板的「可分配抗性」才不会变成负数。
        db.execute('INSERT OR IGNORE INTO cultivation_state(character_id,earned_points) '
                   'VALUES(?,0)', (cid,))
        db.execute('UPDATE cultivation_state SET earned_points=? WHERE character_id=?',
                   (filled, cid))


def _roll_day():
    """一天的化境发点：8~10 点属性随机分到四项，1~3 点抗性（返回点数）。"""
    increments = [0, 0, 0, 0]
    for _ in range(random.randint(*JING_ATTR_PER_DAY)):
        increments[random.randrange(4)] += 1
    return increments, random.randint(*JING_RESIST_PER_DAY)


def _add_attrs(db, cid, increments):
    db.execute('UPDATE progression SET cor=cor+?,mag=mag+?,strength=strength+?,speed=speed+? '
               'WHERE character_id=?', (*increments, cid))


def _pick_resist(values):
    keys = [key for key in JING_RESIST_KEYS if values.get(key, 0) < JING_RESIST_CAP]
    return random.choice(keys) if keys else ''


def _write_resist(db, cid, previous, values):
    """把化境抗性的新分配写回十项，其他玩法落在同一项上的点原样保留。"""
    current = {r['attribute']: int(r['value']) for r in db.execute(
        'SELECT attribute,value FROM resistance_points WHERE character_id=?', (cid,))}
    for key in JING_RESIST_KEYS:
        value = current.get(key, 0) - int(previous.get(key, 0)) + int(values.get(key, 0))
        if value > 0:
            db.execute('INSERT INTO resistance_points VALUES(?,?,?) '
                       'ON CONFLICT(character_id,attribute) DO UPDATE SET value=excluded.value',
                       (cid, key, value))
        elif current.get(key):
            db.execute('DELETE FROM resistance_points WHERE character_id=? AND attribute=?',
                       (cid, key))


def reroll_jing_attrs(db, cid, s):
    """人物化境「属性重悟」：总数不变，把化境发到的点数重新随机分到四项。

    只动 attrs 记的化境点数；封圣 185 级之前升级/加点的属性原样保留。
    返回 (old, new, total) 三元组，old/new 都是 dict{key:value}，供上层拼 notice。
    """
    old = {key: int((s.get('attrs') or {}).get(key, 0)) for key in JING_ATTR_KEYS}
    total = sum(old.values())
    if total <= 0:
        return old, old, 0
    new = [0, 0, 0, 0]
    for _ in range(total):
        new[random.randrange(4)] += 1
    _add_attrs(db, cid, [new[index] - old[key] for index, key in enumerate(JING_ATTR_KEYS)])
    new_dict = dict(zip(JING_ATTR_KEYS, new))
    s['attrs'] = new_dict
    save(db, cid, 'jing', s)
    return old, new_dict, total


def reroll_jing_resists(db, cid, s):
    """人物化境「抗性重悟」：总数不变，把化境抗性点重新随机落到九项（人物不含抗吸）。

    返回 (old, new, total) 三元组，old/new 都是 dict{key:value}。
    """
    old = {key: int(value) for key, value in (s.get('resists') or {}).items()
           if key in JING_RESIST_KEYS and int(value) > 0}
    total = sum(old.values())
    if total <= 0:
        return old, old, 0
    new = {}
    for _ in range(total):
        key = _pick_resist(new)
        if not key:
            break
        new[key] = new.get(key, 0) + 1
    _write_resist(db, cid, old, new)
    s['resists'] = {key: value for key, value in new.items() if value}
    save(db, cid, 'jing', s)
    return old, new, sum(new.values())


# 化境面板（2548）当前境界/下一境界两行的绿字说明。
# 原版按境界里程碑递进：贰境「圣心秘法可研修至12级」、叁境「天机秘法可研修至220级」、
# 肆境「人物修炼开启化境（第四境）」（实机截图 2026-12-11）。与 skill6 的
# JING_FENG_STAGE=2、role_arts 的 JGS_JING_STAGE=3、hero_resistance 的第四境同口径，
# 这里只列截图确认过的三档，没确认的境界不造文案。
JING_UNLOCK_DESC = {
    2: '圣心秘法可研修至12级',
    3: '天机秘法可研修至220级',
    4: '人物修炼开启化境（第四境）',
}


def jing_unlock_desc(stage):
    """当前境界已达成的解锁说明；未到里程碑时留空，由调用方保留上限说明。"""
    return JING_UNLOCK_DESC.get(stage, '')


def jing_next_unlock_desc(stage):
    """下一境界将解锁的说明：取当前之后最近的一档里程碑。"""
    for candidate in sorted(JING_UNLOCK_DESC):
        if candidate > stage:
            return JING_UNLOCK_DESC[candidate]
    return ''


def jing_panel(db,cid,s):
    credit_jing(db,cid,s)
    # 面板只发化境自己发到的点数：封圣 185 级之前升级/加点得到的属性与别处来的
    # 抗性点都不算进来（实机面板里「总点数」就是化境这一段的分配）。
    attrs={key:int((s.get('attrs') or {}).get(key,0)) for key in JING_ATTR_KEYS}
    resists={key:int((s.get('resists') or {}).get(key,0)) for key in JING_RESIST_KEYS}
    # The original 946 panel (018d16f6/[0,0]) indexes these keys directly.
    attributes=[dict(key=key,value=attrs[key]) for key in JING_ATTR_KEYS]
    resist_rows=[dict(key=key,value=resists.get(key,0)) for key in JING_PANEL_RESIST_KEYS]
    level=s['level']
    days=jing_days(s)
    maximum=int(RULES['jing_max_level'])*int(RULES.get('jing_days_per_level',10))
    next_days=days+1 if days<maximum else 0
    # 客户端 2548 的 Jing/NextGrade 收的是「化境天数」（每境 10 天，0-150），
    # 由 GInfo 自己按 10 天折算成「X境Y天」。Exp/ExpNext 画成经验条两侧的数字：
    # 已提升天数与下一天，升级消耗同一条曲线：第 n 天 = 1亿 + 0.1亿×n。
    from native946_level_exp import jing_step_cost
    cost=jing_step_cost(days)
    # JingDesc 写当前境界已达成的解锁、NextGradeDesc 写下一境界将解锁的内容。
    # 无里程碑可显示时统一填「暂未开放」（化境后续境界/重悟本机未开放）。
    current=jing_unlock_desc(level) or '暂未开放'
    desc=jing_next_unlock_desc(level) or '暂未开放'
    attr_total=sum(attrs.values());resist_total=sum(resists.values())
    # 总点数按实机面板写成「已获得/上限」，上限=天数×每天最多发点数。
    attr_cap=max(days*JING_ATTR_PER_DAY[1],attr_total)
    resist_cap=max(days*JING_RESIST_PER_DAY[1],resist_total)
    return wire(2548,days,current,next_days,desc,character(db,cid)['experience'],cost,
                '%d/%d'%(attr_total,attr_cap),attributes,
                '%d/%d'%(resist_total,resist_cap),resist_rows)


JING_RESET_ITEM = 46222
JING_RESET_ITEM_NAME = '道境无边'

def receive(game,db,mid,a):
    cid=game.progression.cid
    if mid in (5111,5112):
        s=state(db,cid,'star',dict(level=0,exp=0));config=DATA['xingqiongzhijing'];rows=config['LevelConfig']
        if mid==5112:
            op=number(a[0],1,3,'星穹操作');require(s['level']<len(rows),'已达到最高星穹境界。');row=rows[s['level']]
            require(grade(db,cid)>=config['BaseConfig']['GradeLimit'],'星穹之境需达到飞升150级。')
            if op in (1,2):
                times=1 if op==1 else 10;require(s['exp']<row['NeedExp'],'研习已满，请提升境界。')
                times=min(times,(row['NeedExp']-s['exp']+config['BaseConfig']['AddExp']-1)//config['BaseConfig']['AddExp'])
                from native946_role_systems import day
                left=config['BaseConfig']['DailyAddExpLimit']-(s.get('study',0) if s.get('study_day')==day() else 0);times=min(times,left);require(times>0,'今日星穹研习次数已用完。')
                counter(s,'study',config['BaseConfig']['DailyAddExpLimit'],times)
                pay(db,cid,exp=config['BaseConfig']['NeedUserExp']*times,fund=config['BaseConfig']['NeedFund']*times);s['exp']=min(row['NeedExp'],s['exp']+times*config['BaseConfig']['AddExp'])
            else:
                require(s['exp']>=row['NeedExp'],'星穹研习经验不足。');require(all(conditions(db,cid,row)),'尚未满足面板列出的突破条件。')
                for kind,amount in row['NeedItemList']:take(db,cid,kind,amount)
                s['level']+=1;s['exp']=0;s.setdefault('reached',{})[str(s['level'])]=int(time())
            save(db,cid,'star',s)
        return [star_panel(db,cid,s)]
    if mid in (2549,2550,2551,2799):
        s=jing(db,cid)
        if mid==2550:
            kind=number(a[0],1,2,'重悟类型')
            require(jing_days(s)>0,'尚未开启化境，无法重悟。')
            # 重悟只重排化境页面里的属性点/抗性点，封圣 185 级之前加的点不动；
            # 每次消耗 1 个道境无边，没有道具时保持原样并报错。
            points=(sum((s.get('attrs') or {}).values()) if kind==1
                    else sum((s.get('resists') or {}).values()))
            require(points>0,'化境还没有可重悟的点数。')
            require(count(db,cid,JING_RESET_ITEM)>=1,
                    '需消耗1个'+JING_RESET_ITEM_NAME+'才能重悟人物'+('属性' if kind==1 else '抗性'))
            if kind==1:
                old,new,_=reroll_jing_attrs(db,cid,s)
                old_seg=' '.join('%s+%d'%(JING_ATTR_NAMES[k],old.get(k,0)) for k in JING_ATTR_KEYS)
                new_seg=' '.join('%s+%d'%(JING_ATTR_NAMES[k],new.get(k,0)) for k in JING_ATTR_KEYS)
                notice_text='重悟人物属性：%s → %s' % (old_seg,new_seg)
            else:
                old,new,_=reroll_jing_resists(db,cid,s)
                keys=JING_RESIST_KEYS
                old_seg=' '.join('%s+%d'%(JING_RESIST_NAMES[k],old.get(k,0)) for k in keys)
                new_seg=' '.join('%s+%d'%(JING_RESIST_NAMES[k],new.get(k,0)) for k in keys)
                notice_text='重悟抗性属性：%s → %s' % (old_seg,new_seg)
            take(db,cid,JING_RESET_ITEM)
            game.last_event=dict(action='role_jing_reset',kind=kind,old=old,new=new)
            return [jing_panel(db,cid,s), notice(notice_text)]
        if mid==2799:
            raise ValueError('道境无边兑换暂未开放，原版兑换条件及价格待核实。')
        if mid==2551:
            from native946_cultivation import SANCTIFICATION_LIMIT
            from native946_training import state as training_state
            from native946_level_exp import jing_step_cost

            require(training_state(db,cid)['sanctification'] and character(db,cid)['level']>=SANCTIFICATION_LIMIT,
                    '化境需封圣185级。')
            require(s['level'] > 0, '请先在幽冥地府找地藏王完成化境·五蕴。')
            maximum=int(RULES['jing_max_level'])*int(RULES.get('jing_days_per_level',10))
            days=jing_days(s)
            require(days<maximum,
                    '化境已达最高境（%d境%d天）。' % (RULES['jing_max_level'],RULES.get('jing_days_per_level',10)))
            from native946_role_systems import day as today, RULES as ROLE_RULES
            stamp=today(); daily=s.get('daily',0) if s.get('stamp')==stamp else 0
            limit=int(ROLE_RULES.get('jing_daily_days',30))
            require(daily+1<=limit,
                    '今日化境已提升%d天（每日上限%d天），明天再来。' % (daily,limit))
            # 按天推进：第 n 天消耗 1亿 + 0.1亿×n（1境1天 1.1亿，1境2天 1.2亿……）。
            cost=jing_step_cost(days);pay(db,cid,exp=cost)
            days+=1;s['days']=days;s['level']=jing_level_of(days)
            s['daily']=daily+1;s['stamp']=stamp
            credit_jing(db,cid,s);save(db,cid,'jing',s)
        return [jing_panel(db,cid,s)]
    if mid==5022:
        op,index=a;number(op,1,6,'天赋操作');s=talents(db,cid);sid=school(db,cid)
        if op==1 and sid==0:
            choices=school_choices(db,cid);require(choices,'当前种族没有门派天赋配置。')
            game.dialog_actions=[dict(kind='role_school',school=k) for k in choices]
            return [game.menu('请先拜师。选择一个门派可前往拜访师父。',[cfg()['SchoolConfig'][str(k)]['Name'] for k in choices],cid)]
        require(str(sid) in cfg()['SchoolConfig'],'尚未加入门派，请先拜师。')
        if op==2:return [talent_upgrade(db,cid,index,s)]
        if op==3:
            number(index,1,8,'天赋序号');other={3:4,4:3,7:8,8:7}.get(index);require(other is not None,'该天赋没有分支。')
            current=index if s['levels'].get(str(index),0) else other;target=other if current==index else index
            lv=s['levels'].get(str(current),0);require(lv>0,'请先激活该层天赋。')
            return [wire(5020,sid,text(dict(TalentIndex=current,Grade=lv,SkillDesc=talent_desc(sid,current,lv))),text(dict(TalentIndex=target,Grade=lv,SkillDesc=talent_desc(sid,target,lv))),min(5,s['switches']+1))]
        if op==4:
            number(index,1,8,'天赋序号');require(unlocked(db,cid,index,s),'尚未满足天赋等级或前置条件。');lv=s['levels'].get(str(index),0);require(lv<10,'天赋已满级。')
            other={3:4,4:3,7:8,8:7}.get(index);require(not other or not s['levels'].get(str(other),0),'该层已选择另一分支，请使用分支切换。')
            row=cfg()['UpgradeConfig'][cfg()['TalentConfig'][index-1]['UpgradeIndex']-1][lv]
            require(s['zhenqi']>=row['NeedZhenQi'],'真气不足，实际战斗结算可积累真气。');pay(db,cid,exp=row['NeedExp'],fund=row['NeedFund']);s['zhenqi']-=row['NeedZhenQi'];s['levels'][str(index)]=lv+1
        if op==5:
            number(index,1,8,'天赋序号');other={3:4,4:3,7:8,8:7}.get(index);require(other and s['levels'].get(str(other),0)>0 and not s['levels'].get(str(index),0),'天赋分支状态已变化。')
            pay(db,cid,fund=cfg()['SwitchConfig'][min(4,s['switches'])]['NeedFund']);s['switches']+=1;s['levels'][str(index)]=s['levels'].pop(str(other))
        if op==6:
            require(any(s['levels'].values()),'没有可重置的天赋。');pay(db,cid,fund=RULES['talent_reset_fund'])
            # Refund exactly the paid native resources; retain the reset fee.
            cash_exp=qi=fund=0
            for key,lv in s['levels'].items():
                for row in cfg()['UpgradeConfig'][cfg()['TalentConfig'][int(key)-1]['UpgradeIndex']-1][:lv]:cash_exp+=row['NeedExp'];qi+=row['NeedZhenQi'];fund+=row['NeedFund']
            db.execute('UPDATE characters SET experience=experience+? WHERE id=?',(cash_exp,cid));db.execute('UPDATE cultivation_state SET tongbao=tongbao+? WHERE character_id=?',(fund,cid));s['zhenqi']+=qi;s['levels']={}
        save(db,cid,'talent',s)
        return [talent_panel(db,cid,s),*([talent_upgrade(db,cid,index,s)] if op==4 else [])]
    s=gold(db,cid)
    if mid in (3180, 3181, 3182):
        can_practice = grade(db, cid) >= GOLDBODY_PRACTICE_GRADE
        if mid == 3180:
            panel = gold_panel(s, can_practice)
            return [panel] if can_practice else [panel, notice('本机重塑金身需达到二转101级才能修炼。')]
        rank = number(a[0], 1, len(s['ranks']), '金身境位')
        if mid == 3181:
            require(can_practice, '金身修炼需二转101级。')
            lv = s['ranks'][rank-1]
            require(lv < GOLDBODY_RANK_MAX, '该境已满级。')
            require(rank == 1 or s['ranks'][rank-2] == GOLDBODY_RANK_MAX, '请先修满上一境。')
            cost = RULES['goldbody_practice_exp'] * (lv + 1) * rank
            require(s['exp'] >= cost, '凝气经验不足，可使用凝气天书或参与实际战斗积累。')
            pay(db, cid, RULES['goldbody_practice_cash'] * rank, RULES['goldbody_user_exp'] * rank)
            s['exp'] -= cost
            s['ranks'][rank-1] += 1
            save(db, cid, 'goldbody', s)
        return [gold_panel(s, can_practice), gold_practice(db, cid, rank, s)]
    if mid in (3183,3184):
        learned=[r[0] for r in db.execute('SELECT skill_id FROM learned_skills WHERE character_id=? ORDER BY skill_id',(cid,))][:4]
        if mid==3183:
            from native946_lua_values import table
            data=table(a[0]);require(isinstance(data,(dict,list)),'技能颜色请求无效。');rows=list(data.values()) if isinstance(data,dict) else data
            require(len(rows)<=4,'技能颜色数量无效。')
            for row in rows:
                require(isinstance(row,dict) and row.get('SkillId') in learned,'技能不属于当前角色。');selection=number(row.get('Select'),0,min(3,sum(s['ranks'])//20),'技能颜色');s['colors'][str(row['SkillId'])]=selection
            save(db,cid,'goldbody',s)
        return [wire(3179,text([dict(SkillId=k,IndexList=list(range(min(3,sum(s['ranks'])//20)+1)),MenuList=['原色','金色','蓝色','紫色'][:min(3,sum(s['ranks'])//20)+1],NowIndex=s['colors'].get(str(k),0)) for k in learned]))]
    if mid in (4290,4291,4292,4293):
        config=DATA['goldbody_forge']['BaseConfig'];pending=s.get('pending')
        if mid==4290:
            lock=number(a[0],0,10,'锁定金身');require(min(s['ranks'])==10,'金身全部满级后才可洗髓。');require(not lock or str(lock) in s['forge'],'锁定词条已不存在。')
            take(db,cid,46988,config['LockForgeCostItem'] if lock else config['ForgeCostItem']);cost=config['LockForgeCostExp'] if lock else config['ForgeCostExp'];require(s['exp']>=cost,'凝气经验不足。');s['exp']-=cost
            rolled={str(lock):s['forge'][str(lock)]} if lock else {};amount=(2 if secrets.randbelow(1000)>=config['ForgeThreeOdds'] else 3)
            choices=[i for i in range(1,11) if i!=lock]
            for _ in range(amount-len(rolled)):
                i=choices.pop(secrets.randbelow(len(choices)));rolled[str(i)]=secrets.randbelow(4)+1
            s['pending']=dict(value=rolled,expires=int(time())+120,lock=lock);save(db,cid,'goldbody',s)
            return [wire(4288,text({int(k):v for k,v in s['forge'].items()}),text({int(k):v for k,v in rolled.items()}),lock)]
        if mid==4291:
            number(a[0],1,2,'洗髓选择');require(pending and pending['expires']>=time(),'洗髓结果已失效。')
            if a[0]==1:s['forge']=pending['value']
            s.pop('pending',None)
        if mid==4293:
            number(a[0],1,2,'充能方式');require(bool(s['forge']),'请先洗髓。');now=int(time());require(max(now,s['eff_time'])+7*86400<=now+config['EffDayMax']*86400,'充能将超过60天上限。')
            if a[0]==1:take(db,cid,46988,config['EffCostItemNums'])
            else:require(s['exp']>=config['EffCostExpNums'],'凝气经验不足。');s['exp']-=config['EffCostExpNums']
            s['eff_time']=max(now,s['eff_time'])+config['EffOnceTime']*86400
        if mid!=4292:save(db,cid,'goldbody',s)
        return [wire(4289,count(db,cid,46988),s['exp'],s['eff_time'],text({int(k):v for k,v in s['forge'].items()}))]
    raise ValueError('金身请求无效。')

def effects(db,cid):
    result={};s=gold(db,cid);race=str(character(db,cid)['race']);rows=DATA['goldbody_endpoints'].get(race,DATA['goldbody_endpoints']['1'])
    for i,lv in enumerate(s['ranks']):
        boost=DATA['goldbody_forge']['ForgeConfig'][s['forge'][str(i+1)]-1]['AttDegree'] if s['eff_time']>time() and str(i+1) in s['forge'] else 0
        for key,value in rows[i].items():result[key]=result.get(key,0)+value*lv*(1000+boost)//10000
    star=state(db,cid,'star',dict(level=0,exp=0))
    if star['level']:
        for k,v in DATA['xingqiongzhijing']['LevelConfig'][star['level']-1]['AttrList'].items():result[k]=result.get(k,0)+v
    t=talents(db,cid);sid=school(db,cid)
    if str(sid) in cfg()['SchoolTalentConfig']:
        for index,lv in t['levels'].items():
            skill=cfg()['SchoolTalentConfig'][str(sid)][int(index)-1]['SkillId']
            # Numeric fallback is local: defensive talents gain 1% per grade.
            if skill in (7004,7008,7011,7016):
                for key in ('ReWind','ReThunder','ReWater','ReDisorder','ReSeal','ReFaint'):result[key]=result.get(key,0)+10*lv
            elif skill==7003:
                strength=db.execute('SELECT strength FROM progression WHERE character_id=?',(cid,)).fetchone()[0]
                result['hpmax']=result.get('hpmax',0)+strength*lv;result['attack']=result.get('attack',0)+strength*lv//10
            elif skill==7043:result['RoleIgnoreDefense']=lv*10
            elif skill==7015:result['RoleElementReduction']=lv*10
            elif skill==7012:
                speed=db.execute('SELECT speed FROM progression WHERE character_id=?',(cid,)).fetchone()[0]
                result['ReGushu']=result.get('ReGushu',0)+speed*lv//10
            elif skill==7132:result['initiative']=result.get('initiative',0)+lv*5
            elif skill==7401:
                cor=db.execute('SELECT cor FROM progression WHERE character_id=?',(cid,)).fetchone()[0]
                for key in ('ReDisorder','ReSeal','ReFaint'):result[key]=result.get(key,0)+cor*lv//100
            elif skill==7441:result['RoleAttackBuffScale']=lv*10
    return result
