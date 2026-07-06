"""
对话结构化模块
将清洗后的消息列表组织成"对话轮次"（turn-based conversation）
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from loguru import logger


class ConversationStructured:
    """将原始消息列表结构化为对话轮次"""

    # 同一轮对话的最大时间间隔（分钟）
    # 如果两条消息之间超过此间隔，视为新的一轮对话
    TURN_GAP_MINUTES = 30

    def __init__(self, input_path: str, output_path: str = None,
                 turn_gap_minutes: int = 30):
        """
        Args:
            input_path:      清洗后的 JSON 文件路径
            output_path:     输出路径（默认同目录加 _structured 后缀）
            turn_gap_minutes: 同一轮对话的最大时间间隔（分钟）
        """
        self.input_path = Path(input_path)
        if not self.input_path.exists():
            raise FileNotFoundError(f"输入文件不存在: {input_path}")

        if output_path:
            self.output_path = Path(output_path)
        else:
            stem = self.input_path.stem
            # 去掉 _cleaned 后缀
            if stem.endswith("_cleaned"):
                stem = stem[:-len("_cleaned")]
            self.output_path = self.input_path.parent / f"{stem}_conversations.json"

        self.turn_gap = turn_gap_minutes or self.TURN_GAP_MINUTES

    def structure(self) -> list[dict]:
        """
        将消息列表组织成对话轮次

        Returns:
            [
                {
                    "conversation_id": "conv_001",
                    "start_time": "2025-06-01 18:30",
                    "messages": [
                        {"role": "me", "content": "...", "time": "..."},
                        {"role": "friend", "content": "...", "time": "..."},
                    ]
                },
                ...
            ]
        """
        logger.info(f"开始对话结构化: {self.input_path}")

        # 1. 加载消息
        messages = self._load_messages()
        logger.info(f"加载消息: {len(messages)} 条")

        # 2. 识别发送者角色（谁是我，谁是朋友）
        sender_map = self._identify_roles(messages)

        # 3. 按时间分组为对话轮次
        conversations = self._group_into_turns(messages, sender_map)
        logger.info(f"生成 {len(conversations)} 个对话轮次")

        # 4. 构造训练格式
        training_data = self._build_training_format(conversations)

        # 5. 保存
        self._save(conversations, training_data)
        logger.info(f"对话结构化完成 -> {self.output_path}")

        return conversations

    def _load_messages(self) -> list[dict]:
        """加载消息"""
        with open(self.input_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("messages", data) if isinstance(data, dict) else data

    def _identify_roles(self, messages: list[dict]) -> dict:
        """
        识别每个发送者的角色：我（自己）还是朋友
        启发式规则：消息最多的一方通常是"我"
        """
        from collections import Counter

        sender_counts = Counter()
        for msg in messages:
            sender = self._get_sender(msg)
            sender_counts[sender] += 1

        # 假设发送消息最多的那个是"我"（自己和朋友的聊天中，自己通常发更多）
        # 如果发现不准确，可以通过配置或环境变量指定
        top_senders = sender_counts.most_common(2)

        if len(top_senders) == 0:
            logger.warning("未找到任何消息")
            return {}

        if len(top_senders) == 1:
            return {top_senders[0][0]: "me"}

        # 允许用户通过环境变量指定自己的名字
        import os
        my_name = os.getenv("MY_NAME", None)

        role_map = {}
        for sender, count in top_senders:
            if my_name and my_name in sender:
                role_map[sender] = "me"
            else:
                # 默认：消息最多的 = 我
                if sender == top_senders[0][0]:
                    role_map[sender] = "me"
                else:
                    role_map[sender] = "friend"

        logger.info(f"角色识别: 我={top_senders[0][0]} ({top_senders[0][1]}条), "
                     f"朋友={top_senders[1][0] if len(top_senders) > 1 else '?'}"
                     f" ({top_senders[1][1] if len(top_senders) > 1 else '?'}条)")

        return role_map

    def _group_into_turns(self, messages: list[dict],
                          role_map: dict) -> list[dict]:
        """按时间间隔将消息分组为对话轮次"""
        conversations = []
        current_conv = []
        last_time = None
        conv_idx = 0

        for msg in messages:
            # 获取时间
            time_str = msg.get("time", msg.get("Time", ""))
            try:
                current_time = datetime.fromisoformat(time_str)
            except (ValueError, TypeError):
                # 无法解析时间，尝试常见格式
                current_time = self._parse_time(time_str)

            # 判断是否需要开启新的对话轮次
            if last_time and current_time:
                gap = (current_time - last_time).total_seconds() / 60
                if gap > self.turn_gap and current_conv:
                    # 保存当前轮次，开启新一轮
                    conv_idx += 1
                    conversations.append(self._build_conv(conv_idx, current_conv))
                    current_conv = []

            # 获取角色
            sender = self._get_sender(msg)
            role = role_map.get(sender, "unknown")
            content = msg.get("content", msg.get("Content", ""))

            current_conv.append({
                "role": role,
                "content": str(content),
                "time": time_str,
                "sender": sender,
            })

            if current_time:
                last_time = current_time

        # 最后一个轮次
        if current_conv:
            conv_idx += 1
            conversations.append(self._build_conv(conv_idx, current_conv))

        return conversations

    def _build_conv(self, idx: int, messages: list[dict]) -> dict:
        """构造一个对话轮次"""
        return {
            "conversation_id": f"conv_{idx:04d}",
            "start_time": messages[0]["time"] if messages else "",
            "end_time": messages[-1]["time"] if messages else "",
            "message_count": len(messages),
            "messages": messages,
        }

    def _build_training_format(self, conversations: list[dict]) -> list[dict]:
        """
        将对话轮次转换为 DeepSeek 训练格式
        [{"messages": [{"role": "system", "content": "..."},
                        {"role": "user", "content": "..."},
                        {"role": "assistant", "content": "..."}]}]
        """
        training_data = []

        for conv in conversations:
            msgs = conv["messages"]

            # 过滤掉未知角色的消息
            known_msgs = [m for m in msgs if m["role"] in ("me", "friend")]

            if len(known_msgs) < 2:
                continue

            # 把 "me" -> "assistant", "friend" -> "user"
            formatted = []
            for m in known_msgs:
                if m["role"] == "me":
                    formatted.append({"role": "assistant", "content": m["content"]})
                elif m["role"] == "friend":
                    formatted.append({"role": "user", "content": m["content"]})

            if formatted:
                training_data.append({"messages": formatted})

        return training_data

    def _save(self, conversations: list[dict], training_data: list[dict]):
        """保存结构化结果"""
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

        output = {
            "total_conversations": len(conversations),
            "total_messages": sum(c["message_count"] for c in conversations),
            "conversations": conversations,
            "training_format": training_data,
        }

        with open(self.output_path, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

        # 同时保存一份纯训练数据的文件
        training_path = self.output_path.parent / f"{self.output_path.stem}_training.jsonl"
        with open(training_path, "w", encoding="utf-8") as f:
            for item in training_data:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        logger.info(f"训练数据已保存: {training_path}")

    @staticmethod
    def _get_sender(msg: dict) -> str:
        """从消息中提取发送者"""
        return msg.get("sender", msg.get("Sender",
               msg.get("talker", msg.get("Talker", "unknown"))))

    @staticmethod
    def _parse_time(time_str: str) -> datetime | None:
        """尝试多种时间格式解析"""
        formats = [
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(str(time_str)[:19], fmt)
            except (ValueError, TypeError):
                continue
        return None
