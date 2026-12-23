"""Playthroughs on installed 946 scenes with locally authored battles and rewards."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from secrets import randbelow, token_hex
from time import time

from native946_codec import packet, text_notice
from native946_dungeon_route_plan import ROUTES, castable
from native946_dungeons import ENTRANCES, RECORDS, _puzzle
from native946_map import load_map
from native946_wilderness import WildBattle
from native946_world import INSTANCE_SCENES as SCENES


GUIDE = {25: 980025, 26: 980026, 1: 980101, 2: 980102, 3: 980103, 4: 980104,
         5: 980105, 6: 980106, 7: 980107, 8: 980108, 9: 980109,
         10: 980110, 11: 980111, 12: 980112, 13: 980113, 14: 980114, 28: 980128,
         15: 980115, 16: 980116, 17: 980117, 18: 980118, 19: 980119,
         20: 980120, 21: 980121, 22: 980122, 23: 980123, 24: 980124, 27: 980127}
GUIDE_BY_NPC = {nid: key for key, nid in GUIDE.items()}

# 阵容定义在 native946_dungeon_route_plan（纯数据，工作台「任务管理」也读它），
# 工作台改完写 native946_dungeon_route_overrides.json，热更后这里拿到新值。
# 李启明同时是 1/6/8 三个秘境的入口，因此入口按 NPC 收集多个副本。
ENTRY_KEYS = {}
for _key in ROUTES:
    _entry = ENTRANCES[_key][0]
    ENTRY_KEYS.setdefault((_entry['scene'], _entry['npc']), []).append(_key)
SCENE_KEYS = {}
for _key, _route in ROUTES.items():
    for _wave in _route['waves']:
        SCENE_KEYS.setdefault(_wave[0], []).append(_key)
HK = timezone(timedelta(hours=8))
ABANDON_WAIT = 600


def route_waves(key, run):
    waves = ROUTES[key]['waves']
    # Before seven encounters, the server issued token_hex(16) instance IDs.
    # Keep the old three-win goal until daily expiry, including unclaimed wins.
    if key == 26 and run:
        instance = run['instance_id']
        if len(instance) == 32 and all(ch in '0123456789abcdef' for ch in instance):
            return waves[:3]
    return waves


def route_waves(key, run):
    waves = ROUTES[key]['waves']
    # Before seven encounters, the server issued token_hex(16) instance IDs.
    # Keep the old three-win goal until daily expiry, including unclaimed wins.
    if key == 26 and run:
        instance = run['instance_id']
        if len(instance) == 32 and all(ch in '0123456789abcdef' for ch in instance):
            return waves[:3]
    return waves


def read_run(db, cid, key):
    row = db.execute('''SELECT r.*,p.stage FROM native_dungeon_runs r
        JOIN native_dungeon_route_progress p USING(instance_id,character_id)
        WHERE r.character_id=? AND r.dungeon_id=? AND r.reset_at>? AND r.state<>'abandoned'
        ORDER BY r.reset_at DESC,r.instance_id LIMIT 1''', (cid,key,int(time()))).fetchone()
    return dict(row) if row else None


def stage_guide(game):
    scene = game.character['map_id']
    keys = SCENE_KEYS.get(scene)
    if not keys:
        return ()
    cid = game.progression.cid
    replies = []
    with game.progression.transaction(write=False) as db:
        for key in keys:
            run = read_run(db, cid, key)
            if not run or run['state'] != 'entered':
                continue
            waves = route_waves(key, run)
            if run['stage'] >= len(waves) or waves[run['stage']][0] != scene:
                continue
            x, y = SCENES[scene]['guide']
            replies.append(packet(1589, ['oci_npc'], [dict(
                id=GUIDE[key], name='副本执事', title='本机战斗流程', type=2052,
                class_type=1, x=x*20, y=y*20, dir=4, layer=1, member_click=1)]))
    return tuple(replies)


class DungeonRoute:
    def __init__(self, game):
        self.g = game
        self.p = game.progression

    def menu(self, nid, text, choices):
        self.g.dialog_actions = [dict(kind='dungeon_route', **action) for _,action in choices]
        return self.g.menu(text, [label for label,_ in choices], nid)

    def validate(self, key, nid):
        from native946_world import world

        current = self.g.character
        scene = current['map_id']
        if key in ENTRY_KEYS.get((scene,nid), ()):
            npc = world().npc(scene,nid)
            if npc is None:
                raise ValueError('副本入口暂时不可用。')
            x,y = npc['x']//20,npc['y']//20
            inside = False
        elif GUIDE.get(key) == nid and key in SCENE_KEYS.get(scene, ()):
            x,y = SCENES[scene]['guide']
            inside = True
        else:
            raise ValueError('请从本副本入口操作。')
        if max(abs(current['x']-x),abs(current['y']-y)) > 12:
            raise ValueError('请靠近副本联系人。')
        return inside

    def look(self, nid):
        key = GUIDE_BY_NPC.get(nid)
        if key is not None and key in SCENE_KEYS.get(self.g.character['map_id'], ()):
            return self.show(key,nid)

    def resume(self, nid):
        for key in ENTRY_KEYS.get((self.g.character['map_id'],nid), ()):
            with self.p.transaction(write=False) as db:
                run = read_run(db,self.p.cid,key)
            if run and run['state'] == 'entered':
                return self.show(key,nid)

    def attach_entry(self, nid, reply):
        keys = ENTRY_KEYS.get((self.g.character['map_id'], nid))
        if not keys:
            return reply
        for key in keys:
            reply = self.g.append_npc_menu_option(
                nid, reply, RECORDS[key]['Name']+'（本机战斗流程）',
                dict(kind='dungeon_route', op='show', key=key))
        return reply

    def puzzle(self, db, run):
        if run['dungeon_id']==26 and run['stage']==1:
            return db.execute('SELECT * FROM native_tianpeng_puzzles WHERE instance_id=? AND character_id=? AND solved=0',
                              (run['instance_id'], self.p.cid)).fetchone()
        return None

    def tianpeng_progress(self):
        with self.p.transaction(write=False) as db:
            run=read_run(db,self.p.cid,26)
            if not run:
                raise ValueError('请先在副本领取人处领取天蓬问情。')
            stage=run['stage']
            puzzle=self.puzzle(db,run)
        waves=route_waves(26,run)
        if stage < 0 or stage > len(waves):
            raise ValueError('副本进度异常，请重新查看。')
        # Keep the local puzzle after battle one. Follow 946 TaskConfig
        # milestones for the remaining encounters and the ending.
        steps=(1,16,60) if len(waves)==3 else (1,16,20,23,42,45,74)
        if stage==len(waves):
            step=77
            name='已领取奖励' if run['state']=='completed' else '通关待领奖'
        elif puzzle:
            step,name=13,'奇异点机关'
        else:
            step,name=steps[stage],waves[stage][1]
        return packet(4161,['number'],[step]),text_notice('天蓬问情本服进度：'+name+'。')

    def show(self, key, nid):
        inside = self.validate(key,nid)
        with self.p.transaction(write=False) as db:
            run = read_run(db,self.p.cid,key)
            puzzle = self.puzzle(db,run) if run else None
        design = ROUTES[key]
        title = RECORDS[key]['Name'] + '（本机战斗与奖励规则）'
        args = dict(key=key)
        if inside:
            choices = [('离开副本',dict(op='leave', **args)),
                       ('放弃副本任务（10分钟内不能再次领取）',dict(op='abandon', **args))]
        else:
            choices = []
        if not run:
            if not inside:
                choices.append(('领取副本任务',dict(op='accept', **args)))
                title += f"#r{design['grade']}可领取。当前支持单人流程，每天可领取一次通关奖励。"
            else:
                title += '#r当前没有有效进度，请返回领取人。'
        elif run['state']=='completed':
            title += f"#r今日已领取经验{design['experience']}、现金{design['gold']}。"
            if design.get('rewards'):
                title += '#r通关道具：' + '、'.join(
                    f'{kind}×{amount}' for kind, amount in design['rewards'].items())
            if key==26:
                title += '#r本服通关加奖每日一次。单人得1枚百年金丹，也可通关后在天宫猪八戒处组队，由队长发起，全队最高点得2枚、其余各得1枚。'
                choices.append(('天蓬问情通关掷点',dict(op='roll',**args)))
        else:
            stage = run['stage']
            waves = route_waves(key,run)
            args.update(instance=run['instance_id'],stage=stage)
            if stage == len(waves):
                title += '#r已通关，可领取奖励。'
                choices.insert(0,('领取通关奖励',dict(op='claim', **args)))
            elif puzzle and inside and self.g.character['map_id']==puzzle['scene_id']:
                hint = '、'.join(str(puzzle['answer_'+column]) for column in 'abc')
                title += f'#r从左至右的机关刻度为{hint}。开启机关后继续。'
                choices.insert(0,('查看机关',dict(op='puzzle', **args)))
            elif inside and self.g.character['map_id']==waves[stage][0]:
                title += f"#r第{stage+1}场：{waves[stage][1]}。"
                choices.insert(0,('开始本阶段战斗',dict(op='fight', **args)))
            else:
                choices.insert(0,('前往下一场' if inside else '进入副本',dict(op='travel', **args)))
        if key==26 and run:
            choices.append(('查看副本进度图',dict(op='progress',key=key)))
        choices.append(('关闭',dict(op='close',key=key)))
        return self.menu(nid,title,choices)

    def require_run(self, db, action):
        run = read_run(db,self.p.cid,action['key'])
        if not run or run['state']!='entered' or (run['instance_id'],run['stage']) != (
                action.get('instance'),action.get('stage')):
            raise ValueError('副本进度已经变化，请重新查看。')
        return run

    def execute(self, nid, action):
        key = action['key']
        op = action['op']
        if self.g.battle:
            raise ValueError('请先结束当前战斗。')
        inside = self.validate(key,nid)
        design = ROUTES[key]
        if key==26 and op=='roll':
            from native946_tianpeng_roll import open_room
            return open_room(self,nid,inside)
        if key==26 and op=='progress':
            return self.tianpeng_progress()
        if op=='show':
            return self.show(key,nid)
        if op=='close':
            return packet(1183,['string'],['dlg_npc_chat'])
        if op=='leave' and inside:
            entry = ENTRANCES[key][0]
            arrival = load_map(entry['scene']).nearest_walkable(entry['x'],entry['y'])
            return self.transfer(entry['scene'],arrival)
        if op=='fight':
            if not inside:
                raise ValueError('请先进入副本。')
            return self.g.defer_packets(lambda:self.start(nid,action))

        abandoned = False
        with self.p.transaction() as db:
            if op=='abandon' and inside:
                run = read_run(db,self.p.cid,key)
                if not run or run['state']!='entered':
                    raise ValueError('当前没有可放弃的副本进度。')
                db.execute("UPDATE native_dungeon_runs SET state='abandoned',reset_at=? "
                           "WHERE instance_id=? AND character_id=?",
                           (int(time())+ABANDON_WAIT,run['instance_id'],self.p.cid))
                abandoned = True
            elif op=='accept' and not inside:
                if read_run(db,self.p.cid,key):
                    raise ValueError('本副本已有可用进度或已结算。')
                wait = db.execute("SELECT MAX(reset_at) FROM native_dungeon_runs WHERE character_id=? "
                                  "AND dungeon_id=? AND state='abandoned'", (self.p.cid,key)).fetchone()
                if wait and wait[0] and wait[0] > time():
                    raise ValueError('放弃副本任务后需要等待10分钟才能再次领取。')
                hero = self.p._snapshot(db)
                if hero['level'] < design['level'] or (design.get('cultivation') and not hero[design['cultivation']]):
                    raise ValueError('领取需要达到'+design['grade']+'。')
                if self.g.party_service.team(self.p.cid,db) is not None:
                    raise ValueError('本机流程为单人副本，请先退出队伍。')
                now = datetime.now(HK)
                if design.get('weekend') and now.isoweekday() not in (6,7):
                    raise ValueError('生肖问剑只在每周六0:05至周日23:55开放。')
                if design.get('weekly'):
                    reset = (now+timedelta(days=7-now.weekday())).replace(
                        hour=0,minute=0,second=0,microsecond=0)
                else:
                    reset = (now+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
                instance = 'tp7-'+token_hex(14) if key==26 else token_hex(16)
                db.execute("INSERT INTO native_dungeon_runs VALUES(?,?,?,?,'entered',?)",
                           (instance,self.p.cid,key,now.date().isoformat(),int(reset.timestamp())))
                db.execute('INSERT INTO native_dungeon_route_progress VALUES(?,?,0)',(instance,self.p.cid))
            else:
                run = self.require_run(db,action)
                waves = route_waves(key,run)
                puzzle = self.puzzle(db,run)
                if op=='travel':
                    if self.g.party_service.team(self.p.cid,db) is not None:
                        raise ValueError('本机流程为单人副本，请先退出队伍。')
                    if run['stage']>=len(waves):
                        raise ValueError('请领取已完成的奖励。')
                    if puzzle and inside:
                        raise ValueError('请先解开机关。')
                    scene = puzzle['scene_id'] if puzzle else waves[run['stage']][0]
                    return self.transfer(scene,SCENES[scene]['arrival'])
                if op=='puzzle' and inside:
                    owned = _puzzle(self.g,db)
                    if not puzzle or not owned or owned['instance_id']!=run['instance_id']:
                        raise ValueError('当前机关不可用。')
                    return packet(4164,['string'],[puzzle['clue']]),packet(4163,[],[])
                if op!='claim' or run['stage']!=len(waves):
                    raise ValueError('当前阶段不能领取通关奖励。')
                self.g.characters.settle_battle(self.g.character['owner'],self.p.cid,'dungeon:'+run['instance_id'],
                    True,experience=design['experience'],gold=design['gold'],advance_quest=False)
                if design.get('rewards'):
                    from native946_temp_inventory import award
                    # 910xxx 是原版虚拟奖励（仙器/琼浆玉液等），没有固定道具编号，
                    # 本机先跳过；其余道具原版只给条目未给数量，按每件 1 个发放。
                    drops={int(kind):max(1,int(amount)) for kind,amount in design['rewards'].items()
                           if int(kind)<900000}
                    if drops:
                        award(db,self.p,'dungeon-items:'+run['instance_id'],drops)
                db.execute("UPDATE native_dungeon_runs SET state='completed' WHERE instance_id=? AND character_id=?",
                           (run['instance_id'], self.p.cid))
        self.p._cached_snapshot = None
        if abandoned:
            entry = ENTRANCES[key][0]
            arrival = load_map(entry['scene']).nearest_walkable(entry['x'],entry['y'])
            return self.transfer(entry['scene'],arrival)
        return self.g.defer_packets(lambda:(self.show(key,nid),*self.g.sync_progression()))

    def transfer(self, scene, arrival):
        return self.g.change_scene(dict(to=scene,arrival=arrival,id=-scene),('dungeon-instance',scene))

    def start(self, nid, action):
        game = self.g
        key = action['key']
        if not self.validate(key,nid) or game.battle or game.party_service.battles.get(self.p.cid):
            raise ValueError('当前不能开始一场新的副本战斗。')
        with self.p.transaction(write=False) as db:
            run = self.require_run(db,action)
            waves = route_waves(key,run)
            if (run['stage']>=len(waves) or waves[run['stage']][0]!=game.character['map_id']
                    or self.puzzle(db,run) or game.party_service.team(self.p.cid,db)):
                raise ValueError('请先进入当前关卡。')
            hero = self.p._snapshot(db)
        if hero['hp']<=0:
            raise ValueError('请返回恢复气血后再挑战。')
        saved = {name:deepcopy(getattr(game,name)) for name in ('battle','dialog_open','dialog_actions','dialog_npc')}
        try:
            battle = DungeonRouteBattle(game,run,hero)
            replies = battle.entry(game)
        except BaseException:
            game.party_service.battles.pop(self.p.cid,None)
            game._wild_battle = None
            for name,value in saved.items():
                setattr(game,name,value)
            raise
        game.party_service.enqueue(game,*replies)
        return ()


class DungeonRouteBattle(WildBattle):
    def __init__(self, game, run, hero):
        self.run = run
        key = run['dungeon_id']
        _,label,lineup,interval = ROUTES[key]['waves'][run['stage']]
        templates = []
        for index,unit in enumerate(lineup):
            name,shape,blows,credit = unit[:4]
            skills = unit[4] if len(unit)>4 else ()
            count = max(1,min(int(unit[5]),10)) if len(unit)>5 and unit[5] else 1
            attack = max(1,hero['hpmax']//(32 if index==0 else 48))
            stats = dict(hpmax=max(15,hero['attack']*blows),attack=attack,defense=0,mpmax=160,
                         initiative=max(1,hero['initiative']*2//3),bell_reward=credit)
            usable = castable(skills)
            if usable:
                # 工作台配了什么就放什么，但先过一遍 profiles 表：原版 4 位法术
                # （妖蛊缠身、为虎作伥、回春术…）本机没有控制/召唤/治疗链，
                # 放出来会卡回合，所以只留真能释放的编号。
                # 主怪 60% 概率、小怪 25%，都按场次的法术间隔走。
                # 小怪放得少、伤害也低：一队小怪每回合都放技能会把单刷的人打死
                stats.update(skills={sid:1 for sid in usable},
                             enemy_spell_percent=60 if index==0 else 15,
                             enemy_spell_interval=interval or 2,
                             local_spell_damage=attack)
            elif index==0 and interval:
                # 没配技能但这场设了法术间隔：主怪放五雷轰顶（53）
                stats.update(skills={53:1},enemy_spell_percent=100,
                             enemy_spell_interval=interval,local_spell_damage=attack*2)
            for _ in range(count):     # 工作台可以把同一条阵容填成多只
                templates.append(dict(type=shape,name=name,guardian_type=0,
                                      combat_stats=dict(stats)))
        zone = dict(scene_name=RECORDS[key]['Name'],levels=[hero['level']]*2,enemies=templates,
                    fixed_roster=True,entry_notice=f'第{run["stage"]+1}场：{label}（本机战斗规则）。')
        if key==25:
            from native946_zhuziguo_bell import MECHANISM
            zone['dungeon_mechanism'] = MECHANISM
        super().__init__(game,[game],zone)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        game = self.games[self.leader]
        cid = self.leader
        key = self.run['dungeon_id']
        if victory and read_run(db,cid,key)==self.run:
            db.execute('UPDATE native_dungeon_route_progress SET stage=stage+1 WHERE instance_id=? AND character_id=?',
                       (self.run['instance_id'],cid))
            if key==26 and self.run['stage']==0:
                digits = tuple(randbelow(9)+1 for _ in range(3))
                clue = '{'+','.join(map(str,digits))+'}'
                db.execute('INSERT INTO native_tianpeng_puzzles VALUES(?,?,?,?,?,?,?,0)',
                           (self.run['instance_id'],cid,game.character['map_id'],clue,*digits))
            self.state['route_advanced'] = True
        for pet in self.state['participants'][cid].values():
            game.summons.settle(pet['id'],self.id,pet['hp'],pet['mp'],victory,experience=0)
        self.state['settled'] = True

    def finish_messages(self, cid, victory):
        if not self.state.get('route_advanced'):
            return (text_notice('当前进度已保留，可恢复后重试。'),)
        if self.run['stage']+1==len(route_waves(self.run['dungeon_id'],self.run)):
            return (text_notice('已通关，请向副本执事领取奖励。'),)
        return (text_notice('本阶段已完成，请与副本执事交谈。'),)
