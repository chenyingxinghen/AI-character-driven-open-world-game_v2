import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.action_plan import ActionPlanBuilder, ActionPlanPolicy
from app.services.intent import IntentClassification, SubAction


class ActionPlanPolicyTests(unittest.TestCase):
    def test_plan_policy_controls_target_selection_decision(self):
        builder = ActionPlanBuilder(
            plan_policy=ActionPlanPolicy(
                target_selection_constraint_key="needs_selection",
                movement_target_tool_name="select_exit",
                movement_target_type="exit",
                movement_target_purpose="Pick an exit before moving",
            )
        )
        intent = IntentClassification(
            input_text="离开这里",
            action_type="action",
            intent="movement",
            confidence=80,
        )

        plan = builder.build(intent, SimpleNamespace(mode="free"), source="test").model_dump()

        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "select_exit")
        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Pick an exit before moving")
        self.assertEqual(plan["constraints"]["needs_selection"], "exit")
        self.assertNotIn("requires_target_selection", plan["constraints"])

    def test_plan_policy_controls_fallback_tool_purpose_and_pending_key(self):
        builder = ActionPlanBuilder(
            plan_policy=ActionPlanPolicy(
                fallback_tool_name="narrate_scene",
                purpose_template="Resolve {intent}",
                pending_sub_actions_key="remaining_steps",
            )
        )
        intent = IntentClassification(
            input_text="打开门，然后观察房间",
            action_type="action",
            intent="interaction",
            confidence=75,
            is_compound_action=True,
            sub_actions=[
                SubAction(
                    action_type="action",
                    intent="interaction",
                    description="打开门",
                    priority=8,
                    execution_order=1,
                ),
                SubAction(
                    action_type="question",
                    intent="observation",
                    description="观察房间",
                    priority=6,
                    execution_order=2,
                ),
            ],
        )

        plan = builder.build(intent, source="test").model_dump()

        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "narrate_scene")
        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Resolve interaction")
        self.assertEqual(plan["constraints"]["remaining_steps"][0]["intent"], "observation")
        self.assertNotIn("pending_sub_actions", plan["constraints"])

    def test_plan_policy_controls_default_tool_map_and_arguments(self):
        builder = ActionPlanBuilder(
            plan_policy=ActionPlanPolicy(
                intent_tool_map={"custom_dialogue": "ask_oracle"},
                target_character_argument_key="character_id",
                metadata_argument_keys=("message", "tone"),
            )
        )
        intent = IntentClassification(
            input_text="询问神谕",
            action_type="dialogue",
            intent="custom_dialogue",
            confidence=90,
            target_character="oracle",
            metadata={
                "message": "钟楼为何会响？",
                "tone": "urgent",
                "archetype": "ignored",
            },
        )

        plan = builder.build(intent, source="test").model_dump()
        tool_call = plan["tool_call_sequence"][0]

        self.assertEqual(tool_call["tool_name"], "ask_oracle")
        self.assertEqual(tool_call["arguments"], {
            "character_id": "oracle",
            "message": "钟楼为何会响？",
            "tone": "urgent",
        })

    def test_append_planned_tool_call_uses_policy_arguments_and_purpose(self):
        from app.services.action_plan import append_planned_tool_call

        intent = IntentClassification(
            input_text="检查钟楼",
            action_type="action",
            intent="investigation",
            confidence=88,
            target_location="clocktower",
            metadata={"clue_id": "gear"},
        )

        plan = append_planned_tool_call(
            {"tool_call_sequence": []},
            intent,
            "inspect_clue",
            plan_policy=ActionPlanPolicy(
                purpose_template="Plan {intent}",
                target_location_argument_key="location_id",
                metadata_argument_keys=("clue_id",),
            ),
        )

        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Plan investigation")
        self.assertEqual(
            plan["tool_call_sequence"][0]["arguments"],
            {"location_id": "clocktower", "clue_id": "gear"},
        )


if __name__ == "__main__":
    unittest.main()
