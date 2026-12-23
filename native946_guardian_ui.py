"""Owned guardian UI queries and labels, using the native 946 consumers."""
import json,re
from pathlib import Path
from native946_codec import packet
from native946_guardian_jade import REQUESTS as CULTIVATION_REQUESTS
REFERENCE_WIRE_VERSION=19

DATA=json.loads(Path(__file__).with_name('native946_guardian_ui_data.json').read_text('utf8'))
PENDING={int(k):v for k,v in DATA['pending'].items() if int(k) not in CULTIVATION_REQUESTS}
DETAIL_REQUESTS={3148,3149,3150}
WRITES={4600,2794,3960,4499,4500,4502}
REQUESTS={727,728,4599,4602,759,4260,3024,3305,3401,4501,*WRITES,*PENDING}
DEFAULT_TAGS={1:{1:'物理',2:'法术',3:'高速',4:'血辅'},2:{},3:{}}


def schema(db):
    from native946_sixiang import schema as sixiang_schema
    sixiang_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_mark_names (
      character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
      category INTEGER NOT NULL CHECK(category IN (2,3)),slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 12),
      name TEXT NOT NULL,PRIMARY KEY(character_id,category,slot),UNIQUE(character_id,category,name))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_guardian_marks (
      summon_id INTEGER PRIMARY KEY REFERENCES summons(id) ON DELETE CASCADE,marks TEXT NOT NULL)''')


def tag_names(db,cid):
    result={k:dict(v) for k,v in DEFAULT_TAGS.items()}
    for r in db.execute('SELECT category,slot,name FROM native_guardian_mark_names WHERE character_id=?',(cid,)):
        result[r['category']][r['slot']]=r['name']
    return result


def marks(db,sid):
    row=db.execute('SELECT marks FROM native_guardian_marks WHERE summon_id=?',(sid,)).fetchone()
    return json.loads(row[0]) if row else ['','','']


def parse_marks(text):
    """Only three indexed or sequential Chinese label literals; never Lua code."""
    if isinstance(text,str):text=text.encode('gb18030')
    if not isinstance(text,bytes) or len(text)>512 or not text.strip().startswith(b'{') or not text.strip().endswith(b'}'):
        raise ValueError('守护标签格式无效。')
    body=text.strip()[1:-1];at=0;result=['','',''];used=set();implicit=1
    pattern=re.compile(rb'''\s*(?:\[\s*([1-3])\s*\]\s*=\s*)?(["'])''')
    while at<len(body) and body[at:].strip():
        match=pattern.match(body,at)
        if not match:raise ValueError('守护标签只接受原生标签文本。')
        index=int(match[1]) if match[1] else implicit
        if not match[1]:implicit+=1
        if index not in (1,2,3) or index in used:raise ValueError('守护标签类别重复或越界。')
        quote=match[2][0];at=match.end();value=bytearray()
        while at<len(body) and body[at]!=quote:
            char=body[at];at+=1
            if char==92:
                if at>=len(body):raise ValueError('守护标签转义不完整。')
                if 48<=body[at]<=57:
                    end=at
                    while end<len(body) and end-at<3 and 48<=body[end]<=57:end+=1
                    char=int(body[at:end]);at=end
                    if char>255:raise ValueError('守护标签转义越界。')
                elif body[at] in (34,39,92):char=body[at];at+=1
                else:raise ValueError('守护标签转义无效。')
            value.append(char)
        if at>=len(body):raise ValueError('守护标签引号不完整。')
        at+=1
        try:label=value.decode('gb18030')
        except UnicodeDecodeError:raise ValueError('守护标签编码无效。') from None
        if not re.fullmatch(r'[\u4e00-\u9fff]{0,2}',label):raise ValueError('标签仅支持一至两个汉字。')
        used.add(index);result[index-1]=label
        while at<len(body) and body[at:at+1].isspace():at+=1
        if at<len(body):
            if body[at] not in (44,59):raise ValueError('守护标签分隔符无效。')
            at+=1
    return result


def label_table_wire(value):
    # Lua 5.1 parses bytes. A GB18030 trail byte can itself be a backslash;
    # decimal byte escapes also cover these labels without changing their text.
    if isinstance(value,str):return '"'+''.join('\\'+f'{b:03d}' for b in value.encode('gb18030'))+'"'
    return '{'+','.join('['+str(k)+']='+label_table_wire(v) for k,v in value.items())+'}'


def mark_wire(values):
    return label_table_wire({i+1:v for i,v in enumerate(values) if v})


def carry_label(rank):
    rebirth,level=divmod(rank,1000)
    return (str(rebirth)+'转' if rebirth else '')+str(level)+'级'


class GuardianUI:
    def __init__(self,game):self.g=game;self.p=game.progression;self.s=game.summons

    def tags_packet(self):
        with self.p.transaction(write=False) as db:values=tag_names(db,self.p.cid)
        return packet(4498,['string'],[label_table_wire(values)])

    def foreign_view(self,sid):
        """世界/聊天里点 `s<id>` 链接：允许只读查看其他角色的守护（727→684）。

        客户端点击守护链接统一发 s_get_all_summon_info(727, summon_id)。
        之前无论查看谁都走 self.s.get(sid) 的归属校验，只有自己的守护能打开，
        别人点击会收到“守护不属于当前角色。”。这里找到归属角色并用它的
        Progression/Summons 计算同一份 684 档案；统计、装备、化境、内丹、
        技能都以归属角色为准，不修改任何数据。
        """
        from native946_guardian_chamber import AVAILABLE
        with self.p.transaction(write=False) as db:
            row=db.execute('SELECT character_id FROM summons WHERE id=? AND '+AVAILABLE,(sid,)).fetchone()
        if row is None or int(row[0])==self.p.cid:return None
        from native946_summons import Summons
        owner=self._owner_progression(int(row[0]))
        view=object.__new__(GuardianUI)
        view.g=self.g;view.p=owner;view.s=Summons(owner)
        return view

    def _owner_progression(self,cid):
        """取得守护归属角色的 Progression（只读查看其他玩家的守护时用）。

        不能从 native946_chat_links 导入：热更列表是在服务端启动时载入的，
        新建模块不在旧进程的重载范围里，导入新加的 helper 会 ImportError，
        客户端只会收到“操作未能执行，请重新选择。”。放在本模块内随热更生效。
        """
        if cid==self.p.cid:return self.p
        service=getattr(self.g,'party_service',None)
        peer=service.online(cid) if service is not None else None
        if peer is not None and getattr(peer,'progression',None) is not None:
            return peer.progression
        with self.p.transaction(write=False) as db:
            row=db.execute('SELECT owner FROM characters WHERE id=?',(cid,)).fetchone()
        if row is None:raise ValueError('守护所属角色不存在。')
        from native946_progression import Progression
        return Progression(self.g.characters.database,row[0],cid)

    def information(self,sid,*,detail=False):
        from native946_growth import species
        s=self.s.get(sid);native=species(s['type']);base=s['base_values']
        data=self.s.info_record(s)
        # This viewing protocol uses 1/10000 growth and 1/100 percent units;
        # c_summon uses 1/1000 for both growth and initial-value ratios.
        data.update(Grow=s['growth']*10,RealGrow=s['growth']*10,HighGrow=s['high_growth'],
            Hp=s['hpmax'],Mp=s['mpmax'],LongguNum=s['longgu'],RecordId=sid,Amity=s['amity'],
            Color1=s['color1'],Color2=s['color2'],Color3=s['color3'],WeaponColor=s['weapon_color'],
            Wildness=int(s['grant_key'].startswith('capture:')))
        for i,(label,field,maximum) in enumerate([('Hp','hp','hp_max'),('Mp','mp','mp_max'),
                                                ('AttAll','attack','att_max'),('DodAll','speed','dod_max')]):
            data['Base'+label]=base[i]*s['initial_'+field+'_adj']//1000
            data['Base'+label+'Max']=base[i]*native[maximum]//1000
            data['Perc'+{'Hp':'Hp','Mp':'Mp','AttAll':'Att','DodAll':'Dod'}[label]+'Adj']=s['initial_'+field+'_adj']*10
        if detail:
            return packet(4259,['number','summon_info'],[sid,data])
        pills=self.s.neidan_records(sid)
        from native946_skillbooks import SkillBooks
        stunts,empty=SkillBooks(self.s).list_state(sid)
        from native946_guardian_equipment import equipped_items
        from native946_guardian_jade import DATA as JADE,equipped_jades,jade_attributes
        from native946_story_comments import table_wire
        with self.p.transaction(write=False) as db:
            data['CanUseSpecialEquip']=int(bool(db.execute(
                'SELECT 1 FROM native_guardian_special_slot WHERE summon_id=?',(sid,)).fetchone()))
            slots={r['item_id']:r['category'] for r in db.execute(
                'SELECT item_id,category FROM native_guardian_equipment WHERE summon_id=?',(sid,))}
            gear=[]
            for item in equipped_items(db,self.p.cid,sid):
                category=slots[item['id']]
                if category.startswith('artifact:'):
                    slot=int(category.partition(':')[2])
                    gear.append(dict(Id=item['id'],Type=item['type'],Grid=11 if slot==5 else slot))
            jades={}
            for jade in equipped_jades(db,sid):
                base,extra,fixed=([dict(key=k,value=v) for k,v in group] for group in jade_attributes(jade))
                skill=jade['skill']
                traits=([dict(key=skill,values=[JADE['SkillAttConfig'][skill-1]['AttValue']*min(5,jade['level'])])]
                        if skill else [])
                jades[jade['slot']]=dict(Level=jade['level'],Base=base,Ext=extra,Fix=fixed,Skill=traits)
        return packet(684,['number','summon_info',('array','neidan_info'),('array','stunt_info'),
            ('array','stunt_pos_empty'),'string','string','string'],[sid,data,pills,stunts,empty,table_wire(gear),table_wire(jades),s.get('mix_pill_str','')])

    def public_information(self,sid,*,rank_owner=None):
        from time import time
        from types import SimpleNamespace
        from native946_guardian_chamber import NOT_RELEASED
        from native946_player_market import OFFLINE_BASE, Stalls
        from native946_player_auction import Auction
        from native946_summons import Summons

        with self.p.transaction(write=False) as db:
            pet=db.execute('SELECT * FROM summons WHERE id=? AND '+NOT_RELEASED,(sid,)).fetchone()
            if not pet:raise ValueError('未查到该守护的可见资料。')
            owner=pet['character_id']
            if rank_owner is not None:
                from native946_rank_profiles import dependent_rows
                if owner!=rank_owner or not any(row[1]==str(sid) and row[4]==owner for row in dependent_rows(db,28)):
                    raise ValueError('该守护未在此角色的本服公开评分榜中。')
            elif owner!=self.p.cid:
                shop=db.execute("""SELECT 1 FROM native_guardian_shop_stock l JOIN native_guardian_shops s ON s.owner=l.owner
                                WHERE l.summon_id=? AND l.owner=? AND s.open=1""",(sid,owner)).fetchone()
                auction=db.execute("""SELECT 1 FROM native_player_auctions WHERE kind=2 AND asset=? AND seller=?
                                      AND state='open' AND end_at>?""",(sid,owner,int(time()))).fetchone()
                if auction and not shop:
                    Auction(self.g).check_access(db)
                if not (shop or auction):
                    stall=db.execute("""SELECT s.until FROM native_stalls s JOIN native_market_holds h ON h.owner=s.cid
                                        WHERE h.venue='stall' AND h.kind=2 AND h.asset=? AND h.owner=?""",(sid,owner)).fetchone()
                    if not stall:raise ValueError('该守护不在公开出售的货架上。')
                    offline=bool(stall[0])
                    Stalls(self.g).target(db,owner+(OFFLINE_BASE if offline else 0),offline)
            # Render the single checked listing through the same owner-scoped calculations
            # as a carried guardian. Shop inventory deliberately stays out of the carry list.
            class ListedGuardian(Summons):
                def _owned(self,db,requested):
                    if requested!=sid:raise ValueError('请选择正在查看的守护。')
                    return dict(pet)
            progression=self.p if owner==self.p.cid else Auction(self.g).owner_progression(db,owner)
            pets=ListedGuardian(progression)
            return GuardianUI(SimpleNamespace(progression=progression,summons=pets)).information(sid)

    def stunt_catalogue(self,sid):
        from native946_guardian_innate import learning_slots
        slots=learning_slots(self.s.get(sid))
        skills=list(dict.fromkeys(skill for choices in slots.values() for skill in choices))
        return packet(720,['number',('array','number')],[sid,skills])

    def feed(self, sid=None, item_id=None):
        from time import time
        from native946_inventory_features import consume
        from native946_mall_bags import pages
        if self.g.battle:
            raise ValueError('请在战斗结束后喂养守护。')
        with self.p.transaction() as db:
            if sid is None:
                pet=self.s.active()
                if not pet:
                    raise ValueError('请先选择参战守护。')
                sid=pet['id']
            pet=self.s._owned(db,sid)
            if pet['honesty']>=100:
                raise ValueError('守护忠诚度已满。')
            opened=pages(db,self.p.cid)
            candidates=db.execute('SELECT i.id,i.page FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
                   'WHERE i.character_id=? AND i.type=6005 AND (? IS NULL OR i.id=?) '
                   'AND (coalesce(e.expires,0)<=0 OR e.expires>?) '
                   "AND NOT EXISTS(SELECT 1 FROM native_object_locks l WHERE l.kind='item' AND l.object_id=i.id) "
                   'AND NOT EXISTS(SELECT 1 FROM native_market_holds h WHERE h.kind=1 AND h.asset=i.id) '
                   'ORDER BY i.page,i.slot',(self.p.cid,item_id,item_id,int(time())))
            iid=next((r['id'] for r in candidates if r['page'] in opened),None)
            if iid is None:
                raise ValueError('可用背包内没有守护口粮，可去长安杂货店找徐娘购买。')
            consume(db,self.p.cid,iid)
            db.execute('UPDATE summons SET honesty=min(100,honesty+5) WHERE id=? AND character_id=?',(sid,self.p.cid))
        self.p._cached_snapshot=None
        return self.g.defer_packets(lambda:(*self.p.item_packets(),*self.s.sync()))

    def receive(self,mid,r):
        if mid in (4599,4600):
            from native946_guardian_storage import receive
            return receive(self.g,mid,r)
        if mid==4602:
            raw=r.string()
            owner=r.integer()
            r.finish()
            if not 1<=len(raw)<=13 or not raw.isdigit() or raw.startswith(b'0'):
                raise ValueError('守护排行编号无效。')
            return self.public_information(int(raw),rank_owner=owner)
        if mid==728:
            sid=r.integer();r.finish()
            return self.public_information(sid)
        if mid==2794:
            kind,op=r.integer(),r.take(1)[0]
            r.finish()
            if (kind,op)!=(6005,1):
                raise ValueError('请选择守护口粮。')
            return self.feed()
        if mid==3960:
            from native946_role_systems import save
            sid,position=r.integer(),r.integer()
            r.finish()
            with self.p.transaction() as db:
                ids=self.s.display_order(db,[s['id'] for s in self.s.snapshot()])
                if sid not in ids or not 1<=position<=len(ids):
                    raise ValueError('请选择携带栏内的守护及有效顺序。')
                ids.remove(sid)
                ids.insert(position-1,sid)
                save(db,self.p.cid,'guardian_list_order',dict(ids=ids))
            # The original control has moved the row before sending this request.
            return None
        if mid in DETAIL_REQUESTS:
            from native946_sixiang import Sixiang
            return Sixiang(self.g).receive(mid,r)
        if mid in PENDING:
            contract=PENDING[mid]
            for name,kind,*array in contract['fields']:
                count=r.take(1)[0] if array else 1
                if count>32:raise ValueError('守护请求的条目过多。')
                for _ in range(count):
                    value=r.integer() if kind=='number' else r.string()
                    if kind=='number' and 'summon' in name.lower() and 'id' in name.lower():self.s.get(value)
            r.finish()
            raise ValueError(contract['label']+'的946原版规则尚未接通，本次未执行，经验、金钱和物品未扣除。')
        if mid==3401:
            r.finish();return packet(3400,['number'],[1])  # Local service permits owned-guardian following.
        if mid==4501:
            r.finish();return self.tags_packet()
        if mid in (4499,4500):
            name=r.string().decode('gb18030') if mid==4499 else ''
            category,slot=r.integer(),r.integer();r.finish()
            if self.g.battle is not None:raise ValueError('战斗中不能编辑守护标签。')
            if category not in (2,3) or not 1<=slot<=12:raise ValueError('原生固定标签不能修改，或标签位置无效。')
            if mid==4499 and not re.fullmatch(r'[\u4e00-\u9fff]{1,2}',name):raise ValueError('标签仅支持一至两个汉字。')
            with self.p.transaction() as db:
                names=tag_names(db,self.p.cid);old=names[category].get(slot,'')
                if name and any(v==name and k!=slot for k,v in names[category].items()):raise ValueError('已有同名标签。')
                if name:db.execute('INSERT INTO native_guardian_mark_names VALUES(?,?,?,?) ON CONFLICT(character_id,category,slot) DO UPDATE SET name=excluded.name',(self.p.cid,category,slot,name))
                else:db.execute('DELETE FROM native_guardian_mark_names WHERE character_id=? AND category=? AND slot=?',(self.p.cid,category,slot))
                if old and old!=name:
                    from native946_guardian_chamber import AVAILABLE
                    for row in db.execute('SELECT m.summon_id,m.marks FROM native_guardian_marks m '
                                          'JOIN summons ON summons.id=m.summon_id WHERE summons.character_id=? AND '
                                          + AVAILABLE, (self.p.cid,)).fetchall():
                        values=json.loads(row['marks'])
                        if values[category-1]==old:
                            values[category-1]=name
                            db.execute('UPDATE native_guardian_marks SET marks=? WHERE summon_id=?',(json.dumps(values,ensure_ascii=False),row['summon_id']))
            return self.g.defer_packets(lambda:(self.tags_packet(),*self.s.sync()))
        sid=r.integer()
        text=r.string() if mid==4502 else None
        r.finish()
        if mid==759:return self.stunt_catalogue(sid)
        if mid==727:
            other=self.foreign_view(sid)
            if other is not None:return other.information(sid)
        self.s.get(sid)
        if mid in (727,4260):return self.information(sid,detail=mid==4260)
        if mid==3024:
            from native946_canjun import progress
            from native946_canjun_roster import wared
            with self.p.transaction(write=False) as db:return wared(db,sid,progress(db,self.p.cid)['stage'])
        if mid==3305:return packet(3304,['number']*5+[('array','number'),'number'],[0,0,0,0,0,[0]*5,sid])
        if mid==4502:
            if self.g.battle is not None:raise ValueError('战斗中不能修改守护标签。')
            values=parse_marks(text)
            with self.p.transaction() as db:
                names=tag_names(db,self.p.cid)
                if any(value and value not in names[i+1].values() for i,value in enumerate(values)):raise ValueError('请选择当前类别中存在的守护标签。')
                if any(values):db.execute('INSERT INTO native_guardian_marks VALUES(?,?) ON CONFLICT(summon_id) DO UPDATE SET marks=excluded.marks',(sid,json.dumps(values,ensure_ascii=False)))
                else:db.execute('DELETE FROM native_guardian_marks WHERE summon_id=?',(sid,))
            return self.g.defer_packets(lambda:self.s.sync())
        raise ValueError('守护界面请求无效。')
