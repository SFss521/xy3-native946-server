"""Refresh an online character after a local maintenance tool edits its save."""
import sqlite3
from time import monotonic, time

from native946_codec import text_notice
from native946_storage import StorageBusy, transaction


def notify(database, cid, note=''):
    with transaction(database, write=True) as db:
        if not db.execute('SELECT 1 FROM characters WHERE id=?', (cid,)).fetchone():
            raise ValueError('没有这个角色。')
        db.execute("""CREATE TABLE IF NOT EXISTS gm_outbox (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          character_id INTEGER NOT NULL,
          kind TEXT NOT NULL DEFAULT 'refresh',
          note TEXT NOT NULL DEFAULT '',
          created INTEGER NOT NULL DEFAULT 0)""")
        db.execute('CREATE INDEX IF NOT EXISTS gm_outbox_character ON gm_outbox(character_id,id)')
        db.execute("INSERT INTO gm_outbox(character_id,kind,note,created) VALUES(?,'refresh',?,?)",
                   (cid,str(note),int(time())))


def _extra_refresh_packets(game, p):
    """GM 改化境/修行后，补齐只靠属性同步刷不到的界面缓存。

    注意：这里不能发 character_list。poll 只在游戏内 tick 调用，
    客户端收到选角列表包会立即切回选人界面（实测 2026-12-18：
    发放道具→refresh→客户端 create new_player_list 被踢回选人）。
    选角页缓存会在玩家回到选人界面时由登录流程重新下发，无需在此刷新。
    """
    packets=[]
    # 圣心秘法面板：化境境数决定解锁条数、12 级上限与灵络格位标志。
    snapshot=p.snapshot()
    from native946_skill6 import list_packet as skill6_list
    with p.transaction(write=False) as db:
        packets.append(skill6_list(db,p.cid,snapshot))
    service=getattr(game,'party_service',None)
    if service is not None:
        # 好友列表/资料卡：friend_info.jing 也是化境天数。
        from native946_friends import Friends
        packets.extend(Friends(game).initial_packets())
        # 队伍面板/头像条：3228 team_player_info 与 2029 team_desc 带境界。
        team=service.team(p.cid)
        if team is not None:
            packets.extend(service.view(game,team))
            for row in team['members']:
                other=service.online(row['character_id'])
                if other is not None and other is not game:
                    service.enqueue(other,*service.view(other,team))
    return tuple(packets)


def poll(game, now=None):
    now=monotonic() if now is None else now
    if now<getattr(game,'_gm_next_poll',0):
        return ()
    game._gm_next_poll=now+0.5
    p=game.progression
    try:
        # kind='friend_chat'：GM/诊断用，note 形如「发送者角色id|频道号|文本」，
        # 直接以原生聊天行推给当前在线角色，用于确定私聊频道号与验证下行链路。
        with p.transaction(write=False) as db:
            chat=db.execute("SELECT id,note FROM gm_outbox WHERE character_id=? AND kind='friend_chat' "
                            "ORDER BY id LIMIT 1", (p.cid,)).fetchone()
        if chat is not None:
            from native946_friend_chat import line_packets
            parts=str(chat['note']).split('|', 2)
            sender=parts[0]
            channel=int(parts[1]) if len(parts)==3 and parts[1].isdigit() else None
            text=parts[2] if len(parts)==3 else (parts[1] if len(parts)==2 else '')
            replies=()
            if sender.isdigit() and text:
                with p.transaction(write=False) as db:
                    if db.execute('SELECT 1 FROM characters WHERE id=?', (int(sender),)).fetchone():
                        replies=tuple(line_packets(db, int(sender), text, channel=channel))
            with p.transaction() as db:
                db.execute('DELETE FROM gm_outbox WHERE id=?', (chat['id'],))
            if replies:
                return replies
        with p.transaction(write=False) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_outbox'").fetchone():
                return ()
            newest=db.execute("SELECT max(id) FROM gm_outbox WHERE character_id=? AND kind='refresh'",
                              (p.cid,)).fetchone()[0]
        if newest is None:
            return ()
        with game.operation(write=True):
            p._cached_snapshot=None
            replies=(*game.sync_progression(),*_extra_refresh_packets(game,p),
                     text_notice('GM 已刷新你的属性、背包与守护。'))
            with p.transaction() as db:
                db.execute("DELETE FROM gm_outbox WHERE character_id=? AND kind='refresh' AND id<=?",
                           (p.cid,newest))
        return replies
    except (StorageBusy,sqlite3.Error,ValueError,KeyError):
        from native946_runtime import METRICS
        METRICS.increment('gm_refresh_deferred')
        return ()


if __name__=='__main__':
    import argparse
    from pathlib import Path

    parser=argparse.ArgumentParser(description='为指定本机角色排队刷新属性、背包和守护。')
    parser.add_argument('--database',required=True,type=Path)
    parser.add_argument('--character-id',required=True,type=int)
    args=parser.parse_args()
    if not args.database.is_file():
        parser.error('指定的本机存档不存在。')
    notify(args.database,args.character_id)
