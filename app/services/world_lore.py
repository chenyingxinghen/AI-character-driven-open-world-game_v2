"""
World Lore Service for generating and managing world background stories.
Responsible for creating a consistent world setting based on player inspiration.
"""
from dataclasses import dataclass, field as dataclass_field
from typing import Callable, List, Optional, Dict, Any
from datetime import datetime, timezone
import uuid
import base64
from loguru import logger
from pydantic import BaseModel, Field

from app.core.json_parsing import extract_json_object
from app.services.database import DatabaseService
from app.core.runtime_config import RuntimeConfig
from app.services.text_generation import LLMTextGenerationRunner, TextGenerationRunner


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WorldLore(BaseModel):
    """Model for world lore entries."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    lore_type: str  # main_story, history, legend, culture, geography
    title: str
    content: str
    inspiration: Optional[str] = None
    generation_seed: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class LoreGenerationOptions(BaseModel):
    """Options for lore generation."""
    world_name: Optional[str] = None
    world_description: Optional[str] = None
    inspiration: Optional[str] = None
    themes: List[str] = Field(default_factory=list)
    setting: str = RuntimeConfig.defaults.default_setting  # fantasy, medieval, modern, sci-fi, mixed
    complexity: str = "simple"  # simple, moderate, complex
    locale: str = "zh"


@dataclass(frozen=True)
class DefaultLoreEntry:
    title: str
    content: str


@dataclass(frozen=True)
class WorldLorePolicy:
    default_lore_types: tuple[str, ...] = ("main_story", "history", "legend", "culture", "geography")
    generic_default_content: str = "This information is still shrouded in mystery..."
    unknown_lore_title: str = "Lore"
    fallback_generation_seed: str = "fallback"
    generation_model_type: str = "main"
    entry_collection_keys: tuple[str, ...] = ("entries", "lore")
    entry_lore_type_key: str = "lore_type"
    entry_title_key: str = "title"
    entry_content_key: str = "content"
    metadata_options_key: str = "options"
    default_lore_entry_titles: Dict[str, str] = dataclass_field(default_factory=lambda: {
        "main_story": "World Setting",
        "history": "Historical Era",
        "legend": "Ancient Legend",
        "culture": "Cultural Customs",
        "geography": "Geographical Overview",
    })
    default_lore_entries: Optional[Dict[str, DefaultLoreEntry]] = None
    generation_seed_factory: Optional[Callable[[str, LoreGenerationOptions], str]] = None

    def generation_seed(self, session_id: str, options: LoreGenerationOptions) -> str:
        if self.generation_seed_factory:
            return self.generation_seed_factory(session_id, options)
        seed_data = f"{session_id}-{options.inspiration or ''}-{options.setting}-{utc_now().date()}"
        return base64.b64encode(seed_data.encode()).decode()[:20]

    def default_entry(self, lore_type: str) -> DefaultLoreEntry:
        return self.default_entries().get(
            lore_type,
            DefaultLoreEntry(
                title=self.unknown_lore_title,
                content=self.generic_default_content,
            ),
        )

    def default_entries(self) -> Dict[str, DefaultLoreEntry]:
        if self.default_lore_entries is not None:
            return dict(self.default_lore_entries)
        return {
            lore_type: DefaultLoreEntry(title, self.generic_default_content)
            for lore_type, title in self.default_lore_entry_titles.items()
        }


class WorldLoreService:
    """
    World lore service.
    Generates and manages world lore based on user input.
    """

    DEFAULT_LORE_TYPES = list(WorldLorePolicy.default_lore_types)

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        lore_types: Optional[List[str]] = None,
        default_lore_entries: Optional[Dict[str, DefaultLoreEntry | Dict[str, str]]] = None,
        lore_policy: Optional[WorldLorePolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.lore_policy = lore_policy or WorldLorePolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()
        self.lore_types = lore_types or list(self.lore_policy.default_lore_types)
        self.default_lore_entries: Dict[str, DefaultLoreEntry] = self._default_lore_entries()
        if default_lore_entries:
            for lore_type, entry in default_lore_entries.items():
                self.default_lore_entries[lore_type] = self._coerce_default_lore_entry(entry)

    async def generate_world_lore_for_session(
        self,
        session_id: str,
        options: LoreGenerationOptions = None
    ) -> List[WorldLore]:
        """Generate a complete set of world lore for a session."""
        if options is None:
            options = LoreGenerationOptions()

        logger.info(f"Generating world lore for session {session_id} with options: {options}")

        try:
            # Check if lore already exists
            if self.db.has_world_lore(session_id):
                logger.info(f"World lore already exists for session {session_id}")
                return self._map_db_lore_to_model(self.db.get_world_lore(session_id))

            generation_seed = self.lore_policy.generation_seed(session_id, options)

            # Unified prompt for batch generation
            from app.prompts import WORLD_HISTORIAN_SYSTEM_PROMPT, get_world_lore_generation_prompt
            prompt = get_world_lore_generation_prompt(options)

            cleaned_output = await self.text_generator.generate(
                prompt,
                system_prompt=WORLD_HISTORIAN_SYSTEM_PROMPT,
                model_type=self.lore_policy.generation_model_type,
            )
            data = self._parse_json_safe(cleaned_output)

            generated_lore = []

            for lt in self.lore_types:
                entry = self._lore_entry(data, lt)
                title = entry.get(self.lore_policy.entry_title_key, self._get_default_title(lt))
                content = entry.get(self.lore_policy.entry_content_key, self._get_default_content(lt))

                # Save to DB
                db_lore = self.db.save_world_lore(
                    session_id=session_id,
                    lore_type=lt,
                    title=title,
                    content=content,
                    generation_seed=generation_seed,
                    inspiration=options.inspiration,
                    lore_metadata={self.lore_policy.metadata_options_key: options.model_dump()}
                )

                generated_lore.append(WorldLore(
                    id=db_lore.id,
                    session_id=db_lore.session_id,
                    lore_type=db_lore.lore_type,
                    title=db_lore.title,
                    content=db_lore.content,
                    inspiration=db_lore.inspiration,
                    generation_seed=db_lore.generation_seed,
                    metadata=db_lore.lore_metadata,
                    created_at=db_lore.created_at,
                    updated_at=db_lore.updated_at
                ))

            return generated_lore

        except Exception as e:
            logger.error(f"Failed to generate world lore: {e}")
            # Return fallbacks if generation failed
            return self._get_fallback_lore(session_id)

    def _parse_json_safe(self, text: str) -> Dict[str, Any]:
        """Attempt to extract JSON from LLM response."""
        return extract_json_object(text)

    def _lore_entry(self, data: Dict[str, Any], lore_type: str) -> Dict[str, Any]:
        entry = data.get(lore_type, {})
        if isinstance(entry, dict) and entry:
            return entry

        for collection_key in self.lore_policy.entry_collection_keys:
            entries = data.get(collection_key)
            if not isinstance(entries, list):
                continue
            for item in entries:
                if isinstance(item, dict) and item.get(self.lore_policy.entry_lore_type_key) == lore_type:
                    return item

        return {}

    def _get_default_title(self, lore_type: str) -> str:
        return self.default_lore_entries.get(
            lore_type,
            DefaultLoreEntry(title=self.lore_policy.unknown_lore_title, content=self._generic_default_content()),
        ).title

    def _get_default_content(self, lore_type: str) -> str:
        return self.default_lore_entries.get(
            lore_type,
            DefaultLoreEntry(title=self.lore_policy.unknown_lore_title, content=self._generic_default_content()),
        ).content

    def _default_lore_entries(self) -> Dict[str, DefaultLoreEntry]:
        return self.lore_policy.default_entries()

    def _generic_default_content(self) -> str:
        return self.lore_policy.generic_default_content

    def _coerce_default_lore_entry(self, entry: DefaultLoreEntry | Dict[str, str]) -> DefaultLoreEntry:
        if isinstance(entry, DefaultLoreEntry):
            return entry
        return DefaultLoreEntry(
            title=entry.get("title", self.lore_policy.unknown_lore_title),
            content=entry.get("content", self._generic_default_content()),
        )

    def _get_fallback_lore(self, session_id: str) -> List[WorldLore]:
        """Generate static fallback lore for when LLM fails."""
        return [
            WorldLore(
                session_id=session_id,
                lore_type=lt,
                title=self._get_default_title(lt),
                content=self._get_default_content(lt),
                generation_seed=self.lore_policy.fallback_generation_seed
            ) for lt in self.lore_types
        ]

    def _map_db_lore_to_model(self, db_entries: List[Any]) -> List[WorldLore]:
        return [
            WorldLore(
                id=e.id,
                session_id=e.session_id,
                lore_type=e.lore_type,
                title=e.title,
                content=e.content,
                inspiration=e.inspiration,
                generation_seed=e.generation_seed,
                metadata=e.lore_metadata,
                created_at=e.created_at,
                updated_at=e.updated_at
            ) for e in db_entries
        ]
