"""Native world gameplay and isolated practice fixtures."""

from secrets import token_hex
from math import ceil
from struct import pack, unpack
from time import monotonic,sleep
import sys
from importlib import reload
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from sqlite3 import IntegrityError

from native946_codec import experience_notice_lines, packet, screen_notice, text_notice
from native946_codec import SCHEMAS as _live_schemas
if 'fashion_dye_info' not in _live_schemas:
    import json
    from pathlib import Path
    _live_schemas.update(json.loads(Path(__file__).with_name('native946_schema.json').read_text('utf8')))
from native946_map import load_map
from native946_storage import StorageBusy, transaction as storage_transaction

for _league_module in ('native946_guild_war_league','native946_guild_war_panels'):
    if _league_module in sys.modules:
        reload(sys.modules[_league_module])

for _daily_module in ('native946_daily_contracts','native946_trade_run','native946_escort_daily',
                      'native946_xiliang_bounty','native946_palace_errand'):
    if _daily_module in sys.modules:
        reload(sys.modules[_daily_module])

_login_rewards = sys.modules.get('native946_daily_login_rewards')
if _login_rewards is not None and not hasattr(_login_rewards,'NEWS_REQUESTS'):
    reload(_login_rewards)

for _feature in ('native946_guardian_furnace','native946_trial_gift','native946_battle_pass','native946_fashion_colors','native946_house_treasures','native946_house_furniture','native946_home_furnace','native946_zodiac_idioms','native946_friend_recommendation','native946_wedding_parade','native946_wedding_banquet','native946_afei_society','native946_wedding','native946_multi_guardian','native946_battle_plans','native946_tianpeng_roll','native946_race_fabao_battle','native946_fight_summary','native946_war_view','native946_canjun','native946_canjun_skills','native946_canjun_roster','native946_canjun_tower','native946_guardian_storage','native946_mount_synergy','native946_guild_war_teams','native946_guild_war_duels','native946_guild_war','native946_chat_links','native946_rank_profiles','native946_artifact_combat','native946_artifact_workbench','native946_artifact_training','native946_artifact_plans','native946_guild_exchange','native946_guild_warehouse','native946_house_notes','native946_garden','native946_community','native946_dating','native946_old_rankings','native946_mentorship','native946_liunian_tower','native946_gathering','native946_shop_transfers','native946_guardian_merit','native946_counter_pages','native946_counter_queries','native946_chamber_market','native946_fairy_spirit','native946_fairy_forge','native946_growth_assessment','native946_hero_titles','native946_server_benefits','native946_benefit_ranks','native946_weekly_blessing','native946_team_platform','native946_child_halos','native946_child_fashion','native946_reserve_food','native946_role_artifacts','native946_shangyu','native946_song_fireworks','native946_membership_rewards','native946_guild_redpacks','native946_equipment_atlas','native946_fixed_recruit','native946_item_chamber','native946_featured_signin','native946_forum','native946_reward_mail','native946_farm_settlement','native946_farm','native946_legacy_transform','native946_realm_help','native946_replays','native946_guild_announcements','native946_realm_membership','native946_story_comments','native946_panel_settings','native946_guild_preferences','native946_guardian_assist_roster','native946_friend_directory','native946_fashion_selection','native946_national_day_painting','native946_guardian_chamber'):
    if _feature in sys.modules:
        reload(sys.modules[_feature])

_durable_writer = sys.modules.get('native946_durable_writer')
if _durable_writer is not None and not hasattr(_durable_writer.DurableWriter, 'flush_idle'):
    reload(_durable_writer).refresh_registered_writers()

# The listener warms world data before it loads the gameplay module.
_world = sys.modules.get('native946_world')
if _world is not None and getattr(_world, 'NPC_VISIBILITY_VERSION', 0) < 1:
    reload(_world)
if _world is not None and _world.world().data.get('route_revision', 0) < 1:
    _world.world.cache_clear()
    _world.world().warm()

import native946_battle_actions as _battle_actions
if getattr(_battle_actions,'REFERENCE_WIRE_VERSION',0)<16:reload(_battle_actions)
from native946_battle_actions import BattleActions, round_start_packets
_innate_effects=sys.modules.get('native946_innate_effects')
if _innate_effects is not None and getattr(_innate_effects,'WIRE_VERSION',0)<10:reload(_innate_effects)
_innate_training=sys.modules.get('native946_innate_training')
if _innate_training is not None and getattr(_innate_training,'WIRE_VERSION',0)<10:reload(_innate_training)
for _mount_module in ('native946_mount_growth', 'native946_mount_mastery', 'native946_mount_combat'):
    _mount_entry = sys.modules.get(_mount_module)
    minimum=(2 if _mount_module=='native946_mount_mastery' else
             9 if _mount_module=='native946_mount_growth' else
             12 if _mount_module=='native946_mount_combat' else 4)
    if _mount_entry is not None and getattr(_mount_entry, 'WIRE_VERSION', 0) < minimum:
        reload(_mount_entry)
_mount_stunts=sys.modules.get('native946_mount_stunts')
if _mount_stunts is not None and getattr(_mount_stunts,'WIRE_VERSION',0)<8:reload(_mount_stunts)
_role_battle=sys.modules.get('native946_role_battle')
if _role_battle is not None and (getattr(_role_battle,'GUARDIAN_PASSIVE_WIRE_VERSION',0)<4 or getattr(_role_battle,'PRESENTATION_WIRE_VERSION',0)<4 or getattr(_role_battle,'WIRE_VERSION',0)<29 or getattr(_role_battle,'MEDICINE_WIRE_VERSION',0)<1):reload(_role_battle)
_race_fabao_battle=sys.modules.get('native946_race_fabao_battle')
if _race_fabao_battle is not None and getattr(_race_fabao_battle,'GUARDIAN_SEAL_WIRE_VERSION',0)<1:reload(_race_fabao_battle)
_bell=sys.modules.get('native946_zhuziguo_bell')
if _bell is not None and getattr(_bell,'PROTECTION_WIRE_VERSION',0)<1:reload(_bell)
# The recommendation panel may have imported the old score handler at startup.
_liveness = sys.modules.get('native946_liveness')
_liveness_stale = _liveness is not None and getattr(_liveness, 'WIRE_VERSION', 0) < 3
if _liveness_stale:
    reload(_liveness)
_task_recommendations = sys.modules.get('native946_task_recommendations')
_observed_queries = sys.modules.get('native946_observed_requests')
if _observed_queries is not None and not hasattr(_observed_queries,'profile_details'):
    reload(_observed_queries)
if _task_recommendations is not None and (
        _liveness_stale or getattr(_task_recommendations, 'WIRE_VERSION', 0) < 6):
    reload(_task_recommendations)

# The existing controller reloads this module on its owning socket thread.
# Refresh already imported reference features without replacing sessions,
# controllers or party registries. Cold starts import these modules normally.
_realm_gems=sys.modules.get('native946_jing_gems')
_realm_gems_stale=_realm_gems is not None and getattr(_realm_gems,'REFERENCE_WIRE_VERSION',0)<1
if _realm_gems_stale:reload(_realm_gems)
_ornaments=sys.modules.get('native946_guardian_ornaments')
if _ornaments is not None and (_realm_gems_stale or getattr(_ornaments,'REFERENCE_WIRE_VERSION',0)<1):reload(_ornaments)
_guilds=sys.modules.get('native946_guilds')
if _guilds is not None and getattr(_guilds,'REFERENCE_WIRE_VERSION',0)<8:reload(_guilds)

_shops=sys.modules.get('native946_shops')
if _shops is not None and getattr(_shops,'REFERENCE_WIRE_VERSION',0)<12:reload(_shops)
_guardian_xp_forge=sys.modules.get('native946_guardian_xp_forge')
if _guardian_xp_forge is not None and getattr(_guardian_xp_forge,'REFERENCE_WIRE_VERSION',0)<1:reload(_guardian_xp_forge)
_growth_guide=sys.modules.get('native946_growth_guide')
if _growth_guide is not None and getattr(_growth_guide,'REFERENCE_WIRE_VERSION',0)<1:reload(_growth_guide)
_growth_battle=sys.modules.get('native946_growth_battle')
if _growth_battle is not None and getattr(_growth_battle,'ICON_LIST_VERSION',0)<4:reload(_growth_battle)
_local_queries = sys.modules.get('native946_local_queries')
if _local_queries is not None and 3027 not in _local_queries.REQUESTS:
    reload(_local_queries)
_reserve_food = sys.modules.get('native946_reserve_food')
if _reserve_food is not None and getattr(_reserve_food, 'SLOT_STORAGE_VERSION', 0) < 1:
    reload(_reserve_food)
for _feature in ('native946_book_combat','native946_refinement','native946_fashion_refinement','native946_fashion','native946_cosmetics','native946_nice_ids','native946_mall_mounts','native946_mount_spaces','native946_hero_titles','native946_equipment','native946_party','native946_workshops','native946_crafting','native946_task_chain',
                 'native946_npc_quests','native946_pawnshop','native946_npc_services','native946_guardian_passives','native946_guardian_innate','native946_guardian_ui','native946_neidan','native946_neidan_legacy','native946_skillbooks','native946_guardian_magic','native946_guardian_lottery','native946_guardian_acquisition','native946_guardian_channels','native946_campaign','native946_court_npcs','native946_court_native'):
    _loaded=sys.modules.get(_feature)
    _battle_base_stale=(_feature=='native946_npc_quests' and _loaded is not None and
                       'native946_wilderness' in sys.modules and hasattr(_loaded,'QuestBattle') and
                       _loaded.QuestBattle.__bases__[0] is not sys.modules['native946_wilderness'].WildBattle)
    _minimum=5 if _feature=='native946_guardian_acquisition' else 5 if _feature=='native946_guardian_channels' else 5 if _feature=='native946_skillbooks' else 19 if _feature=='native946_guardian_ui' else 6 if _feature in ('native946_crafting','native946_party','native946_npc_services') else 5
    _minimum=3 if _feature=='native946_task_chain' else max(_minimum,{'native946_crafting':14,'native946_party':8,'native946_equipment':8,'native946_workshops':14,'native946_skillbooks':4,'native946_npc_quests':17}.get(_feature,0))
    if _feature=='native946_task_chain' and _loaded is not None and 'native946_wilderness' in sys.modules:
        _battle_base_stale=hasattr(_loaded,'ChainBattle') and _loaded.ChainBattle.__bases__[0] is not sys.modules['native946_wilderness'].WildBattle
    if _feature=='native946_guardian_magic':_minimum=6
    if _feature=='native946_guardian_passives':_minimum=2
    if _feature=='native946_guardian_innate':_minimum=3
    if _feature=='native946_campaign':
        _minimum=4
        if _loaded is not None and 'native946_wilderness' in sys.modules:
            _battle_base_stale=_loaded.CampaignBattle.__bases__[0] is not sys.modules['native946_wilderness'].WildBattle
    if _feature in ('native946_cosmetics','native946_hero_titles'):_minimum=2
    if _feature=='native946_fashion':_minimum=3
    if _feature in ('native946_refinement','native946_fashion_refinement','native946_nice_ids'):_minimum=1
    if _feature=='native946_mount_spaces':_minimum=4
    if _feature=='native946_fashion_refinement':_minimum=3
    if _feature=='native946_mall_mounts':_minimum=7
    if _feature=='native946_cosmetics':_minimum=10
    if _feature=='native946_pawnshop':_minimum=1
    if _feature=='native946_npc_services':_minimum=34
    if _feature=='native946_book_combat':_minimum=6
    if _feature=='native946_neidan':_minimum=4
    if _feature=='native946_neidan_legacy':_minimum=9
    if _feature=='native946_party':_minimum=45
    if _feature=='native946_guardian_lottery':_minimum=10
    elif _feature in ('native946_guardian_acquisition','native946_guardian_channels'):
        _minimum=max(_minimum,{'native946_guardian_acquisition':9,'native946_guardian_channels':5}[_feature])
    _inventory_pages_stale=(_feature=='native946_equipment' and _loaded is not None and getattr(_loaded,'INVENTORY_PAGE_VERSION',0)<1)
    _acquisition_exports_stale=(_feature=='native946_guardian_acquisition' and _loaded is not None and not hasattr(_loaded,'WRITES'))
    _gem_catalog_stale=_feature=='native946_cosmetics' and _realm_gems_stale
    _loaded_version=getattr(_loaded,'REFERENCE_WIRE_VERSION',0)
    if _loaded is not None and (_loaded_version<_minimum or _battle_base_stale or _inventory_pages_stale or _acquisition_exports_stale or _gem_catalog_stale):
        reload(_loaded)
        if _feature=='native946_party':
            with _loaded._LOCK:
                for _service in tuple(_loaded._SERVICES.values()):
                    _service.__class__=_loaded.PartyService
                    # Repair clients that were connected before the handoff fix.
                    if _loaded_version < 29:
                        for _game in tuple(_service.games.values()):
                            if _service.online(_game.character['id']) is _game:
                                _game._team_scene_resync_pending=True
                    if _loaded_version < 30:
                        for _game in tuple(_service.games.values()):
                            _pending_bonus = vars(_game).pop('_team_experience_popup', None)
                            if _pending_bonus:
                                _service.enqueue(_game, _pending_bonus[1])
                    if _loaded_version < 32:
                        for _game in tuple(_service.games.values()):
                            _cid = _game.character['id']
                            _leader = _game.character.get('team_leader', 0)
                            if (_leader and _leader != _cid and _service.online(_cid) is _game
                                    and not _loaded.in_team_range(_game, _service.online(_leader), 96)):
                                _game._team_scene_resync_pending = True

# Group constellation battles inherit WildBattle through AfeiBattle.
_group_battle = sys.modules.get('native946_constellation_battle')
if _group_battle is not None:
    from native946_wilderness import WildBattle as _wild_battle_base
    if _group_battle.GroupBattle.__mro__[2] is not _wild_battle_base:
        _afei_battle = sys.modules['native946_afei_expansion']
        if _afei_battle.AfeiBattle.__bases__[0] is not _wild_battle_base:
            reload(_afei_battle)
        reload(_group_battle)

for _feature in ('native946_gear_services','native946_gear_sockets','native946_guardian_equipment'):
    _loaded=sys.modules.get(_feature)
    _minimum_version={'native946_gear_services':4,'native946_gear_sockets':3,'native946_guardian_equipment':9}[_feature]
    if _loaded is not None and (_realm_gems_stale or getattr(_loaded,'REFERENCE_WIRE_VERSION',0)<_minimum_version):reload(_loaded)
for _feature in ('native946_gear_enhancements','native946_fobao'):
    _loaded=sys.modules.get(_feature)
    if _loaded is not None and getattr(_loaded,'REFERENCE_WIRE_VERSION',0)<2:
        reload(_loaded)
        for _base in ('native946_inventory_features','native946_progression'):
            _owner=sys.modules.get(_base)
            if _owner is not None and hasattr(_owner,'DATA'):
                for _kind,_meta in _loaded.ITEMS.items():
                    _owner.DATA['items'].setdefault(_kind,_meta)
_guardian_score=sys.modules.get('native946_guardian_score')
if _guardian_score is not None:reload(_guardian_score)

# Progression can have been reloaded before the feature modules by the
# existing controller. Merge newly verified item identities into that same
# module so an online session can serialize new drops without reconnecting.
_inventory=sys.modules.get('native946_inventory')
if _inventory is not None and getattr(_inventory,'WIRE_VERSION',0)<11:
    for _name in ('native946_role_battle','native946_role_systems','native946_lineups','native946_role_artifacts','native946_role_growth','native946_role_arts','native946_role_society','native946_role_city_war','native946_role_baby_tools','native946_role_honors','native946_combat_control','native946_hero_page','native946_hero_extra_points','native946_hero_resistance','native946_hero_titles','native946_inventory_features','native946_lua_values','native946_equipment_plans','native946_transform','native946_fishing','native946_quick_glyphs'):
        if _name in sys.modules:reload(sys.modules[_name])
    import native946_inventory_locks
    reload(native946_inventory_locks);reload(_inventory)
_progression=sys.modules.get('native946_progression')
if _realm_gems_stale and _progression is not None:
    for _kind,_meta in _realm_gems.DATA['items'].items():
        _progression.DATA['items'].setdefault(_kind,_meta)
_equipment=sys.modules.get('native946_equipment')
if _progression is not None and _equipment is not None and hasattr(_progression,'DATA'):
    for _kind,_meta in _equipment.DATA['reward_metadata'].items():
        _progression.DATA['items'].setdefault(_kind,_meta)
_guardian_acquisition=sys.modules.get('native946_guardian_acquisition')
if _progression is not None and _guardian_acquisition is not None and hasattr(_progression,'DATA'):
    _progression.DATA['items'].update(_guardian_acquisition.ITEMS)
if _progression is not None and hasattr(_progression,'DATA'):
    from native946_anniversary_cards import ITEMS as _anniversary_items
    _progression.DATA['items'].update(_anniversary_items)
    from native946_home_furnace import CATALOG as _furnace_catalog
    from native946_inventory_features import DATA as _furnace_inventory
    from native946_house_furniture import ITEMS as _furniture_items
    for _id,_furnishing in _furniture_items.items():
        _furnace_inventory['items'].setdefault(str(_id),_furnishing['meta'])
        _progression.DATA['items'].setdefault(str(_id),_furnishing['meta'])
    from native946_trial_gift import DATA as _trial_gifts
    for _kind,_meta in _trial_gifts['items'].items():
        _furnace_inventory['items'].setdefault(_kind,_meta)
        _progression.DATA['items'].setdefault(_kind,_meta)
    from native946_battle_pass import DATA as _scrolls
    for _kind,_meta in _scrolls['items'].items():
        _furnace_inventory['items'].setdefault(_kind,_meta)
        _progression.DATA['items'].setdefault(_kind,_meta)
    from native946_fashion_colors import DATA as _garments
    for _kind,_meta in _garments['materials'].items():
        _furnace_inventory['items'].setdefault(_kind,_meta)
        _progression.DATA['items'].setdefault(_kind,_meta)
    from native946_house_treasures import CATALOG as _treasures
    for _kind,_meta in _treasures['items'].items():
        _furnace_inventory['items'].setdefault(_kind,_meta)
        _progression.DATA['items'].setdefault(_kind,_meta)
    for _kind,_meta in _furnace_catalog['items'].items():
        _furnace_inventory['items'].setdefault(_kind,_meta)
        _progression.DATA['items'].setdefault(_kind,_meta)
    if _shops is not None:
        from native946_inventory_features import DATA as _feature_inventory
        _feature_inventory['items'].update(_shops.WEDDING_ITEMS)
        _progression.DATA['items'].update(_shops.WEDDING_ITEMS)
if _progression is not None and _shops is not None:
    for _kind,_meta in _shops.ITEMS.items():_progression.DATA['items'].setdefault(_kind,_meta)

# Upgrade the already-enabled diagnostic adapter through the existing reload
# command. This does not recreate its controller, token, queues or game socket.
_adapter=sys.modules.get('native946_control')
if _adapter is not None and (getattr(_adapter,'BACKGROUND_WIRE_VERSION',0)<21 or getattr(_adapter,'HERO_PAGE_RELOAD_VERSION',0)<10):
    reload(_adapter)
    import native946_refinement
    reload(native946_refinement)
    import native946_fashion_shop
    reload(native946_fashion_shop)
    import native946_mall_uses,native946_cosmetics,native946_progression,native946_characters,native946_acceptance,native946_tasks,native946_activities
    import native946_mall_guardians,native946_mall_bags,native946_mall_checkout,native946_mall_carving,native946_mall_portraits
    for _module in (native946_mall_guardians,native946_mall_bags,native946_mall_checkout,native946_mall_carving,native946_mall_portraits,native946_mall_uses,native946_cosmetics,native946_progression,native946_characters,native946_acceptance,native946_tasks,native946_activities):reload(_module)
    if 'server' in sys.modules:reload(sys.modules['server'])
    from native946_runtime import install_live_adapter
    from native946_connections import install_legacy_storage_adapter
    install_legacy_storage_adapter()
    install_live_adapter()


TRAINER_ID = 900001
ENEMY_ID = 900002
# 战斗内怪物/守护的名牌档位：借客户端字体表里玩家永远走不到的第 3 转档
# （HERO_3_0），由 native946_client_stage 把它染成黄色。
# 2026-12-13 实测：先试过「转生 2 + 品阶 3」，客户端截图取色是 30EEFF，也就是
# HERO_2_0 —— 客户端对非玩家单位只认品阶 0/1/2（品阶 3 直接落到 0），
# 「化境」那一档在战斗里取不到。转生档才是唯一能挪的：服务端 wire_stage 的
# 转生上限是 2（native946_neidan 里 0<=rebirth<=2），HERO_3_0 永远没有玩家用。
NON_PLAYER_NAME_TIER = 3
NON_PLAYER_NAME_GRADE = 0
FIGHTER_TYPES = ["number"] * 24
FIGHTER_TYPES[3] = "string"
for index in (7, 8, 9, 17):
    FIGHTER_TYPES[index] = "byte"
# Native descriptor +56 is 3: the three dye bytes have no count prefix.
FIGHTER_TYPES[10] = ("fixed_array", "byte", 3)
NORMAL_ATTACK = 10
QUICK_MEDICINE_REQUESTS = {1412, 1489}


def numbers(mid, *values):
    return packet(mid, ["number"] * len(values), values)


class NativeGameplay(BattleActions):
    def __init__(self, character, characters, restore_scene, *, practice_trainer=False):
        self.character = character
        self.characters = characters
        self.restore_scene = restore_scene
        self.grid = load_map(character["map_id"])
        self.practice_trainer = practice_trainer
        self.npc_position = self.practice_npc_position()
        self.last_path = {(character["x"], character["y"])}
        self.last_event = None
        self.dialog_open = False
        self.battle = None
        self.dialog_actions = []
        self.dialog_npc = None
        self._world_visible=set()
        self._world_bucket=None
        self._arrival_guard=None
        self._last_transition=None
        self.world_version=1
        self.ensure_progression()
        from native946_cosmetics import Cosmetics
        Cosmetics(self).refresh()
        # 进场时角色对象就是按当前外观建的，先把这份外观记成已下发，
        # 之后第一次换光环/足迹才能比对出差异并即时重建。
        self._published_cosmetic_appearance=dict(self.character.get('appearance') or {})
        from native946_world import world
        catalog = world()
        sid, x, y = character['map_id'], character['x'], character['y']
        closed = catalog.closed_event_npcs(sid) | self.hidden_quest_npcs(sid)
        self._world_visible = set(catalog.nearby(sid, x, y)) - closed
        self._world_bucket = (sid, x//16, y//16, closed, catalog.directions(sid))
        from native946_party import service
        from native946_temp_inventory import open_session
        party = service(characters.database)
        open_session(self.progression)
        party.attach(self)

    def ensure_progression(self):
        if getattr(self,'world_version',0)!=1:
            self.grid=load_map(self.character['map_id'])
            self.npc_position=self.practice_npc_position()
            self.dialog_npc=None;self.dialog_open=False
            self._world_visible=set();self._world_bucket=None
            self._arrival_guard=None;self._last_transition=None;self.world_version=1
        if getattr(self.characters,'storage_version',0)<7:
            import native946_characters
            reload(native946_characters)
            self.characters.__class__=native946_characters.Characters
        from native946_inventory import WIRE_VERSION as INVENTORY_CONTROLS_VERSION
        if (not hasattr(self,'progression') or getattr(self.progression,'wire_version',0)!=4
                or getattr(self.progression,'cosmetic_storage_version',0)!=5
                or getattr(self.progression,'refinement_storage_version',0)!=4
                or getattr(self.progression,'inventory_controls_version',0)!=INVENTORY_CONTROLS_VERSION
                or getattr(self.progression,'chain_version',0)!=1):
            from native946_progression import Progression
            known=getattr(getattr(self,'progression',None),'known_items',set())
            self.progression = Progression(self.characters.database, self.character['owner'], self.character['id'])
            self.progression.known_items=known
        if not hasattr(self, 'dialog_actions'):
            self.dialog_actions = []
        self.progression.practice_trainer = getattr(self, 'practice_trainer', False)
        from native946_summons import WIRE_VERSION as SUMMON_WIRE_VERSION
        if not hasattr(self, 'summons') or getattr(self.summons,'wire_version',0) != SUMMON_WIRE_VERSION:
            from native946_summons import Summons
            summons = Summons(self.progression)
            summons.reconcile_levels()
            self.summons = summons
        self.summons.progression=self.progression
        self.progression._cache_enabled=bool(getattr(self.characters,'runtime_caching',False))
        from native946_guardian_jing import migrate_all
        migrate_all(self.progression)

    def sync_progression(self):
        self.ensure_progression()
        with storage_transaction(self.characters.database) as db:
            from native946_battle_plans import blessing as battle_plan_blessing
            pets=self.summons.snapshot()
            from native946_cosmetics import Cosmetics
            from native946_mall_uses import MallUses
            from native946_guardian_lottery import GuardianLottery
            from native946_growth_battle import GrowthBattle
            from native946_premium_items import sync_auto_medical
            from native946_experience_charm import status as charm_status
            from native946_reserve_food import sync as reserve_packet
            active = next((pet for pet in pets if pet['fight']), None)
            from native946_trial_gift import login as trial_icon
            from native946_friend_recommendation import SHORTCUT as FIND_FRIEND
            return (packet(3900,['byte','byte','number'],[FIND_FRIEND,1,0]),*trial_icon(db,self),*self.progression.sync(), *self.summons.sync(pets), *self.sync_summon_scene(pets),
                    reserve_packet(self, active), *sync_auto_medical(self, force=True), *charm_status(self), *battle_plan_blessing(db,self.progression.cid),
                    *Cosmetics(self).currency_packets(), *Cosmetics(self).visual_packets(), *MallUses(self).sync(),
                    *GuardianLottery(self).entry_packets(include_icon=False), *GrowthBattle(self).entry_packets())

    def auto_level(self):
        increased = self.progression.auto_level()
        if increased:
            s = self.progression.snapshot()
            self.character.update(level=s['level'], experience=s['experience'], gold=s['gold'])
            self.summons.reconcile_levels()
        return increased

    def practice_npc_position(self):
        if getattr(self, 'practice_trainer', False) and self.character['map_id'] == 2001:
            return self.grid.nearby(300, 210)
        return None

    def navigate_to_trainer(self):
        if self.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if not getattr(self, 'practice_trainer', False) or self.npc_position is None:
            raise ValueError('训练入口只在独立测试中开放。')
        from native946_navigation import npc_auto_trace
        x,y=self.npc_position
        if not self.grid.walkable(x,y):raise ValueError('目标附近没有可走位置。')
        self.last_event={'action':'native_navigation_started','npc_id':TRAINER_ID,'target':[x,y]}
        return npc_auto_trace(self.character['map_id'],x,y,TRAINER_ID,'本机教头')

    def sync_summon_scene(self,pets=None):
        if self.battle is not None:
            return ()
        previous = getattr(self, '_shown_summon_id', None)
        if pets is None:pets=self.summons.snapshot()
        shown = next((s for s in pets if s['show']), None)
        self._shown_summon_id = shown['id'] if shown else None
        packets = [numbers(1604, previous)] if previous else []
        if shown:
            x,y = self.grid.nearest_walkable(self.character['x']-2, self.character['y'])
            npc = dict(id=shown['id'], name=shown['name'], title='守护', type=shown['show_type'],
                       weapon_color=shown['weapon_color'],
                       class_type=1, x=x*20, y=y*20, dir=4, layer=1, member_click=0)
            npc.update({k:shown.get(k,0) for k in ('color1','color2','color3','halo','foot_halo')})
            packets.extend((packet(1589,['oci_npc'],[npc]),numbers(1605,shown['id'],self.character['id'],96)))
        return tuple(packets)

    def trainer_packet(self):
        if not getattr(self, 'practice_trainer', False) or self.npc_position is None:return None
        x, y = self.npc_position
        npc = {"id": TRAINER_ID, "name": "本机教头", "title": "切磋训练",
               "type": 311, "class_type": 1, "x": x * 20, "y": y * 20, "dir": 4, "layer": 1,
               "member_click": 1}
        return packet(1589, ["oci_npc"], [npc])

    def menu(self, message, options=(), npc_id=None, *, speaker=None):
        previous = self.dialog_npc
        if npc_id is None:
            npc_id = TRAINER_ID if getattr(self, 'practice_trainer', False) else (previous or self.character['id'])
        # 1025 的 chat.speaker 决定客户端取谁的立绘（dlg_npc_chat 用 photo/230x240/...），
        # speaker=0 就没有立绘。不显式指定时跟随当前对话 NPC；旁白可显式传 speaker=0。
        if speaker is None:
            speaker = npc_id if npc_id and npc_id != self.character['id'] else 0
        self.dialog_open = bool(options)
        self.dialog_npc=npc_id
        reply = packet(1025, [("array", "npc_chat"), ("array", "string"), "number", "number"],
                       [[{"chat_msg": message, "speaker": speaker}], list(options), npc_id,1])
        if npc_id == self.character['id']:
            # 玩家本人开口：先关掉上一个 NPC 的对话窗再开，避免沿用旧立绘。
            return (packet(1183, ['string'], ['dlg_npc_chat']), reply)
        return reply

    def close_npc_dialogue(self):
        self.dialog_open = False
        self.dialog_actions = []
        self.dialog_npc = None
        return packet(1183, ['string'], ['dlg_npc_chat'])

    def append_npc_menu_option(self, nid, reply, label, action):
        from native946_game_login import message_id
        from native946_login import MessageReader

        if not isinstance(reply, bytes) or not reply.startswith(message_id(1025)):
            return reply
        reader = MessageReader(reply[3:])
        chats = [dict(chat_msg=reader.string().decode('gb18030'), speaker=reader.integer())
                 for _ in range(reader.take(1)[0])]
        options = [reader.string().decode('gb18030') for _ in range(reader.take(1)[0])]
        callback, flag = reader.integer(), reader.integer()
        reader.finish()
        if callback != nid or len(options) != len(self.dialog_actions) or len(options) >= 254:
            return reply
        options.append(label)
        self.dialog_actions.append(action)
        self.dialog_open = True
        return packet(1025, [('array', 'npc_chat'), ('array', 'string'), 'number', 'number'],
                      [chats, options, callback, flag])

    def hidden_quest_npcs(self, sid):
        """Quest targets stay off the scene until this player's task names them."""
        from native946_npc_visibility import gated_in_scene

        if not gated_in_scene(sid):
            return frozenset()
        from native946_npc_quests import Quests
        return Quests(self).hidden_npcs(sid)

    def sync_static_npcs(self, force=False, *, relocated=False):
        from native946_world import world
        catalog = world()
        sid, x, y = (self.character[k] for k in ('map_id', 'x', 'y'))
        closed = catalog.closed_event_npcs(sid) | self.hidden_quest_npcs(sid)
        directions = catalog.directions(sid)
        bucket = (sid, x//16, y//16, closed, directions)
        previous = self._world_bucket
        if not force and not relocated and bucket == previous:
            return ()
        visible = set() if force else self._world_visible
        nearby = set(catalog.nearby(sid, x, y)) - closed
        retained = {nid for nid in visible - closed if (npc := catalog.npc(sid, nid)) is not None and
                    max(abs(npc['x']//20-x), abs(npc['y']//20-y)) <= 96}
        # Existing connections may still have the four-field bucket from before a hot reload.
        previous_directions = previous[4] if previous and previous[0] == sid and len(previous) == 5 else {}
        refacing = {nid for nid in retained & (previous_directions.keys() | directions.keys())
                    if previous_directions.get(nid, 4) != directions.get(nid, 4)}
        # A forced resync keeps the client's earlier copy unless it is removed here,
        # so task targets that just closed must be named explicitly (1604).
        stale = ({nid for nid in self._world_visible - retained - nearby}
                 if previous and previous[0] == sid else set())
        packets = [numbers(1604, nid) for nid in sorted(stale | refacing)]
        packets.extend(catalog.npc_packet(sid, nid) for nid in sorted((nearby - retained) | refacing))
        self._world_visible = retained | nearby
        self._world_bucket = bucket
        if self.dialog_npc in closed:
            packets.append(self.close_expired_npc_dialog())
        return tuple(packets)

    def close_expired_npc_dialog(self):
        self.npc_service_session = None
        return self.close_npc_dialogue()

    def sync_world_npcs(self,force=False,*,relocated=False):
        previous = self._world_bucket
        packets = self.sync_static_npcs(force, relocated=relocated)
        if not force and not relocated and previous == self._world_bucket:
            return packets
        from native946_npc_quests import Quests
        from native946_fishing import Fishing
        from native946_star_challenge import StarChallenge
        from native946_afei_expansion import AfeiWorld
        from native946_constellations import Constellations
        from native946_timed_npcs import scene_packets as timed_npc_packets
        from native946_field_trials import FieldTrials
        from native946_daily_contracts import scene_packets as daily_scene
        return (*packets,*daily_scene(self,force or relocated),*Quests(self).scene_packets(force),*Fishing(self).scene_packets(force),
                *StarChallenge(self).scene_packets(force),*AfeiWorld(self).scene_packets(force),
                *Constellations(self).scene_packets(force),*timed_npc_packets(self,force),
                *FieldTrials(self).scene_packets(force))

    def scene_objects(self):
        from native946_world import world
        from native946_fishing import Fishing
        from native946_dungeon_routes import stage_guide
        from native946_calendar_activities import scene_guides as calendar_guides
        from native946_calendar_events import scene_objects as calendar_events
        from native946_faction_war import scene_objects as faction_war_scene
        from native946_liangyi import scene_guide as liangyi_guide
        from native946_player_market import scene_packets as market_scene
        from native946_farm import scene_packets as farm_scene
        from native946_community import scene_objects as housing_objects
        trainer=self.trainer_packet()
        from native946_garden import scene_objects as garden_objects
        from native946_house_furniture import scene_objects as interior_objects
        return (*housing_objects(self),*garden_objects(self),*interior_objects(self),*((trainer,) if trainer is not None else ()),*self.sync_world_npcs(force=True),
                *stage_guide(self), *calendar_guides(self), *calendar_events(self), *faction_war_scene(self), *liangyi_guide(self), *farm_scene(self),
                world().portal_packet(self.character['map_id']),
                *(self.party_service.scene_players(self) if hasattr(self,'party_service') else ()),
                *Fishing(self).scene_fishers(),*market_scene(self,force=True))

    def travel_scene_packets(self, *, reposition=False):
        from native946_cosmetics import Cosmetics
        from native946_fishing import Fishing

        with storage_transaction(self.characters.database):
            if reposition:
                c = self.character
                # 946 c_nobj_goto moves the existing hero and stands its waypoint at the destination.
                goto = packet(1606, ['number', 'word', 'word'], [c['id'], c['x'], c['y']])
                packets = (goto, *self.sync_world_npcs(relocated=True),
                           *self.party_service.scene_players(self, relocated=True),
                           *Fishing(self).scene_fishers(), *self.sync_summon_scene())
            else:
                packets = (*self.restore_scene(), *self.scene_objects(), *self.sync_summon_scene(),
                           *Cosmetics(self).visual_packets(scene_only=True))
        # 场景包先建自己、再建附近玩家；跟随队员收 2026 重新绑回队长对象的关系。
        service = getattr(self, 'party_service', None)
        if service is not None:
            packets = (*packets, *service.scene_link_packets(self))
        return packets

    def change_scene(self,route,request_key):
        if self.battle is not None:raise ValueError('战斗中不能传送。')
        from native946_player_market import stall_open
        if stall_open(self):raise ValueError('请先收摊再传送。')
        old=self.character['map_id'];target=route['to'];grid=load_map(target)
        x,y=route['arrival']
        if not grid.walkable(x,y):raise ValueError('目标落点暂时不可用。')
        revision=self.characters.change_scene(self.character['owner'],self.character['id'],old,target,x,y,
                                             self.character.get('position_revision',0))
        self.character.update(map_id=target,x=x,y=y,position_revision=revision)
        if old != target:
            self._encounter_steps = 0
        self.grid=grid;self.npc_position=self.practice_npc_position()
        self.dialog_open=False;self.dialog_actions=[];self.dialog_npc=None;self.npc_service_session=None
        self.last_path={(x,y)}
        # The native goto handler can refuse a team-controlled scene object.
        reposition = old == target and not self.character.get('team_leader')
        if not reposition:
            self._shown_summon_id=None
            self._world_visible=set();self._world_bucket=None
        self._arrival_guard=(x,y);self._last_transition=request_key
        self.last_event={'action':'scene_changed','from_scene':old,'to_scene':target,'position':[x,y],'route_id':route['id']}
        return (packet(1183,['string'],['dlg_npc_chat']),*self.travel_scene_packets(reposition=reposition))

    def world_npc_look(self,nid,*,include_mount_guide=True,include_school_visit=True):
        from native946_liunian_tower import NPC as TOWER_NPC,menu as tower_menu
        if nid==TOWER_NPC:return tower_menu(self)
        from native946_house_treasures import NPC as TREASURE_FORGE,menu as forge_house_treasures
        if nid==TREASURE_FORGE:return forge_house_treasures(self)
        from native946_canjun_tower import at_npc as canjun_npc, entry_floor
        if entry_floor(self.character['map_id'],nid) is not None:return canjun_npc(self,nid)
        from native946_timed_npcs import ENTRANCE_IDS, look as look_timed_npc
        if nid in ENTRANCE_IDS:return look_timed_npc(self,nid)
        from native946_world import SANJIE_TRANSPORT_NPC, world
        catalog = world()
        c = self.character
        # 四个特殊活动（科举考官、魏征、花十娘、镖局、藏宝点、镖队）以活动日历为准；
        # 原生考官表只在轮换日 21/22 的 10:00-20:00 出现，本机按日历放行。
        from native946_calendar_events import look as calendar_event_look
        stage = calendar_event_look(self, nid)
        if stage is not None:
            return stage
        from native946_faction_war import look as faction_war_look
        stage = faction_war_look(self, nid)
        if stage is not None:
            return stage
        if not catalog.event_npc_is_open(c['map_id'], nid):
            return None
        from native946_npc_quests import Quests
        from native946_dungeon_routes import DungeonRoute, ENTRY_KEYS
        from native946_farm import DOG as FARM_DOG, EXIT as FARM_EXIT, SCENE as FARM_SCENE, menu as farm_menu
        if c['map_id']==FARM_SCENE and nid in (FARM_DOG,FARM_EXIT):
            return farm_menu(self,nid)
        dungeon=DungeonRoute(self)
        stage=dungeon.look(nid)
        if stage is not None:return stage
        from native946_calendar_activities import guide_look as calendar_guide_look
        stage=calendar_guide_look(self,nid)
        if stage is not None:return stage
        from native946_liangyi import Liangyi, scene_contact
        if scene_contact(c['map_id'], nid):return Liangyi(self).stage_menu(nid)
        quests=Quests(self)
        if include_school_visit:
            visit=quests.visit_menu(nid)
            if visit is not None:return visit
        if not getattr(self,'_campaign_bypass',False):
            from native946_campaign import Campaign
            campaign=Campaign(self).look(nid)
            if campaign is not None:
                return dungeon.attach_entry(nid,campaign)
        from native946_task_chain import TaskChain
        chain=TaskChain(self).look(nid)
        if chain is not None:return chain
        task=quests.look(nid)
        if (c['map_id'],nid)==(2221,4544):
            return self.append_npc_menu_option(nid,task or quests.menu(catalog.npc(c['map_id'],nid)),'炼宝炉培养守护法宝',dict(kind='guardian_furnace_open'))
        if task is not None:return task
        from native946_field_trials import is_relic_npc, relic_look
        if is_relic_npc(nid):return relic_look(self,nid)
        # 百年后的来客的动态任务 NPC（圣血/鲁国公主）不在世界目录里。
        from native946_field_trials import is_visitor_dynamic_npc, menu as visitor_menu
        if is_visitor_dynamic_npc(nid):
            result = visitor_menu(self, dict(scene_id=c['map_id'], npc_id=nid, x=0, y=0))
            if result is not None:return result
        npc = catalog.npc(c['map_id'], nid)
        if npc is None:return None
        from native946_activity_entrances import base_config_menu

        base_menu = base_config_menu(self, npc)
        if base_menu is not None:
            return base_menu
        # 点 NPC 打开对话不再限制距离，同一场景内任意位置都可以直接交谈。
        if (c['map_id'],nid)==(2008,8011):
            from native946_trial_gift import menu as gift_menu
            return gift_menu(self)
        from native946_field_trials import menu as trial_menu
        trial=trial_menu(self,npc)
        if trial is not None:return trial
        from native946_local_guides import mount_option
        key = c['map_id'], nid
        from native946_guardian_merit import NPC as MERIT_NPC
        from native946_old_rankings import NPC as BILLBOARD_NPC
        from native946_replays import CLASSIC_NPC
        from native946_mentorship import NPC as MENTOR_REGISTRAR
        from native946_gathering import MASTER as GATHER_MASTER
        local_mount = mount_option(self, key) if include_mount_guide else None
        from native946_tasks import FIVE_AGGREGATES_NPC

        def with_npc_options(reply):
            reply=dungeon.attach_entry(nid,reply)
            if key==(2223,4671):reply=self.append_npc_menu_option(nid,reply,'购买庭院种子、幼仔和肥料',dict(kind='gardening',op='catalog'))
            if key==(2223,5094):reply=self.append_npc_menu_option(nid,reply,'加工庭院产物',dict(kind='gardening',op='exchange'))
            if key==(2223,4762):
                reply=self.append_npc_menu_option(nid,reply,'查找社区并进入',dict(kind='housing',op='search'))
                reply=self.append_npc_menu_option(nid,reply,'回自己的庭院',dict(kind='housing',op='yard'))
                reply=self.append_npc_menu_option(nid,reply,'全区种养事件',dict(kind='housing',op='events'))
                reply=self.append_npc_menu_option(nid,reply,'查看在线好友庭院',dict(kind='housing',op='friend_events'))
            if key==(2223,4765):reply=self.append_npc_menu_option(nid,reply,'100三界令兑换人间房契',dict(kind='housing',op='deed'))
            if key in ((2001,1064),(2009,2100)):
                reply=self.append_npc_menu_option(nid,reply,'本服生肖贺岁重温',dict(kind='zodiac_idiom',op='entry'))
            if key==(2008,6712):reply=self.append_npc_menu_option(nid,reply,'推荐好友和积分兑换',dict(kind='refer_friend',op='entry'))
            if key in ((2001,1152),(2090,1529)):
                label,op=('第一楼佳囍盛宴','entry') if key==(2001,1152) else ('喜宴散席，返回长安','exit')
                reply=self.append_npc_menu_option(nid,reply,label,dict(kind='banquet',op=op))
                if key==(2090,1529):reply=self.append_npc_menu_option(nid,reply,'领取本场婚宴红包',dict(kind='banquet',op='claim'))
            if key==BILLBOARD_NPC:reply=self.append_npc_menu_option(nid,reply,'查看本服九项排行榜',dict(kind='legacy_billboard'))
            if key==CLASSIC_NPC:reply=self.append_npc_menu_option(nid,reply,'浏览本服旧版录像目录',dict(kind='classic_recordings'))
            if key==MENTOR_REGISTRAR:reply=self.append_npc_menu_option(nid,reply,'国子监师徒名册与拜师',dict(kind='mentorship'))
            if key==GATHER_MASTER:reply=self.append_npc_menu_option(nid,reply,'加入龙泉坊，学习采集',dict(kind='gather_school'))
            if key==MERIT_NPC:reply=self.append_npc_menu_option(nid,reply,'功德与热心腰牌认领守护（本服）',dict(kind='merit_recognition'))
            if key == FIVE_AGGREGATES_NPC:
                reply = self.append_npc_menu_option(nid, reply, '查看化境·五蕴领取条件',
                                                    dict(kind='story', op='five_aggregates_check'))
            return self.append_npc_menu_option(nid, reply, *local_mount) if local_mount else reply

        routes=catalog.available_transports(c['map_id'],nid,c)
        self.dialog_actions=[row['trans_index'] for row in routes]
        self.last_event={'action':'npc_dialogue','npc_id':nid}
        if routes:
            labels = [catalog.transport_label(row) for row in routes]
            if key == SANJIE_TRANSPORT_NPC:
                self.dialog_actions.append({'kind': 'close_dialogue'})
                return self.menu('可传送：', [*labels, '离开'], nid)
            return with_npc_options(self.menu('请选择要前往的地方：', labels, nid))
        from native946_npc_services import NpcServices
        service_menu=NpcServices(self).menu(npc)
        if service_menu is not None:return with_npc_options(service_menu)
        saved_dungeon=dungeon.resume(nid)
        if saved_dungeon is not None:return saved_dungeon
        from native946_activities import Activities, npc_activity_names, unavailable_npc_notice
        mijing=Activities(self).mijing_entrance(*key)
        if mijing is not None:return with_npc_options(mijing)
        if key not in ENTRY_KEYS:
            from native946_activity_entrances import menu as activity_entrance
            entrance=activity_entrance(self,npc)
            if entrance is not None:return with_npc_options(entrance)
        activities=npc_activity_names(c['map_id'],nid)
        if activities and key not in ENTRY_KEYS:
            return unavailable_npc_notice(self,'、'.join(activities)+'暂未开放。')
        if npc['npc_type']==2 and key not in ENTRY_KEYS and not local_mount:
            return unavailable_npc_notice(self,'当前没有可用的传送目的地。')
        message=catalog.clean_native_label(npc.get('desc') or '')
        if message or key in ENTRY_KEYS or local_mount or key in (FIVE_AGGREGATES_NPC,MERIT_NPC,GATHER_MASTER,MENTOR_REGISTRAR,CLASSIC_NPC,BILLBOARD_NPC,(2223,4765),(2223,4671),(2223,5094),(2001,1152),(2090,1529),(2008,6712),(2001,1064),(2009,2100)):
            return with_npc_options(self.menu(message,npc_id=nid))
        if self.dialog_npc is not None:
            return self.close_npc_dialogue()

    def fighter(self, fid, role, name, camp, warrior_type, slot=1, level=1, *, mid=2147, color=None,
                rei=None, fly=None, feng=None, jing=None, appearance_id=None):
        args = [0] * 24
        args[:7] = [fid, warrior_type, role, name, camp, slot, level]
        # 实测口径（真服 185 级、2 转、飞升+封圣的角色）：客户端日志里 c_init_fighter
        # 的第 7 个字段是 2（转生档位），不是 185 级 —— 客户端把这一位交给
        # GInfo.get_name_font 拼 HERO_{转生}_{品阶} 取名牌颜色。
        # 战斗内所有单位（玩家、怪物、守护）都走这一套键，客户端不按类别换
        # NPC_/SUMMON_ 前缀：12-08 把 HERO_0_0 染黄，未转玩家和怪物一起变黄；
        # 12-13 改回绿色，怪物又跟着变绿。所以怪物/守护必须换到玩家走不到的档位：
        # 转生 3（HERO_3_0，字体表里染黄）。玩家转生上限是 2，这一档只给非玩家用。
        # 品阶（第 16 个字段）对非玩家单位不起作用，客户端只有 0/1/2 三档。
        args[6] = NON_PLAYER_NAME_TIER
        args[14] = args[15] = args[16] = 0
        args[15] = NON_PLAYER_NAME_GRADE
        args[10] = [0, 0, 0]
        if warrior_type==1:
            if fid==self.character['id']:a=self.character.get('appearance',{})
            else:
                from native946_cosmetics import appearance
                with self.progression.transaction(write=False) as db:a=appearance(db,fid)
            # 转生/飞升/封圣/极境以人物外观为准，显式传参优先；缺省时不能拿
            # 等级冒充转生档，否则客户端查不到 HERO_{等级}_0 会退回白字。
            args[6]=int(a.get('rei',0) if rei is None else rei)
            args[14]=int(a.get('fly',0) if fly is None else fly)
            args[15]=int(a.get('feng',0) if feng is None else feng)
            args[16]=int(a.get('jing',0) if jing is None else jing)
            args[7]=a.get('weapon_idx',0);args[8]=a.get('weapon_color',0)
            args[10]=[a.get('color'+str(i),0) for i in (1,2,3)]
            for i,k in [(11,'hat_id'),(12,'suit_id'),(13,'cloak_id'),(17,'halo'),(18,'foot_halo'),(21,'charm_nimbus'),(22,'charm_head'),(23,'charm_shoulder')]:args[i]=a.get(k,0)
            args[2]=a.get('shape',role)
            args[19]=a.get('left_totem',0)
        elif warrior_type==3:
            from native946_guardian_equipment import ornament_appearance
            from native946_mall_guardians import appearance
            # 助战守护的 fid 是战斗内部合成号（HELP_FIGHTER_BASE+...），summons 表里
            # 没有这条记录；外观必须按真实守护 id 查，否则落到空默认造型。
            look_id = appearance_id if appearance_id is not None else fid
            with self.progression.transaction(write=False) as db:
                row=db.execute('SELECT character_id FROM summons WHERE id=?',(look_id,)).fetchone()
                a=appearance(db,row[0],look_id) if row else {}
                if row:args[2],args[8]=ornament_appearance(db,row[0],look_id,role)
            args[10]=[a.get('color'+str(i),0) for i in (1,2,3)]
            args[17]=a.get('halo',0);args[18]=a.get('foot_halo',0)
        # 下标 8 是武器颜色（玩家外观 weapon_color / 守护饰品色），不是名牌颜色。
        # 名牌颜色由第 7 个字段的 rei 决定，所以这里不再覆盖 args[8]。
        args[20] = fid
        types=FIGHTER_TYPES
        if mid==2128:
            # c_add_fighter encodes the halo as a number, c_init_fighter as a byte.
            types=list(FIGHTER_TYPES)
            types[17]='number'
        return packet(mid, types, args)

    def begin_battle(self):
        from native946_cosmetics import Cosmetics
        from native946_role_battle import fighter_entry,solo_fighters
        from native946_guardian_magic import skills_packet as guardian_skills_packet
        from native946_world import world
        from native946_fight_summary import OPEN as summary_open
        Cosmetics(self).refresh()
        cid = self.character["id"]
        stats = self.progression.snapshot()
        if stats['hp'] <= 0:
            return self.menu('请先休息或使用回生丹恢复气血。')
        self.battle = {"id": token_hex(16), "phase": "input", "round": 1,
                       "hp": stats['hp'], 'mp':stats['mp'], 'hpmax':stats['hpmax'], 'mpmax':stats['mpmax'],
                       "enemy_hp": 75, "victory": False}
        pet = self.summons.active()
        self.battle['pet'] = pet if pet and pet['hp'] > 0 else None
        self.battle['participants']={pet['id']:pet} if self.battle['pet'] else {}
        # Local practice target only: preserve several native action rounds
        # after switching from toy stats to the original base-stat scale.
        target_hp=max(75,3*(stats['attack']+(pet['attack'] if self.battle['pet'] else 0)))
        self.battle.update(enemy_hp=target_hp,enemy_hpmax=target_hp)
        self.battle['orders'] = {}
        from native946_race_fabao_battle import initialize as artifact_initialize, view as artifact_view
        fighters = solo_fighters(self)
        artifact_initialize(self.battle,fighters,{cid:self})
        input_seconds=self.begin_input(cid)
        self.last_event = {"action": "battle_started", "character_id": cid}
        # 2171 第 10 项 weapon2_skills：训练木偶路径之前固定发空数组，战斗面板
        # 没有「神器」分类；野外/组队路径已经走 jueshi.war_skills，这里补齐同源数据。
        weapon2_skills = []
        try:
            from native946_jueshi import war_skills as jueshi_war_skills
            with self.progression.transaction(write=False) as skill_db:
                weapon2_skills = jueshi_war_skills(skill_db, cid)
        except Exception:
            weapon2_skills = []
        # 内丹光环（2155）：跟在守护 c_init_fighter 之后，客户端 sobj 才存在。
        pet_neidan_eff = ()
        if self.battle['pet']:
            from native946_neidan_legacy import neidan_eff_packet
            with self.progression.transaction(write=False) as neidan_db:
                neidan_packet = neidan_eff_packet(neidan_db, pet['id'], pet['id'])
            if neidan_packet:
                pet_neidan_eff = (neidan_packet,)
        return (
            packet(1183, ["string"], ["dlg_npc_chat"]),
            packet(1183, ["string"], ["dlg_summon_status"]),
            packet(1183, ["string"], ["dlg_skill_panel_new"]),
            packet(2171, ["number", "number", "number", "byte", "number", "string", "number",
                          "number", "number", ("array", "weapon2_skill")],
                   [world().battle_map(self.character['map_id']), 0, 0, 0, 0, "训练木偶", 0, 100, 100,
                    weapon2_skills]),
            # 名牌颜色只认外观里的转生/品阶（appearance 已由上面 refresh 到最新），
            # 这里不能再传 character['rei']（入场快照，转生后仍是 0）。
            self.fighter(cid, self.character["role_id"], self.character["name"], 4, 1,
                         level=stats['level']),
            self.battle_vitals_packet(fighters[cid]),
            *fighter_entry(fighters[cid],self.battle['id']),
            self.fighter(ENEMY_ID, 211, "训练木偶", 3, 2),
            *((numbers(4206, pet['id']), self.fighter(pet['id'], pet['type'], pet['name'], 4, 3, 6, pet['level']),
               self.battle_vitals_packet(pet), *pet_neidan_eff)
              if self.battle['pet'] else ()),
            self.battle_vitals_packet(fighters[ENEMY_ID]),
            *Cosmetics(self).enter_effects(),self.progression.combat_skills_packet(),
            *((guardian_skills_packet(pet),) if pet else ()),
            *artifact_view(self.battle,cid),numbers(3493),summary_open,
            # Release the native round-effect queue after enqueueing the input menu.
            *round_start_packets(self.battle['round']), numbers(2151,cid,input_seconds,0), numbers(2139,2),
        )

    def finish_battle(self, victory, *, completed=False, drawing_timed_out=False):
        battle = self.battle
        if battle is None:
            return None
        self.characters.settle_battle(self.character["owner"], self.character["id"], battle["id"], victory)
        if victory:self.auto_level()
        battle['hp']=max(1,battle['hp'])
        self.persist_battle_vitals()
        if victory:
            self.progression.record_victory(battle['id'])
        self.settle_battle_guardians(victory)
        if completed:
            from native946_premium_items import heal_after_battle
            from native946_reserve_food import restore_after_battle
            with self.progression.transaction() as db:
                # 先扣储备食品补战损，再用战后自动治疗补剩余缺口：储备是玩家
                # 已付费囤的资源，应优先消耗；只有储备不足时才产生治疗费用。
                guardian = battle.get('pet')
                restore_after_battle(db, self, guardian['id'] if guardian else None)
                heal_after_battle(db, {self.progression.cid: self})
        self.battle = None
        self._shown_summon_id = None  # The native scene switch cleared world actors.
        self.last_event = {"action": "battle_finished", "character_id": self.character["id"],
                           "victory": victory, "experience": 20 if victory else 0, "gold": 5 if victory else 0}
        from native946_battle_actions import QUEUED_BATTLE_EXIT
        ending = QUEUED_BATTLE_EXIT if drawing_timed_out else (numbers(2146),)
        reward = ()
        if victory:
            lines = experience_notice_lines(self.last_event['experience'])
            lines.append(f'金钱#Y{self.last_event["gold"]}#n。')
            reward = (screen_notice('#r'.join(lines)),)
        prefix=(packet(1183,['string'],['dlg_npc_chat']),*ending)
        # 退出战斗只需要「人物属性/物品 + 守护列表 + 场景守护」回到正确状态；
        # 以前直接复用 sync_progression()，会把异宝匣余额、彩票入口、成长战场
        # 等一批与战斗无关的面板数据整份重发，120 多个回包让客户端退出时卡住。
        pets=self.summons.snapshot()
        return self.defer_packets(lambda:(*prefix,*self.restore_scene(),*self.scene_objects(),
                                          *self.progression.sync(),*self.summons.sync(pets),
                                          *self.sync_summon_scene(pets),*reward),
                                 fallback=lambda:(*prefix,*self.restore_scene(),*reward))

    def attack(self, defend=False, skill_id=NORMAL_ATTACK, pet=False, target=0):
        battle=self.battle
        if battle is None or battle['phase']!='input':return None
        from native946_role_battle import InsufficientHeroMana,solo_fighters,validate_order,profile,FRIENDLY
        fighters=solo_fighters(self);cid=self.character['id'];summon=battle.get('pet')
        actor_id=self.order_actor(pet);actor=fighters[actor_id]
        orders=battle.get('orders',{});existing=orders.get(actor_id)
        # 946 客户端在带守护时会先给出一次默认普攻，再让同一单位改选法术。
        # 只允许用法术替换这条尚未结算的普攻，避免第二次选择被静默丢弃。
        replace=bool(existing and skill_id!=NORMAL_ATTACK and existing.get('kind')=='attack'
                     and not existing.get('skill_id') and not existing.get('guardian_skill')
                     and existing.get('skill',NORMAL_ATTACK)==NORMAL_ATTACK)
        if defend:
            return self.queue_order(actor_id,dict(kind='defend',defend=True),replace=existing is not None)
        if existing and not replace:
            # 带守护时客户端会在同一轮把已提交的指令再发一次（切换目标、
            # 改技能都会走这条路）。以前这里直接丢包，输入面板收不到回包
            # 就停在原地，玩家只能退出战斗。同一轮内的新指令应覆盖旧的。
            replace=True
        if skill_id!=NORMAL_ATTACK:
            from native946_race_fabao_battle import ACTIVE as RACE_FABAO_ACTIVE, queue as race_queue, view as race_view
            if not pet and int(skill_id) in RACE_FABAO_ACTIVE:
                # 战斗技能面板「种族」分类点选的主动技能走 s_use(2185)，
                # 与专属按钮 s_race_fabao_use(5259) 共用玄意/冷却队列和结算。
                # 落一条占位指令让本回合输入归零触发结算，否则战斗停在等输入。
                race_queue(battle,solo_fighters(self),cid,int(skill_id),target)
                from native946_battle_actions import DeferredPackets
                reply=race_view(battle,cid)
                order=dict(kind='race_fabao',skill_id=int(skill_id),target=target)
                queued=self.queue_order(actor_id,order,replace=replace)
                if queued is None:
                    return reply
                if isinstance(queued,DeferredPackets):
                    return DeferredPackets(
                        lambda: (*reply,*queued.build()),
                        (lambda: (*reply,*queued.fallback())) if queued.fallback else None)
                return (*reply,*queued)
            from native946_jueshi_effects import (ACTIVE as JUESHI_ACTIVE, EFFECTS as JUESHI_PASSIVE,
                                                  castable_rules, on_cooldown)
            if not pet and int(skill_id) in JUESHI_ACTIVE:
                # 训练/单人战斗里点选「神器」分类的技能：与野外走同一套
                # play_round → jueshi_effects.cast 结算，怨气同样用 role_wrath。
                # 按装备绝世神器上的全部主动技能校验，不要求「先激活这一个」。
                if int(skill_id) not in castable_rules(actor):
                    raise ValueError('当前装备的绝世神器没有该主动技能。')
                spec=JUESHI_ACTIVE[int(skill_id)]
                if on_cooldown(actor,int(skill_id),battle.get('round',1)):
                    raise ValueError('该神器技能尚在冷却中。')
                if int(actor.get('role_wrath',250))<spec['cost']:
                    raise ValueError('怨气不足。')
                return self.queue_order(actor_id,dict(kind='jueshi',skill_id=int(skill_id),target=target),replace=replace)
            if not pet and int(skill_id) in JUESHI_PASSIVE:
                raise ValueError('该神器技能为被动，战斗中自动生效，不需要释放。')
            from native946_guardian_magic import InsufficientGuardianMana,prepared,validate_target
            try:
                if pet:
                    v=prepared(summon,skill_id)
                    validate_target(actor,target,fighters,v)
                    order=dict(kind='attack',guardian_skill=skill_id,target=target,mana=v['mana'])
                else:
                    if not target:target=cid if (profile(skill_id) or {}).get('family') in FRIENDLY else ENEMY_ID
                    order=validate_order(actor,skill_id,target,fighters)
            except (InsufficientGuardianMana,InsufficientHeroMana):
                reply=self.queue_order(actor_id,dict(kind='attack',skill=NORMAL_ATTACK,target=ENEMY_ID,defend=False),replace=replace)
                if reply is None:return None
                label='守护' if pet else '人物'
                notice=text_notice(label+'法力不足，本次改用普通攻击。')
                return (notice,*reply) if isinstance(reply,tuple) else (notice,reply)
            return self.queue_order(actor_id,order,replace=replace)
        if target not in (0,ENEMY_ID):raise ValueError('请选择敌方目标。')
        return self.queue_order(actor_id,dict(kind='attack',skill=10,target=ENEMY_ID,defend=False))

    def begin_input(self, actor, *, new_round=True):
        from native946_role_battle import INPUT_SECONDS
        battle=self.battle
        now=monotonic()
        battle.update(input_actor=actor,input_timeout_sent=False)
        if new_round:
            battle['input_deadline']=now+INPUT_SECONDS
            battle['input_ended']=[]
            self._background_round=None
        return max(1,ceil(battle['input_deadline']-now))

    def solo_input_expired(self):
        deadline=self.battle.get('input_deadline')
        return deadline is not None and monotonic()>=deadline

    def end_input(self, actor):
        ended=self.battle.setdefault('input_ended',[])
        if actor in ended:return ()
        ended.append(actor)
        return (numbers(2152,actor),)

    def sync_scene_day_effect(self):
        from native946_world import DEFAULT_SCENE_STATUS, SCENE_DAY, SCENE_NIGHT, world

        if self.battle is not None or getattr(self, '_cinematic_pending', None):
            return ()
        sid = self.character['map_id']
        phase = world().scene_day_effect(sid)
        if phase == DEFAULT_SCENE_STATUS:
            return ()
        previous = getattr(self, '_scene_day_effect', None)
        self._scene_day_effect = (sid, phase)
        if previous == self._scene_day_effect or (previous != (sid, SCENE_NIGHT) and phase == SCENE_DAY):
            return ()
        # 452 c_doomrim_effect updates the current terrain or lighting in place.
        notice = '夜幕降临。' if phase == SCENE_NIGHT else '天亮了。'
        return (packet(452, ['number', 'string'], [phase, notice]),)

    def movement_path(self, old, start, directions):
        try:
            return self.grid.movement_path(old, start, directions)
        except ValueError:
            from native946_map import load_night_terrain
            from native946_world import NIGHT_MAPS, SCENE_NIGHT, world

            sid = self.character['map_id']
            night = getattr(self, '_scene_day_effect', None) == (sid, SCENE_NIGHT)
            scene = world().scenes.get(sid)
            terrain = NIGHT_MAPS.get(scene['map_id']) if scene else None
            if terrain is None or (not night and self.grid.walkable(*old)):
                raise
            # The stock client may keep its day terrain when Night Effect is off.
            # Validate the whole movement against one terrain. At dawn a player
            # standing on a night-only cell may leave it for a valid day cell.
            path = load_night_terrain(terrain).movement_path(old, start, directions)
            if not night and not self.grid.walkable(*path[-1]):
                raise
            return path

    def tick(self, now=None):
        if not hasattr(self,'party_service'):
            from native946_party import service
            service(self.characters.database).attach(self)
        with self.party_service.lock:
            from native946_mall_portraits import Portraits
            from native946_newbie_rewards import tick as award_tick
            from native946_experience_charm import online_tick
            try:
                online_xp = online_tick(self)
            except StorageBusy:
                online_xp = ()
            from native946_weekly_blessing import maintain as settle_weekly_blessing,online_bonus as blessing_bonus
            settle_weekly_blessing(self)
            from native946_dating import maintain as settle_dating
            settle_dating(self)
            from native946_wedding_banquet import maintain as settle_banquets
            settle_banquets(self)
            from native946_community import maintain as settle_housing
            settle_housing(self)
            from native946_guild_war_league import maintain as settle_league
            settle_league(self)
            from native946_farm import peer_updates as farm_peers
            from native946_farm_settlement import check as farm_mail
            from native946_gathering import tick as gather_tick
            from native946_garden import tick as garden_tick
            from native946_artifact_training import tick as artifact_tick
            from native946_wedding_parade import tick as parade_tick
            parade_updates=parade_tick(self) if self.battle is None else ()
            from native946_trial_gift import tick as trial_tick
            from native946_daily_quiz import tick as quiz_tick
            try:
                quiz_updates=quiz_tick(self)
            except StorageBusy:
                quiz_updates=()
            portrait_updates=(*trial_tick(self),*parade_updates,*artifact_tick(self),*garden_tick(self),*gather_tick(self),*Portraits(self).tick(), *award_tick(self), *online_xp,*blessing_bonus(self),*farm_peers(self),*farm_mail(self),*quiz_updates)
            if self.character['id'] in self.party_service.battles:
                return (*portrait_updates,*(self.party_service.tick(self,now) or ())) or None
            pending=self.party_service.tick(self,now)
            reply=self._tick_local(now)
            from native946_premium_items import expire_auto_medical
            from native946_experience_charm import expire as expire_charm
            status_updates = (*expire_auto_medical(self), *expire_charm(self))
            from native946_school import School
            try:
                school_updates = School(self).auto_tick(now) if getattr(self,'_auto_school',None) else ()
            except StorageBusy:
                school_updates = ()
            from native946_daily_contracts import tick as daily_contract_tick
            contract_updates=daily_contract_tick(self)
            npc_updates = self.sync_static_npcs() if self.battle is None else ()
            from native946_gm_bridge import poll as gm_poll
            gm_updates = gm_poll(self,now) if self.battle is None else ()
            appearance_updates = ()
            if self.battle is None and getattr(self,'_sanjie_scene_appearance',(None,{}))[1]:
                from native946_npc_quests import Quests
                appearance_updates=Quests(self).sanjie_scene_appearance()
            neidan_updates = self.sync_corrected_neidan_levels() if self.battle is None else ()
            return (*portrait_updates,*pending,*(reply if isinstance(reply,tuple) else (reply,) if reply else ()),
                    *status_updates,*school_updates,*npc_updates,*appearance_updates,*gm_updates,*contract_updates,
                    *neidan_updates,*self.sync_scene_day_effect()) or None

    def sync_corrected_neidan_levels(self):
        pending = getattr(self.progression, 'neidan_level_updates', ())
        if not pending:
            return ()
        try:
            available = {pet['id'] for pet in self.summons.snapshot()}
            packets = tuple(self.summons.neidan_packet(sid) for sid in pending if sid in available)
        except StorageBusy:
            return ()
        self.progression.neidan_level_updates = ()
        return packets

    def advance_solo_round(self, *, drawing_timed_out=False):
        battle=self.battle
        if battle is None or battle['phase']!='drawing':return None
        if not drawing_timed_out and not battle.get('round_end_received'):return None
        guardian=battle.get('pet')
        guardian_alive=guardian and guardian['hp']>0 and not guardian.get('removed')
        if battle['victory'] or (battle['hp']<=0 and not guardian_alive):
            return self.finish_battle(battle['victory'], completed=True, drawing_timed_out=drawing_timed_out)
        if drawing_timed_out:
            battle['late_round_ends'] = battle.get('late_round_ends', 0) + 1
        battle.pop('round_end_received', None)
        battle['round']+=1
        battle['phase']='input'
        battle['orders']={}
        from native946_race_fabao_battle import next_round as artifact_next_round, view as artifact_view
        artifact_next_round(battle)
        artifact_packets=artifact_view(battle,self.character['id'])
        from native946_role_battle import advance_battle_anger, solo_fighters, solo_required
        anger_packets = advance_battle_anger(solo_fighters(self))
        required=solo_required(self)
        actor=required[0] if required else self.character['id']
        input_seconds=self.begin_input(actor)
        round_packets=round_start_packets(battle['round'])
        if not required:return (*round_packets,*anger_packets,*artifact_packets,self.resolve_round())
        return (*round_packets,*anger_packets,*artifact_packets,numbers(2151,actor,input_seconds,0),numbers(2139,2))

    def _tick_local(self, now=None):
        """Socket-thread timer: a native countdown alone only closes its UI."""
        if self.battle is None:
            from native946_inventory_features import tick as inventory_tick
            from native946_star_challenge import StarChallenge
            from native946_afei_expansion import AfeiWorld, ghost_tick
            from native946_constellations import Constellations
            from native946_timed_npcs import scene_packets as timed_npc_packets
            from native946_field_trials import FieldTrials
            from native946_mall_mounts import expire_dye
            from native946_mount_spaces import check_guild_access

            changes = []
            ticks = (lambda: timed_npc_packets(self), lambda: inventory_tick(self), StarChallenge(self).tick, AfeiWorld(self).tick,
                     Constellations(self).tick, FieldTrials(self).tick, lambda: ghost_tick(self), lambda: expire_dye(self),
                     lambda: check_guild_access(self))
            for tick in ticks:
                try:
                    changes.extend(tick() or ())
                except StorageBusy:
                    # Each service tracks what has already been sent to this client.
                    # Its completed deltas must survive contention in a different service.
                    continue
            expires = self.character.get('showid_expires', 0)
            if expires:
                from time import time
                if expires <= time():
                    from native946_nice_ids import NiceIds
                    try:
                        changes.extend(NiceIds(self).refresh_identity())
                    except StorageBusy:
                        pass
            return tuple(changes) or None
        battle=self.battle
        if battle['phase']=='drawing':
            waiting = not battle.get('round_end_received')
            deadline = battle.get('input_deadline')
            if waiting and (deadline is None or (monotonic() if now is None else now) < deadline):
                return None
            try:
                with self.operation(write=True):return self.advance_solo_round(drawing_timed_out=waiting)
            except StorageBusy:return None
        if battle['phase']!='input' or battle.get('input_timeout_sent'):
            return None
        deadline=battle.get('input_deadline')
        if deadline is None or (monotonic() if now is None else now)<deadline:
            return None
        try:
            with self.operation(write=True):
                return self._timeout_round()
        except StorageBusy:
            # No input or vitals changed: retry on the next socket-thread tick.
            return None

    def _timeout_round(self):
        battle=self.battle
        actor=battle['input_actor']
        battle['input_timeout_sent']=True
        self.last_event={'action':'battle_input_timeout','round':battle['round'],'fighter_id':actor}
        # The server owns this round's defaults. The native countdown only
        # closes the input menu; c_input_end then enables the client's future
        # auto turns when the player supplied no command at all.
        orders=battle.setdefault('orders',{})
        full_timeout=not orders
        from native946_combat_control import blocked
        from native946_role_battle import solo_fighters
        missing=[f for f in solo_fighters(self).values()
                 if f['kind'] in ('hero','pet') and f['hp']>0 and not f.get('removed')
                 and f['id'] not in orders and not blocked(f,battle['round'])]
        for fighter in missing:
            orders[fighter['id']]={'kind':'attack','skill':NORMAL_ATTACK,'mana':0}
        enable_auto=full_timeout and bool(missing)
        notice=self.timeout_notice(enable_auto) if missing else ()
        replies=self.resolve_round()
        self.last_event={'action':'battle_input_timeout','round':battle['round'],'fighter_id':actor,
                         'auto_enabled':enable_auto}
        return (*notice,*replies)

    def native_action(self, actor, target, skill, damage, hp, *, defend=False, mp=None,miss=False,effect=0):
        # c_start_draw derives act_begin/act_end for the actor enclosed by
        # c_actor_begin(1/2). These are per action, not one pair per round.
        # The native cast/shape tables then decide singing, melee approach,
        # stationary/ranged attacks and return to the original position.
        replies = [numbers(2126,1),
                   packet(2157,['number','number',('array','number'),'number'],[actor,target,[target],skill])]
        if actor==self.character['id']:
            from native946_cosmetics import Cosmetics
            # The effect override follows c_actor_begin, before the action draws.
            replies.insert(2,Cosmetics(self).actor_skin(skill))
            from native946_role_growth import color_packet
            replies[2:2]=color_packet(self,skill)
        if defend:replies.append(numbers(2141,target))
        if effect:replies.append(numbers(2162,target,effect))
        if miss:replies.append(numbers(2144,target))
        else:replies.extend((numbers(2164,target,-damage,1,0), numbers(2158,target,1,hp)))
        if hp==0:replies.append(numbers(2142,target,2))  # native WAR_DIE_DEAD_BODY
        replies.append(numbers(2126,2))
        if mp is not None:replies.insert(0,numbers(2158,actor,4,mp))
        return replies

    def native_default_attack(self, target, *, pet=False):
        battle=self.battle
        if (target==0 and battle and getattr(self,'_background_round',None)==(battle['id'],battle['round'])):
            return None
        actor=battle.get('pet') if battle and pet else self.character
        if target==0 and battle and battle['phase']=='input' and actor:
            from native946_combat_control import blocked
            from native946_role_battle import solo_fighters
            if blocked(solo_fighters(self)[actor['id']],battle['round']):return None
        # A guardian going first after its hero falls can send F5's default
        # target. Reopening auto here would replace the active native panel.
        notify=bool(target==0 and battle and battle['phase']=='input' and actor and (not pet or battle['hp']>0)
                    and actor['id'] not in battle.get('orders',{}) and not battle.get('timeout_notified'))
        replies=self.attack(pet=pet)
        if notify and replies:
            return (*self.timeout_notice(True),
                    *(replies if isinstance(replies,tuple) else (replies,)))
        return replies

    def timeout_notice(self, enable_auto):
        if enable_auto:
            self.battle['timeout_notified']=True
            text='本回合未输入指令，已进入自动普通攻击。按F5可取消自动，并在下回合开始时重新下达指令。'
        else:
            text='本回合未完成全部指令，未操作的单位将使用普通攻击。下回合可以重新选择指令。'
        return (screen_notice(text, optimize_display=True), *((numbers(2758),) if enable_auto else ()))

    def resolve_round(self):
        from native946_role_battle import resolve_solo
        return resolve_solo(self)

    def neidan_followups(self,pet):
        import random
        from native946_neidan_legacy import effect,KINDS
        replies=[];battle=self.battle
        for row in pet.get('neidan',[]):
            if row['kind'] not in (211,212,213,214,231) or not battle['enemy_hp']:continue
            value=effect(row,pet)
            if not value['enabled'] or random.random()*100>=value['chance']:continue
            damage=value.get('damage')
            if damage is None:damage=int(battle.get('enemy_mpmax',0)*value['ratio']/100)
            damage=min(damage,battle['enemy_hp'])
            if damage<=0:continue
            battle['enemy_hp']-=damage
            replies.extend(self.native_action(pet['id'],ENEMY_ID,row['kind'],damage,battle['enemy_hp']))
            replies.append(text_notice(pet['name']+'的'+KINDS[row['kind']]['name']+'触发。'))
        # 隔山 requires another enemy; the one-target training battle must
        # not apply its secondary-target damage to the original target.
        return replies

    def neidan_counter(self,pet):
        import random
        from native946_neidan_legacy import effect
        replies=[]
        for row in pet.get('neidan',[]):
            if row['kind']!=233:continue
            value=effect(row,pet)
            if not value['enabled'] or random.random()*100>=value['chance']:continue
            for _ in range(value['counter_count']):
                damage=min(pet['attack'],self.battle['enemy_hp'])
                if not damage:break
                self.battle['enemy_hp']-=damage
                replies.extend(self.native_action(pet['id'],ENEMY_ID,NORMAL_ATTACK,damage,self.battle['enemy_hp']))
            replies.append(text_notice(pet['name']+'的借力打力触发反击。'))
        return replies

    @contextmanager
    def operation(self, *, write, memory_only=False):
        # Native replies are returned only after committing the whole action.
        # A lock error or invalid trailing fields cannot leave half a reward,
        # changed battle state, or stale item-delta cache behind.
        names=('battle','dialog_open','dialog_actions','dialog_npc','npc_service_session','workshop_query_until','workshop_production_session','cosmetic_quote','cosmetic_gift_quote','cosmetic_cart','cosmetic_dye','cosmetic_weapon','cosmetic_extension','cosmetic_carve','inventory_lock_session','last_path','_background_round','_shown_summon_id','baby_halo_choice',
               '_world_visible','_world_bucket','_quest_visible','_sanjie_scene_appearance','_field_mob_visible',
               '_timed_activity_npc','_lnyt_visible','_lnyt_quote','_arrival_guard','_last_transition','npc_position',
               '_scene_day_effect','_flight_follow_updates',
               '_star_visible','_afei_visible','_sigil_visible','_encounter_steps',
               'equipment_plan_confirm','battle_plan_quote','fishing_wake','fishing_bite_sent','fishing_initialized','fish_markers','fish_marker_map','inventory_expiry_check',
               'guardian_egg_session','guardian_source_session','guardian_event_session',
               'hero_point_quote','hero_resist_session','hero_resist_reset','song_firework_item',
               '_wedding_divorce','_wedding_letter','_wedding_write_until','_wedding_ticket','_referral_offer','_furnace_level',
                'zengzhi_attribute','zengzhi_role','zengzhi_rename')
        names=(*names,'halo_refine_until','gear_refine_quote','fashion_strength_quote','shop_session','shop_quote','guardian_lottery_icon_sent','guardian_lottery_panel_until','guardian_lottery_last_draw',
            'guardian_lottery_bag','guardian_lottery_shop_until','guardian_lottery_last_buy','ornament_shop_until',
            '_achievement_confirm','_achievement_item_offer','_visible_guardian_assists','_inventory_advanced_until','classified_mall_open','classified_mall_cart',
            '_guild_depot','_guild_depot_input','_guild_exchange','_gather_next','_gather_position','classified_mall_single_quote','classified_mall_cart_quote','classified_mall_unit_offer','_auto_school','_merit_shop',
            '_featured_makeup_ticket','_forum_last_read','_farm_field','_farm_peers','_farm_shop_wallet','_legacy_card_selection','_charm_clock','_charm_remaining','gear_enhancement_session','fobao_until','_last_realm_action','_daily_quiz','item_use_quantity_session')
        saved={name:deepcopy(getattr(self,name)) for name in names if hasattr(self,name)} if write else {}
        character=deepcopy(self.character) if write else None
        known=set(self.progression.known_items) if write else None
        positions=dict(getattr(self.progression,'_known_item_positions',{})) if write else None
        quantities=getattr(self.progression,'_known_item_quantities',None) if write else None
        old_grid=self.grid
        try:
            if write and not memory_only:self.progression._cached_snapshot=None
            context=nullcontext(None) if memory_only else storage_transaction(self.characters.database,write=write,batchable=write)
            with context as db:
                if write and db is not None:self.characters.pin_position(db,self.character)
                yield
        except BaseException:
            if write:
                self.character.clear();self.character.update(character)
                for name in names:
                    if name in saved:setattr(self,name,saved[name])
                    elif hasattr(self,name):delattr(self,name)
                self.progression.known_items=known
                self.progression._known_item_positions=positions
                self.progression._known_item_quantities=quantities
                self.grid=old_grid
            raise

    def npc_menu_memory_input(self,mid,reader):
        """Opening a bank/shop or listing stored items never queues a writer."""
        if mid!=1032:return False
        from native946_login import MessageReader
        try:
            probe=MessageReader(reader.data[reader.offset:])
            choice=probe.take(1)[0];callback=probe.integer();probe.finish()
        except ValueError:return False
        if callback!=getattr(self,'dialog_npc',None):return False
        if choice==255:return True
        actions=getattr(self,'dialog_actions',())
        if not self.dialog_open or not 1<=choice<=len(actions):return False
        action=actions[choice-1]
        return isinstance(action,dict) and (action.get('kind') in ('bank','pawnshop','medicine','merchant','shengzhu','task_rules','story','activity','close_dialogue','shangyu_exchange','laoqiu','daily_login_reward','latest_tasks') or
                    (action.get('kind')=='liangyi' and action.get('op') not in ('fight', 'exit', 'next_realm')) or
                    (action.get('kind')=='cosmetic' and action['op'] in ('specmall','shop_catalog','shop_catalog_detail','shop_npcs','classified_mall')) or
                    (action.get('kind')=='storage' and action['op']=='open') or
                    (action.get('kind')=='workshop' and action['op'] not in ('join','study','advance','forge_confirm')) or
                    (action.get('kind')=='gear_enhancement' and action['op'] in ('open','plans','list','quote')) or
                    (action.get('kind')=='fobao' and action['op'] not in ('buy','buy_dust','polish_apply')) or
                    (action.get('kind')=='task_chain' and action['op'] in ('rules','growth','growth_page','navigate','fight')) or
                    (action.get('kind')=='npc_quest' and action['op'] in ('rules','navigate','fight')) or
                    action.get('guardian') in ('categories','page'))

    def transport_retry(self,mid,reader):
        previous=getattr(self,'_last_transition',None)
        if previous is None or mid not in (1644,1645):return False
        from native946_login import MessageReader
        probe=MessageReader(reader.data[reader.offset:])
        if mid==1644:
            key=unpack('<HHH',probe.take(6));probe.finish()
            return key==previous
        nid,index=probe.integer(),probe.integer();probe.finish()
        return isinstance(previous,tuple) and previous[1:]==(nid,index,'npc')

    def receive(self, mid, reader, *, _storage_retry=False):
        if not hasattr(self,'party_service'):
            from native946_party import service
            service(self.characters.database).attach(self)
        result=self.party_service.dispatch(self,mid,reader,
                    lambda kind,source:self._receive_local(kind,source,_storage_retry=_storage_retry))
        return result

    def _receive_local(self, mid, reader, *, _storage_retry=False):
        self.ensure_progression()
        from native946_flight_flags import WRITES as FLAG_WRITES
        from native946_song_fireworks import SEND_FIREWORK
        from native946_npc_services import LAOQIU_CLAIM
        writes={LAOQIU_CLAIM,3494,3027,111,273,275,5418,5419,738,739,740,741,3420,3421,748,749,750,752,753,755,767,764,775,796,798,799,2813,803,795,805,807,802,882,883,884,1033,1483,1484,1492,1493,1980,
                842,843,844,1350,1703,1716,1764,1765,2487,1643,1644,1645,1032,2176,2177,2178,2181,2182,2183,2184,2185,3819}
        writes.update(QUICK_MEDICINE_REQUESTS)
        from native946_farm import WRITES as FARM_WRITES
        writes.update(FARM_WRITES)
        from native946_chamber_market import WRITES as MARKET_WRITES
        writes.update(MARKET_WRITES)
        from native946_garden import WRITES as GARDEN_WRITES
        writes.update(GARDEN_WRITES)
        from native946_community import WRITES as HOUSING_WRITES
        writes.update(HOUSING_WRITES)
        writes.add(1753)
        writes.update((936,938,3126,3762))
        # 宝象国降妖：领取阶段奖励/排名奖励会发放道具与限时称谓。
        writes.update((3705,3707))
        # 九重幻境：领取积分宝箱与排名奖励会发放道具。
        writes.update((4452,4453))
        from native946_wedding import REQUESTS as WEDDING_WRITES
        writes.update(WEDDING_WRITES)
        from native946_wedding_banquet import REQUESTS as BANQUET_REQUESTS
        writes.update(BANQUET_REQUESTS)
        writes.update((2359,2360,615,3785,109,1898,1900,1901,1902,620,621,622,1505,1506,1507,316,317,318,319,320,321,4077,4078,4080,4081,3934,4095,4209,4210))
        if mid==1034:
            from native946_mount_spaces import space_kind
            if space_kind(self.character['map_id'])=='home':writes.add(mid)
        writes.update(FLAG_WRITES)
        from native946_daily_content import NATIVE_BUYS as SANJIE_EXCHANGE_BUYS
        writes.update(SANJIE_EXCHANGE_BUYS)
        from native946_sanjie_workshop import COMBINE as SANJIE_WORKSHOP_COMBINE
        writes.add(SANJIE_WORKSHOP_COMBINE)
        from native946_shangyu import BUY as SHANGYU_BUY
        writes.add(SHANGYU_BUY)
        from native946_guardian_chamber import WINDOW_BUY, OWNER_WRITES as SHOP_OWNER_WRITES
        writes.update(SHOP_OWNER_WRITES)
        writes.update((WINDOW_BUY,1840,1847,1851,1855,237,268,286,5403,5404,5510))
        writes.update(range(1779,1789))
        writes.add(SEND_FIREWORK)
        from native946_achievements import WRITES as ACHIEVEMENT_WRITES
        writes.update(ACHIEVEMENT_WRITES)
        from native946_cosmetics import WRITES as COSMETIC_WRITES
        from native946_mall_uses import WRITES as MALL_USE_WRITES
        from native946_refinement import WRITES as REFINEMENT_WRITES
        from native946_fashion_refinement import WRITES as FASHION_REFINEMENT_WRITES
        from native946_nice_ids import WRITES as NICE_ID_WRITES
        from native946_zengzhi import WRITES as ZENGZHI_WRITES
        from native946_gear_sockets import WRITES as SOCKET_WRITES
        from native946_gear_enhancements import WRITES as GEAR_ENHANCEMENT_WRITES
        from native946_jing_gems import WRITES as JING_GEM_WRITES
        from native946_guardian_ornaments import WRITES as ORNAMENT_WRITES
        from native946_neidan import WRITES as NEW_NEIDAN_WRITES
        from native946_guardian_jade import WRITES as JADE_WRITES
        from native946_guardian_equipment import REQUESTS as GUARDIAN_GEAR_WRITES
        writes.update(COSMETIC_WRITES)
        writes.update(MALL_USE_WRITES)
        writes.update(REFINEMENT_WRITES)
        writes.update(FASHION_REFINEMENT_WRITES)
        writes.update(NICE_ID_WRITES)
        writes.update(ZENGZHI_WRITES)
        writes.update(SOCKET_WRITES|GUARDIAN_GEAR_WRITES)
        writes.update(GEAR_ENHANCEMENT_WRITES)
        writes.update(JING_GEM_WRITES|ORNAMENT_WRITES)
        writes.update(NEW_NEIDAN_WRITES)
        writes.update(JADE_WRITES)
        from native946_inventory_features import WRITES as INVENTORY_WRITES
        writes.update(INVENTORY_WRITES)
        from native946_temp_inventory import REQUESTS as TEMP_INVENTORY_REQUESTS
        writes.update(TEMP_INVENTORY_REQUESTS)
        from native946_jueshi import WRITES as JUESHI_WRITES
        writes.update(JUESHI_WRITES)
        from native946_field_trials import WRITES as FIELD_TRIAL_WRITES
        writes.update(FIELD_TRIAL_WRITES)
        from native946_tasks import WRITES as TASK_WRITES
        from native946_daily_login_rewards import NEWS_SIGN
        writes.update(TASK_WRITES | {NEWS_SIGN})
        from native946_daily_quiz import ANSWER as DAILY_QUIZ_ANSWER
        writes.add(DAILY_QUIZ_ANSWER)
        from native946_guardian_ui import WRITES as GUARDIAN_UI_WRITES
        writes.update(GUARDIAN_UI_WRITES)
        from native946_court_native import ACTIONS as COURT_NATIVE_WRITES
        writes.update(COURT_NATIVE_WRITES)
        from native946_skillbooks import REQUESTS as BOOK_WRITES
        writes.update(BOOK_WRITES)
        from native946_guardian_acquisition import WRITES as ACQUISITION_WRITES
        writes.update(ACQUISITION_WRITES)
        from native946_guardian_lianqi import WRITES as LIANQI_WRITES
        writes.update(LIANQI_WRITES)
        from native946_guardian_lottery import WRITES as LOTTERY_WRITES
        writes.update(LOTTERY_WRITES)
        from native946_guardian_xp_forge import CONFIRM as CONFIRM_GUARDIAN_XP_FORGE
        writes.add(CONFIRM_GUARDIAN_XP_FORGE)
        from native946_shops import WRITES as SHOP_WRITES
        writes.update(SHOP_WRITES)
        from native946_skill6 import WRITES as SKILL6_WRITES
        writes.update(SKILL6_WRITES)
        from native946_growth_battle import WRITES as GROWTH_BATTLE_WRITES
        writes.update(GROWTH_BATTLE_WRITES)
        from native946_innate_training import WRITES as INNATE_TRAINING_WRITES
        writes.update(INNATE_TRAINING_WRITES)
        from native946_mount_stunts import WRITES as MOUNT_STUNT_WRITES
        from native946_mount_growth import WRITES as MOUNT_GROWTH_WRITES
        from native946_mount_mastery import WRITES as MOUNT_MASTERY_WRITES
        writes.update(MOUNT_STUNT_WRITES | MOUNT_GROWTH_WRITES | MOUNT_MASTERY_WRITES)
        from native946_friends import WRITES as FRIEND_WRITES
        writes.update(FRIEND_WRITES)
        from native946_race_fabao import WRITES as RACE_FABAO_WRITES
        writes.update(RACE_FABAO_WRITES)
        from native946_race_fabao_cultivation import WRITES as RACE_CULTIVATION_WRITES
        writes.update(RACE_CULTIVATION_WRITES)
        from native946_consignment import WRITES as CARD_WRITES
        writes.update(CARD_WRITES)
        from native946_guilds import WRITES as GUILD_WRITES
        from native946_guild_redpacks import WRITES as REDPACK_WRITES
        from native946_membership_rewards import WRITES as MEMBERSHIP_REWARD_WRITES
        from native946_new_guardian_lottery import WRITES as NEW_LOTTERY_WRITES
        from native946_server_benefits import WRITES as SERVER_BENEFIT_WRITES
        from native946_weekly_blessing import REQUESTS as BLESSING_WRITES
        writes.update(BLESSING_WRITES|{1390,5122})
        writes.update(GUILD_WRITES | REDPACK_WRITES | MEMBERSHIP_REWARD_WRITES | NEW_LOTTERY_WRITES | SERVER_BENEFIT_WRITES)
        from native946_guild_construction import WRITES as GUILD_BUILD_WRITES
        from native946_guild_exchange import WRITES as GUILD_EXCHANGE_WRITES
        from native946_guild_warehouse import WRITES as WAREHOUSE_WRITES
        writes.update(GUILD_BUILD_WRITES|GUILD_EXCHANGE_WRITES|WAREHOUSE_WRITES)
        from native946_guild_war import WRITES as GUILD_WAR_WRITES
        writes.update(GUILD_WAR_WRITES)
        from native946_summon_help import WRITES as SUMMON_HELP_WRITES
        writes.update(SUMMON_HELP_WRITES)
        from native946_guild_announcements import WRITES as GUILD_TEXT_WRITES
        writes.update(GUILD_TEXT_WRITES)
        from native946_dungeons import PUZZLE_REQUEST
        writes.add(PUZZLE_REQUEST)
        from native946_liangyi import WRITES as LIANGYI_WRITES
        writes.update(LIANGYI_WRITES)
        from native946_observed_requests import WRITES as OBSERVED_WRITES, MEMORY_ONLY as OBSERVED_MEMORY
        writes.update(OBSERVED_WRITES)
        from native946_panel_settings import WRITES as PANEL_SETTING_WRITES
        writes.update(PANEL_SETTING_WRITES)
        from native946_story_comments import WRITES as STORY_COMMENT_WRITES
        writes.update(STORY_COMMENT_WRITES)
        from native946_realm_membership import WRITES as MEMBERSHIP_WRITES
        writes.update(MEMBERSHIP_WRITES)
        from native946_replays import WRITES as REPLAY_WRITES
        writes.update(REPLAY_WRITES)
        from native946_realm_help import WRITES as HELP_WRITES
        writes.update(HELP_WRITES)
        from native946_forum import WRITES as FORUM_WRITES
        writes.update(FORUM_WRITES)
        from native946_fixed_recruit import WRITES as RECRUIT_WRITES
        writes.update(RECRUIT_WRITES)
        from native946_featured_signin import REQUESTS as SIGN_REQUESTS
        writes.update(SIGN_REQUESTS|{1495})
        writes.update((4621,5194,5195,1485))
        from native946_guild_preferences import WRITES as GUILD_PREFERENCE_WRITES
        writes.update(GUILD_PREFERENCE_WRITES)
        from native946_guardian_assist_roster import REQUESTS as ASSIST_ROSTER_WRITES
        writes.update(ASSIST_ROSTER_WRITES)
        from native946_client_reports import MEMORY_ONLY as CLIENT_REPORTS_MEMORY_ONLY
        memory_only=mid in CLIENT_REPORTS_MEMORY_ONLY or mid in OBSERVED_MEMORY or mid==3819 or mid==1643 and getattr(self.characters,'position_writer',None) is not None
        if self.npc_menu_memory_input(mid,reader):memory_only=True
        if mid in (742,1985,1986,2757) and self.progression._cache_enabled:
            memory_only=True
        if self.progression._cache_enabled and self.memory_only_battle_input(mid,reader):
            memory_only=True
        original_payload=reader.data[reader.offset:]
        committed=False
        try:
            if mid == 2184 and not _storage_retry:
                reader.finish()
                self.last_event = None
                battle = self.battle
                # Background acceptance can emit input-only ACKs before the real draw.
                if battle and battle.get('guardian_acceptance') and battle.get('_guardian_input_draw_acks', 0):
                    battle['_guardian_input_draw_acks'] -= 1
                    return None
                if battle and battle.get('late_round_ends', 0):
                    battle['late_round_ends'] -= 1
                    return None
                if not battle or battle['phase'] != 'drawing':
                    return None
                # Retain the received ACK if the write transaction must retry.
                battle['round_end_received'] = True
            # A successful transport receipt is checked before pin_position
            # reserves another revision or opens a writer transaction.
            if self.transport_retry(mid,reader):
                self.last_event=None
                return None
            self._serialize_after_commit=True
            try:
                with self.operation(write=mid in writes,memory_only=memory_only):
                    result=self._receive(mid,reader)
                committed=True
            finally:self._serialize_after_commit=False
            if not self.needs_render(result):return result
            for render_attempt in range(2):
                try:
                    with self.operation(write=True,memory_only=True):return self.render_packets(result)
                except StorageBusy:
                    if render_attempt==0:sleep(.004)
            essential=self.fallback_packets(result)
            return (*(essential if isinstance(essential,tuple) else (essential,) if essential else ()),
                    text_notice('操作已保存，附加面板暂时繁忙，可稍后重新打开。'))
        except StorageBusy as error:
            if not committed and not _storage_retry and (mid in (LAOQIU_CLAIM,SEND_FIREWORK,SHANGYU_BUY,CONFIRM_GUARDIAN_XP_FORGE,273,275,5418,5419,753,807,842,843,844,1032,1350,1716,2487,2176,2177,2178,2181,2182,2183,2184,2185) or mid in FLAG_WRITES or mid in QUICK_MEDICINE_REQUESTS or mid in SHOP_WRITES or mid in COSMETIC_WRITES or mid in BOOK_WRITES or mid in LOTTERY_WRITES or mid in NICE_ID_WRITES or mid in SANJIE_EXCHANGE_BUYS or mid in LIANGYI_WRITES):
                from native946_runtime import METRICS
                from native946_login import MessageReader
                METRICS.increment('native_storage_retries');sleep(.004)
                retry_reader = MessageReader(original_payload)
                flags = mid in FLAG_WRITES or (mid == 1032 and any(
                    isinstance(action, dict) and action.get('kind') == 'flight_flag'
                    for action in self.dialog_actions))
                receive = self._receive_local if flags else self.receive
                result=receive(mid,retry_reader,_storage_retry=True)
                if not (self.last_event or {}).get('storage_busy'):METRICS.increment('native_storage_retry_recovered')
                return result
            self.last_event={'action':'action_rejected','reason':str(error),'storage_busy':True}
            notice=text_notice(str(error))
            if mid==1643:
                return (notice,packet(1606,['number','word','word'],[self.character['id'],self.character['x'],self.character['y']]))
            retry=self.retry_battle_input(mid)
            return (notice,*retry) if retry else notice
        except (ValueError,IntegrityError) as error:
            if isinstance(error,IntegrityError):
                from native946_player_market import HOLD_ERROR
                if str(error)!=HOLD_ERROR:raise
            self.last_event={'action':'action_rejected','reason':str(error)}
            notice=text_notice(str(error));retry=self.retry_battle_input(mid)
            return (notice,*retry) if retry else notice

    def _receive(self, mid, reader):
        self.last_event = None
        from native946_local_queries import REQUESTS as LOCAL_QUERIES, receive as local_query
        from native946_panel_settings import REQUESTS as PANEL_SETTINGS, receive as panel_settings
        if mid in (5451,5452,5453,5454):
            from native946_national_day_painting import receive as painting
            return painting(self,mid,reader)
        if mid in (4621,4622):
            from native946_fashion_selection import receive as fashion_selection
            return fashion_selection(self,mid,reader)
        from native946_story_comments import REQUESTS as STORY_COMMENTS, receive as story_comment
        from native946_realm_membership import REQUESTS as REALM_MEMBERSHIP, receive as realm_membership
        from native946_replays import REQUESTS as REPLAY_REQUESTS, receive as realm_replay
        from native946_realm_help import REQUESTS as HELP_REQUESTS, receive as realm_help
        from native946_farm import REQUESTS as FARM_REQUESTS, receive as farm_receive
        if mid in FARM_REQUESTS:
            return farm_receive(self,mid,reader)
        from native946_forum import REQUESTS as FORUM_REQUESTS, receive as forum_receive
        if mid in (5469,5498):
            from native946_equipment_atlas import receive as gear_atlas
            return gear_atlas(mid,reader)
        from native946_fixed_recruit import REQUESTS as RECRUIT_REQUESTS,receive as fixed_recruit
        if mid in RECRUIT_REQUESTS:return fixed_recruit(self,mid,reader)
        from native946_featured_signin import REQUESTS as SIGN_REQUESTS,receive as featured_signin
        if mid in SIGN_REQUESTS:return featured_signin(self,mid,reader)
        if mid==1495:
            from native946_login import MessageReader as SignEventReader
            if SignEventReader(reader.data[reader.offset:]).integer()==47:return featured_signin(self,mid,reader)
        if mid in FORUM_REQUESTS:
            return forum_receive(self,mid,reader)
        if mid in HELP_REQUESTS:
            return realm_help(self,mid,reader)
        if mid in REPLAY_REQUESTS:
            return realm_replay(self,mid,reader)
        if mid in REALM_MEMBERSHIP:
            return realm_membership(self, mid, reader)
        if mid in STORY_COMMENTS:
            return story_comment(self, mid, reader)
        if mid in PANEL_SETTINGS:
            return panel_settings(self, mid, reader)
        from native946_guild_preferences import REQUESTS as GUILD_PREFERENCES, receive as guild_preferences
        if mid in GUILD_PREFERENCES:
            return guild_preferences(self, mid, reader)
        from native946_guardian_assist_roster import REQUESTS as ASSIST_ROSTER, receive as assist_roster
        if mid in ASSIST_ROSTER:
            # 派遣/召回只回 3554 的话，客户端只更新守护状态标签，不会重排队伍
            # 面板 2~5 号阵位：要等下次打开队伍页、服务端重发 3228 才看到助战卡
            # （单人队伍时最明显）。这里补一份队伍面板，让点派遣即刻出现、点召回
            # 即刻消失。native946_summon_help 每次热更都会重载，从它取最新实现。
            from native946_summon_help import team_packets as team_refresh
            result = (*assist_roster(self, mid, reader), *team_refresh(self))
            if mid == 3555:
                # 客户端「召回」按钮只发 s_summon_help_linedown，脚本里没有像派遣
                # 那样再调 release()，所以「助战守护选择」窗口会停在已召回的守护上；
                # 补一条关闭面板指令，让窗口随召回一起关掉（等同点右上角 X）。
                # 名字必须是 PANEL_MGR 的模块名：客户端队伍面板用
                # PANEL_MGR.show('dlg_summon_help_war_main', ...) 打开它，
                # 而 'summon_help_war_main' 只是它的 UI 模板名、关不掉。
                return (*result, packet(1183, ['string'], ['dlg_summon_help_war_main']))
            return result
        if mid in LOCAL_QUERIES:
            return local_query(self,mid,reader)
        from native946_observed_requests import REQUESTS as OBSERVED_REQUESTS, receive as observed_request
        if mid in OBSERVED_REQUESTS:
            return observed_request(self, mid, reader)
        from native946_client_reports import REQUESTS as CLIENT_REPORTS, receive as client_report
        if mid in CLIENT_REPORTS:
            return client_report(self, mid, reader)
        from native946_guardian_flash import REQUESTS as FLASH_QUEUE_REQUESTS, receive as flash_queue
        if mid in FLASH_QUEUE_REQUESTS:
            return flash_queue(self, mid, reader)
        if mid == 3014:
            from native946_role_artifacts import active_effect_prompt
            reader.finish()
            return active_effect_prompt(self)
        from native946_jueshi import REQUESTS as JUESHI_REQUESTS, receive as jueshi_receive
        if mid in JUESHI_REQUESTS:
            # 绝世神器面板（s_weapon2_*）：配方与结算见 native946_jueshi，
            # 回包字段布局取自 bin_script.wdf 的 pto 定义。
            return jueshi_receive(self, mid, reader)
        from native946_field_trials import REQUESTS as FIELD_TRIAL_REQUESTS, receive as field_trial_receive
        if mid in FIELD_TRIAL_REQUESTS:
            # 神器试炼「嘉奖礼包」原生窗口的「领取奖励」按钮（2578）。
            return field_trial_receive(self, mid, reader)
        # 场景/聊天里点其他玩家头像：用原生 c_player_siminfo 打开信息卡。
        from native946_player_cards import REQUESTS as CARD_REQUESTS, receive as card_receive
        if mid in CARD_REQUESTS:
            return card_receive(self, reader, mid)
        from native946_flight_flags import REQUESTS as FLAG_REQUESTS, FlightFlags
        if mid in FLAG_REQUESTS:
            return FlightFlags(self).receive(mid, reader)
        from native946_npc_services import LAOQIU_CLAIM, NpcServices
        if mid == LAOQIU_CLAIM:
            return NpcServices(self).claim_laoqiu(reader)
        if mid == 1459:
            from native946_party import in_team_range
            from native946_world import INSTANCE_SCENES
            action=reader.integer()
            reader.finish()
            # 946 ACTION_INFO contains 13 named entries available on Alt+N.
            if not 1<=action<=13 or self.battle or self.character.get('appearance',{}).get('mount_shape'):
                raise ValueError('请下坐骑并在战斗外选择列表中的人物动作。')
            reply=packet(1277,['number','number'],[self.character['id'],action])
            if self.character['map_id'] not in INSTANCE_SCENES:
                with self.party_service.lock:
                    for peer in tuple(self.party_service.games.values()):
                        if peer is not self and getattr(peer,'_party_connected',False) and not peer.battle and in_team_range(peer,self,96):
                            self.party_service.enqueue(peer,reply)
            return reply
        if mid in (4017,4018):
            raise ValueError('请先进入多守护战局，再选择守护或阵位。')
        if mid in (5194,5195):
            from native946_battle_plans import receive as battle_plan_request
            return battle_plan_request(self,mid,reader)
        if mid in (4427,4428):
            from native946_fight_summary import receive as summary_request
            return summary_request(self,mid,reader)
        if mid == 2174:
            from native946_world import world
            reader.finish()
            if not self.battle:
                raise ValueError('当前未进入战场。')
            scene = self.character['map_id']
            wild = getattr(self, '_wild_battle', None)
            background = wild.zone['battle_map'] if wild else world().battle_map(scene)
            name = world().scene(scene)['scene_name']
            return packet(2132, ['string'], [f'{name}（场景{scene}）#r当前战场地形编号：{background}'])
        if mid == 4022:
            battle = self.party_service.battles.get(self.character['id'])
            if not battle or battle.state['phase'] == 'finished':
                raise ValueError('当前没有可指挥的组队战斗。')
            return battle.receive(self, mid, reader)
        from native946_song_fireworks import SEND_FIREWORK, release as release_fireworks
        if mid == SEND_FIREWORK:
            return release_fireworks(self, reader)
        from native946_premium_items import AUTO_MEDICAL_TIME_REQUEST, auto_medical_time
        from native946_reserve_food import FAST_USE, open_selection
        if mid == AUTO_MEDICAL_TIME_REQUEST:
            return auto_medical_time(self, reader)
        if mid == FAST_USE:
            return open_selection(self, reader)
        from native946_temp_inventory import PAGE as TEMP_PAGE, REQUESTS as TEMP_REQUESTS, receive as temp_receive
        if mid in TEMP_REQUESTS:return temp_receive(self, mid, reader)
        from native946_achievements import REQUEST_TYPES as ACHIEVEMENT_REQUESTS, receive as achievement_receive
        # 珍稀守护进阶的二次确认框（1020）点完回的是 1031，且和殊勋/当铺共用这个号，
        # 先按会话认领，认不出来再交给后面各自的处理分支。
        if mid == 1031 and getattr(self, 'rare_upgrade_session', None):
            from native946_rare_guardians import confirm_upgrade
            return confirm_upgrade(self, reader)
        if mid==1031 and (session:=getattr(self,'npc_service_session',None)) and session['kind']=='pawnshop' and session.get('pending'):
            from native946_login import MessageReader
            probe=MessageReader(reader.data[reader.offset:])
            answer,token=probe.take(1)[0],probe.integer()
            probe.finish()
            if token==session['pending'][0]:
                from native946_npc_services import NpcServices
                from native946_pawnshop import Pawnshop
                return Pawnshop(NpcServices(self)).confirm(answer,token)
        if mid in ACHIEVEMENT_REQUESTS:
            return achievement_receive(self, mid, reader)
        from native946_friends import REQUESTS as FRIEND_REQUESTS, Friends
        if mid in FRIEND_REQUESTS:return Friends(self).receive(mid,reader)
        from native946_friend_chat import REQUESTS as FRIEND_CHAT_REQUESTS, FriendChat
        if mid in FRIEND_CHAT_REQUESTS:return FriendChat(self).receive(mid,reader)
        from native946_chat_links import REQUESTS as CHAT_LINK_REQUESTS, ChatLinks
        if mid in CHAT_LINK_REQUESTS:return ChatLinks(self).receive(mid,reader)
        from native946_race_fabao import REQUESTS as RACE_FABAO_REQUESTS, receive as race_fabao_receive
        if mid in RACE_FABAO_REQUESTS:return race_fabao_receive(self,mid,reader)
        from native946_race_fabao_cultivation import REQUESTS as RACE_CULTIVATION_REQUESTS, receive as race_cultivation_receive
        if mid in RACE_CULTIVATION_REQUESTS:return race_cultivation_receive(self,mid,reader)
        if mid==5259:
            from native946_race_fabao_battle import submit, view
            from native946_role_battle import solo_fighters

            if not self.battle:raise ValueError('只有战斗中才能释放种族法宝。')
            cid=self.character['id']
            submit(self.battle,solo_fighters(self),cid,reader)
            return view(self.battle,cid)
        from native946_server_benefits import REQUESTS as SERVER_BENEFITS, receive as server_benefit
        if mid==1855:
            from native946_guardian_merit import buy
            return buy(self,reader)
        from native946_chamber_market import REQUESTS as CHAMBER_MARKET,receive as chamber_market
        if mid in CHAMBER_MARKET:return chamber_market(self,mid,reader)
        from native946_growth_assessment import REQUESTS as GROWTH_ASSESSMENT,receive as assess_growth
        if mid in GROWTH_ASSESSMENT:return assess_growth(self,mid,reader)
        if mid in SERVER_BENEFITS:return server_benefit(self,mid,reader)
        from native946_weekly_blessing import REQUESTS as BLESSINGS,receive as weekly_blessing
        if mid in BLESSINGS:return weekly_blessing(self,mid,reader)
        if mid==4208:
            from native946_premium_items import blessing_description
            return blessing_description(self,reader)
        from native946_membership_rewards import REQUESTS as MEMBERSHIP_REWARD_REQUESTS, receive as membership_reward
        if mid in MEMBERSHIP_REWARD_REQUESTS:return membership_reward(self,mid,reader)
        from native946_guild_redpacks import REQUESTS as REDPACK_REQUESTS, receive as redpack_receive
        if mid in REDPACK_REQUESTS:return redpack_receive(self,mid,reader)
        from native946_guilds import REQUESTS as GUILD_REQUESTS, receive as guild_receive
        if mid in GUILD_REQUESTS:return guild_receive(self,mid,reader)
        from native946_guild_announcements import INPUT as GUILD_TEXT_INPUT, REQUESTS as GUILD_TEXT_REQUESTS
        from native946_guild_announcements import matches as guild_text_matches, receive as guild_text_receive
        from native946_guild_warehouse import REQUESTS as DEPOT,receive as depot_receive
        if mid in DEPOT:return depot_receive(self,mid,reader)
        if mid==GUILD_TEXT_INPUT and guild_text_matches(self,reader,'_guild_depot_input'):
            from native946_guild_warehouse import save_input
            return save_input(self,reader)
        if mid==1753:
            from native946_house_notes import delete as delete_note
            return delete_note(self,reader)
        if mid==GUILD_TEXT_INPUT and guild_text_matches(self,reader,'_house_note_session'):
            from native946_house_notes import submit as submit_house_note
            return submit_house_note(self,reader)
        if mid == GUILD_TEXT_INPUT and guild_text_matches(self,reader,'_friend_signature_session'):
            from native946_friends import save_signature
            return save_signature(self,reader)
        if mid in GUILD_TEXT_REQUESTS or (mid == GUILD_TEXT_INPUT and guild_text_matches(self, reader)):
            return guild_text_receive(self, mid, reader)
        from native946_guild_construction import REQUESTS as GUILD_BUILD_REQUESTS, receive as guild_build_receive
        if mid in GUILD_BUILD_REQUESTS:return guild_build_receive(self,mid,reader)
        from native946_guild_exchange import REQUESTS as GUILD_EXCHANGE,receive as guild_exchange
        if mid in GUILD_EXCHANGE:return guild_exchange(self,mid,reader)
        from native946_guild_war import REQUESTS as GUILD_WAR_REQUESTS, receive as guild_war_receive
        if mid in GUILD_WAR_REQUESTS:return guild_war_receive(self,mid,reader)
        from native946_summon_help import REQUESTS as SUMMON_HELP_REQUESTS, receive as summon_help_receive
        if mid in SUMMON_HELP_REQUESTS:return summon_help_receive(self,mid,reader)
        from native946_dungeons import PUZZLE_REQUEST, receive_puzzle
        if mid == 4167:
            from native946_dungeon_routes import DungeonRoute
            reader.finish()
            return DungeonRoute(self).tianpeng_progress()
        if mid == PUZZLE_REQUEST:return receive_puzzle(self,reader)
        from native946_liangyi import REQUESTS as LIANGYI_REQUESTS, Liangyi
        if mid in LIANGYI_REQUESTS:return Liangyi(self).receive(mid,reader)
        from native946_innate_training import InnateTraining, REQUESTS as INNATE_TRAINING_REQUESTS
        if mid in INNATE_TRAINING_REQUESTS:return InnateTraining(self).receive(mid,reader)
        from native946_mount_growth import MountGrowth, REQUESTS as MOUNT_GROWTH_REQUESTS
        if mid in MOUNT_GROWTH_REQUESTS:return MountGrowth(self).receive(mid,reader)
        from native946_mount_mastery import MountMastery, REQUESTS as MOUNT_MASTERY_REQUESTS
        if mid in MOUNT_MASTERY_REQUESTS:return MountMastery(self).receive(mid,reader)
        from native946_zengzhi import (REQUESTS as ZENGZHI_REQUESTS, receive as zengzhi_receive,
                                       has_input_session as zengzhi_input_open)
        if mid in ZENGZHI_REQUESTS and (mid != 1033 or zengzhi_input_open(self)):
            return zengzhi_receive(self,mid,reader)
        from native946_mount_stunts import MountStunts, REQUESTS as MOUNT_STUNT_REQUESTS
        if mid in MOUNT_STUNT_REQUESTS:return MountStunts(self).receive(mid,reader)
        from native946_growth_battle import GrowthBattle, REQUESTS as GROWTH_BATTLE_REQUESTS, ICON as GROWTH_BATTLE_ICON
        if mid in GROWTH_BATTLE_REQUESTS:return GrowthBattle(self).receive(mid,reader)
        from native946_skill6 import REQUESTS as SKILL6_REQUESTS, receive as skill6_receive
        if mid in SKILL6_REQUESTS:return skill6_receive(self,mid,reader)
        from native946_gear_sockets import REQUESTS as SOCKET_REQUESTS, receive as socket_receive
        if mid in SOCKET_REQUESTS:return socket_receive(self,mid,reader)
        from native946_gear_enhancements import GearEnhancements, REQUESTS as ENHANCEMENT_REQUESTS
        if mid in ENHANCEMENT_REQUESTS:return GearEnhancements(self).receive(mid,reader)
        from native946_jing_gems import REQUESTS as GEM_REQUESTS, receive as gem_receive
        if mid in GEM_REQUESTS:return gem_receive(self,mid,reader)
        from native946_guardian_ornaments import REQUESTS as ORNAMENT_REQUESTS, receive as ornament_receive
        if mid in ORNAMENT_REQUESTS:return ornament_receive(self,mid,reader)
        from native946_guardian_equipment import REQUESTS as GUARDIAN_GEAR_REQUESTS, receive as guardian_gear_receive
        if mid in GUARDIAN_GEAR_REQUESTS:return guardian_gear_receive(self,mid,reader)
        if mid==1033:
            # 叠加道具（守护经验丹等）右键后弹出的数量输入框：只认本次会话 token。
            from native946_item_use import quantity_matches, quantity_submit
            if quantity_matches(self, reader):
                return quantity_submit(self, reader)
        from native946_inventory_locks import InventoryLocks
        locks=InventoryLocks(self)
        if mid==882:
            operation,iid=reader.integer(),reader.integer();reader.finish()
            return locks.open(operation,iid)
        if mid in (883,884):
            reader.finish()
            return locks.reset() if mid==883 else locks.open(4)
        if mid==1033 and locks.matches(reader):return locks.input(reader)
        if mid==1033:
            from native946_ordinary_gems import matches as gem_input_matches, submit as gem_input
            if gem_input_matches(self, reader):
                return gem_input(self, reader)
        from native946_inventory import InventoryButtons,REQUESTS as INVENTORY_REQUESTS
        if mid in INVENTORY_REQUESTS:return InventoryButtons(self).receive(mid,reader)
        from native946_guardian_lianqi import GuardianLianqi,REQUESTS as LIANQI_REQUESTS
        if mid in LIANQI_REQUESTS:return GuardianLianqi(self).receive(mid,reader)
        from native946_guardian_acquisition import GuardianAcquisition,REQUESTS as ACQUISITION_REQUESTS
        if mid in ACQUISITION_REQUESTS:return GuardianAcquisition(self).receive(mid,reader)
        from native946_anniversary_cards import REQUESTS as ANNIVERSARY_REQUESTS, receive as anniversary_receive
        if mid in ANNIVERSARY_REQUESTS:return anniversary_receive(self,mid,reader)
        from native946_new_guardian_lottery import NewGuardianLottery,REQUESTS as NEW_LOTTERY_REQUESTS,ICON as NEW_LOTTERY_ICON
        if mid in NEW_LOTTERY_REQUESTS:return NewGuardianLottery(self).receive(mid,reader)
        from native946_guardian_lottery import GuardianLottery,REQUESTS as LOTTERY_REQUESTS,ICON as LOTTERY_ICON
        if mid in LOTTERY_REQUESTS:
            if mid!=1390:return GuardianLottery(self).receive(mid,reader)
            from native946_login import MessageReader
            probe=MessageReader(reader.data[reader.offset:]);icon=probe.integer();probe.finish()
            if icon in (102,109):
                from native946_battle_pass import open_panel
                reader.integer();reader.finish()
                return open_panel(self,'new' if icon==109 else 'normal')
            if icon in (100,151,152):
                reader.integer();reader.finish()
                if icon==151:
                    from native946_weekly_blessing import receive as weekly_panel
                    return weekly_panel(self,5371,MessageReader(b''))
                from native946_server_benefits import main as benefit_main
                return benefit_main('new' if icon==100 else 'featured')
            if icon==NEW_LOTTERY_ICON:
                reader.integer();reader.finish()
                return NewGuardianLottery(self).panel(announce=True)
            if icon==11:
                reader.integer();reader.finish()
                from native946_membership_rewards import receive as membership_reward
                return membership_reward(self,2405,MessageReader(b''))
            if icon==LOTTERY_ICON:return GuardianLottery(self).receive(mid,reader)
            if icon==GROWTH_BATTLE_ICON:return GrowthBattle(self).panel()
            from native946_classified_mall import ClassifiedMall, ICON as CLASSIFIED_MALL_ICON
            if icon==CLASSIFIED_MALL_ICON:return ClassifiedMall(self).open()
            from native946_player_auction import Auction, ICON as PLAYER_AUCTION_ICON
            if icon==PLAYER_AUCTION_ICON:return Auction(self).open()
        from native946_guardian_ui import GuardianUI,REQUESTS as GUARDIAN_UI_REQUESTS
        from native946_guardian_jade import Cultivation,REQUESTS as JADE_REQUESTS
        if mid in JADE_REQUESTS:return Cultivation(self).receive(mid,reader)
        if mid == 727 and self.character['id'] in getattr(self.party_service, 'trades', {}):
            from native946_trade import Trade

            sid = reader.integer()
            reader.finish()
            preview = Trade(self.party_service, self).guardian_preview(sid)
            return preview if preview is not None else GuardianUI(self).information(sid)
        if mid in GUARDIAN_UI_REQUESTS:return GuardianUI(self).receive(mid,reader)
        from native946_court_native import REQUESTS as COURT_NATIVE_REQUESTS,receive as court_native_receive
        if mid in COURT_NATIVE_REQUESTS:return court_native_receive(self,mid,reader)
        from native946_tasks import TaskJournal
        from native946_shops import Shops,REQUESTS as SHOP_REQUESTS
        if mid in SHOP_REQUESTS:return Shops(self).receive(mid,reader)
        handled,task_reply=TaskJournal(self).receive(mid,reader)
        if handled:return task_reply
        from native946_activities import Activities
        handled,activity_reply=Activities(self).receive(mid,reader)
        if handled:return activity_reply
        if mid==1980:
            from native946_task_chain import receive as chain_receive
            handled,reply=chain_receive(self,mid,reader)
            if handled:return reply
            from native946_login import MessageReader
            probe=MessageReader(reader.data[reader.offset:]);qid=probe.integer();probe.finish()
            if qid>=930001:
                reader.integer();reader.finish()
                from native946_npc_quests import Quests
                quests=Quests(self);quests.cancel(qid-930000)
                return self.defer_packets(lambda:(*self.progression.task_packets(),*quests.scene_packets(),numbers(1966,qid)))
        from native946_skillbooks import SkillBooks,REQUESTS as BOOK_REQUESTS,SKILLS as BOOK_SKILLS
        if mid in BOOK_REQUESTS:
            from native946_login import MessageReader
            from native946_guardian_innate import SKILLS as INNATE_SKILLS
            probe=MessageReader(reader.data[reader.offset:])
            probe.integer();skill=probe.integer();probe.finish()
            if skill in BOOK_SKILLS or skill in INNATE_SKILLS:return SkillBooks(self.summons).receive(self,mid,reader)
        from native946_guardian_xp_forge import REQUESTS as XP_FORGE_REQUESTS, receive as xp_forge
        if mid in XP_FORGE_REQUESTS:
            return xp_forge(self,mid,reader)
        from native946_daily_quiz import OPEN as OPEN_QUIZ, ANSWER as ANSWER_QUIZ, receive as daily_quiz
        if mid in (OPEN_QUIZ,ANSWER_QUIZ):
            return daily_quiz(self,mid,reader)
        from native946_guardian_rules import PENDING_REQUESTS,reject_unverified
        if mid in PENDING_REQUESTS:return reject_unverified(self,mid,reader)
        if mid==2488:
            wid=reader.take(1)[0];reader.finish()
            from native946_crafting import Crafting
            return Crafting(self).open(wid)
        if mid in (273,275):
            equip,material,medicine,owner=[reader.integer() for _ in range(4)]
            mode=reader.take(1)[0] if mid==275 else 0;reader.finish()
            from native946_crafting import Crafting
            return Crafting(self).produce(mid,equip,material,medicine,owner,mode)
        if mid in (5418,5419):
            equip=reader.integer();materials=[reader.integer() for _ in range(reader.take(1)[0])]
            medicine,owner=reader.integer(),reader.integer()
            mode=reader.take(1)[0] if mid==5419 else 0;reader.finish()
            from native946_crafting import Crafting
            return Crafting(self).produce(273 if mid==5418 else 275,equip,materials,medicine,owner,mode)
        from native946_cosmetics import Cosmetics, REQUESTS as COSMETIC_REQUESTS, DATA as COSMETIC_DATA
        from native946_mall_uses import MallUses, REQUESTS as MALL_USE_REQUESTS
        if mid in MALL_USE_REQUESTS:
            if self.battle is not None and mid!=112:raise ValueError('请先完成当前战斗。')
            return MallUses(self).receive(mid,reader)
        if mid in COSMETIC_REQUESTS:
            if self.battle:raise ValueError('请先结束战斗再办理外观业务。')
            return Cosmetics(self).receive(mid,reader)
        from native946_refinement import Refinement, REQUESTS as REFINEMENT_REQUESTS
        if mid in REFINEMENT_REQUESTS:
            if self.battle:raise ValueError('请先结束战斗再炼化。')
            return Refinement(self).receive(mid,reader)
        from native946_fashion_refinement import FashionRefinement, REQUESTS as FASHION_REFINEMENT_REQUESTS
        if mid in FASHION_REFINEMENT_REQUESTS:
            if self.battle:raise ValueError('请先结束战斗再操作时装。')
            return FashionRefinement(self).receive(mid,reader)
        from native946_nice_ids import NiceIds, REQUESTS as NICE_ID_REQUESTS
        if mid in NICE_ID_REQUESTS:
            return NiceIds(self).receive(mid,reader)
        from native946_garden import REQUESTS as GARDEN_REQUESTS,receive as garden_request
        if mid in GARDEN_REQUESTS:return garden_request(self,mid,reader)
        from native946_community import REQUESTS as HOUSING_REQUESTS
        if mid in HOUSING_REQUESTS:
            from native946_community import receive as housing_request
            return housing_request(self,mid,reader)
        if 316<=mid<=321:
            from native946_guardian_furnace import receive as guardian_furnace
            return guardian_furnace(self,mid,reader)
        if mid in (4077,4078,4080,4081):
            from native946_trial_gift import receive as trial_gift
            return trial_gift(self,mid,reader)
        if mid in (3934,3936,3937,4095,4097,4098,4209,4210):
            from native946_battle_pass import receive as scroll_request
            return scroll_request(self,mid,reader)
        if mid in (1505,1506,1507):
            from native946_house_treasures import receive as treasure_forge
            return treasure_forge(self,mid,reader)
        if 620<=mid<=623:
            from native946_house_furniture import receive as manage_furniture
            return manage_furniture(self,mid,reader)
        if 1894<=mid<=1903:
            from native946_home_furnace import receive as furnace_request
            return furnace_request(self,mid,reader)
        if mid==109:
            from native946_zodiac_idioms import receive as choose_idiom
            return choose_idiom(self,reader)
        if mid in (615,1405,3785):
            from native946_friend_recommendation import receive as referral_request
            return referral_request(self,mid,reader)
        if mid in (2359,2360):
            from native946_wedding_parade import select as parade_route,shop as parade_shop
            index=reader.integer();reader.finish()
            return parade_route(self,index) if mid==2359 else parade_shop(self,index)
        if 2198<=mid<=2204 or mid==2358:
            from native946_wedding_banquet import receive as banquet_request
            return banquet_request(self,mid,reader)
        if 2353<=mid<=2357:
            from native946_wedding import receive as wedding_request
            return wedding_request(self,mid,reader)
        if 936<=mid<=941:
            from native946_dating import receive as dating_request
            return dating_request(self,mid,reader)
        if mid in (22,1535,1536):
            from native946_old_rankings import receive as old_ranking
            return old_ranking(self,mid,reader)
        if 1779<=mid<=1788:
            from native946_mentorship import receive as mentor_request
            return mentor_request(self,mid,reader)
        if mid in (5402,5403,5404,5405,5510):
            from native946_liunian_tower import receive as tower_request
            return tower_request(self,mid,reader)
        if mid in (237,268,285,286):
            from native946_gathering import cancel,offline_panel,start
            if mid in (285,286):return offline_panel(self,mid,reader)
            tool=reader.integer() if mid==237 else None
            reader.finish()
            return start(self,tool) if mid==237 else cancel(self)
        from native946_workshops import BUSINESS_FLAG_REQUESTS, Workshops
        if mid in BUSINESS_FLAG_REQUESTS:
            if self.battle:raise ValueError('请先结束战斗再查看作坊。')
            return Workshops(self).flag_production(mid, reader)
        if mid in (289,3597,2487):
            wid=reader.take(1)[0] if mid==2487 else None;reader.finish()
            workshop=Workshops(self)
            if mid==2487:return workshop.join(wid)
            if mid==3597:return workshop.open()
            if self.battle:raise ValueError('请先结束战斗再查看作坊。')
            from native946_gathering import report
            with self.progression.transaction(write=False) as db:return report(db,self.progression.cid)
        from native946_sanjie_workshop import COMBINE as SANJIE_WORKSHOP_COMBINE
        if mid==SANJIE_WORKSHOP_COMBINE:
            from native946_sanjie_workshop import combine
            return combine(self,reader)
        from native946_workshops import DATA as WORKSHOP_DATA
        if str(mid) in WORKSHOP_DATA['unavailable_requests']:
            for field in WORKSHOP_DATA['unavailable_requests'][str(mid)]:
                if len(field)>2:
                    for _ in range(reader.take(1)[0]):reader.integer()
                elif field[1]=='byte':reader.take(1)
                else:reader.integer()
            reader.finish()
            from native946_workshops import Workshops
            return Workshops(self).unavailable('作坊加工或培养')
        if mid==842:
            args=[reader.integer() for _ in range(5)];reader.finish()
            from native946_npc_services import NpcServices
            from native946_guild_warehouse import PAGES as DEPOT_PAGES,organize
            if args[3] in DEPOT_PAGES:return organize(self,*args)
            return NpcServices(self).storage_transfer(*args)
        if mid in (3236,3816):
            nid,page=reader.integer(),reader.integer();reader.finish()
            from native946_npc_services import NpcServices
            return NpcServices(self).storage_permission(nid,page,mid==3816)
        if mid in (4512,4513):
            from native946_npc_services import NpcServices
            warehouse=NpcServices(self)
            bag_type=reader.integer()
            if mid==4512:
                page=reader.integer();reader.finish()
                return warehouse.storage_search_open(bag_type,page)
            item_types=[reader.integer() for _ in range(reader.take(1)[0])];reader.finish()
            return warehouse.storage_search(bag_type,item_types)
        if mid in (843,844):
            item_id,count=reader.integer(),reader.integer();reader.finish()
            from native946_npc_services import NpcServices
            from native946_pawnshop import Pawnshop
            pawnshop=Pawnshop(NpcServices(self))
            return pawnshop.quote_pawn(item_id,count) if mid==843 else pawnshop.exchange(mid,item_id,count)
        if mid==1350:
            operation,amount=reader.integer(),reader.integer();reader.finish()
            from native946_npc_services import NpcServices
            return NpcServices(self).bank(operation,amount)
        if mid==1703:
            npc,reward,category=reader.integer(),reader.integer(),reader.integer();reader.finish()
            from native946_npc_services import NpcServices
            return NpcServices(self).restore_pearl(npc,reward,category)
        from native946_daily_content import (NATIVE_BUYS as SANJIE_EXCHANGE_BUYS,
                                             NATIVE_VIEWS as SANJIE_EXCHANGE_VIEWS,
                                             receive as sanjie_exchange_buy, receive_view as sanjie_exchange_view)
        if mid in SANJIE_EXCHANGE_BUYS:
            return sanjie_exchange_buy(self,mid,reader)
        if mid in SANJIE_EXCHANGE_VIEWS:
            return sanjie_exchange_view(self,mid,reader)
        from native946_shangyu import BUY as SHANGYU_BUY, QUERY as SHANGYU_QUERY, receive as shangyu_exchange
        if mid in (SHANGYU_BUY, SHANGYU_QUERY):
            return shangyu_exchange(self, mid, reader)
        if mid==1716:
            npc,kind,amount=reader.integer(),reader.integer(),reader.integer();reader.finish()
            from native946_npc_services import NpcServices
            return NpcServices(self).buy(npc,kind,amount)
        if mid==2317:
            reader.finish()
            if self.battle is None:
                return MountStunts(self).control_list(2274)
            return self.battle_call_list()
        if mid==729:
            mode=reader.integer();reader.finish()
            return self.progression.resistance_packet(mode)
        if mid in (3420,3421):
            from native946_training import learn,upgrade,upgrade_packet,list_packet
            skill=reader.integer()
            count=reader.integer() if mid==3421 else None
            reader.finish()
            if self.battle:raise ValueError('请先完成当前战斗。')
            if mid==3420:learn(self.progression,skill)
            else:upgrade(self.progression,skill,count)
            return self.defer_packets(lambda:(*self.progression.attribute_packets(),list_packet(self.progression),upgrade_packet(self.progression,skill)))
        if mid==741:
            points=[reader.integer() for _ in range(13)]
            if any(n<0 or n>115 for n in points):raise ValueError('抗性点分配无效。')
            reader.finish()
            if self.battle:raise ValueError('战斗中不能修改抗性培养。')
            from native946_training import allocate
            allocate(self.progression,points)
            return self.defer_packets(lambda:(*self.progression.attribute_packets(),self.progression.resistance_packet(1)))
        if mid in (753,755,765,766,767,5226,5227,5228,5229):
            sid,nid=reader.integer(),reader.integer()
            options=(reader.integer(),reader.integer()) if mid==5226 else ()
            reader.finish()
            from native946_neidan import META as NEW_NEIDAN, NewNeidan
            if nid in NEW_NEIDAN:return NewNeidan(self.summons).receive(self,mid,sid,nid,options)
            if self.battle:raise ValueError('战斗中不能培养内丹。')
            if mid in (753,755,767) and nid not in NEW_NEIDAN:
                from native946_neidan_legacy import LegacyNeidan
                pills=LegacyNeidan(self.summons)
                if mid==753:pills.convert(sid,nid)
                elif mid==755:pills.drop(sid,nid)
                else:pills.reborn(sid,nid)
                self.last_event={'action':'summon_neidan_request','message_id':mid,'summon_id':sid,'neidan_id':nid}
                # Return the preserved pill item only after its transaction
                # commits; refresh the installed list in that same response.
                return self.defer_packets(lambda:(
                    *(self.progression.item_packets() if mid==755 else ()),
                    self.summons.neidan_packet(sid),*self.summons.info_packets(sid)))
            self.summons.get(sid)
            raise ValueError('该内丹操作暂不可用，本次未消耗资源。')
        from native946_guardian_chamber import GuardianChamber, WINDOW_REQUESTS
        if mid in WINDOW_REQUESTS:
            from native946_shop_trade import active as item_trade_active, receive as item_trade_receive
            if item_trade_active(self):
                return item_trade_receive(self,mid,reader)
            return GuardianChamber(self).native_request(mid,reader)
        if mid == 1485:
            from native946_school import School
            stunt=reader.integer();reader.finish()
            from native946_battle_plans import ICONS,shortcut
            if stunt in ICONS:
                return shortcut(self,stunt)
            return School(self).fly_home(stunt=stunt)
        if mid in (1764,1766):
            from native946_school import School
            scene=reader.integer();index=reader.integer() if mid==1764 else None
            reader.finish()
            return School(self).fly_points(scene,index)
        if mid in (1765,1767):
            from native946_school import School
            requested=reader.integer() if mid==1765 else None
            reader.finish()
            return School(self).fly_home(requested)
        if mid==1644:
            sid,x,y=unpack('<HHH',reader.take(6));reader.finish()
            key=(sid,x,y)
            if key==self._last_transition:return None
            if sid==2225 and getattr(self,'_garden_scene',None)==self.character['map_id']:sid=self.character['map_id']
            from native946_house_furniture import ROOM
            from native946_mount_spaces import space_kind
            if sid==ROOM and space_kind(self.character['map_id'])=='interior':sid=self.character['map_id']
            if sid!=self.character['map_id']:raise ValueError('请等待当前地图加载完成。')
            from native946_world import world
            route=world().physical_route(sid,x,y,(self.character['x'],self.character['y']))
            if route['id']=='mount_space_exit':
                from native946_mount_spaces import exit_space
                return exit_space(self,key)
            return self.change_scene(route,key)
        if mid==1645:
            nid,index=reader.integer(),reader.integer();reader.finish()
            previous=getattr(self,'_last_transition',None)
            if isinstance(previous,tuple) and previous[1:]==(nid,index,'npc'):return None
            from native946_world import world
            c=self.character
            route=world().npc_route(c['map_id'],nid,index,(c['x'],c['y']),c)
            return self.change_scene(route,(c['map_id'],nid,index,'npc'))
        if mid==2757:
            reader.finish()
            if (self.battle and getattr(self,'_background_round',None)==
                    (self.battle['id'],self.battle['round'])):
                # Input-end is queued, whereas cancel-autofight is immediate.
                # This request confirms the queued native no-operation handler
                # has actually opened its panel; cancel at that point as well.
                return numbers(5349)
            # war_auto hides its legacy widget and waits for this F5 reply
            # before dlg_auto_fight_2 constructs the visible native panel.
            from native946_mall_uses import MallUses
            return MallUses(self).f5_info()
        if mid in (727,732,733,734,750,752,760,761,762,764,775):
            sid = reader.integer()
            if mid == 750:
                argument = reader.integer()
            elif mid == 752:
                argument = reader.string().decode('gb18030')
            elif mid == 764:
                argument = [reader.integer() for _ in range(4)]
            reader.finish()
            from native946_summons import RELEASE
            if mid == 750 and argument == RELEASE:
                if self.battle is not None:
                    raise ValueError('战斗中无法放生守护。')
                from native946_guardian_score import highest_score
                from native946_progression import DATA as PROGRESSION_DATA
                from native946_reserve_food import sync as reserve_packet

                pet = self.summons.release(sid)
                from native946_guardian_assist_roster import updates as assist_updates
                with self.progression.transaction(write=False) as db:
                    score = highest_score(db, self.progression.cid)
                self.last_event = {'action':'summon_released', 'message_id':mid, 'summon_id':sid}
                return (
                    *((numbers(718, sid, 0),) if pet['Fight'] else ()),
                    *((numbers(719, sid, 0),) if pet['Show'] else ()),
                    packet(714, ['summon_list', 'number'], [pet, 2]),
                    *(self.sync_summon_scene() if pet['Show'] else ()),
                    *((reserve_packet(self, None),) if pet['Fight'] else ()),
                    numbers(695, int(PROGRESSION_DATA['attributes']['SummonScore']), score),
                    *assist_updates(self),
                )
            self.summons.get(sid)  # Check ownership before every read or write.
            if mid in (750,752,764,775) and self.battle is not None:
                raise ValueError('战斗中不能修改守护状态、姓名或属性。')
            if mid == 750:
                from native946_reserve_food import restore_guardian_slot

                with self.progression.transaction() as db:
                    self.summons.status(sid, argument)
                    if argument == 1:
                        restore_guardian_slot(db, self, self.summons.get(sid))
            elif mid == 752:self.summons.rename(sid, argument)
            elif mid == 764:self.summons.allocate(sid, argument)
            elif mid == 775:self.summons.level_up(sid)
            self.last_event = {'action':'summon_request', 'message_id':mid, 'summon_id':sid}
            if mid == 732:
                return self.summons.base_packet(sid)
            if mid == 734:
                return self.summons.resistance_packet(sid)
            if mid == 760:
                return self.summons.neidan_packet(sid)
            if mid == 761:
                return self.summons.stunt_packet(sid)
            if mid == 762:
                return MountStunts(self).bound(sid)
            if mid in (727,733) or self.battle is not None:
                return self.summons.info_packets(sid)
            from native946_reserve_food import sync as reserve_packet
            from native946_guardian_assist_roster import updates as assist_updates
            return (*self.summons.sync(), *self.sync_summon_scene(), reserve_packet(self, self.summons.active()), *assist_updates(self))
        if mid in QUICK_MEDICINE_REQUESTS:
            op = reader.integer()
            sid = reader.integer() if mid == 1489 else None
            reader.finish()
            if op not in (0, 1):
                raise ValueError('补药类型无效。')
            if self.battle is not None:
                raise ValueError('请先完成当前战斗。')
            resource = ('hp', 'mp')[op]
            if sid is None:
                from native946_progression import DATA as PROGRESSION_DATA
                changes = self.progression.quick_recover(resource)
                if not changes:
                    return None
                vitals = [numbers(695, int(PROGRESSION_DATA['attributes'][attr.title()]), value)
                          for attr, value in changes.items()]
                vitals.append(numbers(694))
            else:
                if not self.summons.quick_recover(sid, resource):
                    return None
                vitals = self.summons.info_packets(sid)
            self.last_event = {'action': 'quick_medicine', 'message_id': mid, 'resource': resource}
            return (*vitals, *self.progression.item_packets())
        from native946_potential import REQUEST as EXCHANGE_POTE_REQUEST, receive as exchange_pote
        if mid == EXCHANGE_POTE_REQUEST:
            return exchange_pote(self, reader)
        if mid in (739,748,749,803,795,805,807,802,1483,1484,1492,1493,1980):
            healed_summon=None
            guardian_levels_changed=False
            appearance_changed=False
            if self.battle is not None:
                raise ValueError('请先完成当前战斗。')
            if mid==739:
                self.progression.allocate([reader.integer() for _ in range(4)])
            elif mid==748:
                self.progression.level_up()
                guardian_levels_changed=self.summons.reconcile_levels()
            elif mid==749:
                skill,times=reader.integer(),reader.integer()
                reader.finish()
                from native946_school import SCHOOL_SKILLS, School
                if skill in SCHOOL_SKILLS or (getattr(self,'npc_service_session',None) or {}).get('kind')=='school':
                    return School(self).learn(skill,times)
                self.progression.learn(skill,times)
            elif mid in (803,795):
                source,source_slot,destination,slot=[reader.integer() for _ in range(4)]
                reader.finish()
                if source == TEMP_PAGE:
                    from native946_temp_inventory import take_slot, move_packets, CAPACITY
                    if not 1 <= source_slot <= CAPACITY:
                        raise ValueError('摘星袋格子无效。')
                    moved = take_slot(self.progression, source_slot, None if (destination, slot) == (8, -1) else (destination, slot))
                    return self.defer_packets(lambda: move_packets(self.progression, moved))
                from native946_inventory import EQUIP_PAGES, active_page
                from native946_mall_bags import pages as bag_pages
                with self.progression.transaction(write=False) as db:
                    cid=self.progression.cid
                    item=next((i for i in self.progression.inventory_rows(db)
                               if i['page']==source and i['slot']==source_slot),None)
                    ordinary_move=source in bag_pages(db,cid,True) and destination in bag_pages(db,cid)
                    equipped=active_page(db,cid) if source in EQUIP_PAGES or destination in EQUIP_PAGES else None
                if item is None:raise ValueError('原位置已没有该物品。')
                if source in (*range(25,30),*range(5800,5816)) or destination in (*range(25,30),*range(5800,5816)):
                    # 只回本次挪动的 1~3 格：此前这里无条件 item_packets() 全量下发，
                    # 客户端逐条处理上百条 c_item_update，右键脱一件时装要卡好几秒。
                    # 外观同步与 807 穿戴（Cosmetics.use）同口径：with_fashion=False
                    # 不发日月形态/头像框/图标框，只补 Fashion.sync() 同步宝物与图鉴。
                    from native946_fashion import Fashion
                    cosmetics=Cosmetics(self)
                    moved=cosmetics.move(item['id'],destination,slot)
                    return self.defer_packets(lambda:(*self.progression.item_packets(item_ids=moved),
                                                       *cosmetics.visual_packets(with_fashion=False),
                                                       *Fashion(self).sync()))
                if slot==-1:
                    # 客户端把物品丢到某一页的空白处时只发页号，格子号是 -1。
                    # 以前只处理目标页 8，拖到别的已开启页会被当成非法格子。
                    destination,slot=self.progression.free_bag_slot(prefer=destination)
                changed=self.progression.move_item(item['id'],destination,slot,source,stack=mid==803)
                if ordinary_move:
                    self.last_event={'action':'progression_changed','message_id':mid}
                    return self.progression.item_packets(item_ids=changed)
                appearance_changed=equipped in (source,destination)
            elif mid==805:
                item,page,slot,amount=[reader.integer() for _ in range(4)]
                self.progression.split(item,page,slot,amount)
            elif mid==807:
                target,item=reader.integer(),reader.integer()
                reader.finish()
                from native946_guardian_equipment import BLUEPRINTS, ITEMS as GUARDIAN_GEAR, SPECIAL_UNLOCK, blueprint, unlock_special, use as use_guardian_gear
                from native946_inventory_features import ITEM_TYPES as INVENTORY_FEATURE_TYPES,use as inventory_feature_use
                feature_snapshot=self.progression.snapshot()
                feature_item=next((i for i in feature_snapshot['items'] if i['id']==item),None)
                from native946_jueshi import ITEMS as JUESHI_ITEMS
                # 右键绝世神器＝穿戴到装备页 23 号槽（原生装备协议），不再抢开合成面板。
                # 面板入口保留在本机罗炎对话与说明页按钮。
                from native946_progression import GEAR
                if feature_item:
                    from native946_inventory_locks import require_current
                    with self.progression.transaction(write=False) as db:
                        require_current(db,item)
                    # 叠加消耗品（守护经验丹、大愿经等）持有数量>1 时先弹 1023
                    # 原生数字输入框让玩家选数量，再走 1033 单事务结算。
                    from native946_item_use import quantity_prompt
                    quantity_reply=quantity_prompt(self,feature_item,target)
                    if quantity_reply is not None:
                        return quantity_reply
                from native946_palace_errand import TOOLS as PALACE_TOOLS, use_tool as use_palace_tool
                if feature_item and feature_item['type'] in PALACE_TOOLS.values():
                    return use_palace_tool(self,item,feature_item['type'],target)
                from native946_garden import SPECIES,plant,fertilize
                if feature_item and feature_item['type'] in (46119,46120,55414,55415):
                    from native946_wedding_parade import open_item as open_parade_item
                    return open_parade_item(self,item,target)
                if feature_item and feature_item['type'] in (46116,46117,46126):
                    from native946_wedding import open_item as open_wedding_item
                    return open_wedding_item(self,item,target)
                from native946_home_furnace import BOOKS as FURNACE_BOOKS,learn as learn_recipe
                if feature_item and feature_item['type'] in FURNACE_BOOKS:return learn_recipe(self,target,item)
                if feature_item and feature_item['type']==45219:
                    if target not in (0,self.progression.cid):raise ValueError('背包中的乾坤借法可直接回本人住址。')
                    from native946_community import token_home
                    return token_home(self,item)
                if feature_item and feature_item['type'] in SPECIES:return plant(self,target,item,feature_item['type'])
                if feature_item and feature_item['type'] in (45191,45192):return fertilize(self,target,item,feature_item['type'])
                from native946_gathering import TOOLS as GATHER_TOOLS,start as gather
                if feature_item and feature_item['type'] in GATHER_TOOLS:
                    if target not in (0,self.progression.cid):raise ValueError('采集工具只能自己使用。')
                    return gather(self,feature_item['type'],item)
                from native946_fashion_compose import VOUCHER_ITEMS, inspect_voucher
                if feature_item and str(feature_item['type']) in VOUCHER_ITEMS:
                    return inspect_voucher(self,target,item)
                from native946_flight_flags import FLAGS, REFILL_MATERIAL
                if feature_item and feature_item['type'] in FLAGS | {REFILL_MATERIAL}:
                    return FlightFlags(self).open(target, item)
                from native946_sanjie_workshop import GUIDES as SANJIE_WORKSHOP_GUIDES, open_guide
                if feature_item and feature_item['type'] in SANJIE_WORKSHOP_GUIDES:
                    return open_guide(self,item,target)
                from native946_daily_content import ESSENCE_GOODS, PEACH as SANJIE_PEACH, use_peach
                if feature_item and feature_item['type'] == SANJIE_PEACH:
                    return use_peach(self, target, item)
                if feature_item and str(feature_item['type']) in ESSENCE_GOODS:
                    from native946_stellar_refinement import StellarRefinement
                    return StellarRefinement(self).open(target, item)
                from native946_gear_enhancements import FRAGMENTS, GearEnhancements
                if feature_item and feature_item['type'] in FRAGMENTS:
                    return GearEnhancements(self).fragments(target,item)
                if feature_item and feature_item['type']==47576:
                    return GearEnhancements(self).open_stone(target,item)
                from native946_mount_stunts import MEDICINE as MOUNT_STUNT_MEDICINE
                if feature_item and feature_item['type'] == MOUNT_STUNT_MEDICINE:
                    return MountStunts(self).use_medicine(target, item)
                from native946_mount_growth import BEADS as MOUNT_BEADS, MountGrowth
                if feature_item and feature_item['type'] in MOUNT_BEADS:
                    return MountGrowth(self).bead(item, target)
                from native946_mount_mastery import CRAFT_ITEMS, EQUIPMENT_ITEMS, MountMastery
                if feature_item and feature_item['type'] in CRAFT_ITEMS:
                    return MountMastery(self).craft(item, target)
                if feature_item and feature_item['type'] in EQUIPMENT_ITEMS:
                    return MountMastery(self).gear_item(item, target)
                if feature_item and feature_item['type'] in (47746,47747):
                    if target not in (0,self.progression.cid):raise ValueError('请由人物使用精选霓裳礼包。')
                    from native946_trial_gift import attire,growth_item
                    return growth_item(self,item) if feature_item['type']==47746 else attire(self,item)
                from native946_experience_charm import ITEM as EXPERIENCE_CHARM, open_item as open_charm
                if feature_item and feature_item['type'] == EXPERIENCE_CHARM:
                    return open_charm(self, target, item)
                from native946_double_time import MEDICINES, RESTORE, use_medicine
                if feature_item and (feature_item['type'] in MEDICINES or feature_item['type'] == RESTORE):
                    if target not in (0, self.character['id']):raise ValueError('请由人物使用催长丹。')
                    return use_medicine(self, item)
                from native946_inventory_features import SANJIE_ITEMS
                if feature_item and str(feature_item['type']) in SANJIE_ITEMS:
                    name=SANJIE_ITEMS[str(feature_item['type'])]['name']
                    raise ValueError('请在三界令目标的对话中选择使用'+name+'。')
                from native946_anniversary_cards import CARD_ITEMS as ANNIVERSARY_CARD_ITEMS, reject_card_use
                if feature_item and feature_item['type'] in ANNIVERSARY_CARD_ITEMS:
                    reject_card_use(feature_snapshot['level'])
                from native946_song_fireworks import ITEM_TYPES as FIREWORK_TYPES, open_panel as open_fireworks
                if feature_item and feature_item['type'] in FIREWORK_TYPES:
                    if target not in (0,self.character['id']):raise ValueError('请由人物使用烟花。')
                    return open_fireworks(self,item)
                from native946_reserve_food import FOODS, use as use_reserve_food
                from native946_legacy_transform import CARDS as LEGACY_CARDS, use_item as use_legacy_card
                if feature_item and feature_item['type'] in LEGACY_CARDS:
                    return use_legacy_card(self,target,item,feature_item['type'])
                if feature_item and feature_item['type']==6005:
                    return GuardianUI(self).feed(target,item)
                if feature_item and feature_item['type'] in FOODS:
                    return use_reserve_food(self, target, item)
                from native946_constellations import GROUP_PRIZES, SIGIL_ITEMS, use as use_sigil
                if feature_item and feature_item['type'] in SIGIL_ITEMS:return use_sigil(self,target,item)
                if feature_item and str(feature_item['type']) in GROUP_PRIZES:
                    if target not in (0,self.character['id']):raise ValueError('请由人物打开星宿礼包。')
                    from native946_constellation_battle import open_prize
                    return open_prize(self,item)
                from native946_ordinary_treasure import MAP_TYPES, dig
                if feature_item and feature_item['type'] in MAP_TYPES:
                    if target not in (0,self.character['id']):raise ValueError('请由人物使用藏宝图。')
                    return dig(self,item)
                if feature_item and feature_item['type'] in BLUEPRINTS:
                    if target not in (0,self.character['id']):raise ValueError('请将图纸使用对象切换为人物。')
                    return blueprint(self,item)
                if feature_item and str(feature_item['type']) in GUARDIAN_GEAR:
                    if target in (0,self.character['id']):raise ValueError('请将装备使用对象切换为守护。')
                    return use_guardian_gear(self,target,item)
                if feature_item and feature_item['type']==SPECIAL_UNLOCK:
                    if target in (0,self.character['id']):raise ValueError('请将万象浊灵使用对象切换为守护。')
                    return unlock_special(self,target,item)
                from native946_innate_training import EXTRA_BOOKS,JING_BOOKS,use_jing_book
                if feature_item and feature_item['type'] in (JING_BOOKS.keys()|EXTRA_BOOKS.keys()):
                    if target in (0,self.character['id']):raise ValueError('请把天演图用在守护身上。')
                    return use_jing_book(self,target,item)
                if feature_item and feature_item['type'] in INVENTORY_FEATURE_TYPES:
                    from native946_role_systems import CARD_ITEMS,use as role_use
                    if feature_item['type'] in CARD_ITEMS:return role_use(self,item,target)
                    if target not in (0,self.character['id']):raise ValueError('请将道具使用对象切换为人物。')
                    return inventory_feature_use(self,item)
                from native946_guardian_acquisition import GuardianAcquisition,ITEM_TYPES as GUARDIAN_ACQUISITION_TYPES
                acquisition_item=feature_item
                from native946_guardian_lottery import GuardianLottery,EXPERIENCE_ITEM,SCORE_VOUCHER
                if acquisition_item and acquisition_item['type']==SCORE_VOUCHER:
                    if target not in (0,self.character['id']):raise ValueError('请将天缘积分道具的使用对象切换为人物。')
                    return GuardianLottery(self).use_score_voucher(item)
                if acquisition_item and acquisition_item['type']==EXPERIENCE_ITEM:
                    if target in (0,self.character['id']):raise ValueError('请将百年元婴丹的使用对象切换为守护。')
                    return GuardianLottery(self).use_experience(target,item)
                if acquisition_item and acquisition_item['type'] in GUARDIAN_ACQUISITION_TYPES:
                    if target not in (0,self.character['id']):raise ValueError('请将守护蛋的使用对象切换为人物。')
                    return GuardianAcquisition(self).use(item)
                if target not in (0,self.character['id']):
                    from native946_mall_guardians import GuardianAppearance, use_rule
                    if acquisition_item and use_rule(acquisition_item['type']):
                        return GuardianAppearance(self).use(target,item)
                    # 凝神丹“使用”到守护＝镶嵌：走与物品炼气相同的孔位结算。
                    from native946_guardian_lianqi import PILL_KINDS, GuardianLianqi
                    if feature_item and int(feature_item['type']) in PILL_KINDS:
                        return GuardianLianqi(self).item_forge(target, [item])
                    self.summons.use_item(target,item)
                    healed_summon=target
                from native946_progression import GEAR
                from native946_mall_uses import DATA as MALL_USES
                snapshot=feature_snapshot
                owned=feature_item
                from native946_newbie_rewards import ITEM_TYPES as NEWBIE_ITEMS, use as use_newbie_item
                if healed_summon is not None:pass
                elif owned and owned['type'] in NEWBIE_ITEMS:
                    reader.finish()
                    return use_newbie_item(self,item)
                elif owned and (str(owned['type']) in COSMETIC_DATA['skills'] or str(owned['type']) in COSMETIC_DATA['goods'] or (str(owned['type']) in MALL_USES['rules'] and str(owned['type']) in COSMETIC_DATA['items'])):
                    reader.finish()
                    return Cosmetics(self).use(item)
                elif owned and (owned['type'] in GEAR or owned['id'] in snapshot['equipment']
                                or str(owned['type']) in JUESHI_ITEMS):
                    appearance_changed=True
                    from native946_inventory import EQUIP_PAGES
                    if owned['page'] in EQUIP_PAGES:
                        page,slot=self.progression.free_bag_slot(snapshot)
                        self.progression.move_item(item,page,slot)
                    else:
                        if str(owned['type']) in JUESHI_ITEMS:
                            slot=23   # 绝世神器固定装备页 23 号槽
                            occupied=next((value['id'] for value in snapshot['items']
                                           if value['page']==snapshot['equipment_page']
                                           and value['slot']==23),None)
                            if occupied not in (None,item):
                                # 槽位已被另一件神器占用时，先把它放回背包再穿上本次右键的神器。
                                page,bag_slot=self.progression.free_bag_slot(snapshot)
                                self.progression.move_item(occupied,page,bag_slot)
                        else:
                            slot=snapshot['equipment'][item]['slot'] if item in snapshot['equipment'] else GEAR[owned['type']][0]
                        self.progression.move_item(item,snapshot['equipment_page'],slot)
                else:
                    # 807 分派之外的背包道具（装备右键穿戴、大愿经、人参果王、
                    # 九千年蟠桃、灵兽丹、武侯图礼包等）。未命中时仍回到药品兜底。
                    from native946_item_use import dispatch as uncovered_item_use
                    handled=uncovered_item_use(self,target,item)
                    if handled is not None:
                        return handled
                    from native946_progression import DATA as PROGRESSION_DATA
                    changes=self.progression.use_item(item)
                    self.last_event={'action':'progression_changed','message_id':mid}
                    vitals=tuple(numbers(695,int(PROGRESSION_DATA['attributes'][attr.title()]),value)
                                 for attr,value in changes.items())
                    return (*vitals,numbers(694),*self.progression.item_packets(item_ids={item}))
            elif mid==802:
                count=reader.take(1)[0]
                items=[reader.integer() for _ in range(count)]
                reader.finish()
                changed=self.progression.merge(items)
                self.last_event={'action':'progression_changed','message_id':mid}
                return self.progression.item_packets(item_ids=changed)
            elif mid==1483:
                skill=reader.integer();slot=reader.take(1)[0]
                self.progression.shortcut(slot,skill)
            elif mid==1484:
                self.progression.shortcut(reader.take(1)[0])
            else:
                if reader.integer()!=910001 or not getattr(self, 'practice_trainer', False):
                    raise ValueError('当前没有这个基础任务。')
                if mid==1980:self.progression.cancel_quest()
                else:self.progression.accept_quest()
            reader.finish()
            self.last_event={'action':'progression_changed','message_id':mid}
            if appearance_changed:
                # Team movement can hold the party lock while it awaits a durable commit.
                # Publish equipment changes only after releasing this player's writer slot.
                # 穿脱装备不改技能集合，不发 699：客户端 set_school 不清理旧图标。
                return self.defer_packets(lambda: (*self.progression.sync(skills=False), *Cosmetics(self).visual_packets()))
            # 快捷栏保存(1483/1484)只回 1314 权威重发，不发 699：客户端
            # set_school 不清理旧图标，技能面板开着时每次重发都叠一个图标。
            shortcut_saved = mid in (1483,1484)
            if mid==807 and healed_summon is not None:
                # 807 给守护用道具只回本次消耗的物品与这只守护，避免全量
                # progression.sync + summons.sync 造成右键使用后卡顿。
                return (*self.progression.item_packets(item_ids={item}),
                        *self.summons.info_packets(healed_summon),
                        self.summons.neidan_packet(healed_summon),
                        self.summons.stunt_packet(healed_summon))
            return (*self.progression.sync(skills=not shortcut_saved),
                    *((self.progression.shortcuts_packet(),) if shortcut_saved else ()),
                    *(self.summons.sync() if guardian_levels_changed else ()),
                    *((*self.summons.info_packets(healed_summon),self.summons.neidan_packet(healed_summon),self.summons.stunt_packet(healed_summon)) if healed_summon is not None else ()),
                    *((numbers(1966,910001),) if mid==1980 else ()))
        if mid==801:
            page=reader.integer();reader.finish()
            from native946_role_artifacts import ACTIVE_PAGE, STORAGE_PAGE
            if page in (TEMP_PAGE, ACTIVE_PAGE, STORAGE_PAGE):
                return self.progression.item_packets(pages={page})
            from native946_mall_bags import pages
            with self.progression.transaction(write=False) as db:
                if page not in pages(db,self.progression.cid,True):raise ValueError('当前背包页尚未开放。')
            return self.progression.item_packets(pages={page})
        if mid==796:
            page=reader.integer();reader.finish()
            if self.battle is not None:raise ValueError('战斗中不能切换装备。')
            from native946_inventory import activate
            old=activate(self.progression,page)
            self.last_event={'action':'equipment_page_changed','from_page':old,'to_page':page}
            # 换装备页不发 699：客户端 set_school 不清理旧图标，面板开着会叠图标。
            return self.defer_packets(lambda:(*self.progression.sync(skills=False),*Cosmetics(self).visual_packets()))
        if mid==742:
            show=reader.take(1)[0];reader.finish()
            # The native skill_shortcut constructor requests flag 1 on entry;
            # only later requests come from an explicit skill-panel action.
            initialized=getattr(self,'_skill_shortcut_initialized',False)
            self._skill_shortcut_initialized=True
            return self.progression.skill_packets(bool(show) and initialized)
        if mid in (806,808):
            item=reader.integer();reader.integer();reader.finish()
            from native946_daily_content import PREVIEW_ID_OFFSET, preview as exchange_preview
            if item < -PREVIEW_ID_OFFSET:
                return exchange_preview(self,item,compare=mid==808)
            from native946_npc_services import NpcServices, STORAGE_PAGE
            from native946_pawnshop import PAGE as PAWN_PAGE
            with self.progression.transaction(write=False) as db:
                stored=db.execute('SELECT page FROM inventory WHERE character_id=? AND id=? AND page IN (?,?)',
                                  (self.progression.cid,item,STORAGE_PAGE,PAWN_PAGE)).fetchone()
            if stored and stored[0]==PAWN_PAGE:
                session=NpcServices(self)._session('pawnshop')
                if session['operation']!='redeem' or item not in session['quotes']:
                    raise ValueError('请在赎回窗口中查看当物。')
                return self.progression.item_description(item,include_pawn=True)
            if stored:
                NpcServices(self)._session('storage')
                return self.progression.item_description(item,include_storage=True)
            # 资料窗装备格 hover：客户端已 patch 成走 806/791（与查看自己装备完全相同
            # 的小字正文 tooltip 通道）。物品不在自己身上时，用最近查看的角色回查该件
            # 装备的 desc，按 791 回包下发，客户端以小字渲染【攻击】等属性。
            view = getattr(self, '_profile_view_target', None)
            if view:
                import time as _time
                view_target, stamp = view
                if view_target != self.progression.cid and _time.time() - stamp < 600:
                    with self.progression.transaction(write=False) as db:
                        own = db.execute('SELECT 1 FROM inventory WHERE character_id=? AND id=?',
                                         (self.progression.cid, item)).fetchone()
                    if own is None:
                        from native946_player_cards import _equip_desc_791_packets
                        packets = _equip_desc_791_packets(self, view_target, item)
                        if packets:
                            return packets
            return self.progression.item_description(item)
        if mid==1985:
            reader.finish()
            return self.progression.task_packets()
        if mid == 1643:
            speed = reader.integer()
            start = unpack("<HH", reader.take(4))
            route = reader.string()
            reader.finish()
            old = (self.character["x"], self.character["y"])
            try:
                if self.battle is not None or not 0 < speed <= 32:
                    raise ValueError("Movement unavailable")
                if self._arrival_guard is not None and max(abs(start[k]-self._arrival_guard[k]) for k in (0,1))>12:
                    raise ValueError('Stale movement from the previous scene')
                path = self.movement_path(old, start, route)
            except ValueError as error:
                self.last_event = {"action": "movement_rejected", "character_id": self.character["id"],
                                   "reason": str(error), "speed": speed, "point": list(start),
                                   "route_hex": route[:64].hex()}
                return packet(1606, ["number", "word", "word"], [self.character["id"], *old])
            end = path[-1]
            writer=getattr(self.characters,'position_writer',None)
            if writer is not None:
                self.character['position_revision']=writer.submit(self.character['owner'],self.character['id'],
                    self.character['map_id'],*end,baseline=self.character.get('position_revision',0))
            else:
                self.characters.move(self.character["owner"], self.character["id"], self.character["map_id"], *end)
            self.character.update(x=end[0], y=end[1])
            self._arrival_guard=None;self._last_transition=None
            self.last_path = set(path)
            self.last_event = {"action": "movement", "character_id": self.character["id"],
                               "from": list(start), "to": list(end), "steps": len(path)-1}
            # The local hero already follows its complete click path. c1608
            # calls run_to() and replaces that path with this short network
            # segment, causing a stop at every segment and discarding the
            # actual click destination. Only observers need a movement echo.
            changes=self.sync_world_npcs()
            from native946_player_market import scene_packets as market_scene
            return (*changes,*market_scene(self)) or None
        if mid == 1034:
            npc = reader.integer(); reader.finish()
            if self.battle is not None:
                return None
            from native946_xiliang_bounty import BASE as bounty_base, look as bounty_look
            from native946_palace_errand import CAPTURE_NPC, PLOT_NPC, look_dynamic
            if bounty_base<=npc<bounty_base+3:
                return bounty_look(self,npc)
            if npc in (CAPTURE_NPC,PLOT_NPC):
                return look_dynamic(self,npc)
            from native946_player_market import Stalls,offline_id
            from native946_community import SIGN_BASE,LOTS,look_sign
            if SIGN_BASE<npc<=SIGN_BASE+len(LOTS):return look_sign(self,npc)
            from native946_garden import KEEPERS,ENTITY_BASE,keeper_menu,creature_menu
            from native946_home_furnace import NPC as FURNACE,menu as furnace_menu
            from native946_house_furniture import DOOR as HOUSE_DOOR,STEWARD,BASE as FURNITURE_BASE,enter as enter_house,look as look_furniture
            from native946_mount_spaces import space_kind as space_kind_for_house
            if npc==HOUSE_DOOR:return enter_house(self)
            if npc==STEWARD or npc>=FURNITURE_BASE and space_kind_for_house(self.character['map_id'])=='interior':return look_furniture(self,npc)
            if npc==FURNACE:return furnace_menu(self)
            if npc in KEEPERS:return keeper_menu(self,npc)
            if ENTITY_BASE<=npc<20_000_000:return creature_menu(self,npc)
            if offline_id(npc):return Stalls(self).look(npc)
            from native946_fishing import Fishing,is_point
            if is_point(npc):return Fishing(self).look(npc)
            from native946_constellations import Constellations, is_sigil_npc
            if is_sigil_npc(npc):return Constellations(self).look(npc)
            from native946_star_challenge import StarChallenge, is_star
            if is_star(npc):return StarChallenge(self).look(npc)
            from native946_afei_expansion import AfeiWorld, is_encounter_npc
            if is_encounter_npc(npc):return AfeiWorld(self).look(npc)
            from native946_field_trials import is_mob, mob_look
            if is_mob(npc):return mob_look(self,npc)
            self.npc_service_session=None
            if npc!=TRAINER_ID:return self.world_npc_look(npc)
            if not getattr(self, 'practice_trainer', False) or self.npc_position is None:return None
            self.last_event = {"action": "npc_dialogue", "npc_id": TRAINER_ID}
            quest=self.progression.snapshot()['quest']['state']
            self.dialog_actions=['train','quest','learn','rest','summons','neidan_menu','growth_battle',dict(kind='story',op='catalog')]
            quest_label={'available':'领取初试身手任务','active':'查看初试身手进度','ready':'交付初试身手任务','completed':'查看已完成的任务'}[quest]
            return self.menu("这里是本机训练场。训练胜利可获得20经验和5金钱，也可以领取基础任务、学习技能和休息。",
                             ('开始基础训练',quest_label,'学习和提升技能','休息恢复气血法力','守护管理','内丹训练（参考规则）','成长大作战','原版剧情与任务目录'))
        if mid == 1032:
            choice = reader.take(1)[0]; callback = reader.integer(); reader.finish()
            if callback == self.dialog_npc:
                from native946_world import world
                # 科举考官等 NPC 的原生表只在轮换日出现；四个特殊活动以活动日历为准，
                # 对话里的 calendar_event 动作不因原生轮换窗口被强制关闭。
                calendar_event = any(isinstance(action, dict) and action.get('kind') == 'calendar_event'
                                     for action in getattr(self, 'dialog_actions', ()))
                if not calendar_event and not world().event_npc_is_open(self.character['map_id'], callback):
                    return self.close_expired_npc_dialog()
            # Native byte(-1) is 255. Cancellation is never option zero or
            # the first action, and a stale dialog cannot cancel a newer one.
            if choice==255:
                if callback!=getattr(self,'dialog_npc',None):return None
                return self.close_npc_dialogue()
            if self.dialog_open and callback==getattr(self,'dialog_npc',None) and 1<=choice<=len(self.dialog_actions):
                action=self.dialog_actions[choice-1]
                if isinstance(action,dict) and action.get('kind')=='featured_sign':
                    from native946_featured_signin import menu_move
                    return menu_move(self,action)
                if isinstance(action,dict) and action.get('kind')=='forum':
                    from native946_forum import choice as forum_choice
                    return forum_choice(self,action['op'])
                if isinstance(action, dict) and action.get('kind') == 'realm_farm':
                    from native946_farm import choice as farm_choice
                    return farm_choice(self,callback,action)
                if isinstance(action, dict) and action.get('kind') == 'latest_tasks':
                    from native946_task_recommendations import TaskRecommendations
                    return TaskRecommendations(self).choose_latest(action['index'])
                if isinstance(action,dict) and action.get('kind')=='daily_contract':
                    from native946_npc_services import NpcServices
                    import native946_escort_daily as escort
                    import native946_palace_errand as palace
                    import native946_xiliang_bounty as bounty
                    self.dialog_open=False
                    handler=action['handler']
                    if handler==bounty.KEY:
                        return bounty.execute(self,action['nid'],action)
                    if handler in (escort.KEY,palace.KEY):
                        return (escort if handler==escort.KEY else palace).execute(NpcServices(self),action['nid'],action)
                if isinstance(action,dict) and action.get('kind')=='trade_run_daily':
                    from native946_npc_services import NpcServices
                    from native946_trade_run import execute as trade_run
                    self.dialog_open=False
                    return trade_run(NpcServices(self),action['nid'],action)
                if isinstance(action, dict) and action.get('kind') == 'realm_help':
                    from native946_realm_help import show
                    return show(self, action['topic'])
                if isinstance(action,dict) and action.get('kind') in ('guardian_furnace_open','guardian_furnace_consume'):
                    from native946_guardian_furnace import open_furnace,confirm
                    self.dialog_open=False
                    return open_furnace(self) if action['kind']=='guardian_furnace_open' else confirm(self,action['sid'],action['item'],callback)
                if isinstance(action,dict) and action.get('kind') in ('trial_gift','trial_attire'):
                    from native946_trial_gift import action as trial_action,attire
                    self.dialog_open=False
                    if action['kind']=='trial_attire':return attire(self,action['item'],action['name'])
                    return trial_action(self,action['op'])
                if isinstance(action,dict) and action.get('kind')=='shanhe_unlock':
                    from native946_battle_pass import confirm as unlock_scroll
                    return unlock_scroll(self,action['track'],action['period'],callback)
                if isinstance(action,dict) and action.get('kind')=='treasure_forge':
                    from native946_house_treasures import action as treasure_action
                    self.dialog_open=False
                    return treasure_action(self,action['op'],action.get('value',0))
                if isinstance(action,dict) and action.get('kind')=='house_furniture':
                    from native946_house_furniture import action as furniture_action
                    self.dialog_open=False
                    return furniture_action(self,callback,action['op'])
                if isinstance(action,dict) and action.get('kind')=='home_furnace':
                    from native946_home_furnace import command as furnace_command
                    self.dialog_open=False
                    return furnace_command(self,action['op'],action.get('charge'))
                if isinstance(action,dict) and action.get('kind')=='inventory_recovery':
                    from native946_inventory_recovery import listing
                    self.dialog_open=False
                    return listing(self)
                if isinstance(action, dict) and action.get('kind') == 'close_dialogue':
                    return self.close_npc_dialogue()
                if isinstance(action, dict) and action.get('kind') == 'flight_flag':
                    return FlightFlags(self).basic_choice(action)
                if isinstance(action,dict) and action.get('kind')=='experience_charm':
                    from native946_experience_charm import activate
                    return activate(self, action)
                if isinstance(action,dict) and action.get('kind')=='reserve_food':
                    from native946_reserve_food import use as use_reserve_food
                    if callback != self.character['id']:
                        raise ValueError('储备食品选择会话不匹配。')
                    result = use_reserve_food(self, action['target'], action['item'])
                    self.dialog_open = False
                    self.dialog_actions = []
                    return (packet(1183, ['string'], ['dlg_npc_chat']), result)
                if isinstance(action,dict) and action.get('kind')=='dungeon_route':
                    from native946_dungeon_routes import DungeonRoute
                    self.dialog_open=False
                    return DungeonRoute(self).execute(callback,action)
                if isinstance(action,dict) and action.get('kind')=='campaign':
                    from native946_campaign import Campaign
                    return Campaign(self).execute(callback,action)
                if isinstance(action,dict) and action.get('kind')=='local_mount_guide':
                    from native946_local_guides import advance_mount
                    return advance_mount(self,callback,action['step'])
                if isinstance(action,dict) and action.get('kind')=='hero_resist_reset':
                    if callback!=self.character['id']:raise ValueError('人物修炼更改会话不匹配。')
                    from native946_hero_resistance import HeroResistance
                    return HeroResistance(self).execute(action)
                if isinstance(action,dict) and action.get('kind')=='role_school':
                    if callback!=self.character['id']:raise ValueError('门派选择会话不匹配。')
                    from native946_school import School
                    self.dialog_open=False
                    return School(self).navigate_to_master(action['school'])
                if isinstance(action,dict) and action.get('kind')=='role_baby_equip':
                    if callback!=self.character['id']:raise ValueError('孩子装备会话不匹配。')
                    from native946_role_baby_tools import equip
                    return equip(self,action['item_id'],action['baby_id'])
                if isinstance(action,dict) and action.get('kind')=='role_alliance':
                    if callback!=self.character['id']:raise ValueError('同盟邀请会话不匹配。')
                    from native946_role_city_war import accept_alliance
                    return accept_alliance(self,action['alliance'])
                if isinstance(action,dict) and action.get('kind')=='guardian_acquisition':
                    from native946_guardian_acquisition import GuardianAcquisition
                    return GuardianAcquisition(self).execute(callback,action)
                if isinstance(action,dict) and action.get('kind')=='inventory_equipment':
                    if callback!=self.character['id']:raise ValueError('装备选择会话不匹配。')
                    return InventoryButtons(self).select(action['page'])
                if isinstance(action,dict) and action.get('kind')=='story':
                    self.dialog_open=False
                    return TaskJournal(self).execute(callback,action)
                if isinstance(action,dict) and action.get('kind')=='mall_use':
                    if callback!=self.character['id']:raise ValueError('道具选择会话不匹配。')
                    self.dialog_open=False
                    from native946_mall_bags import Bags
                    return Bags(self).open(action['target'],item_id=action['item_id'])
                if isinstance(action,dict) and action.get('kind')=='lineup_item':
                    if callback!=self.character['id']:raise ValueError('阵法书选择会话不匹配。')
                    from native946_lineups import use_book
                    self.dialog_open=False
                    return use_book(self,action['item_id'],action['index'])
                if isinstance(action,dict) and action.get('kind') in ('afei_encounter','auto_ghost'):
                    from native946_afei_expansion import AfeiWorld,set_ghost
                    self.dialog_open=False
                    if action['kind']=='auto_ghost':return set_ghost(self,callback,action['hours'])
                    return AfeiWorld(self).start(callback,action['key'])
                if isinstance(action,dict) and action.get('kind')=='constellation_challenge':
                    from native946_constellations import Constellations
                    self.dialog_open=False
                    return Constellations(self).start(callback,action['summon'])
                if isinstance(action,dict) and action.get('kind')=='star_challenge':
                    from native946_star_challenge import StarChallenge
                    self.dialog_open=False
                    return StarChallenge(self).start(callback)
                if isinstance(action,dict) and action.get('kind')=='activity':
                    self.dialog_open=False
                    return Activities(self).execute(callback,action)
            if callback!=TRAINER_ID:
                if not self.dialog_open or callback!=self.dialog_npc:return None
                if not 1<=choice<=len(self.dialog_actions):raise ValueError('这个选项不可用。')
                from native946_world import world
                c=self.character;index=self.dialog_actions[choice-1]
                if isinstance(index,dict):
                    from native946_npc_services import NpcServices
                    self.dialog_open=False
                    return NpcServices(self).execute(callback,index)
                route=world().npc_route(c['map_id'],callback,index,(c['x'],c['y']),c)
                return self.change_scene(route,(c['map_id'],callback,index,'npc'))
            actions=self.dialog_actions
            if choice==0:raise ValueError('这个选项不可用。')
            index=choice-1
            if (getattr(self, 'practice_trainer', False) and self.dialog_open and callback == TRAINER_ID
                    and callback==getattr(self,'dialog_npc',None) and index<len(actions)):
                self.dialog_open = False
                action=actions[index]
                if action in ('rare_guardian_sources','guardian_catalog','claim_summon') or isinstance(action,dict) and 'guardian' in action:
                    raise ValueError('教头守护领养入口已关闭，请通过原版道具或活动兑换获取。')
                if action=='growth_battle':
                    from native946_growth_battle import GrowthBattle
                    return packet(1183,['string'],['dlg_npc_chat']),GrowthBattle(self).panel()
                if action=='train':return self.begin_battle()
                if action=='neidan_menu':
                    self.dialog_actions=['neidan_kit','view_summons','drop_test_neidan']
                    return self.menu('守护内丹页可查看等级、下一级经验和效果。旧内丹的数值采用参考端或本机规则。',
                                     ('领取内丹与圣气丹测试包','打开守护界面','吐出参战守护的一枚测试内丹'))
                if action=='drop_test_neidan':
                    from native946_neidan_legacy import LegacyNeidan
                    pet=self.summons.active()
                    if not pet or not pet['neidan']:raise ValueError('参战守护尚未安装测试内丹。')
                    LegacyNeidan(self.summons).drop(pet['id'],pet['neidan'][0]['kind'])
                    return self.defer_packets(lambda:(*self.progression.item_packets(),self.summons.neidan_packet(pet['id']),self.menu('内丹已经放回背包，等级降低3级，最低为0级。')))
                if action=='neidan_kit':
                    from native946_neidan_legacy import LegacyNeidan
                    granted=LegacyNeidan(self.summons).grant_test_kit(expanded=True)
                    return self.defer_packets(lambda:(*self.progression.item_packets(),self.menu(
                        '测试包已发放。道具栏切换使用对象为守护，使用内丹后再使用圣气丹；在守护内丹页查看数值及转换经验。' if granted else '该角色已经领取过内丹测试包。')))
                if action=='quest':
                    state=self.progression.snapshot()['quest']['state']
                    if state=='available':self.progression.accept_quest();msg='任务已领取：击败一次训练木偶，然后回来交付。'
                    elif state=='ready':self.progression.turn_in();msg='任务完成！获得120经验和25金钱。'
                    elif state=='active':msg='请先击败一次训练木偶。'
                    else:msg='你已经完成了初试身手。'
                    return (*self.progression.sync(),self.menu(msg))
                if action=='learn':
                    from native946_role_battle import DATA as COMBAT_DATA
                    from native946_school import SCHOOL_SKILLS
                    s=self.progression.snapshot()
                    available=[]
                    from native946_role_battle import owned_profile
                    for k,v in COMBAT_DATA['profiles'].items():
                        if v['source'] == 'starter':continue
                        if int(k) in SCHOOL_SKILLS and int(k) not in (6100,6101):continue
                        try:owned_profile(dict(s,skills={**s['skills'],int(k):1}),int(k))
                        except ValueError:continue
                        available.append((int(k),v))
                    self.dialog_actions=['learn'+str(k) for k,v in available]+['viewskills']
                    return self.menu('本机技能培养：每次消耗5×目标技能等级金钱，最高5级。请按人物等级选择技能。',
                                     tuple(v['name']+'（人物'+str(v['level'])+'级）' for k,v in available)+('查看已学技能',))
                if action=='viewskills':
                    return (packet(1183,['string'],['dlg_npc_chat']),*self.progression.skill_packets(show=True))
                if action.startswith('learn'):
                    self.progression.learn(int(action[5:]));return (*self.progression.sync(),self.menu('技能学习成功。'))
                if action=='rest':
                    s=self.progression.snapshot();self.progression.set_vitals(s['hpmax'],s['mpmax'])
                    self.summons.rest()
                    return (*self.sync_progression(),self.menu('角色和守护的气血、法力已经恢复。'))
                if action=='summons':
                    self.dialog_actions=['view_summons','rest_summons','upgrade_summon']
                    return self.menu('打开守护界面可查看属性、改名、加点及切换参战状态。',
                                     ('打开原生守护界面','恢复守护气血法力','提升参战守护等级'))
                if action=='view_summons':
                    return (packet(1183,['string'],['dlg_npc_chat']),*self.summons.sync(),
                            packet(3993,['string'],['dlg_summon_status']))
                if action=='rest_summons':
                    self.summons.rest()
                    return (*self.summons.sync(),self.menu('守护气血、法力已经恢复。'))
                if action=='upgrade_summon':
                    pet=self.summons.active()
                    if not pet:raise ValueError('请先选择一只参战守护。')
                    self.summons.level_up(pet['id'])
                    return (*self.summons.sync(),self.menu('守护升级成功，获得4点潜能。'))
            return None
        if mid==2175:
            reader.finish()
            from native946_role_battle import weather_reply
            return weather_reply(self.battle or {})
        if mid == 2176:
            target = reader.integer(); reader.finish()
            if target!=ENEMY_ID and self.battle:raise ValueError('请选择当前仍在场的敌方目标。')
            return self.attack() if target==ENEMY_ID else None
        if mid == 2177:
            operation = reader.integer(); target = reader.integer(); reader.finish()
            if operation==6:return self.change_battle_guardian(target)
            if operation==4:return self.queue_protection(target)
            # war_ui.test_operation emits target zero on input timeout. It
            # asks the server to choose an enemy, rather than fighter ID 0.
            if operation==3 and target in (0,ENEMY_ID):return self.native_default_attack(target)
            if self.battle:raise ValueError('请选择当前仍在场的敌方目标。')
            return None
        if mid == 2181:
            operation, target = reader.integer(), reader.integer(); reader.finish()
            if operation==4:return self.queue_protection(target,pet=True)
            if operation == 3 and target in (0,ENEMY_ID):
                return self.native_default_attack(target,pet=True)
            raise ValueError('请选择敌方进行守护普通攻击。')
        if mid == 2182:
            operation = reader.integer(); reader.finish()
            if operation == 1:
                return self.attack(defend=True, pet=True)
            if operation == 2:
                if not self.battle or self.battle['phase']!='input':return None
                self.order_actor(pet=True)
                return self.finish_battle(False, completed=True)
            raise ValueError('当前支持守护普通攻击和防御。')
        if mid == 2185:
            operation,skill,target = [reader.integer() for _ in range(3)]; reader.finish()
            if operation==8:return self.queue_medicine(skill,target)
            # 真服把技能的 op 字段既发 0 也发 9（默认/显式），带守护时还会再发
            # 一次确认。除吃药外一律按技能处理，避免这里抛错后客户端收不到回包，
            # 输入面板就停在原地。
            return self.attack(skill_id=skill,target=target)
        if mid==2183:
            operation,item,target=[reader.integer() for _ in range(3)];reader.finish()
            if operation==8:return self.queue_medicine(item,target,pet=True)
            return self.attack(skill_id=item,pet=True,target=target)
        if mid == 3494:
            reader.finish()
            if self.battle is None:return ()
            return self.finish_battle(bool(self.battle.get('victory')), completed=True,
                                      drawing_timed_out=self.battle['phase']=='drawing')
        if mid == 2178:
            operation = reader.integer(); reader.finish()
            if self.battle is None:
                return None
            if operation==7:return self.change_battle_guardian()
            if operation == 2:return self.finish_battle(False, completed=True)
            return self.attack(defend=True) if operation == 1 else None
        if mid==3819:
            reader.finish()
            battle=self.battle
            if not battle or battle['phase']!='input' or monotonic()>=battle['input_deadline']:
                return None
            from native946_role_battle import solo_required
            required=solo_required(self)
            if not required:return None
            actor=required[0]
            battle['orders'].clear()
            battle['input_ended'].clear()
            self._background_round=None
            remaining=self.begin_input(actor,new_round=False)
            return (numbers(3818,0),numbers(5349),numbers(2151,actor,remaining,0),numbers(2139,2))
        if mid == 2184:
            reader.finish()
            return self.advance_solo_round()
        from native946_court_native import trace_unhandled
        trace_unhandled(mid, reader)
        return None
