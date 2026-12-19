"""Local single-player multi-guardian training using the stock 946 type-6 battlefield."""
from native946_codec import number,packet
from native946_guardian_magic import skills_packet
from native946_login import MessageReader
from native946_wilderness import ArenaPracticeBattle,numbers,notice


# Local training starts the owner's active guardian and the first eligible reserve.
# Stock WAR_TYPE_SUMMONMIJING falls back to lineup positions 6 through 10.
WAR_TYPE=6
POSITIONS=range(6,11)
RULE=dict(starting_guardians=2, maximum_guardians=5, awards=False)
COMMANDS={1:(2182,1),2:(2181,2),3:(2183,3)}


def payload(*values):
    return MessageReader(b''.join(number(value) for value in values))


class MultiGuardianTraining(ArenaPracticeBattle):
    def __init__(self,game,npc):
        pets=[p for p in game.summons.snapshot() if not p.get('canjun') and p['hp']>0 and p['honesty']>=50]
        if not any(p['fight'] for p in pets):
            raise ValueError('请先设置一只气血充足、忠诚度至少50的首发守护。')
        super().__init__(game,[game],npc)
        self.zone['war_type']=WAR_TYPE
        cid=game.character['id']
        first=self.current_pet(cid)['id']
        reserves=[p for p in pets if p['id']!=first]
        for slot,p in zip(range(7,6+RULE['starting_guardians']),reserves):
            self.add_pet(game,p,slot)
        self.project()

    def own_pets(self,cid):
        return sorted((f for f in self.state['fighters'].values()
                       if f['kind']=='pet' and f['owner']==cid and not f.get('removed')),key=lambda f:f['slot'])

    def affected_pet(self,cid,order):
        if 'slot' not in order:
            return self.current_pet(cid)
        return next((p for p in self.own_pets(cid) if p['slot']==order['slot']),None)

    def pending_actor(self,cid,*,missing=None):
        needed=self.missing_inputs() if missing is None else missing
        return next((i for i in (cid,*(p['id'] for p in self.own_pets(cid))) if i in needed),None)

    def entry(self,game):
        frames=list(super().entry(game))
        cid=game.character['id']
        first=self.current_pet(cid)
        extra=[skills_packet(p) for p in self.own_pets(cid) if not first or p['id']!=first['id']]
        # All fighters are known before the menu opens for the first living unit.
        start=next((i for i,f in enumerate(frames) if f[:3]==bytes((0,2151&255,2151>>8))),len(frames))
        frames[start:start]=extra
        return tuple(frames)

    def entry_notice(self):
        return '本服多守护演练：本人和最多五只守护独立行动。召唤或召还占人物当回合行动；消耗和气血正常结算，演练不发奖励。'

    def pet_order(self,actor,order,local):
        if not order.get('pet_withdraw'):
            return super().pet_order(actor,order,local)
        actor['removed']=True
        first=self.current_pet(actor['owner'])
        local[actor['owner']].append(numbers(4206,first['id'] if first else 0))
        return [numbers(2137,actor['id'])]

    def receive(self,game,mid,reader):
        cid=game.character['id']
        if cid!=self.leader:
            raise ValueError('此演练只允许本角色指挥。')
        if mid==4017:
            group,fid,op,item,target=(reader.integer() for _ in range(5))
            reader.finish()
            if group not in COMMANDS:
                raise ValueError('守护指令类型无效。')
            kind,count=COMMANDS[group]
            args=(op,) if count==1 else (op,target) if count==2 else (op,item,target)
            return super().receive(game,kind,payload(*args),selected_pet=fid)
        if mid==4018:
            op,target,slot=(reader.integer() for _ in range(3))
            reader.finish()
            if slot not in POSITIONS:
                raise ValueError('请选择本方的守护位置。')
            if op==6:
                return super().receive(game,2177,payload(6,target),selected_slot=slot)
            if op==7 and target==-1 and self.affected_pet(cid,dict(slot=slot)):
                return super().receive(game,2178,payload(7),selected_slot=slot)
            raise ValueError('该位置没有可以召还的守护，或召唤指令无效。')
        if mid==2317:
            reader.finish()
            owned=game.summons.snapshot()
            records=[dict(summon_id=p['id'],summon_type=p['type'],summon_name=p['name'],summon_honest=p['honesty']) for p in owned]
            flags=[int(not p.get('canjun') and p['hp']>0 and p['honesty']>=50 and p['id'] not in self.state['used'][cid]) for p in owned]
            return packet(2274,[('array','zq_ctrl_summon'),('array','number'),'number',('array','byte')],
                          [records,[p['id'] for p in self.own_pets(cid)],0,flags])
        if mid in (2181,2182,2183):
            # The stock client uses its ordinary protocol for the current primary guardian.
            pet=self.current_pet(cid)
            if not pet:
                raise ValueError('当前没有首发守护。')
            return super().receive(game,mid,reader,selected_pet=pet['id'])
        return super().receive(game,mid,reader)

    def finish_messages(self,cid,victory):
        return (notice('多守护演练已结束。'),)
