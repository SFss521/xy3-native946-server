"""946 battle statistics, derived only from resolved rounds in the participant's current battle."""
from native946_codec import packet
from native946_story_comments import table_wire


FIELDS = ('Hurt', 'BeHurt', 'Cure', 'Seal', 'BeSeal', 'Teji', 'Weapon', 'Mibao', 'Kill', 'Die')
HURT_LAYOUT = ['number'] * 5 + ['string'] * 2
OPEN = packet(4426, HURT_LAYOUT, [0, 0, 0, 0, 0, '{}', '{}'])


class RoundStats:
    def __init__(self, fighters):
        self.values = {}
        self.guardians = {}
        self.commands = {}
        self.dead = {fid for fid,fighter in fighters.items() if fighter.get('hp',1)<=0}
        self.roster(fighters)

    def roster(self, fighters):
        for fighter in fighters.values():
            if fighter.get('kind') == 'pet' and fighter.get('owner') and fighter.get('type') and not fighter.get('removed'):
                self.guardians[fighter['id']] = (fighter['owner'], fighter['type'])

    def count(self, fighter, field, amount=1):
        if amount and fighter and fighter.get('kind') in ('hero', 'pet'):
            values = self.values.setdefault(fighter['id'], {})
            values[field] = values.get(field, 0) + amount

    def health(self, source, target, change):
        if change > 0:
            self.count(source, 'Cure', change)
        elif change < 0:
            self.count(target, 'BeHurt', -change)
            if source is not target:
                self.count(source, 'Hurt', -change)

    def control(self, source, target):
        self.count(source, 'Seal')
        self.count(target, 'BeSeal')

    def defeat(self, source, target):
        if target['id'] not in self.dead:
            self.dead.add(target['id'])
            self.count(target, 'Die')
            if source is not target:
                self.count(source, 'Kill')

    def publish(self, state, turn, fighters, orders):
        from native946_battle_actions import command_fields
        self.roster(fighters)
        for fid, fighter in fighters.items():
            if fighter.get('kind') != 'hero':
                continue
            order = orders.get(fid, {})
            if order:
                cmd, skill = command_fields(order)
                self.commands[fid] = dict(CmdId=cmd, SkillId=skill)
        state.setdefault('summary_rounds', {}).setdefault(turn, self)

    def __deepcopy__(self, memo):
        # Each object belongs to one Runtime and is frozen when the completed turn is published.
        return self


def user_rows(fighters):
    result = {1: {}, 2: {}}
    for fid, fighter in fighters.items():
        if fighter.get('kind') == 'hero':
            side = 1 if fighter['camp'] == 4 else 2
            result[side][fid] = dict(Name=fighter['name'], Icon=fighter['type'], School=fighter.get('school', 0))
    return result


def hurt_packet(state, users, objtype, requested, latest, winner):
    history = state.get('summary_rounds', {})
    values = {}
    turn = latest if requested == -2 else requested
    if objtype == 1:
        selected = history.values() if turn == -1 else (history[turn],) if turn in history else ()
        for side in users.values():
            for fid in side:
                values[fid] = {turn: dict.fromkeys(FIELDS, 0)}
        for row in selected:
            for fid, stats in row.values.items():
                if fid in values:
                    for field, amount in stats.items():
                        values[fid][turn][field] += amount
    else:
        for bout, row in history.items():
            for fid, (owner, species) in row.guardians.items():
                pets = values.setdefault(owner, {-1: {}})[-1]
                pet = pets.setdefault(fid, dict(Type=species, Bout=bout, Hurt=0, BeHurt=0))
                for field in ('Hurt', 'BeHurt'):
                    pet[field] += row.values.get(fid, {}).get(field, 0)
    display = latest if turn < 0 else turn
    return packet(4426, HURT_LAYOUT, [objtype, display, display, latest, winner, table_wire(users), table_wire(values)])


def winning_side(state):
    if 'winning_camp' in state:
        return {4: 1, 3: 2}.get(state['winning_camp'], 0)
    return 1 if state.get('victory') else 2 if state.get('defeat') else 0


def turn_update(runtime):
    return hurt_packet(runtime.state, user_rows(runtime.fighters), 1, runtime.round, runtime.round, winning_side(runtime.state))


def receive(game, mid, reader):
    first, second = reader.integer(), reader.integer()
    reader.finish()
    if not game.battle:
        raise ValueError('请在本人参战的战斗中查看统计。')
    shared = game.party_service.battles.get(game.character['id'])
    state = shared.state if shared else game.battle
    if shared:
        fighters = state['fighters']
    else:
        from native946_role_battle import solo_fighters
        fighters = solo_fighters(game)
    users = user_rows(fighters)
    history = state.get('summary_rounds', {})
    latest = max(history, default=0)
    winner = winning_side(state)
    if mid == 4427:
        if first < 1 or second < first or second - first >= 5 or second > latest:
            raise ValueError('每次可查最多五个已结束的回合。')
        commands = {}
        for bout in range(first, second + 1):
            row = history.get(bout)
            for side in users.values():
                for fid in side:
                    command = row.commands.get(fid) if row else None
                    commands.setdefault(fid, {})[bout] = command or dict(CmdId=0, SkillId=0)
        return packet(4425, ['number'] * 4 + ['string'], [first, second, latest, winner, table_wire(commands)])
    if (first == 1 and (second in (-2, -1) or second in history)) or (first == 2 and second == -1):
        return hurt_packet(state, users, first, second, latest, winner)
    raise ValueError('战斗统计的对象或回合无效。')
