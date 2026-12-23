"""内丹触发特效 — 使用客户端原生 2156 c_play_fighter_effect 通道。

客户端逆向（3.0.946，client-946）：
- 协议 2156 c_play_fighter_effect(fighter_id, effect) 在
  bin_script.wdf @0x156C167 proto[21] 注册为 WAR_PROCESSOR insert_cmd
  'do_play_fighter_effect'（顶层命令，不依赖 2126 动作窗口）。
- do_play_fighter_effect（0x1446D53 proto[51]）取 fighter_id 的对象，
  调用 Fighter:play_effect(effect)（0x13BA265 proto[49]），
  播放 string.format('status/%04d_1s.lua', effect)。
- status/%04d_1s.lua 内部再播 status/%04d/1210.tcp —— 与该内丹脚下光环
  是同一套原生特效资源，天然不带 2162 c_show_effect 的致命/狂暴 addon
  （ATTACK_EFFECT_KEY 只有 1=狂暴 / 2=致命 两个字效）。

资源号来自 infos.wdf @0xF27598 的 INFO_NEIDAN_RESOURCE_ID 表（原生 17 种
内丹 × 4 阶段，按系列分组）。阶段 = 内丹转生次数 + 1（1..4）。
内丹效果变更后只发本光效，不再掷致命/狂暴，也不放大伤害。
"""
from native946_codec import packet

# client-946/resource/infos.wdf @0xF27598 INFO_NEIDAN_RESOURCE_ID（反汇编原样导出）
# 每个内丹系列共享 4 个阶段资源：1=未转生 2=一转 3=二转 4=三转。
RESOURCE_ID = {
    201: {1: 1310, 2: 1311, 3: 1312, 4: 1317},
    202: {1: 1310, 2: 1311, 3: 1312, 4: 1317},
    203: {1: 1310, 2: 1311, 3: 1312, 4: 1317},
    204: {1: 1310, 2: 1311, 3: 1312, 4: 1317},
    211: {1: 1307, 2: 1308, 3: 1309, 4: 1316},
    212: {1: 1307, 2: 1308, 3: 1309, 4: 1316},
    213: {1: 1307, 2: 1308, 3: 1309, 4: 1316},
    214: {1: 1307, 2: 1308, 3: 1309, 4: 1316},
    221: {1: 1301, 2: 1302, 3: 1303, 4: 1314},
    222: {1: 1301, 2: 1302, 3: 1303, 4: 1314},
    223: {1: 1301, 2: 1302, 3: 1303, 4: 1314},
    224: {1: 1301, 2: 1302, 3: 1303, 4: 1314},
    231: {1: 1304, 2: 1305, 3: 1306, 4: 1315},
    232: {1: 1304, 2: 1305, 3: 1306, 4: 1315},
    233: {1: 1304, 2: 1305, 3: 1306, 4: 1315},
    234: {1: 1304, 2: 1305, 3: 1306, 4: 1315},
    235: {1: 1304, 2: 1305, 3: 1306, 4: 1315},
}

C_N_PLAY_FIGHTER_EFFECT = 2156


def effect_resource(kind, rebirth=0):
    """返回内丹对应的原生光效资源号（status/%04d_1s.lua 的 %04d）。"""
    row = RESOURCE_ID.get(int(kind))
    if row is None:
        return None
    stage = max(1, min(4, int(rebirth or 0) + 1))
    return row.get(stage, row[1])


def vfx_packet(fighter_id, kind, rebirth=0):
    """构造内丹触发特效包 2156 c_play_fighter_effect(fighter_id, effect)。

    返回 None 表示该 kind 没有原生光效资源，不发包。
    """
    resource = effect_resource(kind, rebirth)
    if resource is None:
        return None
    return packet(C_N_PLAY_FIGHTER_EFFECT, ['number', 'number'], [fighter_id, resource])
