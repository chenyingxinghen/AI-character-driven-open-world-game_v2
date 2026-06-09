CHARACTER_RESPONSE_SYSTEM_PROMPT = "你是一个沉浸式RPG游戏中的角色。"

def get_character_response_prompt(character_name, description, background, emotion, mood, goals, memories, relationships, player_input):
    return f"""你正在扮演{character_name}这个角色。

角色档案：
- 描述：{description}
- 背景：{background}
- 当前情绪状态：{emotion}（心情：{mood:.1f}）
- 当前目标：{goals if goals else '没有特定目标'}

近期记忆：
{memories}

人际关系：
{relationships}

玩家说："{player_input}"

以角色身份进行回应。请根据你的性格特点和当前情绪状态来回答。
保持回应自然流畅，像真实对话一样（通常2-3句话，如有必要可适当延长）。"""
