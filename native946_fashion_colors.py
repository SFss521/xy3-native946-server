"""946 garment palettes and recoverable materials tracked per fashion item."""
from collections import Counter
import json
from pathlib import Path

from native946_codec import packet,text_notice

DATA=json.loads(Path(__file__).with_name('native946_garment_palettes.json').read_text('utf8'))
PAL=DATA['palettes']
PIGMENT=46213
PARTS=('GARMENT_HEAD','GARMENT_CLOTHES','GARMENT_SHOULDER')


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_fashion_colors(
        item INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        selected INTEGER NOT NULL DEFAULT 0,unlocked TEXT NOT NULL DEFAULT '[]',spent TEXT NOT NULL DEFAULT '{}')""")


def ledger(db,cid,iid):
    from native946_fashion_refinement import level,FEATHERS,ITEMS
    from native946_refinement import state
    row=db.execute('SELECT * FROM native_fashion_colors WHERE item=?',(iid,)).fetchone()
    if row:return row['selected'],json.loads(row['unlocked']),Counter({int(k):v for k,v in json.loads(row['spent']).items()})
    old=Counter()
    kind=db.execute('SELECT type FROM inventory WHERE id=? AND character_id=?',(iid,cid)).fetchone()
    if kind and str(kind[0]) in ITEMS:
        grade=level(db,cid,iid)
        if grade:old[46207]=grade*(grade+1)//2
        traits=state(db,cid,iid)['traits']
        if traits and all(isinstance(r,list) and len(r)>2 and r[2] in (1,2,3) for r in traits):
            old[FEATHERS[max(r[2] for r in traits)-1]]=1
    return 0,[],old


def save(db,iid,selected,unlocked,spent):
    db.execute('INSERT INTO native_fashion_colors(item,selected,unlocked,spent) VALUES(?,?,?,?) ON CONFLICT(item) DO UPDATE SET selected=excluded.selected,unlocked=excluded.unlocked,spent=excluded.spent',
               (iid,selected,json.dumps(unlocked),json.dumps(spent)))


def invest(db,cid,iid,materials):
    choice,unlocked,spent=ledger(db,cid,iid)
    spent.update(materials)
    save(db,iid,choice,unlocked,spent)


def palette(kind,role,sex):
    from native946_cosmetics import DATA as cosmetics
    meta=cosmetics['wearables'].get(str(kind),{})
    if meta.get('kind') not in PARTS or meta.get('sex',0) not in (0,sex):return []
    return PAL.get(str(meta['value']),{}).get(str(role),[])


def dye_item(game,db,iid):
    from native946_refinement import Refinement
    item=Refinement(game).item(db,iid,appearance=True,worn_cosmetic=True)
    variants=palette(item['type'],game.character['role_id'],game.character['sex'])
    if len(variants)<2 or item['expires']>0:raise ValueError('请选择适合本角色、具有原版色表的永久霓裳。')
    return item,variants


def choices(game,db):
    from native946_mall_bags import pages
    from native946_cosmetics import PAGES,WEAR_PAGE
    c=game.character;cid=game.progression.cid;allowed=(*pages(db,cid),*PAGES,WEAR_PAGE)
    rows=db.execute('SELECT i.id,i.type,i.page FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id WHERE i.character_id=? AND coalesce(e.expires,0)<=0 ORDER BY (i.page=?) DESC,i.page,i.slot',(cid,WEAR_PAGE))
    return [r for r in rows if r['page'] in allowed and palette(r['type'],c['role_id'],c['sex'])]


def color_name(i):return '原色' if i==0 else '幻彩'+str(i)


def detail(db,cid,iid,variants):
    current,unlocked,_=ledger(db,cid,iid)
    return packet(2505,['number','number',('array','fashion_dye_info')],[iid,current if current in variants else variants[0],
        [dict(is_open=int(not i or col in unlocked),dye_id=col,item_type=PIGMENT,item_amount=int(i>0),dye_name=color_name(i)) for i,col in enumerate(variants)]])


def change(game,iid,color,op):
    from native946_cosmetics import Cosmetics
    from native946_refinement import Refinement
    p=game.progression
    with p.transaction() as db:
        _,variants=dye_item(game,db,iid)
        if color not in variants or op not in (1,2):raise ValueError('这件霓裳没有所选幻彩方案。')
        current,unlocked,spent=ledger(db,p.cid,iid)
        if op==1:
            if color==variants[0] or color in unlocked:raise ValueError('此配色已经开启，无需再付材料。')
            Refinement(game).take(db,PIGMENT,1);spent[PIGMENT]+=1;unlocked.append(color)
        elif color!=variants[0] and color not in unlocked:raise ValueError('请先以幻彩宝匣开启此色。')
        selected=color if op==2 else current
        save(db,iid,selected,unlocked,spent)
        f=detail(db,p.cid,iid,variants)
        return game.defer_packets(lambda:(f,*p.item_packets(),*Cosmetics(game).visual_packets(),text_notice('幻彩配色已开启。' if op==1 else '已选用霓裳配色。')))


def split(game,iid,commit):
    from native946_fashion_refinement import FashionRefinement,ITEMS,UPGRADES,PARTS as physical_parts
    from native946_fashion_compose import VOUCHERS
    from native946_inventory_features import give
    from native946_cosmetics import PAGES
    from native946_mall_bags import pages
    from native946_refinement import state
    p=game.progression
    with p.transaction(write=commit) as db:
        item=FashionRefinement(game).owned(db,iid)
        if item['page'] not in (*PAGES,*pages(db,p.cid)) or item['expires']>0:raise ValueError('请先把永久时装脱下放入背包或异宝匣。')
        if state(db,p.cid,iid)['pending']:raise ValueError('请先确认雕饰结果。')
        _,_,spent=ledger(db,p.cid,iid)
        k=str(item['type'])
        voucher=VOUCHERS[int(k in UPGRADES)][physical_parts.index(ITEMS[k]['slot'])]
        awards={voucher:1,**{key:max(1,num*4//5) for key,num in spent.items() if num>0}}
        sig=(iid,tuple(sorted(awards.items())))
        if not commit:
            game._fashion_split_quote=sig
            return packet(2502,['number',('array','number'),('array','number')],[iid,list(awards),list(awards.values())])
        if getattr(game,'_fashion_split_quote',None)!=sig:raise ValueError('请先预览当前时装的分解所得。')
        db.execute('DELETE FROM inventory WHERE character_id=? AND id=?',(p.cid,iid))
        for kind,num in awards.items():give(db,p,kind,num,bound=True)
        game._fashion_split_quote=None
        return game.defer_packets(lambda:(*p.item_packets(),FashionRefinement(game).items(),text_notice('时装已分解，所列材料已绑定发放。')))


def receive(game,mid,r):
    from native946_cosmetics import DATA as cosmetics
    if game.battle:raise ValueError('请在战斗结束后操作时装。')
    iid=r.integer() if mid!=2515 else None
    if mid==2514:
        color=r.integer();op=r.take(1)[0];r.finish()
        return change(game,iid,color,op)
    r.finish()
    if mid in (2512,2513):return split(game,iid,mid==2512)
    p=game.progression
    with p.transaction(write=False) as db:
        if mid==2516:
            _,variants=dye_item(game,db,iid)
            return detail(db,p.cid,iid,variants)
        groups=[[],[],[]]
        for item in choices(game,db):
            index=PARTS.index(cosmetics['wearables'][str(item['type'])]['kind'])
            if len(groups[index])<255:groups[index].append(item['id'])
        return packet(2504,[('array','number')]*3,groups)


def npc(game,nid,action):
    from native946_npc_services import NpcServices
    from native946_cosmetics import DATA as cosmetics
    from native946_refinement import debit
    from native946_inventory_features import give
    p=game.progression
    menus=NpcServices(game);menus.validate(nid)
    if game.battle:raise ValueError('请先离开战斗。')
    op=action['op']
    def option(label,op,**kw):return label,dict(kind='cosmetic',op=op,**kw)
    if op=='palette_dis':return packet(2503,[],[])
    if op=='palette_buy':
        with p.transaction() as db:
            debit(db,p.cid,10000);give(db,p,PIGMENT,1,bound=True)
        game.dialog_open=False
        return game.defer_packets(lambda:(*p.item_packets(),*p.attribute_packets(),text_notice('已购买绑定幻彩宝匣。')))
    if op=='palette_apply':return change(game,action['iid'],action['color'],action['mode'])
    with p.transaction(write=False) as db:
        if op=='palette_list':
            rows=choices(game,db);page=action.get('page',0)
            opts=[option(cosmetics['items'][str(i['type'])]['name']+' #'+str(i['id']),'palette_item',iid=i['id']) for i in rows[page*8:page*8+8]]
            if page:opts.append(option('上一页','palette_list',page=page-1))
            if len(rows)>(page+1)*8:opts.append(option('下一页','palette_list',page=page+1))
            opts.append(option('购买幻彩宝匣（一万两）','palette_buy'))
            return menus._menu(nid,'永久霓裳可按原版色表开启幻彩。每种颜色耗一匣，已开启的配色可免费切换。',opts)
        iid=action['iid'];_,variants=dye_item(game,db,iid)
        _,unlocked,_=ledger(db,p.cid,iid);opts=[]
        for i,col in enumerate(variants):
            opened=not i or col in unlocked
            opts.append(option(('穿戴' if opened else '开启')+color_name(i),'palette_apply',iid=iid,color=col,mode=2 if opened else 1))
        return menus._menu(nid,'请选择配色，开启后可随时换回原色。',opts)
