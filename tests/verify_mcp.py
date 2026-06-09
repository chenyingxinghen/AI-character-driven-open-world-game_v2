import sys
import os
import asyncio
from loguru import logger

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
os.environ["TEST_MODE"] = "true"

from v2.app.services.mcp_server import mcp

async def verify_mcp_config():
    logger.info("Verifying MCP Configuration...")
    logger.info(f"MCP Name: {mcp.name}")
    
    # FastMCP doesn't expose a simple list of tools easily without running, 
    # but we can inspect the internal properties or just ensure import worked.
    # We can checks the methods decorated.
    
    logger.info("Imports successful. Services initialized (in test mode).")
    
    # We can try to call one of the tools directly if they are just normal async functions wrapped
    # FastMCP tools are wrapped, but the underlying function might be accessible or callable?
    # Actually, let's just assert the module loaded and services are present.
    
    from v2.app.state import get_world_service
    world_service = get_world_service()
    loc = world_service.get_current_location()
    logger.info(f"World Service Check: Current Location = {loc.name}")
    assert loc.id == "town_square"

if __name__ == "__main__":
    asyncio.run(verify_mcp_config())
