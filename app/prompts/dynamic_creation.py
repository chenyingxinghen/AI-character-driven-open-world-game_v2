DYNAMIC_CREATOR_SYSTEM_PROMPT = "你是一个专业的角色和世界构建AI，擅长创造生动有趣的NPC角色和地点。"

def get_character_generation_prompt(name: str, archetype: str, location: str, context: str = "", existing_characters: list = None) -> str:
    """生成角色创建的提示词，要求Agent根据上下文推断角色与玩家的关系"""
    context_text = f"\n背景情境（包含玩家行为/需求）：{context}" if context else ""
    existing_chars_text = f"\n当前地点可见角色：{', '.join(existing_characters)}" if existing_characters else ""
    
    return f"""请为游戏创建一个新的NPC角色。
你需要根据提供的“背景情境”深入分析玩家的行为或需求，从而推断出该NPC应当以何种身份出现，以及他/她与玩家的初始关系应当是如何的。

角色名称：{name}
角色原型：{archetype}
所在地点：{location}{context_text}{existing_chars_text}

请提供以下必要信息：

1. 外观描述 (appearance)：角色的外貌特征
2. 背景故事 (background)：角色的来历和背景
3. 核心性格 (core_traits)：2-3个关键性格特点
4. 社交倾向 (social_tendency)：与他人互动的基本方式
5. 玩家关系推断 (player_relationship)：
   - 身份 (identity)：该NPC目前的身份/角色（例如：路过的商人、受雇的保镖、潜伏的刺客等）
   - 初始态度 (initial_attitude)：对玩家的初始好感度（0.0-1.0）和信任度（0.0-1.0）
   - 关系描述 (description)：简洁描述为何会形成这种关系（基于玩家的行为或情境）

请以简洁的JSON格式返回：
{{
    "appearance": "角色的外貌描述",
    "background": "角色的背景故事",
    "core_traits": ["性格特点1", "性格特点2"],
    "social_tendency": "社交倾向描述",
    "player_relationship": {{
        "identity": "推断出的身份",
        "trust": 0.5,
        "affection": 0.5,
        "description": "关系形成的逻辑描述"
    }}
}}

要求：
- 关系推断必须逻辑严密，紧贴玩家提供的背景情境。
- 身份应当让角色在这个世界中显得真实且有目的性。
- 描述要生动具体，避免平凡。
"""
