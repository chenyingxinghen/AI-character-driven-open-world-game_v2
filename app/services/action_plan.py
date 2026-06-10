from __future__ import annotations

from typing import Any, Dict, List, Optional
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


INTENT_TOOL_MAP = {
    "observation": "get_world_state",
    "movement": "move_to",
    "dialogue": "talk_to",
    "character_status": "check_character_status",
    "relationship_query": "check_relationships",
    "character_creation": "create_character",
    "location_creation": "create_location",
    "guidance_request": "get_story_guidance",
    "system_help": "system_help",
}


def build_action_plan(
    intent: IntentClassification,
    mode_plan: Any = None,
    source: str = "orchestrator",
) -> ActionPlan:
    tool_name = INTENT_TOOL_MAP.get(intent.intent, "agent_narrative")
    constraints = {
        "source": source,
        "mode": getattr(mode_plan, "mode", None),
        "allow_dynamic_creation": getattr(mode_plan, "allow_dynamic_creation", None),
        "story_adherence": getattr(mode_plan, "story_adherence", None),
    }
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
                tool_name=tool_name,
                intent=intent.intent,
                arguments=_tool_arguments(intent),
                purpose=f"Handle {intent.intent}",
            )
        ],
    )


def append_planned_tool_call(plan: Dict[str, Any], intent: IntentClassification, tool_name: str) -> Dict[str, Any]:
    sequence = list(plan.get("tool_call_sequence") or [])
    sequence.append({
        "order": len(sequence) + 1,
        "tool_name": tool_name,
        "intent": intent.intent,
        "arguments": _tool_arguments(intent),
        "purpose": f"Handle {intent.intent}",
    })
    return {
        **plan,
        "tool_call_sequence": sequence,
    }


def _tool_arguments(intent: IntentClassification) -> Dict[str, Any]:
    args: Dict[str, Any] = {}
    if intent.target_location:
        args["target_location"] = intent.target_location
    if intent.target_character:
        args["target_character"] = intent.target_character
    if intent.metadata.get("message"):
        args["message"] = intent.metadata["message"]
    if intent.metadata.get("name"):
        args["name"] = intent.metadata["name"]
    if intent.metadata.get("archetype"):
        args["archetype"] = intent.metadata["archetype"]
    return args
