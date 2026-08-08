"""
Director Service for story guidance and intervention.
Evaluates game state and provides narrative guidance to maintain story coherence.
"""
from dataclasses import dataclass, field
import inspect
import re
from typing import Optional, List, Dict, Any, Callable
from datetime import UTC, datetime
from pydantic import BaseModel, Field
from loguru import logger
import uuid

from app.core.json_parsing import extract_json_object
from app.services.database import DatabaseService
from app.services.text_generation import LLMTextGenerationRunner, TextGenerationRunner
from app.core.runtime_config import RuntimeConfig
from app.core.serialization import dump_model


# === Data Models ===

class DirectorContext(BaseModel):
    """Context for director evaluation."""
    session_id: str
    player_id: str
    current_location: str
    recent_actions: List[str] = Field(default_factory=list)
    recent_dialogue: List[str] = Field(default_factory=list)
    story_state: Dict[str, Any] = Field(default_factory=dict)
    character_states: Dict[str, Any] = Field(default_factory=dict)
    tension_level: float = Field(default=0.5, ge=0.0, le=1.0)
    pacing: str = "normal"  # slow, normal, fast


class InterventionDecision(BaseModel):
    """Decision from the director about whether to intervene."""
    should_intervene: bool = False
    intervention_type: str = "none"  # none, hint, event, dialogue_guide, atmosphere
    content: str = ""
    urgency: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""


class DirectorIntervention(BaseModel):
    """A recorded director intervention."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    intervention_type: str
    content: str
    effectiveness: float = 0.5
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class StoryBeat(BaseModel):
    """A story beat or plot point for tracking."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    title: str
    description: str
    beat_type: str = "minor"  # minor, major, climax, resolution
    is_completed: bool = False
    triggered_at: Optional[datetime] = None
    completion_conditions: List[str] = Field(default_factory=list)


class StoryOutline(BaseModel):
    """High-level story outline for guided mode."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    title: str
    theme: str
    setting: str
    main_conflict: str
    acts: List[Dict[str, Any]] = Field(default_factory=list)
    key_characters: List[str] = Field(default_factory=list)
    story_beats: List[StoryBeat] = Field(default_factory=list)
    current_act: int = 1


@dataclass
class InterventionHandlingContext:
    service: Any
    story_context: DirectorContext
    decision: InterventionDecision


@dataclass(frozen=True)
class DefaultStoryBeat:
    title: str
    description: str
    beat_type: str
    completion_conditions: tuple[str, ...]

    def build(self, session_id: str) -> StoryBeat:
        return StoryBeat(
            session_id=session_id,
            title=self.title,
            description=self.description,
            beat_type=self.beat_type,
            completion_conditions=list(self.completion_conditions),
        )


@dataclass(frozen=True)
class StoryOutlineFallbackPolicy:
    title: str = "An Adventure"
    main_conflict: str = "Unknown challenges await"
    parse_title_template: str = "A {theme_title} Tale"
    parse_main_conflict: str = "To be revealed through play"
    metadata_key: str = "story_outline"
    title_key: str = "title"
    theme_key: str = "theme"
    setting_key: str = "setting"
    main_conflict_key: str = "main_conflict"
    acts_key: str = "acts"
    story_beats_keys: tuple[str, ...] = ("story_beats", "beats")
    key_characters_key: str = "key_characters"
    current_act_key: str = "current_act"
    act_number_key: str = "number"
    act_title_key: str = "title"
    act_summary_keys: tuple[str, ...] = ("summary", "description")
    act_output_number_key: str = "number"
    act_output_title_key: str = "title"
    act_output_summary_key: str = "summary"
    act_passthrough_list_keys: tuple[str, ...] = ("key_events", "core_events", "characters")
    default_act_title_template: str = "Act {index}"
    beat_title_key: str = "title"
    beat_description_keys: tuple[str, ...] = ("description", "summary")
    beat_type_keys: tuple[str, ...] = ("beat_type", "type")
    beat_completion_condition_keys: tuple[str, ...] = ("completion_conditions", "conditions")
    default_beat_title: str = "Untitled Beat"
    default_beat_type: str = "minor"
    acts: tuple[Dict[str, Any], ...] = field(
        default_factory=lambda: (
            {"number": 1, "title": "Arrival", "summary": "Establish the world and its immediate tensions"},
            {"number": 2, "title": "Discovery", "summary": "Uncover the central mystery or opportunity"},
            {"number": 3, "title": "Resolution", "summary": "Face the consequences of earlier choices"},
        )
    )
    initial_beats: tuple[DefaultStoryBeat, ...] = field(
        default_factory=lambda: (
            DefaultStoryBeat(
                title="First Contact",
                description="Player meets their first NPC and learns about the world",
                beat_type="minor",
                completion_conditions=("talk_to_npc",),
            ),
            DefaultStoryBeat(
                title="The Call",
                description="Player receives their first quest or objective",
                beat_type="major",
                completion_conditions=("receive_quest",),
            ),
            DefaultStoryBeat(
                title="Exploration",
                description="Player explores new locations",
                beat_type="minor",
                completion_conditions=("visit_3_locations",),
            ),
        )
    )

    def build_outline(self, session_id: str, theme: str, setting: str) -> StoryOutline:
        return StoryOutline(
            session_id=session_id,
            title=self.title,
            theme=theme,
            setting=setting,
            main_conflict=self.main_conflict,
            acts=self.build_acts(),
            story_beats=self.build_initial_beats(session_id),
        )

    def build_acts(self) -> List[Dict[str, Any]]:
        return [dict(act) for act in self.acts]

    def build_initial_beats(self, session_id: str) -> List[StoryBeat]:
        return [beat.build(session_id) for beat in self.initial_beats]

    def parsed_title(self, data: Dict[str, Any], fallback_theme: str) -> str:
        title = data.get(self.title_key)
        if title:
            return str(title).strip()
        return self.parse_title_template.format(
            theme=fallback_theme,
            theme_title=fallback_theme.title(),
        ).strip()

    def parsed_main_conflict(self, data: Dict[str, Any]) -> str:
        return str(data.get(self.main_conflict_key) or self.parse_main_conflict).strip()

    def first_value(self, data: Dict[str, Any], keys: tuple[str, ...]) -> Any:
        for key in keys:
            value = data.get(key)
            if value:
                return value
        return None


@dataclass(frozen=True)
class DirectorPacingPolicy:
    base_tension: float = 0.3
    tension_keywords: tuple[str, ...] = ("danger", "conflict", "threat", "attack", "enemy", "fear")
    keyword_tension_increment: float = 0.1
    negative_emotion_keys: tuple[str, ...] = ("anger", "fear", "sadness")
    negative_emotion_weight: float = 0.2
    max_tension: float = 1.0
    high_tension_threshold: float = 0.7
    low_tension_threshold: float = 0.3
    recent_major_beat_window: int = 3
    major_beat_type: str = "major"
    high_tension_pacing: str = "slow"
    low_tension_pacing: str = "fast"
    default_pacing: str = "normal"


@dataclass(frozen=True)
class DirectorGenerationPolicy:
    intervention_decision_model_type: str = "sub"
    story_outline_model_type: str = "sub"
    intervention_prefix: str = "INTERVENE:"
    type_prefix: str = "TYPE:"
    content_prefix: str = "CONTENT:"
    reason_prefix: str = "REASON:"
    truthy_intervention_values: tuple[str, ...] = ("yes", "true", "1")
    default_should_intervene: bool = False

    def is_truthy_intervention(self, value: str) -> bool:
        return value.strip().lower() in self.truthy_intervention_values


InterventionHandler = Callable[[InterventionHandlingContext], Any]
PromptGuidanceFormatter = Callable[[DirectorIntervention], str]
DirectorCharacterResolver = Callable[[DirectorContext], str]


# === Director Service ===

class DirectorService:
    """
    Director service for story guidance.
    Evaluates game state and provides interventions to maintain narrative coherence.
    Stateless w.r.t session - relies on DB.
    """

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        dialogue_service: Any = None,
        event_service: Any = None,
        intervention_handlers: Optional[Dict[str, InterventionHandler]] = None,
        guidance_formatters: Optional[Dict[str, PromptGuidanceFormatter]] = None,
        dialogue_character_resolver: Optional[DirectorCharacterResolver] = None,
        story_outline_policy: Optional[StoryOutlineFallbackPolicy] = None,
        pacing_policy: Optional[DirectorPacingPolicy] = None,
        generation_policy: Optional[DirectorGenerationPolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.dialogue_service = dialogue_service
        self.event_service = event_service
        self.current_guidance: Optional[Dict[str, Any]] = None
        self.story_outline_policy = story_outline_policy or StoryOutlineFallbackPolicy()
        self.pacing_policy = pacing_policy or DirectorPacingPolicy()
        self.generation_policy = generation_policy or DirectorGenerationPolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()
        self.dialogue_character_resolver = (
            dialogue_character_resolver or self._default_dialogue_character_resolver
        )
        self.intervention_handlers: Dict[str, InterventionHandler] = self._default_intervention_handlers()
        if intervention_handlers:
            self.intervention_handlers.update(intervention_handlers)
        self.guidance_formatters: Dict[str, PromptGuidanceFormatter] = self._default_guidance_formatters()
        if guidance_formatters:
            self.guidance_formatters.update(guidance_formatters)

    def register_intervention_handler(self, intervention_type: str, handler: InterventionHandler) -> None:
        self.intervention_handlers[intervention_type] = handler

    def register_guidance_formatter(self, intervention_type: str, formatter: PromptGuidanceFormatter) -> None:
        self.guidance_formatters[intervention_type] = formatter

    def set_dialogue_character_resolver(self, resolver: DirectorCharacterResolver) -> None:
        self.dialogue_character_resolver = resolver

    def configure_dependencies(
        self,
        dialogue_service: Any = None,
        event_service: Any = None,
    ) -> "DirectorService":
        """Allow state/bootstrap code to wire optional collaborators explicitly."""
        if dialogue_service is not None:
            self.dialogue_service = dialogue_service
        if event_service is not None:
            self.event_service = event_service
        return self

    async def evaluate_and_intervene(
        self,
        context: DirectorContext,
        persist: bool = True,
    ) -> Optional[DirectorIntervention]:
        """
        Evaluate the current game state and decide if intervention is needed.
        Returns an intervention if one is warranted, None otherwise.
        """
        try:
            decision = await self._generate_intervention_decision(context)

            if not decision.should_intervene:
                self.current_guidance = None
                return None

            self.current_guidance = None
            content = await self._resolve_intervention_content(context, decision)
            if content is None:
                return None

            if persist:
                int_db = self.db.save_intervention(
                    session_id=context.session_id,
                    intervention_type=decision.intervention_type,
                    content=content,
                    effectiveness=decision.urgency,
                    reason=decision.reason
                )
                intervention = DirectorIntervention(
                    id=int_db.id,
                    session_id=int_db.session_id,
                    intervention_type=int_db.intervention_type,
                    content=int_db.content,
                    effectiveness=int_db.effectiveness,
                    timestamp=int_db.created_at
                )
            else:
                intervention = DirectorIntervention(
                    session_id=context.session_id,
                    intervention_type=decision.intervention_type,
                    content=content,
                    effectiveness=decision.urgency,
                )

            logger.info(
                f"Director intervention: {decision.intervention_type} "
                f"for session {context.session_id}"
            )

            return intervention

        except Exception as e:
            logger.error(f"Director evaluation failed: {e}")
            return None

    def build_prompt_guidance(self, intervention: Optional[DirectorIntervention]) -> str:
        """Convert a director intervention into prompt text for the current turn."""
        if not intervention or not intervention.content:
            return ""

        formatter = self.guidance_formatters.get(intervention.intervention_type, self._format_default_guidance)
        return formatter(intervention)

    async def _resolve_intervention_content(
        self,
        context: DirectorContext,
        decision: InterventionDecision,
    ) -> Optional[str]:
        handler = self.intervention_handlers.get(decision.intervention_type)
        if not handler:
            return decision.content

        result = handler(InterventionHandlingContext(
            service=self,
            story_context=context,
            decision=decision,
        ))
        if inspect.isawaitable(result):
            result = await result
        return result

    def _default_intervention_handlers(self) -> Dict[str, InterventionHandler]:
        return {
            "dialogue_guide": self._handle_dialogue_guide_intervention,
            "event": self._handle_event_intervention,
        }

    def _default_guidance_formatters(self) -> Dict[str, PromptGuidanceFormatter]:
        return {
            "event": self._format_event_guidance,
            "dialogue_guide": self._format_dialogue_guidance,
        }

    async def _handle_dialogue_guide_intervention(
        self,
        context: InterventionHandlingContext,
    ) -> Optional[str]:
        if not self.dialogue_service:
            logger.warning("Dialogue guidance requested but dialogue service is unavailable")
            return None
        character_name = self.dialogue_character_resolver(context.story_context)
        guidance = await self.dialogue_service.generate_guidance(
            character_name=character_name,
            current_location=context.story_context.current_location,
            target_outcome=context.decision.content,
            recent_dialogue=context.story_context.recent_dialogue,
        )
        self.current_guidance = dump_model(guidance, mode="json")
        return guidance.content

    def _default_dialogue_character_resolver(self, context: DirectorContext) -> str:
        story_state = getattr(context, "story_state", {}) or {}
        intent = story_state.get("intent") if isinstance(story_state, dict) else {}
        intent = intent if isinstance(intent, dict) else {}
        character_states = getattr(context, "character_states", {}) or {}

        target_character = (
            intent.get("target_character_name")
            or intent.get("target_character")
            or intent.get("target_character_id")
            or story_state.get("target_character_name")
            or story_state.get("target_character")
            if isinstance(story_state, dict)
            else None
        )
        if target_character:
            target_key = str(target_character)
            if target_key in character_states:
                return self._character_display_name(target_key, character_states[target_key])
            return target_key

        character_names = [
            self._character_display_name(character_id, state)
            for character_id, state in character_states.items()
        ]
        character_names = [name for name in character_names if name]
        if len(character_names) == 1:
            return character_names[0]

        recent_speaker = self._recent_dialogue_speaker(getattr(context, "recent_dialogue", []) or [])
        if recent_speaker:
            return recent_speaker

        return "当前NPC"

    def _character_display_name(self, character_id: str, state: Any) -> str:
        if isinstance(state, dict):
            return str(
                state.get("name")
                or state.get("character_name")
                or state.get("display_name")
                or state.get("id")
                or character_id
            ).strip()
        return str(
            getattr(state, "name", None)
            or getattr(state, "character_name", None)
            or getattr(state, "display_name", None)
            or getattr(state, "id", None)
            or character_id
        ).strip()

    def _recent_dialogue_speaker(self, recent_dialogue: List[str]) -> Optional[str]:
        for line in reversed(recent_dialogue):
            text = str(line).strip().lstrip("-").strip()
            if not text:
                continue
            match = re.match(r"([^:：]+)[:：]", text)
            if not match:
                continue
            speaker = match.group(1).strip()
            if speaker and speaker.lower() not in {"player", "玩家"}:
                return speaker
        return None

    async def _handle_event_intervention(
        self,
        context: InterventionHandlingContext,
    ) -> Optional[str]:
        if not self.event_service:
            logger.warning("Event intervention requested but event service is unavailable")
            return None
        from app.services.event_generation import EventType
        event = await self.event_service.generate_event(
            event_type=EventType.SURPRISE,
            location=context.story_context.current_location,
            context=context.decision.content,
        )
        return f"EVENT: {event.title}\n{event.description}"

    def _format_event_guidance(self, intervention: DirectorIntervention) -> str:
        return (
            "【导演事件注入】\n"
            f"{intervention.content}\n"
            "将其视为当前场景中已经发生或正在发生的事件，并据此组织回应。"
        )

    def _format_dialogue_guidance(self, intervention: DirectorIntervention) -> str:
        return (
            "【导演对话引导】\n"
            f"{intervention.content}\n"
            "请让当前回合的措辞、节奏和信息投放与该引导保持一致。"
        )

    def _format_default_guidance(self, intervention: DirectorIntervention) -> str:
        return (
            "【导演干预】\n"
            f"类型: {intervention.intervention_type}\n"
            f"内容: {intervention.content}\n"
            "请在当前回合中自然体现该叙事意图。"
        )

    async def _generate_intervention_decision(
        self,
        context: DirectorContext
    ) -> InterventionDecision:
        """Use LLM to decide if and how to intervene."""

        # Build analysis prompt
        from app.prompts import DIRECTOR_SYSTEM_PROMPT, get_intervention_decision_prompt
        prompt = get_intervention_decision_prompt(context)

        try:
            response = await self.text_generator.generate(
                prompt,
                system_prompt=DIRECTOR_SYSTEM_PROMPT,
                model_type=self.generation_policy.intervention_decision_model_type,
            )

            # Parse response
            return self._parse_decision_response(response)

        except Exception as e:
            logger.warning(f"LLM decision generation failed: {e}")
            return InterventionDecision(should_intervene=False)

    def _parse_decision_response(self, response: str) -> InterventionDecision:
        """Parse LLM response into InterventionDecision."""
        lines = response.strip().split('\n')
        policy = self.generation_policy
        decision = InterventionDecision(should_intervene=policy.default_should_intervene)

        for line in lines:
            line = line.strip()
            normalized_line = line.upper()
            if normalized_line.startswith(policy.intervention_prefix.upper()):
                value = line.split(':', 1)[1].strip().lower()
                decision.should_intervene = policy.is_truthy_intervention(value)
            elif normalized_line.startswith(policy.type_prefix.upper()):
                decision.intervention_type = line.split(':', 1)[1].strip().lower()
            elif normalized_line.startswith(policy.content_prefix.upper()):
                decision.content = line.split(':', 1)[1].strip()
            elif normalized_line.startswith(policy.reason_prefix.upper()):
                decision.reason = line.split(':', 1)[1].strip()

        return decision

    def get_intervention_history(
        self,
        session_id: str,
        limit: int = 10
    ) -> List[DirectorIntervention]:
        """Get intervention history for a session."""
        db_interventions = self.db.get_interventions(session_id, limit)
        return [
            DirectorIntervention(
                id=i.id,
                session_id=i.session_id,
                intervention_type=i.intervention_type,
                content=i.content,
                effectiveness=i.effectiveness,
                timestamp=i.created_at
            )
            for i in db_interventions
        ]

    # === Story Outline Management ===

    async def generate_story_outline(
        self,
        session_id: str,
        theme: str = "adventure",
        setting: str = RuntimeConfig.defaults.default_setting,
        complexity: str = "moderate"
    ) -> StoryOutline:
        """Generate a story outline for guided mode."""

        from app.prompts import STORY_WRITER_SYSTEM_PROMPT, get_story_outline_prompt
        prompt = get_story_outline_prompt(theme, setting, complexity)

        try:
            cleaned_output = await self.text_generator.generate(
                prompt,
                system_prompt=STORY_WRITER_SYSTEM_PROMPT,
                model_type=self.generation_policy.story_outline_model_type,
            )
            outline = self._parse_story_outline_response(
                cleaned_output,
                session_id=session_id,
                fallback_theme=theme,
                fallback_setting=setting,
            )
            if not outline.story_beats:
                outline.story_beats = self._generate_initial_beats(session_id)
            self._persist_outline(session_id, outline)

            logger.info(f"Generated story outline for session {session_id}")
            return outline

        except Exception as e:
            logger.error(f"Failed to generate story outline: {e}")
            fallback = self.story_outline_policy.build_outline(session_id, theme, setting)
            self._persist_outline(session_id, fallback)
            return fallback

    def _parse_story_outline_response(
        self,
        response: str,
        session_id: str,
        fallback_theme: str,
        fallback_setting: str,
    ) -> StoryOutline:
        data = self._extract_json_object(response)
        if not isinstance(data, dict):
            raise ValueError("Story outline response must be a JSON object")

        policy = self.story_outline_policy
        acts = self._normalize_outline_acts(data.get(policy.acts_key) or [])
        beats = [
            self._story_beat_from_data(session_id, item)
            for item in policy.first_value(data, policy.story_beats_keys) or []
            if isinstance(item, dict)
        ]

        return StoryOutline(
            session_id=session_id,
            title=policy.parsed_title(data, fallback_theme),
            theme=str(data.get(policy.theme_key) or fallback_theme).strip(),
            setting=str(data.get(policy.setting_key) or fallback_setting).strip(),
            main_conflict=policy.parsed_main_conflict(data),
            acts=acts,
            key_characters=[
                str(character).strip()
                for character in data.get(policy.key_characters_key) or []
                if str(character).strip()
            ],
            story_beats=beats,
            current_act=self._positive_int(data.get(policy.current_act_key), fallback=1),
        )

    def _extract_json_object(self, response: str) -> Dict[str, Any]:
        data = extract_json_object(response)
        if not data:
            raise ValueError("Story outline response must contain a JSON object")
        return data

    def _normalize_outline_acts(self, acts: List[Any]) -> List[Dict[str, Any]]:
        policy = self.story_outline_policy
        normalized: List[Dict[str, Any]] = []
        for index, act in enumerate(acts, start=1):
            if not isinstance(act, dict):
                continue
            default_title = policy.default_act_title_template.format(index=index)
            title = str(act.get(policy.act_title_key) or default_title).strip()
            summary = str(policy.first_value(act, policy.act_summary_keys) or "").strip()
            normalized_act = {
                policy.act_output_number_key: self._positive_int(act.get(policy.act_number_key), fallback=index),
                policy.act_output_title_key: title,
                policy.act_output_summary_key: summary,
            }
            for key in policy.act_passthrough_list_keys:
                values = act.get(key)
                if isinstance(values, list):
                    normalized_act[key] = [str(value).strip() for value in values if str(value).strip()]
            normalized.append(normalized_act)
        return normalized

    def _story_beat_from_data(self, session_id: str, data: Dict[str, Any]) -> StoryBeat:
        policy = self.story_outline_policy
        conditions = policy.first_value(data, policy.beat_completion_condition_keys) or []
        if not isinstance(conditions, list):
            conditions = [str(conditions)]

        return StoryBeat(
            session_id=session_id,
            title=str(data.get(policy.beat_title_key) or policy.default_beat_title).strip(),
            description=str(policy.first_value(data, policy.beat_description_keys) or "").strip(),
            beat_type=str(policy.first_value(data, policy.beat_type_keys) or policy.default_beat_type).strip(),
            completion_conditions=[
                str(condition).strip()
                for condition in conditions
                if str(condition).strip()
            ],
        )

    def _positive_int(self, value: Any, fallback: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return fallback
        return parsed if parsed > 0 else fallback

    def _persist_outline(self, session_id: str, outline: StoryOutline) -> None:
        existing_beats = self.db.get_session_story_beats(session_id, include_completed=True)
        if not existing_beats:
            for beat in outline.story_beats:
                self.db.save_story_beat(
                    session_id=session_id,
                    title=beat.title,
                    description=beat.description,
                    beat_type=beat.beat_type,
                    is_completed=False,
                    completion_conditions=beat.completion_conditions,
                )

        outline_data = dump_model(outline, exclude={"story_beats"})
        self.db.update_session_metadata(session_id, {self.story_outline_policy.metadata_key: outline_data})

    def _generate_initial_beats(self, session_id: str) -> List[StoryBeat]:
        """Generate initial story beats for a new game."""
        return self.story_outline_policy.build_initial_beats(session_id)

    def get_current_beats(
        self,
        session_id: str,
        include_completed: bool = False
    ) -> List[StoryBeat]:
        """Get current active story beats."""
        if hasattr(self.db, "get_session_story_beats"):
            beats_db = self.db.get_session_story_beats(
                session_id,
                include_completed=include_completed,
            )
        else:
            beats_db = self.db.get_active_story_beats(session_id)

        return [self._story_beat_from_row(beat) for beat in beats_db]

    def _story_beat_from_row(self, beat: Any) -> StoryBeat:
        return StoryBeat(
            id=beat.id,
            session_id=beat.session_id,
            title=beat.title,
            description=beat.description,
            beat_type=beat.beat_type,
            is_completed=beat.is_completed,
            triggered_at=beat.triggered_at,
            completion_conditions=beat.completion_conditions,
        )

    def complete_beat(self, session_id: str, beat_id: str) -> Optional[StoryBeat]:
        """Mark a story beat as completed."""
        # Check active beats first to find it
        beats = self.get_current_beats(session_id)
        target = next((b for b in beats if b.id == beat_id), None)

        if target:
            self.db.mark_beat_completed(beat_id)
            target.is_completed = True
            logger.info(f"Story beat completed: {target.title}")
            return target

        return None

    def get_outline(self, session_id: str) -> Optional[StoryOutline]:
        """Get story outline for a session."""
        session = self.db.get_game_session(session_id)
        metadata_key = self.story_outline_policy.metadata_key
        if not session or not session.session_metadata or metadata_key not in session.session_metadata:
            return None

        data = session.session_metadata[metadata_key]
        outline = StoryOutline(**data)

        # Re-attach beats?
        # Ideally outline includes beats, but we stored them separately.
        # Let's attach current active beats.
        outline.story_beats = self.get_current_beats(session_id)

        return outline

    # === Pacing and Tension Management ===

    def calculate_tension(
        self,
        recent_events: List[str],
        character_emotions: Dict[str, float]
    ) -> float:
        """Calculate current narrative tension level."""
        policy = self.pacing_policy
        base_tension = policy.base_tension

        # Increase tension based on keywords in events
        for event in recent_events:
            for keyword in policy.tension_keywords:
                if keyword in event.lower():
                    base_tension += policy.keyword_tension_increment

        # Factor in character emotional states
        if character_emotions:
            negative_values = [
                value
                for key, value in character_emotions.items()
                if key in policy.negative_emotion_keys
            ]
            avg_negative = sum(
                negative_values
            ) / max(1, len(negative_values))
            base_tension += avg_negative * policy.negative_emotion_weight

        return min(policy.max_tension, base_tension)

    def recommend_pacing(self, tension: float, recent_beat_types: List[str]) -> str:
        """Recommend pacing based on tension and recent story beats."""
        policy = self.pacing_policy
        if tension > policy.high_tension_threshold:
            return policy.high_tension_pacing

        recent_window = recent_beat_types[-policy.recent_major_beat_window:]
        if tension < policy.low_tension_threshold and policy.major_beat_type not in recent_window:
            return policy.low_tension_pacing
        return policy.default_pacing
