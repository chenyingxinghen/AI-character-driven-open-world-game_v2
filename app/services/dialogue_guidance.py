"""
Dialogue Guidance Service.
Provides narrative-driven guidance for NPC dialogues to maintain story flow.
"""
from typing import List, Optional, Dict, Any
from enum import Enum
from pydantic import BaseModel, Field
from loguru import logger
from pydantic_ai import Agent

from app.services.llm import LLMService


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


class DialogueGuidanceService:
    """
    Service to guide character dialogue according to narrative goals.
    """
    
    def __init__(self):
        pass
        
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
            model = LLMService.get_model(model_type="sub")
            agent = Agent(model, system_prompt=DIALOGUE_DIRECTOR_SYSTEM_PROMPT)
            result = await agent.run(prompt)
            
            import json
            import re
            cleaned_output = LLMService.clean_response(result.output)
            match = re.search(r'\{.*\}', cleaned_output, re.DOTALL)
            data = json.loads(match.group(0)) if match else {}
            
            return DialogueGuidance(
                guidance_type=GuidanceType(data.get('guidance_type', 'subtle_hint')),
                content=data.get('content', ''),
                suggested_tone=data.get('suggested_tone', 'neutral'),
                target_outcome=target_outcome
            )
            
        except Exception as e:
            logger.error(f"Failed to generate dialogue guidance: {e}")
            return DialogueGuidance(
                guidance_type=GuidanceType.SUBTLE_HINT,
                content="Continue the conversation naturally.",
                suggested_tone="neutral",
                target_outcome=target_outcome
            )

    def apply_guidance_to_prompt(self, system_prompt: str, guidance: DialogueGuidance) -> str:
        """Inject guidance into a character's system prompt."""
        guidance_text = f"\n\n[导演指导]\n类型: {guidance.guidance_type}\n目标: {guidance.target_outcome}\n指示: {guidance.content}\n语调: {guidance.suggested_tone}\n请确保你的下一个回应与此指导保持一致。"
        return system_prompt + guidance_text
