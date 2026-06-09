from loguru import logger
from mcp.server.fastmcp import FastMCP

from app.models.world import LocationConfig
from app.services.debug_logger import debug_logger
from app.state import get_character_service, get_world_service


mcp = FastMCP("AI Game Engine V2")

world_service = get_world_service()
character_service = get_character_service()


def _find_character_by_name(character_name: str, session_id: str):
    char_id_attempt = character_name.lower().replace(" ", "_")
    character = character_service.get_character(char_id_attempt)
    if character:
        return character, char_id_attempt

    normalized_input = character_name.strip().lower()
    best_match = None
    best_match_id = None
    best_score = 0

    for candidate in character_service.db.get_session_characters(session_id):
        normalized_name = candidate.name.lower().strip()
        score = 0
        if normalized_input == normalized_name:
            score = 100
        elif normalized_input == normalized_name.split("(")[0].strip():
            score = 90
        elif normalized_input in normalized_name:
            score = 70 + len(normalized_input)
        elif normalized_name in normalized_input:
            score = 60 + len(normalized_name)

        if score > best_score:
            best_score = score
            best_match = character_service.get_character(candidate.id)
            best_match_id = candidate.id

    if best_score >= 60:
        return best_match, best_match_id

    return None, None


@mcp.tool()
async def get_current_location(session_id: str = "default") -> LocationConfig:
    """Get the player's current location details."""
    execution_id = debug_logger.start_tool_execution(
        session_id,
        "get_current_location",
        {},
    )

    try:
        result = await world_service.get_current_location(session_id)
        if result is None:
            raise ValueError(f"No current location found for session {session_id}")

        debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
        logger.info(f"[MCP DEBUG] get_current_location ok - Session: {session_id}")
        return result
    except Exception as exc:
        error_msg = str(exc)
        debug_logger.complete_tool_execution(
            session_id,
            execution_id,
            None,
            success=False,
            error=error_msg,
        )
        logger.error(f"[MCP DEBUG] get_current_location failed - Session: {session_id}, Error: {error_msg}")
        raise


@mcp.tool()
async def move_to_location(location_name_or_id: str, session_id: str = "default") -> str:
    """Move the player to a specified location."""
    execution_id = debug_logger.start_tool_execution(
        session_id,
        "move_to_location",
        {"location": location_name_or_id},
    )

    try:
        target = await world_service.get_location(session_id, location_name_or_id)
        if target is None:
            target = await world_service.generate_location(session_id, location_name_or_id)

        success = world_service.move_player(session_id, target.id)
        if not success:
            result = f"Failed to move to {location_name_or_id}."
            debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
            return result

        loc = await world_service.get_location(session_id, target.id)
        if loc is None:
            result = f"Moved to {target.id}, but location details are unavailable."
        else:
            result = f"Moved to {loc.name}. {loc.description}"

        debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
        logger.info(
            f"[MCP DEBUG] move_to_location ok - Session: {session_id}, Location: {location_name_or_id}"
        )
        return result
    except Exception as exc:
        error_msg = str(exc)
        debug_logger.complete_tool_execution(
            session_id,
            execution_id,
            None,
            success=False,
            error=error_msg,
        )
        logger.error(f"[MCP DEBUG] move_to_location failed - Session: {session_id}, Error: {error_msg}")
        raise


@mcp.tool()
async def talk_to_character(character_name: str, message: str, session_id: str = "default") -> str:
    """Talk to a character in the current location."""
    execution_id = debug_logger.start_tool_execution(
        session_id,
        "talk_to_character",
        {"character": character_name, "message": message},
    )

    try:
        character, char_id = _find_character_by_name(character_name, session_id)
        if not character or not char_id:
            result = f"Character '{character_name}' was not found in this session."
            debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
            return result

        response = await character_service.generate_character_response(
            character_id=char_id,
            player_input=message,
            session_id=session_id,
            context={"recent_dialogue": [message]},
        )
        result = f"{character.name}: {response}"

        debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
        logger.info(f"[MCP DEBUG] talk_to_character ok - Session: {session_id}, Character: {character_name}")
        return result
    except Exception as exc:
        error_msg = str(exc)
        debug_logger.complete_tool_execution(
            session_id,
            execution_id,
            None,
            success=False,
            error=error_msg,
        )
        logger.error(f"[MCP DEBUG] talk_to_character failed - Session: {session_id}, Error: {error_msg}")
        raise


@mcp.resource("world://state")
async def get_world_state_resource(session_id: str = "default") -> str:
    """Get the full world state as a resource."""
    execution_id = debug_logger.start_tool_execution(
        session_id,
        "get_world_state_resource",
        {},
    )

    try:
        loc = await world_service.get_current_location(session_id)
        if loc is None:
            raise ValueError(f"No current location found for session {session_id}")

        state = world_service.get_world_state_snapshot(session_id)
        chars = character_service.get_nearby_characters(loc.id, session_id)
        char_names = ", ".join(char.name for char in chars) if chars else "none"
        result = (
            f"Current Location: {loc.name}\n"
            f"Description: {loc.description}\n"
            f"Region: {loc.region}\n"
            f"Weather: {state.weather.value}\n"
            f"Time: {state.game_time.format_time()}\n"
            f"Characters: {char_names}"
        )

        debug_logger.complete_tool_execution(session_id, execution_id, result, success=True)
        logger.info(f"[MCP DEBUG] get_world_state_resource ok - Session: {session_id}")
        return result
    except Exception as exc:
        error_msg = str(exc)
        debug_logger.complete_tool_execution(
            session_id,
            execution_id,
            None,
            success=False,
            error=error_msg,
        )
        logger.error(f"[MCP DEBUG] get_world_state_resource failed - Session: {session_id}, Error: {error_msg}")
        raise


if __name__ == "__main__":
    mcp.run()
