"""
Database Service for SQLModel persistence.
Handles all database operations for sessions, characters, memories, and story events.
"""
from typing import Optional, List, Dict
from dataclasses import dataclass
from datetime import datetime, timezone
from contextlib import contextmanager
from loguru import logger
from sqlmodel import SQLModel, Session, create_engine, select
from sqlalchemy import desc, asc
from sqlalchemy.orm.attributes import flag_modified

from ..models.schemas import (
    GameSession,
    LocationDB,
    CharacterDB,
    CharacterStateDB,
    CharacterMemoryDB,
    CharacterRelationshipDB,
    StoryEventDB,
    DirectorInterventionDB,
    StoryBeatDB,
    WorldLoreDB,
    SessionRecapDB,
    SessionSummaryDB
)
from .database_config import ensure_sqlite_parent_dir, resolve_database_url, safe_database_url

LOGICAL_LOCATION_ID_KEY = "logical_location_id"
LOGICAL_CHARACTER_ID_KEY = "logical_character_id"


@dataclass(frozen=True)
class DatabaseDefaultsPolicy:
    logical_location_id_key: str = LOGICAL_LOCATION_ID_KEY
    logical_character_id_key: str = LOGICAL_CHARACTER_ID_KEY
    default_session_name: str = "New Adventure"
    default_game_mode: str = "free"
    default_location_region: str = "unknown"
    default_memory_type: str = "episodic"
    default_memory_importance: float = 0.5
    default_memory_emotional_intensity: float = 0.3
    default_character_memory_limit: int = 20
    default_character_memories_about_limit: int = 50
    min_memory_strength: float = 0.0
    max_memory_strength: float = 1.0
    default_intervention_effectiveness: float = 0.5
    default_intervention_limit: int = 10
    default_story_event_impact_level: int = 1
    default_story_event_limit: int = 50
    default_story_beat_type: str = "minor"
    default_story_beat_completed: bool = False
    default_include_completed_story_beats: bool = True
    default_recap_limit: int = 10


class DatabaseService:
    """
    Database service for managing persistence with SQLModel.
    Uses SQLite by default, can be configured via DATABASE_URL.
    """

    _instance: Optional["DatabaseService"] = None

    def __init__(
        self,
        db_url: Optional[str] = None,
        defaults_policy: Optional[DatabaseDefaultsPolicy] = None,
    ):
        db_url = resolve_database_url(db_url)
        ensure_sqlite_parent_dir(db_url)

        self.defaults_policy = defaults_policy or DatabaseDefaultsPolicy()
        self.db_url = db_url
        self.engine = create_engine(db_url, echo=False)
        self._init_db()
        logger.info(f"Database initialized: {safe_database_url(db_url)}")

    @classmethod
    def get_instance(
        cls,
        db_url: Optional[str] = None,
        defaults_policy: Optional[DatabaseDefaultsPolicy] = None,
    ) -> "DatabaseService":
        """Get singleton instance of database service."""
        if cls._instance is None:
            cls._instance = DatabaseService(db_url, defaults_policy=defaults_policy)
        return cls._instance

    def _init_db(self):
        """Create all tables if they don't exist."""
        SQLModel.metadata.create_all(self.engine)

    @contextmanager
    def session_scope(self):
        """Get a database session context."""
        with Session(self.engine) as session:
            yield session

    # === Session Management ===

    def create_game_session(
        self,
        player_id: str,
        session_id: str,
        session_name: Optional[str] = None,
        game_mode: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> GameSession:
        """Create a new game session."""
        resolved_session_name = (
            self.defaults_policy.default_session_name
            if session_name is None
            else session_name
        )
        resolved_game_mode = (
            self.defaults_policy.default_game_mode
            if game_mode is None
            else game_mode
        )
        with Session(self.engine) as db:
            session = GameSession(
                id=session_id,
                player_id=player_id,
                session_name=resolved_session_name,
                game_mode=resolved_game_mode,
                session_metadata=metadata or {}
            )
            db.add(session)
            db.commit()
            db.refresh(session)
            logger.info(f"Created session: {session.id}")
            return session

    def get_game_session(self, session_id: str) -> Optional[GameSession]:
        """Get a session by ID."""
        with Session(self.engine) as db:
            return db.get(GameSession, session_id)

    def get_player_sessions(self, player_id: str) -> List[GameSession]:
        """Get all sessions for a player."""
        with Session(self.engine) as db:
            statement = select(GameSession).where(
                GameSession.player_id == player_id
            ).order_by(desc(GameSession.last_activity))
            return list(db.exec(statement))

    def update_session_activity(self, session_id: str) -> None:
        """Update last activity timestamp."""
        with Session(self.engine) as db:
            game_session = db.get(GameSession, session_id)
            if game_session:
                game_session.last_activity = utc_now()
                db.add(game_session)
                db.commit()

    def update_session_metadata(self, session_id: str, updates: Dict) -> Optional[GameSession]:
        """Update session metadata."""
        with Session(self.engine) as db:
            session = db.get(GameSession, session_id)
            if session:
                # Deep merge or replace?
                # For now, simple update
                current = session.session_metadata or {}
                current.update(updates)
                session.session_metadata = current
                flag_modified(session, "session_metadata")

                session.last_activity = utc_now()
                db.add(session)
                db.commit()
                db.refresh(session)
            return session

    def update_session_location(self, session_id: str, location_id: str) -> None:
        """Update session current location."""
        with Session(self.engine) as db:
            game_session = db.get(GameSession, session_id)
            if game_session:
                game_session.current_location_id = location_id
                game_session.last_activity = utc_now()
                db.add(game_session)
                db.commit()

    # === Location Persistence ===

    def _location_logical_id(self, location: LocationDB) -> str:
        metadata = location.location_metadata or {}
        return metadata.get(self.defaults_policy.logical_location_id_key) or location.id

    def _find_location_for_session(
        self,
        db: Session,
        session_id: str,
        location_id: str,
    ) -> Optional[LocationDB]:
        statement = select(LocationDB).where(LocationDB.session_id == session_id)
        for location in db.exec(statement):
            if location.id == location_id or self._location_logical_id(location) == location_id:
                return location
        return None

    def save_location(
        self,
        session_id: str,
        location_id: str,
        name: str,
        description: str,
        region: Optional[str] = None,
        atmosphere: Optional[str] = None,
        connections: Optional[List[str]] = None,
        metadata: Optional[Dict] = None
    ) -> LocationDB:
        """Save a location."""
        resolved_region = (
            self.defaults_policy.default_location_region
            if region is None
            else region
        )
        with Session(self.engine) as db:
            loc = self._find_location_for_session(db, session_id, location_id)
            if loc:
                loc.name = name
                loc.description = description
                loc.region = resolved_region
                loc.atmosphere = atmosphere
                loc.connections = connections or []
                current_meta = loc.location_metadata or {}
                current_meta.update(metadata or {})
                if loc.id != location_id:
                    current_meta[self.defaults_policy.logical_location_id_key] = location_id
                loc.location_metadata = current_meta
                flag_modified(loc, "location_metadata")
                db.add(loc)
                db.commit()
                db.refresh(loc)
                return loc

            db_location_id = location_id
            existing_global_location = db.get(LocationDB, location_id)
            if existing_global_location and existing_global_location.session_id != session_id:
                db_location_id = f"{session_id}:{location_id}"

            location_metadata = metadata or {}
            if db_location_id != location_id:
                location_metadata = {
                    **location_metadata,
                    self.defaults_policy.logical_location_id_key: location_id,
                }

            loc = LocationDB(
                id=db_location_id,
                session_id=session_id,
                name=name,
                description=description,
                region=resolved_region,
                atmosphere=atmosphere,
                connections=connections or [],
                location_metadata=location_metadata
            )
            db.add(loc)
            db.commit()
            db.refresh(loc)
            return loc

    def get_location(self, location_id: str) -> Optional[LocationDB]:
        """Get a location by ID."""
        with Session(self.engine) as db:
            return db.get(LocationDB, location_id)

    def get_location_for_session(self, session_id: str, location_id: str) -> Optional[LocationDB]:
        """Get a location by logical ID scoped to a session."""
        with Session(self.engine) as db:
            return self._find_location_for_session(db, session_id, location_id)

    def get_session_locations(self, session_id: str) -> List[LocationDB]:
        """Get all locations in a session."""
        with Session(self.engine) as db:
            statement = select(LocationDB).where(LocationDB.session_id == session_id)
            return list(db.exec(statement))

    # === Character Persistence ===

    def _character_logical_id(self, character: CharacterDB) -> str:
        metadata = character.char_metadata or {}
        return metadata.get(self.defaults_policy.logical_character_id_key) or character.id

    def _find_character_for_session(
        self,
        db: Session,
        session_id: str,
        character_id: str,
    ) -> Optional[CharacterDB]:
        statement = select(CharacterDB).where(CharacterDB.session_id == session_id)
        for character in db.exec(statement):
            if character.id == character_id or self._character_logical_id(character) == character_id:
                return character
        return None

    def save_character(
        self,
        session_id: str,
        character_id: str,
        name: str,
        archetype_id: str,
        description: str,
        background: Optional[str] = None,
        current_location_id: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> CharacterDB:
        """Save a character to the database."""
        with Session(self.engine) as db:
            existing = self._find_character_for_session(db, session_id, character_id)
            if existing:
                existing.name = name
                existing.description = description
                existing.background = background
                existing.current_location_id = current_location_id
                current_meta = existing.char_metadata or {}
                current_meta.update(metadata or {})
                if existing.id != character_id:
                    current_meta[self.defaults_policy.logical_character_id_key] = character_id
                existing.char_metadata = current_meta
                flag_modified(existing, "char_metadata")
                db.add(existing)
                db.commit()
                db.refresh(existing)
                return existing

            db_character_id = character_id
            existing_global_character = db.get(CharacterDB, character_id)
            if existing_global_character and existing_global_character.session_id != session_id:
                db_character_id = f"{session_id}:{character_id}"

            char_metadata = metadata or {}
            if db_character_id != character_id:
                char_metadata = {
                    **char_metadata,
                    self.defaults_policy.logical_character_id_key: character_id,
                }

            char = CharacterDB(
                id=db_character_id,
                session_id=session_id,
                name=name,
                archetype_id=archetype_id,
                description=description,
                background=background,
                current_location_id=current_location_id,
                char_metadata=char_metadata
            )
            db.add(char)
            db.commit()
            db.refresh(char)
            return char

    def update_character_location(
        self,
        character_id: str,
        session_id: str,
        location_id: str,
    ) -> Optional[CharacterDB]:
        """Update a character's current location inside a session."""
        with Session(self.engine) as db:
            character = self._find_character_for_session(db, session_id, character_id)
            if not character:
                return None
            character.current_location_id = location_id
            db.add(character)
            db.commit()
            db.refresh(character)
            return character

    def get_character_by_id(self, character_id: str) -> Optional[CharacterDB]:
        """Get a character by ID."""
        with Session(self.engine) as db:
            return db.get(CharacterDB, character_id)

    def get_character_by_id_for_session(
        self,
        character_id: str,
        session_id: str,
    ) -> Optional[CharacterDB]:
        """Get a character by ID scoped to a session."""
        with Session(self.engine) as db:
            return self._find_character_for_session(db, session_id, character_id)

    def get_session_characters(self, session_id: str) -> List[CharacterDB]:
        """Get all characters in a session."""
        with Session(self.engine) as db:
            statement = select(CharacterDB).where(CharacterDB.session_id == session_id)
            return list(db.exec(statement))

    def save_character_state(
        self,
        character_id: str,
        session_id: str,
        emotional_state: dict,
        current_goals: List[str],
        last_action: Optional[str] = None,
        last_spoken: Optional[str] = None
    ) -> CharacterStateDB:
        """Save character's emotional/runtime state."""
        with Session(self.engine) as db:
            statement = select(CharacterStateDB).where(
                CharacterStateDB.character_id == character_id,
                CharacterStateDB.session_id == session_id
            )
            existing = db.exec(statement).first()

            if existing:
                for key, value in emotional_state.items():
                    if hasattr(existing, key):
                        setattr(existing, key, value)
                existing.current_goals = current_goals
                existing.last_action = last_action
                existing.last_spoken = last_spoken
                existing.updated_at = utc_now()
                db.add(existing)
                db.commit()
                db.refresh(existing)
                return existing

            state = CharacterStateDB(
                character_id=character_id,
                session_id=session_id,
                current_goals=current_goals,
                last_action=last_action,
                last_spoken=last_spoken,
                **emotional_state
            )
            db.add(state)
            db.commit()
            db.refresh(state)
            return state

    def get_character_state(
        self,
        character_id: str,
        session_id: str
    ) -> Optional[CharacterStateDB]:
        """Get character's emotional/runtime state."""
        with Session(self.engine) as db:
            statement = select(CharacterStateDB).where(
                CharacterStateDB.character_id == character_id,
                CharacterStateDB.session_id == session_id
            )
            return db.exec(statement).first()

    # === Memory Persistence ===

    def save_memory(
        self,
        character_id: str,
        session_id: str,
        content: str,
        memory_type: Optional[str] = None,
        importance: Optional[float] = None,
        emotional_intensity: Optional[float] = None,
        related_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> CharacterMemoryDB:
        """Save a memory to the database."""
        resolved_memory_type = (
            self.defaults_policy.default_memory_type
            if memory_type is None
            else memory_type
        )
        resolved_importance = (
            self.defaults_policy.default_memory_importance
            if importance is None
            else importance
        )
        resolved_emotional_intensity = (
            self.defaults_policy.default_memory_emotional_intensity
            if emotional_intensity is None
            else emotional_intensity
        )
        with Session(self.engine) as db:
            memory = CharacterMemoryDB(
                character_id=character_id,
                session_id=session_id,
                content=content,
                memory_type=resolved_memory_type,
                importance=resolved_importance,
                emotional_intensity=resolved_emotional_intensity,
                related_character_ids=related_character_ids or [],
                location_id=location_id,
                tags=tags or []
            )
            db.add(memory)
            db.commit()
            db.refresh(memory)
            return memory

    def get_character_memories(
        self,
        character_id: str,
        session_id: str,
        limit: Optional[int] = None
    ) -> List[CharacterMemoryDB]:
        """Get memories for a character."""
        resolved_limit = (
            self.defaults_policy.default_character_memory_limit
            if limit is None
            else limit
        )
        with Session(self.engine) as db:
            statement = select(CharacterMemoryDB).where(
                CharacterMemoryDB.character_id == character_id,
                CharacterMemoryDB.session_id == session_id
            ).order_by(desc(CharacterMemoryDB.current_strength)).limit(resolved_limit)
            return list(db.exec(statement))

    def get_character_memories_about(
        self,
        character_id: str,
        target_character_id: str,
        session_id: str,
        limit: Optional[int] = None
    ) -> List[CharacterMemoryDB]:
        """Get memories for a character that reference another character."""
        resolved_limit = (
            self.defaults_policy.default_character_memories_about_limit
            if limit is None
            else limit
        )
        with Session(self.engine) as db:
            statement = select(CharacterMemoryDB).where(
                CharacterMemoryDB.character_id == character_id,
                CharacterMemoryDB.session_id == session_id
            ).order_by(desc(CharacterMemoryDB.current_strength))
            memories = list(db.exec(statement))
            return [
                memory for memory in memories
                if target_character_id in (memory.related_character_ids or [])
            ][:resolved_limit]

    def update_memory_strength(self, memory_id: str, current_strength: float) -> bool:
        """Update a persisted memory's decayed strength."""
        with Session(self.engine) as db:
            memory = db.get(CharacterMemoryDB, memory_id)
            if not memory:
                return False
            memory.current_strength = max(
                self.defaults_policy.min_memory_strength,
                min(self.defaults_policy.max_memory_strength, current_strength),
            )
            db.add(memory)
            db.commit()
            return True

    # === Relationship Persistence ===

    def save_relationship(
        self,
        source_character_id: str,
        target_character_id: str,
        session_id: str,
        trust: float,
        familiarity: float,
        affection: float,
        respect: float,
        relationship_type: str,
        interaction_count: int,
        shared_experiences: List[str]
    ) -> CharacterRelationshipDB:
        """Save a relationship to the database."""
        with Session(self.engine) as db:
            statement = select(CharacterRelationshipDB).where(
                CharacterRelationshipDB.source_character_id == source_character_id,
                CharacterRelationshipDB.target_character_id == target_character_id,
                CharacterRelationshipDB.session_id == session_id
            )
            existing = db.exec(statement).first()

            if existing:
                existing.trust = trust
                existing.familiarity = familiarity
                existing.affection = affection
                existing.respect = respect
                existing.relationship_type = relationship_type
                existing.interaction_count = interaction_count
                existing.shared_experiences = shared_experiences
                existing.updated_at = utc_now()
                db.add(existing)
                db.commit()
                db.refresh(existing)
                return existing

            rel = CharacterRelationshipDB(
                source_character_id=source_character_id,
                target_character_id=target_character_id,
                session_id=session_id,
                trust=trust,
                familiarity=familiarity,
                affection=affection,
                respect=respect,
                relationship_type=relationship_type,
                interaction_count=interaction_count,
                shared_experiences=shared_experiences
            )
            db.add(rel)
            db.commit()
            db.refresh(rel)
            return rel

    def get_relationship(
        self,
        source_character_id: str,
        target_character_id: str,
        session_id: str
    ) -> Optional[CharacterRelationshipDB]:
        """Get a specific relationship."""
        with Session(self.engine) as db:
            statement = select(CharacterRelationshipDB).where(
                CharacterRelationshipDB.source_character_id == source_character_id,
                CharacterRelationshipDB.target_character_id == target_character_id,
                CharacterRelationshipDB.session_id == session_id
            )
            return db.exec(statement).first()

    def get_character_relationships(
        self,
        character_id: str,
        session_id: str
    ) -> List[CharacterRelationshipDB]:
        """Get all relationships for a character."""
        with Session(self.engine) as db:
            statement = select(CharacterRelationshipDB).where(
                CharacterRelationshipDB.source_character_id == character_id,
                CharacterRelationshipDB.session_id == session_id
            )
            return list(db.exec(statement))

    # === Intervention Persistence ===

    def save_intervention(
        self,
        session_id: str,
        intervention_type: str,
        content: str,
        effectiveness: Optional[float] = None,
        reason: Optional[str] = None
    ) -> DirectorInterventionDB:
        """Save a director intervention."""
        resolved_effectiveness = (
            self.defaults_policy.default_intervention_effectiveness
            if effectiveness is None
            else effectiveness
        )
        with Session(self.engine) as db:
            intervention = DirectorInterventionDB(
                session_id=session_id,
                intervention_type=intervention_type,
                content=content,
                effectiveness=resolved_effectiveness,
                reason=reason
            )
            db.add(intervention)
            db.commit()
            db.refresh(intervention)
            return intervention

    def get_interventions(
        self,
        session_id: str,
        limit: Optional[int] = None
    ) -> List[DirectorInterventionDB]:
        """Get intervention history."""
        resolved_limit = (
            self.defaults_policy.default_intervention_limit
            if limit is None
            else limit
        )
        with Session(self.engine) as db:
            statement = select(DirectorInterventionDB).where(
                DirectorInterventionDB.session_id == session_id
            ).order_by(desc(DirectorInterventionDB.created_at)).limit(resolved_limit)
            return list(db.exec(statement))

    # === Story Event Persistence ===

    def save_story_event(
        self,
        session_id: str,
        event_type: str,
        description: str,
        involved_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        impact_level: Optional[int] = None,
        story_data: Optional[dict] = None
    ) -> StoryEventDB:
        """Save a story event."""
        resolved_impact_level = (
            self.defaults_policy.default_story_event_impact_level
            if impact_level is None
            else impact_level
        )
        with Session(self.engine) as db:
            event = StoryEventDB(
                session_id=session_id,
                event_type=event_type,
                description=description,
                location_id=location_id,
                involved_character_ids=involved_character_ids or [],
                impact_level=resolved_impact_level,
                story_data=story_data or {}
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            return event

    def get_session_events(
        self,
        session_id: str,
        limit: Optional[int] = None
    ) -> List[StoryEventDB]:
        """Get story events for a session."""
        resolved_limit = (
            self.defaults_policy.default_story_event_limit
            if limit is None
            else limit
        )
        with Session(self.engine) as db:
            statement = select(StoryEventDB).where(
                StoryEventDB.session_id == session_id
            ).order_by(desc(StoryEventDB.created_at)).limit(resolved_limit)
            return list(db.exec(statement))

    # === Story Beat Persistence ===

    def save_story_beat(
        self,
        session_id: str,
        title: str,
        description: str,
        beat_type: Optional[str] = None,
        is_completed: Optional[bool] = None,
        completion_conditions: Optional[List[str]] = None
    ) -> StoryBeatDB:
        """Save a story beat."""
        resolved_beat_type = (
            self.defaults_policy.default_story_beat_type
            if beat_type is None
            else beat_type
        )
        resolved_is_completed = (
            self.defaults_policy.default_story_beat_completed
            if is_completed is None
            else is_completed
        )
        with Session(self.engine) as db:
            beat = StoryBeatDB(
                session_id=session_id,
                title=title,
                description=description,
                beat_type=resolved_beat_type,
                is_completed=resolved_is_completed,
                completion_conditions=completion_conditions or []
            )
            db.add(beat)
            db.commit()
            db.refresh(beat)
            return beat

    def get_active_story_beats(self, session_id: str) -> List[StoryBeatDB]:
        """Get active (incomplete) story beats."""
        with Session(self.engine) as db:
            statement = select(StoryBeatDB).where(
                StoryBeatDB.session_id == session_id,
                StoryBeatDB.is_completed == False
            )
            return list(db.exec(statement))

    def get_session_story_beats(
        self,
        session_id: str,
        include_completed: Optional[bool] = None
    ) -> List[StoryBeatDB]:
        """Get story beats for a session."""
        resolved_include_completed = (
            self.defaults_policy.default_include_completed_story_beats
            if include_completed is None
            else include_completed
        )
        with Session(self.engine) as db:
            statement = select(StoryBeatDB).where(StoryBeatDB.session_id == session_id)
            if not resolved_include_completed:
                statement = statement.where(StoryBeatDB.is_completed == False)
            statement = statement.order_by(asc(StoryBeatDB.created_at))
            return list(db.exec(statement))

    def mark_beat_completed(self, beat_id: str) -> Optional[StoryBeatDB]:
        """Mark a story beat as completed."""
        with Session(self.engine) as db:
            beat = db.get(StoryBeatDB, beat_id)
            if beat:
                beat.is_completed = True
                beat.triggered_at = utc_now()
                db.add(beat)
                db.commit()
                db.refresh(beat)
            return beat

    # === World Lore Persistence ===

    def save_world_lore(
        self,
        session_id: str,
        lore_type: str,
        title: str,
        content: str,
        generation_seed: str,
        inspiration: Optional[str] = None,
        lore_metadata: Optional[Dict] = None
    ) -> WorldLoreDB:
        """Save a world lore entry."""
        with Session(self.engine) as db:
            lore = WorldLoreDB(
                session_id=session_id,
                lore_type=lore_type,
                title=title,
                content=content,
                generation_seed=generation_seed,
                inspiration=inspiration,
                lore_metadata=lore_metadata or {}
            )
            db.add(lore)
            db.commit()
            db.refresh(lore)
            return lore

    def get_world_lore(self, session_id: str, lore_type: Optional[str] = None) -> List[WorldLoreDB]:
        """Get world lore for a session, optionally filtered by type."""
        with Session(self.engine) as db:
            statement = select(WorldLoreDB).where(WorldLoreDB.session_id == session_id)
            if lore_type:
                statement = statement.where(WorldLoreDB.lore_type == lore_type)
            return list(db.exec(statement))

    def has_world_lore(self, session_id: str) -> bool:
        """Check if a session already has world lore."""
        with Session(self.engine) as db:
            statement = select(WorldLoreDB).where(WorldLoreDB.session_id == session_id).limit(1)
            return db.exec(statement).first() is not None

    # === Session Recap & Summary Persistence ===

    def create_session_summary(
        self,
        session_id: str,
        total_events: int,
        total_interactions: int,
        unique_characters_involved: List[str],
        locations_visited: List[str],
        narrative_summary: str,
        emotional_arc: str,
        key_themes: List[str],
        first_event_time: Optional[datetime] = None,
        last_event_time: Optional[datetime] = None,
        summary_metadata: Optional[Dict] = None
    ) -> SessionSummaryDB:
        """Create a new session summary."""
        with Session(self.engine) as db:
            summary = SessionSummaryDB(
                session_id=session_id,
                total_events=total_events,
                total_interactions=total_interactions,
                unique_characters_involved=unique_characters_involved,
                locations_visited=locations_visited,
                narrative_summary=narrative_summary,
                emotional_arc=emotional_arc,
                key_themes=key_themes,
                first_event_time=first_event_time,
                last_event_time=last_event_time,
                summary_metadata=summary_metadata or {}
            )
            db.add(summary)
            db.commit()
            db.refresh(summary)
            return summary

    def get_session_summary(self, session_id: str) -> Optional[SessionSummaryDB]:
        """Get session summary by session ID."""
        with Session(self.engine) as db:
            statement = select(SessionSummaryDB).where(SessionSummaryDB.session_id == session_id)
            return db.exec(statement).first()

    def update_session_summary(self, summary: SessionSummaryDB) -> SessionSummaryDB:
        """Update an existing session summary."""
        with Session(self.engine) as db:
            summary.updated_at = utc_now()
            db.add(summary)
            db.commit()
            db.refresh(summary)
            return summary

    def create_session_recap(
        self,
        session_id: str,
        title: str,
        summary: str,
        key_events: List[str],
        character_developments: List[Dict],
        start_time: datetime,
        end_time: datetime,
        recap_metadata: Optional[Dict] = None
    ) -> SessionRecapDB:
        """Create a new session recap."""
        with Session(self.engine) as db:
            recap = SessionRecapDB(
                session_id=session_id,
                title=title,
                summary=summary,
                key_events=key_events,
                character_developments=character_developments,
                start_time=start_time,
                end_time=end_time,
                recap_metadata=recap_metadata or {}
            )
            db.add(recap)
            db.commit()
            db.refresh(recap)
            return recap

    def get_session_recaps(
        self,
        session_id: str,
        limit: Optional[int] = None,
    ) -> List[SessionRecapDB]:
        """Get session recaps ordered by creation time."""
        resolved_limit = (
            self.defaults_policy.default_recap_limit
            if limit is None
            else limit
        )
        with Session(self.engine) as db:
            statement = select(SessionRecapDB).where(
                SessionRecapDB.session_id == session_id
            ).order_by(desc(SessionRecapDB.created_at)).limit(resolved_limit)
            return list(db.exec(statement))

    def get_events_after_time(self, session_id: str, cutoff_time: datetime) -> List[StoryEventDB]:
        """Get events after a specific time."""
        with Session(self.engine) as db:
            statement = select(StoryEventDB).where(
                StoryEventDB.session_id == session_id,
                StoryEventDB.created_at >= cutoff_time
            ).order_by(asc(StoryEventDB.created_at))
            return list(db.exec(statement))

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all its associated data."""
        try:
            with Session(self.engine) as db:
                # Delete all related data in proper order (foreign key constraints)

                # 1. Delete story beats
                statement = select(StoryBeatDB).where(StoryBeatDB.session_id == session_id)
                beats = db.exec(statement).all()
                for beat in beats:
                    db.delete(beat)

                # 2. Delete story events
                statement = select(StoryEventDB).where(StoryEventDB.session_id == session_id)
                events = db.exec(statement).all()
                for event in events:
                    db.delete(event)

                # 3. Delete director interventions
                statement = select(DirectorInterventionDB).where(DirectorInterventionDB.session_id == session_id)
                interventions = db.exec(statement).all()
                for intervention in interventions:
                    db.delete(intervention)

                # 4. Delete character relationships
                statement = select(CharacterRelationshipDB).where(CharacterRelationshipDB.session_id == session_id)
                relationships = db.exec(statement).all()
                for relationship in relationships:
                    db.delete(relationship)

                # 5. Delete character memories
                statement = select(CharacterMemoryDB).where(CharacterMemoryDB.session_id == session_id)
                memories = db.exec(statement).all()
                for memory in memories:
                    db.delete(memory)

                # 6. Delete character states
                statement = select(CharacterStateDB).where(CharacterStateDB.session_id == session_id)
                states = db.exec(statement).all()
                for state in states:
                    db.delete(state)

                # 7. Delete characters
                statement = select(CharacterDB).where(CharacterDB.session_id == session_id)
                characters = db.exec(statement).all()
                for character in characters:
                    db.delete(character)

                # 8. Delete locations
                statement = select(LocationDB).where(LocationDB.session_id == session_id)
                locations = db.exec(statement).all()
                for location in locations:
                    db.delete(location)

                # 9. Delete world lore
                statement = select(WorldLoreDB).where(WorldLoreDB.session_id == session_id)
                lores = db.exec(statement).all()
                for lore in lores:
                    db.delete(lore)

                # 10. Finally, delete the session itself
                session = db.get(GameSession, session_id)
                if session:
                    db.delete(session)

                # Commit all deletions
                db.commit()
                logger.info(f"Successfully deleted session: {session_id}")
                return True

        except Exception as e:
            logger.error(f"Failed to delete session {session_id}: {e}")
            return False
def utc_now() -> datetime:
    return datetime.now(timezone.utc)
