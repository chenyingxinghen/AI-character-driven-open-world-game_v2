"""
Event Generation Service.
Generates dynamic world events and plot-advancing incidents.
"""
from typing import List, Optional, Dict, Any
from enum import Enum
from pydantic import BaseModel, Field
from loguru import logger
from pydantic_ai import Agent

from app.services.llm import LLMService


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


class EventGenerationService:
    """
    Service to generate dynamic events in the game world.
    """
    
    def __init__(self):
        pass
        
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
            model = LLMService.get_model(model_type="sub")
            agent = Agent(model, system_prompt=EVENT_GENERATOR_SYSTEM_PROMPT)
            result = await agent.run(prompt)

            import json
            import re
            cleaned_output = LLMService.clean_response(result.output)
            match = re.search(r'\{.*\}', cleaned_output, re.DOTALL)
            data = json.loads(match.group(0)) if match else {}
            
            return GeneratedEvent(
                event_type=event_type,
                title=data.get('title', 'An Unexpected Event'),
                description=data.get('description', 'Something happens in the world around you.'),
                immediate_effects=data.get('immediate_effects', []),
                involved_characters=data.get('involved_characters', []),
                player_choices=data.get('player_choices', ['Investigate', 'Keep moving'])
            )
            
        except Exception as e:
            logger.error(f"Failed to generate event: {e}")
            return GeneratedEvent(
                event_type=event_type,
                title="Unexpected Incident",
                description="The world shifts slightly as an unforeseen event occurs.",
                player_choices=["Observe carefully", "Proceed"]
            )
