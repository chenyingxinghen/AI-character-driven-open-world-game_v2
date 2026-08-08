from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Type

from app.services.llm import LLMService


class TextGenerationRunner(Protocol):
    async def generate(self, prompt: str, *, system_prompt: str, model_type: str) -> str:
        """Generate cleaned text from the configured model backend."""


class StructuredGenerationRunner(Protocol):
    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str,
        model_type: str,
        output_type: Type[Any],
        output_retries: int = 3,
    ) -> Any:
        """Generate a typed structured object from the configured model backend."""


@dataclass(frozen=True)
class LLMTextGenerationRunner:
    async def generate(self, prompt: str, *, system_prompt: str, model_type: str) -> str:
        return await LLMService.generate_text(
            prompt=prompt,
            model_type=model_type,
            system_prompt=system_prompt,
        )


@dataclass(frozen=True)
class PydanticAIStructuredGenerationRunner:
    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str,
        model_type: str,
        output_type: Type[Any],
        output_retries: int = 3,
    ) -> Any:
        from pydantic_ai import Agent

        model = LLMService.get_model(model_type)
        agent = Agent(
            model,
            output_type=output_type,
            system_prompt=system_prompt,
            output_retries=output_retries,
        )
        result = await agent.run(prompt)
        if hasattr(result, "data"):
            return result.data
        if hasattr(result, "output"):
            return result.output
        raise ValueError(f"Unexpected structured generation result format: {dir(result)}")
