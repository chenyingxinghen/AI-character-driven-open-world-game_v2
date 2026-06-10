SESSION_SUMMARY_SYSTEM_PROMPT = "你是一个专业的文学分析师和游戏大师。"
SESSION_RECAP_SYSTEM_PROMPT = "你是一个擅长创作引人入胜的故事回顾的AI助手。"


def get_session_summary_prompt(event_descriptions: list[str]) -> str:
    return f"""基于这些最近的游戏事件，提供一个深度的会话总结分析。
请包括：
1. 连贯的叙事总结（将事件连接成一个流畅的故事，关注主要情节发展和人物行动）。
2. 情感弧线分析（描述情感旅程，突出关键的情感时刻和语气的变化）。
3. 关键主题提取（找出3-5个最显著的主题）。

最近的事件：
{chr(10).join(event_descriptions)}
"""


def get_session_recap_prompt(event_texts: list[str], title_provided: str | None = None) -> str:
    title_instruction = (
        "一个引人入胜的标题（最多5个词）"
        if not title_provided
        else f"基于当前标题 '{title_provided}' 的内容总结"
    )
    return f"""基于以下最近的游戏事件，生成一个有趣的前情提要（Recap）：

{chr(10).join(event_texts)}

请提供：
1. {title_instruction}。
2. 一个简明扼要的总结（2-3句话），重点是最重要的发展。
3. 对主要角色的近期发展分析（每个角色的动机或变化）。
"""
