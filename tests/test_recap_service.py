import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.recap import (
        EmptyRecapFallback,
        EmptySummaryFallback,
        RecapFallbackPolicy,
        RecapService,
        StructuredRecap,
        StructuredRecapFallback,
        StructuredSummary,
        StructuredSummaryFallback,
    )
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional recap service dependency missing: {exc.name}") from exc


class StubRecapDB:
    def __init__(self):
        self.events = []
        self.events_after_time = []
        self.recaps = []
        self.summary = None
        self.created_summaries = []
        self.created_recaps = []
        self.session_event_calls = []
        self.events_after_calls = []

    def get_session_events(self, session_id, limit=50):
        self.session_event_calls.append((session_id, limit))
        return self.events

    def get_session_summary(self, session_id):
        return self.summary

    def create_session_summary(self, **kwargs):
        self.created_summaries.append(kwargs)
        self.summary = SimpleNamespace(id="summary-1", **kwargs)
        return self.summary

    def update_session_summary(self, summary):
        self.summary = summary
        return summary

    def get_events_after_time(self, session_id, cutoff_time):
        self.events_after_calls.append((session_id, cutoff_time))
        return self.events_after_time

    def create_session_recap(self, **kwargs):
        recap = SimpleNamespace(id=f"recap-{len(self.created_recaps) + 1}", **kwargs)
        self.created_recaps.append(kwargs)
        self.recaps.insert(0, recap)
        return recap

    def get_session_recaps(self, session_id, limit=10):
        return self.recaps[:limit]


class FakeStructuredGenerator:
    def __init__(self, outputs=None, error=None):
        self.outputs = list(outputs or [])
        self.error = error
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type, output_type, output_retries=3):
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model_type": model_type,
                "output_type": output_type,
                "output_retries": output_retries,
            }
        )
        if self.error:
            raise self.error
        return self.outputs.pop(0)


class RecapServicePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_summary_uses_injected_fallback_policy(self):
        db = StubRecapDB()
        policy = RecapFallbackPolicy(
            empty_summary=EmptySummaryFallback(
                narrative_summary="还没有可记录的行动。",
                emotional_arc="等待第一步",
                key_themes=("准备", "抉择"),
            )
        )

        summary = await RecapService(db=db, fallback_policy=policy).generate_session_summary("s1")

        self.assertEqual(summary.narrative_summary, "还没有可记录的行动。")
        self.assertEqual(summary.emotional_arc, "等待第一步")
        self.assertEqual(summary.key_themes, ["准备", "抉择"])
        self.assertEqual(db.created_summaries[0]["total_events"], 0)

    async def test_empty_recap_uses_injected_fallback_policy_and_title_override(self):
        db = StubRecapDB()
        policy = RecapFallbackPolicy(
            empty_recap=EmptyRecapFallback(
                title="序章",
                summary="世界已经准备好，等待玩家行动。",
                key_events=("世界载入", "角色就位"),
            )
        )
        service = RecapService(db=db, fallback_policy=policy)

        recap = await service.generate_recap("s1")
        titled_recap = await service.generate_recap("s1", title="手动标题")

        self.assertEqual(recap.title, "序章")
        self.assertEqual(recap.summary, "世界已经准备好，等待玩家行动。")
        self.assertEqual(recap.key_events, ["世界载入", "角色就位"])
        self.assertEqual(titled_recap.title, "手动标题")
        self.assertEqual(titled_recap.summary, "世界已经准备好，等待玩家行动。")

    async def test_structured_llm_fallbacks_use_policy(self):
        event = SimpleNamespace(
            event_type="player_action",
            description="玩家检查旧钟楼。",
            impact_level=7,
        )
        policy = RecapFallbackPolicy(
            structured_summary=StructuredSummaryFallback(
                narrative_summary="备用长期摘要。",
                emotional_arc="逐渐紧张",
                key_themes=("钟楼", "疑问"),
            ),
            structured_recap=StructuredRecapFallback(
                title="备用回顾",
                summary="调查推进了一步。",
                character_developments=({"character_id": "watchman", "change": "更加警惕"},),
            ),
        )
        service = RecapService(
            db=StubRecapDB(),
            fallback_policy=policy,
            structured_generator=FakeStructuredGenerator(error=RuntimeError("no model")),
        )

        summary = await service._generate_structured_summary_content([event])
        recap = await service._generate_structured_recap_content([event])

        self.assertEqual(summary.narrative_summary, "备用长期摘要。")
        self.assertEqual(summary.key_themes, ["钟楼", "疑问"])
        self.assertEqual(recap.title, "备用回顾")
        self.assertEqual(recap.summary, "调查推进了一步。")
        self.assertEqual(recap.character_developments[0]["change"], "更加警惕")

    async def test_structured_generator_supplies_summary_and_recap_content(self):
        event = SimpleNamespace(
            event_type="dialogue",
            description="守望者透露钟楼旧事故。",
            impact_level=8,
        )
        generator = FakeStructuredGenerator(
            outputs=[
                StructuredSummary(
                    narrative_summary="玩家获得了钟楼旧事故线索。",
                    emotional_arc="从疑惑转向警觉",
                    key_themes=["钟楼", "记忆"],
                ),
                StructuredRecap(
                    title="钟楼线索",
                    summary="守望者的证词改变了调查方向。",
                    character_developments=[{"character_id": "watchman", "change": "透露旧事故"}],
                ),
            ]
        )
        service = RecapService(db=StubRecapDB(), structured_generator=generator)

        summary = await service._generate_structured_summary_content([event])
        recap = await service._generate_structured_recap_content([event], title_provided="手动回顾")

        self.assertEqual(summary.narrative_summary, "玩家获得了钟楼旧事故线索。")
        self.assertEqual(recap.title, "手动回顾")
        self.assertEqual(recap.character_developments[0]["change"], "透露旧事故")
        self.assertEqual(generator.calls[0]["output_type"], StructuredSummary)
        self.assertEqual(generator.calls[1]["output_type"], StructuredRecap)
        self.assertEqual(generator.calls[0]["model_type"], "sub")

    async def test_policy_controls_structured_prompt_windows_and_retries(self):
        events = [
            SimpleNamespace(event_type="story", description="旧事件", impact_level=3),
            SimpleNamespace(event_type="dialogue", description="中间事件", impact_level=5),
            SimpleNamespace(event_type="player_action", description="最新事件", impact_level=8),
        ]
        generator = FakeStructuredGenerator(
            outputs=[
                StructuredSummary(
                    narrative_summary="摘要",
                    emotional_arc="推进",
                    key_themes=["线索"],
                ),
                StructuredRecap(
                    title="回顾",
                    summary="提要",
                    character_developments=[],
                ),
            ]
        )
        policy = RecapFallbackPolicy(
            summary_prompt_event_limit=2,
            recap_prompt_event_limit=1,
            structured_output_retries=7,
            structured_summary_model_type="summary-model",
            structured_recap_model_type="recap-model",
        )
        service = RecapService(
            db=StubRecapDB(),
            fallback_policy=policy,
            structured_generator=generator,
        )

        await service._generate_structured_summary_content(events)
        await service._generate_structured_recap_content(events)

        self.assertNotIn("旧事件", generator.calls[0]["prompt"])
        self.assertIn("中间事件", generator.calls[0]["prompt"])
        self.assertIn("最新事件", generator.calls[0]["prompt"])
        self.assertNotIn("中间事件", generator.calls[1]["prompt"])
        self.assertIn("最新事件", generator.calls[1]["prompt"])
        self.assertEqual(generator.calls[0]["output_retries"], 7)
        self.assertEqual(generator.calls[1]["output_retries"], 7)
        self.assertEqual(generator.calls[0]["model_type"], "summary-model")
        self.assertEqual(generator.calls[1]["model_type"], "recap-model")

    def test_policy_controls_prompt_preview_lengths(self):
        policy = RecapFallbackPolicy(
            failed_prompt_preview_chars=4,
            recap_prompt_preview_chars=2,
            prompt_preview_suffix="<more>",
        )

        self.assertEqual(policy.prompt_preview("abcdef", policy.failed_prompt_preview_chars), "abcd<more>")
        self.assertEqual(policy.prompt_preview("abcdef", policy.recap_prompt_preview_chars), "ab<more>")
        self.assertEqual(policy.prompt_preview("abcdef", 0), "<more>")

    async def test_policy_controls_key_event_threshold_and_limit(self):
        events = [
            SimpleNamespace(description="低影响", impact_level=3),
            SimpleNamespace(description="中影响", impact_level=5),
            SimpleNamespace(description="高影响", impact_level=9),
            SimpleNamespace(description="次高影响", impact_level=7),
        ]
        service = RecapService(
            db=StubRecapDB(),
            fallback_policy=RecapFallbackPolicy(
                key_event_impact_threshold=5,
                max_key_events=2,
            ),
            structured_generator=FakeStructuredGenerator(),
        )

        key_events = await service._extract_key_events(events)

        self.assertEqual(key_events, ["高影响", "次高影响"])

    async def test_auto_contextual_recap_uses_policy_plan(self):
        class CapturingRecapService(RecapService):
            async def generate_recap(self, session_id, title=None, time_range_hours=24):
                self.generated = (session_id, title, time_range_hours)
                return SimpleNamespace(session_id=session_id, title=title, time_range_hours=time_range_hours)

        now = datetime.now(timezone.utc)
        db = StubRecapDB()
        db.events = [
            SimpleNamespace(created_at=now - timedelta(hours=1)),
            SimpleNamespace(created_at=now - timedelta(hours=2)),
        ]
        policy = RecapFallbackPolicy(
            contextual_recent_window_hours=4,
            active_recent_event_threshold=2,
            active_recent_title="密集进展",
            active_recent_time_range_hours=4,
            contextual_event_history_limit=12,
        )
        service = CapturingRecapService(db=db, fallback_policy=policy)

        recap = await service.auto_generate_contextual_recap("s1")

        self.assertEqual(service.generated, ("s1", "密集进展", 4))
        self.assertEqual(recap.title, "密集进展")
        self.assertEqual(db.session_event_calls, [("s1", 12)])


if __name__ == "__main__":
    unittest.main()
