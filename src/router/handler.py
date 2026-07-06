"""
消息路由与意图分类
- 彩蛋优先（easter_eggs.yaml 中的触发词 → 预设回复）
- 其他消息走 AI 生成管线
"""

import random
import re
from pathlib import Path

import yaml
from loguru import logger


class MessageHandler:
    """
    消息处理器
    处理管线: 彩蛋匹配 → 意图分类 → AI生成 → 后处理 → 记忆更新
    """

    def __init__(self, deepseek_client, prompt_builder,
                 context_manager, long_term_memory, message_sender):
        self.deepseek = deepseek_client
        self.prompt_builder = prompt_builder
        self.context_mgr = context_manager
        self.long_term_memory = long_term_memory
        self.sender = message_sender

        # 加载彩蛋配置
        self.easter_eggs = self._load_easter_eggs()

        # AI 参数
        self.model = "deepseek-chat"
        self.temperature = 0.8
        self.max_tokens = 100  # 用户平均10字/条，设小一点

    def _load_easter_eggs(self) -> list[dict]:
        """加载彩蛋配置"""
        egg_path = Path(__file__).parent.parent.parent / "easter_eggs.yaml"
        if not egg_path.exists():
            logger.warning(f"彩蛋文件不存在: {egg_path}")
            return []

        try:
            with open(egg_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f)
            eggs = config.get("easter_eggs", [])
            logger.info(f"已加载 {len(eggs)} 个彩蛋")
            return eggs
        except Exception as e:
            logger.error(f"加载彩蛋失败: {e}")
            return []

    def handle(self, msg_data: dict) -> str | None:
        """
        处理一条收到的消息

        Returns:
            回复文本，或 None（不回复）
        """
        msg_type = msg_data.get("msg_type", "")

        # 只处理文本消息
        if msg_type != "text":
            return None

        user_id = msg_data.get("from_user_name", "")
        content = msg_data.get("content", "").strip()

        if not user_id or not content:
            return None

        logger.info(f"收到消息: {content[:50]}...")

        # === 1. 彩蛋匹配（优先级最高）===
        egg_reply = self._match_easter_egg(content)
        if egg_reply:
            logger.info(f"🎯 触发彩蛋: {content[:20]}... → {egg_reply[:30]}...")
            self._update_memory(user_id, "user", content)
            self.context_mgr.add_message(user_id, "assistant", egg_reply)
            return egg_reply

        # === 2. AI 回复 ===
        try:
            system_prompt = self.prompt_builder.get_prompt()
            memory_ctx = self.long_term_memory.to_context_string(user_id)
            if memory_ctx:
                system_prompt += f"\n\n{memory_ctx}"

            messages = self.context_mgr.get_context(user_id)
            messages.append({"role": "user", "content": content})

            reply = self.deepseek.chat_with_retry(
                messages,
                system_prompt=system_prompt,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )

            if not reply or not reply.strip():
                return None

            reply = self._post_process(reply)
            if not reply:
                return None

            # 更新记忆
            self._update_memory(user_id, "user", content)
            self.context_mgr.add_message(user_id, "assistant", reply)
            self.long_term_memory.log_conversation(user_id, "assistant", reply)

            logger.info(f"AI 回复: {reply[:50]}...")
            return reply

        except Exception as e:
            logger.error(f"AI 生成回复失败: {e}")
            return None

    def _match_easter_egg(self, content: str) -> str | None:
        """匹配彩蛋，返回预设回复（或 None）"""
        for egg in self.easter_eggs:
            trigger = egg.get("trigger", "")
            mode = egg.get("mode", "contains")
            reply_str = egg.get("reply", "")

            if not trigger or not reply_str:
                continue

            matched = False
            if mode == "exact":
                matched = (content == trigger)
            elif mode == "contains":
                matched = (trigger in content)
            elif mode == "regex":
                matched = bool(re.search(trigger, content))
            elif mode == "starts":
                matched = content.startswith(trigger)

            if matched:
                # 支持多个回复随机选一个（用 | 分隔）
                replies = [r.strip() for r in reply_str.split("|") if r.strip()]
                return random.choice(replies) if replies else None

        return None

    def _post_process(self, reply: str) -> str:
        """回复后处理：过滤暴露 AI 身份的表述"""
        forbidden = [
            "作为AI", "作为人工智能", "我是一个AI", "我是AI",
            "机器人", "语言模型", "AI助手", "人工智能",
            "我不能", "我无法", "根据我的训练",
            "作为语言模型", "DeepSeek", "OpenAI",
        ]

        for word in forbidden:
            if word in reply:
                logger.warning(f"回复包含禁止词: '{word}'，已丢弃")
                return ""

        # 去掉可能的前缀
        for prefix in ["我回复：", "回复：", "我说："]:
            if reply.startswith(prefix):
                reply = reply[len(prefix):]

        reply = reply.strip()

        # 太长的消息截断
        if len(reply) > 150:
            reply = reply[:150]
            last_punct = max(reply.rfind("。"), reply.rfind("！"), reply.rfind("？"))
            if last_punct > 50:
                reply = reply[:last_punct + 1]

        return reply if len(reply) >= 1 else ""

    def _update_memory(self, user_id: str, role: str, content: str):
        """更新短期记忆 + 长期记忆日志"""
        self.context_mgr.add_message(user_id, role, content)
        self.long_term_memory.log_conversation(user_id, role, content)
