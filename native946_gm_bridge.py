"""GM 工具与服务端之间的刷新通道。

GM 工具写入存档后，在 ``gm_outbox`` 表留下一条通知；服务端每个连接的
``Gameplay.tick`` 会轮询该表（0.5 秒节流），发现属于自己角色的通知后立即
重发属性/背包/守护等同步包，让在线角色无需重新登录即可看到 GM 改动。
"""
import sqlite3
from time import monotonic, time

POLL_SECONDS = 0.5

SCHEMA = '''CREATE TABLE IF NOT EXISTS gm_outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  character_id INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'refresh',
  note TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL DEFAULT 0)'''

_last_poll = 0.0


def schema(db):
    db.execute(SCHEMA)


def notify(store_path, cid, note=""):
    """GM 工具侧调用：登记一条刷新通知。"""
    db = sqlite3.connect(str(store_path), timeout=5)
    try:
        db.execute("BEGIN IMMEDIATE")
        schema(db)
        db.execute("INSERT INTO gm_outbox(character_id,kind,note,created) VALUES(?,?,?,?)",
                   (int(cid), "refresh", str(note), int(time())))
        db.commit()
    finally:
        db.close()


def pending(db, cid):
    schema(db)
    return db.execute("SELECT id,note FROM gm_outbox WHERE character_id=? ORDER BY id",
                      (int(cid),)).fetchall()


def poll(game, now=None):
    """在 Gameplay.tick 中调用；有待处理通知时返回需要下发的同步包。"""
    global _last_poll
    now = monotonic() if now is None else now
    if now - _last_poll < POLL_SECONDS:
        return ()
    _last_poll = now
    character = getattr(game, "character", None) or {}
    cid = character.get("id")
    if not cid:
        return ()
    try:
        with game.progression.transaction(write=True) as db:
            rows = pending(db, cid)
            if not rows:
                return ()
            db.execute("DELETE FROM gm_outbox WHERE character_id=?", (cid,))
    except Exception:  # noqa: BLE001 - 轮询失败不能影响正常 tick
        return ()
    packets = []
    try:
        packets.extend(game.sync_progression() or ())
    except Exception:  # noqa: BLE001
        try:
            packets.extend(game.progression.sync() or ())
        except Exception:  # noqa: BLE001
            pass
    try:
        from native946_codec import text_notice
        packets.append(text_notice("GM 已刷新你的属性、背包与守护。"))
    except Exception:  # noqa: BLE001
        pass
    return tuple(packets)