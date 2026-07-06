"""
主动消息调度器
基于 APScheduler + 随机间隔，在活跃时段内自然随机地主动发消息

调度逻辑：
  - 每 5 分钟检查一次（含随机抖动）
  - 每次检查有概率触发发送（真正随机，不固定间隔）
  - 硬约束：每日上限、勿扰时段、活跃时段、最小间隔 30 分钟
  - 概率动态调整：下午/晚上如果配额剩余多，概率升高
"""

import os
import random
from datetime import datetime, date
from loguru import logger
from apscheduler.schedulers.background import BackgroundScheduler


class ProactiveScheduler:
    """主动消息调度器 —— 随机间隔 + 话题池 + 勿扰判断"""

    def __init__(self, config: dict, deepseek_client, prompt_builder,
                 context_manager, long_term_memory, message_sender):
        """
        Args:
            config:              完整的 config.yaml 配置字典
            deepseek_client:     DeepSeekClient 实例
            prompt_builder:      PromptBuilder 实例
            context_manager:     ContextManager 实例
            long_term_memory:    LongTermMemory 实例
            message_sender:      WeComSender 实例
        """
        proactive_cfg = config.get("proactive", {})

        self.enabled = proactive_cfg.get("enabled", True)
        self.max_per_day = proactive_cfg.get("max_per_day", 10)
        self.quiet_start = proactive_cfg.get("quiet_start", 23.5)   # 23:30
        self.quiet_end = proactive_cfg.get("quiet_end", 7)           # 7:00
        self.active_hours = proactive_cfg.get("active_hours",
                                              [7, 8, 9, 11, 12, 14, 15, 17, 18, 20, 21, 22])
        self.topic_pool = proactive_cfg.get("topic_pool", ["问候一下对方"])

        self.deepseek = deepseek_client
        self.prompt_builder = prompt_builder
        self.context_mgr = context_manager
        self.long_term_memory = long_term_memory
        self.sender = message_sender

        # 从环境变量读取目标好友
        self.friend_user_id = os.getenv("FRIEND_USER_ID", "")

        # AI 参数
        ai_cfg = config.get("ai", {})
        self.model = ai_cfg.get("model", "deepseek-chat")
        self.temperature = ai_cfg.get("temperature", 0.8)
        self.max_tokens = ai_cfg.get("max_tokens", 200)

        # 当天状态
        self._today_date = date.today()
        self._sent_today = 0
        self._last_sent_at: datetime | None = None

        self.scheduler = BackgroundScheduler()

        logger.info(
            f"ProactiveScheduler 初始化: max={self.max_per_day}/天, "
            f"勿扰={self.quiet_start}-{self.quiet_end}, "
            f"活跃时段={self.active_hours}"
        )

    # ---- 公共方法 ----

    def start(self):
        """启动调度器"""
        if not self.enabled:
            logger.info("主动消息已禁用，跳过启动")
            return

        if not self.friend_user_id:
            logger.warning("FRIEND_USER_ID 未设置，主动消息不会发送")

        # 每 5 分钟检查一次，jitter 60 秒让间隔自然波动
        self.scheduler.add_job(
            self._check_and_send,
            "interval",
            minutes=5,
            jitter=60,
            id="proactive_tick",
        )

        # 每天 0:01 重置计数器
        self.scheduler.add_job(
            self._reset_daily,
            "cron",
            hour=0,
            minute=1,
            id="proactive_reset",
        )

        self.scheduler.start()
        logger.info("主动消息调度器已启动（每 ~5min 检查一次）")

    def stop(self):
        """停止调度器"""
        self.scheduler.shutdown(wait=False)
        logger.info("主动消息调度器已停止")

    def send_one_now(self, topic: str = None) -> bool:
        """手动触发一条主动消息（供调试/测试）"""
        if topic is None:
            topic = random.choice(self.topic_pool)
        return self._generate_and_send(topic)

    # ---- 内部方法 ----

    def _check_and_send(self):
        """定时检查：根据概率决定是否发送一条主动消息"""
        # 检查是否跨天
        if date.today() != self._today_date:
            self._reset_daily()

        # 硬约束
        if self._sent_today >= self.max_per_day:
            return
        if self._in_quiet_hours():
            return
        if datetime.now().hour not in self.active_hours:
            return
        if not self.friend_user_id:
            return

        # 距上次发送至少 30 分钟
        if self._last_sent_at:
            gap_min = (datetime.now() - self._last_sent_at).total_seconds() / 60
            if gap_min < 30:
                return

        # ---- 概率决策：模拟"想到了就发"的随机感 ----
        # 基础概率 ~8%（每 5 分钟一次，平均约 1 小时发一条）
        prob = 0.08

        # 如果下午/晚上配额剩很多，提高概率
        remaining_slots = self.max_per_day - self._sent_today
        remaining_hours = self._count_remaining_active_hours()
        if remaining_hours > 0:
            # 理想频率 = 剩余配额 / 剩余小时
            ideal_per_hour = remaining_slots / remaining_hours
            prob = min(0.25, ideal_per_hour / 12)  # 12 = 每小时最多检查次数

        # 确保概率在 3%~25% 之间
        prob = max(0.03, min(0.25, prob))

        if random.random() > prob:
            return  # 这次不发送

        # 发送
        topic = random.choice(self.topic_pool)
        self._generate_and_send(topic)

    def _generate_and_send(self, topic: str) -> bool:
        """
        用 DeepSeek 生成一条主动消息并发送

        Args:
            topic: 话题方向（如 "关心对方：问问今天过得怎么样"）

        Returns:
            是否成功发送
        """
        user_id = self.friend_user_id
        if not user_id:
            logger.error("FRIEND_USER_ID 未设置")
            return False

        try:
            # 组装 System Prompt（人设 + 长期记忆）
            system_prompt = self.prompt_builder.get_prompt()
            memory_ctx = self.long_term_memory.to_context_string(user_id)
            if memory_ctx:
                system_prompt += f"\n\n{memory_ctx}"

            # 最近对话上下文
            messages = self.context_mgr.get_context(user_id)

            # 追加主动消息指令
            instruction = (
                f"[主动发起话题]\n"
                f"话题方向：{topic}\n"
                f"你现在想主动给朋友发一条消息。参考上面的聊天记录，"
                f"自然地开启这个话题，不要生硬，就像突然想到什么就发了。"
                f"消息要简短自然，像真人微信聊天。直接发消息，不要加引号。"
            )
            messages.append({"role": "user", "content": instruction})

            # 调用 AI 生成
            reply = self.deepseek.chat_with_retry(
                messages,
                system_prompt=system_prompt,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )

            if not reply or not reply.strip():
                logger.warning("AI 为主动消息返回了空内容")
                return False

            reply = reply.strip()

            # 发送
            ok = self.sender.send_text(user_id, reply)
            if not ok:
                return False

            # 更新状态
            self._sent_today += 1
            self._last_sent_at = datetime.now()

            # 更新上下文和记忆
            self.context_mgr.add_message(user_id, "assistant", reply)
            self.long_term_memory.log_conversation(user_id, "assistant", reply)

            logger.info(
                f"✅ 主动消息已发送 ({self._sent_today}/{self.max_per_day}): "
                f"{reply[:50]}..."
            )
            return True

        except Exception as e:
            logger.error(f"生成/发送主动消息失败: {e}")
            return False

    # ---- 辅助判断 ----

    def _in_quiet_hours(self) -> bool:
        """当前是否在勿扰时段"""
        now = datetime.now()
        hour = now.hour + now.minute / 60.0
        if self.quiet_start > self.quiet_end:
            # 跨夜：23.5 ~ 7
            return hour >= self.quiet_start or hour < self.quiet_end
        else:
            return self.quiet_start <= hour < self.quiet_end

    def _count_remaining_active_hours(self) -> int:
        """今天还剩几个活跃小时"""
        now = datetime.now()
        return sum(1 for h in self.active_hours if h > now.hour)

    def _reset_daily(self):
        """跨天重置计数"""
        self._today_date = date.today()
        self._sent_today = 0
        self._last_sent_at = None
        logger.info("📅 新的一天，主动消息计数已重置")
