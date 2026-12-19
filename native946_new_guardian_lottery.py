"""The new-server guardian draw has its own pool, point account and seven 946 requests."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from time import monotonic,time
from types import SimpleNamespace

from native946_codec import packet,text_notice
from native946_guardian_lottery import GuardianLottery,lua,today

ICON=97
REQUESTS=set(range(3888,3895))
WRITES={3888,3889,3891,3892}
DATA=json.loads(Path(__file__).with_name('native946_new_guardian_lottery_data.json').read_text('utf8'))
NATIVE=DATA['native']
SCORES={int(k):v for k,v in NATIVE['SummonScoreLevel'].items()}
START=int(datetime(2026,12,1,tzinfo=timezone(timedelta(hours=8))).timestamp())
END=START+12*86400
POLICY=dict(season='realm-new-guardian-20261201',start_time=START,end_time=END,pity=400,
            rarity_denominator=10000,rarity_weights=dict(gold=30,purple=1000),flash_conversion_denominator=10000,
            flash_conversion_weight=2000,guaranteed_item=45476)

def active(now=None):
    return START<=(int(time()) if now is None else now)<END


class NewGuardianLottery(GuardianLottery):
    season=POLICY['season']
    config=NATIVE['LotteryConfig']
    policy=POLICY
    scores=SCORES
    rarity={n:sorted(k for k,row in SCORES.items() if row['Level']==n) for n in range(1,5)}
    draw_pools={i:(i,pool) for i,pool in enumerate(NATIVE['SummonPool'],1)}
    shop_rules={int(k):v for k,v in NATIVE['ScoreShop'].items()}
    bag_panel='dlg_new_server_summon_lottery_bag'
    card_use_id=3883
    draw_id=3882
    keep_flash_cards=True

    def __init__(self,game):
        super().__init__(game)
        self.session=getattr(game,'_new_server_guardian_lottery',None)
        if self.session is None:
            self.session=game._new_server_guardian_lottery=SimpleNamespace()

    def grant(self,db,kind,amount,*,bound=False):
        from native946_inventory_features import give
        before=dict(db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=?',(self.p.cid,kind)))
        give(db,self.p,kind,amount,bound=bound)
        return [iid for iid,n in db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=?',(self.p.cid,kind)) if before.get(iid)!=n]

    def grant_draw_items(self,db,amount):
        return self.grant(db,self.policy['guaranteed_item'],25*amount)

    def grant_shop_items(self,db,kind,amount):
        return self.grant(db,kind,amount,bound=bool(self.shop_rules[kind]['NoTrade']))

    def panel(self,*,announce=False):
        self._ready()
        with self.p.transaction(write=False) as db:
            state=self._state(db)
            stock=self._stock(db)
        frame=packet(3886,['number','number','number','string'],[int(state['first_day']!=today()),
                     state['pity'],START,lua({k:stock.get(k,0) for k in self.rarity[1]})])
        if not announce:return (frame,)
        from native946_cosmetics import Cosmetics
        self.session.guardian_lottery_panel_until=monotonic()+900
        return (*Cosmetics(self.g).currency_packets(),frame,text_notice('新服守护天缘：本服12月1日至12日开放抽取。每日首抽100玉帛，单抽200，十连2000。每抽另得25个殇玉之灵。'))

    def draw(self,amount,pool,first):
        if not active():raise ValueError('本期新服守护天缘抽奖已结束，已有卡牌和积分仍可使用。')
        return super().draw(amount,pool,first)

    def bag(self):
        self._ready()
        with self.p.transaction(write=False) as db:
            cards=self._cards(db)
            state=self._state(db)
        self.session.guardian_lottery_bag=dict(types=tuple(v['type'] for v in cards),until=monotonic()+300,used=False)
        return packet(3885,['string','number'],[lua(cards),state['score']])

    def shop(self):
        self._ready()
        with self.p.transaction(write=False) as db:
            state=self._state(db)
            personal=self._shop_counts(db,self.p.cid)
        self.session.guardian_lottery_shop_until=monotonic()+300
        return packet(3884,['number','string'],[state['score'],lua(personal)])

    def receive(self,mid,reader):
        if mid==3894:
            reader.finish()
            return packet(3887,['number'],[END])
        if mid in (3890,3893):
            reader.finish()
            return self.shop() if mid==3890 else self.bag()
        if mid==3888:
            values=[reader.integer() for _ in range(3)]
            reader.finish()
            return self.draw(*values)
        if mid==3889:
            kind,count=reader.integer(),reader.integer()
            reader.finish()
            return self.buy(kind,count)
        if mid==3891:
            index=reader.integer()
            reader.finish()
            return self.redeem(index)
        raw=reader.string().decode('gb18030')
        reader.finish()
        return self.decompose(raw)
