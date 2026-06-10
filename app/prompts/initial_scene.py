NARRATIVE_DESIGNER_SYSTEM_PROMPT = (
    "你是一个专业的叙事设计师和开放世界关卡设计师。"
    "你只输出可解析的JSON，不输出解释、Markdown或额外文本。"
)

from app.core.runtime_config import RuntimeConfig


def get_initial_scene_prompt(
    session_name: str,
    inspiration: str = "",
    setting: str = RuntimeConfig.defaults.default_setting,
):
    """生成初始场景的提示词"""
    inspiration_text = f"\n玩家灵感：{inspiration}" if inspiration else ""
    
    return f"""为一个交互式RPG生成可直接进入游玩的初始场景。

【资料】
世界名称：{session_name}
世界设定：{setting}{inspiration_text}

【设计目标】
1. 选择一个起始地点，描述要能支持“观察周围”。
2. 设计2个可立即交谈的初始NPC，每个NPC都要有身份、背景、外貌和可推动玩法的性格倾向。
3. 设计2-4个与起始地点直接相连的相邻地点，保证玩家开局可以移动。
4. 创作开场叙述和基础指引，指引必须给出可执行动作，例如观察、交谈、前往某地。

【输出要求】
- 只返回一个JSON对象。
- 不要使用注释、Markdown代码块、省略号或“类似地”等非JSON占位文本。
- 字段名必须完全遵照以下结构：
{{
    "location_name": "地点名称",
    "location_description": "起始地点的详细描述，包含可观察细节、氛围和至少一个可疑线索",
    "starter_locations": [
        {{
            "name": "相邻地点A",
            "description": "可立即探索的区域描述",
            "connections": ["相邻地点B"]
        }},
        {{
            "name": "相邻地点B",
            "description": "另一个可立即探索的区域描述",
            "connections": ["相邻地点A"]
        }}
    ],
    "characters": [
        {{
            "name": "角色姓名",
            "role": "角色身份",
            "background": "角色背景故事",
            "appearance": "外貌特征描述",
            "traits": {{"friendliness": 0.8, "wisdom": 0.6}},
            "goals": ["角色当前想完成的目标"]
        }},
        {{
            "name": "第二个角色姓名",
            "role": "第二个角色身份",
            "background": "第二个角色背景故事",
            "appearance": "第二个角色外貌特征",
            "traits": {{"caution": 0.7, "curiosity": 0.5}},
            "goals": ["第二个角色当前想完成的目标"]
        }}
    ],
    "narration": "欢迎玩家的叙述内容",
    "guidance": "给玩家的基础操作指导，包含2-3个可执行动作"
}}
"""
