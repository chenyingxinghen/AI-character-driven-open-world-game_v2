import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.effects import EffectApplier, EffectApplyContract, EffectApplyPolicy


class EffectsPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_effect_policy_controls_event_log_defaults(self):
        class DB:
            def __init__(self):
                self.metadata_updates = []

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        class EventLog:
            def __init__(self):
                self.player_actions = []
                self.npc_responses = []
                self.world_changes = []

            def record_player_action(self, **kwargs):
                self.player_actions.append(kwargs)

            def record_npc_response(self, **kwargs):
                self.npc_responses.append(kwargs)

            def record_world_change(self, **kwargs):
                self.world_changes.append(kwargs)
                return {"description": kwargs["description"]}

        db = DB()
        event_log = EventLog()
        policy = EffectApplyPolicy(
            default_player_id="hero",
            default_input_text="wait",
            default_response_text="No one answers.",
            default_thought="policy thought",
            default_tool_stats={"source": "policy"},
            default_world_change_description="A quiet shift passes.",
            default_world_change_source="ambient",
            default_world_change_payload={"kind": "ambient_shift"},
            default_session_metadata_updates={"mood": "quiet"},
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {"type": "record_player_action"},
                {"type": "record_npc_response"},
                {"type": "record_world_change"},
                {"type": "update_session_metadata"},
            ],
            world_service=SimpleNamespace(db=db),
            character_service=SimpleNamespace(db=db),
            event_log_service=event_log,
        )

        self.assertEqual(event_log.player_actions[0]["player_id"], "hero")
        self.assertEqual(event_log.player_actions[0]["input_text"], "wait")
        self.assertEqual(event_log.npc_responses[0]["response"], "No one answers.")
        self.assertEqual(event_log.npc_responses[0]["thought"], "policy thought")
        self.assertEqual(event_log.npc_responses[0]["tool_stats"], {"source": "policy"})
        self.assertEqual(event_log.world_changes[0]["description"], "A quiet shift passes.")
        self.assertEqual(event_log.world_changes[0]["source"], "ambient")
        self.assertEqual(event_log.world_changes[0]["payload"], {"kind": "ambient_shift"})
        self.assertEqual(db.metadata_updates, [("s1", {"mood": "quiet"})])
        self.assertEqual([effect["type"] for effect in applied], [
            "record_player_action",
            "record_npc_response",
            "record_world_change",
            "update_session_metadata",
        ])

    async def test_effect_policy_controls_mode_update_contract(self):
        class ModeService:
            def __init__(self):
                self.apply_calls = []

            def apply_turn_result(self, **kwargs):
                self.apply_calls.append(kwargs)
                return {"mode": "persisted"}

        mode_service = ModeService()
        db = object()
        event_log = object()
        policy = EffectApplyPolicy(
            mode_update_effect_type="policy_mode_update",
            mode_update_game_mode_service_key="mode_service",
            mode_update_db_key="database",
            mode_update_plan_key="mode_plan",
            mode_update_intent_key="turn_intent",
            mode_update_input_text_key="resolved_input",
            mode_update_director_service_key="director",
            mode_update_result_key="update",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "policy_mode_update",
                    "mode_service": mode_service,
                    "database": db,
                    "mode_plan": "plan",
                    "turn_intent": "intent",
                    "resolved_input": "look",
                    "director": "director-service",
                },
            ],
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
            event_log_service=event_log,
        )

        self.assertEqual(mode_service.apply_calls, [{
            "plan": "plan",
            "intent": "intent",
            "input_text": "look",
            "session_id": "s1",
            "director_service": "director-service",
            "db": db,
            "event_log_service": event_log,
            "persist": True,
        }])
        self.assertEqual(applied[0]["update"], {"mode": "persisted"})
        self.assertNotIn("mode_update", applied[0])

    async def test_effect_policy_controls_committed_effect_payload_keys(self):
        class EventLog:
            def __init__(self):
                self.player_actions = []
                self.npc_responses = []
                self.action_world_effects = []
                self.world_changes = []

            def record_player_action(self, **kwargs):
                self.player_actions.append(kwargs)

            def record_npc_response(self, **kwargs):
                self.npc_responses.append(kwargs)

            def record_action_world_effect(self, **kwargs):
                self.action_world_effects.append(kwargs)
                return {"kind": "action_world"}

            def record_world_change(self, **kwargs):
                self.world_changes.append(kwargs)
                return {"kind": "world_change"}

        event_log = EventLog()
        policy = EffectApplyPolicy(
            record_player_action_effect_type="player_record",
            record_player_action_player_id_key="player",
            record_player_action_input_text_key="command",
            record_player_action_intent_key="intent_payload",
            record_player_action_game_mode_plan_key="mode_payload",
            record_npc_response_effect_type="npc_record",
            record_npc_response_response_key="body",
            record_npc_response_thought_key="private",
            record_npc_response_mode_update_key="mode",
            record_npc_response_tool_stats_key="stats",
            record_npc_response_action_plan_key="plan",
            record_npc_response_game_action_result_key="result",
            record_action_world_effect_type="action_world",
            record_action_world_game_action_result_key="action_result",
            record_world_change_effect_type="world_change",
            record_world_change_description_key="summary",
            record_world_change_source_key="origin",
            record_world_change_payload_key="data",
            recorded_event_key="event",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "player_record",
                    "player": "hero",
                    "command": "look",
                    "intent_payload": "inspect",
                    "mode_payload": "guided",
                },
                {
                    "type": "npc_record",
                    "body": "The square is quiet.",
                    "private": "hidden",
                    "mode": "mode-update",
                    "stats": {"calls": 1},
                    "plan": {"intent": "inspect"},
                    "result": {"action": "observe"},
                },
                {
                    "type": "action_world",
                    "action_result": {"action": "observe"},
                },
                {
                    "type": "world_change",
                    "summary": "A bell rings.",
                    "origin": "director",
                    "data": {"kind": "director_event"},
                },
            ],
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
            event_log_service=event_log,
        )

        self.assertEqual(event_log.player_actions, [{
            "session_id": "s1",
            "player_id": "hero",
            "input_text": "look",
            "intent": "inspect",
            "game_mode_plan": "guided",
        }])
        self.assertEqual(event_log.npc_responses, [{
            "session_id": "s1",
            "response": "The square is quiet.",
            "thought": "hidden",
            "mode_update": "mode-update",
            "tool_stats": {"calls": 1},
            "action_plan": {"intent": "inspect"},
            "game_action_result": {"action": "observe"},
        }])
        self.assertEqual(event_log.action_world_effects, [{
            "session_id": "s1",
            "game_action_result": {"action": "observe"},
        }])
        self.assertEqual(event_log.world_changes, [{
            "session_id": "s1",
            "description": "A bell rings.",
            "source": "director",
            "payload": {"kind": "director_event"},
        }])
        self.assertEqual(applied[2]["event"], {"kind": "action_world"})
        self.assertEqual(applied[3]["event"], {"kind": "world_change"})
        self.assertNotIn("recorded_event", applied[2])

    async def test_effect_policy_controls_intervention_and_metadata_contracts(self):
        class DB:
            def __init__(self):
                self.saved_interventions = []
                self.metadata_updates = []

            def save_intervention(self, **kwargs):
                self.saved_interventions.append(kwargs)
                return SimpleNamespace(id="saved-policy-intervention")

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        db = DB()
        policy = EffectApplyPolicy(
            save_director_intervention_effect_type="persist_intervention",
            director_intervention_payload_key="payload",
            director_intervention_service_key="director",
            director_intervention_type_key="kind",
            director_intervention_content_key="body",
            director_intervention_effectiveness_key="score",
            director_intervention_reason_key="because",
            director_intervention_effect_reason_key="outer_reason",
            director_intervention_result_id_key="saved_id",
            update_session_metadata_effect_type="metadata_patch",
            session_metadata_db_key="database",
            session_metadata_updates_key="patch",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "persist_intervention",
                    "director": SimpleNamespace(db=db),
                    "payload": {
                        "kind": "pacing",
                        "body": "A bell changes the pace.",
                        "score": 0.9,
                        "because": "intervention reason",
                    },
                    "outer_reason": "effect reason",
                },
                {
                    "type": "metadata_patch",
                    "database": db,
                    "patch": {"mood": "tense"},
                },
            ],
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
        )

        self.assertEqual(db.saved_interventions, [{
            "session_id": "s1",
            "intervention_type": "pacing",
            "content": "A bell changes the pace.",
            "effectiveness": 0.9,
            "reason": "effect reason",
        }])
        self.assertEqual(db.metadata_updates, [("s1", {"mood": "tense"})])
        self.assertEqual(applied[0]["saved_id"], "saved-policy-intervention")
        self.assertNotIn("intervention_id", applied[0])

    async def test_effect_policy_controls_dispatch_key(self):
        class DB:
            def __init__(self):
                self.metadata_updates = []

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        db = DB()
        policy = EffectApplyPolicy(
            effect_type_key="effect",
            update_session_metadata_effect_type="metadata_patch",
            session_metadata_db_key="database",
            session_metadata_updates_key="patch",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "effect": "metadata_patch",
                    "database": db,
                    "patch": {"clock": {"tick": 3}},
                },
                {
                    "type": "metadata_patch",
                    "database": db,
                    "patch": {"ignored": True},
                },
            ],
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
        )

        self.assertEqual(db.metadata_updates, [("s1", {"clock": {"tick": 3}})])
        self.assertEqual(applied[0]["effect"], "metadata_patch")
        self.assertNotIn("type", applied[0])

    async def test_effect_policy_supports_extra_contract_dispatch_and_field_keys(self):
        class EventLog:
            def __init__(self):
                self.world_changes = []

            def record_world_change(self, **kwargs):
                self.world_changes.append(kwargs)
                return {"description": kwargs["description"]}

        event_log = EventLog()
        policy = EffectApplyPolicy(extra_effect_contracts=(
            EffectApplyContract(
                effect_type_key="effect",
                effect_type="world_note",
                handler_effect_type="record_world_change",
                field_keys={
                    "description": "summary",
                    "source": "origin",
                    "payload": "data",
                },
            ),
        ))

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "record_world_change",
                    "description": "Default contract change.",
                    "source": "clock",
                    "payload": {"kind": "clock"},
                },
                {
                    "effect": "world_note",
                    "summary": "NPC contract change.",
                    "origin": "elder",
                    "data": {"event_kind": "npc_action"},
                },
            ],
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
            event_log_service=event_log,
        )

        self.assertEqual(event_log.world_changes, [
            {
                "session_id": "s1",
                "description": "Default contract change.",
                "source": "clock",
                "payload": {"kind": "clock"},
            },
            {
                "session_id": "s1",
                "description": "NPC contract change.",
                "source": "elder",
                "payload": {"event_kind": "npc_action"},
            },
        ])
        self.assertEqual(applied[0]["type"], "record_world_change")
        self.assertEqual(applied[1]["effect"], "world_note")

    async def test_effect_policy_controls_advance_time_contract(self):
        class World:
            def __init__(self):
                self.advanced = []

            def advance_time(self, session_id, minutes):
                self.advanced.append((session_id, minutes))
                return [
                    SimpleNamespace(title="The bell rings.", weight=2),
                ]

        class EventLog:
            def __init__(self):
                self.world_changes = []

            def record_world_change(self, **kwargs):
                self.world_changes.append(kwargs)
                return {"description": kwargs["description"]}

        world = World()
        event_log = EventLog()
        policy = EffectApplyPolicy(
            default_advance_minutes=3,
            simulation_clock_source="policy_clock",
            world_time_triggered_event_kind="policy_time_event",
            advance_world_time_effect_type="clock_tick",
            advance_time_minutes_key="advance_by",
            advance_time_tick_index_key="tick",
            advance_time_triggered_events_key="raw_events",
            advance_time_recorded_events_key="persisted_events",
            advance_time_payload_kind_key="event_kind",
            advance_time_payload_world_event_key="event_payload",
            advance_time_payload_tick_index_key="tick_no",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "clock_tick",
                    "advance_by": 9,
                    "tick": 4,
                },
            ],
            world_service=world,
            character_service=SimpleNamespace(),
            event_log_service=event_log,
        )

        self.assertEqual(world.advanced, [("s1", 9)])
        self.assertEqual(event_log.world_changes, [{
            "session_id": "s1",
            "description": "The bell rings.",
            "source": "policy_clock",
            "payload": {
                "event_kind": "policy_time_event",
                "event_payload": {"title": "The bell rings.", "weight": 2},
                "tick_no": 4,
            },
        }])
        self.assertEqual(applied[0]["raw_events"], [{"title": "The bell rings.", "weight": 2}])
        self.assertEqual(applied[0]["persisted_events"], [{"description": "The bell rings."}])
        self.assertNotIn("triggered_events", applied[0])
        self.assertNotIn("recorded_events", applied[0])

    async def test_effect_policy_controls_intervention_and_time_defaults(self):
        class DB:
            def __init__(self):
                self.saved_interventions = []

            def save_intervention(self, **kwargs):
                self.saved_interventions.append(kwargs)
                return SimpleNamespace(id="intervention-1")

        class World:
            def __init__(self, db):
                self.db = db
                self.advanced = []

            def advance_time(self, session_id, minutes):
                self.advanced.append((session_id, minutes))
                return [SimpleNamespace(title="The bell rings.")]

        class EventLog:
            def __init__(self):
                self.world_changes = []

            def record_world_change(self, **kwargs):
                self.world_changes.append(kwargs)
                return {"description": kwargs["description"]}

        db = DB()
        world = World(db)
        event_log = EventLog()
        policy = EffectApplyPolicy(
            default_intervention_type="pacing",
            default_intervention_content="A distant bell changes the pace.",
            default_intervention_effectiveness=0.8,
            default_intervention_reason="policy pacing",
            default_advance_minutes=12,
            simulation_clock_source="policy_clock",
            world_time_triggered_event_kind="policy_time_event",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {"type": "save_director_intervention"},
                {"type": "advance_world_time", "tick_index": 3},
            ],
            world_service=world,
            character_service=SimpleNamespace(),
            event_log_service=event_log,
        )

        self.assertEqual(db.saved_interventions[0]["intervention_type"], "pacing")
        self.assertEqual(db.saved_interventions[0]["content"], "A distant bell changes the pace.")
        self.assertEqual(db.saved_interventions[0]["effectiveness"], 0.8)
        self.assertEqual(db.saved_interventions[0]["reason"], "policy pacing")
        self.assertEqual(world.advanced, [("s1", 12)])
        self.assertEqual(event_log.world_changes[0]["source"], "policy_clock")
        self.assertEqual(event_log.world_changes[0]["payload"]["kind"], "policy_time_event")
        self.assertEqual(event_log.world_changes[0]["payload"]["tick_index"], 3)
        self.assertEqual(applied[0]["intervention_id"], "intervention-1")

    async def test_effect_policy_controls_character_and_location_defaults(self):
        class Characters:
            def __init__(self):
                self.generated_characters = []

            async def generate_character(self, **kwargs):
                self.generated_characters.append(kwargs)
                return SimpleNamespace(id="created-character")

        class World:
            def __init__(self):
                self.generated_locations = []

            async def generate_location(self, session_id, location_id):
                self.generated_locations.append((session_id, location_id))
                return SimpleNamespace(id=location_id)

        characters = Characters()
        world = World()
        policy = EffectApplyPolicy(
            default_player_id="hero",
            default_character_name="Mysterious Stranger",
            default_character_archetype="scout",
            default_character_context="policy context",
            default_establish_relationships=False,
            default_location_name="policy_location",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {"type": "create_character"},
                {"type": "create_location"},
            ],
            world_service=world,
            character_service=characters,
        )

        self.assertEqual(characters.generated_characters[0]["name"], "Mysterious Stranger")
        self.assertEqual(characters.generated_characters[0]["archetype"], "scout")
        self.assertEqual(characters.generated_characters[0]["player_id"], "hero")
        self.assertEqual(characters.generated_characters[0]["context"], "policy context")
        self.assertFalse(characters.generated_characters[0]["establish_relationships"])
        self.assertEqual(world.generated_locations, [("s1", "policy_location")])
        self.assertEqual(applied[0]["character_id"], "created-character")
        self.assertEqual(applied[1]["target_location_id"], "policy_location")

    async def test_effect_policy_controls_movement_and_creation_contracts(self):
        class DB:
            def __init__(self):
                self.location_updates = []

            def update_character_location(self, character_id, session_id, target_location_id):
                self.location_updates.append((character_id, session_id, target_location_id))

        class Characters:
            def __init__(self):
                self.db = DB()
                self.generated_characters = []

            async def generate_character(
                self,
                name,
                archetype,
                session_id,
                player_id,
                location_id,
                context,
                establish_relationships,
                character_id=None,
            ):
                self.generated_characters.append({
                    "name": name,
                    "archetype": archetype,
                    "session_id": session_id,
                    "player_id": player_id,
                    "location_id": location_id,
                    "context": context,
                    "establish_relationships": establish_relationships,
                    "character_id": character_id,
                })
                return SimpleNamespace(id="created-policy-character")

        class World:
            def __init__(self):
                self.moves = []
                self.generated_locations = []

            def move_player(self, session_id, target_location_id):
                self.moves.append((session_id, target_location_id))

            async def generate_location(self, session_id, location_id):
                self.generated_locations.append((session_id, location_id))
                return SimpleNamespace(id=f"{location_id}-created")

        characters = Characters()
        world = World()
        policy = EffectApplyPolicy(
            move_player_effect_type="move",
            move_player_target_location_id_key="destination",
            update_character_location_effect_type="relocate_character",
            update_character_location_character_id_key="cid",
            update_character_location_target_location_id_key="destination",
            create_character_effect_type="spawn_character",
            create_character_name_key="label",
            create_character_archetype_key="role",
            create_character_player_id_key="owner",
            create_character_location_id_key="where",
            create_character_context_key="flavor",
            create_character_establish_relationships_key="link",
            create_character_target_character_id_key="requested_id",
            create_character_result_id_key="created_id",
            create_location_effect_type="spawn_location",
            create_location_name_key="label",
            create_location_target_location_id_key="destination",
            create_location_result_location_id_key="location_id",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {"type": "move", "destination": "market"},
                {"type": "relocate_character", "cid": "guide", "destination": "market"},
                {
                    "type": "spawn_character",
                    "label": "Mira",
                    "role": "scout",
                    "owner": "hero",
                    "where": "market",
                    "flavor": "knows the rooftops",
                    "link": False,
                    "requested_id": "mira_requested",
                },
                {"type": "spawn_location", "destination": "clock_tower", "label": "Clock Tower"},
            ],
            world_service=world,
            character_service=characters,
        )

        self.assertEqual(world.moves, [("s1", "market")])
        self.assertEqual(characters.db.location_updates, [("guide", "s1", "market")])
        self.assertEqual(characters.generated_characters, [{
            "name": "Mira",
            "archetype": "scout",
            "session_id": "s1",
            "player_id": "hero",
            "location_id": "market",
            "context": "knows the rooftops",
            "establish_relationships": False,
            "character_id": "mira_requested",
        }])
        self.assertEqual(world.generated_locations, [("s1", "clock_tower")])
        self.assertEqual(applied[2]["created_id"], "created-policy-character")
        self.assertEqual(applied[3]["location_id"], "clock_tower-created")
        self.assertNotIn("character_id", applied[2])
        self.assertNotIn("target_location_id", applied[3])

    async def test_effect_policy_controls_interaction_memory_and_state_defaults(self):
        class Memory:
            def __init__(self):
                self.stored = []

            def store_memory(self, **kwargs):
                self.stored.append(kwargs)

        class DB:
            def __init__(self):
                self.saved_states = []

            def save_character_state(self, **kwargs):
                self.saved_states.append(kwargs)

        class Characters:
            def __init__(self):
                self.db = DB()
                self.memory_service = Memory()
                self.interactions = []

            def process_interaction(self, **kwargs):
                self.interactions.append(kwargs)

            def get_character_state(self, character_id, session_id):
                return None

        characters = Characters()
        policy = EffectApplyPolicy(
            default_interaction_positive=False,
            default_interaction_description="policy interaction",
            default_interaction_intensity=0.45,
            default_memory_content="policy memory",
            default_memory_type="semantic",
            default_memory_importance=0.9,
            default_memory_emotional_intensity=0.7,
            default_character_goals=["watch the gate"],
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {"type": "process_interaction", "source_id": "npc-a", "target_id": "npc-b"},
                {"type": "store_memory", "character_id": "npc-a"},
                {"type": "save_character_state", "character_id": "npc-a"},
            ],
            world_service=SimpleNamespace(),
            character_service=characters,
        )

        self.assertEqual(characters.interactions[0]["positive"], False)
        self.assertEqual(characters.interactions[0]["description"], "policy interaction")
        self.assertEqual(characters.interactions[0]["intensity"], 0.45)
        self.assertEqual(characters.memory_service.stored[0]["content"], "policy memory")
        self.assertEqual(characters.memory_service.stored[0]["memory_type"], "semantic")
        self.assertEqual(characters.memory_service.stored[0]["importance"], 0.9)
        self.assertEqual(characters.memory_service.stored[0]["emotional_intensity"], 0.7)
        self.assertEqual(characters.db.saved_states[0]["current_goals"], ["watch the gate"])
        self.assertEqual([effect["type"] for effect in applied], [
            "process_interaction",
            "store_memory",
            "save_character_state",
        ])

    async def test_effect_policy_controls_interaction_memory_and_state_contracts(self):
        class Memory:
            def __init__(self):
                self.stored = []

            def store_memory(self, **kwargs):
                self.stored.append(kwargs)

        class DB:
            def __init__(self):
                self.saved_states = []

            def save_character_state(self, **kwargs):
                self.saved_states.append(kwargs)

        class Characters:
            def __init__(self):
                self.db = DB()
                self.memory_service = Memory()
                self.interactions = []

            def process_interaction(self, **kwargs):
                self.interactions.append(kwargs)

            def get_character_state(self, character_id, session_id):
                return None

        characters = Characters()
        policy = EffectApplyPolicy(
            process_interaction_effect_type="relate",
            interaction_source_id_key="from",
            interaction_target_id_key="to",
            interaction_positive_key="is_good",
            interaction_description_key="note",
            interaction_intensity_key="weight",
            store_memory_effect_type="remember",
            store_memory_character_id_key="who",
            store_memory_content_key="text",
            store_memory_type_key="kind",
            store_memory_importance_key="rank",
            store_memory_emotional_intensity_key="charge",
            store_memory_related_character_ids_key="links",
            store_memory_location_id_key="place",
            store_memory_tags_key="labels",
            save_character_state_effect_type="persist_state",
            save_character_state_character_id_key="who",
            save_character_state_emotional_state_key="mood",
            save_character_state_current_goals_key="goals",
            save_character_state_last_action_key="acted",
            save_character_state_last_spoken_key="said",
        )

        applied = await EffectApplier(policy=policy).apply(
            session_id="s1",
            effects=[
                {
                    "type": "relate",
                    "from": "npc-a",
                    "to": "npc-b",
                    "is_good": False,
                    "note": "argued at the gate",
                    "weight": 0.8,
                },
                {
                    "type": "remember",
                    "who": "npc-a",
                    "text": "saw the signal",
                    "kind": "semantic",
                    "rank": 0.75,
                    "charge": 0.5,
                    "links": ["npc-b"],
                    "place": "tower",
                    "labels": ["signal"],
                },
                {
                    "type": "persist_state",
                    "who": "npc-a",
                    "mood": {"fear": 0.4},
                    "goals": ["hide"],
                    "acted": "ran",
                    "said": "go",
                },
            ],
            world_service=SimpleNamespace(),
            character_service=characters,
        )

        self.assertEqual(characters.interactions, [{
            "source_id": "npc-a",
            "target_id": "npc-b",
            "session_id": "s1",
            "positive": False,
            "description": "argued at the gate",
            "intensity": 0.8,
        }])
        self.assertEqual(characters.memory_service.stored, [{
            "character_id": "npc-a",
            "session_id": "s1",
            "content": "saw the signal",
            "memory_type": "semantic",
            "importance": 0.75,
            "emotional_intensity": 0.5,
            "related_character_ids": ["npc-b"],
            "location_id": "tower",
            "tags": ["signal"],
        }])
        self.assertEqual(characters.db.saved_states, [{
            "character_id": "npc-a",
            "session_id": "s1",
            "emotional_state": {"fear": 0.4},
            "current_goals": ["hide"],
            "last_action": "ran",
            "last_spoken": "go",
        }])
        self.assertEqual([effect["type"] for effect in applied], [
            "relate",
            "remember",
            "persist_state",
        ])


if __name__ == "__main__":
    unittest.main()
