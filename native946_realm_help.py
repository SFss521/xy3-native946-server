"""In-realm alternatives for the stock publisher billing and Sprite entry points."""
from datetime import datetime, timedelta, timezone

from native946_codec import packet, text_notice
from native946_friends import clean_text
from native946_realm_membership import account, balance, PRICES, MONTH, MINI, YEAR
from native946_role_systems import save, state

REQUESTS = {1379,1380,2786,3538,5312}
WRITES = {1379,2786}
TOPICS = (
    ('游戏点与月卡', ('游戏点','充值','余额','点卡','月卡','玉帛','会员')),
    ('摘星袋与掉落', ('摘星袋','道具','背包','掉落','临时','物品')),
    ('守护商铺', ('守护','商铺','柜台','商会')),
    ('剧情回顾', ('剧情','评分','回顾','评论')),
    ('录像大厅', ('录像','收藏','观战')),
)
ANSWERS = {
    1:'普通道具栏放不下的战利品会进入九格摘星袋。打开摘星袋可取单格、全部取出或丢弃所选物品。',
    2:'在商会总管章嘉处进入守护商铺。开店后可管理柜台、上架售价和提取资金，寄售前请将守护休息并取消展示。',
    3:'剧情回顾可以查看各章评分、评论和回复。角色通关对应章节后可评分，每名角色每章一次。',
    4:'录像大厅按玩法列出本服已发布的录像，可以收藏、取消收藏和播放。我的收藏保存在角色名下。',
}


def wallet(game):
    p=game.progression
    with p.transaction(write=False) as db:
        row=account(db,p.owner)
        available=balance(db,row)
        from time import time
        active=row['expires']>int(time())
    plan={MONTH:'月卡', MINI:'小月卡', YEAR:'年卡'}.get(row['card'],'') if active else ''
    if plan:
        day=datetime.fromtimestamp(row['expires'],timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
        plan+=f'（到期日 {day}）'
    return (f'本服账号可用游戏点 {available}，累计消费 {row["spent"]}，当前权益：{plan or "无有效月卡"}。'
            f'#r有经验的战斗胜利得1点，每名角色每章首通得30点。小月卡{PRICES["mini_month_card_price"]}点，月卡{PRICES["month_card_price"]}点。#r异宝斋会员页可领月礼，积分每升一档领取该档数量的修炼心得，每日可领三小时升级助益。')


def show(game, topic=None):
    if topic=='weekly_blessing':
        from native946_weekly_blessing import receive
        from native946_login import MessageReader
        return receive(game,5371,MessageReader(b''))
    if topic in ('new_benefits','featured_benefits'):
        from native946_server_benefits import main
        return main('new' if topic=='new_benefits' else 'featured')
    if topic=='legacy_team_board':
        from native946_legacy_team_platform import panel
        return panel(game.party_service,game,1,1)
    if topic=='fixed_recruit':
        return packet(3993,['string'],['dlg_fixed_team_platform'])
    if topic=='featured_sign':
        from native946_featured_signin import receive
        from native946_login import MessageReader
        return receive(game,5505,MessageReader(b''))
    if topic=='forum':
        from native946_forum import menu
        return menu(game)
    if topic==0:
        message=wallet(game)
    elif topic in ANSWERS:
        message=ANSWERS[topic]
    elif topic=='saved':
        with game.progression.transaction(write=False) as db:
            items=state(db,game.progression.cid,'realm_help').get('bookmarks',[])
        message='#r'.join(t+'　'+c for t,c in items) or '尚未收藏精灵内容。'
    else:
        message='本服精灵可以查询以下玩法。'
    choices=[(title,dict(kind='realm_help',topic=i)) for i,(title,_) in enumerate(TOPICS)]
    choices.extend([('查看我的收藏',dict(kind='realm_help',topic='saved')),('关闭',dict(kind='close_dialogue')),
                    ('本服论坛与版主选举',dict(kind='realm_help',topic='forum')),
                    ('画魂戏局签到',dict(kind='realm_help',topic='featured_sign')),
                    ('本服固定队招募',dict(kind='realm_help',topic='fixed_recruit')),
                    ('同服组队平台（30级起）',dict(kind='realm_help',topic='legacy_team_board')),
                    ('新服福利',dict(kind='realm_help',topic='new_benefits')),
                    ('流年服福利',dict(kind='realm_help',topic='featured_benefits')),
                    ('流年·天降鸿福（80级起）',dict(kind='realm_help',topic='weekly_blessing'))])
    game.dialog_actions=[action for _,action in choices]
    return game.menu(message,[title for title,_ in choices],game.character['id'])


def receive(game,mid,r):
    if mid in (3538,5312):
        r.finish()
        if mid == 3538:
            return packet(1183,['string'],['dlg_buy_card_top_up_panel']), show(game,0)
        return show(game)
    p=game.progression
    if mid==1380:
        question=clean_text(r.string(),256)
        mode=r.integer()
        r.finish()
        if mode not in (0,1):
            raise ValueError('精灵提问方式无效。')
        topic=next((i for i,(_,terms) in enumerate(TOPICS) if any(word in question for word in terms)),None)
        return show(game,topic)
    if mid==2786:
        tag=clean_text(r.string(),80)
        content=clean_text(r.string(),512)
        r.finish()
        with p.transaction() as db:
            prefs=state(db,p.cid,'realm_help')
            rows=prefs.setdefault('bookmarks',[])
            if [tag,content] not in rows:
                if len(rows)>=30:
                    raise ValueError('本服精灵可收藏30条内容。')
                rows.append([tag,content])
                save(db,p.cid,'realm_help',prefs)
        return text_notice('精灵内容已收藏，可在本服精灵的「查看我的收藏」中阅读。')
    question=clean_text(r.string(),256)
    answer=clean_text(r.string(),1024)
    rating=r.integer()
    r.finish()
    if rating not in (0,1):
        raise ValueError('精灵评价无效。')
    with p.transaction() as db:
        prefs=state(db,p.cid,'realm_help')
        from hashlib import sha256
        key=sha256((question+'\n'+answer).encode('utf8')).hexdigest()
        votes=prefs.setdefault('votes',{})
        if key not in votes and len(votes)>=100:
            del votes[next(iter(votes))]
        votes[key]=rating
        save(db,p.cid,'realm_help',prefs)
    return text_notice('已保存本次精灵答复评价。')
