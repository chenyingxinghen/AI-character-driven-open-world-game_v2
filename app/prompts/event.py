EVENT_GENERATOR_SYSTEM_PROMPT = "你是一个富有创意的世界事件生成专家。"

def get_event_generation_prompt(event_type, location, context, target_outcome=None):
    target_outcome_text = f"目标结果：{target_outcome}" if target_outcome else ""
    
    return f"""生成一个'{event_type}'类型的事件。

地点：{location}
情况：{context}
{target_outcome_text}

创作一个生动有趣、沉浸感强且符合世界观设定的事件。

只返回一个JSON对象，不要使用Markdown代码块或额外说明：
{{
    "title": "事件的标题名称",
    "description": "对事件发生情况的生动描述",
    "immediate_effects": ["即时效果1", "即时效果2"],
    "involved_characters": ["涉及的角色名1", "涉及的角色名2"],
    "player_choices": ["玩家可选行动1", "玩家可选行动2"]
}}
"""
