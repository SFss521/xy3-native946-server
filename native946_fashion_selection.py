"""Owned 946 outfit preview choices and daily login selection."""
from secrets import choice
from time import time
from native946_codec import packet
from native946_cosmetics import Cosmetics, DATA, PAGES, WEAR_PAGE
from native946_mall_bags import pages
from native946_role_systems import day, save, state

SYSTEM = 'fashion_show_selection'
REQUESTS = {4621,4622}
SLOTS = {meta['slot'] for key,meta in DATA['wearables'].items() if key in DATA['goods']}


def available(game,db,index):
    p=game.progression
    allowed={*PAGES,WEAR_PAGE,*pages(db,p.cid)}
    matches={}
    for row in db.execute('''SELECT i.id,i.type,i.page FROM inventory i LEFT JOIN cosmetic_expiry e ON e.item_id=i.id
                    WHERE i.character_id=? AND (coalesce(e.expires,0)<=0 OR e.expires>?) ORDER BY i.id''',(p.cid,int(time()))):
        kind=str(row['type'])
        meta=DATA['wearables'].get(kind)
        if (row['page'] in allowed and kind in DATA['goods'] and meta and meta['slot']==index
                and meta.get('sex',game.character['sex'])==game.character['sex']):
            if row['type'] not in matches or row['page']==WEAR_PAGE:
                matches[row['type']]=row['id']
    return matches


def receive(game,mid,r):
    index=r.integer()
    if index not in SLOTS:
        raise ValueError('本服尚无该位置的可穿戴时装资料。')
    p=game.progression
    with p.transaction(write=mid==4621) as db:
        cfg=state(db,p.cid,SYSTEM)
        if mid==4621:
            random=r.integer()
            types=[r.integer() for _ in range(r.take(1)[0])]
            r.finish()
            if (random not in (0,1) or bool(types)!=bool(random) or len(set(types))!=len(types)
                    or not set(types)<=available(game,db,index).keys()):
                raise ValueError('请选择本人持有且适合此位置的有效时装。')
            cfg[str(index)]=types
            cfg.setdefault('last_day',day())
            save(db,p.cid,SYSTEM,cfg)
            # The original settings panel closes itself. 4620 is its OPEN callback.
            return None
        r.finish()
        owned=available(game,db,index)
        types=[i for i in cfg.get(str(index),[]) if i in owned]
        return packet(4620,['number','number',('array','number')],[index,int(bool(types)),types])


def on_login(game):
    p=game.progression
    current_day=day()
    with p.transaction(write=False) as db:
        cfg=state(db,p.cid,SYSTEM)
    if not cfg or cfg.get('last_day')==current_day:
        return
    with p.transaction() as db:
        cfg=state(db,p.cid,SYSTEM)
        if cfg.get('last_day')==current_day:
            return
        for index in sorted(SLOTS):
            types=cfg.get(str(index),[])
            if not types:
                continue
            owned=available(game,db,index)
            options=[owned[i] for i in types if i in owned]
            if not options:
                continue
            db.execute('SAVEPOINT daily_fashion_item')
            try:
                Cosmetics(game).move(choice(options),WEAR_PAGE,index)
            except ValueError:
                db.execute('ROLLBACK TO daily_fashion_item')
            finally:
                db.execute('RELEASE daily_fashion_item')
        cfg['last_day']=current_day
        save(db,p.cid,SYSTEM,cfg)
