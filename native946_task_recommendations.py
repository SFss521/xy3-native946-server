"""The four 946 Today's Recommendations lists and daily liveness rewards."""
from datetime import datetime, timedelta
from secrets import randbelow
from time import monotonic

from native946_codec import packet, screen_notice, text_notice
from native946_liveness import ACTIVITY_POINTS, TIERS, award, balances, daily_claims, day_start, score, total

WIRE_VERSION = 6
REQUESTS={1450,1400,1983,1984,4310}
LATEST_ACTIVITIES = ('school', 'treasure', 'ghost', 'king', 'lotus', 'heaven', 'sanjie')
CLAIM_REWARD = 1400


def activity_row(name, kind, time, desc, done='—', active='—'):
    return dict(name=name, type=kind, time=time, desc=desc, done=done,
                active=active, status=1, icon_list='{}')


def encounter_completions(db, cid, day):
    """Count only settled victories owned by this character on this HK day."""
    start, end = int(day.timestamp()), int((day + timedelta(days=1)).timestamp())
    stars = 0
    events = {}
    for (key,) in db.execute(
        "SELECT battle_id FROM battle_results WHERE character_id=? AND settled_at>=? AND settled_at<? "
        "AND victory=1 AND (battle_id LIKE 'star:%' OR battle_id LIKE 'afei-event:%')",
        (cid, start, end),
    ):
        if key.startswith('star:'):
            stars += 1
        else:
            event = int(key.split(':', 2)[1])
            events[event] = events.get(event, 0) + 1
    return stars, events


def challenge_rows(db, cid, day, level):
    from native946_activities import RECORDS
    from native946_afei_expansion import STAR_EVENTS
    from native946_star_challenge import RULE

    stars, wins = encounter_completions(db, cid, day)
    stars += sum(wins.get(event, 0) for event in STAR_EVENTS)
    return [
        activity_row('星宿挑战', '本机挑战' if level >= RULE['level'] else '条件不足', '每小时整点',
                     f"{RULE['level']}级可单人或组队挑战。每整点刷新，保留{RULE['window_minutes']}分钟。#r"
                     '从活动与任务总目录的「星宿挑战」可定位目标。编队参考阿飞，属性与奖池采用现有本机规则。',
                     str(stars), '0'),
        activity_row('比武大会', '待接通', '周一/周四',
                     f"946 任务提示：周一{RECORDS[19]['period']}，周四{RECORDS[24]['period']}。#r"
                     + RECORDS[19]['tips'] + '#r本机尚未开放比武和结算。'),
        activity_row('宗师阁', '待接通', '见活动界面', RECORDS[75]['tips'] + '#r本机尚未开放匹配和结算。'),
    ]


def timed_rows(db, cid, day, now):
    from native946_activities import calendar_records
    from native946_afei_expansion import CALENDAR_EVENTS, EVENTS, window
    from native946_world import world

    _, wins = encounter_completions(db, cid, day)
    rows = []
    for index in CALENDAR_EVENTS:
        event = EVENTS[index]
        today = [rule for rule in event['timing'] if day.weekday() in rule['days']]
        started = window(event, int(now.timestamp()))
        if not today and started is None and index not in wins:
            continue
        times = []
        for rule in today:
            hours = rule['hours']
            time = f'{hours[0]:02d}时' if len(hours) == 1 else f'{hours[0]:02d}–{hours[-1]:02d}时'
            minutes = '、'.join(f'{minute:02d}' for minute in rule['minutes'])
            times.append((time, f'{time}的{minutes}分'))
        label = times[0][0] if times else '见说明'
        if len(today) == 1 and len(today[0]['hours']) == len(today[0]['minutes']) == 1:
            label = f"{today[0]['hours'][0]:02d}:{today[0]['minutes'][0]:02d}"
        places = '、'.join(world().scene(scene)['scene_name'] for scene in event['scenes'])
        starts = '；'.join(detail for _, detail in times)
        timing = f'今天在{starts}刷新。' if starts else '今天无新场次。'
        desc = (f"阿飞参考活动。{timing}每次刷新保留{event['seconds'] // 60}分钟。#r"
                f"地点：{places}。单人{event['level']}级，组队至少{event['team_min']}人且每人{event['team_level']}级。#r"
                '从活动与任务总目录的「阿飞参考活动」查看当前目标。')
        rows.append(activity_row(event['name'], '刷新时段' if started is not None else '未刷新',
                                 label, desc, str(wins.get(index, 0)), '0'))

    for source, record in calendar_records(day.date()):
        name = source['name'].strip()
        if name == '比武大会':
            continue
        kind = '仅入口' if name in ('九重幻境', '云阶秘藏') else '待接通'
        desc = (record['tips'] if record else '') + '#r本机尚未开放活动战斗和结算。'
        if kind == '仅入口':
            desc += '#r入口 NPC 按本机活动时段出现。'
        rows.append(activity_row(name, kind, source['tips'], desc))
    return rows


def dungeon_rows(db, cid, hero, grouped):
    from native946_activities import RECORDS as ACTIVITIES
    from native946_dungeon_routes import ROUTES, read_run, route_waves
    from native946_dungeons import ENTRANCES, RECORDS, description
    from native946_world import world

    periods = {row['name']: row['period'] for row in ACTIVITIES.values()}
    rows = []
    for key, record in RECORDS.items():
        if record.get('IsHide'):
            continue
        name = record['Name']
        if key not in ROUTES:
            kind = '仅入口' if name == '逆转时轮' else '待接通'
            rows.append(activity_row(name, kind, periods.get(name, '见说明'),
                                     description(name) + '#r本机尚未开放副本挑战和结算。'))
            continue

        route = ROUTES[key]
        run = read_run(db, cid, key)
        completed = run is not None and run['state'] == 'completed'
        if completed:
            kind = '已结算'
        elif run:
            kind = '进行中'
        elif grouped or hero['level'] < route['level'] or not hero[route['cultivation']]:
            kind = '条件不足'
        else:
            kind = '本机副本'
        entrance = ENTRANCES[key][0]
        scene = world().scene(entrance['scene'])['scene_name']
        desc = (f"入口：{scene}（{entrance['x']},{entrance['y']}）{entrance['name']}。#r"
                f"{route['grade']}可单人参加，每天可结算1次。"
                f"共{len(route_waves(key,run))}场本机战斗，通关奖励为经验{route['experience']}、现金{route['gold']}。#r"
                '前往原入口 NPC，选择「本机战斗流程」。')
        if run and not completed:
            desc += f"#r本次已通过{run['stage']}/{len(route_waves(key,run))}场战斗。"
        rows.append(activity_row(name, kind, '每日', desc, '1/1' if completed else '0/1', '0'))
    return rows


class TaskRecommendations:
    def __init__(self,game):
        self.g=game
        self.p=game.progression

    def rows(self, by_activity=None):
        from native946_daily_content import exchange_balance
        from native946_npc_quests import ACTIVITIES,day_key
        from native946_training import grade_number
        from native946_daily_quiz import LIMIT as QUIZ_LIMIT, progress as quiz_progress
        from native946_palace_errand import progress as palace_progress
        from native946_trade_run import REQUIRED_GRADE as TRADE_GRADE, REQUIRED_LIVENESS as TRADE_LIVENESS

        from native946_daily_contracts import money_choice
        from native946_escort_daily import LIMIT as ESCORT_LIMIT
        from native946_liveness import balances
        from native946_xiliang_bounty import daily_limit as bounty_limit, progress as bounty_progress

        s=self.p.snapshot()
        with self.p.transaction(write=False) as db:
            team=self.g.party_service.team(self.p.cid,db)
            grouped=team is not None
            choice=money_choice(db,self.p.cid)
            max_escorts=ESCORT_LIMIT+balances(db,self.p.cid)['escort']
            bounty=bounty_progress(db,self.p.cid)
            max_bounties=bounty_limit(db,self.p.cid)
            if by_activity is None:
                by_activity = score(db, self.p.cid, day_start())
            sanjie_balance=exchange_balance(db,self.p.cid)
            progress={r['kind']:dict(r) for r in db.execute(
                'SELECT kind,accepted,completed FROM native_npc_activity_progress WHERE character_id=? AND day=?',
                (self.p.cid,day_key()))}
            quiz = quiz_progress(db,self.p.cid)
            palace = palace_progress(db,self.p.cid)
        result=[]
        for kind,meta in ACTIVITIES.items():
            if kind=='lotus_help':continue
            row=progress.get(kind,{})
            accepted,completed=row.get('accepted',0),row.get('completed',0)
            available=s['level']>=meta['level'] and s['ascension']>=meta['ascension']
            if kind=='school' and not s['school']:available=False
            if meta['team'] and not grouped:available=False
            if meta['limit'] and accepted>=meta['limit']:available=False
            requirements='最低等级'+str(meta['level'])+'级'+(
                '，需要飞升' if meta['ascension'] else '')+(
                '，需要先建立队伍' if meta['team'] else '')+(
                '，需要拜师并在本门派师父处单人领取' if kind=='school' else '')
            if kind=='lotus':
                cost=meta['cost_sanjie']
                available=(available and not grouped and sanjie_balance>=cost and
                           grade_number(s,s['cultivation_state'])>=meta['min_grade'])
                requirements=f'二转{meta["level"]}级起，单人找莲花洞精细鬼领取，每环需{cost}枚三界令'
            rule = ACTIVITY_POINTS.get(kind)
            # The native status controls sorting/color, not authorization.
            # Expose unmet conditions as text rather than guessing an enum.
            result.append(dict(name=meta['name'],type='日常任务' if available else '条件不足',time='每日',
                done=str(completed)+'/'+(str(meta['limit']) if meta['limit'] else '不限'),
                active=f'{by_activity.get(kind, 0)}/{rule[1]}' if rule else '0',status=1,icon_list='{}',
                desc=requirements+
                     '。今日已领取'+str(accepted)+'次，完成'+str(completed)+'次；每次任务限时20分钟。'+
                     ('当前条件不足。' if not available else '')+
                     (f'本机每次完成增加{rule[0]}点活跃度，本项每日上限{rule[1]}点。' if rule else '')))
        from native946_task_chain import RULE,week_key
        with self.p.transaction(write=False) as db:
            accepted=db.execute('SELECT count(*) FROM native_chain_runs WHERE character_id=? AND week=?',(self.p.cid,week_key())).fetchone()[0]
        chain=s.get('task_chain');available=s['level']>=RULE['min_level'] and s['ascension']>=RULE['min_ascension']
        result.append(dict(name='任务链',type='日常任务' if available else '条件不足',time='每周',
            done=str(accepted)+'/'+str(RULE['weekly_chains']),active='0',status=1,icon_list='{}',
            desc='飞升160级后在长安白居士处单人领取。每环经验与通宝，完成300环获得额外现金与道具。'+
                 ('当前第'+str(chain['ring'])+'环。' if chain else '')))
        result.extend((
            activity_row('宫廷任务','条件不足' if grouped else '日常任务','每日',
                         '宫城易公公领取单人差事，办妥后回宫交差。',f'{palace["completed"]}次','0'),
            activity_row('大理寺每日答题','已完成' if quiz['answered'] >= QUIZ_LIMIT else '日常任务','每日',
                         '长安李洛封或登录领奖界面的每日答题。',f'{quiz["answered"]}/{QUIZ_LIMIT}','0'),
        ))
        trade = s['trade_run']
        trade_status = '条件不足'
        if trade['status'] == 'completed':
            trade_status = '已完成'
        elif trade['status'] == 'active':
            trade_status = '进行中'
        elif choice!='escort' and not grouped and grade_number(s,s['cultivation_state']) >= TRADE_GRADE and total(by_activity) >= TRADE_LIVENESS:
            trade_status = '日常任务'
        result.append(activity_row('跑商任务',trade_status,'每日','长安钱多多。飞升140级，单人，今日240活跃度。'
                                   '在七城交易，达到银票目标后回钱多多处交差。',
                                   '1/1' if trade['status']=='completed' else '0/1','0'))
        escort=s['escort_daily']
        can_escort=(choice!='trade' and s['level']>=40 and (not grouped or team['leader_id']==self.p.cid)
                    and escort['taken']<max_escorts)
        route_status='进行中' if escort.get('task') else ('日常任务' if can_escort else '条件不足')
        result.append(activity_row('保镖',route_status,'每日',
            '长安赛天威。40、80、120级路线，领取即与跑商每日二选一。',f'{escort["finished"]}/{max_escorts}','0'))
        can_bounty=(grouped and len(team['members'])>=3 and grade_number(s,s['cultivation_state'])>=10140
                    and bounty['completed']<max_bounties)
        bounty_status='进行中' if s['xiliang_bounty'] else ('日常任务' if can_bounty else '条件不足')
        result.append(activity_row('西梁赏金',bounty_status,'每日',
            '至少三名飞升140级角色组队，队长向西梁物资官领取。',f'{bounty["completed"]}/{max_bounties}','0'))
        return result

    def latest_activities(self):
        from native946_daily_content import exchange_balance
        from native946_npc_quests import ACTIVITIES, day_key
        from native946_school import PRIMARY_MASTERS, base_school
        from native946_training import grade_number
        from native946_world import world
        from native946_daily_quiz import NPC as QUIZ_NPC, LIMIT as QUIZ_LIMIT, progress as quiz_progress
        from native946_palace_errand import GIVER as PALACE_GIVER
        from native946_trade_run import GIVER as TRADE_GIVER, REQUIRED_GRADE, REQUIRED_LIVENESS, progress as trade_progress
        from native946_daily_contracts import money_choice
        from native946_escort_daily import GIVER as ESCORT_GIVER, LIMIT as ESCORT_LIMIT
        from native946_liveness import balances
        from native946_xiliang_bounty import GIVER as BOUNTY_GIVER, daily_limit as bounty_limit, progress as bounty_progress

        with self.p.transaction(write=False) as db:
            s = self.p._snapshot(db)
            day = day_key()
            accepted = {r['kind']: r['accepted'] for r in db.execute(
                'SELECT kind,accepted FROM native_npc_activity_progress WHERE character_id=? AND day=?',
                (self.p.cid, day))}
            team = self.g.party_service.team(self.p.cid, db)
            grouped = team is not None
            choice = money_choice(db,self.p.cid)
            can_escort = (choice!='trade' and s['level']>=40 and (not grouped or team['leader_id']==self.p.cid)
                          and (s['escort_daily'].get('task') or
                               s['escort_daily']['taken']<ESCORT_LIMIT+balances(db,self.p.cid)['escort']))
            can_bounty = s['xiliang_bounty'] or (grouped and len(team['members'])>=3 and
                          grade_number(s,s['cultivation_state'])>=10140 and
                          bounty_progress(db,self.p.cid)['completed']<bounty_limit(db,self.p.cid))
            tokens = exchange_balance(db, self.p.cid)
            quiz = quiz_progress(db,self.p.cid)
            can_trade = (
                choice!='escort' and not grouped and grade_number(s,s['cultivation_state']) >= REQUIRED_GRADE
                and trade_progress(db,self.p.cid)['status'] != 'completed'
                and total(score(db,self.p.cid,day_start())) >= REQUIRED_LIVENESS
            )
        out = {}
        active = {row['kind'] for row in s.get('npc_quests',())}
        for index, kind in enumerate(LATEST_ACTIVITIES, 1):
            rule = ACTIVITIES[kind]
            if (s['level'] < rule['level'] or s['ascension'] < rule['ascension']
                    or rule['limit'] and accepted.get(kind,0) >= rule['limit'] and kind not in active):
                continue
            if kind == 'lotus' and (grouped or tokens < rule['cost_sanjie']
                                    or grade_number(s,s['cultivation_state']) < rule['min_grade']):
                continue
            if kind == 'treasure' and grouped:
                continue
            if kind == 'school':
                if grouped:
                    continue
                where = PRIMARY_MASTERS.get(base_school(s['school']))
            else:
                where = rule['giver']
            if not where:
                continue
            site, nid = where
            npc = world().npc(site,nid)
            if npc:
                out[index] = (rule['name'], site, nid, npc)
        shortcuts = (
            (8,'宫廷任务',PALACE_GIVER,not grouped),
            (9,'大理寺每日答题',QUIZ_NPC,quiz['answered'] < QUIZ_LIMIT),
            (10,'两仪幻境',(2001,6711),s['level'] >= 80 and not grouped),
            (11,'探秘水帘洞',(2011,5718),True),
            (12,'藏宝图兑换',(2001,1154),True),
            (13,'星宿称谓与星符',(2001,4285),s['level'] >= 50),
            (14,'跑商任务',TRADE_GIVER,can_trade),
            (15,'保镖',ESCORT_GIVER,can_escort),
            (16,'西梁赏金',BOUNTY_GIVER,can_bounty),
        )
        for index,name,(scene,nid),available in shortcuts:
            if available and (npc := world().npc(scene,nid)):
                out[index] = (name,scene,nid,npc)
        return out

    def latest(self):
        activities = self.latest_activities()
        self.g.latest_recommendation_offer = (monotonic()+600, frozenset(activities))
        # The 946 Lua receiver for 1972 returns before it uses any rows.
        choices = [(f'{name}（{npc["name"]}）', dict(kind='latest_tasks', index=index))
                   for index, (name, _, _, npc) in activities.items()]
        choices.append(('连续登录领奖', dict(kind='latest_tasks', index=0)))
        self.g.dialog_actions = [action for _, action in choices]
        prompt = ('选择任务后可自动寻路。接引人会说明领取条件。' if activities
                  else '当前没有符合条件的任务推荐。')
        return self.g.menu(prompt, [label for label, _ in choices], 0x61000000 + randbelow(0x1000000))

    def choose_latest(self, index):
        if index == 0:
            from native946_daily_login_rewards import open_panel
            return open_panel(self.g)
        reply = self.visit_latest(index)
        return self.g.close_npc_dialogue(), reply

    def visit_latest(self,index):
        from native946_map import load_map
        from native946_navigation import npc_auto_trace

        offer = getattr(self.g,'latest_recommendation_offer',None)
        if not offer or monotonic() >= offer[0] or index not in offer[1]:
            raise ValueError('请先打开最新推荐并选择列表中的任务。')
        if self.g.battle is not None:
            raise ValueError('请先结束战斗再前往任务接引人。')
        activity = self.latest_activities().get(index)
        if not activity:
            raise ValueError('任务条件已变化，请重新打开最新推荐。')
        _, scene, nid, npc = activity
        x, y = load_map(scene).nearest_walkable(npc['x']//20, npc['y']//20)
        return npc_auto_trace(scene,x,y,nid,npc['name'])

    def panel(self, tab, day):
        with self.p.transaction(write=False) as db:
            by_activity = score(db, self.p.cid, day)
            points = total(by_activity)
            balance = balances(db, self.p.cid, day)
            claimed = daily_claims(balance, day)
            if tab == 2:
                rows = challenge_rows(db, self.p.cid, day, self.g.character['level'])
            elif tab == 3:
                rows = timed_rows(db, self.p.cid, day, datetime.now(day.tzinfo))
            elif tab == 4:
                hero = self.p._snapshot(db)
                grouped = self.g.party_service.team(self.p.cid, db) is not None
                rows = dungeon_rows(db, self.p.cid, hero, grouped)
        if tab == 1:
            rows = self.rows(by_activity)
        rewards = [dict(need_liveness=threshold, has_get_reward=int(threshold in claimed),
                        can_get_reward=int(points >= threshold and threshold not in claimed),
                        reward_str=f'本机发放：活力×{rule["energy"]}，家园休息×{rule["rest"]}。')
                   for threshold, rule in TIERS.items()]
        return packet(1233, ['number', 'number', ('array', 'liveness_reward'), ('array', 'activity_list'), 'string', 'string'],
                      [points, 0, rewards, rows, '{}', '{}'])

    def claim(self, index, action, tab):
        if not 1 <= index <= len(TIERS) or action != 1 or not 1 <= tab <= 4:
            raise ValueError('活跃度领奖请求无效。')
        if self.g.battle is not None:
            raise ValueError('请在战斗结束后领取活跃度奖励。')
        threshold = tuple(TIERS)[index - 1]
        day = day_start()
        with self.p.transaction() as db:
            reward, balance = award(db, self.p.cid, day, threshold)
        if reward is None:
            message = text_notice('今天已经领取过这档活跃度奖励。')
            return self.g.defer_packets(lambda: (self.panel(tab, day_start()), message), fallback=message)

        from native946_progression import DATA

        message = screen_notice(f'已领取{threshold}点活跃度奖励。活跃积分+{reward["points"]}，活力+{reward["energy"]}，'
                                f'家园休息+{reward["rest"]}次，今日跑镖+{reward["escort"]}次，今日赏金+{reward["bounty"]}次。'
                                f'#r当前活跃积分：{balance["points"]}。')
        attributes = (packet(695, ['number', 'number'], [int(DATA['attributes']['Energy']), balance['energy']]),
                      packet(694, [], []))
        return self.g.defer_packets(lambda: (*attributes, *self.p.task_packets(), self.panel(tab, day_start()), message),
                                    fallback=(*attributes, message))

    def receive(self,mid,reader):
        if mid not in REQUESTS:return False,None
        if mid==1984:
            reader.finish()
            return True,self.latest()
        if mid==1983:
            index=reader.integer();reader.finish()
            return True,self.visit_latest(index)
        if mid==4310:
            reader.finish()
            from native946_activity_entrances import activity_query_rows
            return True,packet(4309,[('array','pair_string')],[activity_query_rows()])
        if mid==CLAIM_REWARD:
            index=reader.integer();action,tab=reader.take(2);reader.finish()
            return True,self.claim(index,action,tab)
        tab=reader.take(1)[0];reader.finish()
        if not 1<=tab<=4:raise ValueError('今日推荐分类不存在。')
        return True,self.panel(tab, day_start())
