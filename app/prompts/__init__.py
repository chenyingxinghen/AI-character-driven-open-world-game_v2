from .agent import SYSTEM_PROMPT as GAME_AGENT_SYSTEM_PROMPT
from .character import CHARACTER_RESPONSE_SYSTEM_PROMPT, get_character_response_prompt
from .director import DIRECTOR_SYSTEM_PROMPT, STORY_WRITER_SYSTEM_PROMPT, get_intervention_decision_prompt, get_story_outline_prompt
from .initial_scene import NARRATIVE_DESIGNER_SYSTEM_PROMPT, get_initial_scene_prompt
from .world import WORLD_BUILDER_SYSTEM_PROMPT, get_location_generation_prompt
from .dialogue import DIALOGUE_DIRECTOR_SYSTEM_PROMPT, get_dialogue_guidance_prompt
from .event import EVENT_GENERATOR_SYSTEM_PROMPT, get_event_generation_prompt
from .dynamic_creation import DYNAMIC_CREATOR_SYSTEM_PROMPT, get_character_generation_prompt

__all__ = [
    "GAME_AGENT_SYSTEM_PROMPT",
    "CHARACTER_RESPONSE_SYSTEM_PROMPT",
    "get_character_response_prompt",
    "DIRECTOR_SYSTEM_PROMPT",
    "STORY_WRITER_SYSTEM_PROMPT",
    "get_intervention_decision_prompt",
    "get_story_outline_prompt",
    "NARRATIVE_DESIGNER_SYSTEM_PROMPT",
    "get_initial_scene_prompt",
    "WORLD_BUILDER_SYSTEM_PROMPT",
    "get_location_generation_prompt",
    "DIALOGUE_DIRECTOR_SYSTEM_PROMPT",
    "get_dialogue_guidance_prompt",
    "EVENT_GENERATOR_SYSTEM_PROMPT",
    "get_event_generation_prompt",
    "DYNAMIC_CREATOR_SYSTEM_PROMPT",
    "get_character_generation_prompt",
]
