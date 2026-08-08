import os
import unittest
from unittest.mock import patch

from app.services.llm import LLMRuntimePolicy, LLMService


class FakeModelFactory:
    def __init__(self):
        self.test_model_calls = []

    def build_test_model(self, model_type):
        self.test_model_calls.append(model_type)
        return {"model_type": model_type}

    def build_chat_model(self, model_name, provider, settings):
        raise AssertionError("foundation smoke test should not build a live chat model")


class FoundationSmokeTests(unittest.TestCase):
    def tearDown(self):
        LLMService.reset_runtime()

    def test_llm_service_uses_injected_test_model_factory(self):
        factory = FakeModelFactory()
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(test_mode_env_key="FOUNDATION_TEST_MODE"),
            model_factory=factory,
            clear_cache=True,
        )

        with patch.dict(os.environ, {"FOUNDATION_TEST_MODE": "true"}, clear=False):
            model = LLMService.get_model("sub")

        self.assertEqual(model, {"model_type": "sub"})
        self.assertEqual(factory.test_model_calls, ["sub"])


if __name__ == "__main__":
    unittest.main()
