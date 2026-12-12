import re
import traceback
from typing import AsyncGenerator

from agents import Runner, RunConfig

from infrastructure.logging.logger import logger
from multi_agent.orchestrator_agent import orchestrator_agent
from schemas.request import ChatMessageRequest
from schemas.response import ContentKind
from services.session_service import SessionService
from services.stream_response_service import process_stream_response
from utils.response_util import ResponseFactory

session_service = SessionService()
class MultiAgentService:
    @classmethod
    async def process_task(cls, request: ChatMessageRequest, flag: bool) -> AsyncGenerator:
        try:
            user_id = request.context.user_id
            session_id = request.context.session_id
            query = request.query

            chat_history = session_service.prepare_history(user_id, session_id,query)

            responses =  Runner.run_streamed(
                starting_agent=orchestrator_agent,
                input=chat_history,
                context=query,
                max_turns=5,
                run_config=RunConfig(tracing_disabled=True)
            )

            result = responses.final_output

            async for chunk in process_stream_response(responses):
                yield chunk

            format_agent_result = re.sub(r'\n+', '\n', result)

            chat_history.append({"role": "assistant", "content": format_agent_result})

            session_service.save_history(user_id, session_id, chat_history)

        except Exception as e:
            # 记录错误日志
            logger.error(f"AgentService.process_query执行出错: {str(e)}")
            logger.debug(f"异常详情: {traceback.format_exc()}")

            text = f"❌ 系统错误: {str(e)}"
            yield "data: " + ResponseFactory.build_text(
                text, ContentKind.PROCESS
            ).model_dump_json() + "\n\n"

            # 如果允许重试，则启动重试流程
            if flag:
                text = f"🔄 正在尝试自动重试..."
                yield "data: " + ResponseFactory.build_text(
                    text, ContentKind.PROCESS
                ).model_dump_json() + "\n\n"

                # 递归调用进行重试
                async for item in MultiAgentService.process_task(request, flag=False):
                    yield item



