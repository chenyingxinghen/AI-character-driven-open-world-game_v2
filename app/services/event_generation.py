"""
Event Generation Service.
Generates dynamic world events and plot-advancing incidents.
"""
from dataclasses import dataclass
from typing import List, Optional, Dict, Any, Tuple
from enum import Enum
from pydantic import BaseModel, Field
from loguru import logger

from app.core.json_parsing import extract_json_object
from app.services.text_generation import LLMTextGenerationRunner, TextGenerationRunner


class EventType(str, Enum):
    CHARACTER_APPEARANCE = 'character_appearance'
    ENVIRONMENTAL_CHANGE = 'environmental_change'
    ITEM_DISCOVERY = 'item_discovery'
    OBSTACLE = 'obstacle'
    OPPORTUNITY = 'opportunity'
    SURPRISE = 'surprise'


class GeneratedEvent(BaseModel):
    event_type: EventType
    title: str
    description: str
    immediate_effects: List[str] = Field(default_factory=list)
    involved_characters: List[str] = Field(default_factory=list)
    player_choices: List[str] = Field(default_factory=list)


@dataclass(frozen=True)
class EventGenerationPolicy:
    default_title: str = "An Unexpected Event"
    default_description: str = "Something happens in the world around you."
    default_player_choices: Tuple[str, ...] = ("Investigate", "Keep moving")
    failure_title: str = "Unexpected Incident"
    failure_description: str = "The world shifts slightly as an unforeseen event occurs."
    failure_player_choices: Tuple[str, ...] = ("Observe carefully", "Proceed")
    generation_model_type: str = "sub"
    title_key: str = "title"
    description_key: str = "description"
    immediate_effects_key: str = "immediate_effects"
    involved_characters_key: str = "involved_characters"
    player_choices_key: str = "player_choices"

    def from_data(
        self,
        event_type: EventType,
        data: Dict[str, Any],
        list_parser: Optional[Any] = None,
    ) -> GeneratedEvent:
        parse_list = list_parser or self.string_list
        return GeneratedEvent(
            event_type=event_type,
            title=str(data.get(self.title_key) or self.default_title).strip(),
            description=str(data.get(self.description_key) or self.default_description).strip(),
            immediate_effects=parse_list(data.get(self.immediate_effects_key)),
            involved_characters=parse_list(data.get(self.involved_characters_key)),
            player_choices=parse_list(data.get(self.player_choices_key)) or list(self.default_player_choices),
        )

    def failure_event(self, event_type: EventType) -> GeneratedEvent:
        return GeneratedEvent(
            event_type=event_type,
            title=self.failure_title,
            description=self.failure_description,
            player_choices=list(self.failure_player_choices),
        )

    def string_list(self, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if not isinstance(value, list):
            return [str(value).strip()] if str(value).strip() else []
        return [str(item).strip() for item in value if str(item).strip()]


class EventGenerationService:
    """
    Service to generate dynamic events in the game world.
    """

    def __init__(
        self,
        generation_policy: Optional[EventGenerationPolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.generation_policy = generation_policy or EventGenerationPolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()

    async def generate_event(
        self,
        event_type: EventType,
        location: str,
        context: str,
        target_outcome: Optional[str] = None
    ) -> GeneratedEvent:
        """
        Generate a specific event based on the current situation.
        """
        from app.prompts import EVENT_GENERATOR_SYSTEM_PROMPT, get_event_generation_prompt
        prompt = get_event_generation_prompt(
            event_type=event_type.value,
            location=location,
            context=context,
            target_outcome=target_outcome
        )

        try:
            cleaned_output = await self.text_generator.generate(
                prompt,
                system_prompt=EVENT_GENERATOR_SYSTEM_PROMPT,
                model_type=self.generation_policy.generation_model_type,
            )
            data = self._parse_event_response(cleaned_output)

            return self.generation_policy.from_data(event_type, data)

        except Exception as e:
            logger.error(f"Failed to generate event: {e}")
            return self.generation_policy.failure_event(event_type)

    def _parse_event_response(self, response: str) -> Dict[str, Any]:
        return extract_json_object(response)

    def _string_list(self, value: Any) -> List[str]:
        return self.generation_policy.string_list(value)
