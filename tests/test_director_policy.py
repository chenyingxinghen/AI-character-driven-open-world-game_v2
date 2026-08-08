import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.director import (
        DefaultStoryBeat,
        DirectorContext,
        DirectorGenerationPolicy,
        DirectorPacingPolicy,
        DirectorService,
        StoryOutlineFallbackPolicy,
    )
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional director service dependency missing: {exc.name}") from exc


class StubDirectorDB:
    def __init__(self):
        self.saved_beats = []
        self.metadata_updates = []

    def get_session_story_beats(self, session_id, include_completed=True):
        return []

    def save_story_beat(self, **kwargs):
        self.saved_beats.append(kwargs)
        return SimpleNamespace(**kwargs)

    def update_session_metadata(self, session_id, updates):
        self.metadata_updates.append((session_id, updates))


class FakeTextGenerator:
    def __init__(self, output="", error=None):
        self.output = output
        self.error = error
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type):
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model_type": model_type,
            }
        )
        if self.error:
            raise self.error
        return self.output


class DirectorPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_generation_policy_controls_intervention_model_and_parse_tokens(self):
        text_generator = FakeTextGenerator(
            "DECIDE: y\nKIND: atmosphere\nTEXT: Make the square quieter.\nWHY: pacing"
        )
        service = DirectorService(
            db=StubDirectorDB(),
            text_generator=text_generator,
            generation_policy=DirectorGenerationPolicy(
                intervention_decision_model_type="planner",
                intervention_prefix="DECIDE:",
                type_prefix="KIND:",
                content_prefix="TEXT:",
                reason_prefix="WHY:",
                truthy_intervention_values=("y",),
            ),
        )

        decision = await service._generate_intervention_decision(
            DirectorContext(
                session_id="s1",
                player_id="player",
                current_location="clock_square",
            )
        )

        self.assertEqual(text_generator.calls[0]["model_type"], "planner")
        self.assertTrue(decision.should_intervene)
        self.assertEqual(decision.intervention_type, "atmosphere")
        self.assertEqual(decision.content, "Make the square quieter.")
        self.assertEqual(decision.reason, "pacing")

    async def test_generation_policy_controls_story_outline_model(self):
        db = StubDirectorDB()
        text_generator = FakeTextGenerator(
            '{"title":"钟楼案","theme":"mystery","setting":"clock city",'
            '"main_conflict":"午夜钟声抹去证词","acts":[{"title":"开端"}]}'
        )
        service = DirectorService(
            db=db,
            text_generator=text_generator,
            generation_policy=DirectorGenerationPolicy(story_outline_model_type="writer"),
        )

        outline = await service.generate_story_outline(
            "s1",
            theme="clock tower",
            setting="clock city",
        )

        self.assertEqual(text_generator.calls[0]["model_type"], "writer")
        self.assertEqual(outline.title, "钟楼案")
        self.assertEqual(db.metadata_updates[0][1]["story_outline"]["title"], "钟楼案")

    async def test_story_outline_fallback_policy_replaces_default_outline_and_beats(self):
        db = StubDirectorDB()
        policy = StoryOutlineFallbackPolicy(
            title="港口失踪案",
            main_conflict="午夜后抵港的船会抹去货主记忆",
            acts=(
                {"number": 1, "title": "潮门", "summary": "玩家抵达港口并发现账本缺页"},
                {"number": 2, "title": "黑水", "summary": "调查失踪货船与守夜人证词"},
            ),
            initial_beats=(
                DefaultStoryBeat(
                    title="盘问码头向导",
                    description="玩家需要从码头向导处获得第一条船名线索",
                    beat_type="minor",
                    completion_conditions=("talk_to_guide",),
                ),
            ),
        )
        service = DirectorService(
            db=db,
            story_outline_policy=policy,
            text_generator=FakeTextGenerator(error=RuntimeError("no model")),
        )

        outline = await service.generate_story_outline(
            "s1",
            theme="harbor mystery",
            setting="storm port",
        )

        self.assertEqual(outline.title, "港口失踪案")
        self.assertEqual(outline.main_conflict, "午夜后抵港的船会抹去货主记忆")
        self.assertEqual(outline.acts[0]["title"], "潮门")
        self.assertEqual([beat.title for beat in outline.story_beats], ["盘问码头向导"])
        self.assertEqual(db.saved_beats[0]["title"], "盘问码头向导")
        self.assertEqual(db.saved_beats[0]["completion_conditions"], ["talk_to_guide"])
        self.assertEqual(db.metadata_updates[0][0], "s1")
        self.assertEqual(db.metadata_updates[0][1]["story_outline"]["title"], "港口失踪案")

    def test_story_outline_policy_controls_parse_defaults(self):
        service = DirectorService(db=StubDirectorDB(), story_outline_policy=StoryOutlineFallbackPolicy(
            parse_title_template="{theme_title} 调查",
            parse_main_conflict="冲突将在游玩中揭示",
        ))

        outline = service._parse_story_outline_response(
            '{"acts":[{"title":"开端"}]}',
            session_id="s1",
            fallback_theme="clock tower",
            fallback_setting="clock city",
        )

        self.assertEqual(outline.title, "Clock Tower 调查")
        self.assertEqual(outline.main_conflict, "冲突将在游玩中揭示")
        self.assertEqual(outline.acts[0]["title"], "开端")

    async def test_story_outline_policy_controls_parse_and_metadata_contract(self):
        db = StubDirectorDB()
        text_generator = FakeTextGenerator(
            '{"name":"潮汐档案","genre":"mystery","place":"storm port",'
            '"conflict":"退潮会暴露失踪船只","chapters":['
            '{"idx":2,"heading":"雾港","body":"玩家抵达港口","setpieces":["灯塔熄灭"]}],'
            '"cast":["守夜人"],"milestones":['
            '{"name":"检查灯塔","body":"确认灯塔为何熄灭","kind":"major","done_when":"inspect_lighthouse"}],'
            '"act":2}'
        )
        service = DirectorService(
            db=db,
            text_generator=text_generator,
            story_outline_policy=StoryOutlineFallbackPolicy(
                metadata_key="outline_state",
                title_key="name",
                theme_key="genre",
                setting_key="place",
                main_conflict_key="conflict",
                acts_key="chapters",
                story_beats_keys=("milestones",),
                key_characters_key="cast",
                current_act_key="act",
                act_number_key="idx",
                act_title_key="heading",
                act_summary_keys=("body",),
                act_output_number_key="idx",
                act_output_title_key="heading",
                act_output_summary_key="body",
                act_passthrough_list_keys=("setpieces",),
                beat_title_key="name",
                beat_description_keys=("body",),
                beat_type_keys=("kind",),
                beat_completion_condition_keys=("done_when",),
            ),
        )

        outline = await service.generate_story_outline(
            "s1",
            theme="fallback theme",
            setting="fallback setting",
        )

        self.assertEqual(outline.title, "潮汐档案")
        self.assertEqual(outline.theme, "mystery")
        self.assertEqual(outline.setting, "storm port")
        self.assertEqual(outline.main_conflict, "退潮会暴露失踪船只")
        self.assertEqual(outline.current_act, 2)
        self.assertEqual(outline.key_characters, ["守夜人"])
        self.assertEqual(outline.acts[0], {
            "idx": 2,
            "heading": "雾港",
            "body": "玩家抵达港口",
            "setpieces": ["灯塔熄灭"],
        })
        self.assertEqual(db.saved_beats[0]["title"], "检查灯塔")
        self.assertEqual(db.saved_beats[0]["description"], "确认灯塔为何熄灭")
        self.assertEqual(db.saved_beats[0]["beat_type"], "major")
        self.assertEqual(db.saved_beats[0]["completion_conditions"], ["inspect_lighthouse"])
        self.assertEqual(db.metadata_updates[0][1]["outline_state"]["title"], "潮汐档案")
        self.assertEqual(db.metadata_updates[0][1]["outline_state"]["acts"][0]["heading"], "雾港")
        self.assertNotIn("story_outline", db.metadata_updates[0][1])
        self.assertNotIn("title", outline.acts[0])
        self.assertNotIn("summary", outline.acts[0])

    def test_pacing_policy_controls_tension_and_recommendations(self):
        service = DirectorService(
            db=StubDirectorDB(),
            pacing_policy=DirectorPacingPolicy(
                base_tension=0.1,
                tension_keywords=("omen",),
                keyword_tension_increment=0.2,
                negative_emotion_keys=("panic",),
                negative_emotion_weight=0.5,
                max_tension=0.9,
                high_tension_threshold=0.8,
                low_tension_threshold=0.25,
                recent_major_beat_window=2,
                major_beat_type="turning_point",
                high_tension_pacing="pause",
                low_tension_pacing="accelerate",
                default_pacing="steady",
            ),
        )

        tension = service.calculate_tension(
            recent_events=["An omen appears.", "A quiet conversation."],
            character_emotions={"panic": 0.6, "joy": 1.0},
        )

        self.assertAlmostEqual(tension, 0.6)
        self.assertEqual(service.recommend_pacing(0.85, []), "pause")
        self.assertEqual(service.recommend_pacing(0.2, ["minor", "minor"]), "accelerate")
        self.assertEqual(service.recommend_pacing(0.2, ["minor", "turning_point"]), "steady")


if __name__ == "__main__":
    unittest.main()
