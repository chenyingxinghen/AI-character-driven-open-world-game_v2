import sys
import unittest
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.dialogue_guidance import (
        DialogueGuidanceFallbackPolicy,
        DialogueGuidancePolicy,
        DialogueGuidanceService,
        GuidanceType,
    )
    from app.services.event_generation import (
        EventGenerationPolicy,
        EventGenerationService,
        EventType,
    )
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional generation policy dependency missing: {exc.name}") from exc


class FakeTextGenerator:
    def __init__(self, output="{}", error=None):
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


class DialogueGuidancePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_fallback_policy_is_used_when_guidance_generation_fails(self):
        text_generator = FakeTextGenerator(error=RuntimeError("no model"))
        service = DialogueGuidanceService(
            fallback_policy=DialogueGuidanceFallbackPolicy(
                guidance_type=GuidanceType.WARNING,
                content="让守望者明确提醒玩家远离钟楼。",
                suggested_tone="紧急",
            ),
            text_generator=text_generator,
        )

        guidance = await service.generate_guidance(
            character_name="守望者",
            current_location="钟楼广场",
            target_outcome="玩家暂时不要进入钟楼",
        )

        self.assertEqual(guidance.guidance_type, GuidanceType.WARNING)
        self.assertEqual(guidance.content, "让守望者明确提醒玩家远离钟楼。")
        self.assertEqual(guidance.suggested_tone, "紧急")
        self.assertEqual(guidance.target_outcome, "玩家暂时不要进入钟楼")
        self.assertEqual(text_generator.calls[0]["model_type"], "sub")

    async def test_guidance_policy_controls_parse_defaults_model_and_prompt_injection(self):
        text_generator = FakeTextGenerator(output="{}")
        service = DialogueGuidanceService(
            guidance_policy=DialogueGuidancePolicy(
                default_guidance_type=GuidanceType.WARNING,
                default_content="先压低声音提醒玩家。",
                default_suggested_tone="谨慎",
                generation_model_type="main",
                guidance_prompt_template="\n[{guidance_type}|{target_outcome}|{content}|{suggested_tone}]",
            ),
            text_generator=text_generator,
        )

        guidance = await service.generate_guidance(
            character_name="守望者",
            current_location="钟楼广场",
            target_outcome="玩家意识到钟楼危险",
        )

        self.assertEqual(guidance.guidance_type, GuidanceType.WARNING)
        self.assertEqual(guidance.content, "先压低声音提醒玩家。")
        self.assertEqual(guidance.suggested_tone, "谨慎")
        self.assertEqual(guidance.target_outcome, "玩家意识到钟楼危险")
        self.assertEqual(text_generator.calls[0]["model_type"], "main")
        self.assertEqual(
            service.apply_guidance_to_prompt("base", guidance),
            f"base\n[{guidance.guidance_type}|玩家意识到钟楼危险|先压低声音提醒玩家。|谨慎]",
        )


class EventGenerationPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_policy_supplies_defaults_for_sparse_event_output(self):
        text_generator = FakeTextGenerator(output="{}")
        service = EventGenerationService(
            generation_policy=EventGenerationPolicy(
                default_title="线索浮现",
                default_description="一个可调查的线索出现在玩家附近。",
                default_player_choices=("检查线索", "询问附近角色"),
            ),
            text_generator=text_generator,
        )

        event = await service.generate_event(
            event_type=EventType.SURPRISE,
            location="钟楼广场",
            context="玩家正在寻找钟楼钥匙",
        )

        self.assertEqual(event.event_type, EventType.SURPRISE)
        self.assertEqual(event.title, "线索浮现")
        self.assertEqual(event.description, "一个可调查的线索出现在玩家附近。")
        self.assertEqual(event.player_choices, ["检查线索", "询问附近角色"])
        self.assertEqual(text_generator.calls[0]["model_type"], "sub")
        self.assertIn("钟楼广场", text_generator.calls[0]["prompt"])

    async def test_policy_controls_model_response_keys_and_list_normalization(self):
        text_generator = FakeTextGenerator(
            output="""{
                "headline": "钟声异动",
                "body": "旧钟楼的影子偏离了太阳方向。",
                "effects": "广场人群开始低声议论",
                "actors": ["守望者", ""],
                "choices": []
            }"""
        )
        service = EventGenerationService(
            generation_policy=EventGenerationPolicy(
                generation_model_type="main",
                title_key="headline",
                description_key="body",
                immediate_effects_key="effects",
                involved_characters_key="actors",
                player_choices_key="choices",
                default_player_choices=("继续观察",),
            ),
            text_generator=text_generator,
        )

        event = await service.generate_event(
            event_type=EventType.ENVIRONMENTAL_CHANGE,
            location="钟楼广场",
            context="玩家正在调查钟声",
        )

        self.assertEqual(text_generator.calls[0]["model_type"], "main")
        self.assertEqual(event.title, "钟声异动")
        self.assertEqual(event.description, "旧钟楼的影子偏离了太阳方向。")
        self.assertEqual(event.immediate_effects, ["广场人群开始低声议论"])
        self.assertEqual(event.involved_characters, ["守望者"])
        self.assertEqual(event.player_choices, ["继续观察"])

    async def test_custom_policy_supplies_failure_event(self):
        text_generator = FakeTextGenerator(error=RuntimeError("no model"))
        service = EventGenerationService(
            generation_policy=EventGenerationPolicy(
                failure_title="事件生成暂停",
                failure_description="当前世界状态暂时没有新的外部事件。",
                failure_player_choices=("继续观察",),
            ),
            text_generator=text_generator,
        )

        event = await service.generate_event(
            event_type=EventType.OPPORTUNITY,
            location="钟楼广场",
            context="玩家等待下一步提示",
        )

        self.assertEqual(event.event_type, EventType.OPPORTUNITY)
        self.assertEqual(event.title, "事件生成暂停")
        self.assertEqual(event.description, "当前世界状态暂时没有新的外部事件。")
        self.assertEqual(event.player_choices, ["继续观察"])


if __name__ == "__main__":
    unittest.main()
