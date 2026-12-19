"""Scene review comments and scores for this realm's completed chapters (Classic 946)."""
from time import time

from native946_campaign import REVIEW_CHAPTERS
from native946_codec import packet
from native946_mall_portraits import current as portrait
from native946_progression import lua_data

REQUESTS = {4341, 4342, 4343, 5435, 5436, 5437, 5439, 5442, 5455}
WRITES = {4341, 4342, 5436, 5437}
PAGE_SIZE = 10


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_story_comments (
        id INTEGER PRIMARY KEY, chapter INTEGER NOT NULL, author INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        parent INTEGER REFERENCES native_story_comments(id) ON DELETE CASCADE, target INTEGER REFERENCES characters(id) ON DELETE SET NULL,
        body TEXT NOT NULL, created INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_story_threads ON native_story_comments(chapter,parent,id)')
    db.execute('CREATE INDEX IF NOT EXISTS native_story_posts_by_author ON native_story_comments(author,created)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_story_likes (
        comment INTEGER NOT NULL REFERENCES native_story_comments(id) ON DELETE CASCADE,
        viewer INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE, created INTEGER NOT NULL,
        PRIMARY KEY(comment, viewer))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_story_likes_by_viewer ON native_story_likes(viewer,created)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_story_scores (
        chapter INTEGER NOT NULL, author INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        story INTEGER NOT NULL, presentation INTEGER NOT NULL, body TEXT NOT NULL,
        post INTEGER REFERENCES native_story_comments(id) ON DELETE SET NULL, PRIMARY KEY(chapter,author))''')


def table_wire(value):
    # Lua 5.1 parses bytes. Escape text before sending quoted GB18030 trail bytes to unserialize().
    if value is None:
        return 'nil'
    if isinstance(value,bool):
        return 'true' if value else 'false'
    if isinstance(value,str):
        return '"' + ''.join(chr(b) if 32 <= b < 127 and b not in (34,92)
                             else '\\%03d' % b for b in value.encode('gb18030')) + '"'
    if isinstance(value,dict):
        return '{' + ','.join('['+table_wire(k)+']='+table_wire(v) for k,v in value.items()) + '}'
    if isinstance(value,list):
        return '{' + ','.join(map(table_wire,value)) + '}'
    return lua_data(value)


def identifier(raw):
    if not 1 <= len(raw) <= 18 or not raw.isdigit() or raw.startswith(b'0'):
        raise ValueError('评论编号无效。')
    return int(raw)


def body(reader, minimum, maximum):
    raw=reader.string()
    value=raw.decode('gb18030').strip()
    if not minimum <= len(value.encode('gb18030')) <= maximum or '#' in value or not all(c.isprintable() for c in value):
        raise ValueError('请检查评论长度和文字格式。')
    return value


def midnight(now):
    return (now+28800)//86400*86400-28800


def post(db, chapter, cid, content, now, parent=None, target=None):
    prior=db.execute('''SELECT id FROM native_story_comments WHERE chapter=? AND author=? AND body=?
        AND parent IS ? AND target IS ? AND created>=? ORDER BY id DESC LIMIT 1''',
        (chapter,cid,content,parent,target,now-10)).fetchone()
    if prior:
        return prior[0]
    count=db.execute('SELECT COUNT(*) FROM native_story_comments WHERE author=? AND created>=?',(cid,midnight(now))).fetchone()[0]
    if count>=10:
        raise ValueError('今日评论次数已用完。')
    if parent and db.execute('SELECT COUNT(*) FROM native_story_comments WHERE parent=?',(parent,)).fetchone()[0]>=200:
        raise ValueError('这条评论的回复已满。')
    return db.execute('INSERT INTO native_story_comments(chapter,author,parent,target,body,created) VALUES(?,?,?,?,?,?)',
                      (chapter,cid,parent,target,content,now)).lastrowid


def scores(db,cid):
    mine={c:1 for c, in db.execute('SELECT chapter FROM native_story_scores WHERE author=?',(cid,))}
    values=dict(db.execute('SELECT chapter,round(avg((4.0*story+presentation)/5),1) FROM native_story_scores GROUP BY chapter'))
    return packet(5456,['string','string'],[table_wire(mine),table_wire(values)])


def comment_rows(db, chapter, cid, parent, start, count, *, hot=False):
    order='likes DESC,p.id DESC' if hot else 'p.id DESC'
    query='''SELECT p.*,c.name,c.role_id,t.name target_name,s.story,s.presentation,
             (SELECT count(*) FROM native_story_likes WHERE comment=p.id) likes,
             EXISTS(SELECT 1 FROM native_story_likes WHERE comment=p.id AND viewer=?) liked,
             (SELECT count(*) FROM native_story_comments WHERE parent=p.id) replies
             FROM native_story_comments p JOIN characters c ON c.id=p.author
             LEFT JOIN characters t ON t.id=p.target LEFT JOIN native_story_scores s ON s.post=p.id
             WHERE p.chapter=? AND p.parent IS ? ORDER BY '''+order+' LIMIT ? OFFSET ?'
    entries,likes,liked=[],{},[]
    for row in db.execute(query,(cid,chapter,parent,count,start)):
        key=str(row['id'])
        entry=dict(Cid=key,Comment=row['body'],Time=row['created'],UserId=row['author'],UserName=row['name'],
                   UserIcon=portrait(db,row['author']) or row['role_id'], TotalReply=row['replies'])
        if row['story'] is not None:
            entry.update(ScoreStory=row['story'],ScorePresent=row['presentation'])
        if row['target']:
            entry.update(ReplyToUserId=row['target'],ReplyToUserName=row['target_name'])
        entries.append(entry)
        likes[key]=row['likes']
        if row['liked']:liked.append(key)
    return entries,likes,liked


def replies(db, chapter, cid, parent, offset, count):
    if not db.execute('SELECT 1 FROM native_story_comments WHERE id=? AND chapter=? AND parent IS NULL',(parent,chapter)).fetchone():
        raise ValueError('一级评论不存在。')
    total=db.execute('SELECT count(*) FROM native_story_comments WHERE parent=?',(parent,)).fetchone()[0]
    rows,likes,liked=comment_rows(db,chapter,cid,parent,offset,count)
    return packet(5434,['number','string','string','string',('array','string'),'number','number','number'],
                  [chapter,str(parent),table_wire(rows),table_wire(likes),liked,total,(total+count-1)//count,int(offset+len(rows)<total)])


def receive(game,mid,reader):
    p=game.progression
    cid=p.cid
    now=int(time())
    with p.transaction(write=mid in WRITES) as db:
        if mid==5455:
            reader.finish()
            return scores(db,cid)
        target=reader.integer() if mid==5439 else cid
        chapter=reader.integer()
        if chapter not in REVIEW_CHAPTERS:
            raise ValueError('本版没有该剧情章节。')
        if mid==5442:
            reader.finish()
            rows,likes,liked=comment_rows(db,chapter,cid,None,0,1,hot=True)
            return packet(5443,['number','string','number','number'],
                          [chapter,table_wire(rows[0] if rows else {}),next(iter(likes.values()),0),int(bool(liked))])
        if mid==4343:
            page=reader.integer()
            reader.finish()
            if not 1<=page<=100000:
                raise ValueError('评论页码无效。')
            total=db.execute('SELECT count(*) FROM native_story_comments WHERE chapter=? AND parent IS NULL',(chapter,)).fetchone()[0]
            rows,likes,liked=comment_rows(db,chapter,cid,None,(page-1)*PAGE_SIZE,PAGE_SIZE)
            return packet(4338,['number','string','string',('array','string'),'number','number'],
                          [chapter,table_wire(rows),table_wire(likes),liked,total,(total+PAGE_SIZE-1)//PAGE_SIZE])
        if mid==5435:
            parent=identifier(reader.string())
            offset,count=reader.integer(),reader.integer()
            reader.finish()
            if not 0<=offset<=200 or not 1<=count<=20:
                raise ValueError('回复分页范围无效。')
            return replies(db,chapter,cid,parent,offset,count)
        if mid==5439:
            reader.finish()
            score=db.execute('SELECT story,presentation,body FROM native_story_scores WHERE chapter=? AND author=?',(chapter,target)).fetchone()
            if not score:
                raise ValueError('这位玩家还没有为本章评分。')
            return packet(5440,['number']*4+['string'],[target,chapter,*score])
        if mid==4342:
            key=identifier(reader.string())
            reader.finish()
            if not db.execute('SELECT 1 FROM native_story_comments WHERE id=? AND chapter=?',(key,chapter)).fetchone():
                raise ValueError('该章节没有这条评论。')
            if not db.execute('SELECT 1 FROM native_story_likes WHERE comment=? AND viewer=?',(key,cid)).fetchone():
                if db.execute('SELECT count(*) FROM native_story_likes WHERE viewer=? AND created>=?',(cid,midnight(now))).fetchone()[0]>=50:
                    raise ValueError('今日点赞次数已用完。')
                db.execute('INSERT INTO native_story_likes VALUES(?,?,?)',(key,cid,now))
            count=db.execute('SELECT count(*) FROM native_story_likes WHERE comment=?',(key,)).fetchone()[0]
            return packet(5441,['number','string','number'],[chapter,str(key),count])
        if mid==5436:
            content=body(reader,0,200)
            values=[reader.integer() for _ in range(reader.take(1)[0])]
            reader.finish()
            if len(values)!=2 or any(x not in (2,4,6,8,10) for x in values):
                raise ValueError('请分别选择剧情和表现的星数。')
            done=db.execute("SELECT 1 FROM native_campaign_runs WHERE character_id=? AND chapter=? AND state='completed'",
                            (cid,REVIEW_CHAPTERS[chapter]['id'])).fetchone()
            if not done:raise ValueError('完成本章剧情后才可评分。')
            previous=db.execute('SELECT story,presentation,body FROM native_story_scores WHERE chapter=? AND author=?',(chapter,cid)).fetchone()
            if previous is None:
                key=post(db,chapter,cid,content,now) if content else None
                db.execute('INSERT INTO native_story_scores VALUES(?,?,?,?,?,?)',(chapter,cid,*values,content,key))
            elif tuple(previous)!=(*values,content):
                raise ValueError('本章已经评过分。')
            return packet(5448,['number'],[chapter]),scores(db,cid)
        content=body(reader,8,120 if mid==5437 else 200)
        if mid==5437:
            parent=identifier(reader.string())
            recipient=reader.integer()
            reader.finish()
            selected=db.execute('SELECT author,parent FROM native_story_comments WHERE chapter=? AND id=?',
                                (chapter,parent)).fetchone()
            if not selected or recipient not in (0,selected['author']):
                raise ValueError('回复对象不属于该评论。')
            thread=selected['parent'] or parent
            post(db,chapter,cid,content,now,thread,selected['author'])
            return replies(db,chapter,cid,thread,0,5)
        reader.finish()
        key=post(db,chapter,cid,content,now)
        return packet(5449,['number','string','string'],[chapter,str(key),content])
