"""
短期记忆：内存中的对话缓存
"""

from loguru import logger


class ShortTermMemory:
    """短期记忆，存储每个用户的最近对话"""

    def __init__(self, max_turns: int = 30):
        self.max_turns = max_turns
        # {user_id: [{"role": "user"/"assistant", "content": "...", "time": "..."}]}
        self._store = {}

    def add(self, user_id: str, role: str, content: str, timestamp: str = None):
        """添加一条消息"""
        if user_id not in self._store:
            self._store[user_id] = []

        from datetime import datetime
        self._store[user_id].append({
            "role": role,
            "content": content,
            "time": timestamp or datetime.now().isoformat(),
        })

        # 保持窗口大小
        max_messages = self.max_turns * 2  # 一轮 = user + assistant
        if len(self._store[user_id]) > max_messages:
            self._store[user_id] = self._store[user_id][-max_messages:]

    def get_recent(self, user_id: str, n_turns: int = None) -> list[dict]:
        """获取最近的对话"""
        if user_id not in self._store:
            return []

        turns = n_turns or self.max_turns
        messages = self._store[user_id][-(turns * 2):]
        return [{"role": m["role"], "content": m["content"]} for m in messages]

    def get_last_message_time(self, user_id: str) -> str:
        """获取最后一次消息的时间"""
        if user_id not in self._store or not self._store[user_id]:
            return None
        return self._store[user_id][-1]["time"]

    def clear(self, user_id: str):
        """清除某用户的记忆"""
        self._store.pop(user_id, None)

    def get_all_user_ids(self) -> list:
        """获取所有活跃用户ID"""
        return list(self._store.keys())
