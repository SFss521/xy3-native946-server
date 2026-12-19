"""Stable counter numbers for item and guardian shops and 946 expansion pricing."""
from time import monotonic
from native946_codec import packet

PROSPERITY=100  # local prosperity percentage, displayed to buyers and to shop owners
EXPANSION_CASH=(50*PROSPERITY+99)//100
MAX_PAGES=10  # both venues in Afei Chamber.lua
VENUES={1:('native_afei_shops','native_afei_shop_goods'),2:('native_guardian_shops','native_guardian_shop_stock')}

def schema(db,venue):
    table=VENUES[venue][1]
    if 'counter' not in {c[1] for c in db.execute(f'PRAGMA table_info({table})')}:
        db.execute(f'ALTER TABLE {table} ADD COLUMN counter INTEGER NOT NULL DEFAULT 1')
    db.execute('''CREATE TABLE IF NOT EXISTS native_counter_extra_pages(owner INTEGER NOT NULL,
        venue INTEGER NOT NULL,counter INTEGER NOT NULL CHECK(counter BETWEEN 2 AND 10),
        PRIMARY KEY(owner,venue,counter))''')

def pages(db,owner,venue):
    return [1,*[r[0] for r in db.execute('SELECT counter FROM native_counter_extra_pages WHERE owner=? AND venue=? ORDER BY counter',(owner,venue))]]

def check(db,owner,venue,counter):
    if counter not in pages(db,owner,venue):raise ValueError('请选择店铺目前存在的柜台。')

def stats(values):
    return [dict(counter_id=page,stat=1) for page in values]

def resize(game,mid,r,s):
    owner=r.integer()
    page=r.integer() if mid==1852 else None
    r.finish()
    if game.battle or owner!=game.progression.cid or not s.get('edit_description') or s.get('shop')!=owner or s.get('remote_chamber'):
        raise ValueError('请在章嘉处管理自己的商铺。')
    venue=1 if s.get('item_window')=='owner' else 2
    shops,goods=VENUES[venue]
    with game.progression.transaction() as db:
        balance=db.execute(f'SELECT proceeds FROM {shops} WHERE owner=?',(owner,)).fetchone()
        if balance is None:raise ValueError('该商铺没有开设。')
        current=pages(db,owner,venue)
        if s.get('shown_counters')!=current:raise ValueError('柜台数量已经变更，请刷新柜台。')
        stamp=monotonic()
        if mid==1837:
            if len(current)>=MAX_PAGES:raise ValueError('每间店最多开设十个柜台。')
            if stamp<s.get('expand_again',0):raise ValueError('刚刚已扩张柜台，请核对新的柜台数量。')
            if balance[0]<EXPANSION_CASH:raise ValueError('请先存入足够的运营资金。')
            page=next(i for i in range(2,MAX_PAGES+1) if i not in current)
            db.execute(f'UPDATE {shops} SET proceeds=proceeds-? WHERE owner=?',(EXPANSION_CASH,owner))
            db.execute('INSERT INTO native_counter_extra_pages VALUES(?,?,?)',(owner,venue,page))
            s['expand_again']=stamp+2
        else:
            if page==1 or page not in current:raise ValueError('保留首个柜台，只可削减已开设的附加柜台。')
            if db.execute(f'SELECT 1 FROM {goods} WHERE owner=? AND counter=? LIMIT 1',(owner,page)).fetchone():
                raise ValueError('请先取回或售完这个柜台的货品。')
            db.execute('DELETE FROM native_counter_extra_pages WHERE owner=? AND venue=? AND counter=?',(owner,venue,page))
        s['shown_counters']=None
        s['quotes']={}
        s['counter_page']=1
        current=pages(db,owner,venue)
        funds=db.execute(f'SELECT proceeds FROM {shops} WHERE owner=?',(owner,)).fetchone()[0]
        return packet(1806,['number',('array','counter_stat')],[owner,stats(current)]),packet(1803,['number','number'],[owner,funds])
