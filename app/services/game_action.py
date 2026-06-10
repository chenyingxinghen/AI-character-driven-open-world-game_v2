import inspect
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.runtime_config import RuntimeConfig
from app.services.context_builder import get_context_builder_service
from app.services.intent import IntentClassification


class GameActionResult(BaseModel):
    handled: bool = False
    action: str = ""
    response: str = ""
    response_fragment: str = ""
    tools_used: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    observations: List[Dict[str, Any]] = Field(default_factory=list)
    state_effects: List[Dict[str, Any]] = Field(default_factory=list)
    spawned_events: List[Dict[str, Any]] = Field(default_factory=list)
    followup_actions: List[Dict[str, Any]] = Field(default_factory=list)


class GameActionService:
    """Deterministic execution layer for high-confidence game intents."""

    MIN_CONFIDENCE = 80

    async def execute(
        self,
        intent: Optional[IntentClassification],
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        memory_service: Any,
        director_service: Any = None,
        game_mode_plan: Any = None,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> GameActionResult:
        if not intent or intent.confidence < self.MIN_CONFIDENCE:
            return GameActionResult(
                handled=False,
                metadata={"reason": "missing_or_low_confidence_intent"},
            )

        if intent.intent == "system_help":
            return self._handled(
                intent,
                "system_help",
                (
                    "可用行动示例：观察周围、前往某地、与角色交谈、查看角色状态、"
                    "询问剧情指引，或直接描述你想做的事。"
                ),
                followup_actions=[
                    {"type": "suggest_observation", "reason": "system_help"},
                    {"type": "suggest_guidance", "reason": "system_help"},
                ],
            )

        if intent.intent == "observation":
            loc = await world_service.get_current_location(session_id)
            nearby = character_service.get_nearby_characters(loc.id, session_id) if loc else []
            followups = []
            for character in nearby[:2]:
                followups.append({
                    "type": "suggest_dialogue",
                    "target_character_id": character.id,
                    "target_character_name": character.name,
                })
            if loc and getattr(loc, "connections", None):
                for connection_id in loc.connections[:2]:
                    target = await world_service.get_location(session_id, connection_id)
                    followups.append({
                        "type": "suggest_movement",
                        "target_location_id": connection_id,
                        "target_location_name": target.name if target else connection_id,
                    })
            followups.append({"type": "suggest_guidance"})
            return self._handled(
                intent,
                "observation",
                await self._format_world_state(session_id, world_service, character_service),
                followup_actions=followups,
            )

        if intent.intent == "guidance_request":
            return self._handled(
                intent,
                "guidance",
                self._format_story_guidance(session_id, director_service),
                followup_actions=[{"type": "suggest_observation"}],
            )

        if intent.intent == "movement" and intent.target_location:
            return await self._execute_movement(intent, session_id, world_service)

        if intent.intent == "dialogue" and intent.target_character:
            return await self._execute_dialogue(
                intent,
                session_id,
                player_id,
                world_service,
                character_service,
                director_service,
                runtime_context or {},
            )

        if intent.intent == "character_creation":
            return await self._execute_character_creation(
                intent,
                session_id,
                player_id,
                world_service,
                character_service,
                memory_service,
                game_mode_plan,
            )

        if intent.intent == "location_creation":
            return await self._execute_location_creation(
                intent,
                session_id,
                world_service,
                game_mode_plan,
            )

        if intent.intent == "character_status":
            return self._execute_character_status(intent, session_id, character_service)

        if intent.intent == "relationship_query":
            return self._execute_relationship_query(intent, session_id, character_service, memory_service)

        return GameActionResult(
            handled=False,
            metadata={
                "reason": "intent_requires_agent",
                "intent": intent.intent,
                "player_id": player_id,
            },
        )

    async def _format_world_state(self, session_id: str, world_service: Any, character_service: Any) -> str:
        loc = await world_service.get_current_location(session_id)
        if not loc:
            return "当前位置未知，世界状态尚未初始化。"

        chars = character_service.get_nearby_characters(loc.id, session_id)
        lines = [
            f"📍 {loc.name}",
            loc.description,
        ]
        if getattr(loc, "atmosphere", None):
            lines.append(f"氛围：{loc.atmosphere}")
        if getattr(loc, "connections", None):
            lines.append(f"可前往：{', '.join(loc.connections)}")
        if chars:
            lines.append(f"附近角色：{', '.join(char.name for char in chars)}")
        else:
            lines.append("附近暂时没有可交谈的角色。")

        return "\n".join(lines)

    def _format_story_guidance(self, session_id: str, director_service: Any) -> str:
        if not director_service:
            return "剧情指导系统当前不可用。"

        outline = director_service.get_outline(session_id)
        beats = director_service.get_current_beats(session_id)
        lines = ["📖 当前剧情指导"]
        if outline:
            lines.append(f"主题：{outline.theme}")
            if outline.acts:
                current_index = max(0, min(outline.current_act - 1, len(outline.acts) - 1))
                lines.append(f"当前章节：{outline.acts[current_index].get('title', '未命名章节')}")
        if beats:
            lines.append("活跃剧情节点：")
            for beat in beats[:3]:
                lines.append(f"- {beat.title}: {beat.description}")
        else:
            lines.append("当前没有活跃剧情节点，可以自由探索。")

        return "\n".join(lines)

    async def _execute_movement(
        self,
        intent: IntentClassification,
        session_id: str,
        world_service: Any,
    ) -> GameActionResult:
        current_location = await world_service.get_current_location(session_id)
        target = await world_service.get_location(session_id, intent.target_location)
        current_connections = list(getattr(current_location, "connections", []) or [])
        is_connected = False
        if target:
            is_connected = not current_connections or target.id in current_connections

        if target and is_connected:
            return self._handled(
                intent,
                "movement",
                f"你前往 {target.name}。\n\n{target.description}",
                {"target_location": target.id, "success": True},
                observations=[{
                    "type": "location_preview",
                    "location_id": target.id,
                    "location_name": target.name,
                    "description": target.description,
                }],
                state_effects=[{
                    "type": "move_player",
                    "target_location_id": target.id,
                    "target_location_name": target.name,
                }],
                followup_actions=[{"type": "suggest_observation", "reason": "new_location"}],
            )

        if target and not is_connected:
            followups = [
                {
                    "type": "suggest_movement",
                    "target_location_id": location_id,
                    "target_location_name": location_name,
                }
                for location_id, location_name in await self._available_movement_targets(
                    session_id,
                    world_service,
                    current_connections,
                )
            ]
            if not followups:
                followups = [{"type": "suggest_observation", "reason": "no_connected_exits"}]

            current_name = current_location.name if current_location else "当前位置"
            return self._handled(
                intent,
                "movement",
                f"{current_name} 暂时没有通往 {target.name} 的直接路线。先观察周围，找出可用出口。",
                {
                    "target_location": target.id,
                    "success": False,
                    "reason": "not_connected",
                    "available_connections": current_connections,
                },
                followup_actions=followups,
            )

        return self._handled(
            intent,
            "movement",
            f"没有找到可前往的地点：{intent.target_location}。你可以先观察周围，确认可用出口。",
            {
                "target_location": intent.target_location,
                "success": False,
                "reason": "unknown_location",
            },
            followup_actions=[{"type": "suggest_observation", "reason": "unknown_location"}],
        )

    async def _execute_dialogue(
        self,
        intent: IntentClassification,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        director_service: Any,
        runtime_context: Dict[str, Any],
    ) -> GameActionResult:
        character = await self._resolve_character(
            intent.target_character,
            session_id,
            world_service,
            character_service,
        )
        if not character:
            nearby_names = await self._nearby_character_names(session_id, world_service, character_service)
            suffix = f"附近角色：{', '.join(nearby_names)}。" if nearby_names else "当前位置没有可交谈角色。"
            return self._handled(
                intent,
                "dialogue",
                f"没有找到角色：{intent.target_character}。{suffix}",
                {"target_character": intent.target_character, "found": False},
                followup_actions=[{"type": "suggest_observation", "reason": "missing_character"}],
            )

        message = intent.metadata.get("message") or intent.input_text
        dialogue_context = get_context_builder_service().build_dialogue_context(
            session_id=session_id,
            character_id=character.id,
            player_input=message,
        )
        context = {
            "player_id": player_id,
            "location": await world_service.get_current_location(session_id),
            "director_guidance": getattr(director_service, "current_guidance", None),
            "available_locations": intent.metadata.get("available_locations", []),
            **dialogue_context,
        }
        context.update({key: value for key, value in runtime_context.items() if value is not None})
        response = await self._generate_dialogue_response(
            character_service,
            character.id,
            message,
            session_id,
            context,
        )
        return self._handled(
            intent,
            "dialogue",
            f"🗣️ {character.name}: \"{response}\"",
            {"target_character": character.id, "found": True},
            observations=[{
                "type": "character_response",
                "character_id": character.id,
                "character_name": character.name,
                "message": response,
            }],
            state_effects=[
                {
                    "type": "store_memory",
                    "character_id": character.id,
                    "content": f"玩家说: {message}。我回答了: {response}",
                    "memory_type": "episodic",
                    "importance": 0.4,
                    "tags": ["conversation", "player"],
                },
                {
                    "type": "save_character_state",
                    "character_id": character.id,
                    "last_spoken": response,
                },
            ],
            followup_actions=[
                {"type": "suggest_status", "target_character_id": character.id, "target_character_name": character.name},
                {"type": "suggest_guidance"},
            ],
        )

    async def _execute_character_creation(
        self,
        intent: IntentClassification,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        memory_service: Any,
        game_mode_plan: Any = None,
    ) -> GameActionResult:
        if game_mode_plan and not getattr(game_mode_plan, "allow_dynamic_creation", True):
            return self._handled(
                intent,
                "character_creation",
                "当前游戏模式限制动态创建新角色。请先围绕当前剧情节点推进。",
                {"allowed": False, "mode": getattr(game_mode_plan, "mode", "unknown")},
            )

        name = intent.target_character or intent.metadata.get("name") or self._extract_creation_name(intent)
        archetype = intent.metadata.get("archetype", "villager")
        establish_relationships = intent.metadata.get("establish_relationships", True)
        current_location = await world_service.get_current_location(session_id)
        location_id = current_location.id if current_location else RuntimeConfig.get_fallback_location_id()

        nearby_chars = character_service.get_nearby_characters(location_id, session_id)
        existing_names = [char.name for char in nearby_chars]
        creation_context = intent.metadata.get("context", "")
        context_with_chars = (
            f"{creation_context} 当前地点已有角色: "
            f"{', '.join(existing_names) if existing_names else '无'}"
        ).strip()

        target_character_id = name.lower().replace(" ", "_")
        return self._handled(
            intent,
            "character_creation",
            (
                f"✨ 新角色创建计划已确认：{name} 将出现在 "
                f"{current_location.name if current_location else '附近'}。"
            ),
            {
                "allowed": True,
                "created": True,
                "target_character": name,
                "target_character_id": target_character_id,
                "location_id": location_id,
                "archetype": archetype,
                "context": context_with_chars,
                "establish_relationships": establish_relationships,
            },
            observations=[{
                "type": "creation_plan",
                "entity": "character",
                "name": name,
                "location_id": location_id,
            }],
            state_effects=[{
                "type": "create_character",
                "name": name,
                "archetype": archetype,
                "player_id": player_id,
                "location_id": location_id,
                "context": context_with_chars,
                "establish_relationships": establish_relationships,
            }],
            spawned_events=[{
                "type": "planned_spawn",
                "entity": "character",
                "name": name,
                "location_id": location_id,
            }],
            followup_actions=[
                {
                    "type": "suggest_dialogue",
                    "target_character_id": target_character_id,
                    "target_character_name": name,
                    "reason": "new_character_created",
                },
                {
                    "type": "suggest_status",
                    "target_character_id": target_character_id,
                    "target_character_name": name,
                    "reason": "new_character_created",
                },
            ],
        )

    async def _execute_location_creation(
        self,
        intent: IntentClassification,
        session_id: str,
        world_service: Any,
        game_mode_plan: Any = None,
    ) -> GameActionResult:
        if game_mode_plan and not getattr(game_mode_plan, "allow_dynamic_creation", True):
            return self._handled(
                intent,
                "location_creation",
                "当前游戏模式限制动态创建新地点。请先围绕当前剧情节点推进。",
                {"allowed": False, "mode": getattr(game_mode_plan, "mode", "unknown")},
            )

        name = intent.target_location or intent.metadata.get("name") or self._extract_creation_name(intent)
        current_location = await world_service.get_current_location(session_id)
        target_location_id = name.lower().replace(" ", "_")
        return self._handled(
            intent,
            "location_creation",
            (
                f"🌍 新地点创建计划已确认：{name} 将可以从 "
                f"{current_location.name if current_location else '当前位置'} 到达。"
            ),
            {
                "allowed": True,
                "created": True,
                "target_location": name,
                "target_location_id": target_location_id,
                "from_location": current_location.id if current_location else None,
            },
            observations=[{
                "type": "creation_plan",
                "entity": "location",
                "name": name,
                "from_location": current_location.id if current_location else None,
            }],
            state_effects=[{
                "type": "create_location",
                "name": name,
                "from_location": current_location.id if current_location else None,
            }],
            spawned_events=[{
                "type": "planned_spawn",
                "entity": "location",
                "name": name,
                "from_location": current_location.id if current_location else None,
            }],
            followup_actions=[
                {
                    "type": "suggest_movement",
                    "target_location_id": target_location_id,
                    "target_location_name": name,
                    "reason": "new_location_created",
                },
                {"type": "suggest_observation", "reason": "after_location_creation"},
            ],
        )

    def _execute_character_status(
        self,
        intent: IntentClassification,
        session_id: str,
        character_service: Any,
    ) -> GameActionResult:
        if not intent.target_character:
            followups = self._character_choice_followups(intent, "suggest_status")
            return self._handled(
                intent,
                "character_status",
                "你想查看哪个角色的状态？",
                {"target_character": None, "found": False, "reason": "missing_target"},
                followup_actions=followups,
            )

        character = character_service.get_character(intent.target_character, session_id=session_id)
        state = character_service.get_character_state(intent.target_character, session_id)
        if character and state:
            emotion = state.emotional_state.get_dominant_emotion()
            goals = ", ".join(state.current_goals) if state.current_goals else "暂无明确目标"
            response = (
                f"📋 {character.name}\n"
                f"{character.description}\n"
                f"当前主要情绪：{emotion}\n"
                f"当前目标：{goals}"
            )
        elif character:
            response = f"📋 {character.name}\n{character.description}\n当前没有可用状态记录。"
        else:
            response = f"没有找到角色：{intent.target_character}。"

        return self._handled(
            intent,
            "character_status",
            response,
            {"target_character": intent.target_character, "found": bool(character)},
        )

    def _execute_relationship_query(
        self,
        intent: IntentClassification,
        session_id: str,
        character_service: Any,
        memory_service: Any,
    ) -> GameActionResult:
        if not intent.target_character:
            followups = self._character_choice_followups(intent, "suggest_relationship")
            return self._handled(
                intent,
                "relationship_query",
                "你想查看哪个角色的关系？",
                {"target_character": None, "relationship_count": 0, "reason": "missing_target"},
                followup_actions=followups,
            )

        character = character_service.get_character(intent.target_character, session_id=session_id)
        relationships = memory_service.get_all_relationships(intent.target_character, session_id)
        if not character:
            response = f"没有找到角色：{intent.target_character}。"
        elif not relationships:
            response = f"{character.name} 还没有形成显著关系。"
        else:
            lines = [f"📊 {character.name} 的关系"]
            for target_id, rel in relationships.items():
                target = character_service.get_character(target_id, session_id=session_id)
                target_name = target.name if target else target_id
                lines.append(
                    f"- {target_name}: {rel.relationship_type} "
                    f"(信任 {rel.trust:.1f}, 好感 {rel.affection:.1f})"
                )
            response = "\n".join(lines)

        return self._handled(
            intent,
            "relationship_query",
            response,
            {"target_character": intent.target_character, "relationship_count": len(relationships or {})},
        )

    def _character_choice_followups(
        self,
        intent: IntentClassification,
        action_type: str,
    ) -> List[Dict[str, Any]]:
        followups: List[Dict[str, Any]] = []
        for character in intent.metadata.get("nearby_characters", [])[:4]:
            character_id = character.get("id")
            character_name = character.get("name") or character_id
            if not character_id:
                continue
            followups.append({
                "type": action_type,
                "target_character_id": character_id,
                "target_character_name": character_name,
                "reason": "clarify_character_target",
            })
        if not followups:
            followups.append({"type": "suggest_observation", "reason": "missing_character_target"})
        return followups

    def _handled(
        self,
        intent: IntentClassification,
        action: str,
        response: str,
        metadata: Optional[Dict[str, Any]] = None,
        observations: Optional[List[Dict[str, Any]]] = None,
        state_effects: Optional[List[Dict[str, Any]]] = None,
        spawned_events: Optional[List[Dict[str, Any]]] = None,
        followup_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> GameActionResult:
        combined_followups = [
            *self._compound_followups(intent),
            *(followup_actions or []),
        ]
        return GameActionResult(
            handled=True,
            action=action,
            response=response,
            response_fragment=response,
            tools_used=[f"game_action_{action}"],
            metadata={
                "intent": intent.intent,
                "confidence": intent.confidence,
                **(metadata or {}),
            },
            observations=observations or [],
            state_effects=state_effects or [],
            spawned_events=spawned_events or [],
            followup_actions=combined_followups,
        )

    def _compound_followups(self, intent: IntentClassification) -> List[Dict[str, Any]]:
        if not intent.is_compound_action or len(intent.sub_actions) <= 1:
            return []

        followups: List[Dict[str, Any]] = []
        for sub_action in sorted(intent.sub_actions[1:], key=lambda item: item.execution_order)[:3]:
            text = sub_action.description.strip()
            if not text:
                continue
            followups.append({
                "type": "continue_sub_action",
                "text": text,
                "intent": sub_action.intent,
                "action_type": sub_action.action_type,
                "priority": sub_action.priority,
                "execution_order": sub_action.execution_order,
            })
        return followups

    async def _resolve_character(
        self,
        character_name: str,
        session_id: str,
        world_service: Any,
        character_service: Any,
    ) -> Optional[Any]:
        if not character_name:
            return None

        normalized = character_name.strip().lower()
        candidate_id = normalized.replace(" ", "_")
        character = (
            character_service.get_character(candidate_id, session_id=session_id)
            or character_service.get_character(character_name, session_id=session_id)
        )
        if character:
            return character

        candidates: List[Any] = []
        loc = await world_service.get_current_location(session_id)
        if loc:
            candidates.extend(character_service.get_nearby_characters(loc.id, session_id))
        if hasattr(character_service, "db") and hasattr(character_service.db, "get_session_characters"):
            candidates.extend(character_service.db.get_session_characters(session_id))

        best_match = None
        best_score = 0
        for candidate in candidates:
            candidate_name = candidate.name.strip().lower()
            score = 0
            if normalized == candidate_name:
                score = 100
            elif normalized == candidate_name.split("(")[0].strip():
                score = 90
            elif normalized in candidate_name:
                score = 70 + len(normalized)
            elif candidate_name in normalized:
                score = 60 + len(candidate_name)

            if score > best_score:
                best_score = score
                best_match = character_service.get_character(candidate.id, session_id=session_id) or candidate

        return best_match if best_score >= 60 else None

    async def _nearby_character_names(
        self,
        session_id: str,
        world_service: Any,
        character_service: Any,
    ) -> List[str]:
        loc = await world_service.get_current_location(session_id)
        if not loc:
            return []
        return [character.name for character in character_service.get_nearby_characters(loc.id, session_id)]

    async def _available_movement_targets(
        self,
        session_id: str,
        world_service: Any,
        current_connections: List[str],
    ) -> List[tuple[str, str]]:
        available: List[tuple[str, str]] = []
        for location_id in current_connections:
            location = await world_service.get_location(session_id, location_id)
            if location:
                available.append((location.id, location.name))
        return available

    async def _generate_dialogue_response(
        self,
        character_service: Any,
        character_id: str,
        message: str,
        session_id: str,
        context: Dict[str, Any],
    ) -> str:
        generate = character_service.generate_character_response
        try:
            signature = inspect.signature(generate)
        except (TypeError, ValueError):
            signature = None

        kwargs = {
            "character_id": character_id,
            "player_input": message,
            "session_id": session_id,
            "context": context,
        }
        if signature and "persist_effects" in signature.parameters:
            kwargs["persist_effects"] = False

        return await generate(**kwargs)

    def _extract_creation_name(self, intent: IntentClassification) -> str:
        text = intent.input_text.strip()
        for token in ["创建", "生成", "召唤", "发现", "create", "generate", "summon", "discover"]:
            if token in text:
                candidate = text.split(token, 1)[-1].strip(" ：:，,。.!！")
                if candidate:
                    return candidate
        return text or "unnamed"
