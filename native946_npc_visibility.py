"""Native NPCs that only exist while a task points at them.

The client tables place every 三界令 opponent and every 莲花洞 ring target on the
map as a normal NPC, so a town shows all of them at once. The task rows own the
same NPC id, therefore a target stays hidden until the player's own active task
names that (scene, npc) pair, and disappears again once the round is settled.
"""

from functools import lru_cache
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parent
VISIBILITY_VERSION = 1
# Optional local override: {"gated": [[scene, npc], ...], "resident": [[scene, npc], ...]}
# lets a specific town NPC join the task-only set (or stay on the map) without a code change.
OVERRIDES = ROOT/'native946_npc_visibility.json'


@lru_cache(maxsize=1)
def gated_pairs():
    """(scene, npc) pairs that are task targets rather than town residents."""
    pairs = set()
    sanjie = json.loads((ROOT/'native946_sanjie_data.json').read_text('utf8'))
    for tier in sanjie['tiers']:
        pairs.update((int(row['scene_id']), int(row['npc_id'])) for row in tier['targets'])
    lotus = json.loads((ROOT/'native946_lotus_data.json').read_text('utf8'))
    pairs.update((int(row['scene_id']), int(row['npc_id']))
                 for row in lotus['lotus']['ring_targets'])
    if OVERRIDES.exists():
        local = json.loads(OVERRIDES.read_text('utf8'))
        pairs.update(tuple(int(value) for value in row) for row in local.get('gated', ()))
        pairs.difference_update(tuple(int(value) for value in row) for row in local.get('resident', ()))
    return frozenset(pairs)


@lru_cache(maxsize=64)
def gated_in_scene(scene):
    return frozenset(nid for sid, nid in gated_pairs() if sid == scene)


@lru_cache(maxsize=1)
def linked_pairs():
    """Members that appear together with the task target that owns them.

    Local override format: {"linked": {"2001:4129": [[2001, 4130], ...]}}
    puts the rest of a formation (e.g. 四绝阵 刀绝陈昂) on the map at the same
    time as the row the player's task actually names.
    """
    if not OVERRIDES.exists():
        return {}
    local = json.loads(OVERRIDES.read_text('utf8'))
    linked = {}
    for key, rows in local.get('linked', {}).items():
        pair = tuple(int(value) for value in str(key).split(':'))
        linked.setdefault(pair, set()).update(tuple(int(value) for value in row) for row in rows)
    return {pair: frozenset(extra) for pair, extra in linked.items()}


def hidden_in_scene(scene, active):
    """Targets in this scene that the given active task rows do not point at."""
    gated = gated_in_scene(scene)
    if not gated:
        return frozenset()
    named = {(int(row['scene']), int(row['npc'])) for row in active}
    links = linked_pairs()
    for pair in tuple(named):
        named.update(links.get(pair, ()))
    return gated - {nid for sid, nid in named if sid == scene}
