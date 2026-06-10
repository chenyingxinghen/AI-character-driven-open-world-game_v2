import os
from dotenv import load_dotenv
from pydantic_ai import ModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.ollama import OllamaProvider
from loguru import logger
from app.core.runtime_config import RuntimeConfig

# Load environment variables if not already loaded
load_dotenv()

class LLMService:
    _main_model_instance = None
    _sub_model_instance = None

    @staticmethod
    def _get_model_name(model_type: str) -> str:
        if model_type == "sub":
            return (
                os.getenv("SUB_LLM_MODEL")
                or os.getenv("OPENAI_DEFAULT_MODEL")
                or os.getenv("OLLAMA_DEFAULT_MODEL")
                or "qwen2"
            )
        return (
            os.getenv("MAIN_LLM_MODEL")
            or os.getenv("OPENAI_DEFAULT_MODEL")
            or os.getenv("OLLAMA_DEFAULT_MODEL")
            or "qwen2"
        )

    @staticmethod
    def _get_provider():
        openai_base_url = os.getenv("OPENAI_BASE_URL")
        openai_api_key = os.getenv("OPENAI_API_KEY")
        ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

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
        # Mapping old types to new types for backward compatibility if needed
        if model_type == "default":
            model_type = "main"
        elif model_type == "deputy":
            model_type = "sub"

        if model_type == "main" and cls._main_model_instance:
            return cls._main_model_instance
        if model_type == "sub" and cls._sub_model_instance:
            return cls._sub_model_instance

        # Check for Test Mode
        if os.getenv("TEST_MODE") == "true":
            logger.info("TEST_MODE enabled. Using pydantic_ai TestModel.")
            from pydantic_ai.models.test import TestModel
            model = TestModel()
            if model_type == "main":
                cls._main_model_instance = model
            else:
                cls._sub_model_instance = model
            return model

        model_name = cls._get_model_name(model_type)
        provider, provider_name, provider_base_url = cls._get_provider()

        logger.info(
            f"Initializing {model_type} LLM with {provider_name}: "
            f"{provider_base_url} / {model_name}"
        )

        try:
            main_profile = RuntimeConfig.get_llm_profile("main")
            sub_profile = RuntimeConfig.get_llm_profile("sub")
            main_settings = ModelSettings(
                max_tokens=main_profile.max_tokens,
                temperature=main_profile.temperature,
            )
            sub_settings = ModelSettings(
                max_tokens=sub_profile.max_tokens,
                temperature=sub_profile.temperature,
                parallel_tool_calls=sub_profile.parallel_tool_calls,
            )
            sub_model = OpenAIChatModel(
                model_name=model_name,
                provider=provider,
                settings=sub_settings
            )
            main_model = OpenAIChatModel(
                model_name=model_name,
                provider=provider,
                settings=main_settings
            )

            # 根据 model_type 返回相应的模型
            if model_type == "main":
                cls._main_model_instance = main_model
                return main_model
            else:
                cls._sub_model_instance = sub_model
                return sub_model
            
        except Exception as e:
            logger.error(f"Failed to initialize {model_type} LLM model: {e}")
            
            # Fallback if allowed
            if os.getenv("ALLOW_LLM_FALLBACK") == "true":
                logger.warning(f"Falling back to TestModel for {model_type} due to initialization failure.")
                from pydantic_ai.models.test import TestModel
                model = TestModel()
                if model_type == "main":
                    cls._main_model_instance = model
                else:
                    cls._sub_model_instance = model
                return model
                
            raise e

    @staticmethod
    def clean_response(text: str) -> str:
        """
        Removes internal thinking process from model responses if present.
        Specifically removes everything before and including the last </think> tag.
        """
        if not text:
            return text
        
        if "</think>" in text:
            # Get content after the last </think> tag
            parts = text.split("</think>")
            cleaned = parts[-1].strip()
            return cleaned
            
        return text

    @classmethod
    async def generate_text(cls, prompt: str, model_type: str = "main", system_prompt: str = "You are a helpful assistant.", max_tokens: int = 500) -> str:
        """
        Convenience method for simple text generation.
        """
        try:
            model = cls.get_model(model_type)
            from pydantic_ai import Agent
            agent = Agent(model, system_prompt=system_prompt)
            # max_tokens might not be directly supported in agent.run depending on version, 
            # but for pydantic_ai it usually goes into model settings if needed.
            # For now, keep it simple.
            logger.debug(f"Sending prompt to {model_type} model: {prompt[:100]}...")
            result = await agent.run(prompt)
            output = str(result.data) if hasattr(result, 'data') else str(result.output) if hasattr(result, 'output') else str(result)
            
            # Clean response to remove thinking blocks
            output = cls.clean_response(output)
            
            logger.debug(f"Received response from {model_type} model: {output[:100]}...")
            return output
        except Exception as e:
            logger.error(f"Error in generate_text for {model_type} model: {e}")
            if os.getenv("ALLOW_LLM_FALLBACK") == "true":
                logger.warning(f"Falling back to test response for {model_type} due to error.")
                return "这是一个测试响应，因为模型调用失败了。"
            raise e
