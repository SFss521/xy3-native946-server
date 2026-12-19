"""Shared 946 task items, navigation and encounters for local daily contracts."""
from secrets import randbelow
from time import monotonic, time

from native946_codec import packet, text_notice
from native946_map import load_map
from native946_navigation import npc_auto_trace, task_trace_title
from native946_role_systems import day, save, state
from native946_wilderness import WildBattle, enter_shared_battle
from native946_world import world

MONEY_KEY = 'daily_money_choice'
ITEMS = {
    '8126': dict(name='镖银',icon=2075,max_stack=1,trade_flag=0,desc='保镖任务物品，请交给指定收货人。'),
    '8713': dict(name='琵琶洞机关图',icon=5521,max_stack=99,trade_flag=1,desc='领取西梁女国赏金「雷霆扫穴」的凭证。'),
    '8150': dict(name='礼盒',icon=2071,max_stack=1,trade_flag=0,desc='宫廷送物的礼盒，请带给指定收件人。'),
    '8023': dict(name='铲子',icon=5505,max_stack=1,trade_flag=0,desc='园艺用的小铲子。到宫廷任务标记处右键使用。'),
    '8024': dict(name='水壶',icon=5506,max_stack=1,trade_flag=0,desc='园艺用的水壶。到宫廷任务标记处右键使用。'),
}


def money_choice(db,cid):
    saved=state(db,cid,MONEY_KEY,{})
    if saved.get('day')==day():
        return saved['mode']
    # A run already opened on revision 81 is the same day's selection.
    legacy=state(db,cid,'trade_run_daily',{})
    if legacy.get('day')==day() and legacy.get('status') in ('active','completed'):
        return 'trade'
    return None


def choose_money(db,cid,mode):
    if money_choice(db,cid) not in (None,mode):
        raise ValueError('今天已选择保镖或跑商中的另一项，明天可重新选择。')
    save(db,cid,MONEY_KEY,dict(day=day(),mode=mode))


def issue(db,p,kind,expires):
    page,slot=p.free_bag_slot()
    iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                   (p.cid,kind,page,slot)).lastrowid
    db.execute('INSERT INTO cosmetic_expiry(item_id,expires) VALUES(?,?)',(iid,expires))
    return iid


def remove(db,cid,task):
    if task.get('item'):
        db.execute('DELETE FROM inventory WHERE id=? AND character_id=?',(task['item'],cid))


def has_item(db,cid,task):
    from native946_mall_bags import pages
    row=db.execute('SELECT page FROM inventory WHERE id=? AND character_id=?',(task['item'],cid)).fetchone()
    return bool(row and row['page'] in pages(db,cid) and task['expires']>time())


def location(where):
    scene,nid=where
    npc=world().npc(scene,nid)
    x,y=load_map(scene).nearest_walkable(npc['x']//20,npc['y']//20)
    return scene,x,y,nid,npc['name']


def near(game,point,radius=12):
    scene,x,y,*_=point
    c=game.character
    return c['map_id']==scene and max(abs(c['x']-x),abs(c['y']-y))<=radius


def menu(game,nid,handler,text,choices):
    game.dialog_actions=[dict(action,kind='daily_contract',handler=handler,nid=nid) for _,action in choices]
    return game.menu(text,[label for label,_ in choices],0x61500000+randbelow(0x100000),speaker=nid)


def entry(label,op,**arguments):
    return label,dict(op=op,**arguments)


def progress_packet(game,point=None,text='',removed=None,*,close=False):
    def render():
        navigation=(npc_auto_trace(*point),) if point else ()
        notice=(text_notice(text),) if text else ()
        drop=(packet(1966,['number'],[removed]),) if removed is not None else ()
        closed=(packet(1183,['string'],['dlg_npc_chat']),) if close else ()
        return (*closed,*drop,*game.progression.task_packets(),*game.progression.item_packets(),
                *game.progression.attribute_packets(),*scene_packets(game),*navigation,*notice)
    return game.defer_packets(render)


def tick(game):
    now=monotonic()
    if game.battle or now<getattr(game,'_daily_contract_poll',0):
        return ()
    from native946_storage import StorageBusy
    try:
        replies=expire_tasks(game)
    except StorageBusy:
        return ()
    game._daily_contract_poll=now+15
    return replies


def expire_tasks(game):
    import native946_escort_daily as escort
    import native946_palace_errand as palace
    import native946_xiliang_bounty as bounty
    p=game.progression
    stamp=time()
    with p.transaction(write=False) as db:
        escort_state=escort.progress(db,p.cid)
        palace_state=palace.progress(db,p.cid)
        bounty_job=bounty.current(db,p.cid,expired=True)
    escort_due=escort_state.get('task') or escort_state.get('stale')
    palace_due=palace_state.get('task')
    pending_escort=escort_due and escort_due['expires']<=stamp
    pending_palace=palace_due and palace_due['expires']<=stamp
    pending_bounty=bounty_job and bounty_job['expires']<=stamp
    if not (pending_escort or pending_palace or pending_bounty):
        return ()
    with p.transaction() as db:
        if pending_escort:
            saved=escort.progress(db,p.cid)
            if not escort.active(saved):
                escort.cleanup(db,p.cid,saved)
                save(db,p.cid,escort.KEY,saved)
        if pending_palace:
            saved=palace.progress(db,p.cid)
            if not palace.active(saved):
                palace.cleanup(db,p,saved)
                save(db,p.cid,palace.KEY,saved)
        if pending_bounty:
            bounty.expire(db,p.cid)
    replies=[]
    if pending_escort:
        replies.extend(progress_packet(game,text='保镖已超时，押金不退。',removed=escort.QID))
    if pending_palace:
        replies.extend(progress_packet(game,text='宫廷差事已超时。',removed=palace.QID))
    if pending_bounty:
        replies.extend(bounty.publish(game,bounty_job['members'],'西梁赏金已超时，其他原队成员的押金已退。',close=False))
    return tuple(replies)


def scene_packets(game, force=False):
    from native946_palace_errand import scene_nodes as palace_nodes
    from native946_xiliang_bounty import scene_nodes as bounty_nodes
    nodes = palace_nodes(game) | bounty_nodes(game)
    previous = getattr(game, '_daily_contract_nodes', {})
    game._daily_contract_nodes = nodes
    deleted = () if force else tuple(packet(1604,['number'],[nid]) for nid in previous.keys()-nodes.keys())
    shown = (packet(1589,['oci_npc'],[node]) for nid,node in nodes.items() if force or previous.get(nid)!=node)
    return (*deleted,*shown)


def append(qid,row,trace,listing):
    if row is None:
        return
    title=task_trace_title('日常',row['title'])
    trace.append(dict(id=qid,title=title,txt=row['text'],scene=row['scene'],x=row['x'],y=row['y'],tracetime=0))
    listing['其他'][qid]=dict(n=title,t=row['text'],d=row['description'],tr=1,scene_id=row['scene'],
                             x=row['x'],y=row['y'],npc_id=row['npc'],auto_path=1)


def detail(title, text, description, point):
    scene,x,y,nid,_=point
    return dict(title=title,text=text,description=description,scene=scene,x=x,y=y,npc=nid)


def encounter(game, games, title, level, enemies, finish, *, protected=None, capture=False, fugitive=False):
    zone=dict(scene_name=title,battle_title=title,entry_notice=title,levels=[level,level],
              enemies=[dict(type=kind,name=name,guardian_type=pet) for kind,name,pet in enemies],
              fixed_roster=True)
    return game.defer_packets(lambda:enter_shared_battle(games,lambda:ContractBattle(
        game,games,zone,finish,protected=protected,capture=capture,fugitive=fugitive)))


class ContractBattle(WildBattle):
    def __init__(self,game,games,zone,finish,*,protected=None,capture=False,fugitive=False):
        self.reserve_passenger=bool(protected) and len(games)==5
        self.outcome=finish
        self.protected=None
        self.capture_required=capture
        self.fugitive=fugitive
        super().__init__(game,games,zone)
        if protected:
            kind,name=protected
            self.protected=8600010
            occupied={f['slot'] for f in self.state['fighters'].values() if f['camp']==4}
            slot=10 if self.reserve_passenger else next(i for i in range(1,11) if i not in occupied)
            hp=500+zone['levels'][0]*25
            self.state['fighters'][self.protected]=dict(id=self.protected,type=kind,name=name,kind='npc',
                camp=4,slot=slot,hp=hp,hpmax=hp,mp=0,mpmax=0,initiative=0,attack=0,defense=15,
                level=zone['levels'][0],owner=self.leader)
        self.project()

    def add_pet(self,game,pet,slot):
        if not self.reserve_passenger or slot!=10:
            super().add_pet(game,pet,slot)

    def pet_order(self,hero,order,local):
        if order['kind']=='summon' and self.protected:
            slot=order.get('slot',hero['slot']+5)
            if slot==self.state['fighters'][self.protected]['slot']:
                return [text_notice('护送对象占用此阵位，本回合未召唤守护。')]
        return super().pet_order(hero,order,local)

    def keeps_captured_guardian(self):
        return not self.capture_required

    def round_outcome(self,training_complete,after_round):
        if self.protected and not self.state['fighters'][self.protected]['hp']:
            return False,True
        if not any(f['kind']=='hero' for f in self.allies()):
            return False,True
        enemies=self.enemies()
        if not enemies and self.capture_required:
            captured=any(f.get('captured') for f in self.state['fighters'].values())
            return captured,not captured
        if self.fugitive and enemies and self.state['round']>=3:
            from native946_combat_control import blocked
            thief=enemies[0]
            if not blocked(thief,self.state['round']):
                return False,True
        return not enemies,False

    def settle(self,db,victory):
        if self.state['settled']:
            return
        self.state['contract_message']=self.outcome(db,victory)
        for cid,game in self.games.items():
            for pet in self.state['participants'][cid].values():
                game.summons.settle(pet['id'],self.id,pet['hp'],pet['mp'],victory,experience=0)
        self.state['settled']=True

    def settle_guardians_on_exit(self):
        if not self.state['settled']:
            with self.atomic() as db:
                self.settle(db,False)

    def finish_messages(self,cid,victory):
        game=self.games[cid]
        return (*game.progression.task_packets(),*game.progression.item_packets(),
                *game.progression.attribute_packets(),text_notice(self.state['contract_message']))
