"""
长期记忆：SQLite + ChromaDB
- SQLite: 存储结构化事实、跟进事项、共同经历
- ChromaDB: 存储聊天记录的向量嵌入，做语义检索
"""

import json
import sqlite3
from pathlib import Path
from datetime import datetime
from loguru import logger


class LongTermMemory:
    """长期记忆系统"""

    def __init__(self, db_path: str = "data/long_term.db",
                 vector_db_path: str = "data/vector_db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sqlite()

        # ChromaDB 懒加载（避免启动慢）
        self.vector_db_path = vector_db_path
        self._chroma = None

    def _init_sqlite(self):
        """初始化 SQLite 表"""
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                category TEXT NOT NULL,       -- 'important_fact', 'followup', 'shared_experience'
                content TEXT NOT NULL,
                due_date TEXT,                -- 跟进事项的日期
                status TEXT DEFAULT 'active', -- active / done / archived
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT DEFAULT (datetime('now', 'localtime'))
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS conversation_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL,           -- 'user' or 'assistant'
                content TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            )
        """)
        self.conn.commit()
        logger.info(f"SQLite 长期记忆数据库已就绪: {self.db_path}")

    # ---- 事实管理 ----

    def add_fact(self, user_id: str, category: str, content: str,
                 due_date: str = None):
        """添加一条事实"""
        self.conn.execute(
            "INSERT INTO facts (user_id, category, content, due_date) VALUES (?, ?, ?, ?)",
            (user_id, category, content, due_date)
        )
        self.conn.commit()
        logger.debug(f"已添加事实 [{category}]: {content[:50]}...")

    def get_facts(self, user_id: str, category: str = None,
                  status: str = 'active') -> list[dict]:
        """获取事实列表"""
        query = "SELECT * FROM facts WHERE user_id = ? AND status = ?"
        params = [user_id, status]
        if category:
            query += " AND category = ?"
            params.append(category)

        cursor = self.conn.execute(query, params)
        rows = cursor.fetchall()
        return [{
            "id": r[0], "user_id": r[1], "category": r[2],
            "content": r[3], "due_date": r[4], "status": r[5]
        } for r in rows]

    def update_fact_status(self, fact_id: int, status: str):
        """更新事实状态"""
        self.conn.execute(
            "UPDATE facts SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
            (status, fact_id)
        )
        self.conn.commit()

    def get_pending_followups(self, user_id: str) -> list[dict]:
        """获取待跟进事项"""
        return self.get_facts(user_id, category='followup', status='active')

    def get_important_facts(self, user_id: str) -> list[dict]:
        """获取重要事实"""
        return self.get_facts(user_id, category='important_fact')

    def get_shared_experiences(self, user_id: str) -> list[dict]:
        """获取共同经历"""
        return self.get_facts(user_id, category='shared_experience')

    # ---- 对话日志 ----

    def log_conversation(self, user_id: str, role: str, content: str):
        """记录对话到数据库"""
        self.conn.execute(
            "INSERT INTO conversation_log (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content)
        )
        self.conn.commit()

    def get_recent_conversations(self, user_id: str, limit: int = 50) -> list[dict]:
        """获取最近的对话记录"""
        cursor = self.conn.execute(
            "SELECT role, content, created_at FROM conversation_log "
            "WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        )
        return [{"role": r[0], "content": r[1], "time": r[2]}
                for r in reversed(cursor.fetchall())]

    # ---- 事实格式化（注入 Prompt） ----

    def to_context_string(self, user_id: str) -> str:
        """将记忆内容格式化为可注入 prompt 的字符串"""
        facts = self.get_important_facts(user_id)
        followups = self.get_pending_followups(user_id)
        experiences = self.get_shared_experiences(user_id)

        parts = []
        if facts:
            parts.append("【关于对方的重要信息】")
            for f in facts:
                parts.append(f"- {f['content']}")

        if followups:
            parts.append("\n【待跟进的话题】")
            for f in followups:
                due = f" (截止: {f['due_date']})" if f.get('due_date') else ''
                parts.append(f"- {f['content']}{due}")

        if experiences:
            parts.append("\n【你们的共同经历】")
            for f in experiences:
                parts.append(f"- {f['content']}")

        return "\n".join(parts) if parts else ""
