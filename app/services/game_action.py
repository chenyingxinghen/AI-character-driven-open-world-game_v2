from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.services.intent import IntentClassification


class GameActionResult(BaseModel):
    handled: bool = False
    action: str = ""
    response: str = ""
    tools_used: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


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
            )

        if intent.intent == "observation":
            return self._handled(
                intent,
                "observation",
                await self._format_world_state(session_id, world_service, character_service),
            )

        if intent.intent == "guidance_request":
            return self._handled(
                intent,
                "guidance",
                self._format_story_guidance(session_id, director_service),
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

        if intent.intent == "character_status" and intent.target_character:
            return self._execute_character_status(intent, session_id, character_service)

        if intent.intent == "relationship_query" and intent.target_character:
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
        target = await world_service.get_location(session_id, intent.target_location)
        if target:
            world_service.move_player(session_id, target.id)
            return self._handled(
                intent,
                "movement",
                f"你前往 {target.name}。\n\n{target.description}",
                {"target_location": target.id, "success": True},
            )

        return self._handled(
            intent,
            "movement",
            f"没有找到可前往的地点：{intent.target_location}。你可以先观察周围，确认可用出口。",
            {"target_location": intent.target_location, "success": False},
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
            )

        message = intent.metadata.get("message") or intent.input_text
        context = {
            "player_id": player_id,
            "location": await world_service.get_current_location(session_id),
            "director_guidance": getattr(director_service, "current_guidance", None),
            "recent_dialogue": [message],
        }
        context.update({key: value for key, value in runtime_context.items() if value is not None})
        response = await character_service.generate_character_response(
            character_id=character.id,
            player_input=message,
            session_id=session_id,
            context=context,
        )
        return self._handled(
            intent,
            "dialogue",
            f"🗣️ {character.name}: \"{response}\"",
            {"target_character": character.id, "found": True},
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
        location_id = current_location.id if current_location else "town_square"

        nearby_chars = character_service.get_nearby_characters(location_id, session_id)
        existing_names = [char.name for char in nearby_chars]
        creation_context = intent.metadata.get("context", "")
        context_with_chars = (
            f"{creation_context} 当前地点已有角色: "
            f"{', '.join(existing_names) if existing_names else '无'}"
        ).strip()

        new_character = await character_service.generate_character(
            name=name,
            archetype=archetype,
            session_id=session_id,
            player_id=player_id,
            location_id=location_id,
            context=context_with_chars,
            establish_relationships=establish_relationships,
        )
        if not new_character:
            return self._handled(
                intent,
                "character_creation",
                f"❌ 创建角色 {name} 失败，请稍后重试。",
                {"allowed": True, "created": False, "target_character": name},
            )

        relationships_info = ""
        if establish_relationships:
            relationships = memory_service.get_all_relationships(new_character.id, session_id)
            if relationships:
                rel_desc = []
                for target_id, rel in relationships.items():
                    target_char = character_service.get_character(target_id)
                    if target_char:
                        rel_desc.append(f"与{target_char.name}是{rel.relationship_type}关系")
                if rel_desc:
                    relationships_info = f" 关系: {'; '.join(rel_desc)}"

        return self._handled(
            intent,
            "character_creation",
            (
                f"✨ 新角色已创建！{new_character.name} 现在位于 "
                f"{current_location.name if current_location else '附近'}。{relationships_info}"
            ),
            {
                "allowed": True,
                "created": True,
                "target_character": new_character.id,
                "location_id": location_id,
            },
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
        new_location = await world_service.generate_location(session_id, name)
        if not new_location:
            return self._handled(
                intent,
                "location_creation",
                f"❌ 创建地点 {name} 失败，请稍后重试。",
                {"allowed": True, "created": False, "target_location": name},
            )

        return self._handled(
            intent,
            "location_creation",
            (
                f"🌍 新地点已创建！{new_location.name} 现在可以从 "
                f"{current_location.name if current_location else '当前位置'} 到达。"
            ),
            {
                "allowed": True,
                "created": True,
                "target_location": new_location.id,
                "from_location": current_location.id if current_location else None,
            },
        )

    def _execute_character_status(
        self,
        intent: IntentClassification,
        session_id: str,
        character_service: Any,
    ) -> GameActionResult:
        character = character_service.get_character(intent.target_character)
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
        character = character_service.get_character(intent.target_character)
        relationships = memory_service.get_all_relationships(intent.target_character, session_id)
        if not character:
            response = f"没有找到角色：{intent.target_character}。"
        elif not relationships:
            response = f"{character.name} 还没有形成显著关系。"
        else:
            lines = [f"📊 {character.name} 的关系"]
            for target_id, rel in relationships.items():
                target = character_service.get_character(target_id)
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

    def _handled(
        self,
        intent: IntentClassification,
        action: str,
        response: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> GameActionResult:
        return GameActionResult(
            handled=True,
            action=action,
            response=response,
            tools_used=[f"game_action_{action}"],
            metadata={
                "intent": intent.intent,
                "confidence": intent.confidence,
                **(metadata or {}),
            },
        )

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
        character = character_service.get_character(candidate_id) or character_service.get_character(character_name)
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
                best_match = character_service.get_character(candidate.id) or candidate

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

    def _extract_creation_name(self, intent: IntentClassification) -> str:
        text = intent.input_text.strip()
        for token in ["创建", "生成", "召唤", "发现", "create", "generate", "summon", "discover"]:
            if token in text:
                candidate = text.split(token, 1)[-1].strip(" ：:，,。.!！")
                if candidate:
                    return candidate
        return text or "unnamed"
