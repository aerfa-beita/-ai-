"""
上下文管理器
管理对话的滑动窗口和摘要压缩
"""

from collections import defaultdict
from loguru import logger


class ContextManager:
    """管理每个用户的对话上下文"""

    def __init__(self, max_history_turns: int = 30, summary_threshold: int = 50):
        """
        Args:
            max_history_turns: 保留最近N轮对话
            summary_threshold: 超过N轮时触发摘要压缩
        """
        self.max_history = max_history_turns
        self.summary_threshold = summary_threshold
        # {user_id: [{"role": "user"/"assistant", "content": "..."}]}
        self.conversations = defaultdict(list)
        # {user_id: "摘要文本"}
        self.summaries = defaultdict(str)

    def add_message(self, user_id: str, role: str, content: str):
        """添加一条消息到上下文"""
        self.conversations[user_id].append({
            "role": role,
            "content": content
        })

        # 超过阈值时触发摘要
        if len(self.conversations[user_id]) > self.summary_threshold * 2:
            self._compress(user_id)

    def get_context(self, user_id: str) -> list[dict]:
        """
        获取用于AI调用的完整上下文
        返回: [{"role": "...", "content": "..."}]
        """
        messages = []

        # 如果有摘要，放在最前面
        if self.summaries[user_id]:
            messages.append({
                "role": "system",
                "content": f"[之前的对话摘要]\n{self.summaries[user_id]}"
            })

        # 取最近N轮
        conv = self.conversations[user_id]
        recent = conv[-(self.max_history * 2):]  # *2 因为一轮=user+assistant
        messages.extend(recent)

        return messages

    def _compress(self, user_id: str):
        """
        压缩旧消息：保留最近 max_history 轮，之前的清空并生成摘要
        摘要由外部（DeepSeek）生成后通过 set_summary 设置
        """
        conv = self.conversations[user_id]
        if len(conv) <= self.max_history * 2:
            return

        # 标记需要摘要的部分
        old_messages = conv[:-(self.max_history * 2)]
        # 保留最近部分
        self.conversations[user_id] = conv[-(self.max_history * 2):]

        logger.info(f"用户 {user_id[:10]}... 上下文已压缩，"
                     f"{len(old_messages)} 条旧消息 -> 待摘要")

    def get_old_messages_for_summary(self, user_id: str) -> list[dict]:
        """获取需要被摘要的旧消息（供外部AI生成摘要）"""
        conv = self.conversations[user_id]
        if len(conv) <= self.max_history * 2:
            return []
        return list(conv[:-(self.max_history * 2)])

    def set_summary(self, user_id: str, summary: str):
        """设置对话摘要"""
        self.summaries[user_id] = summary
        logger.info(f"用户 {user_id[:10]}... 摘要已更新")

    def clear(self, user_id: str):
        """清除某个用户的上下文"""
        self.conversations.pop(user_id, None)
        self.summaries.pop(user_id, None)

    def get_message_count(self, user_id: str) -> int:
        """获取某用户的消息总数"""
        return len(self.conversations[user_id])
