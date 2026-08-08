"""
Dialogue Guidance Service.
Provides narrative-driven guidance for NPC dialogues to maintain story flow.
"""
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from enum import Enum
from pydantic import BaseModel
from loguru import logger

from app.core.json_parsing import extract_json_object
from app.services.text_generation import LLMTextGenerationRunner, TextGenerationRunner


class GuidanceType(str, Enum):
    SUBTLE_HINT = 'subtle_hint'
    DIRECT_SUGGESTION = 'direct_suggestion'
    QUESTION_PROMPT = 'question_prompt'
    WARNING = 'warning'
    ENCOURAGEMENT = 'encouragement'
    EXPOSITION = 'exposition'


class DialogueGuidance(BaseModel):
    guidance_type: GuidanceType
    content: str
    suggested_tone: str
    target_outcome: str


@dataclass(frozen=True)
class DialogueGuidancePolicy:
    default_guidance_type: GuidanceType = GuidanceType.SUBTLE_HINT
    default_content: str = ""
    default_suggested_tone: str = "neutral"
    generation_model_type: str = "sub"
    guidance_type_key: str = "guidance_type"
    content_key: str = "content"
    suggested_tone_key: str = "suggested_tone"
    target_outcome_key: str = "target_outcome"
    guidance_prompt_template: str = (
        "\n\n[导演指导]\n"
        "类型: {guidance_type}\n"
        "目标: {target_outcome}\n"
        "指示: {content}\n"
        "语调: {suggested_tone}\n"
        "请确保你的下一个回应与此指导保持一致。"
    )

    def guidance_type(self, value: Any) -> GuidanceType:
        if isinstance(value, GuidanceType):
            return value
        try:
            return GuidanceType(value or self.default_guidance_type.value)
        except ValueError:
            return self.default_guidance_type

    def from_data(self, data: Dict[str, Any], target_outcome: str) -> DialogueGuidance:
        return DialogueGuidance(
            guidance_type=self.guidance_type(data.get(self.guidance_type_key)),
            content=data.get(self.content_key, self.default_content),
            suggested_tone=data.get(self.suggested_tone_key, self.default_suggested_tone),
            target_outcome=data.get(self.target_outcome_key) or target_outcome,
        )

    def render_prompt_guidance(self, guidance: DialogueGuidance) -> str:
        return self.guidance_prompt_template.format(
            guidance_type=guidance.guidance_type,
            target_outcome=guidance.target_outcome,
            content=guidance.content,
            suggested_tone=guidance.suggested_tone,
        )


@dataclass(frozen=True)
class DialogueGuidanceFallbackPolicy:
    guidance_type: GuidanceType = GuidanceType.SUBTLE_HINT
    content: str = "Continue the conversation naturally."
    suggested_tone: str = "neutral"

    def build(self, target_outcome: str) -> DialogueGuidance:
        return DialogueGuidance(
            guidance_type=self.guidance_type,
            content=self.content,
            suggested_tone=self.suggested_tone,
            target_outcome=target_outcome,
        )


class DialogueGuidanceService:
    """
    Service to guide character dialogue according to narrative goals.
    """

    def __init__(
        self,
        fallback_policy: Optional[DialogueGuidanceFallbackPolicy] = None,
        guidance_policy: Optional[DialogueGuidancePolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.fallback_policy = fallback_policy or DialogueGuidanceFallbackPolicy()
        self.guidance_policy = guidance_policy or DialogueGuidancePolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()

    async def generate_guidance(
        self,
        character_name: str,
        current_location: str,
        target_outcome: str,
        recent_dialogue: List[str] = None
    ) -> DialogueGuidance:
        """
        Generate guidance for a specific character's next response.
        """
        from app.prompts import DIALOGUE_DIRECTOR_SYSTEM_PROMPT, get_dialogue_guidance_prompt
        prompt = get_dialogue_guidance_prompt(
            character_name=character_name,
            current_location=current_location,
            target_outcome=target_outcome,
            recent_dialogue=recent_dialogue
        )

        try:
            cleaned_output = await self.text_generator.generate(
                prompt,
                system_prompt=DIALOGUE_DIRECTOR_SYSTEM_PROMPT,
                model_type=self.guidance_policy.generation_model_type,
            )
            data = self._parse_guidance_response(cleaned_output)

            return self.guidance_policy.from_data(data, target_outcome)

        except Exception as e:
            logger.error(f"Failed to generate dialogue guidance: {e}")
            return self.fallback_policy.build(target_outcome)

    def _parse_guidance_response(self, response: str) -> Dict[str, Any]:
        return extract_json_object(response)

    def _guidance_type(self, value: Any) -> GuidanceType:
        return self.guidance_policy.guidance_type(value)

    def apply_guidance_to_prompt(self, system_prompt: str, guidance: DialogueGuidance) -> str:
        """Inject guidance into a character's system prompt."""
        return system_prompt + self.guidance_policy.render_prompt_guidance(guidance)
