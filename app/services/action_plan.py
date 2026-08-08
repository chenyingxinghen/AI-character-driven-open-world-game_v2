from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from app.services.intent import IntentClassification


class PlannedToolCall(BaseModel):
    order: int
    tool_name: str
    intent: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    purpose: str = ""


class ActionPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: str(uuid4()))
    input_text: str = ""
    intent: str = ""
    action_type: str = ""
    confidence: int = 0
    target_location: Optional[str] = None
    target_character: Optional[str] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    tool_call_sequence: List[PlannedToolCall] = Field(default_factory=list)


@dataclass(frozen=True)
class ActionPlanPolicy:
    intent_tool_map: Mapping[str, str] = field(default_factory=lambda: {
        "observation": "get_world_state",
        "movement": "move_to",
        "dialogue": "talk_to",
        "character_status": "check_character_status",
        "relationship_query": "check_relationships",
        "character_creation": "create_character",
        "location_creation": "create_location",
        "guidance_request": "get_story_guidance",
        "system_help": "system_help",
    })
    fallback_tool_name: str = "agent_narrative"
    purpose_template: str = "Handle {intent}"
    pending_sub_actions_key: str = "pending_sub_actions"
    target_selection_constraint_key: str = "requires_target_selection"
    target_location_argument_key: str = "target_location"
    target_character_argument_key: str = "target_character"
    metadata_argument_keys: tuple[str, ...] = (
        "message",
        "name",
        "archetype",
        "interaction_target",
    )
    movement_target_tool_name: str = "choose_movement_target"
    movement_target_type: str = "location"
    movement_target_purpose: str = "Ask player to choose a movement target"
    dialogue_target_tool_name: str = "choose_dialogue_target"
    dialogue_target_type: str = "character"
    dialogue_target_purpose: str = "Ask player to choose a dialogue target"

    def purpose_for(self, intent_name: str) -> str:
        try:
            return self.purpose_template.format(intent=intent_name)
        except KeyError:
            return f"Handle {intent_name}"

    def tool_arguments(self, intent: IntentClassification) -> Dict[str, Any]:
        args: Dict[str, Any] = {}
        if intent.target_location:
            args[self.target_location_argument_key] = intent.target_location
        if intent.target_character:
            args[self.target_character_argument_key] = intent.target_character
        for key in self.metadata_argument_keys:
            value = intent.metadata.get(key)
            if value:
                args[key] = value
        return args


INTENT_TOOL_MAP = dict(ActionPlanPolicy().intent_tool_map)


@dataclass
class ActionPlanContext:
    intent: IntentClassification
    mode_plan: Any = None
    source: str = "orchestrator"


@dataclass
class ToolPlanDecision:
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    purpose: str = ""
    constraints: Dict[str, Any] = field(default_factory=dict)


ToolPlanner = Callable[[ActionPlanContext], ToolPlanDecision]


class ActionPlanBuilder:
    def __init__(
        self,
        intent_tool_map: Optional[Dict[str, str]] = None,
        tool_planners: Optional[Dict[str, ToolPlanner]] = None,
        plan_policy: Optional[ActionPlanPolicy] = None,
    ):
        self.plan_policy = plan_policy or ActionPlanPolicy()
        self.intent_tool_map = dict(self.plan_policy.intent_tool_map)
        if intent_tool_map:
            self.intent_tool_map.update(intent_tool_map)

        self.tool_planners: Dict[str, ToolPlanner] = self._default_tool_planners()
        if tool_planners:
            self.tool_planners.update(tool_planners)

    def register_tool_planner(self, intent_name: str, planner: ToolPlanner) -> None:
        self.tool_planners[intent_name] = planner

    def build(
        self,
        intent: IntentClassification,
        mode_plan: Any = None,
        source: str = "orchestrator",
    ) -> ActionPlan:
        context = ActionPlanContext(intent=intent, mode_plan=mode_plan, source=source)
        decision = self._tool_decision(context)
        constraints = self._base_constraints(context)
        constraints.update(decision.constraints)

        pending_sub_actions = [
            _sub_action_payload(sub_action)
            for sub_action in sorted(intent.sub_actions[1:], key=lambda item: item.execution_order)
        ]
        if pending_sub_actions:
            constraints[self.plan_policy.pending_sub_actions_key] = pending_sub_actions

        return ActionPlan(
            input_text=intent.input_text,
            intent=intent.intent,
            action_type=intent.action_type,
            confidence=intent.confidence,
            target_location=intent.target_location,
            target_character=intent.target_character,
            constraints={key: value for key, value in constraints.items() if value is not None},
            tool_call_sequence=[
                PlannedToolCall(
                    order=1,
                    tool_name=decision.tool_name,
                    intent=intent.intent,
                    arguments=decision.arguments,
                    purpose=decision.purpose or self.plan_policy.purpose_for(intent.intent),
                )
            ],
        )

    def _default_tool_planners(self) -> Dict[str, ToolPlanner]:
        return {
            "movement": self._movement_tool_decision,
            "dialogue": self._dialogue_tool_decision,
        }

    def _base_constraints(self, context: ActionPlanContext) -> Dict[str, Any]:
        return {
            "source": context.source,
            "mode": getattr(context.mode_plan, "mode", None),
            "allow_dynamic_creation": getattr(context.mode_plan, "allow_dynamic_creation", None),
            "story_adherence": getattr(context.mode_plan, "story_adherence", None),
        }

    def _tool_decision(self, context: ActionPlanContext) -> ToolPlanDecision:
        planner = self.tool_planners.get(context.intent.intent, self._default_tool_decision)
        return planner(context)

    def _default_tool_decision(self, context: ActionPlanContext) -> ToolPlanDecision:
        intent = context.intent
        tool_name = self.intent_tool_map.get(intent.intent, self.plan_policy.fallback_tool_name)
        return ToolPlanDecision(
            tool_name=tool_name,
            arguments=self.plan_policy.tool_arguments(intent),
            purpose=self.plan_policy.purpose_for(intent.intent),
        )

    def _movement_tool_decision(self, context: ActionPlanContext) -> ToolPlanDecision:
        intent = context.intent
        if not intent.target_location:
            return ToolPlanDecision(
                tool_name=self.plan_policy.movement_target_tool_name,
                arguments={},
                purpose=self.plan_policy.movement_target_purpose,
                constraints={
                    self.plan_policy.target_selection_constraint_key: self.plan_policy.movement_target_type
                },
            )
        return self._default_tool_decision(context)

    def _dialogue_tool_decision(self, context: ActionPlanContext) -> ToolPlanDecision:
        intent = context.intent
        if not intent.target_character:
            return ToolPlanDecision(
                tool_name=self.plan_policy.dialogue_target_tool_name,
                arguments={},
                purpose=self.plan_policy.dialogue_target_purpose,
                constraints={
                    self.plan_policy.target_selection_constraint_key: self.plan_policy.dialogue_target_type
                },
            )
        return self._default_tool_decision(context)


def build_action_plan(
    intent: IntentClassification,
    mode_plan: Any = None,
    source: str = "orchestrator",
) -> ActionPlan:
    return ActionPlanBuilder().build(intent, mode_plan=mode_plan, source=source)


def append_planned_tool_call(
    plan: Dict[str, Any],
    intent: IntentClassification,
    tool_name: str,
    plan_policy: Optional[ActionPlanPolicy] = None,
) -> Dict[str, Any]:
    policy = plan_policy or ActionPlanPolicy()
    sequence = list(plan.get("tool_call_sequence") or [])
    sequence.append({
        "order": len(sequence) + 1,
        "tool_name": tool_name,
        "intent": intent.intent,
        "arguments": policy.tool_arguments(intent),
        "purpose": policy.purpose_for(intent.intent),
    })
    return {
        **plan,
        "tool_call_sequence": sequence,
    }


def _tool_arguments(intent: IntentClassification) -> Dict[str, Any]:
    return ActionPlanPolicy().tool_arguments(intent)


def _planned_tool_name(intent: IntentClassification) -> str:
    return ActionPlanBuilder().build(intent).tool_call_sequence[0].tool_name


def _required_target_selection(intent: IntentClassification) -> Optional[str]:
    return ActionPlanBuilder().build(intent).constraints.get("requires_target_selection")


def _tool_purpose(intent: IntentClassification, tool_name: str) -> str:
    decision = ActionPlanBuilder().build(intent).tool_call_sequence[0]
    if decision.tool_name == tool_name:
        return decision.purpose
    return f"Handle {intent.intent}"


def _sub_action_payload(sub_action: Any) -> Dict[str, Any]:
    payload = {
        "intent": sub_action.intent,
        "action_type": sub_action.action_type,
        "description": sub_action.description,
        "priority": sub_action.priority,
        "execution_order": sub_action.execution_order,
    }
    if sub_action.target:
        payload["target"] = sub_action.target
    return payload
