import sys
import os
import asyncio
import unittest
try:
    from loguru import logger
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional integration test dependency missing: {exc.name}") from exc

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

try:
    from v2.app.services.world import WorldService
    from v2.app.services.character import CharacterService
    from v2.app.agent.core import game_agent, AgentContext, process_player_input
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional integration test dependency missing: {exc.name}") from exc

async def test_game_integration():
    logger.info("Initializing Services...")
    world_service = WorldService()
    character_service = CharacterService()
    
    # Create a character
    char = character_service.create_character("Elder Orion", "wise_elder")
    char.current_location_id = "town_square"
    logger.info(f"Created character: {char.name} at {char.current_location_id}")
    
    # Context
    ctx = AgentContext(
        session_id="test_session",
        player_id="test_player",
        world_service=world_service,
        character_service=character_service
    )
    
    logger.info("--- Test 1: Get World State ---")
    # We can invoke the tool directly or via agent
    # Direct tool invocation for testing logic
    # But let's try the agent processing
    
    # Mocking LLM response effectively requires mocking the model or using a real one
    # If we use a real one, it might be slow or unpredictable.
    # For this test, let's trust the LLMService is configured (which might be Ollama)
    # If Ollama is not running, this might fail or fallback.
    
    # Let's try to run a simple input
    logger.info("Sending input: 'Look around'")
    result = await process_player_input("Look around", ctx)
    logger.info(f"Agent Response: {result.response}")
    logger.info(f"Tools Used: {result.tools_used}")

    logger.info("--- Test 2: Move to Library ---")
    logger.info("Sending input: 'Go to the library'")
    result = await process_player_input("Go to the library", ctx)
    logger.info(f"Agent Response: {result.response}")
    
    logger.info("--- Test 3: Check Location ---")
    current_loc = world_service.get_current_location()
    logger.info(f"Current Location Real Check: {current_loc.name}")
    assert current_loc.id == "library"

if __name__ == "__main__":
    asyncio.run(test_game_integration())
