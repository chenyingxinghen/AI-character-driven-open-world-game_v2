import sys
import unittest
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.agent.core import GameAgentResult
from app.models.character import EmotionalState
from app.models.world import GameTime
from app.services.causality import CAUSAL_STATE_KEY
from app.services.simulation import (
    NPCPlanner,
    NPCPlannerRuleConfig,
    SESSION_CLOCK_KEY,
    SessionClock,
    SessionClockPolicy,
    SimulationPipeline,
    SimulationPipelinePolicy,
    SimulationResult,
)
from app.services.turn_pipeline import EffectApplier, TurnPipeline
from app.services.world_turn import WorldTurnUpdate


class StubDB:
    def __init__(self, goals=None, causal_state=None):
        self.goals = list(goals) if goals is not None else ["investigate the market"]
        self.session_metadata = {CAUSAL_STATE_KEY: causal_state} if causal_state is not None else {}
        self.session = SimpleNamespace(
            id="s1",
            current_location_id="square",
            session_metadata=self.session_metadata,
        )
        self.characters = [
            SimpleNamespace(id="elder", name="Elder", current_location_id="square", is_player=False),
        ]
        self.character_locations = {"elder": "square"}
        self.saved_states = []
        self.metadata_updates = []

    def get_game_session(self, session_id):
        return self.session if session_id == "s1" else None

    def update_session_metadata(self, session_id, updates):
        self.metadata_updates.append(updates)
        self.session_metadata.update(updates)
        self.session.session_metadata = self.session_metadata

    def get_session_characters(self, session_id):
        return self.characters

    def get_character_state(self, character_id, session_id):
        return SimpleNamespace(
            emotional_state=SimpleNamespace(model_dump=lambda: {"trust": 0.5}),
            current_goals=list(self.goals),
            last_action=None,
            last_spoken=None,
        )

    def update_character_location(self, character_id, session_id, location_id):
        self.character_locations[character_id] = location_id
        for character in self.characters:
            if character.id == character_id:
                character.current_location_id = location_id
        return SimpleNamespace(id=character_id, current_location_id=location_id)

    def save_character_state(self, **kwargs):
        self.saved_states.append(kwargs)
        return SimpleNamespace(**kwargs)


class StubWorld:
    def __init__(self, db):
        self.db = db
        self.time = GameTime(day=1, hour=8, minute=0)
        self.advanced = []
        self.locations = {
            "square": SimpleNamespace(
                id="square",
                name="Town Square",
                description="A square.",
                region="town",
                connections=["market"],
                atmosphere="calm",
            ),
            "market": SimpleNamespace(
                id="market",
                name="Market",
                description="A market.",
                region="town",
                connections=["square"],
                atmosphere="busy",
            ),
        }

    def get_game_time(self, session_id):
        return self.time.model_copy(deep=True)

    def advance_time(self, session_id, minutes=30):
        self.advanced.append(minutes)
        self.time.advance(minutes)
        return []

    async def get_location(self, session_id, location_id):
        return self.locations.get(location_id)

    async def get_current_location(self, session_id):
        return self.locations[self.db.session.current_location_id]


class StubMemory:
    def __init__(self):
        self.stored = []

    def store_memory(self, **kwargs):
        self.stored.append(kwargs)


class StubCharacters:
    def __init__(self, db):
        self.db = db
        self.memory_service = StubMemory()
        self.interactions = []

    def get_character_state(self, character_id, session_id):
        return self.db.get_character_state(character_id, session_id)

    def process_interaction(self, **kwargs):
        self.interactions.append(kwargs)


class StubEventLog:
    def __init__(self):
        self.world_changes = []

    def record_world_change(self, **kwargs):
        self.world_changes.append(kwargs)
        return {"description": kwargs["description"]}


class DecayStubMemory(StubMemory):
    def __init__(self):
        super().__init__()
        self.decay_calls = []

    def apply_memory_decay(self, character_id, session_id):
        self.decay_calls.append((character_id, session_id))
        return 3


class DecayStubCharacters(StubCharacters):
    """Character service whose emotional state is a real model, so decay math actually runs."""

    def __init__(self, db, emotional_state=None):
        super().__init__(db)
        self.memory_service = DecayStubMemory()
        self.emotional_states = {}
        self.initial_emotional_state = emotional_state or EmotionalState(happiness=0.9, anger=0.8)
        self._wrap_db_save()

    def get_character_state(self, character_id, session_id):
        # Model read-after-write like the real DB, so a later save in the same tick sees the
        # decayed emotional state instead of resurrecting the pre-decay values.
        emotional_state = self.emotional_states.get(character_id)
        if emotional_state is None:
            emotional_state = self.initial_emotional_state.model_copy(deep=True)
            self.emotional_states[character_id] = emotional_state
        return SimpleNamespace(
            emotional_state=emotional_state,
            current_goals=list(self.db.goals),
            last_action=None,
            last_spoken=None,
        )

    def _wrap_db_save(self):
        inner_save = self.db.save_character_state

        def save_character_state(**kwargs):
            emotional_state = kwargs.get("emotional_state")
            if isinstance(emotional_state, dict) and kwargs.get("character_id"):
                self.emotional_states[kwargs["character_id"]] = EmotionalState(**emotional_state)
            return inner_save(**kwargs)

        self.db.save_character_state = save_character_state


class SimulationDecayTests(unittest.IsolatedAsyncioTestCase):
    async def test_tick_decays_acting_npc_emotions_and_memories(self):
        db = StubDB()
        world = StubWorld(db)
        characters = DecayStubCharacters(db)

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_due_ticks(
            session_id="s1",
            wall_clock_now=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
            trigger="manual",
            world_service=world,
            character_service=characters,
            event_log_service=StubEventLog(),
            commit=True,
        )

        decay_effects = [
            effect for effect in result.effects
            if effect.get("type") == "apply_character_decay"
        ]
        self.assertEqual(len(decay_effects), 1)
        self.assertEqual(decay_effects[0]["character_id"], "elder")

        self.assertEqual(characters.memory_service.decay_calls, [("elder", "s1")])
        decayed = [
            state for state in db.saved_states
            if state["character_id"] == "elder"
        ]
        self.assertTrue(decayed)
        # happiness 0.9 decays toward the 0.5 baseline, anger 0.8 toward 0.0
        self.assertLess(decayed[-1]["emotional_state"]["happiness"], 0.9)
        self.assertLess(decayed[-1]["emotional_state"]["anger"], 0.8)

    async def test_decay_can_be_disabled_by_policy(self):
        db = StubDB()
        characters = DecayStubCharacters(db)

        result = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=SimulationPipelinePolicy(character_decay_enabled=False),
        ).advance_due_ticks(
            session_id="s1",
            wall_clock_now=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
            trigger="manual",
            world_service=StubWorld(db),
            character_service=characters,
            event_log_service=StubEventLog(),
            commit=True,
        )

        self.assertEqual(
            [effect for effect in result.effects if effect.get("type") == "apply_character_decay"],
            [],
        )
        self.assertEqual(characters.memory_service.decay_calls, [])

    async def test_decay_tick_interval_skips_ticks(self):
        db = StubDB()
        characters = DecayStubCharacters(db)

        effects = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=SimulationPipelinePolicy(character_decay_tick_interval=3),
        )._tick_effects(
            session_id="s1",
            tick_index=2,
            trigger="manual",
            world_minutes=15,
            world_time=StubWorld(db).time.model_dump(),
            world_service=StubWorld(db),
            character_service=characters,
            causal_state={},
        )

        self.assertEqual(
            [effect for effect in effects if effect.get("type") == "apply_character_decay"],
            [],
        )

    async def test_decay_session_scope_covers_every_character(self):
        db = StubDB()
        db.characters.append(
            SimpleNamespace(id="smith", name="Smith", current_location_id="square", is_player=False)
        )
        characters = DecayStubCharacters(db)

        effects = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=SimulationPipelinePolicy(character_decay_session_scope=True),
        )._tick_effects(
            session_id="s1",
            tick_index=1,
            trigger="manual",
            world_minutes=15,
            world_time=StubWorld(db).time.model_dump(),
            world_service=StubWorld(db),
            character_service=characters,
            causal_state={},
        )

        decayed_ids = [
            effect["character_id"] for effect in effects
            if effect.get("type") == "apply_character_decay"
        ]
        self.assertCountEqual(decayed_ids, ["elder", "smith"])


class NPCPlannerVocabularyTests(unittest.IsolatedAsyncioTestCase):
    async def test_expanded_avoid_vocabulary_picks_the_far_exit(self):
        planner = NPCPlanner()
        db = StubDB()
        world = StubWorld(db)
        world.locations["square"].connections = ["market", "gate"]
        world.locations["gate"] = SimpleNamespace(
            id="gate",
            name="Gate",
            description="A gate.",
            region="town",
            connections=["square"],
            atmosphere="windy",
        )

        # "逃离" is only detected because the avoid vocabulary was widened beyond ("avoid","hide","躲","避开")
        destination = await planner._choose_destination(
            goal="逃离广场",
            actor_location_id="square",
            session_location_id="square",
            tick_index=1,
            session_id="s1",
            world_service=world,
        )

        self.assertEqual(destination, "gate")

    async def test_engaged_npc_is_not_relocated_mid_conversation(self):
        planner = NPCPlanner()
        db = StubDB(goals=["investigate the market"])
        world = StubWorld(db)
        character_service = StubCharacters(db)

        moving = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time={"day": 1, "hour": 9},
            world_service=world,
            character_service=character_service,
            engaged_character_id=None,
        )
        self.assertTrue(
            any(effect.get("type") == "update_character_location" for effect in moving),
            "baseline: a free NPC should be able to move",
        )

        staying = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time={"day": 1, "hour": 9},
            world_service=world,
            character_service=character_service,
            engaged_character_id="elder",
        )
        self.assertFalse(
            any(effect.get("type") == "update_character_location" for effect in staying),
            "the NPC the player is talking to must not walk away",
        )
        self.assertTrue(staying, "the engaged NPC should still produce a stationary action")

    async def test_conversation_guard_can_be_disabled_by_rule_config(self):
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(respect_player_conversation=False))
        db = StubDB(goals=["investigate the market"])
        world = StubWorld(db)
        character_service = StubCharacters(db)

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time={"day": 1, "hour": 9},
            world_service=world,
            character_service=character_service,
            engaged_character_id="elder",
        )

        self.assertTrue(
            any(effect.get("type") == "update_character_location" for effect in effects),
            "with the guard disabled the old behaviour returns",
        )

    def test_select_actor_hands_the_tick_to_someone_else_when_engaged(self):
        planner = NPCPlanner()
        characters = [
            SimpleNamespace(id="elder", name="Elder"),
            SimpleNamespace(id="guard", name="Guard"),
        ]

        # tick_index 1 would normally pick "elder"; the guard should take the turn instead.
        actor = planner.select_actor(characters, 1, engaged_character_id="elder")
        self.assertEqual(actor.id, "guard")

        # With nobody else present the engaged NPC is still returned, and the
        # movement guard in _plan_goal_action keeps it stationary.
        only = planner.select_actor([characters[0]], 1, engaged_character_id="elder")
        self.assertEqual(only.id, "elder")

    def test_expanded_vocabularies_cover_more_phrasings(self):
        config = NPCPlannerRuleConfig()
        for phrase in ("逃离", "flee", "远离"):
            self.assertIn(phrase, config.avoid_keywords)
        for phrase in ("核实", "打听", "verify"):
            self.assertIn(phrase, config.investigate_keywords)
        for phrase in ("帮忙", "报答", "assist"):
            self.assertIn(phrase, config.help_keywords)
        for phrase in ("尋找", "找玩家", "look for"):
            self.assertIn(phrase, config.seek_player_keywords)


class SimulationPipelineTests(unittest.IsolatedAsyncioTestCase):
    def test_session_clock_uses_runtime_config_when_metadata_has_no_clock_settings(self):
        previous = {
            "SIMULATION_TICK_INTERVAL_SECONDS": os.environ.get("SIMULATION_TICK_INTERVAL_SECONDS"),
            "SIMULATION_WORLD_MINUTES_PER_TICK": os.environ.get("SIMULATION_WORLD_MINUTES_PER_TICK"),
            "SIMULATION_MAX_CATCHUP_TICKS": os.environ.get("SIMULATION_MAX_CATCHUP_TICKS"),
        }
        os.environ["SIMULATION_TICK_INTERVAL_SECONDS"] = "7"
        os.environ["SIMULATION_WORLD_MINUTES_PER_TICK"] = "4"
        os.environ["SIMULATION_MAX_CATCHUP_TICKS"] = "2"
        try:
            clock = SessionClock.from_metadata("s1", {})

            self.assertEqual(clock.tick_interval_seconds, 7)
            self.assertEqual(clock.world_minutes_per_tick, 4)
            self.assertEqual(clock.max_catchup_ticks, 2)
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_session_clock_policy_controls_metadata_contract(self):
        policy = SessionClockPolicy(
            metadata_key="clock_state",
            effect_type_key="effect",
            metadata_effect_type="patch_metadata",
            metadata_updates_key="patch",
            session_id_key="sid",
            world_time_key="time",
            tick_index_key="tick",
            last_simulated_at_key="seen_at",
            tick_interval_seconds_key="interval",
            paused_key="halted",
            world_minutes_per_tick_key="minutes",
            max_catchup_ticks_key="catchup",
        )
        metadata = {
            "clock_state": {
                "sid": "stored-session",
                "time": {"day": 2, "hour": 9, "minute": 30},
                "tick": 4,
                "seen_at": "2026-01-01T12:00:00+00:00",
                "interval": 12,
                "halted": True,
                "minutes": 7,
                "catchup": 5,
            }
        }

        clock = SessionClock.from_metadata("s1", metadata, policy=policy)
        effect = clock.metadata_effect(policy=policy)

        self.assertEqual(clock.session_id, "stored-session")
        self.assertEqual(clock.world_time["hour"], 9)
        self.assertEqual(clock.tick_index, 4)
        self.assertEqual(clock.tick_interval_seconds, 12)
        self.assertTrue(clock.paused)
        self.assertEqual(clock.world_minutes_per_tick, 7)
        self.assertEqual(clock.max_catchup_ticks, 5)
        self.assertEqual(effect["effect"], "patch_metadata")
        self.assertIn("clock_state", effect["patch"])
        self.assertEqual(effect["patch"]["clock_state"]["tick"], 4)
        self.assertNotIn("type", effect)
        self.assertNotIn("updates", effect)

    def test_simulation_pipeline_policy_controls_fallback_game_time(self):
        fallback_time = GameTime(day=3, hour=8, minute=15)
        pipeline = SimulationPipeline(
            pipeline_policy=SimulationPipelinePolicy(fallback_game_time=fallback_time)
        )

        class MissingWorldTime:
            pass

        class FailingWorldTime:
            def get_game_time(self, session_id):
                raise RuntimeError("clock unavailable")

        missing = pipeline._current_game_time(MissingWorldTime(), "s1")
        failing = pipeline._current_game_time(FailingWorldTime(), "s1")

        self.assertEqual(missing, fallback_time)
        self.assertEqual(failing, fallback_time)
        self.assertIsNot(missing, fallback_time)
        self.assertIsNot(failing, fallback_time)

    async def test_npc_planner_rule_config_controls_keywords_templates_and_memory_weights(self):
        db = StubDB(goals=["assist player"])
        db.characters[0].current_location_id = "market"
        db.character_locations["elder"] = "market"
        world = StubWorld(db)
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            seek_player_keywords=("assist",),
            move_reason="custom_policy",
            default_memory_type="policy_memory",
            default_memory_tags_template=("sim_policy", "{action_type}"),
            memory_importance=0.9,
            memory_emotional_intensity=0.7,
            autonomous_event_kind="custom_npc_action",
            move_description_template="{actor_name} returns to {target_name} because {goal}.",
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state={},
        )

        move_effect = next(effect for effect in effects if effect["type"] == "update_character_location")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")

        self.assertEqual(move_effect["target_location_id"], "square")
        self.assertEqual(move_effect["reason"], "custom_policy")
        self.assertEqual(memory_effect["content"], "Elder returns to Town Square because assist player.")
        self.assertEqual(memory_effect["memory_type"], "policy_memory")
        self.assertEqual(memory_effect["importance"], 0.9)
        self.assertEqual(memory_effect["emotional_intensity"], 0.7)
        self.assertEqual(memory_effect["tags"], ["sim_policy", "npc_move"])
        self.assertEqual(world_change["payload"]["kind"], "custom_npc_action")
        self.assertEqual(world_change["payload"]["action"], "npc_move")

    async def test_npc_planner_rule_config_controls_effect_contracts(self):
        db = StubDB(goals=["assist player"])
        db.characters[0].current_location_id = "market"
        db.character_locations["elder"] = "market"
        world = StubWorld(db)
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            seek_player_keywords=("assist",),
            effect_type_key="effect",
            update_character_location_effect_type="relocate",
            update_character_location_character_id_key="actor",
            update_character_location_target_location_id_key="destination",
            update_character_location_reason_key="why",
            save_character_state_effect_type="state_save",
            save_character_state_character_id_key="actor",
            save_character_state_current_goals_key="goals",
            save_character_state_last_action_key="acted",
            store_memory_effect_type="remember",
            store_memory_character_id_key="actor",
            store_memory_content_key="text",
            store_memory_type_key="kind",
            store_memory_importance_key="rank",
            store_memory_emotional_intensity_key="charge",
            store_memory_related_character_ids_key="links",
            store_memory_location_id_key="place",
            store_memory_tags_key="labels",
            record_world_change_effect_type="world_note",
            record_world_change_description_key="summary",
            record_world_change_source_key="origin",
            record_world_change_payload_key="data",
            payload_kind_key="event_kind",
            payload_action_key="event_action",
            payload_tick_index_key="tick",
            payload_world_time_key="time",
            payload_goal_key="objective",
            payload_location_id_key="place",
            payload_causality_key="causal",
            payload_active_claims_key="claims",
            payload_active_incidents_key="incidents",
            autonomous_event_kind="policy_npc_event",
            move_reason="policy_move",
            default_memory_type="policy_memory",
            default_memory_tags_template=("policy", "{action_type}"),
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state={},
        )

        move_effect = next(effect for effect in effects if effect["effect"] == "relocate")
        state_effect = next(effect for effect in effects if effect["effect"] == "state_save")
        memory_effect = next(effect for effect in effects if effect["effect"] == "remember")
        world_change = next(effect for effect in effects if effect["effect"] == "world_note")

        self.assertEqual(move_effect["actor"], "elder")
        self.assertEqual(move_effect["destination"], "square")
        self.assertEqual(move_effect["why"], "policy_move")
        self.assertEqual(state_effect["goals"], ["assist player"])
        self.assertIn("Elder moves toward", state_effect["acted"])
        self.assertEqual(memory_effect["actor"], "elder")
        self.assertEqual(memory_effect["kind"], "policy_memory")
        self.assertEqual(memory_effect["place"], "square")
        self.assertEqual(memory_effect["labels"], ["policy", "npc_move"])
        self.assertEqual(world_change["origin"], "elder")
        self.assertEqual(world_change["data"]["event_kind"], "policy_npc_event")
        self.assertEqual(world_change["data"]["event_action"], "npc_move")
        self.assertEqual(world_change["data"]["tick"], 1)
        self.assertEqual(world_change["data"]["objective"], "assist player")
        self.assertEqual(world_change["data"]["place"], "square")
        self.assertEqual(world_change["data"]["causal"], {"claims": 0, "incidents": 0})

    async def test_npc_planner_rule_config_controls_stationary_investigation_action(self):
        db = StubDB(goals=["verify rumor"])
        world = StubWorld(db)
        world.locations["square"].connections = []
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            investigate_keywords=("verify",),
            investigate_action="inspect_rumor",
            stationary_description_template="{actor_name} reviews {goal}.",
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=1,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state={},
        )

        self.assertFalse(any(effect["type"] == "update_character_location" for effect in effects))
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        self.assertEqual(world_change["description"], "Elder reviews verify rumor.")
        self.assertEqual(world_change["payload"]["action"], "inspect_rumor")

    async def test_npc_planner_accepts_custom_strategy_list(self):
        calls = []

        async def custom_strategy(context):
            calls.append((context.actor_id, context.goal))
            return [{
                "type": "record_world_change",
                "description": f"custom strategy for {context.actor_name}",
                "source": context.actor_id,
                "payload": {
                    "kind": "custom_strategy",
                    "tick_index": context.tick_index,
                },
            }]

        db = StubDB(goals=["investigate the market"])
        world = StubWorld(db)
        effects = await NPCPlanner(strategies=[custom_strategy]).plan_tick(
            session_id="s1",
            tick_index=1,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state={},
        )

        self.assertEqual(calls, [("elder", "investigate the market")])
        self.assertEqual(len(effects), 1)
        self.assertEqual(effects[0]["payload"]["kind"], "custom_strategy")

    async def test_npc_planner_default_strategy_order_prioritizes_claims(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "elder",
            "listener_name": "Elder",
            "subject_character_id": "thief",
            "subject_name": "Thief",
            "content": "Thief stole the town ledger",
            "normalized_content": "thiefstolethetownledger",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 2,
        }
        debt = {
            "id": "debt-1",
            "character_id": "elder",
            "character_name": "Elder",
            "created_turn": 1,
            "trigger_turn": 2,
            "status": "pending",
            "reason": "player repaired the archive door",
        }
        incident = {
            "id": "incident-1",
            "title": "Missing Ledger",
            "description": "The town ledger vanished from the archive.",
            "status": "active",
            "involved_character_ids": ["elder"],
            "location_id": "square",
        }
        causal_state = {
            "turn_count": 3,
            "claims": [claim],
            "help_debts": [debt],
            "incidents": [incident],
        }
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=8,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        self.assertEqual(world_change["payload"]["reason"], "claim_investigation")
        self.assertEqual(causal_state["claims"][0]["last_investigated_tick"], 8)
        self.assertEqual(causal_state["help_debts"][0]["status"], "pending")
        self.assertNotIn("last_advanced_tick", causal_state["incidents"][0])

    async def test_npc_planner_prioritizes_active_claims_heard_by_actor(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "elder",
            "listener_name": "Elder",
            "subject_character_id": "thief",
            "subject_name": "Thief",
            "content": "Thief stole the town ledger",
            "normalized_content": "thiefstolethetownledger",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 2,
        }
        causal_state = {"claims": [claim], "incidents": []}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=4,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        self.assertFalse(any(effect["type"] == "update_character_location" for effect in effects))
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertIn("investigates a claim about Thief", world_change["description"])
        self.assertEqual(world_change["payload"]["action"], "npc_investigate_claim")
        self.assertEqual(world_change["payload"]["reason"], "claim_investigation")
        self.assertEqual(world_change["payload"]["claim"]["id"], "claim-1")
        self.assertEqual(memory_effect["importance"], 0.65)
        self.assertIn("claim", memory_effect["tags"])
        self.assertEqual(causal_state["claims"][0]["last_investigated_by"], "elder")
        self.assertEqual(causal_state["claims"][0]["last_investigated_tick"], 4)

    async def test_npc_planner_rule_config_controls_claim_payload_vocabulary(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "elder",
            "listener_name": "Elder",
            "subject_character_id": "thief",
            "subject_name": "Thief",
            "content": "Thief stole the town ledger",
            "normalized_content": "thiefstolethetownledger",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 2,
        }
        causal_state = {"claims": [claim], "incidents": []}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            default_memory_type="policy_memory",
            claim_investigation_action="policy_claim_action",
            claim_investigation_reason="policy_claim_reason",
            claim_investigation_status="checking",
            claim_investigation_memory_tags_template=("policy", "{action_type}", "{claim_id}"),
            claim_payload_key="policy_claim_payload",
            claim_payload_reason_key="policy_reason",
            trace_actor_id_key="policy_actor",
            trace_tick_index_key="policy_tick",
            trace_status_key="policy_status",
            claim_investigations_key="policy_investigations",
            claim_last_investigated_by_key="policy_last_actor",
            claim_last_investigated_tick_key="policy_last_tick",
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=4,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertEqual(world_change["payload"]["action"], "policy_claim_action")
        self.assertEqual(world_change["payload"]["policy_reason"], "policy_claim_reason")
        self.assertEqual(world_change["payload"]["policy_claim_payload"]["id"], "claim-1")
        self.assertNotIn("reason", world_change["payload"])
        self.assertNotIn("claim", world_change["payload"])
        self.assertEqual(memory_effect["memory_type"], "policy_memory")
        self.assertEqual(memory_effect["tags"], ["policy", "policy_claim_action", "claim-1"])
        claim_trace = causal_state["claims"][0]["policy_investigations"][0]
        self.assertEqual(claim_trace["policy_actor"], "elder")
        self.assertEqual(claim_trace["policy_tick"], 4)
        self.assertEqual(claim_trace["policy_status"], "checking")
        self.assertEqual(causal_state["claims"][0]["policy_last_actor"], "elder")
        self.assertEqual(causal_state["claims"][0]["policy_last_tick"], 4)
        self.assertNotIn("investigations", causal_state["claims"][0])
        self.assertNotIn("last_investigated_by", causal_state["claims"][0])

    async def test_simulation_pipeline_persists_claim_investigation_trace(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "elder",
            "listener_name": "Elder",
            "subject_character_id": "thief",
            "subject_name": "Thief",
            "content": "Thief stole the town ledger",
            "normalized_content": "thiefstolethetownledger",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 2,
        }
        db = StubDB(goals=["patrol the square"], causal_state={"claims": [claim], "incidents": []})
        world = StubWorld(db)

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(result.due_ticks, 1)
        self.assertEqual(db.character_locations["elder"], "square")
        stored_claim = db.session_metadata[CAUSAL_STATE_KEY]["claims"][0]
        self.assertEqual(stored_claim["status"], "active")
        self.assertEqual(stored_claim["last_investigated_by"], "elder")
        self.assertEqual(stored_claim["investigations"][0]["tick_index"], 1)

    async def test_npc_planner_advances_relevant_active_incident(self):
        incident = {
            "id": "incident-1",
            "title": "Missing Ledger",
            "description": "The town ledger vanished from the archive.",
            "status": "active",
            "involved_character_ids": ["elder"],
            "location_id": "square",
        }
        causal_state = {"claims": [], "incidents": [incident]}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=5,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        self.assertFalse(any(effect["type"] == "update_character_location" for effect in effects))
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertIn("Missing Ledger", world_change["description"])
        self.assertEqual(world_change["payload"]["action"], "npc_advance_incident")
        self.assertEqual(world_change["payload"]["reason"], "incident_progression")
        self.assertEqual(world_change["payload"]["incident"]["id"], "incident-1")
        self.assertEqual(memory_effect["importance"], 0.6)
        self.assertIn("incident", memory_effect["tags"])
        self.assertEqual(causal_state["incidents"][0]["last_advanced_by"], "elder")
        self.assertEqual(causal_state["incidents"][0]["last_advanced_tick"], 5)

    async def test_npc_planner_rule_config_controls_incident_payload_vocabulary(self):
        incident = {
            "id": "incident-1",
            "title": "Missing Ledger",
            "description": "The town ledger vanished from the archive.",
            "status": "active",
            "involved_character_ids": ["elder"],
            "location_id": "square",
        }
        causal_state = {"claims": [], "incidents": [incident]}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            default_memory_type="policy_memory",
            incident_progression_action="policy_incident_action",
            incident_progression_reason="policy_incident_reason",
            incident_progression_status="escalated",
            incident_progression_memory_tags_template=("policy", "{action_type}", "{incident_id}"),
            incident_payload_key="policy_incident_payload",
            incident_payload_reason_key="policy_reason",
            trace_actor_id_key="policy_actor",
            trace_tick_index_key="policy_tick",
            trace_status_key="policy_status",
            incident_progressions_key="policy_progressions",
            incident_last_advanced_by_key="policy_last_actor",
            incident_last_advanced_tick_key="policy_last_tick",
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=5,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertEqual(world_change["payload"]["action"], "policy_incident_action")
        self.assertEqual(world_change["payload"]["policy_reason"], "policy_incident_reason")
        self.assertEqual(world_change["payload"]["policy_incident_payload"]["id"], "incident-1")
        self.assertNotIn("reason", world_change["payload"])
        self.assertNotIn("incident", world_change["payload"])
        self.assertEqual(memory_effect["memory_type"], "policy_memory")
        self.assertEqual(memory_effect["tags"], ["policy", "policy_incident_action", "incident-1"])
        incident_trace = causal_state["incidents"][0]["policy_progressions"][0]
        self.assertEqual(incident_trace["policy_actor"], "elder")
        self.assertEqual(incident_trace["policy_tick"], 5)
        self.assertEqual(incident_trace["policy_status"], "escalated")
        self.assertEqual(causal_state["incidents"][0]["policy_last_actor"], "elder")
        self.assertEqual(causal_state["incidents"][0]["policy_last_tick"], 5)
        self.assertNotIn("progressions", causal_state["incidents"][0])
        self.assertNotIn("last_advanced_by", causal_state["incidents"][0])

    async def test_npc_planner_ignores_unrelated_incident_and_falls_back_to_goal_action(self):
        incident = {
            "id": "incident-1",
            "title": "Distant Fire",
            "description": "Smoke rises in a far district.",
            "status": "active",
            "involved_character_ids": ["guard"],
            "location_id": "market",
        }
        causal_state = {"claims": [], "incidents": [incident]}
        db = StubDB(goals=["investigate rumor"])
        world = StubWorld(db)
        world.locations["square"].connections = []

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=5,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        self.assertEqual(world_change["payload"]["action"], "npc_investigate_claim")
        self.assertNotIn("last_advanced_by", causal_state["incidents"][0])

    async def test_simulation_pipeline_persists_incident_progression_trace(self):
        incident = {
            "id": "incident-1",
            "title": "Missing Ledger",
            "description": "The town ledger vanished from the archive.",
            "status": "active",
            "involved_character_ids": ["elder"],
            "location_id": "square",
        }
        db = StubDB(goals=["patrol the square"], causal_state={"claims": [], "incidents": [incident]})
        world = StubWorld(db)

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(result.due_ticks, 1)
        self.assertEqual(db.character_locations["elder"], "square")
        stored_incident = db.session_metadata[CAUSAL_STATE_KEY]["incidents"][0]
        self.assertEqual(stored_incident["status"], "active")
        self.assertEqual(stored_incident["last_advanced_by"], "elder")
        self.assertEqual(stored_incident["progressions"][0]["tick_index"], 1)

    async def test_npc_planner_repays_due_help_debt_when_near_player(self):
        debt = {
            "id": "debt-1",
            "character_id": "elder",
            "character_name": "Elder",
            "created_turn": 1,
            "trigger_turn": 2,
            "status": "pending",
            "reason": "player repaired the archive door",
        }
        causal_state = {"turn_count": 3, "claims": [], "incidents": [], "help_debts": [debt]}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=6,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        self.assertFalse(any(effect["type"] == "update_character_location" for effect in effects))
        interaction = next(effect for effect in effects if effect["type"] == "process_interaction")
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertTrue(interaction["positive"])
        self.assertEqual(interaction["target_id"], "player1")
        self.assertEqual(world_change["payload"]["action"], "npc_repay_help")
        self.assertEqual(world_change["payload"]["outcome"], "repaid")
        self.assertEqual(memory_effect["importance"], 0.7)
        self.assertIn("help_debt", memory_effect["tags"])
        self.assertEqual(causal_state["help_debts"][0]["status"], "repaid")
        self.assertEqual(causal_state["help_debts"][0]["followups"][0]["status"], "repaid")

    async def test_npc_planner_moves_toward_player_for_due_help_debt(self):
        debt = {
            "id": "debt-1",
            "character_id": "elder",
            "character_name": "Elder",
            "created_turn": 1,
            "trigger_turn": 2,
            "status": "pending",
            "reason": "player repaired the archive door",
        }
        causal_state = {"turn_count": 3, "claims": [], "incidents": [], "help_debts": [debt]}
        db = StubDB(goals=["patrol the square"])
        db.characters[0].current_location_id = "market"
        db.character_locations["elder"] = "market"
        world = StubWorld(db)

        effects = await NPCPlanner().plan_tick(
            session_id="s1",
            tick_index=6,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        move_effect = next(effect for effect in effects if effect["type"] == "update_character_location")
        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        self.assertEqual(move_effect["target_location_id"], "square")
        self.assertEqual(move_effect["reason"], "help_debt_followup")
        self.assertEqual(world_change["payload"]["action"], "npc_approach_player")
        self.assertEqual(world_change["payload"]["outcome"], "approaching")
        self.assertEqual(causal_state["help_debts"][0]["status"], "pending")
        self.assertEqual(causal_state["help_debts"][0]["followups"][0]["status"], "approaching")

    async def test_npc_planner_rule_config_controls_help_debt_payload_vocabulary(self):
        debt = {
            "id": "debt-1",
            "character_id": "elder",
            "character_name": "Elder",
            "created_turn": 1,
            "trigger_turn": 2,
            "status": "pending",
            "reason": "player repaired the archive door",
        }
        causal_state = {"turn_count": 3, "claims": [], "incidents": [], "help_debts": [debt]}
        db = StubDB(goals=["patrol the square"])
        world = StubWorld(db)
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            default_memory_type="policy_memory",
            help_debt_followup_reason="policy_help_reason",
            help_debt_repayment_action="policy_repay_action",
            help_debt_repaid_outcome="settled",
            help_debt_memory_tags_template=("policy_debt", "{debt_id}"),
            help_debt_payload_key="policy_help_payload",
            help_debt_payload_reason_key="policy_reason",
            help_debt_payload_outcome_key="policy_outcome",
            trace_actor_id_key="policy_actor",
            trace_tick_index_key="policy_tick",
            trace_status_key="policy_status",
            help_debt_followups_key="policy_followups",
            help_debt_last_followed_up_by_key="policy_last_actor",
            help_debt_last_followed_up_tick_key="policy_last_tick",
            help_debt_repaid_tick_key="policy_repaid_tick",
        ))

        effects = await planner.plan_tick(
            session_id="s1",
            tick_index=6,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causality_state=causal_state,
        )

        world_change = next(effect for effect in effects if effect["type"] == "record_world_change")
        memory_effect = next(effect for effect in effects if effect["type"] == "store_memory")
        self.assertEqual(world_change["payload"]["action"], "policy_repay_action")
        self.assertEqual(world_change["payload"]["policy_reason"], "policy_help_reason")
        self.assertEqual(world_change["payload"]["policy_outcome"], "settled")
        self.assertEqual(world_change["payload"]["policy_help_payload"]["id"], "debt-1")
        self.assertNotIn("reason", world_change["payload"])
        self.assertNotIn("outcome", world_change["payload"])
        self.assertNotIn("help_debt", world_change["payload"])
        self.assertEqual(memory_effect["memory_type"], "policy_memory")
        self.assertEqual(memory_effect["tags"], ["policy_debt", "debt-1"])
        self.assertEqual(causal_state["help_debts"][0]["status"], "settled")
        debt_trace = causal_state["help_debts"][0]["policy_followups"][0]
        self.assertEqual(debt_trace["policy_actor"], "elder")
        self.assertEqual(debt_trace["policy_tick"], 6)
        self.assertEqual(debt_trace["policy_status"], "settled")
        self.assertEqual(causal_state["help_debts"][0]["policy_last_actor"], "elder")
        self.assertEqual(causal_state["help_debts"][0]["policy_last_tick"], 6)
        self.assertEqual(causal_state["help_debts"][0]["policy_repaid_tick"], 6)
        self.assertNotIn("followups", causal_state["help_debts"][0])
        self.assertNotIn("repaid_tick", causal_state["help_debts"][0])

    async def test_simulation_pipeline_persists_help_debt_repayment_trace(self):
        debt = {
            "id": "debt-1",
            "character_id": "elder",
            "character_name": "Elder",
            "created_turn": 1,
            "trigger_turn": 2,
            "status": "pending",
            "reason": "player repaired the archive door",
        }
        db = StubDB(
            goals=["patrol the square"],
            causal_state={"turn_count": 3, "claims": [], "incidents": [], "help_debts": [debt]},
        )
        world = StubWorld(db)
        characters = StubCharacters(db)

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=characters,
            event_log_service=StubEventLog(),
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(result.due_ticks, 1)
        self.assertEqual(characters.interactions[0]["source_id"], "elder")
        self.assertEqual(characters.interactions[0]["target_id"], "player1")
        stored_debt = db.session_metadata[CAUSAL_STATE_KEY]["help_debts"][0]
        self.assertEqual(stored_debt["status"], "repaid")
        self.assertEqual(stored_debt["repaid_tick"], 1)
        self.assertEqual(stored_debt["followups"][0]["status"], "repaid")

    async def test_advance_one_tick_commits_clock_npc_and_world_effects(self):
        db = StubDB()
        world = StubWorld(db)
        characters = StubCharacters(db)
        event_log = StubEventLog()

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=characters,
            event_log_service=event_log,
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(result.due_ticks, 1)
        self.assertEqual(world.advanced, [15])
        self.assertEqual(db.character_locations["elder"], "market")
        self.assertIn("Elder moves toward Market", db.saved_states[0]["last_action"])
        self.assertEqual(event_log.world_changes[0]["source"], "elder")
        self.assertEqual(db.session_metadata[SESSION_CLOCK_KEY]["tick_index"], 1)
        self.assertIn(CAUSAL_STATE_KEY, db.session_metadata)
        self.assertTrue(db.session_metadata[CAUSAL_STATE_KEY]["facts"])

    async def test_default_applier_commits_custom_npc_planner_contract_alongside_clock_effects(self):
        db = StubDB(goals=["assist player"])
        db.characters[0].current_location_id = "market"
        db.character_locations["elder"] = "market"
        world = StubWorld(db)
        characters = StubCharacters(db)
        event_log = StubEventLog()
        planner = NPCPlanner(rule_config=NPCPlannerRuleConfig(
            seek_player_keywords=("assist",),
            effect_type_key="effect",
            update_character_location_effect_type="relocate",
            update_character_location_character_id_key="actor",
            update_character_location_target_location_id_key="destination",
            update_character_location_reason_key="why",
            save_character_state_effect_type="state_save",
            save_character_state_character_id_key="actor",
            save_character_state_current_goals_key="goals",
            save_character_state_last_action_key="acted",
            store_memory_effect_type="remember",
            store_memory_character_id_key="actor",
            store_memory_content_key="text",
            store_memory_type_key="kind",
            store_memory_importance_key="rank",
            store_memory_emotional_intensity_key="charge",
            store_memory_related_character_ids_key="links",
            store_memory_location_id_key="place",
            store_memory_tags_key="labels",
            record_world_change_effect_type="world_note",
            record_world_change_description_key="summary",
            record_world_change_source_key="origin",
            record_world_change_payload_key="data",
            payload_kind_key="event_kind",
            payload_action_key="event_action",
            payload_tick_index_key="tick",
            payload_world_time_key="time",
            payload_goal_key="objective",
            payload_location_id_key="place",
            payload_causality_key="causal",
            payload_active_claims_key="claims",
            payload_active_incidents_key="incidents",
            autonomous_event_kind="policy_npc_event",
            default_memory_type="policy_memory",
            default_memory_tags_template=("policy", "{action_type}"),
            move_reason="policy_move",
        ))

        result = await SimulationPipeline(npc_planner=planner).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=characters,
            event_log_service=event_log,
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(result.due_ticks, 1)
        self.assertEqual(world.advanced, [15])
        self.assertEqual(db.character_locations["elder"], "square")
        self.assertEqual(db.saved_states[0]["character_id"], "elder")
        self.assertIn("Elder moves toward Town Square", db.saved_states[0]["last_action"])
        self.assertEqual(characters.memory_service.stored[0]["memory_type"], "policy_memory")
        self.assertEqual(characters.memory_service.stored[0]["location_id"], "square")
        self.assertEqual(characters.memory_service.stored[0]["tags"], ["policy", "npc_move"])
        self.assertEqual(event_log.world_changes[0]["source"], "elder")
        self.assertEqual(event_log.world_changes[0]["payload"]["event_kind"], "policy_npc_event")
        self.assertNotIn("kind", event_log.world_changes[0]["payload"])

        committed_types = [effect.get("type") for effect in result.committed_effects if "type" in effect]
        committed_npc_effects = [effect["effect"] for effect in result.committed_effects if "effect" in effect]
        self.assertIn("advance_world_time", committed_types)
        self.assertIn("update_session_metadata", committed_types)
        self.assertEqual(committed_npc_effects, ["relocate", "state_save", "remember", "world_note"])

        fact = db.session_metadata[CAUSAL_STATE_KEY]["facts"][0]
        self.assertEqual(fact["source"], "elder")
        self.assertEqual(fact["location_id"], "square")
        self.assertEqual(fact["metadata"], {"kind": "policy_npc_event"})

    async def test_simulation_pipeline_policy_controls_clock_tick_payloads(self):
        db = StubDB()
        db.characters = []
        world = StubWorld(db)
        policy = SimulationPipelinePolicy(
            clock_fact_source="policy_clock_fact",
            clock_world_change_source="policy_clock_event",
            clock_world_change_kind="policy_tick",
            clock_description_template="tick {tick_index} via {trigger} at {world_time}",
            advance_world_time_effect_type="clock_advance",
            advance_world_time_minutes_key="advance_by",
            advance_world_time_trigger_key="reason",
            advance_world_time_tick_index_key="tick",
            world_change_effect_type="world_note",
            world_change_description_key="summary",
            world_change_source_key="origin",
            world_change_payload_key="data",
            clock_fact_trigger_metadata_key="reason",
            clock_world_change_payload_kind_key="event_kind",
            clock_world_change_payload_tick_index_key="tick",
            clock_world_change_payload_trigger_key="reason",
            clock_world_change_payload_world_time_key="time",
        )

        result = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=policy,
        ).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
            trigger="policy-trigger",
            commit=False,
        )

        advance_effect = next(effect for effect in result.effects if effect["type"] == "clock_advance")
        world_change = next(effect for effect in result.effects if effect["type"] == "world_note")
        metadata_effect = next(
            effect
            for effect in result.effects
            if effect["type"] == "update_session_metadata" and CAUSAL_STATE_KEY in effect["updates"]
        )
        fact = metadata_effect["updates"][CAUSAL_STATE_KEY]["facts"][0]
        self.assertEqual(advance_effect["advance_by"], 15)
        self.assertEqual(advance_effect["reason"], "policy-trigger")
        self.assertEqual(advance_effect["tick"], 1)
        self.assertEqual(world_change["summary"], "tick 1 via policy-trigger at Day 1, 08:15 (Morning)")
        self.assertEqual(world_change["origin"], "policy_clock_event")
        self.assertEqual(world_change["data"]["event_kind"], "policy_tick")
        self.assertEqual(world_change["data"]["tick"], 1)
        self.assertEqual(world_change["data"]["reason"], "policy-trigger")
        self.assertIn("day", world_change["data"]["time"])
        self.assertEqual(fact["content"], "tick 1 via policy-trigger at Day 1, 08:15 (Morning)")
        self.assertEqual(fact["source"], "policy_clock_fact")
        self.assertEqual(fact["metadata"], {"reason": "policy-trigger"})

    async def test_simulation_pipeline_default_applier_uses_policy_effect_contract(self):
        db = StubDB()
        db.characters = []
        world = StubWorld(db)
        event_log = StubEventLog()
        clock_policy = SessionClockPolicy(
            effect_type_key="effect",
            metadata_key="clock_state",
            metadata_effect_type="metadata_patch",
            metadata_updates_key="patch",
            world_time_key="time",
            tick_index_key="tick",
        )
        policy = SimulationPipelinePolicy(
            effect_type_key="effect",
            session_clock_policy=clock_policy,
            advance_world_time_effect_type="clock_advance",
            advance_world_time_minutes_key="advance_by",
            advance_world_time_tick_index_key="tick",
            world_change_effect_type="world_note",
            world_change_description_key="summary",
            world_change_source_key="origin",
            world_change_payload_key="data",
        )

        result = await SimulationPipeline(pipeline_policy=policy).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=event_log,
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(world.advanced, [15])
        self.assertEqual(db.session_metadata["clock_state"]["tick"], 1)
        self.assertIn("time", db.session_metadata["clock_state"])
        self.assertNotIn(SESSION_CLOCK_KEY, db.session_metadata)
        self.assertEqual(event_log.world_changes[0]["source"], "simulation_clock")
        self.assertEqual(
            [effect["effect"] for effect in result.committed_effects],
            ["clock_advance", "world_note", "metadata_patch"],
        )
        self.assertFalse(any("type" in effect for effect in result.committed_effects))

    async def test_simulation_pipeline_policy_controls_npc_fact_metadata(self):
        db = StubDB()
        world = StubWorld(db)
        policy = SimulationPipelinePolicy(
            npc_fact_source_fallback="policy_simulation",
            fact_payload_kind_key="action",
            fact_metadata_kind_key="event_action",
        )

        result = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=policy,
            npc_planner=NPCPlanner(rule_config=NPCPlannerRuleConfig(move_reason="policy_move")),
        ).advance_one_tick(
            session_id="s1",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
            wall_clock_now=datetime(2026, 1, 1, tzinfo=timezone.utc),
            commit=False,
        )

        metadata_effect = next(
            effect
            for effect in result.effects
            if effect["type"] == "update_session_metadata" and CAUSAL_STATE_KEY in effect["updates"]
        )
        fact = metadata_effect["updates"][CAUSAL_STATE_KEY]["facts"][0]
        self.assertEqual(fact["source"], "elder")
        self.assertEqual(fact["metadata"], {"event_action": "npc_move"})

        npc_effects_without_source = [
            {
                "type": "world_note",
                "summary": "source missing",
                "data": {"action": "custom_action", "place": "market"},
            }
        ]
        causal_state = {}

        async def source_missing_strategy(context):
            return npc_effects_without_source

        direct_policy = SimulationPipelinePolicy(
            npc_fact_source_fallback="policy_simulation",
            world_change_effect_type="world_note",
            world_change_description_key="summary",
            world_change_payload_key="data",
            fact_payload_kind_key="action",
            fact_metadata_kind_key="event_action",
            npc_fact_location_id_key="place",
        )

        direct_effects = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=direct_policy,
            npc_planner=NPCPlanner(strategies=[source_missing_strategy]),
        )._tick_effects(
            session_id="s1",
            tick_index=2,
            trigger="manual",
            world_minutes=15,
            world_time=world.time.model_dump(),
            world_service=world,
            character_service=StubCharacters(db),
            causal_state=causal_state,
        )
        custom_effect = next(effect for effect in direct_effects if "data" in effect)
        self.assertEqual(custom_effect["data"]["action"], "custom_action")
        self.assertEqual(causal_state["facts"][0]["source"], "policy_simulation")
        self.assertEqual(causal_state["facts"][0]["location_id"], "market")
        self.assertEqual(causal_state["facts"][0]["metadata"], {"event_action": "custom_action"})

    async def test_advance_due_ticks_catches_up_from_stale_clock_with_limit(self):
        db = StubDB()
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        db.session_metadata[SESSION_CLOCK_KEY] = {
            "session_id": "s1",
            "tick_index": 5,
            "last_simulated_at": (now - timedelta(seconds=100)).isoformat(),
            "tick_interval_seconds": 25,
            "world_minutes_per_tick": 15,
            "max_catchup_ticks": 2,
        }
        world = StubWorld(db)

        result = await SimulationPipeline(effect_applier=EffectApplier()).advance_due_ticks(
            session_id="s1",
            wall_clock_now=now,
            trigger="heartbeat",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
        )

        self.assertEqual(result.due_ticks, 2)
        self.assertEqual(world.advanced, [15, 15])
        self.assertEqual(db.session_metadata[SESSION_CLOCK_KEY]["tick_index"], 7)

    async def test_simulation_pipeline_policy_controls_session_clock_metadata_contract(self):
        db = StubDB()
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        clock_policy = SessionClockPolicy(
            metadata_key="clock_state",
            session_id_key="sid",
            world_time_key="time",
            tick_index_key="tick",
            last_simulated_at_key="seen_at",
            tick_interval_seconds_key="interval",
            world_minutes_per_tick_key="minutes",
            max_catchup_ticks_key="catchup",
        )
        db.session_metadata["clock_state"] = {
            "sid": "s1",
            "tick": 2,
            "seen_at": (now - timedelta(seconds=60)).isoformat(),
            "interval": 20,
            "minutes": 10,
            "catchup": 2,
        }
        world = StubWorld(db)

        result = await SimulationPipeline(
            effect_applier=EffectApplier(),
            pipeline_policy=SimulationPipelinePolicy(session_clock_policy=clock_policy),
        ).advance_due_ticks(
            session_id="s1",
            wall_clock_now=now,
            trigger="heartbeat",
            world_service=world,
            character_service=StubCharacters(db),
            event_log_service=StubEventLog(),
        )

        self.assertEqual(result.due_ticks, 2)
        self.assertEqual(db.session_metadata["clock_state"]["tick"], 4)
        self.assertEqual(db.session_metadata["clock_state"]["minutes"], 10)
        self.assertIn("time", db.session_metadata["clock_state"])
        self.assertNotIn(SESSION_CLOCK_KEY, db.session_metadata)

    async def test_turn_pipeline_advances_simulation_before_player_processor(self):
        calls = []

        class StubSimulation:
            effect_applier = None

            async def advance_due_ticks(self, **kwargs):
                calls.append("simulation")
                return SimulationResult(
                    session_id=kwargs["session_id"],
                    trigger=kwargs["trigger"],
                    committed_effects=[{"type": "record_world_change", "description": "tick"}],
                )

        class StubWorldTurn:
            async def analyze_turn(self, **kwargs):
                return WorldTurnUpdate()

        async def fake_process(_input_text, _context):
            calls.append("agent")
            return GameAgentResult(response="done", thought="", tools_used=[])

        context = SimpleNamespace(
            session_id="s1",
            player_id="p1",
            intent=None,
            game_mode_plan=None,
            pending_state_effects=[],
        )

        result = await TurnPipeline(
            simulation_pipeline=StubSimulation(),
            world_turn_service=StubWorldTurn(),
        ).run(
            input_text="observe",
            context=context,
            world_service=object(),
            character_service=SimpleNamespace(db=None),
            event_log_service=None,
            process_func=fake_process,
        )

        self.assertEqual(calls, ["simulation", "agent"])
        self.assertEqual(result.committed_effects[0]["description"], "tick")


if __name__ == "__main__":
    unittest.main()
