"""万妖谷蓝叶、九张原版塔图与每场唯一的修行结算。"""
import json

from native946_canjun import CATALOG, FLOORS, FLOOR_NUMBER, KEY, NPC, POLICY, VALLEY, floor_of, panel, progress, threshold
from native946_codec import text_notice
from native946_role_systems import day, save
from native946_wilderness import WildBattle


def entry_floor(scene, nid):
    if (scene, nid) == (VALLEY, NPC):
        return 0
    floor = FLOOR_NUMBER.get(scene)
    if floor is None:
        return None
    if nid == 7211 + floor:
        return -1
    # 946 publishes the NPCs in source-scene order. Their captions name the adjacent terrain.
    steps = {7232: 1, 7233: 1, 7234: -1, 7235: -1, 7236: 1, 7237: -1, 7238: 1,
             7239: -1, 7240: 1, 7241: -1, 7242: 1, 7243: -1, 7244: 1,
             7245: -1, 7246: 1, 7247: -1}
    from native946_world import world
    if nid in steps and world().npc(scene, nid):
        return floor + steps[nid]
    return None


def eligible_floor(game, db):
    cid = game.progression.cid
    team = game.party_service.team(cid, db)
    if not team:
        return floor_of(progress(db, cid))
    member = next(m for m in team['members'] if m['character_id'] == cid)
    if member['away']:
        return floor_of(progress(db, cid))
    if team['leader_id'] != cid:
        raise ValueError('请由队长带队或暂离后进入。')
    return min(floor_of(progress(db, m['character_id'])) for m in team['members'] if not m['away'])


def at_npc(game, nid, action=None):
    from native946_npc_services import NpcServices
    svc = NpcServices(game)
    source = game.character['map_id']
    dest = entry_floor(source, nid)
    if dest is None:
        raise ValueError('请到对应的万妖塔守卫处办理。')
    svc.validate(nid)
    if action is None:
        if dest == 0:
            with game.progression.transaction(write=False) as db:
                maximum = floor_of(progress(db, game.progression.cid))
            choices = [('进入' + row['name'], i) for i, row in enumerate(FLOORS[:maximum], 1)]
            choices.append(('查看我的修行进度', 'view'))
        elif dest == -1:
            choices = [('返回长安', 'exit')]
        else:
            choices = [('前往' + FLOORS[dest - 1]['name'], dest)]
        return svc._menu(nid, '本服万妖塔。塔内行走遇敌，每日前60场胜利享受高额经验；跨层收益减半。',
                         [(name, dict(kind='canjun_tower', target=target)) for name, target in choices])
    if dest == 0 and action == 'view':
        with game.progression.transaction(write=False) as db:
            return game.close_npc_dialogue(), panel(db, game.progression.cid)
    if dest == -1 and action == 'exit':
        target, arrival = 2001, [258, 24]
    else:
        if type(action) is not int or action not in range(1, 10) or (dest not in (0, action)):
            raise ValueError('无效的塔层。')
        with game.progression.transaction(write=False) as db:
            if action > eligible_floor(game, db):
                raise ValueError('队内有角色尚未解锁这层万妖塔。')
        row = FLOORS[action - 1]
        target, arrival = row['scene'], row['arrival']
    return game.change_scene(dict(id='canjun_tower', to=target, arrival=arrival), (source, nid, target))


def zone(scene):
    floor = FLOOR_NUMBER[scene]
    enemies = [dict(type=kind, name=row['name'] + '幻影', guardian_type=0)
               for kind, row in CATALOG.items() if row['floor'] == floor]
    return dict(scene=scene, scene_name=FLOORS[floor - 1]['name'], canjun_floor=floor,
                levels=[8 + 10 * floor, 12 + 10 * floor], enemies=enemies, immediate_defeat=True)


def earnings(record, floor):
    percent = 100 if record['wins'] < 60 else POLICY['late_percent']
    if floor != floor_of(record):
        percent = percent * POLICY['other_floor_percent'] // 100
    return (max(1, POLICY['training_victory'] * floor * percent // 100),
            max(1, POLICY['experience_victory'] * floor * percent // 100))


def advance(record, xp):
    if record['stage'] < 81:
        record['exp'] += xp
    while record['stage'] < 81 and record['exp'] >= threshold(record):
        record['exp'] -= threshold(record)
        record['stage'] += 1
    if record['stage'] == 81:
        record['exp'] = 0


class CanjunBattle(WildBattle):
    def settle(self, db, victory):
        if self.state['settled']:
            return
        from native946_temp_inventory import award
        floor = self.zone['canjun_floor']
        today = day()
        for cid, game in self.games.items():
            record = progress(db, cid)
            if record['day'] != today:
                record.update(day=today, wins=0)
            practice, xp = earnings(record, floor) if victory else (0, 0)
            key = f'canjun:{self.id}:{cid}'
            fresh = game.characters.settle_battle(game.progression.owner, cid, key, victory,
                                                  experience=xp, gold=0, advance_quest=False)
            if not fresh:
                continue
            if victory:
                record['wins'] += 1
                gained = 0 if record['stage'] == 81 else practice
                advance(record, practice)
                save(db, cid, KEY, record)
                paid = db.execute('SELECT experience FROM battle_results WHERE battle_id=? AND character_id=?',
                                  (key, cid)).fetchone()[0]
                reward = dict(experience=paid, guardian_experience=0, training=gained)
                if record['wins'] <= 60 and record['wins'] % POLICY['reward_every'] == 0:
                    drops = {POLICY['reward_item']: 1}
                    reward['loot_delivery'] = award(db, game.progression, key, drops, offline=self.service.online(cid) is None)
                self.state.setdefault('rewards', {})[cid] = reward
            for pet in self.state['participants'][cid].values():
                game.summons.settle(pet['id'], self.id, pet['hp'], pet['mp'], victory, experience=0)
        self.state['settled'] = True

    def finish_messages(self, cid, victory):
        reward = self.state.get('rewards', {}).get(cid)
        if not reward:
            return (text_notice('已离开万妖塔战斗。'),)
        return (*super().finish_messages(cid, victory), text_notice(f"本场获得万妖塔修行经验{reward['training']}。"))
