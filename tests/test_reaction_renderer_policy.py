import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.followup_actions import (
    SUGGEST_DIALOGUE,
    SUGGEST_GUIDANCE,
    SUGGEST_MOVEMENT,
    SUGGEST_OBSERVATION,
    SUGGEST_RELATIONSHIP,
    SUGGEST_STATUS,
)
from app.services.reaction_renderer import ReactionRenderPolicy, ReactionRenderer


class ReactionRenderPolicyTests(unittest.TestCase):
    def test_render_policy_controls_followup_options_and_empty_response(self):
        renderer = ReactionRenderer(
            render_policy=ReactionRenderPolicy(
                followup_option_limit=2,
                followup_header="最近行动",
                empty_response_text="没有新的反馈。",
                option_template="({index}) {text}",
            )
        )

        rendered = renderer.render(
            SimpleNamespace(response=""),
            {
                "response_fragment": "你听见钟声。",
                "followup_actions": [
                    {"text": "查看钟楼"},
                    {"text": "询问守夜人"},
                    {"text": "前往市场"},
                ],
            },
        )

        self.assertIn("最近行动", rendered.response)
        self.assertIn("(1) 查看钟楼", rendered.response)
        self.assertIn("(2) 询问守夜人", rendered.response)
        self.assertNotIn("前往市场", rendered.response)

        empty = renderer.render(SimpleNamespace(response=""), {})

        self.assertEqual(empty.response, "没有新的反馈。")

    def test_render_policy_controls_default_followup_text(self):
        renderer = ReactionRenderer(
            render_policy=ReactionRenderPolicy(
                unknown_location_reason_text="scan exits",
                observation_action_text="survey area",
                dialogue_default_target="someone nearby",
                dialogue_action_template="talk to {target}",
                movement_action_template="move to {target}",
                guidance_action_text="show guidance",
                status_action_template="status for {target}",
                relationship_action_template="relationship with {target}",
            )
        )

        self.assertEqual(
            renderer.followup_text({"reason": "unknown_location"}),
            "scan exits",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_OBSERVATION}),
            "survey area",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_DIALOGUE}),
            "talk to someone nearby",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_MOVEMENT, "target_location_name": "Market"}),
            "move to Market",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_GUIDANCE}),
            "show guidance",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_STATUS, "target_character_name": "Mira"}),
            "status for Mira",
        )
        self.assertEqual(
            renderer.followup_text({"type": SUGGEST_RELATIONSHIP, "target_character_id": "mira"}),
            "relationship with mira",
        )


if __name__ == "__main__":
    unittest.main()
