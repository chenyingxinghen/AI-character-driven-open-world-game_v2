import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.agent.core import GameAgentResult
from app.services.turn_pipeline import TurnPipeline
from app.services.world_turn import (
    CAUSAL_STATE_KEY,
    WorldTurnEffectPolicy,
    WorldTurnRuleConfig,
    WorldTurnService,
    WorldTurnStatePolicy,
)


class StubLocation:
    id = "square"
    name = "广场"
    description = "人来人往的广场。"
    connections = []
    atmosphere = "紧张"


class StubWorld:
    def __init__(self, db):
        self.db = db

    async def get_current_location(self, session_id):
        return StubLocation()


class StubDB:
    def __init__(self, causal_state=None):
        self.session_metadata = {CAUSAL_STATE_KEY: causal_state or {}}
        self.metadata_updates = []
        self.characters = [
            SimpleNamespace(id="npc_a", name="NPC A"),
            SimpleNamespace(id="npc_b", name="NPC B"),
        ]

    def get_game_session(self, session_id):
        return SimpleNamespace(session_metadata=self.session_metadata)

    def update_session_metadata(self, session_id, updates):
        self.metadata_updates.append(updates)
        self.session_metadata.update(updates)

    def get_session_characters(self, session_id):
        return self.characters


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
        self.saved_states = []

    def get_nearby_characters(self, location_id, session_id):
        return self.db.characters

    def get_character(self, character_id, session_id=None):
        return next((character for character in self.db.characters if character.id == character_id), None)

    def get_character_state(self, character_id, session_id):
        return SimpleNamespace(
            emotional_state=SimpleNamespace(model_dump=lambda: {"trust": 0.5}),
            current_goals=[],
            last_action=None,
            last_spoken=None,
        )

    def process_interaction(self, **kwargs):
        self.interactions.append(kwargs)

    @property
    def db_saved_states(self):
        return self.saved_states


class StubEventLog:
    def __init__(self):
        self.world_changes = []
        self.npc_response = None

    def record_player_action(self, **kwargs):
        return kwargs

    def record_npc_response(self, **kwargs):
        self.npc_response = kwargs["response"]
        return kwargs

    def record_action_world_effect(self, **kwargs):
        return None

    def record_world_change(self, **kwargs):
        self.world_changes.append(kwargs)
        return {"description": kwargs["description"]}


class WorldTurnServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_claim_contradiction_is_visible_and_lowers_listener_trust(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "npc_a",
            "listener_name": "NPC A",
            "subject_character_id": "npc_b",
            "subject_name": "NPC B",
            "content": "NPC B偷了钱",
            "normalized_content": "npcb偷了钱",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 1,
        }
        db = StubDB({"turn_count": 1, "claims": [claim], "help_debts": []})
        characters = StubCharacters(db)
        event_log = StubEventLog()
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(
                input_text="你偷了钱吗？",
                metadata={"message": "你偷了钱吗？"},
            ),
            game_mode_plan=None,
            director_service=None,
            pending_state_effects=[],
        )

        async def fake_process(_input_text, _context):
            return GameAgentResult(
                response="NPC B: 我没有偷钱。",
                thought="hidden",
                tools_used=["game_action_dialogue"],
                game_action_result={
                    "handled": True,
                    "action": "dialogue",
                    "response": "NPC B: 我没有偷钱。",
                    "response_fragment": "NPC B: 我没有偷钱。",
                    "tools_used": ["game_action_dialogue"],
                    "metadata": {"target_character": "npc_b", "found": True},
                    "observations": [{
                        "type": "character_response",
                        "character_id": "npc_b",
                        "character_name": "NPC B",
                        "message": "我没有偷钱。",
                    }],
                    "state_effects": [],
                    "spawned_events": [],
                    "followup_actions": [],
                },
            )

        result = await TurnPipeline().run(
            input_text="你偷了钱吗？",
            context=context,
            world_service=StubWorld(db),
            character_service=characters,
            event_log_service=event_log,
            process_func=fake_process,
        )

        self.assertIn("【因果后果】", result.agent_result.response)
        self.assertIn("信任下降", result.agent_result.response)
        negative_effects = [
            call for call in characters.interactions
            if call["source_id"] == "npc_a" and call["target_id"] == "player1" and not call["positive"]
        ]
        self.assertEqual(len(negative_effects), 1)
        self.assertAlmostEqual(negative_effects[0]["intensity"], 0.35)
        updated_claim = db.session_metadata[CAUSAL_STATE_KEY]["claims"][0]
        self.assertEqual(updated_claim["status"], "contradicted")
        self.assertEqual(event_log.world_changes[0]["source"], "social_causality")

    async def test_claim_creates_listener_belief(self):
        db = StubDB({"turn_count": 1, "claims": [], "help_debts": []})
        characters = StubCharacters(db)
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(
                input_text="NPC A，NPC B偷了钱",
                metadata={"message": "NPC A，NPC B偷了钱", "target_character": "npc_a"},
            ),
            game_mode_plan=None,
            director_service=None,
            pending_state_effects=[],
        )

        async def fake_process(_input_text, _context):
            return GameAgentResult(
                response="NPC A: 真的吗？",
                thought="hidden",
                tools_used=["game_action_dialogue"],
                game_action_result={
                    "handled": True,
                    "action": "dialogue",
                    "response": "NPC A: 真的吗？",
                    "response_fragment": "NPC A: 真的吗？",
                    "tools_used": ["game_action_dialogue"],
                    "metadata": {"target_character": "npc_a", "found": True},
                    "observations": [{
                        "type": "character_response",
                        "character_id": "npc_a",
                        "character_name": "NPC A",
                        "message": "真的吗？",
                    }],
                    "state_effects": [],
                    "spawned_events": [],
                    "followup_actions": [],
                },
            )

        await TurnPipeline().run(
            input_text="NPC A，NPC B偷了钱",
            context=context,
            world_service=StubWorld(db),
            character_service=characters,
            event_log_service=StubEventLog(),
            process_func=fake_process,
        )

        state = db.session_metadata[CAUSAL_STATE_KEY]
        self.assertEqual(len(state["claims"]), 1)
        beliefs = state["beliefs"]
        self.assertEqual(len(beliefs), 1)
        self.assertEqual(beliefs[0]["character_id"], "npc_a")
        self.assertEqual(beliefs[0]["source_claim_id"], state["claims"][0]["id"])
        self.assertEqual(beliefs[0]["status"], "active")
        self.assertAlmostEqual(beliefs[0]["confidence"], 0.65)
        self.assertEqual(beliefs[0]["metadata"]["subject_character_id"], "npc_b")

    async def test_contradiction_doubts_belief_and_opens_incident(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "npc_a",
            "listener_name": "NPC A",
            "subject_character_id": "npc_b",
            "subject_name": "NPC B",
            "content": "NPC B偷了钱",
            "normalized_content": "npcb偷了钱",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 1,
            "location_id": "square",
        }
        belief = {
            "id": "belief-1",
            "character_id": "npc_a",
            "content": "关于NPC B：NPC B偷了钱",
            "confidence": 0.65,
            "source_claim_id": "claim-1",
            "status": "active",
            "metadata": {},
        }
        db = StubDB({
            "turn_count": 1,
            "claims": [claim],
            "beliefs": [belief],
            "help_debts": [],
        })
        characters = StubCharacters(db)
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(
                input_text="你偷了钱吗？",
                metadata={"message": "你偷了钱吗？"},
            ),
            game_mode_plan=None,
            director_service=None,
            pending_state_effects=[],
        )

        async def fake_process(_input_text, _context):
            return GameAgentResult(
                response="NPC B: 我没有偷钱。",
                thought="hidden",
                tools_used=["game_action_dialogue"],
                game_action_result={
                    "handled": True,
                    "action": "dialogue",
                    "response": "NPC B: 我没有偷钱。",
                    "response_fragment": "NPC B: 我没有偷钱。",
                    "tools_used": ["game_action_dialogue"],
                    "metadata": {"target_character": "npc_b", "found": True},
                    "observations": [{
                        "type": "character_response",
                        "character_id": "npc_b",
                        "character_name": "NPC B",
                        "message": "我没有偷钱。",
                    }],
                    "state_effects": [],
                    "spawned_events": [],
                    "followup_actions": [],
                },
            )

        await TurnPipeline().run(
            input_text="你偷了钱吗？",
            context=context,
            world_service=StubWorld(db),
            character_service=characters,
            event_log_service=StubEventLog(),
            process_func=fake_process,
        )

        state = db.session_metadata[CAUSAL_STATE_KEY]
        updated_belief = state["beliefs"][0]
        self.assertEqual(updated_belief["status"], "doubted")
        self.assertAlmostEqual(updated_belief["confidence"], 0.25)

        self.assertEqual(len(state["incidents"]), 1)
        incident = state["incidents"][0]
        self.assertEqual(incident["status"], "active")
        self.assertEqual(incident["location_id"], "square")
        self.assertEqual(incident["metadata"]["claim_id"], "claim-1")
        self.assertEqual(incident["metadata"]["dedupe_key"], "claim_contradiction:claim-1")
        self.assertCountEqual(
            incident["involved_character_ids"],
            ["npc_a", "npc_b", "player1"],
        )

    def test_rule_config_can_override_detection_patterns(self):
        default_service = WorldTurnService()
        self.assertTrue(default_service.HELP_RE.search("我帮你修好了车"))
        self.assertFalse(default_service.HELP_RE.search("我给他递了水"))

        custom = WorldTurnService(
            rule_config=WorldTurnRuleConfig(
                help_recall_delay_turns=3,
                mainline_ignore_threshold=3,
                mainline_action_cooldown_turns=2,
                help_pattern=r"(递了水|handed water)",
            )
        )
        self.assertTrue(custom.HELP_RE.search("我给他递了水"))
        # Overriding one pattern leaves the others on their defaults.
        self.assertTrue(custom.DENIAL_RE.search("我没有"))

    def test_expanded_quest_alignment_vocabulary_covers_more_phrasings(self):
        config = WorldTurnRuleConfig.from_runtime()
        for phrase in ("任務", "委託", "答应", "領取", "mission", "accept"):
            self.assertIn(phrase, config.quest_alignment_keywords)

    async def test_rule_config_controls_help_debt_delay(self):
        db = StubDB({"turn_count": 0, "claims": [], "help_debts": []})
        service = WorldTurnService(rule_config=WorldTurnRuleConfig(
            help_recall_delay_turns=5,
            mainline_ignore_threshold=3,
            mainline_action_cooldown_turns=2,
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation"),
            game_mode_plan=None,
            director_service=None,
        )

        update = await service.analyze_turn(
            input_text="我帮助 NPC A 修好了门",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        metadata_effect = update.state_effects[-1]
        debt = metadata_effect["updates"][CAUSAL_STATE_KEY]["help_debts"][0]
        self.assertEqual(debt["created_turn"], 1)
        self.assertEqual(debt["trigger_turn"], 6)

    async def test_rule_config_controls_default_player_id(self):
        db = StubDB({"turn_count": 0, "claims": [], "help_debts": []})
        service = WorldTurnService(rule_config=WorldTurnRuleConfig(
            help_recall_delay_turns=3,
            mainline_ignore_threshold=3,
            mainline_action_cooldown_turns=2,
            default_player_id="hero",
        ))
        context = SimpleNamespace(
            session_id="s1",
            intent=SimpleNamespace(intent="observation"),
            game_mode_plan=None,
            director_service=None,
        )

        update = await service.analyze_turn(
            input_text="我帮助 NPC A 修好了门",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        interaction_effect = next(effect for effect in update.state_effects if effect["type"] == "process_interaction")
        self.assertEqual(memory_effect["related_character_ids"], ["hero"])
        self.assertEqual(interaction_effect["target_id"], "hero")

    async def test_effect_policy_controls_state_effect_contract_keys(self):
        policy = WorldTurnEffectPolicy(
            effect_type_key="effect",
            process_interaction_effect_type="relate",
            process_interaction_source_id_key="from_id",
            process_interaction_target_id_key="to_id",
            process_interaction_positive_key="friendly",
            process_interaction_intensity_key="strength",
            process_interaction_description_key="summary",
            store_memory_effect_type="remember",
            store_memory_character_id_key="actor",
            store_memory_content_key="memo",
            store_memory_type_key="category",
            store_memory_importance_key="importance_score",
            store_memory_emotional_intensity_key="emotion_score",
            store_memory_related_character_ids_key="related",
            store_memory_location_id_key="place",
            store_memory_tags_key="labels",
            record_world_change_effect_type="world_note",
            record_world_change_description_key="summary",
            record_world_change_source_key="origin",
            record_world_change_payload_key="data",
            save_character_state_effect_type="state_save",
            save_character_state_character_id_key="actor",
            save_character_state_last_action_key="action",
        )
        help_service = WorldTurnService(effect_policy=policy)
        help_db = StubDB({"turn_count": 0, "claims": [], "help_debts": []})
        help_update = await help_service.analyze_turn(
            input_text="我帮助 NPC A 修好了门",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation"),
                game_mode_plan=None,
                director_service=None,
            ),
            game_action_result=None,
            world_service=StubWorld(help_db),
            character_service=StubCharacters(help_db),
        )

        memory_effect = next(effect for effect in help_update.state_effects if effect.get("effect") == "remember")
        interaction_effect = next(effect for effect in help_update.state_effects if effect.get("effect") == "relate")
        self.assertEqual(memory_effect["actor"], "npc_a")
        self.assertEqual(memory_effect["category"], "emotional")
        self.assertEqual(memory_effect["related"], ["player1"])
        self.assertEqual(memory_effect["place"], "square")
        self.assertEqual(memory_effect["labels"], ["help", "debt", "player"])
        self.assertEqual(interaction_effect["from_id"], "npc_a")
        self.assertEqual(interaction_effect["to_id"], "player1")
        self.assertTrue(interaction_effect["friendly"])
        self.assertEqual(interaction_effect["strength"], 0.2)
        self.assertNotIn("type", memory_effect)
        self.assertNotIn("character_id", memory_effect)
        self.assertNotIn("source_id", interaction_effect)

        offscreen_service = WorldTurnService(
            rule_config=WorldTurnRuleConfig(
                help_recall_delay_turns=3,
                mainline_ignore_threshold=2,
                mainline_action_cooldown_turns=1,
            ),
            effect_policy=policy,
        )
        offscreen_db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {},
        })
        offscreen_update = await offscreen_service.analyze_turn(
            input_text="继续观察云层",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation", target_character=None),
                game_mode_plan=SimpleNamespace(mode="guided_free"),
                director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                    SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["talk_to_npc"])
                ]),
            ),
            game_action_result=None,
            world_service=StubWorld(offscreen_db),
            character_service=StubCharacters(offscreen_db),
        )

        save_effect = next(effect for effect in offscreen_update.state_effects if effect.get("effect") == "state_save")
        world_change = next(effect for effect in offscreen_update.state_effects if effect.get("effect") == "world_note")
        self.assertEqual(save_effect["actor"], "npc_a")
        self.assertIn("首个接触", save_effect["action"])
        self.assertEqual(world_change["origin"], "npc_a")
        self.assertEqual(world_change["data"]["kind"], "npc_agenda_action")
        self.assertNotIn("type", world_change)
        self.assertNotIn("payload", world_change)

    async def test_state_policy_controls_causality_state_mutation_keys(self):
        claim_db = StubDB({
            "turn_count": 1,
            "claims": [{
                "claim_ref": "claim-1",
                "speaker": "player1",
                "listener": "npc_a",
                "listener_label": "NPC A",
                "subject": "npc_b",
                "body": "NPC B偷了钱",
                "normalized": "npcb偷了钱",
                "kind": "accusation",
                "state": "open",
                "created_turn": 1,
            }],
            "help_debts": [],
        })
        claim_policy = WorldTurnStatePolicy(
            claim_id_key="claim_ref",
            claim_status_key="state",
            claim_active_status="open",
            claim_contradicted_status="denied",
            claim_speaker_id_key="speaker",
            claim_listener_id_key="listener",
            claim_listener_name_key="listener_label",
            claim_subject_character_id_key="subject",
            claim_content_key="body",
            claim_normalized_content_key="normalized",
            claim_type_key="kind",
            claim_contradicted_by_key="denied_by",
            claim_contradicted_turn_key="denied_turn",
            claim_contradiction_response_key="denial",
        )
        claim_update = await WorldTurnService(state_policy=claim_policy).analyze_turn(
            input_text="你偷了钱吗？",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="dialogue", metadata={"message": "你偷了钱吗？"}),
                game_mode_plan=None,
                director_service=None,
            ),
            game_action_result={
                "action": "dialogue",
                "metadata": {"target_character": "npc_b", "found": True},
                "observations": [{
                    "type": "character_response",
                    "character_id": "npc_b",
                    "character_name": "NPC B",
                    "message": "我没有偷钱。",
                }],
            },
            world_service=StubWorld(claim_db),
            character_service=StubCharacters(claim_db),
        )

        updated_claim = claim_update.state_effects[-1]["updates"][CAUSAL_STATE_KEY]["claims"][0]
        self.assertEqual(updated_claim["state"], "denied")
        self.assertEqual(updated_claim["denied_by"], "npc_b")
        self.assertEqual(updated_claim["denied_turn"], 2)
        self.assertEqual(updated_claim["denial"], "我没有偷钱。")
        self.assertEqual(claim_update.spawned_events[0]["claim_id"], "claim-1")
        self.assertNotIn("status", updated_claim)
        self.assertNotIn("contradicted_by", updated_claim)

        debt_db = StubDB({
            "turn_count": 3,
            "claims": [],
            "help_debts": [{
                "id": "help-1",
                "actor": "npc_a",
                "actor_name": "NPC A",
                "created_turn": 1,
                "due_turn": 4,
                "debt_state": "owed",
                "why": "我帮你修好了门",
            }],
        })
        debt_policy = WorldTurnStatePolicy(
            help_debt_status_key="debt_state",
            help_debt_pending_status="owed",
            help_debt_recalled_status="remembered",
            help_debt_character_id_key="actor",
            help_debt_character_name_key="actor_name",
            help_debt_reason_key="why",
            help_debt_trigger_turn_key="due_turn",
            help_debt_recalled_turn_key="memory_turn",
        )
        debt_update = await WorldTurnService(state_policy=debt_policy).analyze_turn(
            input_text="观察周围",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation"),
                game_mode_plan=None,
                director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                    SimpleNamespace(title="钟楼线索", description="找到钟楼钥匙。", completion_conditions=["observe_location"])
                ]),
            ),
            game_action_result=None,
            world_service=StubWorld(debt_db),
            character_service=StubCharacters(debt_db),
        )

        updated_debt = debt_update.state_effects[-1]["updates"][CAUSAL_STATE_KEY]["help_debts"][0]
        self.assertEqual(updated_debt["debt_state"], "remembered")
        self.assertEqual(updated_debt["memory_turn"], 4)
        self.assertNotIn("status", updated_debt)
        self.assertNotIn("recalled_turn", updated_debt)

        agenda_db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {"policy_last_turn": 0},
        })
        agenda_policy = WorldTurnStatePolicy(
            agenda_last_action_turn_key="policy_last_turn",
            agenda_last_actor_id_key="policy_actor",
            agenda_last_beat_title_key="policy_beat",
        )
        agenda_update = await WorldTurnService(
            rule_config=WorldTurnRuleConfig(
                help_recall_delay_turns=3,
                mainline_ignore_threshold=2,
                mainline_action_cooldown_turns=1,
            ),
            state_policy=agenda_policy,
        ).analyze_turn(
            input_text="继续观察云层",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation", target_character=None),
                game_mode_plan=SimpleNamespace(mode="guided_free"),
                director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                    SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["talk_to_npc"])
                ]),
            ),
            game_action_result=None,
            world_service=StubWorld(agenda_db),
            character_service=StubCharacters(agenda_db),
        )

        agenda = agenda_update.state_effects[-1]["updates"][CAUSAL_STATE_KEY]["npc_agenda"]
        self.assertEqual(agenda["policy_last_turn"], 2)
        self.assertEqual(agenda["policy_actor"], "npc_a")
        self.assertEqual(agenda["policy_beat"], "首个接触")
        self.assertNotIn("last_actor_id", agenda)
        self.assertNotIn("last_beat_title", agenda)

    def test_effect_policy_controls_dialogue_classification_intensities(self):
        service = WorldTurnService(effect_policy=WorldTurnEffectPolicy(
            negative_dialogue_intensity=0.41,
            positive_dialogue_intensity=0.31,
            neutral_dialogue_intensity=0.11,
        ))

        self.assertEqual(service._classify_dialogue_interaction("闭嘴，别撒谎"), (False, 0.41))
        self.assertEqual(service._classify_dialogue_interaction("谢谢你帮助我"), (True, 0.31))
        self.assertEqual(service._classify_dialogue_interaction("今天风很大"), (True, 0.11))

    async def test_effect_policy_controls_claim_memory_payloads(self):
        db = StubDB({"turn_count": 0, "claims": [], "help_debts": []})
        service = WorldTurnService(effect_policy=WorldTurnEffectPolicy(
            dialogue_interaction_description_template="dialogue::{message}",
            claim_accusation_type="policy_accusation",
            claim_memory_type="policy_claim",
            claim_memory_content_template="{listener_id}->{subject_id}:{claim_type}:{message}",
            claim_memory_tags=("rumor", "player_claim"),
            claim_accusation_memory_importance=0.93,
            claim_accusation_emotional_intensity=0.84,
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(
                intent="dialogue",
                input_text="NPC B偷了钱",
                metadata={"message": "NPC B偷了钱"},
            ),
            game_mode_plan=None,
            director_service=None,
        )
        game_action_result = {
            "action": "dialogue",
            "metadata": {"target_character": "npc_a", "found": True},
            "observations": [{
                "type": "character_response",
                "character_id": "npc_a",
                "character_name": "NPC A",
                "message": "我会留意。",
            }],
        }

        update = await service.analyze_turn(
            input_text="NPC B偷了钱",
            context=context,
            game_action_result=game_action_result,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        interaction_effect = next(effect for effect in update.state_effects if effect["type"] == "process_interaction")
        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        metadata_effect = update.state_effects[-1]
        claim = metadata_effect["updates"][CAUSAL_STATE_KEY]["claims"][0]
        self.assertEqual(interaction_effect["description"], "dialogue::NPC B偷了钱")
        self.assertEqual(claim["claim_type"], "policy_accusation")
        self.assertEqual(memory_effect["content"], "npc_a->npc_b:policy_accusation:NPC B偷了钱")
        self.assertEqual(memory_effect["memory_type"], "policy_claim")
        self.assertEqual(memory_effect["importance"], 0.93)
        self.assertEqual(memory_effect["emotional_intensity"], 0.84)
        self.assertEqual(memory_effect["tags"], ["rumor", "player_claim", "npc_b"])

    async def test_effect_policy_controls_contradiction_payloads(self):
        claim = {
            "id": "claim-1",
            "speaker_id": "player1",
            "listener_id": "npc_a",
            "listener_name": "NPC A",
            "subject_character_id": "npc_b",
            "subject_name": "NPC B",
            "content": "NPC B偷了钱",
            "normalized_content": "npcb偷了钱",
            "claim_type": "accusation",
            "status": "active",
            "created_turn": 1,
        }
        db = StubDB({"turn_count": 1, "claims": [claim], "help_debts": []})
        service = WorldTurnService(effect_policy=WorldTurnEffectPolicy(
            contradiction_description_template="deny::{verifier_name}::{listener_name}::{claim_content}",
            contradiction_visible_prefix="[CONTRA]",
            contradiction_event_type="policy_contradiction",
            contradiction_memory_type="policy_relationship",
            contradiction_memory_tags=("policy", "contradiction"),
            contradiction_world_change_source="policy_causality",
            contradiction_world_change_kind="policy_contradiction_kind",
            world_change_payload_kind_key="event_kind",
            contradiction_world_change_claim_key="claim_payload",
            spawned_event_type_key="event_type",
            spawned_event_description_key="summary",
            contradiction_event_claim_id_key="claim_ref",
            contradiction_event_listener_id_key="listener_ref",
            contradiction_event_verifier_id_key="verifier_ref",
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(
                intent="dialogue",
                input_text="你偷了钱吗？",
                metadata={"message": "你偷了钱吗？"},
            ),
            game_mode_plan=None,
            director_service=None,
        )
        game_action_result = {
            "action": "dialogue",
            "metadata": {"target_character": "npc_b", "found": True},
            "observations": [{
                "type": "character_response",
                "character_id": "npc_b",
                "character_name": "NPC B",
                "message": "我没有偷钱。",
            }],
        }

        update = await service.analyze_turn(
            input_text="你偷了钱吗？",
            context=context,
            game_action_result=game_action_result,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        world_change = next(effect for effect in update.state_effects if effect["type"] == "record_world_change")
        self.assertEqual(update.visible_fragments[0], "[CONTRA]deny::NPC B::NPC A::NPC B偷了钱")
        self.assertEqual(update.spawned_events[0]["event_type"], "policy_contradiction")
        self.assertEqual(update.spawned_events[0]["summary"], "deny::NPC B::NPC A::NPC B偷了钱")
        self.assertEqual(update.spawned_events[0]["claim_ref"], "claim-1")
        self.assertEqual(update.spawned_events[0]["listener_ref"], "npc_a")
        self.assertEqual(update.spawned_events[0]["verifier_ref"], "npc_b")
        self.assertNotIn("type", update.spawned_events[0])
        self.assertNotIn("claim_id", update.spawned_events[0])
        self.assertEqual(memory_effect["content"], "deny::NPC B::NPC A::NPC B偷了钱")
        self.assertEqual(memory_effect["memory_type"], "policy_relationship")
        self.assertEqual(memory_effect["tags"], ["policy", "contradiction"])
        self.assertEqual(world_change["source"], "policy_causality")
        self.assertEqual(world_change["payload"]["event_kind"], "policy_contradiction_kind")
        self.assertEqual(world_change["payload"]["claim_payload"]["id"], "claim-1")
        self.assertNotIn("kind", world_change["payload"])
        self.assertNotIn("claim", world_change["payload"])

    async def test_effect_policy_controls_help_debt_effect_weights(self):
        db = StubDB({"turn_count": 0, "claims": [], "help_debts": []})
        service = WorldTurnService(effect_policy=WorldTurnEffectPolicy(
            help_memory_type="policy_help",
            help_memory_content_template="{character_id}|{character_name}|{input_text}",
            help_memory_tags=("policy_help", "player"),
            help_memory_importance=0.91,
            help_memory_emotional_intensity=0.82,
            help_interaction_intensity=0.33,
            help_interaction_description_template="help::{character_name}::{input_text}",
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation"),
            game_mode_plan=None,
            director_service=None,
        )

        update = await service.analyze_turn(
            input_text="我帮助 NPC A 修好了门",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        interaction_effect = next(effect for effect in update.state_effects if effect["type"] == "process_interaction")
        self.assertEqual(memory_effect["content"], "npc_a|NPC A|我帮助 NPC A 修好了门")
        self.assertEqual(memory_effect["memory_type"], "policy_help")
        self.assertEqual(memory_effect["importance"], 0.91)
        self.assertEqual(memory_effect["emotional_intensity"], 0.82)
        self.assertEqual(memory_effect["tags"], ["policy_help", "player"])
        self.assertEqual(interaction_effect["intensity"], 0.33)
        self.assertEqual(interaction_effect["description"], "help::NPC A::我帮助 NPC A 修好了门")

    async def test_effect_policy_controls_recall_payloads(self):
        db = StubDB({
            "turn_count": 3,
            "claims": [],
            "help_debts": [{
                "id": "help-1",
                "character_id": "npc_a",
                "character_name": "NPC A",
                "created_turn": 1,
                "trigger_turn": 4,
                "status": "pending",
                "reason": "我帮你修好了门",
            }],
        })
        service = WorldTurnService(effect_policy=WorldTurnEffectPolicy(
            recall_description_template="recall::{character_id}::{character_name}::{clue}",
            recall_visible_prefix="[RECALL]",
            recall_event_type="policy_recall",
            recall_memory_type="policy_recall_memory",
            recall_memory_tags=("policy", "recall"),
            recall_world_change_kind="policy_recall_kind",
            world_change_payload_kind_key="event_kind",
            recall_world_change_help_debt_key="debt_payload",
            recall_world_change_session_id_key="sid",
            spawned_event_type_key="event_type",
            spawned_event_description_key="summary",
            recall_event_character_id_key="actor",
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation"),
            game_mode_plan=None,
            director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                SimpleNamespace(title="钟楼线索", description="找到钟楼钥匙。", completion_conditions=["observe_location"])
            ]),
        )

        update = await service.analyze_turn(
            input_text="观察周围",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        world_change = next(effect for effect in update.state_effects if effect["type"] == "record_world_change")
        self.assertTrue(update.visible_fragments[0].startswith("[RECALL]recall::npc_a::NPC A::"))
        self.assertEqual(update.spawned_events[0]["event_type"], "policy_recall")
        self.assertTrue(update.spawned_events[0]["summary"].startswith("recall::npc_a::NPC A::"))
        self.assertEqual(update.spawned_events[0]["actor"], "npc_a")
        self.assertNotIn("type", update.spawned_events[0])
        self.assertNotIn("character_id", update.spawned_events[0])
        self.assertEqual(memory_effect["memory_type"], "policy_recall_memory")
        self.assertEqual(memory_effect["tags"], ["policy", "recall"])
        self.assertEqual(world_change["payload"]["event_kind"], "policy_recall_kind")
        self.assertEqual(world_change["payload"]["debt_payload"]["id"], "help-1")
        self.assertEqual(world_change["payload"]["sid"], "s1")
        self.assertNotIn("kind", world_change["payload"])
        self.assertNotIn("help_debt", world_change["payload"])
        self.assertNotIn("session_id", world_change["payload"])

    async def test_help_debt_triggers_proactive_recall_after_delay(self):
        db = StubDB({
            "turn_count": 3,
            "claims": [],
            "help_debts": [{
                "id": "help-1",
                "character_id": "npc_a",
                "character_name": "NPC A",
                "created_turn": 1,
                "trigger_turn": 4,
                "status": "pending",
                "reason": "我帮你修好了门",
            }],
        })
        service = WorldTurnService()
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation"),
            game_mode_plan=None,
            director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                SimpleNamespace(title="钟楼线索", description="找到钟楼钥匙。", completion_conditions=["observe_location"])
            ]),
        )

        update = await service.analyze_turn(
            input_text="观察周围",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        self.assertIn("【主动行动】", update.visible_fragments[0])
        self.assertIn("钟楼线索", update.visible_fragments[0])
        metadata_effect = update.state_effects[-1]
        debt = metadata_effect["updates"][CAUSAL_STATE_KEY]["help_debts"][0]
        self.assertEqual(debt["status"], "recalled")
        self.assertTrue(any(effect["type"] == "record_world_change" for effect in update.state_effects))

    async def test_ignored_mainline_allows_npc_to_act_first(self):
        db = StubDB({
            "turn_count": 2,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 2,
            "npc_agenda": {},
        })
        service = WorldTurnService()
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation", target_character=None),
            game_mode_plan=SimpleNamespace(mode="guided_free"),
            director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["talk_to_npc"])
            ]),
        )

        update = await service.analyze_turn(
            input_text="我继续无视主线，只看天空",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        self.assertIn("【离屏推进】", update.visible_fragments[0])
        self.assertIn("NPC A", update.visible_fragments[0])
        metadata_effect = update.state_effects[-1]
        causal_state = metadata_effect["updates"][CAUSAL_STATE_KEY]
        self.assertEqual(causal_state["mainline_ignore_streak"], 0)
        self.assertEqual(causal_state["npc_agenda"]["last_actor_id"], "npc_a")
        self.assertTrue(any(effect["type"] == "save_character_state" for effect in update.state_effects))

    async def test_effect_policy_controls_offscreen_payloads(self):
        db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {},
        })
        service = WorldTurnService(
            rule_config=WorldTurnRuleConfig(
                help_recall_delay_turns=3,
                mainline_ignore_threshold=2,
                mainline_action_cooldown_turns=1,
            ),
            effect_policy=WorldTurnEffectPolicy(
                offscreen_event_text_template="offscreen::{actor_id}::{location_name}::{title}",
                offscreen_visible_prefix="[OFF]",
                offscreen_event_type="policy_offscreen",
                offscreen_memory_type="policy_offscreen_memory",
                offscreen_memory_tags=("policy", "offscreen"),
                offscreen_world_change_kind="policy_offscreen_kind",
                world_change_payload_kind_key="event_kind",
                offscreen_world_change_beat_title_key="beat",
                offscreen_world_change_turn_index_key="turn",
                spawned_event_type_key="event_type",
                spawned_event_description_key="summary",
                offscreen_event_character_id_key="actor",
                offscreen_event_beat_title_key="beat",
            ),
        )
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation", target_character=None),
            game_mode_plan=SimpleNamespace(mode="guided_free"),
            director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["talk_to_npc"])
            ]),
        )

        update = await service.analyze_turn(
            input_text="继续观察云层",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        memory_effect = next(effect for effect in update.state_effects if effect["type"] == "store_memory")
        world_change = next(effect for effect in update.state_effects if effect["type"] == "record_world_change")
        self.assertEqual(update.visible_fragments[0], "[OFF]offscreen::npc_a::广场::首个接触")
        self.assertEqual(update.spawned_events[0]["event_type"], "policy_offscreen")
        self.assertEqual(update.spawned_events[0]["summary"], "offscreen::npc_a::广场::首个接触")
        self.assertEqual(update.spawned_events[0]["actor"], "npc_a")
        self.assertEqual(update.spawned_events[0]["beat"], "首个接触")
        self.assertNotIn("type", update.spawned_events[0])
        self.assertNotIn("character_id", update.spawned_events[0])
        self.assertEqual(memory_effect["content"], "offscreen::npc_a::广场::首个接触")
        self.assertEqual(memory_effect["memory_type"], "policy_offscreen_memory")
        self.assertEqual(memory_effect["tags"], ["policy", "offscreen"])
        self.assertEqual(world_change["payload"]["event_kind"], "policy_offscreen_kind")
        self.assertEqual(world_change["payload"]["beat"], "首个接触")
        self.assertEqual(world_change["payload"]["turn"], 2)
        self.assertNotIn("kind", world_change["payload"])
        self.assertNotIn("beat_title", world_change["payload"])
        self.assertNotIn("turn_index", world_change["payload"])

    async def test_rule_config_controls_mainline_ignore_threshold(self):
        db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {},
        })
        service = WorldTurnService(rule_config=WorldTurnRuleConfig(
            help_recall_delay_turns=3,
            mainline_ignore_threshold=2,
            mainline_action_cooldown_turns=1,
        ))
        context = SimpleNamespace(
            session_id="s1",
            player_id="player1",
            intent=SimpleNamespace(intent="observation", target_character=None),
            game_mode_plan=SimpleNamespace(mode="guided_free"),
            director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["talk_to_npc"])
            ]),
        )

        update = await service.analyze_turn(
            input_text="继续观察云层",
            context=context,
            game_action_result=None,
            world_service=StubWorld(db),
            character_service=StubCharacters(db),
        )

        self.assertIn("【离屏推进】", update.visible_fragments[0])
        metadata_effect = update.state_effects[-1]
        causal_state = metadata_effect["updates"][CAUSAL_STATE_KEY]
        self.assertEqual(causal_state["mainline_ignore_streak"], 0)
        self.assertEqual(causal_state["npc_agenda"]["last_actor_id"], "npc_a")

    async def test_rule_config_controls_mainline_mode_and_alignment_vocabulary(self):
        rule_config = WorldTurnRuleConfig(
            help_recall_delay_turns=3,
            mainline_ignore_threshold=2,
            mainline_action_cooldown_turns=1,
            mainline_auto_action_modes=("policy_mode",),
            observation_completion_conditions=("inspect_place",),
        )
        ignored_db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {},
        })
        ignored_update = await WorldTurnService(rule_config=rule_config).analyze_turn(
            input_text="继续观察云层",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation", target_character=None),
                game_mode_plan=SimpleNamespace(mode="policy_mode"),
                director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                    SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["policy_dialogue"])
                ]),
            ),
            game_action_result=None,
            world_service=StubWorld(ignored_db),
            character_service=StubCharacters(ignored_db),
        )

        self.assertTrue(ignored_update.visible_fragments)
        ignored_state = ignored_update.state_effects[-1]["updates"][CAUSAL_STATE_KEY]
        self.assertEqual(ignored_state["npc_agenda"]["last_actor_id"], "npc_a")

        aligned_db = StubDB({
            "turn_count": 1,
            "claims": [],
            "help_debts": [],
            "mainline_ignore_streak": 1,
            "npc_agenda": {},
        })
        aligned_update = await WorldTurnService(rule_config=rule_config).analyze_turn(
            input_text="观察周围",
            context=SimpleNamespace(
                session_id="s1",
                player_id="player1",
                intent=SimpleNamespace(intent="observation", target_character=None),
                game_mode_plan=SimpleNamespace(mode="policy_mode"),
                director_service=SimpleNamespace(get_current_beats=lambda session_id: [
                    SimpleNamespace(title="首个接触", description="与一名 NPC 交谈。", completion_conditions=["inspect_place"])
                ]),
            ),
            game_action_result=None,
            world_service=StubWorld(aligned_db),
            character_service=StubCharacters(aligned_db),
        )

        self.assertEqual(aligned_update.visible_fragments, [])
        aligned_state = aligned_update.state_effects[-1]["updates"][CAUSAL_STATE_KEY]
        self.assertEqual(aligned_state["mainline_ignore_streak"], 0)
        self.assertNotIn("last_actor_id", aligned_state["npc_agenda"])


if __name__ == "__main__":
    unittest.main()
