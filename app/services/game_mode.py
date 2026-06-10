from typing import Any, Dict, List, Optional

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


class GameModeService:
    """Map persisted game_mode values into concrete execution policies."""

    FREE_ALIASES = {"free", "sandbox", "creative"}
    GUIDED_ALIASES = {"guided", "guided_free", "hybrid", "director"}
    SCRIPT_ALIASES = {"script", "cinematic", "story", "story_mode"}

    def plan_for(
        self,
        game_mode: str | None,
        intent: IntentClassification,
        session_metadata: Dict[str, Any] | None = None,
    ) -> GameModePlan:
        normalized = (game_mode or "guided_free").strip().lower()
        session_metadata = session_metadata or {}

        if normalized in self.FREE_ALIASES:
            return self._free_plan(normalized, intent, session_metadata)

        if normalized in self.SCRIPT_ALIASES:
            return self._script_plan(normalized, intent, session_metadata)

        return self._guided_plan(normalized, intent, session_metadata)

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
            story_adherence=0.1,
            intervention_threshold=0.95,
            pacing="open",
            guidance_lines=[
                "优先响应玩家创意行动，保持开放探索。",
                "不要强行拉回主线；只有在规则冲突时才约束行动。",
                "允许明确请求触发动态角色和地点创建。",
            ],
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
        should_use_director = intent.intent not in {
            "system_help",
            "observation",
            "character_status",
            "relationship_query",
        }
        return GameModePlan(
            mode="guided_free",
            should_use_director=should_use_director,
            allow_dynamic_creation=True,
            story_adherence=0.45,
            intervention_threshold=0.7,
            pacing="adaptive",
            guidance_lines=[
                "保持玩家自由，同时用轻量线索维持叙事连贯。",
                "只有当玩家停滞、偏离严重或剧情节点需要推进时才介入。",
                "动态创建必须服务于玩家明确意图或当前场景逻辑。",
            ] + (["当前故事大纲尚未就绪，优先维持场景连贯并逐步补齐剧情骨架。"] if not has_story_outline else []),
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
            and intent.confidence >= 85,
            story_adherence=0.85,
            intervention_threshold=0.35,
            pacing="directed",
            guidance_lines=[
                "优先维护故事大纲、章节目标和当前剧情节点。",
                "允许玩家表达方式自由，但结果应尽量回到当前剧情目标。",
                "动态创建默认受限，除非玩家明确提出且不会破坏主线结构。",
            ] + (["当前故事大纲缺失，先以保守的场景推进代替强剧情锁定。"] if not has_story_outline else []),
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
        if plan.mode == "script":
            return self._apply_script_turn(
                plan,
                intent,
                input_text,
                session_id,
                director_service,
                db,
                event_log_service,
                persist,
            )
        if plan.mode == "free":
            return self._apply_free_turn(plan, intent, input_text, session_id, db, event_log_service, persist)
        return self._apply_guided_turn(plan, intent, input_text, session_id, director_service)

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
                update.response_suffix = (
                    "\n\n[剧情装配中] 当前故事大纲尚未就绪。"
                    "你的行动会先按场景逻辑推进，随后再重新接回主线。"
                )
                update.metadata["outline_available"] = False
            return update

        active_beats = director_service.get_current_beats(session_id)
        if not active_beats and not plan.metadata.get("has_story_outline", True):
            update.response_suffix = (
                "\n\n[剧情装配中] 当前故事大纲尚未就绪。"
                "请先通过探索、对话或观察来建立接下来的剧情锚点。"
            )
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
        update = GameModeTurnUpdate(mode=plan.mode)
        events = db.get_session_events(session_id, limit=20)
        player_events = [event for event in events if event.event_type == "player_action"]
        action_count = len(player_events)
        recent_intents = [
            ((event.story_data or {}).get("intent") or {}).get("intent")
            for event in player_events
        ]
        update.creativity_score = self._calculate_creativity_score(intent, input_text, recent_intents)

        if intent.intent == "movement":
            update.suggestions.extend([
                "观察新地点的细节",
                "寻找当地角色或线索",
            ])
        elif intent.intent == "dialogue":
            update.suggestions.extend([
                "追问对方的动机",
                "了解附近有什么值得探索的地方",
            ])
        elif intent.intent in {"character_creation", "location_creation"}:
            update.suggestions.append("把新内容和当前地点建立明确关系")
        else:
            update.suggestions.extend([
                "尝试探索一个未知方向",
                "创造一个具体目标来推动场景变化",
            ])

        update.dynamic_content_recommendations.extend(
            self._free_mode_expansion_suggestions(intent, input_text, recent_intents)
        )

        if action_count > 0 and action_count % 4 == 0:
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
                    source="world",
                    payload={"mode": plan.mode, "trigger": "free_mode_action_count", "action_count": action_count},
                )
        elif update.suggestions:
            suffix_parts = ["\n\n[探索建议] " + "；".join(update.suggestions[:2])]
            if update.dynamic_content_recommendations:
                suffix_parts.append("[世界扩展] " + "；".join(update.dynamic_content_recommendations[:2]))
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
                        "recent_intents": update.metadata["recent_intents"][-10:],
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
                update.suggestions.extend([
                    "先观察当前地点的异常细节",
                    "与最近的角色建立第一轮对话",
                ])
                update.response_suffix = "\n\n[轻量指引] 当前故事大纲尚未就绪，先从眼前场景中的角色、线索或出口入手。"
                update.metadata["outline_available"] = False
            return update

        active_beats = director_service.get_current_beats(session_id)
        if intent.intent == "guidance_request" and active_beats:
            beat = active_beats[0]
            update.suggestions.append(f"可以关注：{beat.title}")
            update.response_suffix = f"\n\n[轻量指引] {beat.title}: {beat.description}"
        elif intent.intent == "guidance_request" and not plan.metadata.get("has_story_outline", True):
            update.suggestions.extend([
                "先观察当前地点的异常细节",
                "与最近的角色建立第一轮对话",
            ])
            update.response_suffix = "\n\n[轻量指引] 当前故事大纲尚未就绪，先用观察或对话为后续主线建立锚点。"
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
            events = db.get_session_events(session_id, limit=50)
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
            event_type="world_event",
            description=description,
            involved_character_ids=[source],
            story_data={
                "schema": "game_event.v1",
                "kind": "world_change",
                "event_source": source,
                **payload,
            },
        )

    def _calculate_creativity_score(
        self,
        intent: IntentClassification,
        input_text: str,
        recent_intents: List[Optional[str]],
    ) -> float:
        score = 45.0
        word_count = len(input_text.split())
        unique_recent = {item for item in recent_intents if item}

        if intent.intent not in unique_recent:
            score += 18
        if intent.intent in {"character_creation", "location_creation"}:
            score += 22
        if intent.is_compound_action:
            score += 12
        if word_count >= 12 or len(input_text) >= 40:
            score += 8
        if intent.target_character or intent.target_location:
            score += 5

        repeated_count = recent_intents.count(intent.intent)
        if repeated_count >= 4:
            score -= 18
        elif repeated_count >= 2:
            score -= 8

        return min(100.0, max(0.0, score))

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

        return suggestions[:4]

    def _calculate_story_progress(self, beats: List[Any]) -> float:
        if not beats:
            return 0.0

        completed = sum(1 for beat in beats if getattr(beat, "is_completed", False))
        return min(100.0, max(0.0, completed / len(beats) * 100))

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
