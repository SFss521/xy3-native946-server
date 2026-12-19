"""Validated 946 chat hyperlinks and per-recipient, bounded history of shared tooltips."""
import json
import re
from pathlib import Path
from time import time
from native946_codec import text_notice
from native946_role_systems import require

ENTRY=re.compile(r"\['([1-9][0-9]?)'\]='(i[1-9][0-9]{0,11}|t[1-9][0-9]{0,11}_[1-9][0-9]{0,11})',")
MARKER=re.compile(r'\[链接([1-9][0-9]?):([^\[\]]+)\]')
EMOTES=json.loads(Path(__file__).with_name('native946_chat_emotes.json').read_text('utf8'))
EMOTE_NAMES={row['chinese'] for row in EMOTES.values()}


def render_emote(game,text,targets):
    if not text.startswith('/'):return text
    words=text[1:].split()
    if not words or words[0] not in EMOTES:return text
    row=EMOTES[words[0]]
    actor=game.character['name']
    target=''
    if len(words)==1:form='toall'
    elif words[1:] in (['i'],['me']):
        form='toself'
        target=actor
    elif len(words)==3 and words[1] in ('u','you'):
        target=next((peer.character['name'] for peer in targets if peer.character['name']==words[2]),'')
        require(target,'当前频道中没有这个动作目标。')
        form='toself' if target==actor else 'toplayer'
    else:return text
    return row[form].replace('$N',actor).replace('$n',target)


def report_action(game,reader):
    from native946_role_systems import state,save
    action=reader.take(1)[0]
    label=reader.string().decode('gb18030')
    reader.finish()
    require((action==0 and label in EMOTE_NAMES) or (1<=action<=13 and not label),'未知的原版表情动作。')
    with game.progression.transaction() as db:
        cid=game.progression.cid
        counts=state(db,cid,'chat_action_counts')
        key=label if action==0 else str(action)
        counts[key]=counts.get(key,0)+1
        save(db,cid,'chat_action_counts',counts)
    return None


HISTORY=128
LIFETIME=7*86400


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_chat_links(
        recipient INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        token TEXT NOT NULL,older BLOB NOT NULL,newer BLOB NOT NULL,created INTEGER NOT NULL,
        PRIMARY KEY(recipient,token))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_chat_links_age ON native_chat_links(recipient,created)')


def task_data(p,qid):
    _,groups=p.task_records()
    for group in groups.values():
        if isinstance(group,dict):
            row=group.get(qid) or group.get(str(qid))
            if row and row.get('n'):
                return row['n'],text_notice(row['n']+'#r'+(row.get('t') or row.get('d') or row['n']))
    raise ValueError('当前角色没有这项可分享的任务。')


def share(game,db,text,raw,recipients):
    if raw in (b'',b'{}'):return text,''
    require(len(raw)<=1024,'分享链接过长。')
    require(raw.isascii(),'分享链接格式无效。')
    source=raw.decode('ascii')
    require(source.startswith('{') and source.endswith('}'),'分享链接格式无效。')
    pos=1
    entries={}
    while pos<len(source)-1:
        match=ENTRY.match(source,pos)
        require(match and match[1] not in entries,'仅支持当前人物的物品或任务链接。')
        entries[match[1]]=match[2]
        pos=match.end()
    require(entries and {m[1] for m in MARKER.finditer(text)}==entries.keys(),
            '正文与分享链接不匹配。')
    p=game.progression
    seen={}
    stamp=int(time())
    for token in set(entries.values()):
        if token.startswith('t'):
            who,qid=map(int,token[1:].split('_'))
            require(who==p.cid,'只能分享本人的任务。')
            name,older=task_data(p,qid)
            newer=older
        else:
            iid=int(token[1:])
            item=next((i for i in p.inventory_rows(db) if i['id']==iid),None)
            require(item,'请选择自己物品栏中的道具。')
            info=p.item_records(db,[item])[0]
            older,newer=p.item_description(iid,chat_record=info)
            name=info['name']
        seen[token]=name.replace('[','【').replace(']','】')
        db.executemany('INSERT INTO native_chat_links VALUES(?,?,?,?,?) ON CONFLICT(recipient,token) DO UPDATE SET '
                       'older=excluded.older,newer=excluded.newer,created=excluded.created',
                       [(cid,token,older,newer,stamp) for cid in recipients])
    for cid in recipients:
        db.execute('DELETE FROM native_chat_links WHERE recipient=? AND (created<? OR token IN '
                   '(SELECT token FROM native_chat_links WHERE recipient=? ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET ?))',
                   (cid,stamp-LIFETIME,cid,HISTORY))
    canonical='{'+''.join("['"+index+"']='"+token+"'," for index,token in entries.items())+'}'
    return MARKER.sub(lambda m:'[链接'+m[1]+':'+seen[entries[m[1]]]+']',text),canonical


def receive(game,mid,reader):
    p=game.progression
    owner=reader.integer() if mid==108 else None
    item=reader.integer()
    reader.finish()
    token=f't{owner}_{item}' if owner is not None else f'i{item}'
    with p.transaction(write=False) as db:
        row=db.execute('SELECT older,newer FROM native_chat_links WHERE recipient=? AND token=? AND created>=?',
                       (p.cid,token,int(time())-LIFETIME)).fetchone()
        if row:return bytes(row[int(mid==110)])
        if mid==108 and owner==p.cid:return task_data(p,item)[1]
    raise ValueError('当前聊天记录中没有这条有效分享。')
