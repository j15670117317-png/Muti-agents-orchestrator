import asyncio
import httpx
from typing import Dict
from agents import function_tool
from aiohttp.abc import HTTPException

from infrastructure.logging.logger import logger
from config.settings import settings


@function_tool
async def query_knowledge(question: str) -> Dict:
    try:
        async with httpx.AsyncClient() as client:
            responses = await client.post(
                url=f"{settings.KNOWLEDGE_BASE_URL}/query",
                json={
                    'question': question,
                },
                timeout=180
            )

            responses.raise_for_status()

            return responses.json()
    except httpx.HTTPError as e:
        logger.error(f"请求知识库服务错误，错误信息为：{e}")
        return {"error": f"知识库服务调用失败：{e}"}

async def main():
    result = await query_knowledge(question="电脑不能开机怎么解决?")
    print(result)

if __name__ == "__main__":
    asyncio.run(main())