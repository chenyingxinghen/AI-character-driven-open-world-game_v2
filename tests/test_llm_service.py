import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.llm import LLMRuntimePolicy, LLMService
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional llm service dependency missing: {exc.name}") from exc


class FakeModelFactory:
    def __init__(self):
        self.test_model_calls = []
        self.chat_model_calls = []
        self.raise_on_chat_model = False

    def build_test_model(self, model_type):
        self.test_model_calls.append(model_type)
        return {"kind": "test-model", "model_type": model_type}

    def build_chat_model(self, model_name, provider, settings):
        if self.raise_on_chat_model:
            raise RuntimeError("chat model unavailable")
        self.chat_model_calls.append((model_name, provider, settings))
        return {"kind": "chat-model", "model_name": model_name}


class LLMServiceRuntimePolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.previous_env = {
            "CUSTOM_TEST_MODE": os.environ.get("CUSTOM_TEST_MODE"),
            "CUSTOM_ALLOW_FALLBACK": os.environ.get("CUSTOM_ALLOW_FALLBACK"),
            "TEST_MODE": os.environ.get("TEST_MODE"),
            "ALLOW_LLM_FALLBACK": os.environ.get("ALLOW_LLM_FALLBACK"),
            "MAIN_LLM_MODEL": os.environ.get("MAIN_LLM_MODEL"),
            "SUB_LLM_MODEL": os.environ.get("SUB_LLM_MODEL"),
            "OPENAI_DEFAULT_MODEL": os.environ.get("OPENAI_DEFAULT_MODEL"),
            "OLLAMA_DEFAULT_MODEL": os.environ.get("OLLAMA_DEFAULT_MODEL"),
        }
        for key in self.previous_env:
            os.environ.pop(key, None)
        LLMService.reset_runtime()

    def tearDown(self):
        LLMService.reset_runtime()
        for key, value in self.previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_configured_test_mode_uses_injected_model_factory(self):
        factory = FakeModelFactory()
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(test_mode_env_key="CUSTOM_TEST_MODE"),
            model_factory=factory,
        )
        os.environ["CUSTOM_TEST_MODE"] = "true"

        model = LLMService.get_model("deputy")

        self.assertEqual(model, {"kind": "test-model", "model_type": "sub"})
        self.assertEqual(factory.test_model_calls, ["sub"])
        self.assertIs(LLMService.get_model("sub"), model)

    def test_initialization_failure_can_fall_back_through_injected_factory(self):
        factory = FakeModelFactory()
        factory.raise_on_chat_model = True
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(
                allow_fallback_env_key="CUSTOM_ALLOW_FALLBACK",
                default_model_name="local-main",
            ),
            model_factory=factory,
        )
        os.environ["CUSTOM_ALLOW_FALLBACK"] = "true"

        model = LLMService.get_model("main")

        self.assertEqual(model, {"kind": "test-model", "model_type": "main"})
        self.assertEqual(factory.test_model_calls, ["main"])

    async def test_generate_text_uses_configured_fallback_text(self):
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(
                allow_fallback_env_key="CUSTOM_ALLOW_FALLBACK",
                fallback_text="模型暂不可用，已使用配置化备用文本。",
            )
        )
        os.environ["CUSTOM_ALLOW_FALLBACK"] = "true"

        with patch.object(LLMService, "get_model", side_effect=RuntimeError("no model")):
            text = await LLMService.generate_text("prompt", model_type="main")

        self.assertEqual(text, "模型暂不可用，已使用配置化备用文本。")

    def test_default_model_name_is_policy_controlled(self):
        LLMService.configure_runtime(runtime_policy=LLMRuntimePolicy(default_model_name="fallback-model"))

        self.assertEqual(LLMService._get_model_name("main"), "fallback-model")

    async def test_generate_text_uses_policy_generation_defaults(self):
        model = object()
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(
                default_system_prompt="按项目策略生成文本。",
                default_generate_max_tokens=77,
            )
        )

        with patch.object(LLMService, "get_model", return_value=model) as get_model, patch(
            "pydantic_ai.Agent"
        ) as agent_cls, patch("app.services.llm.logger.debug") as debug_log:
            agent_cls.return_value.run = AsyncMock(return_value=SimpleNamespace(data="生成结果"))

            text = await LLMService.generate_text("prompt", model_type="main")

        self.assertEqual(text, "生成结果")
        get_model.assert_called_once_with("main")
        agent_cls.assert_called_once_with(model, system_prompt="按项目策略生成文本。")
        agent_cls.return_value.run.assert_awaited_once_with("prompt")
        self.assertTrue(
            any("max_tokens=77" in call.args[0] for call in debug_log.call_args_list)
        )

    async def test_generate_text_preserves_explicit_generation_defaults(self):
        model = object()
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(
                default_system_prompt="policy default",
                default_generate_max_tokens=77,
            )
        )

        with patch.object(LLMService, "get_model", return_value=model), patch(
            "pydantic_ai.Agent"
        ) as agent_cls, patch("app.services.llm.logger.debug") as debug_log:
            agent_cls.return_value.run = AsyncMock(return_value=SimpleNamespace(data="生成结果"))

            text = await LLMService.generate_text(
                "prompt",
                model_type="main",
                system_prompt="",
                max_tokens=0,
            )

        self.assertEqual(text, "生成结果")
        agent_cls.assert_called_once_with(model, system_prompt="")
        self.assertTrue(
            any("max_tokens=0" in call.args[0] for call in debug_log.call_args_list)
        )

    def test_clean_response_uses_configured_thinking_end_tag(self):
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(thinking_end_tag="[/thinking]")
        )

        self.assertEqual(
            LLMService.clean_response("draft[/thinking] final answer"),
            "final answer",
        )
        self.assertEqual(
            LLMService.clean_response("draft</think> should remain"),
            "draft</think> should remain",
        )


if __name__ == "__main__":
    unittest.main()
