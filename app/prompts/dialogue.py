DIALOGUE_DIRECTOR_SYSTEM_PROMPT = "你是一个专业的叙事导演。"

def get_dialogue_guidance_prompt(character_name, current_location, target_outcome, recent_dialogue):
    recent_dialogue_text = recent_dialogue if recent_dialogue else "无"
    
    return f"""为{character_name}生成对话指导。

地点：{current_location}
目标结果：{target_outcome}
近期对话：{recent_dialogue_text}

为{character_name}提供对话指导，告诉他们应该说什么或如何行动来达成预期的结果。

只返回一个JSON对象，不要使用Markdown代码块或额外说明：
{{
    "guidance_type": "subtle_hint/direct_suggestion/warning/...",
    "content": "角色应当表达的具体内容",
    "suggested_tone": "温暖、谨慎、紧急等语气建议",
    "target_outcome": "{target_outcome}"
}}
"""
