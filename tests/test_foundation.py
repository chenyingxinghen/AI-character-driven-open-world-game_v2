import sys
import os
import asyncio
import unittest
try:
    from loguru import logger
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional foundation test dependency missing: {exc.name}") from exc

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

try:
    from v2.app.services.llm import LLMService
    from v2.app.agent.core import game_agent, AgentContext
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional foundation test dependency missing: {exc.name}") from exc

async def test_agent_initialization():
    logger.info("Testing LLMService...")
    try:
        model = LLMService.get_model()
        logger.info(f"Model initialized: {model}")
    except Exception as e:
        logger.error(f"LLMService failed: {e}")
        return

    logger.info("Testing Agent...")
    try:
        ctx = AgentContext(session_id="test", player_id="tester")
        # We won't actually run the agent against the strict LLM if we can't ensure it's running/mocked,
        # but we can check if the agent object is created.
        logger.info(f"Agent initialized: {game_agent}")
        # result = await game_agent.run("Hello", deps=ctx) # Uncomment to test actual generation
    except Exception as e:
        logger.error(f"Agent failed: {e}")

if __name__ == "__main__":
    asyncio.run(test_agent_initialization())
