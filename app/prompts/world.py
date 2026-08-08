WORLD_BUILDER_SYSTEM_PROMPT = "你是一个世界构建AI。生成富有创意且可解析的地点设定。"

def get_location_generation_prompt(name, time_of_day, weather):
    return (
        f"请为名为'{name}'的地点创作一个游戏地点设定。"
        f"当前时间：{time_of_day}，天气状况：{weather}。"
        "只返回一个JSON对象，不要使用Markdown代码块或额外说明。"
        "格式："
        '{"name":"地点名称","description":"2-3句话的地点描述","region":"区域或地貌","atmosphere":"氛围关键词","lighting":"光照描述"}'
    )
