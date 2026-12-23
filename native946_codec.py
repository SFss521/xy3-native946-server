"""Native field encodings recovered from the 3.0.946 protocol registry."""

import json
from pathlib import Path
from struct import pack
from time import time

from native946_game_login import message_id
from native946_login import string_field


SCHEMAS = json.loads(Path(__file__).with_name("native946_schema.json").read_text(encoding="utf-8"))
# 946 客户端 internal 表定义（bin_script.wdf 0x0027C88D）：
# weapon2_skill = { id:number, desc:string }；2171 c_war_start 第 10 项是它的动态数组。
SCHEMAS.setdefault("weapon2_skill", [["id", "number"], ["desc", "string"]])


def number(value):
    value = int(value)
    magnitude = abs(value)
    width = max(1, (magnitude.bit_length() + 7) // 8)
    if width > 5:
        raise ValueError("Native number is outside the supported range")
    return bytes([width * 2 + (value < 0)]) + magnitude.to_bytes(width, "little")


# 客户端 data_format 的变长整数只接受宽度 <= 2（首字节 < 6），超出就会整包解包失败。
# 本机昵称/靓号/头像 id 可能上万甚至上亿，这些结构统一压到 16 位，宁可变错也不能崩包。
CLAMP16 = {"friend_info"}
# 记录内某些 number 字段客户端只接受 <=2 字节：mail.date 用 4 字节 Unix 时间戳时
# 客户端 c_mail_read 报 `unpack table error key=date ... data_t->len < 6`，整包被丢弃，
# 好友栏图标闪但打不开留言（2026-12-15 实测）。按字段压到 16 位后再下发。
CLAMP_FIELDS = {"mail": frozenset({"date"})}


def record(kind, values, clamp=None):
    result = bytearray()
    for name, field_type in SCHEMAS[kind]:
        value = values.get(name, "" if field_type == "string" else [] if isinstance(field_type, list) else 0)
        if field_type == "number":
            limit = (kind in CLAMP16 if clamp is None else clamp) or name in CLAMP_FIELDS.get(kind, ())
            if limit and int(value) > 0xFFFF:
                value = int(value) & 0xFFFF
            result.extend(number(value))
        elif field_type == "string":
            result.extend(string_field(value))
        elif field_type == "byte":
            result.extend(pack("<B", value))
        elif field_type == "word":
            result.extend(pack("<H", value))
        else:
            result.extend(field(field_type, value))
    return bytes(result)


def field(kind, value):
    if isinstance(kind, (tuple, list)) and kind[0] == "fixed_array":
        if len(value) != kind[2]:
            raise ValueError("Native fixed array has the wrong size")
        return b"".join(field(kind[1], item) for item in value)
    if isinstance(kind, (tuple, list)) and kind[0] == "array":
        if len(value) > 254:
            raise ValueError("Native array is too long")
        return bytes([len(value)]) + b"".join(field(kind[1], item) for item in value)
    if kind == "number":
        return number(value)
    if kind == "string":
        return string_field(value)
    if kind == "byte":
        return pack("<B", value)
    if kind == "word":
        return pack("<H", value)
    return record(kind, value)


def packet(mid, types, values):
    if len(types) != len(values):
        raise ValueError("Native packet field count differs from registry")
    # c_sys_gnotify has two required fields in revision946. Legacy callers
    # use a text-only shorthand; complete it here so every such notification
    # still reaches the original renderer without an unpack failure.
    if mid==97 and list(types)==['string']:
        types=[*types,'number'];values=[*values,0]
    return message_id(mid) + b"".join(field(kind, value) for kind, value in zip(types, values))


def character_list(characters):
    if len(characters) > 6:
        raise ValueError("The local account character limit was exceeded")
    return (message_id(1012) + bytes([len(characters)])
            + b"".join(record("player_info", character) for character in characters))


def text_notice(text):
    """Nonblocking Chinese text in system chat, using the native text renderer.

    c_sys_gnotify (97) uses UGString's limited char/*.tcp sprite alphabet.
    c_sys_message (98) preserves arbitrary text, links and native markup.
    """
    return packet(98, ['string', 'string', 'number', 'number'], [text, '', 1, 0])


def public_chat_packet(channel, cid, name, text, *, icon=0, frame=0, showid=0,
                       icon_frame=0, jing=0, links='', server_name=''):
    """c_public_chat(95)：聊天窗口里带头像、头像框、称谓、境界的原生消息。

    c_sys_message(98) 只有一行文本，客户端不画头像；系统播报要显示玩家
    头像/头像框必须走这里。客户端 bin_script@0x1183A7 的 20 字段定义：
    channel,id,name,msg,item_links,os_time,sid,frame_id,showid,isniceid,jing,
    need_modification,return_state,match_space,icon,icon_frame,title,server_name,
    server_id,custom_data。第 8 字段是聊天称号框(frame_id)，第 16 字段才是
    头像框(icon_frame)；第 11 字段 jing 是化境天数，客户端 get_jing_emote
    会画成 #(700+jing) 的境界图（150 天=拾伍境拾天）。item_links 原样透传
    客户端 process_item_links 生成的链接表（如 {['1']='s100014',}），客户端
    按正文里的 [链接1:名称] 占位符渲染可点击的物品链接。server_name 留空，
    聊天行不再显示任何“本机”字样。
    """
    return packet(95, ['number'] * 2 + ['string'] * 3 + ['number'] * 4
                  + ['byte'] + ['number'] * 2 + ['byte'] * 2 + ['number'] * 2
                  + ['string'] * 2 + ['number', 'string'],
                  [channel, cid, name, text, links, int(time()), 0, frame, showid,
                   int(showid != 0 and showid != cid), jing, 0, 0, 0, icon,
                   icon_frame, '', server_name, 0, '{}'])


def screen_notice(text, *, optimize_display=False):
    """Show native rich text on screen. MessageBox logs it when dismissed."""
    return packet(100, ['string', 'number'], [text, int(optimize_display)])


def experience_notice_lines(experience, guardian_awards=(), *, highlighted=False):
    """Format the experience lines of a native MessageBox reward."""
    if highlighted:
        lines = [f'您获得#G{experience}#n经验'] if experience else []
        lines.extend(f'您的#G{name}#n获得#G{amount}#n经验'
                     for name, amount in guardian_awards if amount)
    else:
        lines = [f'你得到了{experience}点经验'] if experience else []
        lines.extend(f'你的守护{name}得到了{amount}经验'
                     for name, amount in guardian_awards if amount)
    return lines
