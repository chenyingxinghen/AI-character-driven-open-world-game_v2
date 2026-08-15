import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from pydantic import BaseModel, Field

from app.core.followup_actions import CONTINUE_SUB_ACTION, INTENT_BY_FOLLOWUP_ACTION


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
        original_input = self.metadata.get("original_input")
        if original_input:
            parts.append(f"原始输入: {original_input}")
        if self.metadata.get("resolved_from_menu_selection"):
            selection_number = self.metadata.get("selection_number")
            if selection_number:
                parts.append(f"菜单选择: 第 {selection_number} 项")
        if self.target_location:
            parts.append(f"目标地点: {self.target_location}")
        if self.target_character:
            parts.append(f"目标角色: {self.target_character}")
        interaction_target = self.metadata.get("interaction_target")
        if interaction_target:
            parts.append(f"交互目标: {interaction_target}")
        structured_action = self.metadata.get("structured_menu_action")
        if structured_action:
            action_type = structured_action.get("type")
            if action_type:
                parts.append(f"结构化动作: {action_type}")
        if self.sub_actions:
            parts.append("复合行动:")
            for sub_action in sorted(self.sub_actions, key=lambda item: item.execution_order):
                target = f" -> {sub_action.target}" if sub_action.target else ""
                parts.append(
                    f"- {sub_action.execution_order}. {sub_action.intent}"
                    f" ({sub_action.action_type}, 优先级 {sub_action.priority})"
                    f": {sub_action.description}{target}"
                )
        if self.contextual_hints:
            parts.append(f"上下文提示: {', '.join(self.contextual_hints)}")
        return "\n".join(parts)


@dataclass(frozen=True)
class IntentClassificationPolicy:
    movement_pattern: str = (
        r"(前往|移动到|走到|进入|回到|返回到|离开|出发|去|到|探索|move to|go to|travel to|enter|return to|leave)"
    )
    observation_pattern: str = (
        r"(观察|看看|看下|环顾|周围|附近|环境|哪里|look around|observe|examine|where am i|what's here)"
    )
    guidance_pattern: str = (
        r"(该做什么|做什么|下一步|指引|提示|迷路|建议|what should i do|hint|guide|stuck)"
    )
    help_pattern: str = r"(帮助|怎么玩|规则|指令|命令|help|commands|how to play|rules)"
    status_pattern: str = r"(状态|情绪|心情|目标|记忆|status|emotion|mood|memory)"
    relationship_pattern: str = r"(关系|好感|信任|relationship|affection|trust)"
    character_create_pattern: str = (
        r"(创建|生成|召唤|雇佣|招募|找一个|新角色|create|generate|summon|hire|recruit).*(角色|人物|人|npc|character|guard|companion)?"
    )
    location_create_pattern: str = (
        r"(创建|生成|建造|发现|开辟|新地点|新区域|create|generate|build|discover).*(地点|地方|区域|location|place|area)?"
    )
    dialogue_pattern: str = r"(说|问|告诉|交谈|对话|聊天|沟通|say|ask|tell|talk|speak|chat)"
    interaction_pattern: str = (
        r"(打开|关闭|拿起|拿走|拾取|捡起|使用|检查|搜索|触摸|推动|拉动|攻击|破坏|open|close|take|pick up|use|inspect|search|touch|push|pull|attack|break)"
    )
    menu_selection_pattern: str = r"^\s*([1-9]|[1-9][0-9])(?:[\.。、：:\)]\s*)?$"
    compound_split_pattern: str = r"(然后|接着|随后|并且|,|，|;|；| and then | then )"
    deictic_location_words: Tuple[str, ...] = ("这里", "這裡", "这儿", "這兒", "此处", "当前位置", "那里", "那边")
    movement_target_extract_pattern: str = (
        r"(?:前往|移动到|走到|进入|回到|返回到|去|到|探索|move to|go to|travel to|enter|return to)\s*([^,，。！？!?;；]+)"
    )
    movement_target_prefix_pattern: str = r"^(一个|一处|the|a|an)\s*"
    movement_target_suffix_pattern: str = r"(那里|那边|看看|看一下|。|！|!|？|\?)$"
    character_creation_extract_pattern: str = (
        r"(?:创建|生成|召唤|雇佣|招募|找一个|新角色|create|generate|summon|hire|recruit)\s*(?:一个|一位|一名|一处|个|位|名|处|a|an|the)?\s*([^,，。！？!?;；]+)"
    )
    location_creation_extract_pattern: str = (
        r"(?:创建|生成|建造|发现|开辟|新地点|新区域|create|generate|build|discover)\s*(?:一个|一位|一名|一处|个|位|名|处|a|an|the)?\s*([^,，。！？!?;；]+)"
    )
    character_creation_trailing_pattern: str = r"(角色|人物|npc|character)$"
    location_creation_trailing_pattern: str = r"(地点|地方|区域|location|place|area)$"
    creation_leading_modifier_pattern: str = r"^(新的|新|another|new)\s*"
    creation_suffix_pattern: str = r"(加入队伍|到这里|在这里|出来|吧|。|！|!|？|\?)$"
    interaction_target_extract_pattern: str = (
        r"(?:打开|关闭|拿起|拿走|拾取|捡起|使用|检查|搜索|触摸|推动|拉动|攻击|破坏|open|close|take|pick up|use|inspect|search|touch|push|pull|attack|break)\s*([^,，。！？!?;；]+)"
    )
    interaction_target_prefix_pattern: str = r"^(一下|这个|這個|那|那个|那個|the|a|an)\s*"
    interaction_target_strip_chars: str = " ：:，,。.!！"
    numbered_option_pattern: str = r"^([1-9][0-9]?)\s*[\.、:：\)]\s*(.+)$"
    menu_resolved_confidence: int = 98
    menu_unresolved_confidence: int = 80
    structured_menu_confidence: int = 95
    help_confidence: int = 95
    guidance_confidence: int = 90
    relationship_target_confidence: int = 85
    relationship_implicit_confidence: int = 80
    status_target_confidence: int = 85
    status_implicit_confidence: int = 80
    movement_target_confidence: int = 85
    movement_exit_choice_confidence: int = 80
    movement_low_context_confidence: int = 65
    observation_confidence: int = 85
    creation_with_target_confidence: int = 88
    creation_without_target_confidence: int = 80
    compound_dialogue_target_confidence: int = 85
    dialogue_target_confidence: int = 85
    dialogue_explicit_target_confidence: int = 80
    dialogue_implicit_target_confidence: int = 75
    dialogue_ambiguous_confidence: int = 70
    addressed_question_confidence: int = 82
    direct_address_confidence: int = 88
    seek_character_confidence: int = 85
    direct_address_separators: Tuple[str, ...] = ("，", ",", "、", "：", ":", "!", "！", "?", "？", " ")
    min_short_address_length: int = 2
    max_short_address_length: int = 12
    seek_character_prefix_pattern: str = r"^(找|寻找|尋找|去找|见|見|会见|會見|拜访|拜訪|看望|find|seek|meet|visit)\s*"
    information_query_confidence: int = 80
    interaction_confidence: int = 75
    fallback_dialogue_target_confidence: int = 80
    fallback_dialogue_unknown_confidence: int = 60
    compound_max_actions: int = 5
    recent_menu_event_limit: int = 8
    structured_menu_option_limit: int = 4
    max_extracted_target_length: int = 40
    llm_refine_confidence_threshold: int = 75
    llm_refine_confidence: int = 78
    llm_refine_model_type: str = "sub"
    llm_refine_none_label: str = "none"
    llm_refine_reason: str = "llm_refined"
    llm_refine_metadata_key: str = "llm_refined_from"
    llm_refine_original_confidence_metadata_key: str = "llm_refined_from_confidence"
    llm_refine_nearby_limit: int = 6
    llm_refine_system_prompt: str = (
        "You label a player's input in a text adventure. "
        "Reply with exactly one label from the allowed list, or 'none' if unsure. "
        "Output the label only, with no punctuation or explanation."
    )
    llm_refine_prompt_template: str = (
        "Player input: {input_text}\n"
        "Nearby characters: {nearby}\n"
        "Allowed labels: {labels}\n"
        "Label:"
    )
    llm_refinable_intent_types: Tuple[str, ...] = (
        "movement",
        "dialogue",
        "observation",
        "information_query",
        "character_status",
        "relationship_query",
        "guidance_request",
        "interaction",
    )

    def llm_refine_prompt(self, input_text: str, nearby: str, labels: str) -> str:
        # Explicit replacement instead of str.format so stray braces in player input cannot
        # raise KeyError or leak template placeholders.
        return (
            self.llm_refine_prompt_template
            .replace("{input_text}", input_text)
            .replace("{nearby}", nearby)
            .replace("{labels}", labels)
        )

    def movement_confidence(self, has_target: bool, has_available_exit: bool) -> int:
        if has_target:
            return self.movement_target_confidence
        if has_available_exit:
            return self.movement_exit_choice_confidence
        return self.movement_low_context_confidence

    def dialogue_confidence(self, has_explicit_target: bool, has_implicit_target: bool) -> int:
        if has_explicit_target:
            return self.dialogue_explicit_target_confidence
        if has_implicit_target:
            return self.dialogue_implicit_target_confidence
        return self.dialogue_ambiguous_confidence

    def compile_pattern(self, pattern: str) -> re.Pattern:
        return re.compile(pattern, re.IGNORECASE)


class IntentService:
    """Deterministic intent classifier for the game loop."""

    MOVEMENT_RE = re.compile(
        IntentClassificationPolicy.movement_pattern,
        re.IGNORECASE,
    )
    DEICTIC_LOCATION_WORDS = set(IntentClassificationPolicy.deictic_location_words)
    OBSERVATION_RE = re.compile(
        IntentClassificationPolicy.observation_pattern,
        re.IGNORECASE,
    )
    GUIDANCE_RE = re.compile(
        IntentClassificationPolicy.guidance_pattern,
        re.IGNORECASE,
    )
    HELP_RE = re.compile(
        IntentClassificationPolicy.help_pattern,
        re.IGNORECASE,
    )
    STATUS_RE = re.compile(
        IntentClassificationPolicy.status_pattern,
        re.IGNORECASE,
    )
    RELATIONSHIP_RE = re.compile(
        IntentClassificationPolicy.relationship_pattern,
        re.IGNORECASE,
    )
    CHARACTER_CREATE_RE = re.compile(
        IntentClassificationPolicy.character_create_pattern,
        re.IGNORECASE,
    )
    LOCATION_CREATE_RE = re.compile(
        IntentClassificationPolicy.location_create_pattern,
        re.IGNORECASE,
    )
    DIALOGUE_RE = re.compile(
        IntentClassificationPolicy.dialogue_pattern,
        re.IGNORECASE,
    )
    INTERACTION_RE = re.compile(
        IntentClassificationPolicy.interaction_pattern,
        re.IGNORECASE,
    )
    MENU_SELECTION_RE = re.compile(IntentClassificationPolicy.menu_selection_pattern)

    COMPOUND_SPLIT_RE = re.compile(IntentClassificationPolicy.compound_split_pattern, re.IGNORECASE)

    def __init__(
        self,
        classification_policy: Optional[IntentClassificationPolicy] = None,
        menu_option_renderer: Optional[Any] = None,
        llm_refiner: Optional[Any] = None,
    ):
        self.classification_policy = classification_policy or IntentClassificationPolicy()
        self.menu_option_renderer = menu_option_renderer
        self.llm_refiner = llm_refiner
        self.movement_re = self.classification_policy.compile_pattern(
            self.classification_policy.movement_pattern
        )
        self.observation_re = self.classification_policy.compile_pattern(
            self.classification_policy.observation_pattern
        )
        self.guidance_re = self.classification_policy.compile_pattern(
            self.classification_policy.guidance_pattern
        )
        self.help_re = self.classification_policy.compile_pattern(
            self.classification_policy.help_pattern
        )
        self.status_re = self.classification_policy.compile_pattern(
            self.classification_policy.status_pattern
        )
        self.relationship_re = self.classification_policy.compile_pattern(
            self.classification_policy.relationship_pattern
        )
        self.character_create_re = self.classification_policy.compile_pattern(
            self.classification_policy.character_create_pattern
        )
        self.location_create_re = self.classification_policy.compile_pattern(
            self.classification_policy.location_create_pattern
        )
        self.dialogue_re = self.classification_policy.compile_pattern(
            self.classification_policy.dialogue_pattern
        )
        self.interaction_re = self.classification_policy.compile_pattern(
            self.classification_policy.interaction_pattern
        )
        self.menu_selection_re = self.classification_policy.compile_pattern(
            self.classification_policy.menu_selection_pattern
        )
        self.compound_split_re = self.classification_policy.compile_pattern(
            self.classification_policy.compound_split_pattern
        )
        self.deictic_location_words = set(self.classification_policy.deictic_location_words)
        self.movement_target_extract_re = self.classification_policy.compile_pattern(
            self.classification_policy.movement_target_extract_pattern
        )
        self.movement_target_prefix_re = self.classification_policy.compile_pattern(
            self.classification_policy.movement_target_prefix_pattern
        )
        self.movement_target_suffix_re = self.classification_policy.compile_pattern(
            self.classification_policy.movement_target_suffix_pattern
        )
        self.seek_character_prefix_re = self.classification_policy.compile_pattern(
            self.classification_policy.seek_character_prefix_pattern
        )
        self.character_creation_extract_re = self.classification_policy.compile_pattern(
            self.classification_policy.character_creation_extract_pattern
        )
        self.location_creation_extract_re = self.classification_policy.compile_pattern(
            self.classification_policy.location_creation_extract_pattern
        )
        self.character_creation_trailing_re = self.classification_policy.compile_pattern(
            self.classification_policy.character_creation_trailing_pattern
        )
        self.location_creation_trailing_re = self.classification_policy.compile_pattern(
            self.classification_policy.location_creation_trailing_pattern
        )
        self.creation_leading_modifier_re = self.classification_policy.compile_pattern(
            self.classification_policy.creation_leading_modifier_pattern
        )
        self.creation_suffix_re = self.classification_policy.compile_pattern(
            self.classification_policy.creation_suffix_pattern
        )
        self.interaction_target_extract_re = self.classification_policy.compile_pattern(
            self.classification_policy.interaction_target_extract_pattern
        )
        self.interaction_target_prefix_re = self.classification_policy.compile_pattern(
            self.classification_policy.interaction_target_prefix_pattern
        )
        self.numbered_option_re = self.classification_policy.compile_pattern(
            self.classification_policy.numbered_option_pattern
        )

    async def classify(
        self,
        input_text: str,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
    ) -> IntentClassification:
        classification = await self._classify_deterministic(
            input_text=input_text,
            session_id=session_id,
            player_id=player_id,
            world_service=world_service,
            character_service=character_service,
        )
        return await self.refine_with_llm(classification)

    async def refine_with_llm(self, classification: IntentClassification) -> IntentClassification:
        """Ask a cheap sub-model for a label when the regex classifier is not confident.

        The model can only pick from a closed set of existing intents, never invent one, so the
        structured game logic stays in charge of what the label means.
        """
        policy = self.classification_policy
        if not self.llm_refiner:
            return classification
        if classification.confidence >= policy.llm_refine_confidence_threshold:
            return classification

        nearby = ", ".join(
            str(entry.get("name") or entry.get("id") or "")
            for entry in (classification.metadata.get("nearby_characters") or [])
        ) or "-"
        labels = ", ".join(policy.llm_refinable_intent_types)
        prompt = policy.llm_refine_prompt(
            input_text=classification.input_text,
            nearby=nearby,
            labels=labels,
        )
        try:
            raw = await self.llm_refiner(
                prompt=prompt,
                system_prompt=policy.llm_refine_system_prompt,
                model_type=policy.llm_refine_model_type,
            )
        except Exception as error:
            logger.warning(f"LLM intent refinement failed, keeping regex classification: {error!r}")
            return classification

        label = self._match_refined_label(raw)
        if not label or label == classification.intent:
            return classification

        metadata = dict(classification.metadata)
        metadata[policy.llm_refine_metadata_key] = classification.intent
        metadata[policy.llm_refine_original_confidence_metadata_key] = classification.confidence
        return classification.model_copy(update={
            "intent": label,
            "confidence": policy.llm_refine_confidence,
            "contextual_hints": [*classification.contextual_hints, policy.llm_refine_reason],
            "metadata": metadata,
        })

    def _match_refined_label(self, raw: Any) -> Optional[str]:
        text = str(raw or "").strip().lower()
        if not text or text == self.classification_policy.llm_refine_none_label:
            return None
        for label in self.classification_policy.llm_refinable_intent_types:
            if label in text:
                return label
        return None

    async def _classify_deterministic(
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
                (
                    self.classification_policy.menu_resolved_confidence
                    if resolved_option
                    else self.classification_policy.menu_unresolved_confidence
                ),
                metadata,
                hints=["menu_selection"],
            )

        if self.help_re.search(normalized):
            return self._result(
                text,
                "system_query",
                "system_help",
                self.classification_policy.help_confidence,
                base_metadata,
                is_system_query=True,
            )

        if self.guidance_re.search(normalized):
            return self._result(
                text,
                "question",
                "guidance_request",
                self.classification_policy.guidance_confidence,
                base_metadata,
                hints=["guidance"],
            )

        if self.relationship_re.search(normalized):
            relationship_target = target_character or implicit_nearby_character
            return self._result(
                text,
                "question",
                "relationship_query",
                (
                    self.classification_policy.relationship_target_confidence
                    if target_character
                    else self.classification_policy.relationship_implicit_confidence
                ),
                base_metadata,
                target_character=relationship_target,
                hints=[
                    "relationship",
                    *([] if target_character or not relationship_target else ["implicit_nearby_target"]),
                    *(["ambiguous_character_target"] if not relationship_target else []),
                ],
            )

        if self.status_re.search(normalized):
            status_target = target_character or implicit_nearby_character
            return self._result(
                text,
                "question",
                "character_status",
                (
                    self.classification_policy.status_target_confidence
                    if target_character
                    else self.classification_policy.status_implicit_confidence
                ),
                base_metadata,
                target_character=status_target,
                hints=[
                    "character_status",
                    *([] if target_character or not status_target else ["implicit_nearby_target"]),
                    *(["ambiguous_character_target"] if not status_target else []),
                ],
            )

        # Addressing an NPC by name is speech, even when the sentence also contains a verb
        # that would otherwise read as interaction or movement ("伊恩，你拿走了钥匙吗？").
        direct_address_character = self._match_direct_address(
            text,
            [*nearby_characters, *session_characters],
        )
        if direct_address_character:
            return self._result(
                text,
                "speech",
                "dialogue",
                self.classification_policy.direct_address_confidence,
                base_metadata,
                target_character=direct_address_character,
                hints=["dialogue", "direct_address"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        # "去找<角色>" reads as movement, but the destination is a person: talk to them
        # instead of searching for a location literally named "找<角色>".
        seek_character = self._character_from_seek_target(
            target_location,
            [*nearby_characters, *session_characters],
        )
        if seek_character:
            return self._result(
                text,
                "speech",
                "dialogue",
                self.classification_policy.seek_character_confidence,
                base_metadata,
                target_character=seek_character,
                hints=["dialogue", "seek_character"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        primary_sub_action = sub_actions[0] if len(sub_actions) > 1 else None
        if primary_sub_action and primary_sub_action.intent == "movement":
            has_available_exit = len(known_locations) > 1
            return self._result(
                text,
                primary_sub_action.action_type,
                "movement",
                self.classification_policy.movement_confidence(
                    has_target=bool(target_location),
                    has_available_exit=has_available_exit,
                ),
                base_metadata,
                target_location=target_location,
                hints=[
                    "movement",
                    "compound_primary",
                    *(["needs_movement_target"] if not target_location else []),
                ],
                is_action_description=True,
                sub_actions=sub_actions,
            )

        if primary_sub_action and primary_sub_action.intent == "observation":
            return self._result(
                text,
                primary_sub_action.action_type,
                "observation",
                self.classification_policy.observation_confidence,
                base_metadata,
                hints=["observation", "compound_primary"],
                sub_actions=sub_actions,
            )

        if primary_sub_action and primary_sub_action.intent == "dialogue":
            dialogue_target = target_character or implicit_nearby_character
            return self._result(
                text,
                primary_sub_action.action_type,
                "dialogue",
                (
                    self.classification_policy.compound_dialogue_target_confidence
                    if target_character
                    else self.classification_policy.dialogue_confidence(
                        has_explicit_target=False,
                        has_implicit_target=bool(dialogue_target),
                    )
                ),
                base_metadata,
                target_character=dialogue_target,
                hints=[
                    "dialogue",
                    "compound_primary",
                    *([] if target_character or not dialogue_target else ["implicit_nearby_target"]),
                ],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if primary_sub_action and primary_sub_action.intent == "interaction":
            metadata = {
                **base_metadata,
                "interaction_target": self._extract_interaction_target(primary_sub_action.description) or self._extract_interaction_target(text),
            }
            return self._result(
                text,
                primary_sub_action.action_type,
                "interaction",
                self.classification_policy.interaction_confidence,
                metadata,
                hints=["physical_interaction", "compound_primary"],
                is_action_description=True,
                sub_actions=sub_actions,
            )

        if target_character and self.dialogue_re.search(normalized):
            return self._result(
                text,
                "speech",
                "dialogue",
                self.classification_policy.dialogue_target_confidence,
                base_metadata,
                target_character=target_character,
                hints=["dialogue", "target_character"],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if self.observation_re.search(normalized):
            return self._result(
                text,
                "question",
                "observation",
                self.classification_policy.observation_confidence,
                base_metadata,
                hints=["observation"],
            )

        if self.character_create_re.search(normalized):
            creation_target = self._extract_creation_target(text, "character")
            return self._result(
                text,
                "action",
                "character_creation",
                (
                    self.classification_policy.creation_with_target_confidence
                    if creation_target
                    else self.classification_policy.creation_without_target_confidence
                ),
                base_metadata,
                target_character=creation_target or target_character,
                hints=["dynamic_creation"],
                is_action_description=True,
            )

        if self.location_create_re.search(normalized):
            creation_target = self._extract_creation_target(text, "location")
            return self._result(
                text,
                "action",
                "location_creation",
                (
                    self.classification_policy.creation_with_target_confidence
                    if creation_target
                    else self.classification_policy.creation_without_target_confidence
                ),
                base_metadata,
                target_location=creation_target or target_location,
                hints=["dynamic_creation"],
                is_action_description=True,
            )

        if self.dialogue_re.search(normalized) or target_character:
            dialogue_target = target_character or implicit_nearby_character
            return self._result(
                text,
                "speech",
                "dialogue",
                self.classification_policy.dialogue_confidence(
                    has_explicit_target=bool(target_character),
                    has_implicit_target=bool(dialogue_target),
                ),
                base_metadata,
                target_character=dialogue_target,
                hints=[
                    "dialogue",
                    *([] if target_character or not dialogue_target else ["implicit_nearby_target"]),
                    *(["ambiguous_character_target"] if not dialogue_target else []),
                ],
                is_direct_speech=True,
                sub_actions=sub_actions,
            )

        if self.movement_re.search(normalized):
            has_available_exit = len(known_locations) > 1
            return self._result(
                text,
                "action",
                "movement",
                self.classification_policy.movement_confidence(
                    has_target=bool(target_location),
                    has_available_exit=has_available_exit,
                ),
                base_metadata,
                target_location=target_location,
                hints=[
                    "movement",
                    *(["needs_movement_target"] if not target_location else []),
                ],
                is_action_description=True,
            )

        if self.interaction_re.search(normalized):
            metadata = {
                **base_metadata,
                "interaction_target": self._extract_interaction_target(text),
            }
            return self._result(
                text,
                "action",
                "interaction",
                self.classification_policy.interaction_confidence,
                metadata,
                hints=["physical_interaction"],
                is_action_description=True,
            )

        if implicit_nearby_character and self._is_addressed_question(text):
            return self._result(
                text,
                "speech",
                "dialogue",
                self.classification_policy.addressed_question_confidence,
                base_metadata,
                target_character=implicit_nearby_character,
                hints=["dialogue", "addressed_question", "implicit_nearby_target"],
                is_direct_speech=True,
            )

        if "?" in text or "？" in text:
            return self._result(
                text,
                "question",
                "information_query",
                self.classification_policy.information_query_confidence,
                base_metadata,
                hints=["question"],
            )

        fallback_target = target_character or implicit_nearby_character
        return self._result(
            text,
            "speech",
            "dialogue",
            (
                self.classification_policy.fallback_dialogue_target_confidence
                if fallback_target
                else self.classification_policy.fallback_dialogue_unknown_confidence
            ),
            base_metadata,
            target_character=fallback_target,
            hints=[
                "fallback_dialogue",
                *([] if target_character or not fallback_target else ["implicit_nearby_target"]),
            ],
            is_direct_speech=True,
            sub_actions=sub_actions,
        )

    async def resolve_menu_selection(
        self,
        intent: IntentClassification,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
    ) -> IntentClassification:
        """Convert a numeric option selection into the actual playable intent."""
        resolved_input = intent.metadata.get("resolved_input")
        if intent.intent != "menu_selection" or not resolved_input:
            return intent

        selected_option = intent.metadata.get("selected_option")
        selection_number = intent.metadata.get("selection_number")
        resolved_intent = await self.classify(
            input_text=resolved_input,
            session_id=session_id,
            player_id=player_id,
            world_service=world_service,
            character_service=character_service,
        )
        resolved_intent.metadata.update({
            "original_input": intent.input_text,
            "resolved_from_menu_selection": True,
            "selection_number": selection_number,
            "selected_option": selected_option,
        })
        resolved_intent = self.apply_structured_menu_selection(resolved_intent, selected_option)
        resolved_intent.contextual_hints = list({
            *resolved_intent.contextual_hints,
            "menu_selection_resolved",
        })
        return resolved_intent

    def apply_structured_menu_selection(
        self,
        intent: IntentClassification,
        selected_option: Optional[Dict[str, Any]],
    ) -> IntentClassification:
        if not selected_option:
            return intent

        action = selected_option.get("action") or {}
        if selected_option.get("source") != "structured_followup" or not action:
            return intent

        action_type = action.get("type")
        if action_type == CONTINUE_SUB_ACTION and action.get("intent"):
            intent.intent = action.get("intent")
            intent.action_type = action.get("action_type") or intent.action_type
        elif action_type in INTENT_BY_FOLLOWUP_ACTION:
            intent.action_type, intent.intent = INTENT_BY_FOLLOWUP_ACTION[action_type]

        if action.get("target_location_id") or action.get("target_location_name"):
            intent.target_location = action.get("target_location_id") or action.get("target_location_name")
        if action.get("target_character_id") or action.get("target_character_name"):
            intent.target_character = action.get("target_character_id") or action.get("target_character_name")

        intent.confidence = max(intent.confidence, self.classification_policy.structured_menu_confidence)
        intent.contextual_hints = list({
            *intent.contextual_hints,
            "structured_menu_action",
        })
        intent.metadata["structured_menu_action"] = action
        return intent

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

    def _match_direct_address(self, text: str, characters: List[Any]) -> Optional[str]:
        """Resolve "<角色名>，你……" — addressing an NPC by name is talking to them.

        Only a name at the very start followed by an address separator counts, so a
        mid-sentence mention ("我攻击伊恩") is not mistaken for speech.
        """
        stripped = (text or "").strip()
        if not stripped:
            return None
        normalized = stripped.lower()
        best_id: Optional[str] = None
        best_length = 0
        for char in characters:
            char_id = getattr(char, "id", "") or ""
            name = getattr(char, "name", "") or ""
            for token in (name, char_id):
                token = (token or "").strip().lower()
                if not token or not normalized.startswith(token):
                    continue
                remainder = normalized[len(token):]
                if remainder and remainder[0] not in self.classification_policy.direct_address_separators:
                    continue
                # Longest matching name wins, so "伊恩·苔痕" beats a shorter "伊恩".
                if len(token) > best_length:
                    best_id, best_length = char_id, len(token)
        if best_id:
            return best_id
        return self._match_short_direct_address(normalized, characters)

    def _match_short_direct_address(self, normalized: str, characters: List[Any]) -> Optional[str]:
        """Resolve "伊恩，你……" — players address NPCs by a short form of their name.

        Only accepted when the leading segment prefixes exactly one known character, so an
        ambiguous nickname is left to the regular classification path.
        """
        separators = self.classification_policy.direct_address_separators
        cut = next(
            (index for index, char in enumerate(normalized) if char in separators),
            -1,
        )
        if cut < self.classification_policy.min_short_address_length:
            return None
        lead = normalized[:cut].strip()
        if not lead or len(lead) > self.classification_policy.max_short_address_length:
            return None

        matches = {
            getattr(char, "id", "")
            for char in characters
            if (getattr(char, "name", "") or "").strip().lower().startswith(lead)
            or (getattr(char, "id", "") or "").strip().lower().startswith(lead)
        }
        matches.discard("")
        return next(iter(matches)) if len(matches) == 1 else None

    def _character_from_seek_target(
        self,
        target_location: Optional[str],
        characters: List[Any],
    ) -> Optional[str]:
        """Resolve "去找<角色>" — a movement phrase whose target is a person, not a place."""
        if not target_location:
            return None
        candidate = self.seek_character_prefix_re.sub("", target_location.strip())
        if not candidate or candidate == target_location.strip():
            return None
        return self._match_character(candidate.lower(), characters)

    def _is_addressed_question(self, text: str) -> bool:
        normalized = text.lower()
        if not any(token in normalized for token in ("你", "您", "you")):
            return False
        return any(token in text for token in ("?", "？", "吗", "么"))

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
        match = self.movement_target_extract_re.search(text)
        if not match:
            return None

        candidate = match.group(1).strip()
        candidate = self._trim_compound_tail(candidate)
        candidate = self.movement_target_prefix_re.sub("", candidate)
        candidate = self.movement_target_suffix_re.sub("", candidate).strip()
        if candidate in self.deictic_location_words:
            return None
        if not candidate or len(candidate) > self.classification_policy.max_extracted_target_length:
            return None
        return candidate

    def _trim_compound_tail(self, candidate: str) -> str:
        parts = [
            part.strip()
            for part in self.compound_split_re.split(candidate)
            if part.strip() and not self.compound_split_re.fullmatch(part.strip())
        ]
        return parts[0] if parts else candidate.strip()

    def _extract_creation_target(self, text: str, creation_type: str) -> Optional[str]:
        if creation_type == "character":
            extract_re = self.character_creation_extract_re
            trailing_re = self.character_creation_trailing_re
        else:
            extract_re = self.location_creation_extract_re
            trailing_re = self.location_creation_trailing_re

        match = extract_re.search(text)
        if not match:
            return None

        candidate = match.group(1).strip()
        candidate = self.creation_leading_modifier_re.sub("", candidate)
        candidate = trailing_re.sub("", candidate).strip()
        candidate = self.creation_suffix_re.sub("", candidate).strip()

        if not candidate or len(candidate) > self.classification_policy.max_extracted_target_length:
            return None
        return candidate

    def _extract_interaction_target(self, text: str) -> Optional[str]:
        match = self.interaction_target_extract_re.search(text)
        if not match:
            return None

        candidate = self._trim_compound_tail(match.group(1).strip())
        candidate = self.interaction_target_prefix_re.sub("", candidate)
        candidate = candidate.strip(self.classification_policy.interaction_target_strip_chars)
        if not candidate or len(candidate) > self.classification_policy.max_extracted_target_length:
            return None
        return candidate

    def _split_compound_actions(self, text: str) -> List[SubAction]:
        parts = [
            part.strip()
            for part in self.compound_split_re.split(text)
            if part.strip() and not self.compound_split_re.fullmatch(part.strip())
        ]
        if len(parts) <= 1:
            return []

        actions = []
        for index, part in enumerate(parts[:self.classification_policy.compound_max_actions], start=1):
            normalized = part.lower()
            if self.movement_re.search(normalized):
                intent = "movement"
                action_type = "action"
                priority = 8
            elif self.observation_re.search(normalized):
                intent = "observation"
                action_type = "question"
                priority = 6
            elif self.dialogue_re.search(normalized):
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
        match = self.menu_selection_re.match(text)
        if not match:
            return None
        return int(match.group(1))

    def _extract_recent_menu_options(self, world_service: Any, session_id: str) -> List[Dict[str, Any]]:
        db = getattr(world_service, "db", None)
        if not db or not hasattr(db, "get_session_events"):
            return []
        try:
            events = db.get_session_events(
                session_id,
                limit=self.classification_policy.recent_menu_event_limit,
            )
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

        if self.menu_option_renderer is None:
            from app.services.reaction_renderer import ReactionRenderer
            self.menu_option_renderer = ReactionRenderer()

        options: List[Dict[str, Any]] = []
        for action in followup_actions[:self.classification_policy.structured_menu_option_limit]:
            if not isinstance(action, dict):
                continue
            text = self.menu_option_renderer.followup_text(action)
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
            match = self.numbered_option_re.match(stripped)
            if match:
                options.append({"number": int(match.group(1)), "text": match.group(2).strip()})
        return options

    def _resolve_menu_option(self, selection_number: int, options: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        for option in options:
            if option.get("number") == selection_number:
                return option
        return None
