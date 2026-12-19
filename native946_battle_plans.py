"""Classic 946 battle plans. Only references to a character's own presets are saved."""
from time import time

from native946_codec import packet, text_notice
from native946_role_systems import character, number, pay, require, save, state
from native946_role_growth import cfg, school, talents, talent_infos
from native946_story_comments import table_wire
from native946_training import state as training
from native946_hero_page import HeroPage, active_plan, RULES as POINT_RULES
from native946_equipment_plans import EquipmentPlans, records
from native946_child_fashion import children
from native946_mount_growth import control_rows
import native946_artifact_plans as artifacts


ICONS = (4944, 4945, 4946, 4947, 4948, 4949, 4950, 4952, 4953)
# 946 charges 1000 vim. Local maximum is 300 (400 with the relevant Tianji skill).
LOCAL_RULE = dict(cash=1000, vim=100, cooldown=5, equipment_side_cash=0)
SYSTEM = 'battle_plans946'


def unlocked(db, cid):
    return character(db,cid)['level'] >= 185 and bool(training(db,cid)['sanctification'])


def book(db, cid):
    owner = [character(db,cid)['role_id'], school(db,cid)]
    saved = state(db,cid,SYSTEM)
    return saved if saved.get('owner') == owner else dict(owner=owner, slots={}, active=0, last=0)


def icon_slot(db,cid,icon):
    if unlocked(db,cid):
        return next((int(i) for i,v in book(db,cid)['slots'].items() if v['icon']==icon),0)
    return 0


BATTLE_PLAN_POSITION = 102


def active_blessing(db,cid):
    if not unlocked(db,cid):
        return None, ''
    plans = book(db,cid)
    active = plans['slots'].get(str(plans['active']),{})
    icon = active.get('icon')
    return (1018+ICONS.index(icon) if icon in ICONS else 1017), active.get('name','')


def blessing(db,cid):
    icon, _ = active_blessing(db,cid)
    return () if icon is None else (packet(37,['number']*3,[1,icon,BATTLE_PLAN_POSITION]),)


def remember(db,cid,plans):
    # Persist invalidation even when a character changes away and back before next login.
    db.execute("""CREATE TRIGGER IF NOT EXISTS battle_plans_role_change AFTER UPDATE OF role_id ON characters
        WHEN NEW.role_id IS NOT OLD.role_id BEGIN
        DELETE FROM native_role_system_state WHERE character_id=NEW.id AND system='battle_plans946';
        END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS battle_plans_school_change AFTER UPDATE OF value ON native_role_system_state
        WHEN NEW.system='school' AND json_extract(OLD.value,'$.school') IS NOT json_extract(NEW.value,'$.school') BEGIN
        DELETE FROM native_role_system_state WHERE character_id=NEW.character_id AND system='battle_plans946';
        END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS battle_plans_first_school AFTER INSERT ON native_role_system_state
        WHEN NEW.system='school' BEGIN
        DELETE FROM native_role_system_state WHERE character_id=NEW.character_id AND system='battle_plans946';
        END""")
    save(db,cid,SYSTEM,plans)


def defaults(index):
    return dict(name=f'预设方案{index}', icon=0, point=0, talent=[], equip=0, fabao=0, summon=0, baby=0, status=0)


class BattlePlans:
    def __init__(self, game, db):
        self.game,self.db,self.cid = game,db,game.progression.cid
        require(unlocked(db,self.cid),'战斗方案在封圣185级开放。')
        require(game.battle is None,'请先结束战斗再操作战斗方案。')
        self.book=book(db,self.cid)
        self.school=self.book['owner'][1]
        self.hero=HeroPage(game)
        self.equip=EquipmentPlans(game)

    def child_rows(self):
        return {b['id']:dict(Id=b['id'],SId=b['id'],Name=b['name'],Icon=b['icon'],Status=b['status'] or 3)
                for b in children(self.db,self.cid)}

    def pet_rows(self):
        from native946_canjun_roster import leader
        return {r['summon_id']:r for r in control_rows(self.game) if not leader(self.db,r['summon_id'])}

    def equipment(self):
        self.equip.initialize(self.db)
        active=self.db.execute('SELECT active FROM native_equipment_plan_state WHERE character_id=?',(self.cid,)).fetchone()[0]
        return records(self.db,self.cid),active

    def show(self,index):
        plans=self.book['slots']
        plan=plans.get(str(index),defaults(index))
        eq=next((p for p in self.equipment()[0] if p['PlanId']==plan['equip']),{})
        pet=self.pet_rows().get(plan['summon'],{})
        child=self.child_rows().get(plan['baby'],{})
        ids=artifacts.data(self.db,self.cid)[1].get(plan['fabao'],[0]*6)
        info=dict(Name=plan['name'],Icon=plan['icon'],Point=plan['point'],School=self.school,Talent=plan['talent'],
                  Equip=dict(Page=plan['equip'],PlanName=eq.get('Name','')),
                  Fabao=dict(Page=plan['fabao'],Ids=ids),
                  Summon=dict(Id=pet.get('summon_id',0),CtrlZuoqi=pet.get('ctrl_zuoqi',0),CtrlLingfu=pet.get('ctrl_lingfu',0)),
                  Baby=dict(Id=child.get('Id',0),Name=child.get('Name',''),Icon=child.get('Icon',0),Status=plan['status'] if child else 0))
        names=[plans.get(str(i),{}).get('name','') for i in range(1,4)]
        return packet(5190,['number','string','string'],[index,table_wire(info),table_wire(names)])

    def learned(self):
        return {int(k) for k,v in talents(self.db,self.cid)['levels'].items() if v}

    def store(self,index,raw):
        from native946_lua_values import table
        info=table(raw,limit=5000,nodes=128)
        require(set(info)<=set('Name Icon Point School Talent Equip Fabao Summon Baby'.split()),'战斗方案字段无效。')
        name=info.get('Name','')
        require(isinstance(name,str) and 1<=len(name.strip())<=5 and all(c.isprintable() and c not in '#\\' for c in name),'方案名称限1至5个字。')
        slot=defaults(index)
        def ref(group,key,maximum):
            nested=info.get(group,{})
            require(isinstance(nested,dict),'方案数据格式无效。')
            return number(nested.get(key,0),0,maximum,group)
        slot.update(name=name.strip(),icon=number(info.get('Icon',0),0,4953,'图标'),
                    point=number(info.get('Point',0),0,2,'加点'),equip=ref('Equip','Page',3),
                    fabao=ref('Fabao','Page',artifacts.PLAN_COUNT),summon=ref('Summon','Id',2147483647),
                    baby=ref('Baby','Id',2147483647),status=ref('Baby','Status',3))
        require(slot['icon'] in (0,*ICONS),'请选择原版战斗方案图标。')
        require(not slot['icon'] or all(k==str(index) or v['icon']!=slot['icon'] for k,v in self.book['slots'].items()),'其他方案已使用这个快捷图标。')
        require(not slot['summon'] or slot['summon'] in self.pet_rows(),'首发守护须为本人携带且可出战的守护。')
        require((not slot['baby'] and not slot['status']) or (slot['baby'] in self.child_rows() and slot['status'] in (1,2,3)),'请选择本人的孩子及其状态。')
        selection=info.get('Talent',{})
        require(isinstance(selection,dict) and set(selection)==set(range(1,len(selection)+1)) and len(selection)<=8,'天赋序列无效。')
        chosen=[number(selection[i],1,8,'天赋') for i in range(1,len(selection)+1)]
        learned=self.learned()
        opposites={3:4,4:3,7:8,8:7}
        require(not chosen or info.get('School',self.school)==self.school,'门派已变更，请重新设置。')
        require(len(set(chosen))==len(chosen) and all(v in learned or opposites.get(v) in learned for v in chosen)
                and not any(a in chosen and b in chosen for a,b in ((3,4),(7,8))),'仅可保存已学天赋的有效分支。')
        slot['talent']=chosen
        self.book['slots'][str(index)]=slot
        return self.persist(index)

    def persist(self,index):
        remember(self.db,self.cid,self.book)
        self.game.battle_plan_quote=None
        return (self.show(index),*blessing(self.db,self.cid))

    def point_rows(self):
        self.hero.initialize(self.db)
        return [self.hero.allocation(self.db,i) for i in (1,2)]

    def panel(self,op,index):
        if op==1:
            return self.show(index)
        if op==2:
            keys={'cor':'Cor','mag':'Mag','strength':'Str','speed':'Spe','points':'Point'}
            rows=[{v:r[k] for k,v in keys.items()} for r in self.point_rows()]
            return packet(5191,['number','string','number'],[index,table_wire(rows),active_plan(self.db,self.cid)])
        if op==3:
            s=talents(self.db,self.cid)
            infos=talent_infos(self.db,self.cid,s,self.school) if self.school else {}
            for i,row in infos.items():
                row['IsMaxGrade']=int(row['Grade']>=10)
            return packet(5193,['number','string','number',('array','number')],[index,table_wire(infos),self.school,sorted(self.learned())])
        if op==4:
            current=next((p['id'] for p in self.game.summons.snapshot() if p['fight']),0)
            return packet(5196,['number',('array','zq_ctrl_summon'),'number'],[index,list(self.pet_rows().values()),current])
        if op==5:
            current,plans,_=artifacts.data(self.db,self.cid)
            return packet(5189,['number','string','number'],[index,table_wire(plans),current])
        if op==6:
            rows=list(self.child_rows().values())
            return packet(5188,['number','string','number'],[index,table_wire(rows),next((r['Id'] for r in rows if r['Status']!=3),0)])
        if op==10:
            rows,current=self.equipment()
            return packet(5207,['number','string','number'],[index,table_wire(rows),current])
        if op==7:
            self.book['slots'].pop(str(index),None)
            if self.book['active']==index:
                self.book['active']=0
            return self.persist(index)
        return self.switch(index,execute=op==9)

    def costs(self,index):
        plan=self.book['slots'].get(str(index))
        require(plan and any(plan[k] for k in ('point','talent','equip','fabao','summon','baby')),'请先保存有效的战斗方案。')
        allocations=self.point_rows()
        current=active_plan(self.db,self.cid)
        target=plan['point'] or current
        require(not allocations[target-1]['points'],'目标加点仍有未分配的属性点。')
        count=self.hero.signature(self.db)[1]
        books=0 if target==current else POINT_RULES['switch_book_base']+count*POINT_RULES['switch_book_increment']
        learned=self.learned()
        switches=[]
        for pair in ((3,4),(7,8)):
            present=learned.intersection(pair)
            aim=set(plan['talent']).intersection(pair)
            if present:
                require(len(aim)==1,'已激活的天赋层仍有未选分支。')
            require(not aim or present,'该层天赋已重置，请重新设置。')
            if present!=aim:
                switches.extend(aim)
        require(all(k in learned for k in plan['talent'] if k not in (3,4,7,8)),'有天赋已重置，请重新设置。')
        s=talents(self.db,self.cid)
        extra=sum(cfg()['SwitchConfig'][min(4,s['switches']+i)]['NeedFund'] for i in range(len(switches)))
        equip=self.equipment()[0][plan['equip']-1] if plan['equip'] else {}
        fabao=artifacts.data(self.db,self.cid)[1].get(plan['fabao'],[])
        return dict(plan=plan, books=books, cash=LOCAL_RULE['cash']+extra, vim=LOCAL_RULE['vim'], switches=switches,
                    allocation=allocations[target-1], point_signature=self.hero.signature(self.db),
                    levels=s['levels'],equipment=equip,artifacts=fabao)

    def switch(self,index,*,execute):
        from native946_role_battle import current_vim
        from native946_role_growth import receive as apply_talent
        from native946_role_society import receive_baby
        now=int(time())
        require(now>=self.book['last']+LOCAL_RULE['cooldown'],'战斗方案切换冷却为5秒。')
        quote=self.costs(index)
        if not execute:
            self.game.battle_plan_quote=(index,now+120,quote)
            return packet(5192,['number']*5,[index,45671,quote['books'],quote['vim'],quote['cash']])
        pending=getattr(self.game,'battle_plan_quote',None)
        require(pending and pending[0]==index and now<=pending[1] and pending[2]==quote,'方案或消耗已变更，请重新预览。')
        energy=state(self.db,self.cid,'tianji')
        remaining=current_vim(energy,now)-quote['vim']
        require(remaining>=0,'本服战斗方案切换需要100精力。')
        before=self.game.progression._snapshot(self.db)
        pay(self.db,self.cid,fund=LOCAL_RULE['cash'])
        plan=quote['plan']
        if quote['books']:
            self.hero.quote_switch()
            self.hero.switch(combined_equipment=bool(plan['equip']))
        for branch in quote['switches']:
            apply_talent(self.game,self.db,5022,(5,branch))
        if plan['equip']:
            self.equip.apply(plan['equip'])
            self.equip.apply(plan['equip'],True)
        if plan['fabao']:
            artifacts.receive(self.game,self.db,4395,[plan['fabao']])
        missing=plan['summon'] and plan['summon'] not in self.pet_rows()
        if plan['summon'] and not missing:
            self.game.summons.status(plan['summon'],1)
        if plan['baby']:
            receive_baby(self.game,self.db,3087,[plan['baby'],plan['status']])
        energy.update(vim=remaining,vim_at=now)
        save(self.db,self.cid,'tianji',energy)
        after=self.game.progression._snapshot(self.db)
        self.db.execute('UPDATE progression SET hp=?,mp=? WHERE character_id=?',
                        (min(before['hp'],after['hpmax']),min(before['mp'],after['mpmax']),self.cid))
        self.book.update(active=index,last=now)
        remember(self.db,self.cid,self.book)
        self.game.battle_plan_quote=None
        message='已应用'+plan['name']+('。首发守护当前不在可出战列表。' if missing else '。')
        panel=self.show(index)
        return self.game.defer_packets(lambda:(*self.game.sync_progression(),panel,text_notice(message)))


def receive(game,mid,reader):
    with game.progression.transaction() as db:
        owner=BattlePlans(game,db)
        first=reader.integer()
        if mid==5195:
            raw=reader.string().decode('gb18030')
            reader.finish()
            return owner.store(number(first,1,3,'方案编号'),raw)
        index=reader.integer()
        reader.finish()
        return owner.panel(number(first,1,10,'操作'),number(index,1,3,'方案编号'))


def shortcut(game,icon):
    with game.progression.transaction() as db:
        index=icon_slot(db,game.progression.cid,icon)
        require(index,'这个图标尚未绑定本人的战斗方案。')
        return BattlePlans(game,db).panel(8,index)
