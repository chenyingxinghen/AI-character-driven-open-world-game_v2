WORLD_BUILDER_SYSTEM_PROMPT = "你是一个世界构建AI。生成富有创意的地点描述。"

def get_location_generation_prompt(name, time_of_day, weather):
    return (
        f"请为名为'{name}'的地点创作一段描述文字。"
        f"当前时间：{time_of_day}，天气状况：{weather}。"
        "请营造出相应的氛围感，同时保持描述简洁明了（建议2-3句话）。"
    )
