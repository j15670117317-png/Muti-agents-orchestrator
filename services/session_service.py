from typing import Dict, Any, List

from infrastructure.logging.logger import logger
from repositories.session_repository import session_repository


class SessionService:

    def __init__(self):
        self._repo = session_repository

    def prepare_history(self, user_id: str, session_id: str, user_input: str, max_turn: int = 3) -> List[
        Dict[str, Any]]:

        sessions = self._repo.load_session(user_id,session_id)

        sessions.append({'role':'user','content':user_input})

        truncated_sessions = self._truncation_session(sessions,max_turn)

        return truncated_sessions

    def _truncation_session(self, sessions, max_turn):
        # 1. 获取系统角色的消息[无论如何都要留，通常来说就一条]
        system_msg = [msg for msg in sessions if msg.get('role') == 'system']

        # 2. 获取非系统角色的消息【user & assistant】
        no_system_msg = [msg for msg in sessions if msg.get('role') != 'system']

        msg_limit = max_turn * 2  # (3轮)

        # 3. 裁减非系统角色的消息列表
        truncate_msg = no_system_msg[-msg_limit:]

        # 4. 拼接上系统角色的消息
        final_msg = system_msg + truncate_msg

        # 5. 返回指定轮数的消息
        return final_msg
    def get_all_sessions_memory(self, user_id: str) -> List[Dict[str, Any]]:
        """获取并格式化用户的所有会话列表（用于前端侧边栏展示）。

        Args:
            user_id: 用户唯一标识。

        Returns:
            List[Dict]: 按创建时间倒序排列的会话列表。
            格式示例:
            [
                {
                    "session_id": "...",
                    "create_time": "...",
                    "memory": [...],
                    "total_messages": 5
                }, ...
            ]
        """
        # 1. 从 Repo 获取原始元数据
        # 类型提示: List[Tuple[session_id, create_time, data_or_error]]
        raw_sessions = self._repo.get_all_sessions_metadata(user_id)

        formatted_sessions = []

        for session_id, create_time, data_or_error in raw_sessions:
            session_item = {
                "session_id": session_id,
                "create_time": create_time,
            }

            # 2. 处理可能的读取错误 (隔离异常，防止一个文件损坏导致整个列表挂掉)
            if isinstance(data_or_error, Exception):
                logger.error(
                    "读取会话 %s 失败: %s", session_id, str(data_or_error)
                )
                session_item.update({
                    "memory": [],
                    "total_messages": 0,
                    "error": "无法读取会话数据",
                })
            else:
                # 3. 正常数据处理：过滤 System 消息，只展示用户可见内容
                memory = data_or_error
                user_visible_memory = [
                    msg for msg in memory if msg.get("role") != "system"
                ]
                session_item.update({
                    "memory": user_visible_memory,
                    "total_messages": len(user_visible_memory),
                })

            formatted_sessions.append(session_item)



        # 4. 排序：按时间倒序（最新的在最前）
        formatted_sessions.sort(
            key=lambda x: x.get("create_time") or "",
            reverse=True
        )

        return formatted_sessions

    def save_history(self, user_id: str, session_id: str, chat_history: List[Dict[str, Any]]):
        """
        保存历史会话
        调用的时机：调用完LLM（Agent）之后
        Args:
            user_id: 用户id
            session_id: 会话id
            chat_history: 要保存历史消息【角色：system/user/assistant】

        Returns:

        """
        # 1. 历史会话是否存在
        if chat_history is None:
            return


        try:
            self._repo.save_session(user_id, session_id, chat_history)

        except Exception as e:
            logger.error(f"保存用户 {user_id} 会话 {session_id} 文件失败:{str(e)}")
            return

session_service = SessionService()