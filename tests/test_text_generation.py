import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.text_generation import LLMTextGenerationRunner, PydanticAIStructuredGenerationRunner


class TextGenerationRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_llm_text_generation_runner_delegates_to_llm_service(self):
        with patch(
            "app.services.text_generation.LLMService.generate_text",
            new=AsyncMock(return_value='{"ok": true}'),
        ) as generate_text:
            output = await LLMTextGenerationRunner().generate(
                "prompt",
                system_prompt="system",
                model_type="sub",
            )

        self.assertEqual(output, '{"ok": true}')
        generate_text.assert_awaited_once_with(
            prompt="prompt",
            model_type="sub",
            system_prompt="system",
        )

    async def test_structured_generation_runner_returns_agent_data(self):
        output = SimpleNamespace(value="structured")

        with patch("app.services.text_generation.LLMService.get_model", return_value=object()) as get_model, patch(
            "pydantic_ai.Agent"
        ) as agent_cls:
            agent_cls.return_value.run = AsyncMock(return_value=SimpleNamespace(data=output))

            result = await PydanticAIStructuredGenerationRunner().generate(
                "prompt",
                system_prompt="system",
                model_type="sub",
                output_type=SimpleNamespace,
                output_retries=2,
            )

        self.assertIs(result, output)
        get_model.assert_called_once_with("sub")
        agent_cls.assert_called_once()
        self.assertEqual(agent_cls.call_args.kwargs["output_type"], SimpleNamespace)
        self.assertEqual(agent_cls.call_args.kwargs["output_retries"], 2)


if __name__ == "__main__":
    unittest.main()
