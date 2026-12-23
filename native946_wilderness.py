"""Native species/zones with an explicit local encounter and reward policy."""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from hashlib import sha256
from math import ceil
from pathlib import Path
from random import Random
from secrets import token_hex
from time import monotonic, time
import json

from native946_codec import experience_notice_lines, packet, screen_notice, text_notice
from native946_battle_actions import HERO_ORDER_REQUESTS, round_start_packets
from native946_storage import transaction

DATA=json.loads(Path(__file__).with_name('native946_wilderness_data.json').read_text('utf8'))
POLICY=DATA['policy'];ENEMY_BASE=901000;ENEMY_SLOTS=10
FORMATION_WIRE_VERSION=7
ARENA_PRACTICE_NPC = (2001, 7631)

# Server-side fallback for the 946 client's set_hero_cmd/set_summon_cmd Lua
# crash: after a hero/pet spell is submitted the client can fail to advance
# its own command panel, so replay the "input complete" feedback shortly after.
# Kept in a data file so it can be turned off without touching code.
def _load_spell_feedback_config():
    try:
        cfg=json.loads(Path(__file__).with_name('native946_spell_feedback.json').read_text('utf8'))
    except Exception:
        cfg={}
    return dict(enabled=bool(cfg.get('enabled',False)),
                delays=tuple(float(x) for x in cfg.get('delays',(0.5,1.5,3.0))),
                max_sent=int(cfg.get('max_sent',3)))
SPELL_FEEDBACK=_load_spell_feedback_config()
# 2185 (hero s_use) / 2183 (pet s_use) with operation 9 (spell) are the paths
# whose target-click callback crashes in the native client.
SPELL_ORDER_IDS=(2185,2183)

def numbers(mid,*values):return packet(mid,['number']*len(values),values)
def notice(text):return text_notice(text)
def carry_rank(hero):return hero.get('rebirth',0)*1000+hero['level']

def shared_input_wakeup():
    from native946_battle_actions import SHARED_INPUT_WAKEUP
    return SHARED_INPUT_WAKEUP

def encounter_zones(data):
    yield from data['zones']
    for local in data.get('local_zones', ()):
        zone = dict(local)
        floors = zone.pop('floor_variants', ())
        yield zone
        for floor in floors:
            yield dict(zone, scene=floor['scene'], scene_name=floor['scene_name'], bounds=floor['bounds'],
                       level_rewards=dict(zone['level_rewards'], school_practice=floor['school_practice']))


ZONES = tuple(encounter_zones(DATA))


def zone_at(scene,x,y):
    return next((z for z in ZONES if z['scene']==scene and z['bounds'][0]<=x*20<=z['bounds'][2] and z['bounds'][1]<=y*20<=z['bounds'][3]),None)

def level_experience(level, sample, team_bonus):
    base = level * sample['experience'] // sample['level']
    return base * (100 + team_bonus) // 100

def enter_shared_battle(games, build, *, prepare=nullcontext):
    """Prepare every peer's entry before publishing any battle packets."""
    missing = object()
    fields = ('battle', '_wild_battle', 'dialog_open', 'dialog_actions', 'dialog_npc')
    saved = [(g, g.party_service.battles.get(g.character['id']),
              {name: getattr(g, name, missing) for name in fields},
              g.character.get('appearance', missing)) for g in games]
    try:
        with prepare():
            battle = build()
            replies = [(g, tuple(battle.entry(g))) for g in games]
    except BaseException:
        for g, previous, attributes, appearance in saved:
            cid = g.character['id']
            if previous is None:g.party_service.battles.pop(cid, None)
            else:g.party_service.battles[cid] = previous
            for name, value in attributes.items():
                if value is not missing:setattr(g, name, value)
                elif hasattr(g, name):delattr(g, name)
            if appearance is missing:g.character.pop('appearance', None)
            else:g.character['appearance'] = appearance
        raise
    for g, messages in replies:g.party_service.enqueue(g, *messages)
    return ()

def moved(game,before,after):
    if game.battle or before[0]!=after[0]:return ()
    from native946_escort_daily import moved as escort_moved
    from native946_xiliang_bounty import moved as bounty_moved
    for step in (escort_moved,bounty_moved):
        response=step(game,before,after)
        if response is not None:
            return response
    from native946_npc_quests import Quests
    from native946_school import PATROL_SCENES
    if after[0] in PATROL_SCENES and before[1:]!=after[1:] and Quests(game).patrol_moved(*after):
        return ()
    from native946_canjun import FLOOR_NUMBER
    if after[0] in FLOOR_NUMBER:
        from native946_canjun_tower import CanjunBattle, zone as tower_zone
        battle_type, zone = CanjunBattle, tower_zone(after[0])
    else:
        battle_type, zone = WildBattle, zone_at(*after)
    if zone is None:game._encounter_steps=0;return ()
    from native946_mall_mounts import repel_active
    if repel_active(game):
        game._encounter_steps=0
        return ()
    eligible=game.party_service.participants(game)
    if not eligible:return ()
    if not game.progression.snapshot()['hp']:return ()
    steps=max(abs(after[1]-before[1]),abs(after[2]-before[2]))
    if not steps:return ()
    game._encounter_steps=getattr(game,'_encounter_steps',0)+steps
    if game._encounter_steps<POLICY['encounter_steps'] or monotonic()<getattr(game,'_encounter_ready_at',0):return ()
    enter_shared_battle(eligible, lambda: battle_type(game,eligible,zone))
    game._encounter_steps=0
    return ()

class WildBattle:
    charge_guardian_participation_on_retreat = True

    def __init__(self,leader,games,zone,*,sparring=False):
        from native946_role_battle import INPUT_SECONDS
        from native946_world import world
        self.service=leader.party_service;self.database=leader.characters.database
        # cid -> {'actor': fighter_id, 'at': monotonic deadline} for delayed
        # input-complete feedback after a spell order (client Lua crash fallback).
        self._spell_feedback={}
        self.id=token_hex(16);self.rng=Random(self.id);self.zone=deepcopy(zone)
        if 'battle_map' not in self.zone:
            self.zone['battle_map'] = world().battle_map(leader.character['map_id'])
        self.games={g.character['id']:g for g in games};self.leader=leader.character['id']
        # extra_orders 存同一单位本回合的第二条及以后指令（客户端改选法术/换目标
        # 会连发多条）。以前只有竹枝果钟路径才建这个键，普通战斗第二次指令就
        # 直接 KeyError 把连接打断（客户端弹“网络繁忙”）。
        self.state=dict(phase='input',round=1,orders={},extra_orders={},input_ended={cid:set() for cid in self.games},acks=set(),fighters={},participants={},used={},deadline=monotonic()+INPUT_SECONDS,victory=False,settled=False)
        self.sparring = sparring
        for position,g in enumerate(games,1):
            cid=g.character['id'];s=g.progression.snapshot()
            camp = 4
            if sparring:
                camp = 4 if cid == self.leader else 3
                position = 1
                s.update(hp=s['hpmax'], mp=s['mpmax'])
            elif s['hp']<=0:
                raise ValueError('队伍中有角色气血不足，无法进入野外战斗。')
            hero=dict(s,id=cid,name=g.character['name'],type=g.character['role_id'],owner=cid,kind='hero',camp=camp,slot=position)
            self.state['fighters'][cid]=hero;self.state['participants'][cid]={};self.state['used'][cid]=set()
            pet=g.summons.active()
            if pet and pet['hp']>0 and pet['honesty']>=50:self.add_pet(g,pet,position+5)
        if formations := zone.get('formations'):
            roster = self.rng.choice(formations)
            if len(games) == POLICY['max_team_size']:
                roster = (*roster, *zone.get('full_team_extra_enemies', ()))
            templates = ((zone['enemies'][index], self.rng.randint(*zone['levels'])) for index in roster)
        elif zone.get('fixed_roster'):
            templates = ((enemy, self.rng.randint(*zone['levels'])) for enemy in zone['enemies'])
        else:
            count=min(ENEMY_SLOTS,max(1,len(games)+self.rng.randrange(2)))
            templates = ((self.rng.choice(zone['enemies']), self.rng.randint(*zone['levels'])) for _ in range(count))
        for i, (template, level) in enumerate(templates):
            pet_type=template['guardian_type']
            # Server NPC combat coefficients are not in the client tables.
            # Use the published local policy; captured guardians independently
            # retain their real native species/growth calculations.
            scale=POLICY['npc_stats']
            stats=dict(hpmax=scale['hp_base']+level*scale['hp_per_level'],
                       mpmax=scale['mp_base']+level*scale['mp_per_level'],
                       attack=scale['attack_base']+level*scale['attack_per_level'],
                       initiative=scale['speed_base']+level*scale['speed_per_level'],defense=level//5)
            stats.update(template.get('combat_stats',{}))
            fid=ENEMY_BASE+i
            self.state['fighters'][fid]=dict(stats,id=fid,type=template['type'],name=template['name'],guardian_type=pet_type,
                                             name_color=template.get('name_color',0),
                                             hp=stats['hpmax'],mp=stats['mpmax'],level=level,
                                             kind='enemy',camp=3,slot=i+1,removed=False,captured=False,
                                             exit_on_defeat=type(self) is WildBattle or zone.get('immediate_defeat',False))
        # No actor is published until the full roster has been validated.
        from native946_lineups import configure as configure_lineup
        if not sparring:configure_lineup(self)
        from native946_zhuziguo_bell import configure
        configure(self)
        from native946_race_fabao_battle import initialize
        if not sparring:initialize(self.state,self.state['fighters'],self.games)
        if not sparring:
            # 助战守护：面板里派遣好的守护随主人一起上场，作为 AI 指挥的己方单位。
            from native946_summon_help import battle_attach
            battle_attach(self)
        for cid,g in self.games.items():
            self.service.battles[cid]=self;g._wild_battle=self
            g.dialog_open=False;g.dialog_actions=[];g.dialog_npc=None
        self.project()

    def add_pet(self,game,pet,slot):
        cid=game.character['id'];fid=pet['id']
        camp = self.state['fighters'][cid]['camp']
        actor=dict(pet,id=fid,owner=cid,kind='pet',camp=camp,slot=slot,removed=False)
        from native946_lineups import summon_enter
        summon_enter(self,actor)
        self.state['fighters'][fid]=actor;self.state['participants'][cid][fid]=actor;self.state['used'][cid].add(fid)

    def current_pet(self,cid):
        return next((f for f in self.state['fighters'].values() if f['kind']=='pet' and f['owner']==cid and not f.get('removed')),None)

    def enemies(self):return [f for f in self.state['fighters'].values() if f['kind']=='enemy' and f['hp']>0 and not f.get('removed')]
    def allies(self):return [f for f in self.state['fighters'].values() if f['camp']==4 and f['hp']>0 and not f.get('removed')]
    def hostile_fighters(self, hero):
        return [f for f in self.state['fighters'].values() if f['kind']=='enemy']

    def opponents(self, actor):
        return [f for f in self.hostile_fighters(actor) if f['hp']>0 and not f.get('removed')]

    def input_end_fighters(self, cid):
        return self.allies()

    def round_outcome(self, training_complete, after_round):
        defeat = not training_complete and not self.allies()
        return training_complete or (not self.enemies() and (not after_round or not defeat)), defeat

    def client_camp(self, viewer, fighter):
        return fighter['camp']

    def required(self):
        from native946_combat_control import can_select_order
        return {f['id'] for f in self.allies() if f['kind'] in ('hero','pet') and can_select_order(f,self.state['round'])}

    def action_count(self,fid):
        from native946_zhuziguo_bell import count
        return count(self.state,fid)

    def actor_orders(self,fid):
        fighter=self.state['fighters'].get(fid,{})
        # 助战守护是服务端 AI 指挥的己方单位，指令由 native946_summon_help 生成。
        if fighter.get('kind')=='companion' and fighter.get('help_slot'):
            from native946_summon_help import companion_orders
            return companion_orders(self,fighter)
        from native946_zhuziguo_bell import orders
        return orders(self.state,fid)

    def affected_pet(self,cid,order):
        return self.current_pet(cid)

    def needed_inputs(self):
        needed=self.required()
        for owner in self.games:
            for order in self.actor_orders(owner):
                if order['kind'] in ('summon','dismiss'):
                    pet=self.affected_pet(owner,order)
                    if pet:needed.discard(pet['id'])
        return needed

    def input_complete(self,fid):return len(self.actor_orders(fid))>=self.action_count(fid)

    def missing_inputs(self):
        return {fid for fid in self.needed_inputs() if not self.input_complete(fid)}

    def pending_actor(self,cid,*,missing=None):
        if missing is None:missing=self.missing_inputs()
        pet=self.current_pet(cid)
        return next((fid for fid in (cid,pet['id'] if pet else None) if fid in missing),None)

    def remaining_input_seconds(self):
        return max(1,ceil(self.state['deadline']-monotonic()))

    def project(self):
        for cid,g in self.games.items():
            h=self.state['fighters'][cid];pet=self.current_pet(cid)
            opponents=self.hostile_fighters(h)
            target=next(iter(self.opponents(h)),None)
            g.battle=dict(kind='wild',id=self.id,phase=self.state['phase'],round=self.state['round'],
                          hp=h['hp'],hpmax=h['hpmax'],mp=h['mp'],mpmax=h['mpmax'],pet=deepcopy(pet),
                          enemy_hp=sum(e['hp'] for e in self.opponents(h)),enemy_hpmax=sum(f['hpmax'] for f in opponents),
                          target_id=target['id'] if target else 0,orders=deepcopy(self.state['orders']),victory=self.state['victory'],
                          enemies=deepcopy(opponents),
                          participants=deepcopy(self.state['participants'][cid]),team_members=list(self.games),input_deadline=self.state['deadline'])
            if self.state.get('zhuziguo_bell'):
                bell=self.state['zhuziguo_bell']
                g.battle.update(zhuziguo_bell={key:bell[key] for key in ('energy','armed','active_round')},
                              extra_orders=deepcopy(self.state.get('extra_orders',{})))

    def project_orders(self):
        for game in self.games.values():
            game.battle['orders']=deepcopy(self.state['orders'])
            if self.state.get('zhuziguo_bell'):
                game.battle['extra_orders']=deepcopy(self.state.get('extra_orders',{}))

    def broadcast(self,*replies):
        for g in self.games.values():self.service.enqueue(g,*replies)

    def entry(self,game):
        from native946_cosmetics import Cosmetics
        Cosmetics(game).refresh();cid=game.character['id'];pet=self.current_pet(cid)
        from native946_lineups import battle_info,battle_packets
        formation=battle_info(self,game)
        weapon2_skills=[]
        try:
            import native946_codec as _codec
            _codec.SCHEMAS.setdefault('weapon2_skill',[['id','number'],['desc','string']])
            from native946_jueshi import war_skills
            with game.progression.transaction(write=False) as skill_db:
                weapon2_skills=war_skills(skill_db,cid)
        except Exception:
            weapon2_skills=[]
        result=[packet(1183,['string'],['dlg_npc_chat']),packet(1183,['string'],['dlg_summon_status']),
                packet(1183,['string'],['dlg_skill_panel_new']),
                packet(2171,['number','number','number','byte','number','string','number','number','number',('array','weapon2_skill')],
                       [self.zone['battle_map'],formation['enemy'],formation['own'],self.zone.get('war_type',0),
                        formation['level'],formation['leader'],0,formation['enhance'],formation['officer'],weapon2_skills])]
        if not self.sparring:
            result.extend(battle_packets(self))
            if cid==self.leader:result.append(numbers(3493))
        display_name=getattr(self,'display_name',None)
        name_color=getattr(self,'name_color',None)
        for f in self.state['fighters'].values():
            if f.get('removed'):continue
            # 魔影（kind=shadow）与全体单位一样走 fighter()/阵位 slot 入场——
            # 它是正式参战者，不再走 2129 c_add_lackey 跟班路径（那会与召唤者
            # 重叠、且行动包在 genban NPC 上崩溃）。
            name=display_name(f) if display_name else f['name']
            # 人物名牌颜色按各自外观里的转生/品阶实时取（fighter 内部读 appearance，
            # 组队时读队友自己的角色记录），不传 character['rei']——那是入场快照，
            # 转生/封圣之后仍是旧值。怪物和守护这几位一律 0，客户端落到默认黄色。
            # 助战守护（kind=companion 且带 help_slot）本质是守护，必须用守护造型
            # warrior_type=3；落到 else 的 2 会被客户端当 NPC/魔神，且外观查不到真实
            # 守护 id，导致「5 个助战只显示 2 个、造型异常」。
            from native946_summon_help import fighter_warrior_type
            help_id = f.get('help_summon_id') if f.get('kind')=='companion' else None
            warrior_type = fighter_warrior_type(f['kind'])
            camp = self.client_camp(cid, f)
            color = name_color(f) if name_color else f.get('name_color', 0)
            result.append(game.fighter(f['id'],f['type'],name,camp,warrior_type,f['slot'],f['level'],
                                       appearance_id=help_id, color=color))
            result.append(game.battle_vitals_packet(f))
            if f['kind'] in ('pet','companion'):
                # 内丹光环：2155 必须在 c_init_fighter 之后，客户端 sobj 才存在。
                # 主守护 fighter id 就是 summon id；助战守护要按真实守护 id 查内丹。
                from native946_neidan_legacy import neidan_eff_packet
                with game.progression.transaction(write=False) as neidan_db:
                    neidan_packet = neidan_eff_packet(neidan_db,
                        f.get('help_summon_id') if f['kind']=='companion' else f['id'], f['id'])
                if neidan_packet:result.append(neidan_packet)
            if f['kind']=='hero':
                from native946_role_battle import fighter_entry
                result.extend(fighter_entry(f,self.id))
        from native946_role_battle import control_status_packets
        for f in self.state['fighters'].values():
            if not f.get('removed'):result.extend(control_status_packets(f,self.state['round']))
        result.extend(Cosmetics(game).enter_effects([f['id'] for f in self.state['fighters'].values() if f['kind']=='hero']))
        result.extend((numbers(4206,pet['id'] if pet else 0),game.progression.combat_skills_packet()))
        if pet:
            from native946_guardian_magic import skills_packet
            result.append(skills_packet(pet))
        from native946_role_battle import skill_cooldown_packet
        completed_round = self.state['round'] - (self.state['phase'] == 'input')
        for f in (self.state['fighters'][cid], pet):
            if f and any(until > completed_round for until in f.get('role_forbidden', {}).values()):
                if update := skill_cooldown_packet(f, completed_round):
                    result.append(update)
        from native946_zhuziguo_bell import entry as bell_entry
        result.extend(bell_entry(self.state))
        from native946_race_fabao_battle import view as artifact_view
        result.extend(artifact_view(self.state,cid))
        team = self.service.team(cid) if len(self.games) > 1 else None
        if team and self.can_direct(cid, team):
            result.append(packet(4021, ['number', 'string', 'byte'], [cid, '', 1]))
        for target, text in self.state.get('direct_marks', {}).items():
            fighter = self.state['fighters'].get(target)
            if fighter and not fighter.get('removed'):
                result.append(packet(4021, ['number', 'string', 'byte'], [target, text, 0]))
        from native946_fight_summary import OPEN as summary_open
        result.append(summary_open)
        result.extend(round_start_packets(self.state['round']))
        if self.state['phase']=='input':
            actor=self.pending_actor(cid)
            if actor:
                result.append(numbers(2151,actor,self.remaining_input_seconds(),0))
            # c_begin_bout also queues the round effect, which needs its own wakeup.
            result.extend(shared_input_wakeup())
            from native946_battle_actions import input_command_packet
            for fid,fighter in self.state['fighters'].items():
                if fighter.get('owner')!=cid or fighter.get('removed'):
                    continue
                # 助战魔神由服务端 AI 指挥，不是玩家操作的单位。
                # 给它们发 3817 指令包会让客户端在头顶常驻技能图标，
                # 应该在真正施法（2126/2157）时才显示。
                if fighter.get('kind')=='companion':
                    continue
                for slot,order in enumerate(self.actor_orders(fid)):
                    result.append(input_command_packet(fid,order,extra=bool(slot)))
        entry_text = self.entry_notice()
        if entry_text:
            result.append(notice(entry_text))
        return tuple(result)

    def entry_notice(self):
        return self.zone.get('entry_notice')

    @contextmanager
    def atomic(self):
        saved=deepcopy(self.state);random_state=self.rng.getstate()
        characters={cid:deepcopy(g.character) for cid,g in self.games.items()}
        known={cid:(g.progression.known_items, g.progression._known_item_positions,
                    getattr(g.progression,'_known_item_quantities',None)) for cid,g in self.games.items()}
        try:
            with transaction(self.database,write=True,batchable=True) as db:
                for g in self.games.values():g.characters.pin_position(db,g.character);g.progression._cached_snapshot=None
                yield db
        except BaseException:
            self.state=saved;self.rng.setstate(random_state)
            for cid,g in self.games.items():
                p=g.progression
                p.known_items,p._known_item_positions,p._known_item_quantities=known[cid]
                p._cached_snapshot=None
                g.character.clear();g.character.update(characters[cid])
            self.project();raise
        self.project()

    def _actor(self,cid,pet=False):
        actor=self.current_pet(cid) if pet else self.state['fighters'][cid]
        if actor is None or actor['hp']<=0 or actor.get('removed'):raise ValueError('该战斗单位当前不能行动。')
        return actor

    def target(self,actor,fid):
        enemies=self.opponents(actor)
        if fid==0 and enemies:return enemies[0]
        enemy=next((f for f in enemies if f['id']==fid),None)
        if enemy is None:raise ValueError('请选择当前仍在场的敌方目标。')
        return enemy

    def recover_spell_target(self,actor,target):
        # F5 and manual casts use the same packet. An old encounter slot is
        # identifiable by the range the local server reserves for enemies.
        if target:
            if len(self.games)<2 or not ENEMY_BASE<=target<ENEMY_BASE+ENEMY_SLOTS:
                return target
            selected=self.state['fighters'].get(target)
            if selected and (selected['kind']!='enemy' or (selected['hp']>0 and not selected.get('removed'))):
                return target
        from native946_innate_effects import has as has_innate
        reveal=actor.get('role_reveal') or (actor['kind']=='pet' and has_innate(actor,4733))
        return next((enemy['id'] for enemy in self.opponents(actor) if not enemy.get('invisible') or reveal),target)

    def can_direct(self, cid, team):
        member_ids = {member['character_id'] for member in team['members']}
        return (len(member_ids.intersection(self.games)) > 1
                and (cid == self.leader or cid in team['direct_ids']))

    def direct(self, cid, reader):
        target = reader.integer()
        text = reader.string().decode('gb18030')
        reader.finish()
        team = self.service.team(cid)
        if not team or not self.can_direct(cid, team):
            raise ValueError('只有当前战斗的队长或受委托队员可以标记。')
        if len(text) > 4 or '#' in text or any(not char.isprintable() for char in text):
            raise ValueError('战斗指挥标记最多四个文字。')
        if target == -1:
            if text:
                raise ValueError('清除全部标记时无需填写文字。')
            self.state.pop('direct_marks', None)
        else:
            fighter = self.state['fighters'].get(target)
            if not fighter or fighter.get('removed'):
                raise ValueError('请选择在场的战斗单位。')
            marks = self.state.setdefault('direct_marks', {})
            if text:
                marks[target] = text
            else:
                marks.pop(target, None)
        reply = packet(4021, ['number', 'string', 'byte'], [target, text, 0])
        self.broadcast(reply)

    def receive(self,game,mid,reader,*,selected_pet=None,selected_slot=None):
        cid=game.character['id'];state=self.state
        if mid == 4022:
            return self.direct(cid, reader)
        from native946_race_fabao_battle import COMMAND, submit, view
        if mid==COMMAND:
            submit(state,state['fighters'],cid,reader)
            for other,peer in self.games.items():
                updates=view(state,other) if other!=cid else ()
                if updates:self.service.enqueue(peer,*updates)
            return view(state,cid)
        count=0 if mid in (2175,2184,2317,2757,3819,4891) else 3 if mid in (2183,2185) else 2 if mid in (2177,2181) else 1
        values=[reader.integer() for _ in range(count)];reader.finish()
        if mid==4891:
            from native946_zhuziguo_bell import toggle
            return toggle(self,cid)
        if mid==2175:
            from native946_role_battle import weather_reply
            return weather_reply(state)
        if mid==3819:
            if state['phase']!='input' or monotonic()>=state['deadline']:return ()
            owned={f['id'] for f in state['fighters'].values() if f.get('owner')==cid}
            actor=self.pending_actor(cid,missing=self.required())
            if actor is None:return ()
            for fid in owned:
                state['orders'].pop(fid,None);state.get('extra_orders',{}).pop(fid,None)
            state['input_ended'][cid].clear()
            game._background_round=None
            self.project_orders()
            return (numbers(3818,0),numbers(5349),
                    numbers(2151,actor,self.remaining_input_seconds(),0),*shared_input_wakeup())
        if mid==2757:
            if getattr(game,'_background_round',None)==(self.id,state['round']):return numbers(5349)
            from native946_mall_uses import MallUses
            return MallUses(game).f5_info()
        if mid==2317:
            pets=game.summons.snapshot();pet=self.current_pet(cid)
            records=[dict(summon_id=s['id'],summon_type=s['type'],summon_name=s['name'],summon_honest=s['honesty']) for s in pets]
            flags=[int(not s.get('canjun') and s['hp']>0 and s['honesty']>=50 and s['id'] not in state['used'][cid]) for s in pets]
            return packet(2274,[('array','zq_ctrl_summon'),('array','number'),'number',('array','byte')],[records,[pet['id']] if pet else [],0,flags])
        if mid==2184:
            late = state.get('late_round_ends', {})
            if late.get(cid, 0):
                late[cid] -= 1
                return ()
            if state['phase']!='drawing':return ()
            state['acks'].add(cid);self.advance_if_ready();return ()
        if state['phase']!='input':return ()
        if mid in (2177,2181) and values[1]==0 and getattr(game,'_background_round',None)==(self.id,state['round']):
            return numbers(5349)
        if mid in (2178,2182) and values[0]==2 and selected_pet is None:
            if mid==2182:self._actor(cid,pet=True)
            return self.force_pve_exit(game)
        if monotonic()>=state['deadline']:return ()
        if mid in HERO_ORDER_REQUESTS and state['fighters'][cid]['hp']<=0 and self.pending_actor(cid) is not None:
            # Reject the expired hero input without reopening the guardian's input.
            return notice('该战斗单位当前不能行动。')
        if selected_pet is None:
            actor=self._actor(cid,mid in (2181,2182,2183))
        else:
            actor=state['fighters'].get(selected_pet)
            if not actor or actor.get('owner')!=cid or actor['kind']!='pet' or actor.get('removed') or actor['hp']<=0:
                raise ValueError('请选择本人仍在场的守护。')
        from native946_combat_control import blocked,can_select_order
        if not can_select_order(actor,state['round']):
            raise ValueError('该战斗单位当前不能行动。')
        from native946_artifact_combat import ignores_human_control
        exemption=mid==2185 and ignores_human_control(actor,values[1])
        if blocked(actor,state['round']) and not exemption and not (mid in (2178,2182) and values[0]==1):
            if mid in (2177,2181) and values==[3,0]:return ()
            raise ValueError('该单位正处于人法控制状态，当前只能防御。')
        submitted=self.actor_orders(actor['id'])
        # 带守护时人物/守护常先落一条默认普攻，再改选要施放的法术；
        # 只把这条尚未结算的普攻替换成防御或法术，其他指令仍按重复输入忽略。
        pending_attack=(len(submitted)==1 and submitted[0].get('kind')=='attack'
                        and not submitted[0].get('skill_id')
                        and not submitted[0].get('guardian_skill')
                        and submitted[0].get('skill',10)==10)
        replace=pending_attack and ((mid in (2178,2182) and values[0]==1)
                                    or (mid in (2185,2183) and values[0]==9))
        if self.input_complete(actor['id']) and not replace:
            # 改选防御/普通攻击等非技能指令也算正常操作路径，撤销待补发的技能面板回放。
            if mid not in SPELL_ORDER_IDS:self._spell_feedback.pop(cid,None)
            return ()
        order=dict(kind='attack',target=0,skill=10,mana=0)
        fallback_notice=None
        if mid==2176:order['target']=values[0]
        elif mid in (2177,2181):
            operation,target=values
            if operation==3:order['target']=target
            elif operation==4:
                from native946_role_battle import protect_order
                order=protect_order(actor,target,state['fighters'])
            elif mid==2177 and operation==5:order=dict(kind='capture',target=target)
            elif mid==2177 and operation==6:
                if actor.get('role_no_summon_until',0)>=state['round']:raise ValueError('当前处于禁止召唤状态。')
                pet=game.summons.get(target)
                if pet.get('canjun') or target in state['used'][cid] or pet['hp']<=0 or pet['honesty']<50:raise ValueError('该守护本场不能召唤。')
                if any(o['kind']=='summon' for o in self.actor_orders(cid)):raise ValueError('本回合已经提交召唤指令。')
                order=dict(kind='summon',summon_id=target,display_summon_type=pet['type'])
            else:raise ValueError('该战斗操作无效。')
        elif mid in (2178,2182):
            if values[0]==1:order=dict(kind='defend')
            elif mid==2182 and values[0]==2 and selected_pet is not None:
                order=dict(kind='dismiss',pet_withdraw=True,slot=actor['slot'])
            elif mid==2178 and values[0]==7:
                if not self.current_pet(cid) and not any(o['kind']=='summon' for o in self.actor_orders(cid)):raise ValueError('当前没有可以召还的守护。')
                order=dict(kind='dismiss')
            else:raise ValueError('该战斗操作无效。')
        else:
            operation,item,target=values
            from native946_race_fabao_battle import ACTIVE as RACE_FABAO_ACTIVE, queue as race_queue, view as race_view
            from native946_jueshi_effects import ACTIVE as JUESHI_ACTIVE, EFFECTS as JUESHI_PASSIVE
            if operation==9 and actor.get('kind')=='hero' and int(item) in RACE_FABAO_ACTIVE:
                # 战斗技能面板「种族」分类点选的主动技能走 s_use(2185) operation=9，
                # 与专属按钮 s_race_fabao_use(5259) 共用玄意/冷却队列和结算。
                # 入队后必须落一条占位指令，让 missing_inputs 归零触发 resolve，
                # 否则战斗永远停在等输入阶段（实机 2026-12-22 卡战斗根因）。
                race_queue(state,state['fighters'],cid,int(item),target)
                self.service.enqueue(game,*race_view(state,cid))
                order=dict(kind='race_fabao',skill_id=int(item),target=target)
            elif operation==9 and actor.get('kind')=='hero' and int(item) in JUESHI_ACTIVE:
                # 战斗指令面板「神器」分类点选的神器主动技能：946 走 s_use/s_summon_use
                # 的 operation=9（技能号+目标）。按装备绝世神器上的全部主动技能校验，
                # 不要求「先激活这一个」；怨气与冷却在 play_round → jueshi_effects.cast 复核。
                from native946_jueshi_effects import castable_rules, on_cooldown
                if int(item) not in castable_rules(actor):
                    raise ValueError('当前装备的绝世神器没有该主动技能。')
                spec=JUESHI_ACTIVE[int(item)]
                if on_cooldown(actor,int(item),state['round']):
                    raise ValueError('该神器技能尚在冷却中。')
                if int(actor.get('role_wrath',250))<spec['cost']:
                    raise ValueError('怨气不足。')
                order=dict(kind='jueshi',skill_id=int(item),target=target)
            elif operation==9 and actor.get('kind')=='hero' and int(item) in JUESHI_PASSIVE:
                # 培元/固本这类被动：进战斗就自动生效，不能被当成普通法术释放。
                # 回一条提示并保持当前指令不变。
                from native946_codec import text_notice
                return (text_notice('该神器技能为被动，战斗中自动生效，不需要释放。'),)
            elif operation==8:
                from native946_role_battle import validate_item
                target=target or actor['id']
                with game.progression.transaction(write=False) as db:row=validate_item(db,game,actor,item,target,state['fighters'],state['round'])
                from native946_zhuziguo_bell import all_orders
                reserved=sum(o.get('kind')=='medicine' and o.get('item_id')==item and o.get('owner')==cid for o in all_orders(state))
                if reserved>=row['amount']:raise ValueError('该药品数量不足。')
                order=dict(kind='medicine',item_id=item,target=target,owner=cid,display_item_type=row['type'])
            elif operation==9:
                from native946_guardian_magic import InsufficientGuardianMana,prepared,target_side,validate_target
                from native946_role_battle import InsufficientHeroMana,validate_order,validate_spell_status,profile,FRIENDLY
                friendly=actor['kind']=='hero' and (profile(item) or {}).get('family') in FRIENDLY
                try:
                    if actor['kind']=='pet':
                        validate_spell_status(actor, item, state['round'])
                        v=prepared(actor,item)
                        if target and target_side(v)=='enemy':target=self.recover_spell_target(actor,target)
                        validate_target(actor,target,state['fighters'],v)
                        order=dict(kind='attack',target=target,skill=item,guardian_skill=item,mana=v['mana'])
                    else:
                        if not friendly:target=self.recover_spell_target(actor,target)
                        if not target and friendly:target=actor['id']
                        order=validate_order(actor,item,target,state['fighters'])
                except (InsufficientGuardianMana,InsufficientHeroMana):
                    selected=state['fighters'].get(target)
                    order['target']=0 if selected and selected['camp']==actor['camp'] else target
                    label='守护' if actor['kind']=='pet' else '人物'
                    fallback_notice=notice(label+'法力不足，本次改用普通攻击。')
            else:raise ValueError('当前守护支持普通攻击、防御、用药和已接入的内丹被动。')
        if order['kind'] in ('attack','capture') and not (order.get('skill_id') or order.get('guardian_skill')):
            enemy=self.target(actor,order['target']);order['target']=enemy['id']
            if order['kind']=='capture':
                if enemy['kind']!='enemy':raise ValueError('不能捕捉其他玩家或他的守护。')
                kind=enemy['guardian_type'];native=DATA['species'].get(str(kind))
                if native is None:raise ValueError('该敌方单位不是可捕捉守护。')
                hero = game.progression.snapshot()
                if carry_rank(hero)<native['take_grade_num']:raise ValueError('尚未达到该守护的携带等级。')
                if self.keeps_captured_guardian():
                    from native946_summons import guardian_level_cap
                    if enemy['level'] > guardian_level_cap(hero['level']):
                        raise ValueError('该守护等级超过当前可捕捉的上限。')
                    if len(game.summons.snapshot())>=game.summons.carry_limit():raise ValueError('守护携带栏已满。')
        if selected_slot is not None:
            order['slot']=selected_slot
        prior=deepcopy(state)
        if getattr(game, '_background_round', None) != (self.id, state['round']):
            state.get('late_round_ends', {}).pop(cid, None)
        slot=len(self.actor_orders(actor['id']))
        if replace:state['orders'][actor['id']]=order
        elif slot:state.setdefault('extra_orders',{}).setdefault(actor['id'],[]).append(order)
        else:state['orders'][actor['id']]=order
        if actor['kind']=='hero' and order['kind'] in ('summon','dismiss'):
            old=self.affected_pet(cid,order)
            if old:state['orders'].pop(old['id'],None)
        try:
            from native946_battle_actions import input_command_packet
            preview=input_command_packet(actor['id'],order,extra=bool(slot))
            viewers=self.games if state.get('zhuziguo_bell') else (cid,)
            missing=self.missing_inputs()
            if not missing:
                self.resolve(input_previews={viewer: preview for viewer in viewers})
            else:
                for viewer in viewers:
                    self.service.enqueue(self.games[viewer],preview)
                if self.input_complete(actor['id']) and actor['id'] not in state['input_ended'][cid]:
                    self.service.enqueue(game,numbers(2152,actor['id']))
                    state['input_ended'][cid].add(actor['id'])
                waiting=self.pending_actor(cid,missing=missing)
                if waiting:self.service.enqueue(game,numbers(2151,waiting,self.remaining_input_seconds(),0),
                                                 *shared_input_wakeup())
                # 946 客户端在点目标回调 set_hero_cmd/set_summon_cmd 里会崩，
                # 自己不关指令面板。服务端延迟补发“指令完成 + 指令反馈 + 下一步”，
                # 让面板在报错后仍能推进；开关关闭即恢复原始行为。
                if (SPELL_FEEDBACK['enabled'] and mid in SPELL_ORDER_IDS
                        and values[0] in (8,9) and self.input_complete(actor['id'])):
                    self._spell_feedback[cid]=dict(
                        actor=actor['id'],preview=preview,sent=0,
                        deadlines=[monotonic()+d for d in SPELL_FEEDBACK['delays']])
                elif mid not in SPELL_ORDER_IDS:
                    # 玩家改选防御/攻击等正常指令，撤销待补发，避免重复关面板。
                    self._spell_feedback.pop(cid,None)
                self.project_orders()
        except BaseException:self.state=prior;self.project();raise
        return (fallback_notice,) if fallback_notice else ()

    def action(self,actor,target,skill,damage,*,defend=False,mana=0,miss=False,effect=0):
        owner=actor.get('owner',self.leader);g=self.games[owner]
        return g.native_action(actor['id'],target['id'],skill,damage,target['hp'],defend=defend,mp=actor['mp'] if mana else None,
                               miss=miss,effect=effect)

    def medicine(self,actor,order,db):
        from native946_progression import MEDICINE_EFFECTS
        cid=actor['owner'];g=self.games[cid];target=self.state['fighters'].get(order['target'])
        if not target or target['hp']<=0 or target.get('removed'):return [notice('用药目标已离场，本回合未扣除药品。')]
        row=db.execute('SELECT * FROM inventory WHERE id=? AND character_id=? AND page=8',(order['item_id'],cid)).fetchone()
        if row is None or row['type'] not in MEDICINE_EFFECTS:return [notice('药品已不可用，本回合未扣药。')]
        attr,maximum,amount=MEDICINE_EFFECTS[row['type']]
        amount=min(amount,target[maximum]-target[attr])
        if amount<=0:return [notice('目标状态已满，本回合未扣药。')]
        target[attr]+=amount
        if row['amount']==1:db.execute('DELETE FROM inventory WHERE id=?',(row['id'],))
        else:db.execute('UPDATE inventory SET amount=amount-1 WHERE id=?',(row['id'],))
        return [g.battle_vitals_packet(target),notice(target['name']+'恢复了'+str(amount)+('点气血。' if attr=='hp' else '点法力。'))]

    def pet_order(self,hero,order,local):
        cid=hero['id'];g=self.games[cid];pet=self.affected_pet(cid,order);result=[]
        if order['kind']=='summon':
            try:incoming=g.summons.get(order['summon_id'])
            except ValueError:return [notice('该守护已不可召唤，本次行动未召唤。')]
            if (hero.get('role_summon_round')==self.state['round'] or incoming['id'] in self.state['used'][cid]
                    or incoming.get('canjun') or incoming['hp']<=0 or incoming['honesty']<50):
                return [notice('该守护本次行动不能召唤。')]
        elif not pet:return [notice('当前没有可以召还的守护。')]
        if pet:pet['removed']=True;result.append(numbers(2137,pet['id']))
        if order['kind']=='summon':
            self.add_pet(g,incoming,order.get('slot',hero['slot']+5));hero['role_summon_round']=self.state['round']
            actor=self.state['fighters'][incoming['id']]
            actor['role_special_entry']=True
            display_name=getattr(self,'display_name',None)
            name_color=getattr(self,'name_color',None)
            result.append(g.fighter(actor['id'],actor['type'],
                                    display_name(actor) if display_name else actor['name'],
                                    actor['camp'],3,actor['slot'],actor['level'],mid=2128,
                                    color=name_color(actor) if name_color else actor.get('name_color',0)))
            result.append(g.battle_vitals_packet(actor))
            from native946_guardian_magic import skills_packet
            result.append(skills_packet(actor))
        first=self.current_pet(cid)
        local[cid].append(numbers(4206,first['id'] if first else 0))
        return result

    def passives(self,pet,target):
        from native946_neidan_legacy import effect
        result=[]
        for row in pet.get('neidan',[]):
            if row['kind'] not in (211,212,213,214,231,235):continue
            value=effect(row,pet)
            if not value['enabled'] or self.rng.random()*100>=value['chance']:continue
            subject=next((e for e in self.enemies() if e['id']!=target['id']),None) if row['kind']==235 else target
            if subject is None or subject['hp']<=0:continue
            damage=(int(pet['attack']*value['ratio']/100) if row['kind']==235 else
                    value.get('damage',int(subject.get('mpmax',0)*value.get('ratio',0)/100)))
            hit=min(max(0,int(damage)),subject['hp'])
            if hit:subject['hp']-=hit;result.extend(self.action(pet,subject,row['kind'],hit))
        return result

    def counter(self,pet,target,used=None):
        from native946_combat_control import blocked
        if blocked(pet,self.state['round']):return []
        from native946_neidan_legacy import effect
        from native946_book_combat import counter_ready,roll
        replies=[]
        if used is not None and target['hp']>0 and counter_ready(pet,used.get(pet['id'],0),self.rng,attacker=target):
            used[pet['id']]=used.get(pet['id'],0)+1
            outcome=roll(pet,target,self.rng);hit=min(outcome['damage'],target['hp']);target['hp']-=hit
            replies.extend(self.action(pet,target,10,hit,miss=outcome['miss'],effect=outcome['effect']))
        for row in pet.get('neidan',[]):
            if row['kind']!=233:continue
            value=effect(row,pet)
            if not value['enabled'] or self.rng.random()*100>=value['chance']:continue
            for _ in range(value['counter_count']):
                hit=min(max(1,pet['attack']-target['defense']),target['hp'])
                if not hit:break
                target['hp']-=hit;replies.extend(self.action(pet,target,10,hit))
        return replies

    def persist(self):
        for cid,g in self.games.items():
            hero=self.state['fighters'][cid];g.progression.set_vitals(hero['hp'],hero['mp'])
            for pet in self.state['participants'][cid].values():g.summons.set_vitals(pet['id'],pet['hp'],pet['mp'])

    def keeps_captured_guardian(self):
        return True

    def school_practice_reward(self, db, cid, amount):
        from native946_role_battle import owned_profile
        from native946_school import SCHOOL_SKILLS, practice_limit

        actor = self.state['fighters'][cid]
        cap = practice_limit(actor)
        ranks = {row['skill_id']: row['rank'] for row in db.execute(
            'SELECT skill_id,rank FROM learned_skills WHERE character_id=? AND rank<? ORDER BY skill_id',
            (cid, cap))}
        learner = dict(actor, skills=ranks)
        choices = []
        for skill, rank in ranks.items():
            if skill not in SCHOOL_SKILLS:
                continue
            try:
                meta = owned_profile(learner, skill)
            except ValueError:
                continue
            choices.append(dict(skill=skill, name=meta['name'], amount=min(amount, cap - rank)))
        if choices:
            return Random(f'{self.id}:{cid}:school_practice').choice(choices)
        return None

    def settle(self,db,victory):
        if self.state['settled']:return
        from native946_double_time import experience_rates
        from native946_experience_charm import reward_experience
        from native946_temp_inventory import award
        killed=[f for f in self.state['fighters'].values() if f['kind']=='enemy' and f['hp']==0 and not f['captured']]
        levels=sum(f['level'] for f in killed) if victory else 0
        rule = self.zone.get('level_rewards')
        team_bonus = (len(self.games) - 1) * rule.get('team_experience_percent_per_member', 0) if rule and victory else 0
        now = int(time())
        for cid,g in self.games.items():
            participants = self.state['participants'][cid]
            guardian_awards = {}
            if rule:
                xp = level_experience(self.state['fighters'][cid]['level'], rule['hero'], team_bonus) if victory else 0
                if victory:
                    guardian_awards = {str(pet['id']): level_experience(pet['level'], rule['guardian'], team_bonus)
                                       for pet in participants.values()}
                pet_xp = 0
                gold = 0
            else:
                xp=levels*POLICY['hero_exp_per_enemy_level'];gold=levels*POLICY['gold_per_enemy_level']
                pet_xp=levels*POLICY['guardian_exp_per_enemy_level']
            hero_rate, guardian_rate, neidan_rate = experience_rates(db, cid, now) if victory else (100, 1, 1)
            xp = reward_experience(db, cid, xp * hero_rate // 100, now)
            drops = {}
            for enemy in killed if victory and not rule else []:
                roll=int.from_bytes(sha256((self.id+':'+str(cid)+':'+str(enemy['id'])).encode()).digest()[:8],'little')%POLICY['drop_roll_denominator']
                for drop in POLICY['drops']:
                    if roll<drop['weight']:drops[drop['type']]=drops.get(drop['type'],0)+drop['amount'];break
                    roll-=drop['weight']
            reward=dict(victory=bool(victory),experience=xp,gold=gold,guardian_experience=pet_xp * guardian_rate if participants else 0,drops=drops,kills=[e['id'] for e in killed],policy=rule['policy'] if rule else POLICY['name'])
            if rule:
                reward.update(guardian_experience=sum(guardian_awards.values()) * guardian_rate,
                              guardian_experience_by_id={sid: amount * guardian_rate for sid, amount in guardian_awards.items()})
            if team_bonus:
                reward['team_experience_percent'] = team_bonus
            practice = None
            stunt_exp = None
            if rule and victory:
                practice = self.school_practice_reward(db, cid, rule['school_practice'])
                if practice:
                    reward['school_practice'] = practice
                stunt_exp = rule['guardian_stunt_experience']
            inserted=db.execute('INSERT OR IGNORE INTO native_encounter_rewards VALUES(?,?,?)',(self.id,cid,json.dumps(reward,ensure_ascii=False))).rowcount
            if inserted:
                if victory and levels and type(self) is WildBattle:
                    from native946_guardian_merit import award_victory
                    merit=award_victory(db,self,cid,drops)
                    if merit:reward['mentor_merit']=merit
                receipt='wild:'+self.id+':'+str(cid)
                g.characters.settle_battle(g.character['owner'],cid,receipt,victory,experience=xp,gold=gold,advance_quest=False)
                paid=db.execute('SELECT experience FROM battle_results WHERE battle_id=? AND character_id=?',(receipt,cid)).fetchone()[0]
                if paid!=xp:
                    reward.update(experience=paid,reserve_bonus=paid-xp)
                if victory and levels:
                    from native946_mount_growth import battle_progress as mount_progress
                    mount = mount_progress(db, cid, g.character['map_id'], self.current_pet(cid))
                    if mount:
                        reward['mount'] = mount
                g.auto_level()
                if practice:
                    db.execute('UPDATE learned_skills SET rank=rank+? WHERE character_id=? AND skill_id=?',
                               (practice['amount'], cid, practice['skill']))
                for pet in participants.values():
                    base = guardian_awards.get(str(pet['id']), pet_xp)
                    g.summons.settle(pet['id'],self.id,pet['hp'],pet['mp'],victory,
                                     experience=base * guardian_rate, neidan_experience=base * neidan_rate,
                                     stunt_experience=base if stunt_exp is None else stunt_exp)
                if drops:
                    reward['loot_delivery'] = award(db, g.progression, self.id, drops, offline=self.service.online(cid) is None)
                if drops or 'mount' in reward or 'reserve_bonus' in reward or 'mentor_merit' in reward:
                    db.execute('UPDATE native_encounter_rewards SET payload=? WHERE battle_id=? AND character_id=?',
                               (json.dumps(reward,ensure_ascii=False),self.id,cid))
            else:
                reward = json.loads(db.execute(
                    'SELECT payload FROM native_encounter_rewards WHERE battle_id=? AND character_id=?',
                    (self.id, cid)).fetchone()[0])
            self.state.setdefault('rewards',{})[cid]=reward
        self.state['settled']=True

    def resolve(self,*,input_previews=None):
        # 回合真正结算，任何待补发的面板反馈都不再需要。
        self._spell_feedback.clear()
        from native946_role_battle import resolve_shared
        return resolve_shared(self,input_previews=input_previews)

    def _deliver_spell_feedback(self,now):
        """延迟补发关面板反馈：客户端 set_hero_cmd 崩溃时本地不推进指令页。"""
        if not SPELL_FEEDBACK['enabled'] or not self._spell_feedback:return
        for cid,task in tuple(self._spell_feedback.items()):
            game=self.games.get(cid)
            if game is None or cid not in self.state['input_ended']:
                self._spell_feedback.pop(cid,None);continue
            # 该玩家已交齐但整队没交齐、面板该关却被客户端卡住的路径。
            if task['actor'] not in self.state['input_ended'][cid]:
                self._spell_feedback.pop(cid,None);continue
            due=[deadline for deadline in task['deadlines'] if deadline<=now]
            if not due:continue
            task['deadlines']=[deadline for deadline in task['deadlines'] if deadline>now]
            packets=[numbers(2152,task['actor']),task['preview']]
            waiting=self.pending_actor(cid)
            if waiting:packets.append(numbers(2151,waiting,self.remaining_input_seconds(),0))
            self.service.enqueue(game,*packets)
            task['sent']=task.get('sent',0)+len(due)
            if task['sent']>=SPELL_FEEDBACK['max_sent']:
                self._spell_feedback.pop(cid,None)

    def advance_if_ready(self, *, drawing_timed_out=False):
        online={cid for cid in self.games if self.service.online(cid)}
        if not online:
            self.finish(self.state['victory']);return
        waiting = online - self.state['acks']
        if waiting and not drawing_timed_out:return
        if self.state['victory'] or self.state.get('defeat'):self.finish(self.state['victory']);return
        if waiting:
            # 2184 carries no round number. Consume these older confirmations
            # in order, even if they arrive during the next round's playback.
            late = self.state.setdefault('late_round_ends', {})
            for cid in waiting:
                late[cid] = late.get(cid, 0) + 1
        from native946_role_battle import INPUT_SECONDS,advance_battle_anger,input_status_packets
        self.state.update(phase='input',round=self.state['round']+1,orders={},input_ended={cid:set() for cid in self.games},acks=set(),deadline=monotonic()+INPUT_SECONDS)
        anger_packets = advance_battle_anger(self.state['fighters'])
        status_packets=input_status_packets(self.state['fighters'],self.state['round'])
        from native946_zhuziguo_bell import next_round
        bell_packets=next_round(self.state)
        from native946_race_fabao_battle import next_round as artifact_next_round, view as artifact_view
        artifact_next_round(self.state)
        required=self.required()
        if not required:self.state['deadline']=monotonic()
        self.project();self.broadcast(*round_start_packets(self.state['round']),*anger_packets,*status_packets,*bell_packets)
        for cid,g in self.games.items():
            updates=artifact_view(self.state,cid)
            if updates:self.service.enqueue(g,*updates)
            actor=self.pending_actor(cid,missing=required)
            if actor:self.service.enqueue(g,numbers(2151,actor,self.remaining_input_seconds(),0),*shared_input_wakeup())

    def force_pve_exit(self,game):
        if self.sparring:raise ValueError('强制离场只适用于本服人机战斗。')
        if game.character['id']!=self.leader:raise ValueError('组队战斗由队长带队撤退。')
        if self.state['phase']=='finished':return ()
        if self.state['victory'] or self.state.get('defeat'):
            self.finish(self.state['victory'])
            return ()
        with self.atomic() as db:
            self.persist()
            if self.charge_guardian_participation_on_retreat:self.settle_guardians_on_exit()
            self.recover_after_battle(db)
        self.finish(False)
        return ()

    def tick(self,now=None):
        phase = self.state['phase']
        now = monotonic() if now is None else now
        if phase == 'drawing':
            deadline = self.state['deadline']
            self.advance_if_ready(drawing_timed_out=deadline is not None and now >= deadline)
            return
        if phase != 'input':
            return
        self._deliver_spell_feedback(now)
        if now<self.state['deadline']:return
        prior=deepcopy(self.state)
        from native946_combat_control import blocked
        for actor_id in self.required():
            if blocked(self.state['fighters'][actor_id],self.state['round']):continue
            self.state['orders'].setdefault(actor_id,dict(kind='attack',target=0,skill=10,mana=0))
            if self.action_count(actor_id)>1:
                extra=self.state.setdefault('extra_orders',{}).setdefault(actor_id,[])
                if not extra:extra.append(deepcopy(self.state['orders'][actor_id]))
        # Assign timeout targets on the server, never trust client zero IDs.
        for fid, fighter in self.state['fighters'].items():
            for order in self.actor_orders(fid):
                if order['kind']=='attack' and order['target']==0:
                    target=next(iter(self.opponents(fighter)),None)
                    if target:order['target']=target['id']
        try:self.resolve()
        except BaseException:self.state=prior;self.project();raise

    def finish_messages(self,cid,victory):
        if not victory:
            return (notice('已离开野外战斗。'),)
        reward = self.state.get('rewards', {}).get(cid, {})
        participants = self.state['participants'].get(cid, {})
        by_guardian = reward.get('guardian_experience_by_id')
        if by_guardian is None:
            guardian_awards = [(pet['name'], reward.get('guardian_experience', 0)) for pet in participants.values()]
        else:
            guardian_awards = [(pet['name'], by_guardian.get(str(pet['id']), 0)) for pet in participants.values()]
        # Retail recordings show different experience text in 傲来国 and 乌斯藏.
        lines = experience_notice_lines(reward.get('experience', 0), guardian_awards,
                                        highlighted=self.games[cid].character['map_id'] == 2024)
        if practice := reward.get('school_practice'):
            lines.append(f'师门技能#G{practice["name"]}#n获得#G{practice["amount"]}#n熟练度。')
        if mount := reward.get('mount'):
            from native946_mount_growth import battle_notice_lines
            lines.extend(battle_notice_lines(mount, self.current_pet(cid)))
        # Keep the short bonus first for compatibility with stock clients;
        # staged clients also handle arbitrary message-height ordering.
        replies = []
        if bonus := reward.get('team_experience_percent'):
            replies.append(screen_notice(f'组队经验加成#G{bonus}%#n。'))
        if lines:
            replies.append(screen_notice('#r'.join(lines)))
        delivery = reward.get('loot_delivery', {})
        from native946_progression import DATA as progression_data
        for kind, amount in delivery.get('bag_items', {}).items():
            name = progression_data['items'][str(kind)]['name']
            replies.extend((screen_notice(f'你获得了#R{name}*{amount}#n'),
                            numbers(783, int(kind), amount)))
        # An item update on page 5500 already shows the stock 摘星袋 indicator.
        if delivery.get('waiting'):
            replies.append(notice('摘星袋已满，剩余奖励已保留。'))
        if not replies and not delivery.get('temporary'):
            replies.append(screen_notice('野外战斗胜利。'))
        return tuple(replies)

    def close_battle(self, cooldown):
        from native946_battle_actions import QUEUED_BATTLE_EXIT

        drawing = self.state['phase'] == 'drawing'
        self.state['phase']='finished'
        ready_at = monotonic() + cooldown
        for cid,g in self.games.items():
            self.service.battles.pop(cid,None)
            g._wild_battle=None;g.battle=None;g._shown_summon_id=None
            g._encounter_ready_at=ready_at;g._encounter_steps=0
        for cid,g in self.games.items():
            if drawing and cid not in self.state['acks']:
                self.service.enqueue(g, *QUEUED_BATTLE_EXIT)
            else:
                # Forced exit replays the last queued command. Input-end
                # preserves the credit needed to process do_war_end.
                self.service.enqueue(g, numbers(2152, cid), numbers(2146))

    def settle_guardians_on_exit(self):
        if self.state['settled']:
            return
        for cid, game in self.games.items():
            for pet in self.state['participants'][cid].values():
                game.summons.settle(pet['id'], self.id, pet['hp'], pet['mp'], False, experience=0)
        self.state['settled'] = True

    def recover_after_battle(self, db):
        from native946_premium_items import heal_after_battle
        from native946_reserve_food import restore_after_battle

        from native946_escort_daily import fail_on_defeat
        for cid,game in self.games.items():
            if self.state['fighters'][cid]['hp']<=0 and fail_on_defeat(db,game):
                self.state.setdefault('failed_escort',set()).add(cid)
        # 先扣各角色储备食品补战损，治疗只补剩余缺口（储备优先消耗）。
        for cid, game in self.games.items():
            guardian = self.current_pet(cid)
            restore_after_battle(db, game, guardian['id'] if guardian else None)
        heal_after_battle(db, self.games, service=self.service, leader=self.leader)

    def finish(self,victory):
        if self.state['phase']=='finished':return
        # Disconnect-only exits still owe guardian participation costs.
        if not self.state['settled']:
            with self.atomic():
                self.settle_guardians_on_exit()
        # Animation ACKs cannot re-award settlement; leaving grants no victory XP.
        self.close_battle(POLICY['encounter_cooldown_seconds'])
        for cid,g in self.games.items():
            reward=self.state.get('rewards',{}).get(cid,{})
            if self.state.get('zhuziguo_bell'):self.service.enqueue(g,numbers(4888,0))
            self.service.refresh_battle_scene(g)
            self.service.enqueue(g,*self.finish_messages(cid,victory))
            if cid in self.state.get('failed_escort',()):
                from native946_escort_daily import QID
                self.service.enqueue(g,numbers(1966,QID),notice('战斗中倒下，本次保镖失败，押金不退。'))
            g.last_event=dict(action='wild_battle_finished',battle_id=self.id,victory=victory,reward=reward)


class ArenaPracticeBattle(WildBattle):
    def __init__(self, leader, games, npc):
        # 阿飞参考端，战斗 888，战斗怪物类:取测试战斗。
        stats = dict(hpmax=10_000_000, mpmax=10_000_000, attack=1, mag=1, defense=0, initiative=720)
        # 站在最前面的那只叫「擂台稻草人」，其余按原端叫「稻草人」。
        targets = [dict(name='擂台稻草人' if slot == 1 else '稻草人', type=npc['shape'],
                        guardian_type=0, combat_stats=stats)
                   for slot in range(1, 9)]
        super().__init__(leader, games, dict(scene_name=npc['name'], levels=[150, 150],
                                             enemies=targets, fixed_roster=True))
        for target in self.enemies():
            # 血蓝都要按满值下发：以前把 mp 压到 10 万，蓝条只画得出 1% 的一小截。
            target['mp'] = target['mpmax']
            # 稻草人只挨打、不还手：每一回合都按「待机」跳过行动。
            target['dummy_wait'] = True
        # Keep normal battle costs and skip victory awards and guardian participation settlement.
        self.state['settled'] = True

    def finish_messages(self, cid, victory):
        return (notice('伤害测试已结束。'),)
