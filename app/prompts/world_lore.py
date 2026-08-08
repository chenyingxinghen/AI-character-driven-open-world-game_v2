WORLD_HISTORIAN_SYSTEM_PROMPT = "你是一个专业的人类文明史研究学者。"

def get_world_lore_generation_prompt(options):
    return f"""为交互式RPG生成全面的世界设定。

世界名称：{options.world_name or '未知'}
世界描述：{options.world_description or '未指定'}
灵感来源：{options.inspiration or '通用奇幻'}
设定：{options.setting}
复杂度：{options.complexity}
语言：{options.locale}

请创作5种不同类型的世界观内容：
1. main_story：世界观的整体设定和当前状况。
2. history：重要的历史事件和时代背景。
3. legend：远古神话传说和民间故事。
4. culture：民俗传统、社会制度和宗教信仰。
5. geography：重要地域和标志性建筑。

只返回一个JSON对象，不要使用Markdown代码块或额外说明。对象必须包含上述各类别的键名。
每个条目都必须包含'title'（标题）和'content'（内容，100-200字）字段。
"""
