import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SubAction(BaseModel):
    action_type: str
    intent: str
    description: str
    target: Optional[str] = None
    priority: int = Field(default=5, ge=1, le=10)
    execution_order: int = Field(default=1, ge=1)


class IntentClassification(BaseModel):
    input_text: str
    action_type: str
    intent: str
    confidence: int = Field(default=50, ge=0, le=100)
    target_location: Optional[str] = None
    target_character: Optional[str] = None
    is_direct_speech: bool = False
    is_action_description: bool = False
    is_system_query: bool = False
    is_compound_action: bool = False
    contextual_hints: List[str] = Field(default_factory=list)
    sub_actions: List[SubAction] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def to_prompt_context(self) -> str:
        parts = [
            f"意图类型: {self.intent}",
            f"输入类型: {self.action_type}",
            f"置信度: {self.confidence}",
        ]
        if self.target_location:
            parts.append(f"目标地点: {self.target_location}")
        if self.target_character:
            parts.append(f"目标角色: {self.target_character}")
        if self.contextual_hints:
            parts.append(f"上下文提示: {', '.join(self.contextual_hints)}")
        return "\n".join(parts)


class IntentService:
    """Deterministic intent classifier for the game loop."""

    MOVEMENT_RE = re.compile(
        r"(前往|移动到|走到|进入|回到|返回到|去|到|探索|move to|go to|travel to|enter|return to)",
        re.IGNORECASE,
    )
    DEICTIC_LOCATION_WORDS = {"这里", "這裡", "这儿", "這兒", "此处", "当前位置", "那里", "那边"}
    OBSERVATION_RE = re.compile(
        r"(观察|看看|看下|环顾|周围|附近|环境|哪里|look around|observe|examine|where am i|what's here)",
        re.IGNORECASE,
    )
    GUIDANCE_RE = re.compile(
        r"(该做什么|做什么|下一步|指引|提示|迷路|建议|what should i do|hint|guide|stuck)",
        re.IGNORECASE,
    )
    HELP_RE = re.compile(
        r"(帮助|怎么玩|规则|指令|命令|help|commands|how to play|rules)",
        re.IGNORECASE,
    )
    STATUS_RE = re.compile(
        r"(状态|情绪|心情|目标|记忆|status|emotion|mood|memory)",
        re.IGNORECASE,
    )
    RELATIONSHIP_RE = re.compile(
        r"(关系|好感|信任|relationship|affection|trust)",
        re.IGNORECASE,
    )
    CHARACTER_CREATE_RE = re.compile(
        r"(创建|生成|召唤|雇佣|招募|找一个|新角色|create|generate|summon|hire|recruit).*(角色|人物|人|npc|character|guard|companion)?",
        re.IGNORECASE,
    )
    LOCATION_CREATE_RE = re.compile(
        r"(创建|生成|建造|发现|开辟|新地点|新区域|create|generate|build|discover).*(地点|地方|区域|location|place|area)?",
        re.IGNORECASE,
    )
    DIALOGUE_RE = re.compile(
        r"(说|问|告诉|交谈|对话|聊天|say|ask|tell|talk|speak|chat)",
        re.IGNORECASE,
    )
    MENU_SELECTION_RE = re.compile(r"^\s*([1-9]|[1-9][0-9])(?:[\.。、：:\)]\s*)?$")

    COMPOUND_SPLIT_RE = re.compile(r"(然后|接着|随后|并且|,|，|;|；| and then | then )", re.IGNORECASE)

    async def classify(
        self,
        input_text: str,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
    ) -> IntentClassification:
        text = input_text.strip()
        normalized = text.lower()
        current_location = await world_service.get_current_location(session_id)
        nearby_characters = []
        known_locations = []

        if current_location:
            known_locations.append({
                "id": current_location.id,
                "name": current_location.name,
            })
            for loc_id in current_location.connections:
                loc = await world_service.get_location(session_id, loc_id)
                known_locations.append({
                    "id": loc.id if loc else loc_id,
                    "name": loc.name if loc else loc_id,
                })
            nearby_characters = character_service.get_nearby_characters(
                current_location.id,
                session_id,
            )

        session_characters = character_service.db.get_session_characters(session_id)
        target_character = self._match_character(normalized, nearby_characters) or self._match_character(
            normalized,
            session_characters,
        )
        implicit_nearby_character = self._single_nearby_character(nearby_characters)
        target_location = self._match_location(normalized, known_locations) or self._extract_location(text)
        sub_actions = self._split_compound_actions(text)

        base_metadata = {
            "player_id": player_id,
            "current_location_id": current_location.id if current_location else None,
            "available_locations": known_locations,
            "nearby_characters": [
                {"id": char.id, "name": char.name} for char in nearby_characters
            ],
            "recent_menu_options": self._extract_recent_menu_options(world_service, session_id),
        }

        if not text:
            return IntentClassification(
                input_text=input_text,
                action_type="system_query",
                intent="empty_input",
                confidence=100,
                is_system_query=True,
                contextual_hints=["empty"],
                metadata=base_metadata,
            )

        menu_selection = self._extract_menu_selection(text)
        if menu_selection is not None:
            resolved_option = self._resolve_menu_option(menu_selection, base_metadata["recent_menu_options"])
            metadata = {
                **base_metadata,
                "selection_number": menu_selection,
                "selected_option": resolved_option,
                "resolved_input": resolved_option.get("text") if resolved_option else None,
            }
            return self._result(
                text,
                "selection",
                "menu_selection",
                98 if resolved_option else 80,
                metadata,
                hints=["menu_selection"],
            )

        if self.HELP_RE.search(normalized):
            return self._result(text, "system_query", "system_help", 95, base_metadata, is_system_query=True)

        if self.GUIDANCE_RE.search(normalized):
            return self._result(text, "question", "guidance_request", 90, base_metadata, hints=["guidance"])

        if self.RELATIONSHIP_RE.search(normalized):
            relationship_target = target_character or implicit_nearby_character
            return self._result(
                text,
                "question",
                "relationship_query",
                85 if target_character else 80,
                base_metadata,
                target_character=relationship_target,
                hints=[
                    "relationship",
                    *([] if target_character or not relationship_target else ["implicit_nearby_target"]),
                    *(["ambiguous_character_target"] if not relationship_target else []),
                ],
            )

        if self.STATUS_RE.search(normalized):
            status_target = target_character or implicit_nearby_character
            return self._result(
                text,
                "question",
                "character_status",
                85 if target_character else 80,
                base_metadata,
                target_character=status_target,
                hints=[
                    "character_status",
                    *([] if target_character or not status_target else ["implicit_nearby_target"]),
                    *(["ambiguous_character_target"] if not status_target else []),
                ],
            )

        primary_sub_action = sub_actions[0] if len(sub_actions) > 1 else None
        if primary_sub_action and primary_sub_action.intent == "movement":
            return self._result(
                text,
                primary_sub_action.action_type,
                "movement",
                85 if target_location else 65,
                base_metadata,
                target_location=target_location,
                hints=["movement", "compound_primary"],
                is_action_description=True,
                sub_actions=sub_actions,
            )

        if primary_sub_action and primary_sub_action.intent == "observation":
            return self._result(
                text,
                primary_sub_action.action_type,
                "observation",
                85,
                base_metadata,
                hints=["observation", "compound_primary"],
                sub_actions=sub_actions,
            )

        if primary_sub_action and primary_sub_action.intent == "dialogue":
            return self._result(
                text,
                primary_sub_action.action_type,
                "dialogue",
                85 if target_character else 70,
                base_metadata,
                target_character=target_character,
                hints=["dialogue", "compound_primary"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if target_character and self.DIALOGUE_RE.search(normalized):
            return self._result(
                text,
                "speech",
                "dialogue",
                85,
                base_metadata,
                target_character=target_character,
                hints=["dialogue", "target_character"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if self.OBSERVATION_RE.search(normalized):
            return self._result(text, "question", "observation", 85, base_metadata, hints=["observation"])

        if self.CHARACTER_CREATE_RE.search(normalized):
            creation_target = self._extract_creation_target(text, "character")
            return self._result(
                text,
                "action",
                "character_creation",
                88 if creation_target else 80,
                base_metadata,
                target_character=creation_target or target_character,
                hints=["dynamic_creation"],
                is_action_description=True,
            )

        if self.LOCATION_CREATE_RE.search(normalized):
            creation_target = self._extract_creation_target(text, "location")
            return self._result(
                text,
                "action",
                "location_creation",
                88 if creation_target else 80,
                base_metadata,
                target_location=creation_target or target_location,
                hints=["dynamic_creation"],
                is_action_description=True,
            )

        if self.DIALOGUE_RE.search(normalized) or target_character:
            return self._result(
                text,
                "speech",
                "dialogue",
                80 if target_character else 70,
                base_metadata,
                target_character=target_character,
                hints=["dialogue"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if self.MOVEMENT_RE.search(normalized):
            return self._result(
                text,
                "action",
                "movement",
                85 if target_location else 65,
                base_metadata,
                target_location=target_location,
                hints=["movement"],
                is_action_description=True,
            )

        if "?" in text or "？" in text:
            return self._result(text, "question", "information_query", 75, base_metadata, hints=["question"])

        return self._result(
            text,
            "speech",
            "dialogue",
            60,
            base_metadata,
            target_character=target_character,
            hints=["fallback_dialogue"],
            is_direct_speech=True,
            sub_actions=sub_actions,
        )

    def _result(
        self,
        text: str,
        action_type: str,
        intent: str,
        confidence: int,
        metadata: Dict[str, Any],
        target_location: Optional[str] = None,
        target_character: Optional[str] = None,
        hints: Optional[List[str]] = None,
        is_direct_speech: bool = False,
        is_action_description: bool = False,
        is_system_query: bool = False,
        sub_actions: Optional[List[SubAction]] = None,
    ) -> IntentClassification:
        sub_actions = sub_actions or []
        return IntentClassification(
            input_text=text,
            action_type=action_type,
            intent=intent,
            confidence=confidence,
            target_location=target_location,
            target_character=target_character,
            is_direct_speech=is_direct_speech,
            is_action_description=is_action_description,
            is_system_query=is_system_query,
            is_compound_action=len(sub_actions) > 1,
            contextual_hints=hints or [],
            sub_actions=sub_actions,
            metadata=metadata,
        )

    def _match_character(self, normalized: str, characters: List[Any]) -> Optional[str]:
        for char in characters:
            char_id = getattr(char, "id", "")
            name = getattr(char, "name", "")
            if not name:
                continue
            normalized_name = name.lower().strip()
            normalized_id = char_id.lower().strip()
            if normalized_name and normalized_name in normalized:
                return char_id
            if normalized_id and normalized_id in normalized:
                return char_id
        return None

    def _single_nearby_character(self, nearby_characters: List[Any]) -> Optional[str]:
        if len(nearby_characters) != 1:
            return None
        return getattr(nearby_characters[0], "id", None)

    def _match_location(self, normalized: str, locations: List[Dict[str, str]]) -> Optional[str]:
        for location in locations:
            loc_id = location.get("id", "")
            name = location.get("name", "")
            if loc_id and loc_id.lower() in normalized:
                return loc_id
            if name and name.lower() in normalized:
                return loc_id
        return None

    def _extract_location(self, text: str) -> Optional[str]:
        match = re.search(
            r"(?:前往|移动到|走到|进入|回到|返回到|去|到|探索|move to|go to|travel to|enter|return to)\s*([^,，。！？!?;；]+)",
            text,
            re.IGNORECASE,
        )
        if not match:
            return None

        candidate = match.group(1).strip()
        candidate = self._trim_compound_tail(candidate)
        candidate = re.sub(r"^(一个|一处|the|a|an)\s*", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"(那里|那边|看看|看一下|。|！|!|？|\?)$", "", candidate).strip()
        if candidate in self.DEICTIC_LOCATION_WORDS:
            return None
        if not candidate or len(candidate) > 40:
            return None
        return candidate

    def _trim_compound_tail(self, candidate: str) -> str:
        parts = [
            part.strip()
            for part in self.COMPOUND_SPLIT_RE.split(candidate)
            if part.strip() and not self.COMPOUND_SPLIT_RE.fullmatch(part.strip())
        ]
        return parts[0] if parts else candidate.strip()

    def _extract_creation_target(self, text: str, creation_type: str) -> Optional[str]:
        if creation_type == "character":
            verbs = r"创建|生成|召唤|雇佣|招募|找一个|新角色|create|generate|summon|hire|recruit"
            trailing = r"(角色|人物|npc|character)$"
        else:
            verbs = r"创建|生成|建造|发现|开辟|新地点|新区域|create|generate|build|discover"
            trailing = r"(地点|地方|区域|location|place|area)$"

        match = re.search(
            rf"(?:{verbs})\s*(?:一个|一位|一名|一处|个|位|名|处|a|an|the)?\s*([^,，。！？!?;；]+)",
            text,
            re.IGNORECASE,
        )
        if not match:
            return None

        candidate = match.group(1).strip()
        candidate = re.sub(r"^(新的|新|another|new)\s*", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(trailing, "", candidate, flags=re.IGNORECASE).strip()
        candidate = re.sub(r"(加入队伍|到这里|在这里|出来|吧|。|！|!|？|\?)$", "", candidate).strip()

        if not candidate or len(candidate) > 40:
            return None
        return candidate

    def _split_compound_actions(self, text: str) -> List[SubAction]:
        parts = [
            part.strip()
            for part in self.COMPOUND_SPLIT_RE.split(text)
            if part.strip() and not self.COMPOUND_SPLIT_RE.fullmatch(part.strip())
        ]
        if len(parts) <= 1:
            return []

        actions = []
        for index, part in enumerate(parts[:5], start=1):
            normalized = part.lower()
            if self.MOVEMENT_RE.search(normalized):
                intent = "movement"
                action_type = "action"
                priority = 8
            elif self.OBSERVATION_RE.search(normalized):
                intent = "observation"
                action_type = "question"
                priority = 6
            elif self.DIALOGUE_RE.search(normalized):
                intent = "dialogue"
                action_type = "speech"
                priority = 7
            else:
                intent = "interaction"
                action_type = "action"
                priority = 5

            actions.append(
                SubAction(
                    action_type=action_type,
                    intent=intent,
                    description=part,
                    priority=priority,
                    execution_order=index,
                )
            )
        return actions

    def _extract_menu_selection(self, text: str) -> Optional[int]:
        match = self.MENU_SELECTION_RE.match(text)
        if not match:
            return None
        return int(match.group(1))

    def _extract_recent_menu_options(self, world_service: Any, session_id: str) -> List[Dict[str, Any]]:
        db = getattr(world_service, "db", None)
        if not db or not hasattr(db, "get_session_events"):
            return []
        try:
            events = db.get_session_events(session_id, limit=8)
        except Exception:
            return []

        for event in events:
            if event.event_type not in {"npc_action", "world_event"}:
                continue
            structured_options = self._extract_structured_menu_options(event)
            if structured_options:
                return structured_options
            options = self._parse_numbered_options(event.description)
            if options:
                return options
        return []

    def _extract_structured_menu_options(self, event: Any) -> List[Dict[str, Any]]:
        story_data = getattr(event, "story_data", None) or {}
        action_result = story_data.get("game_action_result") or {}
        followup_actions = action_result.get("followup_actions") or []
        if not followup_actions:
            return []

        from app.services.reaction_renderer import ReactionRenderer

        renderer = ReactionRenderer()
        options: List[Dict[str, Any]] = []
        for action in followup_actions[:4]:
            if not isinstance(action, dict):
                continue
            text = renderer.followup_text(action)
            if not text:
                continue
            options.append({
                "number": len(options) + 1,
                "text": text,
                "action": action,
                "source": "structured_followup",
            })
        return options

    def _parse_numbered_options(self, text: str) -> List[Dict[str, Any]]:
        options = []
        for line in text.splitlines():
            stripped = line.strip()
            match = re.match(r"^([1-9][0-9]?)\s*[\.、:：\)]\s*(.+)$", stripped)
            if match:
                options.append({"number": int(match.group(1)), "text": match.group(2).strip()})
        return options

    def _resolve_menu_option(self, selection_number: int, options: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        for option in options:
            if option.get("number") == selection_number:
                return option
        return None
