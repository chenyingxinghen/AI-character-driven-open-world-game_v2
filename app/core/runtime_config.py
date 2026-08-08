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
    simulation_tick_interval_seconds: int = 25
    simulation_world_minutes_per_tick: int = 15
    simulation_max_catchup_ticks: int = 3
    simulation_decay_emotional_rate: float = 0.1
    simulation_decay_tick_interval: int = 1
    intent_llm_fallback_enabled: bool = True
    world_turn_help_recall_delay_turns: int = 3
    world_turn_mainline_ignore_threshold: int = 3
    world_turn_mainline_action_cooldown_turns: int = 2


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
    llm_profile_aliases = {
        "default": "main",
        "deputy": "sub",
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
    def get_simulation_tick_interval_seconds(cls) -> int:
        return cls._get_positive_int(
            "SIMULATION_TICK_INTERVAL_SECONDS",
            cls.defaults.simulation_tick_interval_seconds,
        )

    @classmethod
    def get_simulation_world_minutes_per_tick(cls) -> int:
        return cls._get_positive_int(
            "SIMULATION_WORLD_MINUTES_PER_TICK",
            cls.defaults.simulation_world_minutes_per_tick,
        )

    @classmethod
    def get_simulation_max_catchup_ticks(cls) -> int:
        return cls._get_positive_int(
            "SIMULATION_MAX_CATCHUP_TICKS",
            cls.defaults.simulation_max_catchup_ticks,
        )

    @classmethod
    def get_simulation_decay_emotional_rate(cls) -> float:
        raw = os.getenv("SIMULATION_DECAY_EMOTIONAL_RATE")
        if raw is None:
            return cls.defaults.simulation_decay_emotional_rate
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return cls.defaults.simulation_decay_emotional_rate
        return value if 0.0 <= value <= 1.0 else cls.defaults.simulation_decay_emotional_rate

    @classmethod
    def get_simulation_decay_tick_interval(cls) -> int:
        return cls._get_positive_int(
            "SIMULATION_DECAY_TICK_INTERVAL",
            cls.defaults.simulation_decay_tick_interval,
        )

    @classmethod
    def is_intent_llm_fallback_enabled(cls) -> bool:
        raw = os.getenv("INTENT_LLM_FALLBACK_ENABLED")
        if raw is None:
            return cls.defaults.intent_llm_fallback_enabled
        return raw.strip().lower() in ("1", "true", "yes", "on")

    @classmethod
    def get_world_turn_help_recall_delay_turns(cls) -> int:
        return cls._get_positive_int(
            "WORLD_TURN_HELP_RECALL_DELAY_TURNS",
            cls.defaults.world_turn_help_recall_delay_turns,
        )

    @classmethod
    def get_world_turn_mainline_ignore_threshold(cls) -> int:
        return cls._get_positive_int(
            "WORLD_TURN_MAINLINE_IGNORE_THRESHOLD",
            cls.defaults.world_turn_mainline_ignore_threshold,
        )

    @classmethod
    def get_world_turn_mainline_action_cooldown_turns(cls) -> int:
        return cls._get_positive_int(
            "WORLD_TURN_MAINLINE_ACTION_COOLDOWN_TURNS",
            cls.defaults.world_turn_mainline_action_cooldown_turns,
        )

    @classmethod
    def get_llm_profile(cls, model_type: str) -> LLMProfile:
        model_type = cls.normalize_llm_model_type(model_type)
        return cls.llm_profiles.get(model_type, cls.llm_profiles["main"])

    @classmethod
    def normalize_llm_model_type(cls, model_type: str | None) -> str:
        normalized = (model_type or "main").strip().lower()
        return cls.llm_profile_aliases.get(normalized, normalized)

    @classmethod
    def _get_positive_int(cls, env_key: str, fallback: int) -> int:
        raw = os.getenv(env_key)
        if raw is None:
            return fallback
        try:
            value = int(raw)
        except ValueError:
            return fallback
        return value if value > 0 else fallback
