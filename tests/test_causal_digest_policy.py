import unittest
from types import SimpleNamespace

from app.prompts import get_character_response_prompt
from app.services.causal_digest import CausalDigestPolicy, CausalDigestService
from app.services.causality import CAUSAL_STATE_KEY, CausalityService
from app.services.context_builder import ContextBuilderPolicy, ContextBuilderService


class CausalStateDb:
    """Minimal db exposing the session-metadata surface CausalityService reads."""

    def __init__(self, causal_state=None):
        self.causal_state = causal_state or {}
        self.events = []

    def get_game_session(self, session_id):
        return SimpleNamespace(session_metadata={CAUSAL_STATE_KEY: self.causal_state})

    def get_session_events(self, session_id, limit=50):
        return self.events[:limit]

    def get_session_summary(self, session_id):
        return None

    def get_session_recaps(self, session_id, limit=1):
        return []


def _belief(character_id, content, confidence, status="active"):
    return {
        "character_id": character_id,
        "content": content,
        "confidence": confidence,
        "status": status,
    }


class CausalDigestPolicyTests(unittest.TestCase):
    def test_policy_controls_headers_templates_and_confidence_bands(self):
        service = CausalDigestService(
            policy=CausalDigestPolicy(
                character_digest_header="STANCE",
                beliefs_header="BELIEVES",
                debts_header="OWES",
                incidents_header="OPEN",
                belief_line_template="B[{band}]{content}{doubt_suffix}",
                debt_line_template="D[{status_text}]{reason}",
                incident_line_template="I[{title}]{description}",
                confidence_bands=((0.7, "certain"), (0.0, "vague")),
                doubted_suffix="!shaken",
                debt_pending_status_text="unpaid",
            )
        )
        state = {
            "beliefs": [_belief("watcher", "钟楼有人守夜", 0.9)],
            "help_debts": [
                {
                    "character_id": "watcher",
                    "character_name": "守望者",
                    "status": "pending",
                    "reason": "玩家替我挡下追兵",
                }
            ],
            "incidents": [
                {
                    "title": "争议",
                    "description": "尚无定论",
                    "status": "active",
                    "involved_character_ids": ["watcher"],
                }
            ],
        }

        digest = service.character_digest(state, "watcher")

        self.assertIn("STANCE", digest)
        self.assertIn("BELIEVES", digest)
        self.assertIn("B[certain]钟楼有人守夜", digest)
        self.assertIn("OWES", digest)
        self.assertIn("D[unpaid]玩家替我挡下追兵", digest)
        self.assertIn("OPEN", digest)
        self.assertIn("I[争议]尚无定论", digest)

    def test_policy_controls_state_keys(self):
        service = CausalDigestService(
            policy=CausalDigestPolicy(
                beliefs_key="beliefs_v2",
                help_debts_key="owed_help",
                incidents_key="open_incidents",
                belief_character_id_key="actor",
                belief_content_key="text",
                belief_confidence_key="certainty",
                debt_character_id_key="actor",
                debt_reason_key="why",
                debt_status_key="debt_state",
                debt_pending_status="owed",
                incident_status_key="incident_state",
                incident_active_status="open",
                incident_involved_character_ids_key="actors",
            )
        )
        state = {
            "beliefs_v2": [{"actor": "elder", "text": "档案室被动过", "certainty": 0.8}],
            "owed_help": [{"actor": "elder", "why": "玩家送回钥匙", "debt_state": "owed"}],
            "open_incidents": [
                {
                    "title": "钥匙争议",
                    "description": "谁拿走了钥匙还没定论",
                    "incident_state": "open",
                    "actors": ["elder"],
                }
            ],
        }

        digest = service.character_digest(state, "elder")

        self.assertIn("档案室被动过", digest)
        self.assertIn("玩家送回钥匙", digest)
        self.assertIn("钥匙争议", digest)

    def test_policy_controls_section_limits(self):
        service = CausalDigestService(
            policy=CausalDigestPolicy(belief_limit=1, debt_limit=1, incident_limit=1)
        )
        state = {
            "beliefs": [
                _belief("watcher", "第一条信念", 0.9),
                _belief("watcher", "第二条信念", 0.8),
            ],
            "help_debts": [
                {"character_id": "watcher", "status": "pending", "reason": "第一次帮忙"},
                {"character_id": "watcher", "status": "pending", "reason": "第二次帮忙"},
            ],
            "incidents": [
                {
                    "title": "事端一",
                    "description": "描述一",
                    "status": "active",
                    "involved_character_ids": ["watcher"],
                },
                {
                    "title": "事端二",
                    "description": "描述二",
                    "status": "active",
                    "involved_character_ids": ["watcher"],
                },
            ],
        }

        digest = service.character_digest(state, "watcher")

        self.assertIn("第一条信念", digest)
        self.assertNotIn("第二条信念", digest)
        self.assertIn("第一次帮忙", digest)
        self.assertNotIn("第二次帮忙", digest)
        self.assertIn("事端一", digest)
        self.assertNotIn("事端二", digest)

    def test_digest_is_scoped_to_the_holding_character(self):
        service = CausalDigestService()
        state = {
            "beliefs": [
                _belief("watcher", "守望者的信念", 0.7),
                _belief("elder", "长老的信念", 0.7),
            ],
            "help_debts": [
                {"character_id": "elder", "status": "pending", "reason": "长老欠的人情"},
            ],
            "incidents": [
                {
                    "title": "只牵连长老",
                    "description": "描述",
                    "status": "active",
                    "involved_character_ids": ["elder"],
                }
            ],
        }

        digest = service.character_digest(state, "watcher")

        self.assertIn("守望者的信念", digest)
        self.assertNotIn("长老的信念", digest)
        self.assertNotIn("长老欠的人情", digest)
        self.assertNotIn("只牵连长老", digest)

    def test_doubted_belief_is_marked_and_ordered_by_confidence(self):
        service = CausalDigestService()
        state = {
            "beliefs": [
                _belief("watcher", "低确信的说法", 0.2),
                _belief("watcher", "被否认的说法", 0.25, status="doubted"),
                _belief("watcher", "高确信的说法", 0.9),
            ]
        }

        digest = service.character_digest(state, "watcher")
        lines = digest.splitlines()

        self.assertLess(
            next(i for i, line in enumerate(lines) if "高确信的说法" in line),
            next(i for i, line in enumerate(lines) if "低确信的说法" in line),
        )
        doubted_line = next(line for line in lines if "被否认的说法" in line)
        self.assertIn("动摇", doubted_line)
        steady_line = next(line for line in lines if "高确信的说法" in line)
        self.assertNotIn("动摇", steady_line)
        self.assertIn("几乎确信", steady_line)

    def test_collapsed_and_settled_entries_are_omitted(self):
        service = CausalDigestService()
        state = {
            "beliefs": [_belief("watcher", "已彻底崩塌的说法", 0.0, status="doubted")],
            "help_debts": [
                {"character_id": "watcher", "status": "repaid", "reason": "已经回报过的人情"},
            ],
            "incidents": [
                {
                    "title": "已了结",
                    "description": "描述",
                    "status": "resolved",
                    "involved_character_ids": ["watcher"],
                }
            ],
        }

        digest = service.character_digest(state, "watcher")

        self.assertEqual(digest, "")

    def test_recalled_debt_still_surfaces_as_unsettled(self):
        service = CausalDigestService()
        state = {
            "help_debts": [
                {"character_id": "watcher", "status": "recalled", "reason": "玩家的旧恩"},
            ]
        }

        digest = service.character_digest(state, "watcher")

        self.assertIn("玩家的旧恩", digest)
        self.assertIn("仍未了结", digest)

    def test_missing_state_and_character_degrade_to_empty(self):
        service = CausalDigestService()

        self.assertEqual(service.character_digest(None, "watcher"), "")
        self.assertEqual(service.character_digest({}, "watcher"), "")
        self.assertEqual(service.character_digest({"beliefs": [_belief("w", "x", 0.9)]}, ""), "")
        self.assertEqual(service.session_digest(None), "")

    def test_malformed_entries_are_skipped_without_raising(self):
        service = CausalDigestService()
        state = {
            "beliefs": [
                None,
                "not-a-dict",
                {"character_id": "watcher", "content": "", "confidence": 0.9},
                {"character_id": "watcher", "content": "确信度损坏", "confidence": "bad"},
            ],
            "help_debts": [None, {"character_id": "watcher", "status": "pending", "reason": ""}],
            "incidents": [None, {"status": "active", "involved_character_ids": "not-a-list"}],
        }

        digest = service.character_digest(state, "watcher")

        self.assertIn("确信度损坏", digest)
        self.assertIn("半信半疑", digest)

    def test_session_digest_lists_active_incidents_only(self):
        service = CausalDigestService(
            policy=CausalDigestPolicy(session_digest_header="OPEN CASES", session_incident_limit=2)
        )
        state = {
            "incidents": [
                {"title": "事端一", "description": "描述一", "status": "active"},
                {"title": "已结案", "description": "描述二", "status": "resolved"},
                {"title": "事端三", "description": "描述三", "status": "active"},
                {"title": "事端四", "description": "描述四", "status": "active"},
            ]
        }

        digest = service.session_digest(state)

        self.assertIn("OPEN CASES", digest)
        self.assertIn("事端一", digest)
        self.assertIn("事端三", digest)
        self.assertNotIn("已结案", digest)
        self.assertNotIn("事端四", digest)


class CausalDigestContextIntegrationTests(unittest.TestCase):
    def test_dialogue_context_carries_the_speaking_character_digest(self):
        db = CausalStateDb(
            causal_state={
                "beliefs": [_belief("watcher", "关于长老：他拿走了档案钥匙", 0.65)],
                "help_debts": [
                    {"character_id": "watcher", "status": "pending", "reason": "玩家替我挡下追兵"}
                ],
            }
        )
        service = ContextBuilderService(db)

        context = service.build_dialogue_context("session-1", "watcher", "长老到底做了什么？")

        self.assertIn("当前认知与牵连", context["causal_digest"])
        self.assertIn("他拿走了档案钥匙", context["causal_digest"])
        self.assertIn("玩家替我挡下追兵", context["causal_digest"])

    def test_digest_stays_out_of_the_memory_retrieval_text(self):
        db = CausalStateDb(
            causal_state={"beliefs": [_belief("watcher", "关于长老：他拿走了档案钥匙", 0.65)]}
        )
        service = ContextBuilderService(db)

        context = service.build_dialogue_context("session-1", "watcher", "长老到底做了什么？")

        self.assertNotIn("当前认知与牵连", context["dialogue_context_text"])
        self.assertIn("长老到底做了什么？", context["dialogue_context_text"])

    def test_agent_context_surfaces_session_open_incidents(self):
        db = CausalStateDb(
            causal_state={
                "incidents": [
                    {
                        "title": "关于长老的说法争议",
                        "description": "守望者听玩家说过，但长老当面否认。",
                        "status": "active",
                    }
                ]
            }
        )
        service = ContextBuilderService(db)

        text = service.build_agent_context("session-1", "我再去找长老")

        self.assertIn("未决事端", text)
        self.assertIn("关于长老的说法争议", text)

    def test_session_digest_refreshes_even_when_the_event_brief_is_cached(self):
        """The brief is cached by event signature; an incident opening must still show up."""
        db = CausalStateDb(causal_state={})
        service = ContextBuilderService(db)

        first = service.build_agent_context("session-1", "继续")
        db.causal_state = {
            "incidents": [
                {"title": "新的争议", "description": "刚刚闹起来", "status": "active"}
            ]
        }
        second = service.build_agent_context("session-1", "继续")

        self.assertNotIn("未决事端", first)
        self.assertIn("新的争议", second)

    def test_policy_can_disable_digest_injection(self):
        causal_state = {
            "beliefs": [_belief("watcher", "关于长老：他拿走了档案钥匙", 0.65)],
            "incidents": [{"title": "争议", "description": "描述", "status": "active"}],
        }
        service = ContextBuilderService(
            CausalStateDb(causal_state=causal_state),
            policy=ContextBuilderPolicy(
                causal_digest_enabled=False,
                session_causal_digest_enabled=False,
            ),
        )

        context = service.build_dialogue_context("session-1", "watcher", "长老做了什么？")
        agent_text = service.build_agent_context("session-1", "继续")

        self.assertEqual(context["causal_digest"], "")
        self.assertNotIn("未决事端", agent_text)

    def test_context_survives_a_db_without_session_metadata_support(self):
        class BareDb:
            def get_session_events(self, session_id, limit=50):
                return []

            def get_session_summary(self, session_id):
                return None

            def get_session_recaps(self, session_id, limit=1):
                return []

        service = ContextBuilderService(BareDb())

        context = service.build_dialogue_context("session-1", "watcher", "继续")

        self.assertEqual(context["causal_digest"], "")

    def test_context_survives_a_failing_causal_state_load(self):
        class ExplodingDb(CausalStateDb):
            def get_game_session(self, session_id):
                raise RuntimeError("session store unavailable")

        service = ContextBuilderService(ExplodingDb())

        context = service.build_dialogue_context("session-1", "watcher", "继续")
        agent_text = service.build_agent_context("session-1", "继续")

        self.assertEqual(context["causal_digest"], "")
        self.assertIn("当前玩家输入", agent_text)

    def test_belief_written_by_causality_service_reaches_the_character_prompt(self):
        """End-to-end: the write side's output is readable by the prompt-building read side."""
        causality = CausalityService()
        state = causality.normalize_state({})
        claim = causality.append_claim(
            state,
            speaker_id="player",
            listener_id="watcher",
            listener_name="守望者",
            subject_character_id="elder",
            subject_name="长老",
            content="长老拿走了档案钥匙",
            normalized_content="长老拿走了档案钥匙",
            claim_type="accusation",
            created_turn=1,
            location_id="square",
        )
        causality.append_belief(
            state,
            character_id="watcher",
            content="关于长老：长老拿走了档案钥匙",
            confidence=0.65,
            source_claim_id=claim["id"],
        )
        persisted = causality.metadata_effect(state)["updates"][CAUSAL_STATE_KEY]

        context = ContextBuilderService(
            CausalStateDb(causal_state=persisted)
        ).build_dialogue_context("session-1", "watcher", "长老可信吗？")
        prompt = get_character_response_prompt(
            character_name="守望者",
            description="守夜人",
            background="常年守望钟楼",
            emotion="警惕",
            mood=0.2,
            goals=None,
            memories="无",
            relationships="无",
            player_input="长老可信吗？",
            causal_digest=context["causal_digest"],
        )

        self.assertIn("当前认知与牵连", prompt)
        self.assertIn("长老拿走了档案钥匙", prompt)
        self.assertIn("比较相信", prompt)

    def test_contradicting_a_claim_shows_up_as_a_shaken_belief_in_the_prompt(self):
        causality = CausalityService()
        state = causality.normalize_state({})
        claim = causality.append_claim(
            state,
            speaker_id="player",
            listener_id="watcher",
            listener_name="守望者",
            subject_character_id="elder",
            subject_name="长老",
            content="长老拿走了档案钥匙",
            normalized_content="长老拿走了档案钥匙",
            claim_type="accusation",
            created_turn=1,
            location_id="square",
        )
        causality.append_belief(
            state,
            character_id="watcher",
            content="关于长老：长老拿走了档案钥匙",
            confidence=0.65,
            source_claim_id=claim["id"],
        )
        causality.adjust_beliefs_for_claim(
            state,
            source_claim_id=claim["id"],
            delta=-0.4,
            status="doubted",
        )
        persisted = causality.metadata_effect(state)["updates"][CAUSAL_STATE_KEY]

        digest = ContextBuilderService(
            CausalStateDb(causal_state=persisted)
        ).build_dialogue_context("session-1", "watcher", "你还信我吗？")["causal_digest"]

        self.assertIn("长老拿走了档案钥匙", digest)
        self.assertIn("动摇", digest)
        # 0.65 - 0.4 = 0.25 falls into the weakest band: the accusation barely holds.
        self.assertIn("只是听说，并不确定", digest)


class CharacterPromptDigestTests(unittest.TestCase):
    def test_prompt_omits_the_digest_block_when_there_is_nothing_to_report(self):
        prompt = get_character_response_prompt(
            character_name="守望者",
            description="守夜人",
            background="常年守望钟楼",
            emotion="平静",
            mood=0.5,
            goals=None,
            memories="无",
            relationships="无",
            player_input="你好",
            causal_digest="",
        )

        self.assertNotIn("当前认知与牵连", prompt)
        self.assertIn("【人际关系】", prompt)
        self.assertIn("【会话长期摘要】", prompt)

    def test_prompt_instructs_the_model_to_speak_from_the_digest(self):
        prompt = get_character_response_prompt(
            character_name="守望者",
            description="守夜人",
            background="常年守望钟楼",
            emotion="平静",
            mood=0.5,
            goals=None,
            memories="无",
            relationships="无",
            player_input="你好",
            causal_digest="【当前认知与牵连】\n- （几乎确信）钟楼有人守夜",
        )

        self.assertIn("当前认知与牵连", prompt)
        self.assertIn("主观立场", prompt)


if __name__ == "__main__":
    unittest.main()
