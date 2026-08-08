from app.core.runtime_config import RuntimeConfig
from app.services.llm import LLMService
from app.services.world import WorldService
from app.services.character import CharacterService
from app.services.initial_scene import EnhancedInitialSceneService
from app.services.dialogue_guidance import DialogueGuidanceService
from app.services.event_generation import EventGenerationService
from app.services.intent import IntentService
from app.services.game_mode import GameModeService
from app.services.event_log import EventLogService
from app.services.game_action import GameActionService
from app.services.simulation import SimulationPipeline
from app.services.turn_pipeline import TurnPipeline

class GlobalState:
    _world_service: WorldService = None
    _character_service: CharacterService = None
    _initial_scene_service: EnhancedInitialSceneService = None
    _dialogue_guidance_service: DialogueGuidanceService = None
    _event_generation_service: EventGenerationService = None
    _intent_service: IntentService = None
    _game_mode_service: GameModeService = None
    _event_log_service: EventLogService = None
    _game_action_service: GameActionService = None
    _simulation_pipeline: SimulationPipeline = None
    _turn_pipeline: TurnPipeline = None

    @classmethod
    def get_world_service(cls) -> WorldService:
        if cls._world_service is None:
            cls._world_service = WorldService()
        return cls._world_service

    @classmethod
    def get_character_service(cls) -> CharacterService:
        if cls._character_service is None:
            cls._character_service = CharacterService(
                world_service=cls.get_world_service(),
            )
        return cls._character_service


    @classmethod
    def get_initial_scene_service(cls) -> EnhancedInitialSceneService:
        if cls._initial_scene_service is None:
            cls._initial_scene_service = EnhancedInitialSceneService(
                world_service=cls.get_world_service(),
                char_service=cls.get_character_service(),
            )
        return cls._initial_scene_service

    @classmethod
    def get_dialogue_guidance_service(cls) -> DialogueGuidanceService:
        if cls._dialogue_guidance_service is None:
            cls._dialogue_guidance_service = DialogueGuidanceService()
        return cls._dialogue_guidance_service

    @classmethod
    def get_event_generation_service(cls) -> EventGenerationService:
        if cls._event_generation_service is None:
            cls._event_generation_service = EventGenerationService()
        return cls._event_generation_service

    @classmethod
    def get_director_service_dependencies(cls) -> tuple[DialogueGuidanceService, EventGenerationService]:
        return cls.get_dialogue_guidance_service(), cls.get_event_generation_service()

    @classmethod
    def get_intent_service(cls) -> IntentService:
        if cls._intent_service is None:
            cls._intent_service = IntentService(
                llm_refiner=(
                    LLMService.generate_text
                    if RuntimeConfig.is_intent_llm_fallback_enabled()
                    else None
                ),
            )
        return cls._intent_service

    @classmethod
    def get_game_mode_service(cls) -> GameModeService:
        if cls._game_mode_service is None:
            cls._game_mode_service = GameModeService()
        return cls._game_mode_service

    @classmethod
    def get_event_log_service(cls) -> EventLogService:
        if cls._event_log_service is None:
            cls._event_log_service = EventLogService()
        return cls._event_log_service

    @classmethod
    def get_game_action_service(cls) -> GameActionService:
        if cls._game_action_service is None:
            cls._game_action_service = GameActionService()
        return cls._game_action_service

    @classmethod
    def get_simulation_pipeline(cls) -> SimulationPipeline:
        if cls._simulation_pipeline is None:
            cls._simulation_pipeline = SimulationPipeline()
        return cls._simulation_pipeline

    @classmethod
    def get_turn_pipeline(cls) -> TurnPipeline:
        if cls._turn_pipeline is None:
            cls._turn_pipeline = TurnPipeline(
                simulation_pipeline=cls.get_simulation_pipeline(),
            )
        return cls._turn_pipeline

# Convenience accessors
def get_world_service() -> WorldService:
    return GlobalState.get_world_service()

def get_character_service() -> CharacterService:
    return GlobalState.get_character_service()


def get_initial_scene_service() -> EnhancedInitialSceneService:
    return GlobalState.get_initial_scene_service()

def get_dialogue_guidance_service() -> DialogueGuidanceService:
    return GlobalState.get_dialogue_guidance_service()

def get_event_generation_service() -> EventGenerationService:
    return GlobalState.get_event_generation_service()

def get_intent_service() -> IntentService:
    return GlobalState.get_intent_service()

def get_game_mode_service() -> GameModeService:
    return GlobalState.get_game_mode_service()

def get_event_log_service() -> EventLogService:
    return GlobalState.get_event_log_service()

def get_game_action_service() -> GameActionService:
    return GlobalState.get_game_action_service()

def get_simulation_pipeline() -> SimulationPipeline:
    return GlobalState.get_simulation_pipeline()

def get_turn_pipeline() -> TurnPipeline:
    return GlobalState.get_turn_pipeline()
