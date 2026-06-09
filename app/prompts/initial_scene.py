NARRATIVE_DESIGNER_SYSTEM_PROMPT = "你是一个专业的叙事设计师。"

def get_initial_scene_prompt(session_name: str, inspiration: str = "", setting: str = "fantasy"):
    """生成初始场景的提示词"""
    inspiration_text = f"\n玩家灵感：{inspiration}" if inspiration else ""
    
    return f"""。
资料：
世界名称：{session_name}
世界设定：{setting}{inspiration_text}

设计这个世界的初始化开场场景
你的任务包括：
1. 选择恰当的起始地点（包含地点名称和氛围描写）。
2. 设计2个引人入胜的初始NPC角色。
3. 创作生动的开场叙述来欢迎玩家的到来。
4. 为玩家刚开始的游戏旅程提供基础指引。

请完全遵照以下JSON格式返回结果：
{{
    "location_name": "地点名称",
    "location_description": "地点的详细描述",
    "characters": [
        {{
            "name": "角色姓名",
            "role": "角色身份",
            "background": "角色背景故事",
            "appearance": "外貌特征描述",
            "traits": {{"friendliness": 0.8, "wisdom": 0.6}}
        }},
        {{类似地，为第二个角色创建一个对象}}
    ],
    "narration": "欢迎玩家的叙述内容",
    "guidance": "给玩家的基础操作指导"
}}
"""

