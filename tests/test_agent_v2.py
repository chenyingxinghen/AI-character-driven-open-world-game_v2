import asyncio
import os
from dotenv import load_dotenv
import sys
import os
import unittest
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
try:
    from app.agent.core import process_player_input, AgentContext
    from app.state import get_world_service, get_character_service
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional agent test dependency missing: {exc.name}") from exc

# Load dotenv from root
env_path = os.path.join(os.path.dirname(__file__), '../../.env')
load_dotenv(dotenv_path=env_path)


@pytest.mark.skip(reason="manual live-agent smoke; run this module directly when needed")
async def test_agent():
    print("--- Starting Python V2 Agent Test ---")
    
    # Initialize services
    world_service = get_world_service()
    character_service = get_character_service()
    
    context = AgentContext(
        session_id="test_session_123",
        player_id="test_player_456",
        world_service=world_service,
        character_service=character_service
    )
    
    # Test case 1: General query
    print("\nTest Case 1: General Query")
    result = await process_player_input("Where am I?", context)
    print(f"Thought: {result.thought}")
    print(f"Response: {result.response}")
    print(f"Tools Used: {result.tools_used}")
    
    # Test case 2: Movement
    print("\nTest Case 2: Movement")
    result = await process_player_input("Go to the Forest", context)
    print(f"Thought: {result.thought}")
    print(f"Response: {result.response}")
    print(f"Tools Used: {result.tools_used}")

if __name__ == "__main__":
    print("NOTE: Ensure Ollama is running locally for this test to succeed.")
    asyncio.run(test_agent())
