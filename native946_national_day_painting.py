"""Published service window for the one-off 2026 classic National Day painting."""
from datetime import datetime, timedelta, timezone
from native946_codec import text_notice

REQUESTS = {5451,5452,5453,5454}
CN_TIME = timezone(timedelta(hours=8))
START = datetime(2026,9,30,8,30,tzinfo=CN_TIME)
END = datetime(2026,10,7,tzinfo=CN_TIME)


def receive(game,mid,reader,*,now=None):
    if mid==5452:
        row,col=reader.integer(),reader.integer()
        if not (1<=row<=5 and 1<=col<=5):
            raise ValueError('请选择画卷内的格子。')
    reader.finish()
    instant=now or datetime.now(CN_TIME)
    if instant<START:
        return text_notice('共绘华诞将于2026年9月30日08:30开启。')
    if instant>=END:
        return text_notice('2026年共绘华诞已于10月6日23:59结束。')
    if game.character['level']<80:
        return text_notice('角色等级达到80级才能参与共绘华诞活动。')
    raise ValueError('本服尚缺本期角色画卷和正式奖励分配资料。')
