import unittest
from types import SimpleNamespace

from app.services.context_builder import ContextBuilderPolicy, ContextBuilderService
from app.services.reaction_renderer import ReactionRenderer


class StubDb:
    def __init__(self):
        self.events = []
        self.summary = None
        self.recaps = []
        self.event_limits = []
        self.recap_limits = []

    def get_session_events(self, session_id, limit=50):
        self.event_limits.append(limit)
        return self.events[:limit]

    def get_session_summary(self, session_id):
        return self.summary

    def get_session_recaps(self, session_id, limit=1):
        self.recap_limits.append(limit)
        return self.recaps[:limit]


class ContextBuilderTests(unittest.TestCase):
    def test_policy_controls_default_fetch_limits(self):
        db = StubDb()
        service = ContextBuilderService(
            db,
            policy=ContextBuilderPolicy(
                default_agent_recent_event_limit=3,
                default_dialogue_recent_event_limit=5,
                latest_recap_limit=2,
            ),
        )

        service.build_agent_context("session-1", "继续")
        service.build_dialogue_context("session-1", "watcher", "继续")

        self.assertEqual(db.event_limits, [3, 5])
        self.assertEqual(db.recap_limits, [2, 2])

    def test_explicit_event_limits_override_policy_defaults(self):
        db = StubDb()
        service = ContextBuilderService(
            db,
            policy=ContextBuilderPolicy(
                default_agent_recent_event_limit=3,
                default_dialogue_recent_event_limit=5,
            ),
        )

        service.build_agent_context("session-1", "继续", recent_event_limit=7)
        service.build_dialogue_context(
            "session-1",
            "watcher",
            "继续",
            recent_event_limit=9,
        )

        self.assertEqual(db.event_limits, [7, 9])

    def test_policy_controls_default_event_contracts_headers_and_templates(self):
        db = StubDb()
        db.summary = SimpleNamespace(narrative_summary="长期摘要")
        db.recaps = [SimpleNamespace(title="上一幕", summary="前情")]
        db.events = [
            SimpleNamespace(
                id="e3",
                event_type="gm_turn",
                description="守望者提到钟楼。",
                involved_character_ids=["watcher"],
                story_data={
                    "result": {
                        "actions": [
                            {"text": "追问钟楼"},
                        ],
                    },
                },
            ),
            SimpleNamespace(
                id="e2",
                event_type="hero_turn",
                description="钟楼在哪里？",
                involved_character_ids=["player"],
                story_data={},
            ),
            SimpleNamespace(
                id="e1",
                event_type="world_delta",
                description="雾气压低。",
                involved_character_ids=["world"],
                story_data={},
            ),
        ]
        service = ContextBuilderService(
            db,
            policy=ContextBuilderPolicy(
                player_action_event_type="hero_turn",
                npc_action_event_type="gm_turn",
                world_event_type="world_delta",
                session_summary_header="SUMMARY",
                latest_recap_header="RECAP",
                recent_events_header="EVENTS",
                recent_playable_actions_header="ACTIONS",
                agent_current_input_header="INPUT",
                recent_dialogue_header="DIALOGUE",
                player_current_speech_header="SPEECH",
                session_summary_template="{header}: {summary}",
                latest_recap_template="{header}: {title}/{summary}",
                player_event_template="P>{description}",
                npc_event_template="N>{description}",
                world_event_template="W>{description}",
                player_dialogue_template="PD>{description}",
                npc_dialogue_template="ND>{description}",
                playable_option_template="({index}) {text}",
                game_action_result_key="result",
                followup_actions_key="actions",
            ),
        )

        agent_context = service.build_agent_context("session-1", "继续")
        dialogue_context = service.build_dialogue_context("session-1", "watcher", "继续")

        self.assertIn("SUMMARY: 长期摘要", agent_context)
        self.assertIn("RECAP: 上一幕/前情", agent_context)
        self.assertIn("EVENTS", agent_context)
        self.assertIn("W>雾气压低。", agent_context)
        self.assertIn("P>钟楼在哪里？", agent_context)
        self.assertIn("N>守望者提到钟楼。", agent_context)
        self.assertIn("ACTIONS", agent_context)
        self.assertIn("(1) 追问钟楼", agent_context)
        self.assertIn("INPUT\n继续", agent_context)
        self.assertIn("DIALOGUE", dialogue_context["dialogue_context_text"])
        self.assertIn("PD>钟楼在哪里？", dialogue_context["dialogue_context_text"])
        self.assertIn("ND>守望者提到钟楼。", dialogue_context["dialogue_context_text"])
        self.assertIn("SPEECH\n继续", dialogue_context["dialogue_context_text"])

    def test_policy_controls_rendered_context_windows(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e3",
                event_type="npc_action",
                description="Watcher: 第三条线索。",
                involved_character_ids=["watcher"],
                story_data={
                    "game_action_result": {
                        "followup_actions": [
                            {"type": "suggest_dialogue", "target_character_id": "watcher", "target_character_name": "守望者"},
                            {"type": "suggest_movement", "target_location_id": "bell_tower", "target_location_name": "钟楼"},
                        ],
                    },
                },
            ),
            SimpleNamespace(
                id="e2",
                event_type="npc_action",
                description="Watcher: 第二条线索。",
                involved_character_ids=["watcher"],
                story_data={},
            ),
            SimpleNamespace(
                id="e1",
                event_type="player_action",
                description="第一条追问。",
                involved_character_ids=["tester"],
                story_data={},
            ),
        ]
        service = ContextBuilderService(
            db,
            policy=ContextBuilderPolicy(
                rendered_recent_event_limit=1,
                character_dialogue_limit=1,
                playable_action_limit=1,
            ),
        )

        agent_context = service.build_agent_context("session-1", "继续")
        dialogue_context = service.build_dialogue_context("session-1", "watcher", "继续")

        self.assertIn("Watcher: 第三条线索。", agent_context)
        self.assertNotIn("第二条线索", agent_context)
        self.assertIn("1. 与守望者交谈，获取更多线索", agent_context)
        self.assertNotIn("2. 前往钟楼", agent_context)
        self.assertEqual(dialogue_context["recent_dialogue"], ["- 对方：Watcher: 第三条线索。"])

    def test_custom_event_renderer_can_add_context_event_type(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e1",
                event_type="memory_event",
                description="守望者记起旧钟楼的暗号。",
                involved_character_ids=["watcher"],
            ),
        ]
        service = ContextBuilderService(
            db,
            event_renderers={
                "memory_event": lambda event: f"- 记忆线索：{event.description}",
            },
        )

        text = service.build_agent_context("session-1", "继续追问")

        self.assertIn("记忆线索：守望者记起旧钟楼的暗号。", text)

    def test_custom_reaction_renderer_formats_recent_playable_options(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e1",
                event_type="npc_action",
                description="你发现一枚符号。",
                involved_character_ids=["dungeon_master"],
                story_data={
                    "game_action_result": {
                        "followup_actions": [
                            {"type": "inspect_clue", "target": "门上的符号"},
                        ],
                    },
                },
            ),
        ]
        renderer = ReactionRenderer(
            action_formatters={
                "inspect_clue": lambda action: f"检查{action['target']}的证据",
            },
        )
        service = ContextBuilderService(db, reaction_renderer=renderer)

        text = service.build_agent_context("session-1", "1")

        self.assertIn("最近可选行动", text)
        self.assertIn("1. 检查门上的符号的证据", text)

    def test_custom_dialogue_extractor_can_add_character_context_event_type(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e2",
                event_type="memory_event",
                description="守望者想起旧钟楼曾经停摆。",
                involved_character_ids=["watcher"],
                story_data={"memory_type": "clue"},
            ),
            SimpleNamespace(
                id="e1",
                event_type="world_event",
                description="钟楼方向传来风声。",
                involved_character_ids=["world"],
                story_data={},
            ),
        ]
        service = ContextBuilderService(
            db,
            dialogue_extractors={
                "memory_event": lambda event, character_id: (
                    f"- 记忆线索：{event.description}"
                    if character_id in event.involved_character_ids
                    else None
                ),
            },
        )

        context = service.build_dialogue_context("session-1", "watcher", "继续回忆")

        self.assertIn("记忆线索：守望者想起旧钟楼曾经停摆。", context["dialogue_context_text"])
        self.assertEqual(context["recent_dialogue"], ["- 记忆线索：守望者想起旧钟楼曾经停摆。"])

    def test_custom_playable_action_extractor_can_add_option_event_type(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e1",
                event_type="choice_event",
                description="你可以检查证物。",
                involved_character_ids=["watcher"],
                story_data={
                    "actions": [
                        {"type": "inspect_clue", "target": "铜钥匙"},
                    ],
                },
            ),
        ]
        renderer = ReactionRenderer(
            action_formatters={
                "inspect_clue": lambda action: f"检查{action['target']}上的刻痕",
            },
        )
        service = ContextBuilderService(
            db,
            reaction_renderer=renderer,
            playable_action_extractors={
                "choice_event": lambda event: event.story_data.get("actions") or [],
            },
        )

        text = service.build_agent_context("session-1", "1")

        self.assertIn("最近可选行动", text)
        self.assertIn("1. 检查铜钥匙上的刻痕", text)

    def test_build_agent_context_includes_summary_recap_and_recent_events(self):
        db = StubDb()
        db.summary = SimpleNamespace(narrative_summary="你与守望者建立了初步信任。")
        db.recaps = [SimpleNamespace(title="广场初遇", summary="你在广场打听到钟楼的线索。")]
        db.events = [
            SimpleNamespace(id="e3", event_type="npc_action", description="守望者压低声音，说钟楼今晚会响。", involved_character_ids=["watcher"]),
            SimpleNamespace(id="e2", event_type="player_action", description="钟楼有什么问题？", involved_character_ids=["tester"]),
            SimpleNamespace(id="e1", event_type="world_event", description="晚风穿过广场，钟声隐约可闻。", involved_character_ids=["world"]),
        ]

        service = ContextBuilderService(db)
        text = service.build_agent_context("session-1", "我去钟楼看看")

        self.assertIn("会话长期摘要", text)
        self.assertIn("最近前情提要", text)
        self.assertIn("玩家：钟楼有什么问题？", text)
        self.assertIn("当前玩家输入", text)

    def test_build_agent_context_includes_recent_structured_playable_options(self):
        db = StubDb()
        db.events = [
            SimpleNamespace(
                id="e2",
                event_type="npc_action",
                description="你环顾四周。",
                involved_character_ids=["dungeon_master"],
                story_data={
                    "game_action_result": {
                        "followup_actions": [
                            {"type": "suggest_dialogue", "target_character_id": "watcher", "target_character_name": "守望者"},
                            {"type": "suggest_movement", "target_location_id": "bell_tower", "target_location_name": "钟楼"},
                        ],
                    },
                },
            ),
            SimpleNamespace(
                id="e1",
                event_type="player_action",
                description="观察周围",
                involved_character_ids=["tester"],
                story_data={},
            ),
        ]

        service = ContextBuilderService(db)
        text = service.build_agent_context("session-1", "1")

        self.assertIn("最近可选行动", text)
        self.assertIn("1. 与守望者交谈，获取更多线索", text)
        self.assertIn("2. 前往钟楼", text)

    def test_build_dialogue_context_filters_recent_dialogue_for_target_character(self):
        db = StubDb()
        db.summary = SimpleNamespace(narrative_summary="你正在试探守望者是否隐瞒事实。")
        db.recaps = [SimpleNamespace(title="试探", summary="你怀疑守望者知道更多。")]
        db.events = [
            SimpleNamespace(id="e4", event_type="npc_action", description="Guide: 我不知道你在说什么。", involved_character_ids=["guide"]),
            SimpleNamespace(id="e3", event_type="player_action", description="你刚才为什么沉默？", involved_character_ids=["tester"]),
            SimpleNamespace(id="e2", event_type="npc_action", description="Watcher: 这件事最好别在这里谈。", involved_character_ids=["watcher"]),
            SimpleNamespace(id="e1", event_type="world_event", description="喷泉边的人群渐渐散去。", involved_character_ids=["world"]),
        ]

        service = ContextBuilderService(db)
        context = service.build_dialogue_context("session-1", "watcher", "告诉我钟楼的事")

        self.assertIn("最近相关对话", context["dialogue_context_text"])
        self.assertTrue(any("Watcher" in line for line in context["recent_dialogue"]))
        self.assertFalse(any("Guide" in line for line in context["recent_dialogue"]))


if __name__ == "__main__":
    unittest.main()
