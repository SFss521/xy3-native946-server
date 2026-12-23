"""三界令·道具门槛。

流程表 01「触发方式」列：
  长安驱邪（60~69级）  使用道具后点击NPC触发 → 道具「驱邪水」
  破除邪阵（100级以上） 使用道具触发        → 道具「五行剑」

真服原文（xy3.163.com 三界令任务页）：
  长安驱邪「令袁天罡制作驱邪水，派之前钦点的金牌侍卫前往驱邪」
  破除邪阵「以五行剑相托，希望你能前往降妖除魔」
所以这两档不是点 NPC 就打，必须先有对应道具；开战时消耗 1 件。

道具放在任务道具栏（inventory.page=8），与三界令同栏，符合
「令牌放在任务道具栏」的原版口径。接取时按本档场次数各发 1 件；
中途失败或丢弃，可以回长安找宋寒「补领任务道具」，不会把任务卡死。
"""
# 任务道具栏页码（与 native946_npc_quests.deliver 使用的 8 一致）
QUEST_PAGE = 8
SLOT_RANGE = range(1, 25)

ITEMS = {
    '6901': dict(name='驱邪水', icon=5757, max_stack=10,
                 desc='袁天罡亲手调制的驱邪水，洒在附体的邪灵身上可逼其现形。'
                      '#r【使用方法】带着它去长安找李二，点「使用驱邪水」即可开战。'
                      '#r【用途】三界令·长安驱邪#r【不可交易】'),
    '6902': dict(name='五行剑', icon=3027, max_stack=1,
                 desc='袁天罡采五行之气炼成的法剑，专破皇城邪阵。'
                      '#r【使用方法】带着它去火焰山找护阵使者，点「使用五行剑」即可开战。'
                      '#r【用途】三界令·破除邪阵#r【不可交易】'),
}

# 档位序号 -> 道具类型（与 activities.sanjie.tiers 下标一致）
BRANCH_ITEM = {2: '6901', 6: '6902'}


def quest_item(branch):
    """该档需要的道具类型，None 表示不限道具。"""
    return BRANCH_ITEM.get(branch)


def item_name(kind):
    return ITEMS[str(kind)]['name']


def branch_name(branch):
    kind = quest_item(branch)
    return item_name(kind) if kind else ''


def usage_hint(kind):
    """右键点任务道具时的用法提示（真正的使用在任务目标对话里）。"""
    name = item_name(kind)
    target = {'6901': '长安的李二', '6902': '火焰山的护阵使者'}.get(str(kind), '任务目标')
    return ('这是三界令任务道具：带着' + name + '去' + target
            + '，点对话第一行「使用' + name + '」即可开战，每场消耗 1 件。')


def count(db, cid, kind):
    # 发放只进任务道具栏，但玩家可能把它挪到普通道具格，判定时按整包算，
    # 避免「明明身上有却说没有」。
    row = db.execute('SELECT COALESCE(SUM(amount),0) FROM inventory '
                     'WHERE character_id=? AND type=? AND page>0 AND amount>0',
                     (cid, int(kind))).fetchone()
    return int(row[0] or 0)


def grant(db, cid, kind, amount=1):
    """放进任务道具栏：先填未满的同类堆叠，再占用空格。"""
    kind = int(kind)
    maximum = int(ITEMS[str(kind)].get('max_stack') or 1)
    remaining = int(amount)
    if maximum > 1:
        for stack in db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND page=? AND type=? '
                                'AND amount<? ORDER BY id', (cid, QUEST_PAGE, kind, maximum)).fetchall():
            add = min(maximum - int(stack['amount']), remaining)
            db.execute('UPDATE inventory SET amount=amount+? WHERE id=?', (add, stack['id']))
            remaining -= add
            if not remaining:
                break
    while remaining:
        occupied = {r[0] for r in db.execute('SELECT slot FROM inventory WHERE character_id=? AND page=?',
                                             (cid, QUEST_PAGE))}
        slot = next((n for n in SLOT_RANGE if n not in occupied), None)
        if slot is None:
            raise ValueError('任务道具栏已满，请先清理后再领取' + item_name(kind) + '。')
        stack = min(maximum, remaining)
        db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                   (cid, kind, QUEST_PAGE, slot, stack))
        remaining -= stack
    return int(amount)


def consume(db, cid, kind, amount=1):
    """从任务道具栏扣掉道具，数量不足时返回 False 且不扣。"""
    kind = int(kind)
    if count(db, cid, kind) < amount:
        return False
    remaining = int(amount)
    for stack in db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=? '
                            'AND page>0 AND amount>0 ORDER BY id', (cid, kind)).fetchall():
        take = min(int(stack['amount']), remaining)
        if take >= int(stack['amount']):
            db.execute('DELETE FROM inventory WHERE id=?', (stack['id'],))
        else:
            db.execute('UPDATE inventory SET amount=amount-? WHERE id=?', (take, stack['id']))
        remaining -= take
        if not remaining:
            break
    return True


def schema(db):
    # 道具定义只在内存 DATA['items'] 里（本机物品表统一口径），无需建表。
    return None
