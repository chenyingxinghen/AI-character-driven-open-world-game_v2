import os
from dataclasses import dataclass
from typing import Any
from dotenv import load_dotenv
from pydantic_ai import ModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.ollama import OllamaProvider
from loguru import logger
from app.core.runtime_config import RuntimeConfig

# Load environment variables if not already loaded
load_dotenv()


@dataclass(frozen=True)
class LLMRuntimePolicy:
    default_model_name: str = "qwen2"
    default_system_prompt: str = "You are a helpful assistant."
    default_generate_max_tokens: int = 500
    thinking_end_tag: str = "</think>"
    test_mode_env_key: str = "TEST_MODE"
    allow_fallback_env_key: str = "ALLOW_LLM_FALLBACK"
    fallback_text: str = "这是一个测试响应，因为模型调用失败了。"
    openai_base_url_env_key: str = "OPENAI_BASE_URL"
    openai_api_key_env_key: str = "OPENAI_API_KEY"
    ollama_base_url_env_key: str = "OLLAMA_BASE_URL"
    default_ollama_base_url: str = "http://localhost:11434"

    def is_test_mode_enabled(self) -> bool:
        return os.getenv(self.test_mode_env_key) == "true"

    def is_fallback_allowed(self) -> bool:
        return os.getenv(self.allow_fallback_env_key) == "true"


class PydanticAIModelFactory:
    def build_test_model(self, model_type: str) -> Any:
        from pydantic_ai.models.test import TestModel
        return TestModel()

    def build_chat_model(self, model_name: str, provider: Any, settings: ModelSettings) -> Any:
        return OpenAIChatModel(
            model_name=model_name,
            provider=provider,
            settings=settings,
        )


class LLMService:
    MODEL_ENV_KEYS = {
        "main": ("MAIN_LLM_MODEL", "OPENAI_DEFAULT_MODEL", "OLLAMA_DEFAULT_MODEL"),
        "sub": ("SUB_LLM_MODEL", "OPENAI_DEFAULT_MODEL", "OLLAMA_DEFAULT_MODEL"),
    }
    _model_instances = {}
    runtime_policy = LLMRuntimePolicy()
    model_factory = PydanticAIModelFactory()

    @classmethod
    def configure_runtime(
        cls,
        runtime_policy: LLMRuntimePolicy | None = None,
        model_factory: PydanticAIModelFactory | None = None,
        clear_cache: bool = True,
    ) -> None:
        if runtime_policy is not None:
            cls.runtime_policy = runtime_policy
        if model_factory is not None:
            cls.model_factory = model_factory
        if clear_cache:
            cls._model_instances = {}

    @classmethod
    def reset_runtime(cls) -> None:
        cls.runtime_policy = LLMRuntimePolicy()
        cls.model_factory = PydanticAIModelFactory()
        cls._model_instances = {}

    @staticmethod
    def _get_model_name(model_type: str) -> str:
        model_type = RuntimeConfig.normalize_llm_model_type(model_type)
        for env_key in LLMService.MODEL_ENV_KEYS.get(model_type, LLMService.MODEL_ENV_KEYS["main"]):
            model_name = os.getenv(env_key)
            if model_name:
                return model_name
        return LLMService.runtime_policy.default_model_name

    @classmethod
    def _get_provider(cls):
        openai_base_url = os.getenv(cls.runtime_policy.openai_base_url_env_key)
        openai_api_key = os.getenv(cls.runtime_policy.openai_api_key_env_key)
        ollama_base_url = os.getenv(
            cls.runtime_policy.ollama_base_url_env_key,
            cls.runtime_policy.default_ollama_base_url,
        )

        if openai_base_url or openai_api_key:
            provider = OpenAIProvider(
                base_url=openai_base_url,
                api_key=openai_api_key,
            )
            provider_name = "openai-compatible"
            provider_base_url = openai_base_url or "official OpenAI endpoint"
            return provider, provider_name, provider_base_url

        provider = OllamaProvider(base_url=f"{ollama_base_url.rstrip('/')}/v1")
        return provider, "ollama", f"{ollama_base_url.rstrip('/')}/v1"

    @classmethod
    def get_model(cls, model_type: str = "main"):
        """
        Returns a configured Pydantic-AI model instance.

        Args:
            model_type: "main" for dialogue generation, "sub" for agent orchestration/tools.
        """
        model_type = RuntimeConfig.normalize_llm_model_type(model_type)

        if model_type in cls._model_instances:
            return cls._model_instances[model_type]

        # Check for Test Mode
        if cls.runtime_policy.is_test_mode_enabled():
            logger.info("TEST_MODE enabled. Using pydantic_ai TestModel.")
            model = cls.model_factory.build_test_model(model_type)
            cls._model_instances[model_type] = model
            return model

        model_name = cls._get_model_name(model_type)
        provider, provider_name, provider_base_url = cls._get_provider()

        logger.info(
            f"Initializing {model_type} LLM with {provider_name}: "
            f"{provider_base_url} / {model_name}"
        )

        try:
            profile = RuntimeConfig.get_llm_profile(model_type)
            settings = {
                "max_tokens": profile.max_tokens,
                "temperature": profile.temperature,
            }
            if profile.parallel_tool_calls:
                settings["parallel_tool_calls"] = profile.parallel_tool_calls

            model = cls.model_factory.build_chat_model(
                model_name=model_name,
                provider=provider,
                settings=ModelSettings(**settings),
            )
            cls._model_instances[model_type] = model
            return model

        except Exception as e:
            logger.error(f"Failed to initialize {model_type} LLM model: {e}")

            # Fallback if allowed
            if cls.runtime_policy.is_fallback_allowed():
                logger.warning(f"Falling back to TestModel for {model_type} due to initialization failure.")
                model = cls.model_factory.build_test_model(model_type)
                cls._model_instances[model_type] = model
                return model

            raise e

    @classmethod
    def clean_response(cls, text: str) -> str:
        """
        Removes internal thinking process from model responses if present.
        Specifically removes everything before and including the last thinking end tag.
        """
        if not text:
            return text

        thinking_end_tag = cls.runtime_policy.thinking_end_tag
        if thinking_end_tag and thinking_end_tag in text:
            # Get content after the last thinking end tag.
            parts = text.split(thinking_end_tag)
            cleaned = parts[-1].strip()
            return cleaned

        return text

    @classmethod
    async def generate_text(
        cls,
        prompt: str,
        model_type: str = "main",
        system_prompt: str | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """
        Convenience method for simple text generation.
        """
        try:
            resolved_system_prompt = (
                cls.runtime_policy.default_system_prompt
                if system_prompt is None
                else system_prompt
            )
            resolved_max_tokens = (
                cls.runtime_policy.default_generate_max_tokens
                if max_tokens is None
                else max_tokens
            )
            model = cls.get_model(model_type)
            from pydantic_ai import Agent
            agent = Agent(model, system_prompt=resolved_system_prompt)
            # Keep max_tokens as a compatibility hint; model profiles own provider limits.
            logger.debug(
                f"Sending prompt to {model_type} model "
                f"(max_tokens={resolved_max_tokens}): {prompt[:100]}..."
            )
            result = await agent.run(prompt)
            output = (
                str(result.data)
                if hasattr(result, 'data')
                else str(result.output)
                if hasattr(result, 'output')
                else str(result)
            )

            # Clean response to remove thinking blocks
            output = cls.clean_response(output)

            logger.debug(f"Received response from {model_type} model: {output[:100]}...")
            return output
        except Exception as e:
            logger.error(f"Error in generate_text for {model_type} model: {e}")
            if cls.runtime_policy.is_fallback_allowed():
                logger.warning(f"Falling back to test response for {model_type} due to error.")
                return cls.runtime_policy.fallback_text
            raise e
