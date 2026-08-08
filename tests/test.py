import unittest

from app.services.llm import LLMRuntimePolicy, LLMService


class LLMServiceSmokeTests(unittest.TestCase):
    def tearDown(self):
        LLMService.reset_runtime()

    def test_clean_response_uses_injected_thinking_tag(self):
        LLMService.configure_runtime(
            runtime_policy=LLMRuntimePolicy(thinking_end_tag="</policy-think>"),
            clear_cache=True,
        )

        self.assertEqual(
            LLMService.clean_response("hidden trace</policy-think>Visible answer"),
            "Visible answer",
        )


if __name__ == "__main__":
    unittest.main()
