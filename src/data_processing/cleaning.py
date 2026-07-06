"""
数据清洗模块
处理从微信导出的原始聊天记录中的脏数据
"""

import re
import json
from datetime import datetime
from pathlib import Path
from loguru import logger


class MessageCleaner:
    """聊天记录清洗器"""

    # 需要过滤的系统消息/非内容消息
    SYSTEM_PATTERNS = [
        r"你撤回了一条消息",
        r"对方撤回了一条消息",
        r"对方正在输入",
        r"你拍了拍",
        r"开启了好友验证",
        r"以上是打招呼的内容",
        r"添加好友",
        r"通过好友验证",
        r"发来红包",
        r"发来一条转账",
        r"发起语音通话",
        r"发起视频通话",
        r"语音通话已结束",
        r"视频通话已结束",
        r"语音通话时长",
        r"视频通话时长",
        r"对方已拒绝",
        r"对方已取消",
        r"对方忙线中",
        r"切换为语音",
        r"群聊的邀请",
        r"邀请你加入群聊",
        r"你被.*移出群聊",
        r"修改群名为",
        r"修改了群公告",
    ]

    def __init__(self, input_path: str, output_path: str = None):
        """
        Args:
            input_path:  原始导出的 JSON 文件路径
            output_path: 清洗后的输出路径（默认同目录加 _cleaned 后缀）
        """
        self.input_path = Path(input_path)
        if not self.input_path.exists():
            raise FileNotFoundError(f"输入文件不存在: {input_path}")

        if output_path:
            self.output_path = Path(output_path)
        else:
            stem = self.input_path.stem
            self.output_path = self.input_path.parent / f"{stem}_cleaned.json"

    def clean(self) -> list[dict]:
        """
        执行清洗，返回清洗后的消息列表

        Returns:
            [{"sender": "...", "time": "...", "content": "...", "type": "text"}, ...]
        """
        logger.info(f"开始清洗聊天记录: {self.input_path}")

        # 1. 加载原始数据
        raw_messages = self._load()
        logger.info(f"原始消息数: {len(raw_messages)}")

        # 2. 过滤系统消息
        filtered = self._filter_system_messages(raw_messages)
        logger.info(f"过滤系统消息后: {len(filtered)} (移除 {len(raw_messages) - len(filtered)} 条)")

        # 3. 去重
        deduped = self._deduplicate(filtered)
        logger.info(f"去重后: {len(deduped)} (移除 {len(filtered) - len(deduped)} 条)")

        # 4. 过滤纯媒体消息（无文字部分）
        text_messages = self._filter_media_only(deduped)
        logger.info(f"文字消息: {len(text_messages)} (移除 {len(deduped) - len(text_messages)} 条纯媒体)")

        # 5. 标准化时间格式
        standardized = self._normalize_time(text_messages)

        # 6. 保存
        self._save(standardized)
        logger.info(f"清洗完成，最终 {len(standardized)} 条消息 -> {self.output_path}")

        return standardized

    def _load(self) -> list[dict]:
        """加载原始数据"""
        with open(self.input_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 兼容不同格式：可能是列表，也可能是 { "messages": [...] }
        if isinstance(data, dict):
            messages = data.get("messages", data.get("data", []))
        else:
            messages = data

        return messages

    def _filter_system_messages(self, messages: list[dict]) -> list[dict]:
        """过滤系统消息/非内容消息"""
        filtered = []
        for msg in messages:
            content = msg.get("content", msg.get("Content", ""))
            msg_type = msg.get("type", msg.get("Type", "text"))

            # 跳过非文本类型（但保留带有文字说明的图片描述）
            if isinstance(msg_type, int):
                if msg_type != 1:  # 微信导出中 type=1 通常是文本
                    continue

            # 系统消息
            is_system = False
            for pattern in self.SYSTEM_PATTERNS:
                if re.search(pattern, str(content)):
                    is_system = True
                    break

            if is_system:
                continue

            # 空消息
            if not content or not str(content).strip():
                continue

            filtered.append(msg)

        return filtered

    def _deduplicate(self, messages: list[dict]) -> list[dict]:
        """去重：按 (发送者, 时间, 内容前20字) 去重"""
        seen = set()
        deduped = []
        for msg in messages:
            sender = msg.get("sender", msg.get("Sender", msg.get("talker", "")))
            time_str = msg.get("time", msg.get("Time", msg.get("CreateTime", "")))
            content = str(msg.get("content", msg.get("Content", "")))[:20]

            key = (sender, time_str, content)
            if key not in seen:
                seen.add(key)
                deduped.append(msg)

        return deduped

    def _filter_media_only(self, messages: list[dict]) -> list[dict]:
        """过滤纯媒体消息（没有文字内容的图片/视频/语音等）"""
        text_messages = []
        for msg in messages:
            content = str(msg.get("content", msg.get("Content", ""))).strip()
            msg_type = msg.get("type", msg.get("Type", ""))

            # 保留有文字内容的消息
            if content:
                # 处理常见的模板内容："[图片]"、"[视频]"、"[语音]"等
                media_placeholders = [
                    "[图片]", "[视频]", "[语音]", "[文件]", "[链接]",
                    "[Photo]", "[Video]", "[Voice]", "[File]",
                    "[表情]", "[动画表情]", "[小程序]",
                ]
                # 如果内容只是媒体占位符，跳过
                if content in media_placeholders or content.strip("[]") in [
                    "图片", "视频", "语音", "文件", "表情", "Photo", "Video", "Voice"
                ]:
                    # 但如果消息中有 description 字段，可能有文字说明
                    desc = msg.get("description", msg.get("Description", ""))
                    if not desc:
                        continue

            text_messages.append(msg)

        return text_messages

    def _normalize_time(self, messages: list[dict]) -> list[dict]:
        """标准化时间格式为 ISO 8601"""
        for msg in messages:
            raw_time = msg.get("time", msg.get("Time", msg.get("CreateTime", "")))
            if not raw_time:
                continue

            # 统一写到 time 字段
            if isinstance(raw_time, (int, float)):
                # Unix 时间戳（秒或毫秒）
                if raw_time > 1e12:
                    raw_time = raw_time / 1000
                msg["time"] = datetime.fromtimestamp(raw_time).isoformat()
            elif isinstance(raw_time, str):
                msg["time"] = raw_time
                # 尝试常见格式转换
                # 2025-06-01 18:30:00 / 2025/06/01 18:30 / 2025年6月1日 18:30
                formats = [
                    "%Y-%m-%d %H:%M:%S",
                    "%Y/%m/%d %H:%M:%S",
                    "%Y-%m-%d %H:%M",
                    "%Y/%m/%d %H:%M",
                    "%Y年%m月%d日 %H:%M:%S",
                    "%Y年%m月%d日 %H:%M",
                ]
                for fmt in formats:
                    try:
                        dt = datetime.strptime(raw_time, fmt)
                        msg["time"] = dt.isoformat()
                        break
                    except ValueError:
                        continue

        return messages

    def _save(self, messages: list[dict]):
        """保存清洗结果"""
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.output_path, "w", encoding="utf-8") as f:
            json.dump(
                {"total": len(messages), "messages": messages},
                f,
                ensure_ascii=False,
                indent=2,
            )

    # ---- 静态工具方法 ----

    @staticmethod
    def quick_stats(file_path: str) -> dict:
        """快速统计聊天记录的基本信息"""
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        messages = data.get("messages", data) if isinstance(data, dict) else data

        me_count = 0
        friend_count = 0
        senders = set()
        total_text_chars = 0

        for msg in messages:
            sender = msg.get("sender", msg.get("Sender", msg.get("talker", "")))
            senders.add(sender)

            # 简单判断：第一个出现多次的发送者通常是"我"
            content = str(msg.get("content", msg.get("Content", "")))
            total_text_chars += len(content)

        return {
            "total_messages": len(messages),
            "unique_senders": len(senders),
            "total_chars": total_text_chars,
            "avg_msg_length": round(total_text_chars / max(len(messages), 1), 1),
            "senders": list(senders),
        }
