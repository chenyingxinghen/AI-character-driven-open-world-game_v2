from typing import Any, Optional


def _deps(ctx: Any) -> Any:
    return getattr(ctx, "deps", ctx)


async def move_to(ctx: Any, destination: str) -> str:
    """
    Compatibility helper for moving the player without importing the main agent.
    The registered runtime tools live in app.agent.core.
    """
    deps = _deps(ctx)
    world = deps.world_service
    session_id = deps.session_id

    success = world.move_player(session_id, destination)
    if success:
        loc = await world.get_location(session_id, destination)
        if loc:
            return f"moved to {loc.name}. {loc.description}"
        return f"moved toward {destination}."
    return f"Could not move to {destination}."


async def look_around(ctx: Any) -> str:
    """Inspect the current surroundings."""
    deps = _deps(ctx)
    world = deps.world_service
    char_service = deps.character_service
    session_id = deps.session_id

    loc = await world.get_current_location(session_id)
    if not loc:
        return "You are in a void."

    chars = char_service.get_nearby_characters(loc.id, session_id)
    char_desc = " ".join([f"{c.name} is here." for c in chars]) if chars else "No one else is here."

    return f"You are at {loc.name}. {loc.description}\n{char_desc}"


async def talk_to(ctx: Any, character_name: str, message: str) -> str:
    """
    Compatibility dialogue helper. It resolves nearby/session characters through the
    character service and delegates response generation when available.
    """
    deps = _deps(ctx)
    char_service = deps.character_service
    world = deps.world_service
    session_id = deps.session_id
    player_id = getattr(deps, "player_id", "player")

    character = _find_character(character_name, char_service, session_id)
    if not character:
        loc = await world.get_current_location(session_id)
        nearby = char_service.get_nearby_characters(loc.id, session_id) if loc else []
        names = ", ".join(c.name for c in nearby) if nearby else "none"
        return f"Character '{character_name}' not found. Nearby characters: {names}."

    if hasattr(char_service, "generate_character_response"):
        response = await char_service.generate_character_response(
            character_id=character.id,
            player_input=message,
            session_id=session_id,
            context={
                "player_id": player_id,
                "location": await world.get_current_location(session_id),
                "recent_dialogue": [message],
            },
        )
        return f"{character.name} says: '{response}'"

    return f"{character.name} hears you."


def _find_character(character_name: str, char_service: Any, session_id: str) -> Optional[Any]:
    normalized = character_name.strip().lower()
    candidate_id = normalized.replace(" ", "_")

    character = char_service.get_character(candidate_id)
    if character:
        return character

    session_characters = []
    if hasattr(char_service, "db") and hasattr(char_service.db, "get_session_characters"):
        session_characters = char_service.db.get_session_characters(session_id)

    for candidate in session_characters:
        candidate_name = candidate.name.strip().lower()
        if normalized == candidate_name or normalized in candidate_name or candidate_name in normalized:
            return char_service.get_character(candidate.id) or candidate

    return None
