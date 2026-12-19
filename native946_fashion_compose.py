"""946 suit recipe and voucher previews for the signed-in character."""
import json
from pathlib import Path

from native946_codec import packet, text_notice


SUITS = ('沁水晴岚', '熙阳融雪')
VOUCHERS = ((46214, 46215, 46216), (46514, 46515, 46516))
VOUCHER_ITEMS = json.loads(Path(__file__).with_name('native946_fashion_vouchers.json').read_text('utf8'))


def recipe(character, page):
    from native946_fashion_refinement import ITEMS, PARTS, role_name
    if page not in (1, 2):
        raise ValueError('时装合成页码无效。')
    suit = SUITS[page - 1]
    name = role_name(character)
    pieces = {v['slot']: int(k) for k, v in ITEMS.items()
              if v['role'] == name and v['name'].startswith(suit + '·')}
    return [(v, pieces[part]) for v, part in zip(VOUCHERS[page - 1], PARTS, strict=True)]


def show(game, page):
    # This service has never debited a voucher into the composition panel.
    # Loose bag items are shown separately from the native deposited counter.
    rows = [dict(equip_type=kind, item_name=VOUCHER_ITEMS[str(v)]['name'], amount=0,
                 tamount=10, dye_id=0) for v, kind in recipe(game.character, page)]
    return packet(2509, ['string', 'number', 'number', 'string', ('fixed_array', 'fashion_merge_info', 3)],
                  ['', page, len(SUITS), SUITS[page - 1], rows])


def inspect_voucher(game, target, iid):
    from native946_mall_bags import pages
    p = game.progression
    if target not in (0, p.cid):
        raise ValueError('请由人物查看时装凭证。')
    with p.transaction(write=False) as db:
        item = db.execute('SELECT type,page FROM inventory WHERE character_id=? AND id=?',(p.cid,iid)).fetchone()
        bags = pages(db,p.cid)
        if not item or item['page'] not in bags or str(item['type']) not in VOUCHER_ITEMS:
            raise ValueError('请选择时装合成凭证。')
        count = sum(r['amount'] for r in db.execute('SELECT amount,page FROM inventory WHERE character_id=? AND type=?',
                                                     (p.cid,item['type'])) if r['page'] in bags)
    page = 1 if item['type'] in VOUCHERS[0] else 2
    name = VOUCHER_ITEMS[str(item['type'])]['name']
    return (packet(2510, ['number', 'number'], [1, page]),
            text_notice(f'{name}：随身背包共有{count}张，每件需要10张。当前可预览成品，凭证保留在背包。'))


def compose_preview(game, kind, page):
    if not any(product == kind for _,product in recipe(game.character, page)):
        raise ValueError('目标时装与角色或当前套装不符。')
    return text_notice('成品的初始装备属性尚待核实，合成暂未开放。')
