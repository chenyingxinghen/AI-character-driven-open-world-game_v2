import unittest
from types import SimpleNamespace

from app.services.context_builder import ContextBuilderService


class StubDb:
    def __init__(self):
        self.events = []
        self.summary = None
        self.recaps = []

    def get_session_events(self, session_id, limit=50):
        return self.events[:limit]

    def get_session_summary(self, session_id):
        return self.summary

    def get_session_recaps(self, session_id, limit=1):
        return self.recaps[:limit]


class ContextBuilderTests(unittest.TestCase):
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
