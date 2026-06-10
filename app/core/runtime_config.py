import os
from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeDefaults:
    default_user_id: str = "player1"
    default_session_id: str = "default_session"
    default_setting: str = "fantasy"
    default_game_mode: str = "guided"
    fallback_location_id: str = "town_square"
    game_server_port: int = 8001


@dataclass(frozen=True)
class LLMProfile:
    max_tokens: int
    temperature: float
    parallel_tool_calls: bool = False


class RuntimeConfig:
    defaults = RuntimeDefaults()
    llm_profiles = {
        "main": LLMProfile(max_tokens=1_000_000, temperature=1.0, parallel_tool_calls=False),
        "sub": LLMProfile(max_tokens=100, temperature=0.1, parallel_tool_calls=True),
    }

    @classmethod
    def get_default_user_id(cls) -> str:
        return os.getenv("DEFAULT_USER_ID", cls.defaults.default_user_id)

    @classmethod
    def get_default_session_id(cls) -> str:
        return os.getenv("DEFAULT_SESSION_ID", cls.defaults.default_session_id)

    @classmethod
    def get_default_setting(cls) -> str:
        return os.getenv("DEFAULT_SETTING", cls.defaults.default_setting)

    @classmethod
    def get_default_game_mode(cls) -> str:
        return os.getenv("DEFAULT_GAME_MODE", cls.defaults.default_game_mode)

    @classmethod
    def get_fallback_location_id(cls) -> str:
        return os.getenv("FALLBACK_LOCATION_ID", cls.defaults.fallback_location_id)

    @classmethod
    def get_game_server_port(cls) -> int:
        return int(os.getenv("GAME_SERVER_PORT", str(cls.defaults.game_server_port)))

    @classmethod
    def get_llm_profile(cls, model_type: str) -> LLMProfile:
        if model_type == "default":
            model_type = "main"
        elif model_type == "deputy":
            model_type = "sub"
        return cls.llm_profiles.get(model_type, cls.llm_profiles["main"])
