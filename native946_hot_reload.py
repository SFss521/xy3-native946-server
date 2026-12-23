"""Authenticated maintenance for the local 946 gameplay service."""

from contextlib import contextmanager
from importlib import invalidate_caches, reload
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from threading import Condition
from time import time_ns
import os
import sys

from local_accounts import AccountError

RELOAD_PATH = "/local/native-reload"
TOKEN_HEADER = "X-Local-Reload-Token"
TOKEN_NAME = ".native-reload-token"


def reload_modules():
    import native946_equipment
    reload(native946_equipment)
    import native946_shops
    reload(native946_shops)
    import native946_fashion_shop
    reload(native946_fashion_shop)
    import native946_gameplay, native946_progression, native946_codec, native946_summons,native946_game_login,native946_map
    # 等级经验/化境曲线被 progression、summons、role_growth、guardian_jing 以模块级
    # import 引用，必须最先重载，否则热更后仍用旧的成本函数。
    import native946_level_exp
    reload(native946_level_exp)
    reload(native946_codec)
    import native946_client_reports, native946_guardian_flash
    reload(native946_client_reports)
    import native946_observed_requests
    reload(native946_observed_requests)
    import native946_local_queries, native946_fashion_compose
    reload(native946_local_queries)
    reload(native946_fashion_compose)
    reload(native946_guardian_flash)
    import native946_classified_mall
    reload(native946_classified_mall)
    import native946_refinement, native946_stellar_refinement, native946_gear_enhancements, native946_fobao
    reload(native946_stellar_refinement)
    reload(native946_gear_enhancements)
    reload(native946_fobao)
    reload(native946_refinement)
    import native946_potential
    reload(native946_potential)
    import native946_mall_uses,native946_cosmetics,native946_characters,native946_acceptance,native946_tasks,native946_activities,native946_campaign,native946_premium_items
    import native946_role_growth
    reload(native946_role_growth)
    import native946_school
    reload(native946_school)
    import native946_bingxing
    reload(native946_bingxing)
    import native946_school_services
    reload(native946_school_services)
    reload(native946_premium_items)
    reload(native946_campaign)
    import native946_activities
    reload(native946_activities)
    import native946_mall_guardians,native946_mall_bags,native946_mall_checkout,native946_mall_carving,native946_mall_portraits
    for module in (native946_mall_guardians,native946_mall_bags,native946_mall_checkout,native946_mall_carving,native946_mall_portraits,native946_mall_uses,native946_cosmetics,native946_characters,native946_acceptance,native946_tasks,native946_activities):reload(module)
    import native946_friends, native946_mail, native946_trade, native946_flight_flags, native946_rookie_guide
    reload(native946_flight_flags)
    reload(native946_rookie_guide)
    reload(native946_friends)
    import native946_friend_chat, native946_gm_bridge
    reload(native946_friend_chat)
    reload(native946_gm_bridge)
    import native946_chat_links
    reload(native946_chat_links)
    import native946_player_cards
    reload(native946_player_cards)
    reload(native946_mail)
    reload(native946_trade)
    import native946_skill6
    reload(native946_skill6)
    import native946_growth_battle
    reload(native946_growth_battle)
    # 基础属性表（native946_growth_data.json）在 import 时读进模块，守护成长/初值
    # 又都从它算；必须排在 summons / guardian_score / skillbooks 之前重载。
    import native946_growth
    reload(native946_growth)
    # Long-lived party services retain their registries across reloads.
    # Refresh imported encoder references without replacing those services.
    for name,module in tuple(sys.modules.items()):
        encoder=getattr(module,'packet',None) if name.startswith('native946') else None
        if getattr(encoder,'__module__',None)=='native946_codec':module.packet=native946_codec.packet
    import native946_inventory,native946_inventory_locks
    import native946_double_time
    reload(native946_double_time)
    import native946_inventory_features,native946_lua_values,native946_equipment_plans,native946_transform,native946_fishing,native946_quick_glyphs
    import native946_hero_page,native946_hero_extra_points,native946_hero_resistance,native946_hero_titles
    import native946_spell_preview
    reload(native946_spell_preview)
    import native946_neidan_vfx
    reload(native946_neidan_vfx)
    import native946_guardian_stunts,native946_guardian_reactions,native946_neidan_legacy
    for module in (native946_guardian_stunts,native946_guardian_reactions,native946_neidan_legacy):reload(module)
    import native946_lineups,native946_role_battle,native946_role_artifacts,native946_role_systems,native946_role_growth,native946_role_arts,native946_role_society,native946_role_city_war,native946_role_baby_tools,native946_role_honors
    for module in (native946_role_battle,native946_role_systems,native946_lineups,native946_role_artifacts,native946_role_growth,native946_role_arts,native946_role_society,native946_role_city_war,native946_role_baby_tools,native946_role_honors):reload(module)
    import native946_combat_control
    reload(native946_combat_control)
    import native946_battle_actions,native946_guardian_rules,native946_presentation_acceptance
    for module in (native946_battle_actions,native946_guardian_rules,native946_presentation_acceptance):reload(module)
    import native946_court_lists
    reload(native946_court_lists)
    # guardian_innate 在 import 时把 court_lists.JING_SKILLS 并进 LEARNABLE，必须排在它前面，
    # 否则热更后 LEARNABLE 还是上一版编号，境技能会被当成未知技能从 722 里丢掉。
    # innate_training 在 import 时 from native946_guardian_jing import RESIST_KEYS，
    # 所以 guardian_jing 也要排在 innate_training 之前重载，否则旧模块缺常量会 ImportError。
    import native946_guardian_jing
    reload(native946_guardian_jing)
    import native946_innate_effects,native946_guardian_passives,native946_guardian_innate,native946_innate_training,native946_book_combat
    for module in (native946_innate_effects,native946_guardian_passives,native946_guardian_innate,native946_innate_training,native946_book_combat):reload(module)
    import native946_guardian_magic
    reload(native946_guardian_magic)
    # 助战守护的战斗指令模块：companion_orders 的守护特技走 guardian_skill 键。
    # reload_gameplay 里只有 import（对已加载模块不重跑代码），必须在 reload_modules
    # 显式 reload，否则修正过的 companion_orders 永远进不了运行中的进程。
    import native946_summon_help
    reload(native946_summon_help)
    import native946_guardian_jade,native946_guardian_skill_details,native946_guardian_ui,native946_neidan,native946_skillbooks,native946_guardian_score
    # 特技描述走原生 des 模板渲染，模块必须随热更一起刷新，否则面板仍显示旧段落。
    import native946_guardian_native_text
    reload(native946_guardian_native_text)
    # 圣心秘法描述同样依赖原生模板模块（在 role_battle 之后重载）。
    import native946_feng_native_text
    reload(native946_feng_native_text)
    for module in (native946_guardian_jade,native946_guardian_skill_details,native946_guardian_ui,native946_neidan,native946_skillbooks,native946_guardian_score):
        reload(module)
    for module in (native946_hero_page,native946_hero_extra_points,native946_hero_resistance,native946_hero_titles):reload(module)
    import native946_daily_content, native946_sanjie_workshop
    reload(native946_sanjie_workshop)
    reload(native946_daily_content)
    import native946_ordinary_gems
    reload(native946_ordinary_gems)
    import native946_star_rewards, native946_achievements, native946_constellations
    reload(native946_star_rewards)
    reload(native946_constellations)
    reload(native946_achievements)
    for module in (native946_inventory_features,native946_lua_values,native946_equipment_plans,native946_transform,native946_fishing,native946_quick_glyphs):reload(module)
    from sys import modules
    reload(native946_inventory_locks);reload(native946_inventory)
    # 绝世神器的物品条目在 progression import 时并入道具表，必须排在 progression
    # 之前重载，否则热更后道具表仍是旧的 118 条神器数据。
    import native946_jueshi
    reload(native946_jueshi)
    import native946_jueshi_effects
    reload(native946_jueshi_effects)
    # 种族法宝战斗链路与解锁判定按需 import，热更时先刷新，
    # 让战斗技能面板 2149 与 4467/5258/5259 用上新代码。
    import native946_race_fabao, native946_race_fabao_battle
    reload(native946_race_fabao)
    reload(native946_race_fabao_battle)
    # 培养模块（激活/逆转/洗炼/道行）由 gameplay 按需 import，热更时一并刷新，
    # 否则运行中的进程仍用旧的 _available_rolls（空权重表导致激活/洗炼失败）。
    import native946_race_fabao_cultivation
    reload(native946_race_fabao_cultivation)
    # 时装属性模板在 progression 快照里按需 import，热更时先刷新它，
    # 否则运行中的进程仍用旧属性区间。
    import native946_fashion_attributes
    reload(native946_fashion_attributes)
    reload(native946_progression)
    import native946_player_market, native946_player_auction
    reload(native946_player_market)
    reload(native946_player_auction)
    # 守护凝神丹孔位（MixPillStr）由 native946_summons.stats 延迟 import，
    # 必须先重载被依赖方，否则旧进程热更时会拿到没有新函数的旧模块而 ImportError。
    import native946_guardian_lianqi
    reload(native946_guardian_lianqi)
    reload(native946_summons)
    reload(native946_map)
    import native946_temp_inventory,native946_wilderness
    reload(native946_temp_inventory)
    reload(native946_wilderness)
    reload(native946_campaign)
    # 活动入口的领取人名字/造型/坐标来自 native946_activity_entrances_data.json，
    # 在模块 import 时读入；必须先重载它，重建 world 时才能拿到最新领取人数据。
    import native946_activity_entrances
    reload(native946_activity_entrances)
    import native946_battle_ui, native946_archive_versions, native946_world, native946_timed_npcs, native946_npc_services
    import native946_npc_visibility
    import native946_dungeons, native946_dungeon_routes
    import native946_dungeon_route_plan
    import native946_npc_quests

    # archive_versions re-imports GUARDED_SCRIPT_SHA256 from battle_ui; reload the
    # source module first so a staged client script hash change takes effect.
    reload(native946_battle_ui)
    reload(native946_archive_versions)
    reload(native946_world)
    native946_world.world().warm()
    reload(native946_npc_visibility)
    reload(native946_timed_npcs)
    reload(native946_npc_quests)
    reload(native946_npc_services)
    import native946_zengzhi
    reload(native946_zengzhi)
    import native946_task_chain, native946_npc_teleport, native946_guardian_channels
    reload(native946_task_chain)
    reload(native946_npc_teleport)
    reload(native946_guardian_channels)
    import native946_daily_login_rewards
    reload(native946_daily_login_rewards)
    reload(native946_dungeons)
    # 阵容定义在纯数据模块里，先重载它，routes 重新 import 时才拿到新阵容
    reload(native946_dungeon_route_plan)
    reload(native946_dungeon_routes)
    import native946_calendar_activities
    reload(native946_calendar_activities)
    import native946_calendar_events
    reload(native946_calendar_events)
    import native946_faction_war
    reload(native946_faction_war)
    reload(native946_gameplay)
    reload(native946_game_login)
    # 队伍成员信息（3228/4505 的 jing）在 native946_party 里；service() 自带
    # 旧单例的 __class__ 重绑，reload_gameplay 里再取一次服务即可用上新代码。
    import native946_party
    reload(native946_party)
    for name in ('native946_afei_expansion', 'native946_ordinary_treasure', 'native946_star_challenge',
                 'native946_local_dungeon_plan',
                 'native946_local_dungeons', 'native946_liangyi', 'native946_field_trials',
                 # 异宝图鉴（时装收集）领取奖励的增量同步改动在这里生效；
                 # 之前漏登记，热更后运行进程仍在用整包 item_packets 的旧代码。
                 'native946_fashion',
                 'native946_court_npcs', 'native946_court_native',
                 'native946_court_lists', 'native946_rare_guardians'):
        if name in modules:reload(modules[name])
    import native946_afei_society
    reload(native946_afei_society)
    import native946_mount_beast
    reload(native946_mount_beast)
    import native946_mount_growth
    reload(native946_mount_growth)
    # 坐骑管制/降魔神技与灵符精通与 growth 有 import 级依赖，必须排在 growth 之后
    # 重载；缺失会让运行进程继续用旧的全量 2270（取消管制后其他未管制守护占槽位）。
    import native946_mount_mastery
    reload(native946_mount_mastery)
    import native946_mount_stunts
    reload(native946_mount_stunts)
    # 守护坐骑属性/降魔神技结算（decorate）：队伍共享如意金箍棒也在这里按队伍
    # 关系实时叠加，必须排在 growth/stunts 之后热更，否则运行进程仍用旧代码。
    import native946_mount_combat
    reload(native946_mount_combat)
    import native946_shop_trade
    reload(native946_shop_trade)
    import native946_guardian_chamber
    reload(native946_guardian_chamber)
    import native946_guardian_acquisition
    reload(native946_guardian_acquisition)
    # 807 道具使用（批量数量输入框各函数虽为延迟 import，常量与模块级缓存仍需刷新）/
    # 守护经验丹/守护抽奖经验丹/GM 测试装备。
    import native946_item_use
    reload(native946_item_use)
    import native946_guardian_xp_forge
    reload(native946_guardian_xp_forge)
    import native946_guardian_lottery
    reload(native946_guardian_lottery)
    import native946_gm_test_weapon
    reload(native946_gm_test_weapon)


def reload_gameplay(database, logins):
    import native946_game_login
    import native946_gameplay
    import native946_progression
    import native946_summons
    from native946_storage import transaction

    # Python reload updates module dictionaries in place. Keep the serving
    # definitions available if any import or migration fails before rebinding.
    modules = [(module, vars(module).copy()) for name, module in tuple(sys.modules.items())
               if name.startswith("native946_") and module is not None]
    bindings = []
    try:
        invalidate_caches()
        reload_modules()
        import native946_afei_society, native946_constellations, native946_friends
        import native946_guardian_chamber, native946_mail, native946_player_market, native946_player_auction
        import native946_gear_enhancements, native946_flight_flags
        import native946_summon_help
        # 队伍服务的旧单例在这里重绑到重载后的 PartyService，队伍里的化境天数才走新口径。
        import native946_party
        native946_party.service(database)

        from native946_guardian_assist_roster import schema as assist_schema
        from native946_guild_preferences import schema as repair_limit_schema
        from native946_achievements import follow_schema
        from native946_story_comments import schema as story_comment_schema
        from native946_daily_login_rewards import schema as daily_login_reward_schema
        with transaction(database, write=True) as db:
            daily_login_reward_schema(db)
            from native946_realm_membership import schema as membership_schema
            membership_schema(db)
            from native946_replays import schema as replay_schema
            replay_schema(db)
            from native946_guilds import message_schema
            message_schema(db)
            story_comment_schema(db)
            assist_schema(db)
            from native946_inventory_recovery import schema as recovery_schema
            recovery_schema(db)
            repair_limit_schema(db)
            follow_schema(db)
            for module in (native946_afei_society, native946_constellations, native946_friends,
                           native946_guardian_chamber, native946_mail, native946_player_market, native946_player_auction,
                           native946_gear_enhancements, native946_flight_flags,
                           native946_summon_help):
                module.schema(db)
        for login in logins:
            game = login.gameplay
            if game is None:
                continue
            old = game.progression
            current = native946_progression.Progression(
                database, game.character["owner"], game.character["id"])
            current.known_items = old.known_items
            current._known_item_positions = getattr(old, "_known_item_positions", {})
            current._known_item_quantities = getattr(old, "_known_item_quantities", None)
            current._cache_enabled = bool(getattr(game.characters, "runtime_caching", False))
            current.practice_trainer = getattr(game, "practice_trainer", False)
            bindings.append((login, game, current))
    except Exception:
        for module, original in modules:
            namespace = vars(module)
            for key in namespace.keys() - original.keys():
                del namespace[key]
            namespace.update(original)
        raise

    for login in logins:
        login.__class__ = native946_game_login.NativeGameLogin
    for login, game, progression in bindings:
        game.__class__ = native946_gameplay.NativeGameplay
        game.progression = progression
        game.summons.__class__ = native946_summons.Summons
        game.summons.progression = progression
        game.restore_scene = login.scene_packets



class LocalHotReload:
    def __init__(self, database, token_path):
        self.database = database
        self._token = token_urlsafe(32)
        self._condition = Condition()
        self._logins = set()
        self._in_flight = 0
        self._reloading = False
        self._generation = 0
        self._last_reload_ns = None
        token_path = Path(token_path)
        pending_path = token_path.with_suffix(f".{os.getpid()}.tmp")
        pending_path.write_text(self._token, encoding="ascii")
        pending_path.replace(token_path)

    @contextmanager
    def game_call(self):
        with self._condition:
            self._condition.wait_for(lambda: not self._reloading)
            self._in_flight += 1
        try:
            yield
        finally:
            with self._condition:
                self._in_flight -= 1
                if not self._in_flight:
                    self._condition.notify_all()

    def register(self, login):
        with self._condition:
            self._logins.add(login)

    def unregister(self, login):
        with self._condition:
            self._logins.discard(login)

    def status(self):
        with self._condition:
            return {
                "enabled": True,
                "pid": os.getpid(),
                "revision": self._generation,
                "last_reload_ns": self._last_reload_ns,
                "connections": len(self._logins),
            }

    def submit(self, headers, request):
        if len(headers) != 1 or not headers[0].isascii() or not compare_digest(headers[0], self._token):
            raise AccountError(403, "本机热加载凭据无效。")
        if request == {"action": "status"}:
            return self.status()
        if request != {"action": "reload"}:
            raise AccountError(400, "本机热加载仅支持 status 和 reload。")
        return self.reload()

    def reload(self):
        from native946_party import service

        with self._condition:
            if self._reloading:
                raise AccountError(409, "当前已有热加载正在执行。")
            self._reloading = True
        try:
            with self._condition:
                if not self._condition.wait_for(lambda: not self._in_flight, timeout=5):
                    raise AccountError(409, "游戏请求还在处理，请稍后重试。")
                logins = tuple(self._logins)
            if service(self.database).battles or any(
                login.gameplay is not None and login.gameplay.battle is not None for login in logins
            ):
                raise AccountError(409, "当前有战斗进行中，请在结束后重试热加载。")
            reload_gameplay(self.database, logins)
            with self._condition:
                self._generation += 1
                self._last_reload_ns = time_ns()
                return self.status()
        finally:
            with self._condition:
                self._reloading = False
                self._condition.notify_all()


def main():
    import argparse
    from http.client import HTTPConnection
    import json

    parser = argparse.ArgumentParser(description="维护当前本机 946 玩法服务")
    parser.add_argument("action", choices=("status", "reload"))
    options = parser.parse_args()
    from server import HOST, HTTP_PORT

    connection = HTTPConnection(HOST, HTTP_PORT, timeout=30)
    try:
        token = Path(__file__).resolve().with_name(TOKEN_NAME).read_text(encoding="ascii")
        connection.request("POST", RELOAD_PATH, json.dumps({"action": options.action}),
                           {"Content-Type": "application/json", TOKEN_HEADER: token})
        response = connection.getresponse()
        body = response.read()
    except FileNotFoundError:
        parser.exit(1, "当前服务尚未生成本机热加载凭据。\n")
    except OSError as error:
        parser.exit(1, f"无法连接本机热加载服务（{error}）\n")
    finally:
        connection.close()
    try:
        result = json.loads(body)
    except ValueError:
        parser.exit(1, f"当前进程未提供本机热加载（HTTP {response.status}）\n")
    print(json.dumps(result, ensure_ascii=False))
    return int(response.status != 200)


if __name__ == "__main__":
    raise SystemExit(main())
