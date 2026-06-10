from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from loguru import logger
from pydantic_ai import Agent

from ..models.character import (
    Character, 
    CharacterArchetype,
    EmotionalState,
    CharacterState,
    CharacterMemory,
    MemoryType
)
from ..services.memory import MemoryService
from ..services.database import DatabaseService
from ..services.llm import LLMService
from ..services.dialogue_guidance import DialogueGuidanceService, DialogueGuidance, GuidanceType
from ..core.runtime_config import RuntimeConfig


class CharacterService:
    """Enhanced Character Service with emotional state and memory management."""
    
    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        memory_service: Optional[MemoryService] = None,
        dialogue_guidance_service: Optional[DialogueGuidanceService] = None,
        world_service: Optional[object] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.memory_service = memory_service or MemoryService()
        self.dialogue_guidance_service = dialogue_guidance_service or DialogueGuidanceService()
        self.world_service = world_service
        self.archetypes: Dict[str, CharacterArchetype] = {}
        self._initialize_archetypes()

    def configure_dependencies(self, world_service: Optional[object] = None) -> "CharacterService":
        if world_service is not None:
            self.world_service = world_service
        return self
        
    def _initialize_archetypes(self):
        """Initialize character archetypes from V1."""
        self.archetypes["wise_elder"] = CharacterArchetype(
            id="wise_elder",
            name="Wise Elder",
            description="An older, wise character who serves as a keeper of knowledge",
            common_traits=["wise", "patient", "knowledgeable"],
            occupations=["librarian", "scholar", "teacher"],
            motivations=["preserve_knowledge", "guide_others"],
            speech_patterns={
                "formality": [70, 90],
                "common_phrases": ["as I recall", "in my experience"]
            }
        )
        self.archetypes["brave_warrior"] = CharacterArchetype(
            id="brave_warrior",
            name="Brave Warrior",
            description="A bold warrior who protects the town",
            common_traits=["brave", "loyal", "strong"],
            occupations=["guard", "soldier"],
            motivations=["protect_town", "uphold_justice"],
            speech_patterns={
                "formality": [30, 50],
                "common_phrases": ["leave it to me", "for the town"]
            }
        )
        self.archetypes["mysterious_stranger"] = CharacterArchetype(
            id="mysterious_stranger",
            name="Mysterious Stranger",
            description="A enigmatic figure with hidden motives",
            common_traits=["secretive", "observant", "cunning"],
            occupations=["traveler", "merchant", "spy"],
            motivations=["gather_information", "personal_agenda"],
            speech_patterns={
                "formality": [40, 60],
                "common_phrases": ["interesting...", "perhaps"]
            }
        )

    def create_character(
        self, 
        name: str, 
        archetype_id: str = "wise_elder",
        session_id: str = "default",
        initial_location_id: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> Character:
        """Create a new character with emotional state initialized."""
        archetype = self.archetypes.get(archetype_id, self.archetypes["wise_elder"])
        char_id = name.lower().replace(" ", "_")
        
        # Save character base
        char_db = self.db.save_character(
            session_id=session_id,
            character_id=char_id,
            name=name,
            archetype_id=archetype_id,
            description=archetype.description,
            background=f"Based on {archetype.name} archetype.",
            current_location_id=initial_location_id,
            metadata=metadata
        )
        
        # Initialize and save character state
        initial_emotions = EmotionalState()
        self.db.save_character_state(
            character_id=char_id,
            session_id=session_id,
            emotional_state=initial_emotions.dict(),
            current_goals=archetype.motivations[:2] if archetype.motivations else []
        )
        
        logger.info(f"Created character: {name} ({archetype_id})")
        
        return Character(
            id=char_db.id,
            name=char_db.name,
            description=char_db.description,
            background=char_db.background or "",
            char_metadata=char_db.char_metadata or {}
        )

    def get_character(self, char_id: str, session_id: Optional[str] = None) -> Optional[Character]:
        char_db = (
            self.db.get_character_by_id_for_session(char_id, session_id)
            if session_id
            else self.db.get_character_by_id(char_id)
        )
        if not char_db:
            return None
        return Character(
            id=char_db.id,
            name=char_db.name,
            description=char_db.description,
            background=char_db.background or "",
            current_location_id=char_db.current_location_id,
            char_metadata=char_db.char_metadata or {}
        )
    
    def get_character_state(self, char_id: str, session_id: str) -> Optional[CharacterState]:
        state_db = self.db.get_character_state(char_id, session_id)
        if not state_db:
            return None
            
        # Reconstruct EmotionalState
        emotions = EmotionalState(
            happiness=state_db.happiness,
            sadness=state_db.sadness,
            anger=state_db.anger,
            fear=state_db.fear,
            surprise=state_db.surprise,
            disgust=state_db.disgust,
            trust=state_db.trust,
            anticipation=state_db.anticipation,
            overall_mood=state_db.overall_mood,
            emotional_stability=state_db.emotional_stability
        )
        
        return CharacterState(
            character_id=char_id,
            emotional_state=emotions,
            current_goals=state_db.current_goals,
            last_action=state_db.last_action,
            last_spoken=state_db.last_spoken
        )
    
    def get_nearby_characters(self, location_id: str, session_id: str) -> List[Character]:
        """Get characters in a specific location."""
        # This requires filtering by session AND location.
        # DB service method get_session_characters filters by session.
        # We can then filter by location in memory (efficient enough for <100 chars).
        all_chars = self.db.get_session_characters(session_id)
        nearby = [
            Character(
                id=c.id,
                name=c.name,
                description=c.description,
                background=c.background or "",
                current_location_id=c.current_location_id
            )
            for c in all_chars
            if c.current_location_id == location_id
        ]
        return nearby
    
    async def generate_character(
        self,
        name: str,
        archetype: str = "villager",
        session_id: str = "default",
        player_id: str = RuntimeConfig.defaults.default_user_id,
        location_id: Optional[str] = None,
        context: str = "",
        establish_relationships: bool = True
    ) -> Optional[Character]:
        """动态生成新角色，并推断与玩家的关系"""
        logger.info(f"Generating dynamic character with player focus: {name} ({archetype})")
        
        try:
            from app.prompts import DYNAMIC_CREATOR_SYSTEM_PROMPT, get_character_generation_prompt
            
            # 如果没有指定位置，尝试获取当前位置
            if not location_id:
                location_id = await self._resolve_generation_location_id(session_id)
            
            # 获取附近角色名称（仅作为生成上下文，不建立固定关系）
            nearby_chars = self.get_nearby_characters(location_id, session_id)
            existing_names = [c.name for c in nearby_chars]
            
            # 生成提示词 (包含玩家需求/行为 context)
            prompt = get_character_generation_prompt(name, archetype, location_id, context, existing_names)
            
            # 调用LLM生成角色
            model = LLMService.get_model(model_type="main")
            agent = Agent(model, system_prompt=DYNAMIC_CREATOR_SYSTEM_PROMPT)
            result = await agent.run(prompt)
            
            # Clean response to remove thinking blocks
            cleaned_output = LLMService.clean_response(result.output)
            
            # 解析JSON响应
            char_data = self._parse_character_response(cleaned_output)
            if not char_data:
                logger.error("Failed to parse character generation response")
                return None
            
            # 创建角色ID
            char_id = name.lower().replace(" ", "_").replace("-", "_")
            
            # 准备元数据 (存储完整推断信息)
            char_metadata = {
                "social_tendency": char_data.get("social_tendency", ""),
                "core_traits": char_data.get("core_traits", []),
                "appearance": char_data.get("appearance", ""),
                "identity": char_data.get("player_relationship", {}).get("identity", archetype),
                "generated_at": datetime.now(timezone.utc).isoformat()
            }
            
            # 合并核心性格和身份到描述中
            personality_desc = ""
            if "core_traits" in char_data:
                traits = char_data["core_traits"]
                if isinstance(traits, list) and traits:
                    personality_desc = f"核心性格：{', '.join(traits[:3])}。"
            
            identity = char_metadata["identity"]
            full_description = f"身份：{identity}。{char_data.get('appearance', '神秘的陌生人')} {personality_desc}".strip()
            
            # 保存角色到数据库
            char_db = self.db.save_character(
                session_id=session_id,
                character_id=char_id,
                name=name,
                archetype_id=archetype,
                description=full_description,
                background=char_data.get("background", "来历不明的人物"),
                current_location_id=location_id,
                metadata=char_metadata
            )
            
            # 处理玩家关系
            rel_data = char_data.get("player_relationship", {})
            if establish_relationships and rel_data:
                trust = rel_data.get("trust", 0.5)
                affection = rel_data.get("affection", 0.5)
                rel_desc = rel_data.get("description", "由于情境产生的初步交集。")
                
                # 保存双向关系 (NPC <-> Player)
                self.db.save_relationship(
                    source_character_id=char_id,
                    target_character_id=player_id,
                    session_id=session_id,
                    trust=trust,
                    familiarity=0.2, # 初始熟悉度
                    affection=affection,
                    respect=0.5,
                    relationship_type="acquaintance", # 类型由维度决定，此处可设为初始值
                    interaction_count=1,
                    shared_experiences=[rel_desc]
                )
                
                self.db.save_relationship(
                    source_character_id=player_id,
                    target_character_id=char_id,
                    session_id=session_id,
                    trust=trust,
                    familiarity=0.2,
                    affection=affection,
                    respect=0.5,
                    relationship_type="acquaintance",
                    interaction_count=1,
                    shared_experiences=[f"初次遇见{name}：{rel_desc}"]
                )
                logger.info(f"Established inferred player relationship for {name}")
            
            # 初始化角色状态
            initial_emotions = EmotionalState(
                trust=rel_data.get("trust", 0.5),
                happiness=rel_data.get("affection", 0.5)
            )
            self.db.save_character_state(
                character_id=char_id,
                session_id=session_id,
                emotional_state=initial_emotions.dict(),
                current_goals=char_data.get("core_traits", [])[:2],
                last_action=f"刚出现在{location_id}",
                last_spoken="你好。"
            )
            
            logger.info(f"Successfully created character: {name} (ID: {char_id})")
            
            return Character(
                id=char_db.id,
                name=char_db.name,
                description=char_db.description,
                background=char_db.background or "",
                current_location_id=char_db.current_location_id,
                char_metadata=char_db.char_metadata or {}
            )
            
        except Exception as e:
            logger.error(f"Failed to generate character {name}: {e}")
            # 创建备用角色
            fallback_char = self.create_character(
                name=name,
                archetype_id=archetype,
                session_id=session_id,
                initial_location_id=location_id
            )
            logger.info(f"Created fallback character: {name}")
            return fallback_char
    
    def _parse_character_response(self, response: str) -> Optional[Dict]:
        """解析LLM生成的角色数据"""
        try:
            import json
            import re
            # 尝试提取JSON部分
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group(0))
                
                # 兼容性处理：如果 LLM 返回的是 relationships 而不是 potential_relationships
                if 'relationships' in data and 'potential_relationships' not in data:
                    data['potential_relationships'] = data['relationships']
                
                return data
            
            # 如果没有找到JSON，尝试基本解析
            lines = response.strip().split('\n')
            data = {}
            
            for line in lines:
                line = line.strip()
                if ':' in line and not line.startswith('-'):
                    key, value = line.split(':', 1)
                    key = key.strip().lower().replace(' ', '_')
                    value = value.strip()
                    if key in ['appearance', 'background', 'current_situation']:
                        data[key] = value
                
            # 确保必要字段存在
            if 'appearance' not in data:
                data['appearance'] = "神秘的陌生人"
            if 'background' not in data:
                data['background'] = "来历不明的人物"
            if 'core_traits' not in data:
                data['core_traits'] = ["神秘", "谨慎"]
            if 'social_tendency' not in data:
                data['social_tendency'] = "保持距离"
            if 'player_relationship' not in data:
                data['player_relationship'] = {
                    "identity": "陌生人",
                    "trust": 0.5,
                    "affection": 0.5,
                    "description": "初次见面。"
                }
                
            return data
            
        except Exception as e:
            logger.error(f"Error parsing character response: {e}")
            return None

    async def _resolve_generation_location_id(self, session_id: str) -> str:
        fallback_location = RuntimeConfig.get_fallback_location_id()
        if not self.world_service:
            logger.warning(
                f"World service unavailable while generating character; defaulting to {fallback_location}"
            )
            return fallback_location

        try:
            current_loc = await self.world_service.get_current_location(session_id)
            return current_loc.id if current_loc else fallback_location
        except Exception as e:
            logger.warning(
                f"Could not get current location, defaulting to {fallback_location}: {e}"
            )
            return fallback_location
    
    
    async def generate_character_response(
        self,
        character_id: str,
        player_input: str,
        session_id: str,
        context: Optional[Dict] = None,
        persist_effects: bool = True,
    ) -> str:
        """Generate a response from a character with Full Info and Memory."""
        character = self.get_character(character_id, session_id=session_id)
        state = self.get_character_state(character_id, session_id)
        
        if not character:
            return f"[Character {character_id} not found]"
        
        if not state:
            state = CharacterState(character_id=character_id)
            if persist_effects:
                self.db.save_character_state(
                    character_id=character_id,
                    session_id=session_id,
                    emotional_state=state.emotional_state.dict(),
                    current_goals=[]
                )
        
        # 构建更完整的角色描述 (结合元数据)
        meta = character.char_metadata or {}
        extended_desc = character.description
        if meta.get("social_tendency"):
            extended_desc += f"\n社交倾向：{meta['social_tendency']}"
        if meta.get("identity"):
            extended_desc += f"\n当前身份：{meta['identity']}"
        
        # 获取相关记忆
        dialogue_context_text = ""
        recent_dialogue = []
        session_summary = None
        latest_recap = None
        if context:
            dialogue_context_text = context.get("dialogue_context_text", "") or ""
            recent_dialogue = context.get("recent_dialogue") or []
            session_summary = context.get("session_summary")
            latest_recap = context.get("latest_recap")

        memory_query = "\n".join(
            part for part in [
                player_input.strip(),
                dialogue_context_text.strip(),
            ] if part
        )
        memories = self.memory_service.build_memory_context(
            character_id,
            session_id,
            memory_query,
        )
        relationships = self.memory_service.format_relationships_for_prompt(character_id, session_id)
        emotion = state.emotional_state.get_dominant_emotion()
        
        # 构建角色提示词
        from app.prompts import CHARACTER_RESPONSE_SYSTEM_PROMPT, get_character_response_prompt
        prompt = get_character_response_prompt(
            character_name=character.name,
            description=extended_desc,
            background=character.background,
            emotion=emotion,
            mood=state.emotional_state.overall_mood,
            goals=', '.join(state.current_goals) if state.current_goals else None,
            memories=memories,
            relationships=relationships,
            player_input=player_input,
            recent_dialogue=recent_dialogue,
            session_summary=session_summary,
            latest_recap=latest_recap,
            last_spoken=state.last_spoken,
        )

        try:
            model = LLMService.get_model(model_type="main")
            system_prompt = CHARACTER_RESPONSE_SYSTEM_PROMPT
            guidance = self._extract_dialogue_guidance(context)
            if guidance:
                system_prompt = self.dialogue_guidance_service.apply_guidance_to_prompt(
                    system_prompt,
                    guidance
                )

            agent = Agent(model, system_prompt=system_prompt)
            result = await agent.run(prompt)
            response = LLMService.clean_response(result.output)
            
            if persist_effects:
                # 存储为记忆
                self.memory_service.store_memory(
                    character_id=character_id,
                    session_id=session_id,
                    content=f"玩家说: {player_input}。我回答了: {response}",
                    memory_type=MemoryType.EPISODIC,
                    importance=0.4,
                    tags=["conversation", "player"]
                )

                # 更新状态
                state.last_spoken = response
                self.db.save_character_state(
                    character_id=character_id,
                    session_id=session_id,
                    emotional_state=state.emotional_state.dict(),
                    current_goals=state.current_goals,
                    last_spoken=response
                )
            
            return response
            
        except Exception as e:
            logger.error(f"Failed to generate character response: {e}")
            return self._get_fallback_response(character, state)

    def _extract_dialogue_guidance(self, context: Optional[Dict]) -> Optional[DialogueGuidance]:
        """Turn director guidance payload into a concrete dialogue guidance object."""
        if not context:
            return None

        director_guidance = context.get("director_guidance")
        if not director_guidance:
            return None

        guidance_type = director_guidance.get("guidance_type", GuidanceType.SUBTLE_HINT.value)
        if guidance_type not in {item.value for item in GuidanceType}:
            guidance_type = GuidanceType.SUBTLE_HINT.value

        return DialogueGuidance(
            guidance_type=GuidanceType(guidance_type),
            content=director_guidance.get("content", ""),
            suggested_tone=director_guidance.get("suggested_tone", "neutral"),
            target_outcome=director_guidance.get("target_outcome", "maintain story flow")
        )
    
    def _get_fallback_response(self, character: Character, state: CharacterState) -> str:
        """Generate a simple fallback response."""
        emotion = state.emotional_state.get_dominant_emotion()
        responses = {
            "happiness": f"{character.name} smiles warmly. 'That's interesting!'",
            "sadness": f"{character.name} sighs softly. 'I see...'",
            "anger": f"{character.name} frowns. 'Hmm.'",
            "fear": f"{character.name} looks around nervously. 'Oh, um...'",
            "trust": f"{character.name} nods thoughtfully. 'I understand.'",
        }
        return responses.get(emotion, f"{character.name} considers your words.")
    
    def update_emotional_state(
        self,
        character_id: str,
        session_id: str,
        emotion_changes: Dict[str, float]
    ) -> Optional[EmotionalState]:
        """Update a character's emotional state."""
        state = self.get_character_state(character_id, session_id)
        if not state:
            return None
        
        current = state.emotional_state
        for emotion, delta in emotion_changes.items():
            if hasattr(current, emotion):
                current_val = getattr(current, emotion)
                new_val = max(0.0, min(1.0, current_val + delta))
                setattr(current, emotion, new_val)
        
        # Update overall mood
        positive = current.happiness + current.trust + current.anticipation
        negative = current.sadness + current.anger + current.fear + current.disgust
        current.overall_mood = positive / (positive + negative + 0.01)
        
        # Save to DB
        self.db.save_character_state(
            character_id=character_id,
            session_id=session_id,
            emotional_state=current.dict(),
            current_goals=state.current_goals,
            last_action=state.last_action,
            last_spoken=state.last_spoken
        )
        
        return current
    
    def process_interaction(
        self,
        source_id: str,
        target_id: str,
        session_id: str,
        positive: bool,
        description: str
    ) -> None:
        """Process an interaction between two characters."""
        # Update relationship
        self.memory_service.update_relationship(
            source_character_id=source_id,
            target_character_id=target_id,
            session_id=session_id,
            positive=positive,
            experience=description
        )
        
        # Store memory for both characters
        self.memory_service.store_memory(
            character_id=source_id,
            session_id=session_id,
            content=description,
            memory_type=MemoryType.RELATIONSHIP,
            related_character_ids=[target_id],
            emotional_intensity=0.5 if positive else 0.6
        )
        
        # Update emotions based on interaction
        emotion_change = 0.1 if positive else -0.1
        self.update_emotional_state(
            character_id=source_id,
            session_id=session_id,
            emotion_changes={
                "happiness": emotion_change if positive else 0,
                "trust": emotion_change * 0.5,
                "anger": 0 if positive else abs(emotion_change) * 0.3
            }
        )
