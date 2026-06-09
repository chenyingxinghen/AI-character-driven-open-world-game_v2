import asyncio
import unittest
try:
    from  openai import AsyncOpenAI
    from pydantic import BaseModel,Field
    from pydantic_ai import Agent,RunContext
    from pydantic_ai.models.openai import OpenAIModel, OpenAIChatModel
    from pydantic_ai.providers.ollama import OllamaProvider
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional LLM test dependency missing: {exc.name}") from exc
from typing import Any

USERS = {
    "dalong":4
}

ollama_provider = OllamaProvider(base_url="http://localhost:11434/v1")

model = OpenAIChatModel(
    model_name="granite4:3b",
    provider=ollama_provider)

class UserResult(BaseModel):
    age: int = Field(description='年龄')


agent = Agent(
    model= model,
    )


@agent.system_prompt
async def add_customer_name(ctx: RunContext[Any]) -> str:
    customer_name =  ctx.deps["user_name"]
    print("from system_prompt",customer_name)
    return f"姓名是 {customer_name!r}"


@agent.tool
async def get_user_age(ctx: RunContext[Any]) -> int:
   """返回用户年龄 """
   user_age = USERS.get(ctx.deps["user_name"])
   print("from tools",user_age)
   return user_age

async def main():
    result = await agent.run('我的年龄是多少?', deps={"user_name": "dalong"})
    # The result will be validated with Pydantic to guarantee it is a `SupportResult`, since the agent is generic,
    # it'll also be typed as a `SupportResult` to aid with static type checking.
    print(result.output)

if __name__ == "__main__":
    asyncio.run(main())
