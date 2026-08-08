DIRECTOR_SYSTEM_PROMPT = "你是一个专业的故事导演。"
STORY_WRITER_SYSTEM_PROMPT = "你是一个资深的故事作家。"

def get_intervention_decision_prompt(context):
    recent_actions_text = '\n'.join('- ' + a for a in context.recent_actions[-5:]) if context.recent_actions else '- 无'
    recent_dialogue_text = '\n'.join('- ' + d for d in context.recent_dialogue[-3:]) if context.recent_dialogue else '- 无'
    
    return f"""你是一个AI驱动的叙事游戏的导演。
分析当前游戏状态并决定是否需要干预。

当前状态：
- 地点：{context.current_location}
- 紧张程度：{context.tension_level:.1f}/1.0
- 节奏：{context.pacing}

近期行动：
{recent_actions_text}

近期对话：
{recent_dialogue_text}

故事状态：
{context.story_state}

判断是否需要进行干预。可选的干预类型：
- "none"：不需要干预，故事情节发展正常
- "hint"：玩家可能遇到困难，提供巧妙的提示
- "event"：触发新事件来推动剧情发展
- "dialogue_guide"：引导NPC对话向特定方向发展
- "atmosphere"：调整环境氛围和情境

请按以下格式回复：
INTERVENE: yes/no
TYPE: [具体的干预类型]
CONTENT: [需要在叙事中加入的内容]
REASON: [进行此次干预的理由]"""

def get_story_outline_prompt(theme, setting, complexity):
    return f"""为交互式RPG游戏创建故事大纲。

主题：{theme}
设定：{setting}
复杂度：{complexity}

创作三幕式的故事架构：
1. 开场设置与人物介绍
2. 冲突加剧与发展
3. 高潮迭起与结局

每幕应包含：
- 幕次标题
- 内容概述
- 核心事件（每幕2-3个）
- 主要角色简介（如适用）

请保持足够的开放性，让玩家能够做出有意义的选择。
只返回一个JSON对象，不要使用Markdown代码块或额外说明。格式如下：
{{
  "title": "故事标题",
  "theme": "{theme}",
  "setting": "{setting}",
  "main_conflict": "核心冲突",
  "acts": [
    {{"number": 1, "title": "第一幕标题", "summary": "第一幕概述", "key_events": ["事件1", "事件2"]}}
  ],
  "key_characters": ["关键角色"],
  "story_beats": [
    {{"title": "剧情节拍标题", "description": "可在游戏中触发的剧情节拍", "beat_type": "minor", "completion_conditions": ["完成条件"]}}
  ],
  "current_act": 1
}}"""
