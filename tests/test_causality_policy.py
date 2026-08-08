import unittest
from types import SimpleNamespace

from app.services.causality import CAUSAL_STATE_KEY, CausalityPolicy, CausalityService


class CausalityPolicyTests(unittest.TestCase):
    def test_policy_controls_state_and_append_defaults(self):
        service = CausalityService(
            policy=CausalityPolicy(
                default_turn_count=3,
                mainline_agenda_id="questline",
                default_mainline_ignore_streak=2,
                default_last_action_turn=5,
                min_mainline_ignore_streak=1,
                default_fact_source="rumor",
                default_claim_type="observation",
            )
        )
        state = {}

        service.normalize_state(state)
        agenda = service.mainline_agenda(state)
        service.set_mainline_ignore_streak(state, -4)
        fact = service.add_fact(state, content="The archive door was repaired.")
        claim = service.append_claim(
            state,
            speaker_id="player",
            listener_id="elder",
            listener_name="Elder",
            subject_character_id="archive",
            subject_name="Archive",
            content="The archive is safe.",
            normalized_content="archiveissafe",
            claim_type=None,
            created_turn=3,
            location_id=None,
        )

        self.assertEqual(state["turn_count"], 3)
        self.assertIn("questline", state["agendas"])
        self.assertEqual(agenda["last_action_turn"], 5)
        self.assertEqual(state["mainline_ignore_streak"], 1)
        self.assertEqual(fact["source"], "rumor")
        self.assertEqual(claim["claim_type"], "observation")

    def test_policy_controls_metadata_contract_and_default_statuses(self):
        class DB:
            def get_game_session(self, session_id):
                return SimpleNamespace(
                    session_metadata={
                        "policy_causal_state": {
                            "turn_count": 9,
                        },
                    }
                )

        service = CausalityService(
            policy=CausalityPolicy(
                causal_state_metadata_key="policy_causal_state",
                metadata_effect_type_key="kind",
                metadata_effect_type="metadata_patch",
                metadata_updates_key="patch",
                default_claim_status="tentative",
                default_help_debt_status="owed",
            )
        )
        state = service.load_state(DB(), "s1")
        claim = service.append_claim(
            state,
            speaker_id="player",
            listener_id="elder",
            listener_name="Elder",
            subject_character_id="archive",
            subject_name="Archive",
            content="The archive is safe.",
            normalized_content="archiveissafe",
            claim_type=None,
            created_turn=9,
            location_id=None,
        )
        debt = service.append_help_debt(
            state,
            character_id="elder",
            character_name="Elder",
            created_turn=9,
            trigger_turn=10,
            reason="promised help",
            location_id=None,
        )
        effect = service.metadata_effect(state)

        self.assertEqual(state["turn_count"], 9)
        self.assertEqual(claim["status"], "tentative")
        self.assertEqual(debt["status"], "owed")
        self.assertEqual(effect["kind"], "metadata_patch")
        self.assertIn("policy_causal_state", effect["patch"])
        self.assertEqual(effect["patch"]["policy_causal_state"]["claims"][0]["status"], "tentative")

    def test_policy_controls_retention_limits(self):
        service = CausalityService(
            policy=CausalityPolicy(
                claim_retention_limit=2,
                help_debt_retention_limit=1,
                fact_retention_limit=0,
                incident_retention_limit=2,
            )
        )
        state = {
            "claims": [{"id": f"claim-{index}"} for index in range(4)],
            "help_debts": [{"id": f"debt-{index}"} for index in range(3)],
            "facts": [{"id": f"fact-{index}"} for index in range(3)],
            "incidents": [{"id": f"incident-{index}"} for index in range(4)],
        }

        service.finalize_state(state)

        self.assertEqual([claim["id"] for claim in state["claims"]], ["claim-2", "claim-3"])
        self.assertEqual([debt["id"] for debt in state["help_debts"]], ["debt-2"])
        self.assertEqual(state["facts"], [])
        self.assertEqual(
            [incident["id"] for incident in state["incidents"]],
            ["incident-2", "incident-3"],
        )

    def test_policy_controls_state_collection_and_agenda_keys(self):
        policy = CausalityPolicy(
            turn_count_key="turn",
            facts_key="world_facts",
            claims_key="rumors",
            beliefs_key="beliefs_v2",
            incidents_key="open_incidents",
            help_debts_key="owed_help",
            agendas_key="agenda_map",
            active_agenda_key="active_agenda",
            mainline_ignore_streak_key="ignore_count",
            agenda_ignore_streak_key="agenda_ignore",
            agenda_last_action_turn_key="agenda_last_turn",
            fact_content_key="text",
            fact_source_key="origin",
            fact_turn_index_key="turn_no",
            fact_tick_index_key="tick_no",
            fact_location_id_key="place",
            fact_metadata_key="details",
            claim_id_key="claim_ref",
            claim_speaker_id_key="speaker",
            claim_listener_id_key="listener",
            claim_listener_name_key="listener_label",
            claim_subject_character_id_key="subject",
            claim_subject_name_key="subject_label",
            claim_content_key="body",
            claim_normalized_content_key="normalized",
            claim_type_key="claim_kind",
            claim_status_key="claim_state",
            claim_created_turn_key="created",
            claim_location_id_key="claim_place",
            claim_contradicted_by_key="denied_by",
            claim_contradicted_turn_key="denied_turn",
            claim_contradiction_response_key="denial",
            help_debt_id_key="debt_ref",
            help_debt_character_id_key="actor",
            help_debt_character_name_key="actor_label",
            help_debt_created_turn_key="opened",
            help_debt_trigger_turn_key="due",
            help_debt_status_key="debt_state",
            help_debt_reason_key="why",
            help_debt_location_id_key="debt_place",
            help_debt_recalled_turn_key="remembered_turn",
            default_turn_count=4,
            mainline_agenda_id="main",
            default_mainline_ignore_streak=2,
            default_last_action_turn=7,
            min_mainline_ignore_streak=1,
            metadata_updates_key="patch",
        )
        service = CausalityService(policy=policy)
        state = {}

        service.normalize_state(state)
        turn_index = service.advance_turn(state)
        agenda = service.mainline_agenda(state)
        service.set_mainline_ignore_streak(state, -2)
        fact = service.add_fact(
            state,
            content="The clock chimed.",
            source="clock",
            turn_index=turn_index,
            tick_index=2,
            location_id="tower",
            metadata={"volume": "loud"},
        )
        claim = service.append_claim(
            state,
            speaker_id="player",
            listener_id="elder",
            listener_name="Elder",
            subject_character_id="clock",
            subject_name="Clock",
            content="The clock chimed.",
            normalized_content="theclockchimed",
            claim_type=None,
            created_turn=turn_index,
            location_id=None,
        )
        debt = service.append_help_debt(
            state,
            character_id="elder",
            character_name="Elder",
            created_turn=turn_index,
            trigger_turn=turn_index + 1,
            reason="helped with the clock",
            location_id=None,
        )
        effect = service.metadata_effect(state)

        self.assertEqual(turn_index, 5)
        self.assertEqual(state["turn"], 5)
        self.assertEqual(agenda["agenda_last_turn"], 7)
        self.assertEqual(state["ignore_count"], 1)
        self.assertEqual(state["active_agenda"]["agenda_ignore"], 1)
        self.assertEqual(fact["text"], "The clock chimed.")
        self.assertEqual(fact["origin"], "clock")
        self.assertEqual(fact["turn_no"], 5)
        self.assertEqual(fact["tick_no"], 2)
        self.assertEqual(fact["place"], "tower")
        self.assertEqual(fact["details"], {"volume": "loud"})
        self.assertEqual(state["world_facts"][0], fact)
        self.assertNotIn("content", fact)
        self.assertNotIn("source", fact)
        self.assertEqual(claim["speaker"], "player")
        self.assertEqual(claim["listener"], "elder")
        self.assertEqual(claim["subject"], "clock")
        self.assertEqual(claim["body"], "The clock chimed.")
        self.assertEqual(claim["claim_kind"], "statement")
        self.assertEqual(claim["claim_state"], "active")
        self.assertEqual(claim["created"], 5)
        self.assertIn("claim_ref", claim)
        self.assertNotIn("speaker_id", claim)
        self.assertNotIn("claim_type", claim)
        self.assertNotIn("status", claim)
        self.assertEqual(debt["actor"], "elder")
        self.assertEqual(debt["actor_label"], "Elder")
        self.assertEqual(debt["opened"], 5)
        self.assertEqual(debt["due"], 6)
        self.assertEqual(debt["debt_state"], "pending")
        self.assertEqual(debt["why"], "helped with the clock")
        self.assertIn("debt_ref", debt)
        self.assertNotIn("character_id", debt)
        self.assertNotIn("trigger_turn", debt)
        self.assertEqual(state["rumors"][0], claim)
        self.assertEqual(state["owed_help"][0], debt)
        self.assertIn("main", state["agenda_map"])
        self.assertNotIn("turn_count", state)
        self.assertNotIn("claims", state)
        self.assertNotIn("help_debts", state)
        self.assertNotIn("facts", state)
        self.assertNotIn("npc_agenda", state)
        causal_state = effect["patch"][CAUSAL_STATE_KEY]
        self.assertEqual(causal_state["turn"], 5)
        self.assertIn("world_facts", causal_state)
        self.assertIn("rumors", causal_state)
        self.assertIn("owed_help", causal_state)


if __name__ == "__main__":
    unittest.main()
