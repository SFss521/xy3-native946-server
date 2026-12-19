"""Realm-owned 946 replay hall for operator-published recordings."""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from time import time
import re
import sys

from native946_codec import packet
from native946_storage import transaction
from native946_story_comments import table_wire

REQUESTS = {626,627,4114,4115,4116,4117}
CLASSIC_TYPES=('精彩录象','PK录像','联赛录象','情感录像','其它录像')
CLASSIC_NPC=(2002,8268)
WRITES = {4116,4117}
TYPES = set(range(101,108)) | set(range(203,206)) | set(range(303,306)) | set(range(401,411)) | set(range(501,504))
FILE_LIMIT = 2*1024*1024
PATH = re.compile(r'/local/replays/([0-9a-f]{64})\.(dat|wrec)')


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_public_replays (
        id INTEGER PRIMARY KEY AUTOINCREMENT, digest TEXT NOT NULL UNIQUE, seed TEXT NOT NULL, content BLOB NOT NULL,
        owner INTEGER NOT NULL REFERENCES characters(id), kind INTEGER NOT NULL, attacker TEXT NOT NULL,
        target TEXT NOT NULL, won INTEGER NOT NULL, bouts INTEGER NOT NULL, span INTEGER NOT NULL,
        birth INTEGER NOT NULL, recommended INTEGER NOT NULL DEFAULT 0, clicks INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_classic_recordings(
        replay INTEGER PRIMARY KEY REFERENCES native_public_replays(id) ON DELETE CASCADE,
        category TEXT NOT NULL,title TEXT NOT NULL,original BLOB)''')
    from native946_lua_values import table
    for row in db.execute('SELECT r.id,r.attacker,r.target FROM native_public_replays r LEFT JOIN native_classic_recordings c ON c.replay=r.id WHERE c.replay IS NULL'):
        title=table(row[1])['Name']+' 对阵 '+table(row[2])['Name']
        db.execute('INSERT INTO native_classic_recordings VALUES(?,?,?,NULL)',(row[0],CLASSIC_TYPES[-1],title))
    db.execute('''CREATE INDEX IF NOT EXISTS native_replay_type ON native_public_replays(kind,birth)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_replay_stars (
        viewer INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        replay INTEGER NOT NULL REFERENCES native_public_replays(id) ON DELETE CASCADE, PRIMARY KEY(viewer,replay))''')


def publish(db, path, owner, kind, target_name, won, span, *, recommended=False,classic_type=None,classic_name=None):
    """Offline operator entry point for a trusted 946 recording. No network uploads."""
    from Crypto.Cipher import ARC4
    from native946_lua_values import table
    from native946_mall_portraits import current
    if kind not in TYPES or won not in (0,1) or not 0 <= span < 86400:
        raise ValueError('录像类别、胜负或时长无效。')
    if not 1 <= len(target_name.encode('gb18030')) <= 64 or not target_name.isprintable():
        raise ValueError('录像对手名称无效。')
    if classic_type is not None and classic_type not in CLASSIC_TYPES[1:]:
        raise ValueError('请选择原生录像分类。')
    if classic_name is not None and (not 1<=len(classic_name.encode('gb18030'))<=80 or not classic_name.isprintable() or '#' in classic_name):
        raise ValueError('录像标题须为1至80字节普通文字。')
    if not 10 < path.stat().st_size <= FILE_LIMIT:
        raise ValueError('录像大小超出范围。')
    data = path.read_bytes()
    if not re.fullmatch(rb'[0-9a-fA-F]{10}',data[:10]) or not 1 <= int(data[:8],16) <= FILE_LIMIT:
        raise ValueError('无法识别946录像。')
    size, key = int(data[:8],16), int(data[8:10],16)
    plain = compression().decompress(bytes(c ^ key for c in data[10:]),size)
    if len(plain) != size:
        raise ValueError('录像解压长度不符。')
    source = plain.decode('gb18030').strip()
    record = table(source, limit=FILE_LIMIT, nodes=100000,max_depth=24)
    events = record.get('commands')
    if (record.get('version') != 946 or type(record.get('scene_id')) != int or
        type(record.get('total_count')) != int or not 1 <= record['total_count'] <= 10000 or
        not isinstance(events,dict) or set(events) != set(range(1,len(events)+1)) or
        not events or not all(isinstance(e,dict) and isinstance(e.get('name'),str) and
                              re.fullmatch(r'do_[a-z0-9_]+',e['name']) for e in events.values()) or
        events[1]['name'] != 'do_war_start'):
        raise ValueError('不是支持的946战斗录像。')
    cid = db.execute('SELECT name,role_id FROM characters WHERE id=?',(owner,)).fetchone()
    if not cid:
        raise ValueError('未找到录像所属角色。')
    digest = sha256(plain).hexdigest()
    prior = db.execute('SELECT id,owner FROM native_public_replays WHERE digest=?',(digest,)).fetchone()
    title=classic_name or (cid['name']+' 对阵 '+target_name)
    if prior:
        if prior[1]!=owner and (classic_type or classic_name):raise ValueError('录像已由另一发布者收录。')
        db.execute('INSERT INTO native_classic_recordings VALUES(?,?,?,?) ON CONFLICT(replay) DO UPDATE SET original=coalesce(original,excluded.original)',
                   (prior[0],classic_type or CLASSIC_TYPES[-1],title,data))
        if classic_type or classic_name:
            db.execute('UPDATE native_classic_recordings SET category=coalesce(?,category),title=coalesce(?,title) WHERE replay=?',
                       (classic_type,classic_name,prior[0]))
        return prior[0]
    if db.execute('SELECT count(*) FROM native_public_replays WHERE owner=?',(owner,)).fetchone()[0] >= 100:
        raise ValueError('本人收录录像已达100条。')
    # Native downloader skips one byte after @, then decrypts the literal table.
    seed = token_hex(16)
    literal = table_wire(record).encode('ascii')
    content = b'WREC@\n'+ARC4.new(seed.encode('ascii')).encrypt(literal)
    attacker = table_wire(dict(Name=cid['name'],Icon=current(db,owner,cid['role_id']) or cid['role_id'],ServerName='本服'))
    target = table_wire(dict(Name=target_name,Icon=0,ServerName='本服'))
    rid=db.execute('INSERT INTO native_public_replays(digest,seed,content,owner,kind,attacker,target,won,bouts,span,birth,recommended) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(digest,seed,content,owner,kind,attacker,target,won,
                      record['total_count'],span,int(time()),int(recommended))).lastrowid
    db.execute('INSERT INTO native_classic_recordings VALUES(?,?,?,?)',(rid,classic_type or CLASSIC_TYPES[-1],title,data))
    return rid

def compression():
    if 'lzokay' in sys.modules:return sys.modules['lzokay']
    sys.path.insert(0,str(Path(__file__).parent/'.deps'))
    try:
        import lzokay
        return lzokay
    finally:sys.path.pop(0)


class ReplayRoutes(dict):
    def __init__(self, existing, database):
        super().__init__(existing)
        self.database = database

    def get(self, path, default=None):
        match = PATH.fullmatch(path)
        if not match:
            return super().get(path,default)
        with transaction(self.database) as db:
            if match[2]=='dat':
                row=db.execute('SELECT content FROM native_public_replays WHERE digest=?',(match[1],)).fetchone()
                return ('application/octet-stream',row[0]) if row else default
            row=db.execute('SELECT c.original,r.seed,r.content FROM native_public_replays r LEFT JOIN native_classic_recordings c ON c.replay=r.id WHERE r.digest=?',(match[1],)).fetchone()
        if not row:return default
        content=row[0]
        if content is None:
            # Pre-classic catalog rows retain the validated native table encrypted for the newer viewer.
            from Crypto.Cipher import ARC4
            source=b'return '+ARC4.new(row[1].encode('ascii')).decrypt(row[2][6:])
            content=('%08x00'%len(source)).encode('ascii')+compression().compress(source)
        return 'application/octet-stream',content


def http_base(game):
    # In-process upgrade for the already running loopback HTTP listener.
    for name in ('__main__','server'):
        module = sys.modules.get(name)
        handler = getattr(module,'UpdateHandler',None)
        if handler is not None and getattr(module,'BASE_URL',None):
            if not isinstance(handler.routes,ReplayRoutes) or handler.routes.database != game.characters.database:
                handler.routes = ReplayRoutes(handler.routes,game.characters.database)
            return module.BASE_URL
    raise ValueError('本服录像下载服务未启动。')


def classic_rows(game,db,category,term,page,*,home=False):
    from datetime import datetime
    from native946_server_benefits import TZ
    condition='r.recommended=1' if category==CLASSIC_TYPES[0] else 'c.category=?'
    params=[] if category==CLASSIC_TYPES[0] else [category]
    if term:
        condition+=' AND instr(c.title,?)>0'
        params.append(term)
    query=' FROM native_classic_recordings c JOIN native_public_replays r ON c.replay=r.id WHERE '+condition
    count=db.execute('SELECT count(*)'+query,params).fetchone()[0]
    size=8 if home else 10
    total=max(1,(count+size-1)//size)
    if page<1 or page>total:raise ValueError('录像页码超出范围。')
    rows=db.execute('SELECT c.title,r.birth,r.digest'+query+' ORDER BY r.birth DESC,r.id DESC LIMIT ? OFFSET ?',
                    (*params,size,(page-1)*size)).fetchall()
    base=http_base(game) if rows else ''
    return total,[dict(rectype=category,name=row[0],time=datetime.fromtimestamp(row[1],TZ).strftime('%Y-%m-%d'),
                       url=base+'/local/replays/'+row[2]+'.wrec') for row in rows]

def classic_home(game,nid):
    from native946_npc_services import NpcServices
    if (NpcServices(game).validate(nid)['scene_id'],nid)!=CLASSIC_NPC:raise ValueError('请前往皇城联赛录像大使处。')
    game._classic_replay_search=None
    with game.progression.transaction(write=False) as db:
        rows=[row for category in CLASSIC_TYPES for row in classic_rows(game,db,category,'',1,home=True)[1]]
    return packet(1183,['string'],['dlg_npc_chat']),packet(624,[('array','rec_info')],[rows])

def classic_list(game,mid,reader):
    from native946_friends import clean_text
    category=reader.string().decode('gb18030')
    if category not in CLASSIC_TYPES:raise ValueError('请选择原生录像分类。')
    prior=getattr(game,'_classic_replay_search',None)
    if mid==627:
        term=clean_text(reader.string(),80,allow_empty=True)
        page=1
    else:
        page=reader.integer()
        term=prior[1] if prior and prior[0]==category else ''
    reader.finish()
    with game.progression.transaction(write=False) as db:
        total,rows=classic_rows(game,db,category,term,page)
    game._classic_replay_search=(category,term)
    return packet(625,['string','number','number',('array','rec_info')],[category,page,total,rows])

def receive(game, mid, reader):
    if mid in (626,627):return classic_list(game,mid,reader)
    me = game.progression.cid
    if mid in (4114,4115):
        kind = reader.integer() if mid==4114 else None
        tab = reader.take(1)[0]
        start, end = reader.integer(), reader.integer()
        reader.finish()
        if start<1 or start>1_000_000 or not (start<=end<start+8 or start==1 and end==0):
            raise ValueError('录像页码无效。')
        if mid==4114:
            if kind not in TYPES or tab not in (1,2,3):
                raise ValueError('录像榜单类别无效。')
            condition, args = 'r.kind=?', [kind]
            if tab==2:
                condition += ' AND r.recommended=1'
            order = 'r.clicks DESC,r.birth DESC,r.id DESC' if tab==1 else 'r.birth DESC,r.id DESC'
        else:
            if tab not in (1,2):
                raise ValueError('我的录像类别无效。')
            condition = 's.viewer IS NOT NULL' if tab==1 else 'r.owner=?'
            args = [] if tab==1 else [me]
            order = 'r.birth DESC,r.id DESC'
        source = ' FROM native_public_replays r LEFT JOIN native_replay_stars s ON s.replay=r.id AND s.viewer=? WHERE '+condition
        with game.progression.transaction(write=False) as db:
            total=db.execute('SELECT count(*)'+source,(me,*args)).fetchone()[0]
            rows=db.execute('SELECT r.id,r.kind,r.attacker,r.target,r.won,r.bouts,r.span,r.birth,r.clicks,s.viewer'+source+
                            ' ORDER BY '+order+' LIMIT ? OFFSET ?',(me,*args,max(0,end-start+1),start-1)).fetchall()
        entries = [dict(Bout=r['bouts'],Win=r['won'],PVP=int(r['kind']//100 in (2,3)),Attacker=r['attacker'],
                        Target=r['target'],Span=r['span'],Click=r['clicks'],Birth=r['birth'],ReplayType=r['kind'],
                        Star=int(r['viewer'] is not None),ReplayId=r['id'],Rank=start+i) for i,r in enumerate(rows)]
        kinds = ['byte','number','number','number',('array','oci_replay')]
        values = [tab,start,min(end,total),total,entries]
        return packet(4110,['number',*kinds],[kind,*values]) if mid==4114 else packet(4111,kinds,values)

    kind, rid = reader.integer(), reader.integer()
    flag = reader.take(1)[0] if mid==4116 else None
    reader.finish()
    with game.progression.transaction() as db:
        record = db.execute('SELECT seed,digest FROM native_public_replays WHERE id=? AND kind=?',(rid,kind)).fetchone()
        if not record:
            raise ValueError('未找到此分类下已发布的录像。')
        if mid==4116:
            if flag not in (0,1):
                raise ValueError('录像收藏标志无效。')
            if flag:
                exists=db.execute('SELECT 1 FROM native_replay_stars WHERE viewer=? AND replay=?',(me,rid)).fetchone()
                if not exists and db.execute('SELECT count(*) FROM native_replay_stars WHERE viewer=?',(me,)).fetchone()[0]>=50:
                    raise ValueError('最多可收藏50个录像。')
                db.execute('INSERT OR IGNORE INTO native_replay_stars VALUES(?,?)',(me,rid))
            else:
                db.execute('DELETE FROM native_replay_stars WHERE viewer=? AND replay=?',(me,rid))
            return packet(4112,['number','number','byte'],[kind,rid,flag])
        base = http_base(game)
        db.execute('UPDATE native_public_replays SET clicks=clicks+1 WHERE id=?',(rid,))
        return packet(4113,['number','number','string','string'],[kind,rid,record['seed'],base+'/local/replays/'+record['digest']+'.dat'])


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description='从已核实归属和分类的本服946录像发布到原生录像大厅')
    parser.add_argument('database',type=Path)
    parser.add_argument('wrec',type=Path)
    parser.add_argument('--owner',required=True,type=int)
    parser.add_argument('--kind',required=True,type=int,choices=sorted(TYPES))
    parser.add_argument('--target',required=True)
    parser.add_argument('--won',required=True,type=int,choices=(0,1))
    parser.add_argument('--seconds',required=True,type=int)
    parser.add_argument('--recommended',action='store_true')
    parser.add_argument('--classic-type',choices=CLASSIC_TYPES[1:])
    parser.add_argument('--classic-name')
    args=parser.parse_args()
    if not args.database.is_file():
        parser.error('找不到指定的本服数据库。')
    with transaction(args.database,write=True) as db:
        schema(db)
        print(publish(db,args.wrec,args.owner,args.kind,args.target,args.won,args.seconds,recommended=args.recommended,classic_type=args.classic_type,classic_name=args.classic_name))
