"""World requests with independently verifiable 946 display states."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from native946_codec import packet, text_notice


REQUESTS = {737, 2785, 3021, 3022, 3023, 3025, 3026, 3027, 3270, 3548, 3570, 4403, 4759, 5124, 5149, 5501}
# g_orgfight_scenes, assigned by 569dcf9e before the small-map click callback.
OBSERVATION_SCENES = {2386, 2383, 2006, 2397, 2398, 2001}
GUIDE_PLANS = json.loads(Path(__file__).with_name('native946_growth_guide_plans.json').read_text('utf8'))
CN_TIME = timezone(timedelta(hours=8))
# configs.wdf 9f90ab9f GlobalTopicConfig. Visibility includes both endpoints.
TOPIC_DATES = (('2026-04-01', '2026-04-07'), ('2026-06-03', '2026-06-07'), ('2026-06-17', '2026-06-21'))


def canjun_status(game):
    from native946_canjun import progress
    from native946_canjun_roster import status
    with game.progression.transaction(write=False) as db:
        return status(db,game,progress(db,game.progression.cid))


def global_topic():
    today = datetime.now(CN_TIME).date().isoformat()
    if any(start <= today <= end for start, end in TOPIC_DATES):
        return text_notice('本期全服议题的选票与资格记录尚未同步。')
    return packet(5148, ['number', 'number', 'number', 'string', 'number', 'number'], [0, 0, 0, '{}', 0, 0])


def receive(game, mid, reader):
    if mid==3027:
        from native946_canjun_roster import select
        ids=[reader.integer() for _ in range(3)]
        reader.finish()
        return select(game,*ids)
    if mid in (3021,3022,3025,3026):
        from native946_canjun import query
        return query(game,mid,reader)
    if mid==5501:
        reader.finish()
        hour=datetime.now(CN_TIME).hour
        if not 19<=hour<22:
            return text_notice('跨服周常秘境大厅每天19:00至22:00开放。')
        return text_notice('本服尚未接通跨服周常大厅，暂时无法进入。')
    if mid == 737:
        from native946_growth import species
        sid, op = reader.integer(), reader.take(1)[0]
        reader.finish()
        if op not in (0, 1):
            raise ValueError('护驾入魄操作无效。')
        pet = game.summons.get(sid)
        native = species(pet['type'])
        if native['kind'] not in (9, 10, 11, 12, 14):
            raise ValueError('请选择随身携带的护驾。')
        if op == 0:
            return text_notice('缺少该护驾与元魄的绑定记录，暂时无法出魄。')
        description = (f"所选护驾：{native['name']}。元魄佩戴后可提供人物属性。"
                       '七、八、九级元魄的属性加成分别为30%、35%、40%。')
        if native['kind'] == 14:
            description += '这只属于稀有护驾，入魄七级及以上元魄后可在朱雀陵光神君或天蓬元帅处铭刻。'
        return packet(227, ['string', 'string'], ['护驾入魄·条件预览', description + '目前仅供预览，绑定尚未开放。'])
    if mid == 2785:
        x, y, prototype = reader.integer(), reader.integer(), reader.integer()
        reader.finish()
        if prototype != game.character['map_id'] or prototype not in OBSERVATION_SCENES or min(x, y) < 0:
            raise ValueError('观战地图或坐标无效。')
        # This listener has registrations and fixtures, but cannot authorize a
        # viewing session from a map ID (two of these maps are ordinary towns).
        return text_notice('当前没有可核实的本帮观战场次，无法进行观战瞬移。')
    if mid == 5124:
        from native946_growth_assessment import receive as guide
        return guide(game,mid,reader)
    reader.finish()
    if mid == 3270:
        from native946_role_systems import state
        with game.progression.transaction(write=False) as db:
            balance = state(db, game.character['id'], 'activity_reserve_exp')
        amounts = [balance.get(key) for key in ('user_exp', 'summon_exp')]
        if any(type(value) is not int or not 0 <= value < 1 << 40 for value in amounts):
            return text_notice('盈福经验分人物、守护两项。该角色缺少可核实的余额记录。')
        return packet(3269, ['number', 'number'], amounts)
    if mid == 3570:
        from native946_friends import Friends, sworn_peers
        from native946_progression import lua_data
        friends = Friends(game)
        with game.progression.transaction(write=False) as db:
            members = [friends.record(db, row) for row in sworn_peers(db, game.character['id'])]
        records = [dict(key=row['id'], value=lua_data([row[key] for key in ('name', 'race', 'school', 'icon')]))
                   for row in members]
        panel = packet(3568, [('array', 'pair_string')], [records])
        if not records:
            return (panel, text_notice('本服名册中尚无已登记的结拜队友。'))
        return panel
    if mid == 4759:
        # VoteRule and RankRule from the 946 guanwei configuration. This view
        # needs neither a selected candidate nor an invented election result.
        now = datetime.now(CN_TIME)
        monday = (now - timedelta(days=now.weekday())).date()
        return packet(227, ['string', 'string'], ['指点江山·投票规则',
            f'本周规则时段：{monday:%m月%d日}（周一）12:00–18:00。'
            '#r每周有三项候选，同一项每个自然月最多出现一次。'
            '辅佐王每票权重3，卫国公2，上柱国1。'
            '#r官职按月累计威望前十评选，至少2000威望。投票结果生效至下周一0点。'
            '#r本服尚缺本期候选和选票记录，当前仅供查看。'])
    if mid == 3023:
        return canjun_status(game)
    if mid == 3548:
        from native946_liveness import balances
        with game.progression.transaction(write=False) as db:
            balance = balances(db, game.progression.cid)
        if balance['week_points'] is None:
            return text_notice(f"当前活跃积分为{balance['points']}。旧档缺本周逐日领取记录，无法核实周累计。")
        return (packet(3545, ['string','number','number'], ['{}',balance['week_points'],balance['points']]),
                text_notice('当前可查看活跃积分，兑换商品和价格尚待核实。'))
    if mid == 4403:
        # info/info_moonlight_box.lua in the classic 946 configs archive.
        return packet(227,['string','string'],['七彩月匣·用途预览',
            '参与等级：80级。耐久上限：10000。以下数字为每次开启所需的耐久。'
            '#r#G任务加速#n　师门任务4，万妖塔30，捉鬼任务25，鬼王任务25，官职任务10，'
            '百年后的来客25，莲花洞15，神器试炼15，曼陀罗境55。'
            '#r#G任务回溯#n　两仪幻境1，攻城拔寨5，强袭七星宫1，十二生肖40。'
            '#r#G自动任务#n　宝象国任务60，群星会任务60。'
            '#r角色的耐久和任务回溯记录尚未接通，当前仅供查看。'])
    if mid == 5149:
        return global_topic()
    raise ValueError('未知的查询。')
