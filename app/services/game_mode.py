from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, Field

from app.services.intent import IntentClassification


class GameModePlan(BaseModel):
    mode: str
    should_use_director: bool = False
    allow_dynamic_creation: bool = True
    story_adherence: float = Field(default=0.3, ge=0.0, le=1.0)
    intervention_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    pacing: str = "normal"
    guidance_lines: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def to_prompt_context(self) -> str:
        lines = [
            f"游戏模式: {self.mode}",
            f"导演介入: {'启用' if self.should_use_director else '关闭'}",
            f"故事约束: {self.story_adherence:.2f}",
            f"节奏: {self.pacing}",
        ]
        if self.guidance_lines:
            lines.append("模式约束:")
            lines.extend(f"- {line}" for line in self.guidance_lines)
        return "\n".join(lines)


class GameModeTurnUpdate(BaseModel):
    mode: str
    completed_beat_ids: List[str] = Field(default_factory=list)
    generated_event_descriptions: List[str] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)
    dynamic_content_recommendations: List[str] = Field(default_factory=list)
    creativity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    story_progress_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    deviation_score: float = Field(default=0.0, ge=0.0, le=1.0)
    next_story_target: str = ""
    response_suffix: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


@dataclass
class GameModePlanningContext:
    raw_mode: str
    canonical_mode: str
    intent: IntentClassification
    session_metadata: Dict[str, Any]


@dataclass
class GameModeTurnContext:
    plan: GameModePlan
    intent: IntentClassification
    input_text: str
    session_id: str
    director_service: Any
    db: Any
    event_log_service: Any = None
    persist: bool = True


GameModePlanner = Callable[[GameModePlanningContext], GameModePlan]
GameModeTurnHandler = Callable[[GameModeTurnContext], GameModeTurnUpdate]


@dataclass(frozen=True)
class GameModePolicy:
    free_story_adherence: float = 0.1
    free_intervention_threshold: float = 0.95
    free_pacing: str = "open"
    free_guidance_lines: tuple[str, ...] = (
        "优先响应玩家创意行动，保持开放探索。",
        "不要强行拉回主线；只有在规则冲突时才约束行动。",
        "允许明确请求触发动态角色和地点创建。",
    )
    free_turn_event_history_limit: int = 20
    free_mode_event_interval: int = 4
    free_world_change_source: str = "world"
    free_world_change_trigger: str = "free_mode_action_count"
    free_suggestion_preview_limit: int = 2
    free_dynamic_recommendation_preview_limit: int = 2
    free_recent_intents_metadata_limit: int = 10
    free_expansion_suggestion_limit: int = 4
    free_movement_suggestions: tuple[str, ...] = (
        "观察新地点的细节",
        "寻找当地角色或线索",
    )
    free_dialogue_suggestions: tuple[str, ...] = (
        "追问对方的动机",
        "了解附近有什么值得探索的地方",
    )
    free_creation_suggestions: tuple[str, ...] = (
        "把新内容和当前地点建立明确关系",
    )
    free_default_suggestions: tuple[str, ...] = (
        "尝试探索一个未知方向",
        "创造一个具体目标来推动场景变化",
    )

    guided_story_adherence: float = 0.45
    guided_intervention_threshold: float = 0.7
    guided_pacing: str = "adaptive"
    guided_director_excluded_intents: tuple[str, ...] = (
        "system_help",
        "observation",
        "character_status",
        "relationship_query",
    )
    guided_guidance_lines: tuple[str, ...] = (
        "保持玩家自由，同时用轻量线索维持叙事连贯。",
        "只有当玩家停滞、偏离严重或剧情节点需要推进时才介入。",
        "动态创建必须服务于玩家明确意图或当前场景逻辑。",
    )
    guided_missing_outline_guidance_line: str = "当前故事大纲尚未就绪，优先维持场景连贯并逐步补齐剧情骨架。"
    guided_missing_outline_suggestions: tuple[str, ...] = (
        "先观察当前地点的异常细节",
        "与最近的角色建立第一轮对话",
    )
    guided_missing_director_suffix: str = "\n\n[轻量指引] 当前故事大纲尚未就绪，先从眼前场景中的角色、线索或出口入手。"
    guided_guidance_request_missing_outline_suffix: str = "\n\n[轻量指引] 当前故事大纲尚未就绪，先用观察或对话为后续主线建立锚点。"

    script_story_adherence: float = 0.85
    script_intervention_threshold: float = 0.35
    script_pacing: str = "directed"
    script_dynamic_creation_min_confidence: int = 85
    script_guidance_lines: tuple[str, ...] = (
        "优先维护故事大纲、章节目标和当前剧情节点。",
        "允许玩家表达方式自由，但结果应尽量回到当前剧情目标。",
        "动态创建默认受限，除非玩家明确提出且不会破坏主线结构。",
    )
    script_missing_outline_guidance_line: str = "当前故事大纲缺失，先以保守的场景推进代替强剧情锁定。"
    script_missing_director_suffix: str = (
        "\n\n[剧情装配中] 当前故事大纲尚未就绪。"
        "你的行动会先按场景逻辑推进，随后再重新接回主线。"
    )
    script_missing_beats_suffix: str = (
        "\n\n[剧情装配中] 当前故事大纲尚未就绪。"
        "请先通过探索、对话或观察来建立接下来的剧情锚点。"
    )
    condition_event_history_limit: int = 50
    fallback_world_event_type: str = "world_event"
    fallback_event_schema: str = "game_event.v1"
    fallback_world_change_kind: str = "world_change"
    fallback_event_source_key: str = "event_source"
    creativity_base_score: float = 45.0
    creativity_new_intent_bonus: float = 18.0
    creativity_creation_bonus: float = 22.0
    creativity_compound_bonus: float = 12.0
    creativity_detail_bonus: float = 8.0
    creativity_detail_word_threshold: int = 12
    creativity_detail_char_threshold: int = 40
    creativity_target_bonus: float = 5.0
    creativity_high_repetition_threshold: int = 4
    creativity_high_repetition_penalty: float = 18.0
    creativity_low_repetition_threshold: int = 2
    creativity_low_repetition_penalty: float = 8.0
    score_min: float = 0.0
    score_max: float = 100.0


class GameModeService:
    """Map persisted game_mode values into concrete execution policies."""

    FREE_ALIASES = {"free", "sandbox", "creative"}
    GUIDED_ALIASES = {"guided", "guided_free", "hybrid", "director"}
    SCRIPT_ALIASES = {"script", "cinematic", "story", "story_mode"}

    def __init__(
        self,
        mode_aliases: Optional[Dict[str, str]] = None,
        planners: Optional[Dict[str, GameModePlanner]] = None,
        turn_handlers: Optional[Dict[str, GameModeTurnHandler]] = None,
        default_mode: str = "guided_free",
        mode_policy: Optional[GameModePolicy] = None,
    ):
        self.default_mode = default_mode
        self.mode_policy = mode_policy or GameModePolicy()
        self.mode_aliases = self._default_mode_aliases()
        if mode_aliases:
            self.mode_aliases.update(self._normalize_aliases(mode_aliases))

        self.planners: Dict[str, GameModePlanner] = self._default_planners()
        if planners:
            self.planners.update(planners)

        self.turn_handlers: Dict[str, GameModeTurnHandler] = self._default_turn_handlers()
        if turn_handlers:
            self.turn_handlers.update(turn_handlers)

    def register_mode_policy(
        self,
        alias: str,
        canonical_mode: str,
        planner: Optional[GameModePlanner] = None,
        turn_handler: Optional[GameModeTurnHandler] = None,
    ) -> None:
        normalized_alias = (alias or "").strip().lower()
        if normalized_alias:
            self.mode_aliases[normalized_alias] = canonical_mode
        if planner:
            self.planners[canonical_mode] = planner
        if turn_handler:
            self.turn_handlers[canonical_mode] = turn_handler

    def register_turn_handler(self, mode: str, handler: GameModeTurnHandler) -> None:
        self.turn_handlers[mode] = handler

    def _default_mode_aliases(self) -> Dict[str, str]:
        aliases: Dict[str, str] = {}
        aliases.update({alias: "free" for alias in self.FREE_ALIASES})
        aliases.update({alias: "guided_free" for alias in self.GUIDED_ALIASES})
        aliases.update({alias: "script" for alias in self.SCRIPT_ALIASES})
        return aliases

    def _normalize_aliases(self, aliases: Dict[str, str]) -> Dict[str, str]:
        return {
            key.strip().lower(): value
            for key, value in aliases.items()
            if key
        }

    def _default_planners(self) -> Dict[str, GameModePlanner]:
        return {
            "free": self._plan_free_mode,
            "guided_free": self._plan_guided_mode,
            "script": self._plan_script_mode,
        }

    def _default_turn_handlers(self) -> Dict[str, GameModeTurnHandler]:
        return {
            "free": self._handle_free_turn,
            "guided_free": self._handle_guided_turn,
            "script": self._handle_script_turn,
        }

    def plan_for(
        self,
        game_mode: str | None,
        intent: IntentClassification,
        session_metadata: Dict[str, Any] | None = None,
    ) -> GameModePlan:
        normalized = (game_mode or self.default_mode).strip().lower()
        session_metadata = session_metadata or {}
        canonical_mode = self.mode_aliases.get(normalized, "guided_free")
        planner = self.planners.get(canonical_mode, self.planners["guided_free"])
        return planner(GameModePlanningContext(
            raw_mode=normalized,
            canonical_mode=canonical_mode,
            intent=intent,
            session_metadata=session_metadata,
        ))

    def _plan_free_mode(self, context: GameModePlanningContext) -> GameModePlan:
        return self._free_plan(context.raw_mode, context.intent, context.session_metadata)

    def _plan_guided_mode(self, context: GameModePlanningContext) -> GameModePlan:
        return self._guided_plan(context.raw_mode, context.intent, context.session_metadata)

    def _plan_script_mode(self, context: GameModePlanningContext) -> GameModePlan:
        return self._script_plan(context.raw_mode, context.intent, context.session_metadata)

    def _free_plan(
        self,
        normalized: str,
        intent: IntentClassification,
        session_metadata: Dict[str, Any],
    ) -> GameModePlan:
        return GameModePlan(
            mode="free",
            should_use_director=False,
            allow_dynamic_creation=True,
            story_adherence=self.mode_policy.free_story_adherence,
            intervention_threshold=self.mode_policy.free_intervention_threshold,
            pacing=self.mode_policy.free_pacing,
            guidance_lines=list(self.mode_policy.free_guidance_lines),
            metadata={
                "raw_mode": normalized,
                "intent": intent.intent,
                "has_story_outline": "story_outline" in session_metadata,
            },
        )

    def _guided_plan(
        self,
        normalized: str,
        intent: IntentClassification,
        session_metadata: Dict[str, Any],
    ) -> GameModePlan:
        has_story_outline = "story_outline" in session_metadata
        should_use_director = intent.intent not in set(self.mode_policy.guided_director_excluded_intents)
        return GameModePlan(
            mode="guided_free",
            should_use_director=should_use_director,
            allow_dynamic_creation=True,
            story_adherence=self.mode_policy.guided_story_adherence,
            intervention_threshold=self.mode_policy.guided_intervention_threshold,
            pacing=self.mode_policy.guided_pacing,
            guidance_lines=[
                *self.mode_policy.guided_guidance_lines,
                *([] if has_story_outline else [self.mode_policy.guided_missing_outline_guidance_line]),
            ],
            metadata={
                "raw_mode": normalized,
                "intent": intent.intent,
                "has_story_outline": has_story_outline,
            },
        )

    def _script_plan(
        self,
        normalized: str,
        intent: IntentClassification,
        session_metadata: Dict[str, Any],
    ) -> GameModePlan:
        has_story_outline = "story_outline" in session_metadata
        return GameModePlan(
            mode="script",
            should_use_director=True,
            allow_dynamic_creation=intent.intent in {"character_creation", "location_creation"}
            and intent.confidence >= self.mode_policy.script_dynamic_creation_min_confidence,
            story_adherence=self.mode_policy.script_story_adherence,
            intervention_threshold=self.mode_policy.script_intervention_threshold,
            pacing=self.mode_policy.script_pacing,
            guidance_lines=[
                *self.mode_policy.script_guidance_lines,
                *([] if has_story_outline else [self.mode_policy.script_missing_outline_guidance_line]),
            ],
            metadata={
                "raw_mode": normalized,
                "intent": intent.intent,
                "has_story_outline": has_story_outline,
            },
        )

    def apply_turn_result(
        self,
        plan: GameModePlan,
        intent: IntentClassification,
        input_text: str,
        session_id: str,
        director_service: Any,
        db: Any,
        event_log_service: Any = None,
        persist: bool = True,
    ) -> GameModeTurnUpdate:
        handler = self.turn_handlers.get(plan.mode, self.turn_handlers["guided_free"])
        return handler(GameModeTurnContext(
            plan=plan,
            intent=intent,
            input_text=input_text,
            session_id=session_id,
            director_service=director_service,
            db=db,
            event_log_service=event_log_service,
            persist=persist,
        ))

    def _handle_script_turn(self, context: GameModeTurnContext) -> GameModeTurnUpdate:
        return self._apply_script_turn(
            context.plan,
            context.intent,
            context.input_text,
            context.session_id,
            context.director_service,
            context.db,
            context.event_log_service,
            context.persist,
        )

    def _handle_free_turn(self, context: GameModeTurnContext) -> GameModeTurnUpdate:
        return self._apply_free_turn(
            context.plan,
            context.intent,
            context.input_text,
            context.session_id,
            context.db,
            context.event_log_service,
            context.persist,
        )

    def _handle_guided_turn(self, context: GameModeTurnContext) -> GameModeTurnUpdate:
        return self._apply_guided_turn(
            context.plan,
            context.intent,
            context.input_text,
            context.session_id,
            context.director_service,
        )

    def _apply_script_turn(
        self,
        plan: GameModePlan,
        intent: IntentClassification,
        input_text: str,
        session_id: str,
        director_service: Any,
        db: Any,
        event_log_service: Any = None,
        persist: bool = True,
    ) -> GameModeTurnUpdate:
        update = GameModeTurnUpdate(mode=plan.mode)
        if not director_service:
            if not plan.metadata.get("has_story_outline", True):
                update.response_suffix = self.mode_policy.script_missing_director_suffix
                update.metadata["outline_available"] = False
            return update

        active_beats = director_service.get_current_beats(session_id)
        if not active_beats and not plan.metadata.get("has_story_outline", True):
            update.response_suffix = self.mode_policy.script_missing_beats_suffix
            update.metadata["outline_available"] = False
        all_beats_before = db.get_session_story_beats(session_id, include_completed=True)
        update.story_progress_percent = self._calculate_story_progress(all_beats_before)
        update.deviation_score = self._calculate_script_deviation(intent, input_text, active_beats)
        if active_beats:
            update.next_story_target = active_beats[0].title

        matched_beat = None
        matched_condition = None

        for beat in active_beats:
            for condition in beat.completion_conditions:
                if self._condition_satisfied(condition, intent, input_text, db, session_id):
                    matched_beat = beat
                    matched_condition = condition
                    break
            if matched_beat:
                break

        if matched_beat:
            completed = director_service.complete_beat(session_id, matched_beat.id) if persist else matched_beat
            if completed:
                if persist:
                    all_beats_after = db.get_session_story_beats(session_id, include_completed=True)
                    update.story_progress_percent = self._calculate_story_progress(all_beats_after)
                else:
                    completed_before = sum(1 for beat in all_beats_before if getattr(beat, "is_completed", False))
                    total_beats = len(all_beats_before) or 1
                    update.story_progress_percent = min(100.0, (completed_before + 1) / total_beats * 100)
                update.completed_beat_ids.append(completed.id)
                description = f"剧情节点完成：{completed.title}"
                update.generated_event_descriptions.append(description)
                update.response_suffix = (
                    f"\n\n[剧情推进] {completed.title}: {completed.description}"
                    f"\n进度：{update.story_progress_percent:.0f}%"
                )
                update.metadata["matched_condition"] = matched_condition
                update.metadata["deviation_score"] = update.deviation_score
                if persist:
                    self._record_world_change(
                        db=db,
                        event_log_service=event_log_service,
                        session_id=session_id,
                        description=description,
                        source="director",
                        payload={
                            "mode": plan.mode,
                            "beat_id": completed.id,
                            "matched_condition": matched_condition,
                        },
                    )
        elif active_beats:
            next_beat = active_beats[0]
            update.suggestions.append(f"继续推进：{next_beat.title}")
            if update.deviation_score >= 0.65:
                update.response_suffix = (
                    f"\n\n[剧情偏离] 当前行动可能偏离主线。"
                    f"建议回到目标：{next_beat.title} - {next_beat.description}"
                )
            else:
                update.response_suffix = f"\n\n[剧情目标] {next_beat.title}: {next_beat.description}"

        if persist:
            db.update_session_metadata(
                session_id,
                {
                    "story_progress": {
                        "mode": plan.mode,
                        "progress_percent": update.story_progress_percent,
                        "deviation_score": update.deviation_score,
                        "next_story_target": update.next_story_target,
                        "completed_beat_ids": update.completed_beat_ids,
                    }
                },
            )

        return update

    def _apply_free_turn(
        self,
        plan: GameModePlan,
        intent: IntentClassification,
        input_text: str,
        session_id: str,
        db: Any,
        event_log_service: Any = None,
        persist: bool = True,
    ) -> GameModeTurnUpdate:
        policy = self.mode_policy
        update = GameModeTurnUpdate(mode=plan.mode)
        events = db.get_session_events(session_id, limit=policy.free_turn_event_history_limit)
        player_events = [event for event in events if event.event_type == "player_action"]
        action_count = len(player_events) if persist else len(player_events) + 1
        recent_intents = [
            ((event.story_data or {}).get("intent") or {}).get("intent")
            for event in player_events
        ]
        if not persist:
            recent_intents.insert(0, intent.intent)
        update.creativity_score = self._calculate_creativity_score(intent, input_text, recent_intents)

        if intent.intent == "movement":
            update.suggestions.extend(policy.free_movement_suggestions)
        elif intent.intent == "dialogue":
            update.suggestions.extend(policy.free_dialogue_suggestions)
        elif intent.intent in {"character_creation", "location_creation"}:
            update.suggestions.extend(policy.free_creation_suggestions)
        else:
            update.suggestions.extend(policy.free_default_suggestions)

        update.dynamic_content_recommendations.extend(
            self._free_mode_expansion_suggestions(intent, input_text, recent_intents)
        )

        if (
            policy.free_mode_event_interval > 0
            and action_count > 0
            and action_count % policy.free_mode_event_interval == 0
        ):
            description = self._free_mode_ambient_event(intent)
            update.generated_event_descriptions.append(description)
            update.response_suffix = (
                f"\n\n[开放世界变化] {description}"
                f"\n创意活跃度：{update.creativity_score:.0f}/100"
            )
            if persist:
                self._record_world_change(
                    db=db,
                    event_log_service=event_log_service,
                    session_id=session_id,
                    description=description,
                    source=policy.free_world_change_source,
                    payload={
                        "mode": plan.mode,
                        "trigger": policy.free_world_change_trigger,
                        "action_count": action_count,
                    },
                )
        elif update.suggestions:
            suffix_parts = [
                "\n\n[探索建议] "
                + "；".join(update.suggestions[: policy.free_suggestion_preview_limit])
            ]
            if update.dynamic_content_recommendations:
                suffix_parts.append(
                    "[世界扩展] "
                    + "；".join(
                        update.dynamic_content_recommendations[
                            : policy.free_dynamic_recommendation_preview_limit
                        ]
                    )
                )
            suffix_parts.append(f"[创意活跃度] {update.creativity_score:.0f}/100")
            update.response_suffix = "\n".join(suffix_parts)

        update.metadata["action_count"] = action_count
        update.metadata["recent_intents"] = [item for item in recent_intents if item]
        if persist:
            db.update_session_metadata(
                session_id,
                {
                    "free_mode_state": {
                        "action_count": action_count,
                        "creativity_score": update.creativity_score,
                        "last_suggestions": update.suggestions,
                        "last_dynamic_content_recommendations": update.dynamic_content_recommendations,
                        "recent_intents": self._retain_recent_items(
                            update.metadata["recent_intents"],
                            policy.free_recent_intents_metadata_limit,
                        ),
                    }
                },
            )
        return update

    def _apply_guided_turn(
        self,
        plan: GameModePlan,
        intent: IntentClassification,
        input_text: str,
        session_id: str,
        director_service: Any,
    ) -> GameModeTurnUpdate:
        update = GameModeTurnUpdate(mode=plan.mode)
        if not director_service:
            if not plan.metadata.get("has_story_outline", True):
                update.suggestions.extend(self.mode_policy.guided_missing_outline_suggestions)
                update.response_suffix = self.mode_policy.guided_missing_director_suffix
                update.metadata["outline_available"] = False
            return update

        active_beats = director_service.get_current_beats(session_id)
        if intent.intent == "guidance_request" and active_beats:
            beat = active_beats[0]
            update.suggestions.append(f"可以关注：{beat.title}")
            update.response_suffix = f"\n\n[轻量指引] {beat.title}: {beat.description}"
        elif intent.intent == "guidance_request" and not plan.metadata.get("has_story_outline", True):
            update.suggestions.extend(self.mode_policy.guided_missing_outline_suggestions)
            update.response_suffix = self.mode_policy.guided_guidance_request_missing_outline_suffix
            update.metadata["outline_available"] = False

        return update

    def _condition_satisfied(
        self,
        condition: str,
        intent: IntentClassification,
        input_text: str,
        db: Any,
        session_id: str,
    ) -> bool:
        normalized_condition = condition.strip().lower()
        normalized_input = input_text.lower()

        if normalized_condition in {"talk_to_npc", "talk_to_character"}:
            return intent.intent == "dialogue" and bool(intent.target_character)

        if normalized_condition in {"receive_quest", "accept_quest"}:
            return any(token in normalized_input for token in ["任务", "委托", "quest", "mission", "接受"])

        if normalized_condition.startswith("visit_"):
            required_count = self._extract_required_count(normalized_condition) or 1
            events = db.get_session_events(
                session_id,
                limit=self.mode_policy.condition_event_history_limit,
            )
            movement_count = sum(
                1
                for event in events
                if event.event_type == "player_action"
                and (event.story_data or {}).get("intent", {}).get("intent") == "movement"
            )
            return movement_count >= required_count

        if normalized_condition in {"observe_location", "look_around"}:
            return intent.intent == "observation"

        return normalized_condition in normalized_input

    def _extract_required_count(self, text: str) -> Optional[int]:
        for token in text.split("_"):
            if token.isdigit():
                return int(token)
        return None

    def _free_mode_ambient_event(self, intent: IntentClassification) -> str:
        if intent.intent == "movement":
            return "你的连续探索让这个区域显露出新的路径和传闻。"
        if intent.intent == "dialogue":
            return "你的交谈在当地人之间激起了新的议论。"
        if intent.intent in {"character_creation", "location_creation"}:
            return "新出现的内容开始影响周围世界的关系网。"
        return "世界对你的行动产生了细微但可感知的变化。"

    def _record_world_change(
        self,
        db: Any,
        event_log_service: Any,
        session_id: str,
        description: str,
        source: str,
        payload: Dict[str, Any],
    ) -> None:
        if event_log_service:
            event_log_service.record_world_change(
                session_id=session_id,
                description=description,
                source=source,
                payload=payload,
            )
            return

        db.save_story_event(
            session_id=session_id,
            event_type=self.mode_policy.fallback_world_event_type,
            description=description,
            involved_character_ids=[source],
            story_data={
                "schema": self.mode_policy.fallback_event_schema,
                "kind": self.mode_policy.fallback_world_change_kind,
                self.mode_policy.fallback_event_source_key: source,
                **payload,
            },
        )

    def _calculate_creativity_score(
        self,
        intent: IntentClassification,
        input_text: str,
        recent_intents: List[Optional[str]],
    ) -> float:
        policy = self.mode_policy
        score = policy.creativity_base_score
        word_count = len(input_text.split())
        unique_recent = {item for item in recent_intents if item}

        if intent.intent not in unique_recent:
            score += policy.creativity_new_intent_bonus
        if intent.intent in {"character_creation", "location_creation"}:
            score += policy.creativity_creation_bonus
        if intent.is_compound_action:
            score += policy.creativity_compound_bonus
        if (
            word_count >= policy.creativity_detail_word_threshold
            or len(input_text) >= policy.creativity_detail_char_threshold
        ):
            score += policy.creativity_detail_bonus
        if intent.target_character or intent.target_location:
            score += policy.creativity_target_bonus

        repeated_count = recent_intents.count(intent.intent)
        if repeated_count >= policy.creativity_high_repetition_threshold:
            score -= policy.creativity_high_repetition_penalty
        elif repeated_count >= policy.creativity_low_repetition_threshold:
            score -= policy.creativity_low_repetition_penalty

        return min(policy.score_max, max(policy.score_min, score))

    def _free_mode_expansion_suggestions(
        self,
        intent: IntentClassification,
        input_text: str,
        recent_intents: List[Optional[str]],
    ) -> List[str]:
        suggestions: List[str] = []
        available_locations = intent.metadata.get("available_locations", [])
        nearby_characters = intent.metadata.get("nearby_characters", [])
        recent_set = {item for item in recent_intents if item}
        lowered = input_text.lower()

        if len(available_locations) <= 1:
            suggestions.append("扩展当前位置的出口或相邻区域")
        if not nearby_characters:
            suggestions.append("引入一个与当前地点强相关的角色")
        if intent.intent == "movement" and "observation" not in recent_set:
            suggestions.append("为新地点补充可观察的环境细节")
        if intent.intent == "dialogue" and "relationship_query" not in recent_set:
            suggestions.append("建立或更新这段对话带来的关系变化")
        if intent.intent in {"character_creation", "location_creation"}:
            suggestions.append("记录新内容与现有世界的因果连接")
        if any(token in lowered for token in ["魔法", "magic", "法术"]):
            suggestions.append("增加一个可重复出现的魔法规则或代价")
        if any(token in lowered for token in ["战斗", "攻击", "battle", "fight", "attack"]):
            suggestions.append("定义当前冲突的风险和后果")

        return suggestions[: self.mode_policy.free_expansion_suggestion_limit]

    @staticmethod
    def _retain_recent_items(items: List[Any], limit: int) -> List[Any]:
        if limit <= 0:
            return []
        return items[-limit:]

    def _calculate_story_progress(self, beats: List[Any]) -> float:
        if not beats:
            return 0.0

        completed = sum(1 for beat in beats if getattr(beat, "is_completed", False))
        return min(
            self.mode_policy.score_max,
            max(self.mode_policy.score_min, completed / len(beats) * self.mode_policy.score_max),
        )

    def _calculate_script_deviation(
        self,
        intent: IntentClassification,
        input_text: str,
        active_beats: List[Any],
    ) -> float:
        if not active_beats:
            return 0.0

        expected_conditions = {
            condition
            for beat in active_beats[:2]
            for condition in getattr(beat, "completion_conditions", [])
        }
        if not expected_conditions:
            return 0.25

        if any(condition in {"talk_to_npc", "talk_to_character"} for condition in expected_conditions):
            if intent.intent == "dialogue" and intent.target_character:
                return 0.05

        if any(condition in {"observe_location", "look_around"} for condition in expected_conditions):
            if intent.intent == "observation":
                return 0.05

        if any(condition.startswith("visit_") for condition in expected_conditions):
            if intent.intent == "movement":
                return 0.1

        if any(condition in {"receive_quest", "accept_quest"} for condition in expected_conditions):
            lowered = input_text.lower()
            if any(token in lowered for token in ["任务", "委托", "quest", "mission", "接受"]):
                return 0.05

        if intent.intent in {"location_creation", "character_creation"}:
            return 0.85
        if intent.intent == "movement":
            return 0.55
        if intent.intent in {"observation", "information_query"}:
            return 0.35
        if intent.intent == "dialogue":
            return 0.25
        return 0.5
