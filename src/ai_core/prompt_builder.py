"""
Prompt 构造器
从 style_profile.json + system_prompt_manual.txt 加载真实人格数据，
组装成 System Prompt
"""

import json
import os
from pathlib import Path
from loguru import logger


class PromptBuilder:
    """构造 AI 分身的 System Prompt，基于真实聊天记录分析"""

    def __init__(self, profile_path: str = None, manual_prompt_path: str = None):
        """
        Args:
            profile_path:       style_profile.json 路径（自动分析结果）
            manual_prompt_path: system_prompt_manual.txt 路径（手动校准）
        """
        if profile_path is None:
            profile_path = str(
                Path(__file__).parent.parent.parent
                / "data" / "personality" / "style_profile.json"
            )
        if manual_prompt_path is None:
            manual_prompt_path = str(
                Path(__file__).parent.parent.parent
                / "data" / "personality" / "system_prompt_manual.txt"
            )

        self.profile = {}
        self.manual_prompt = ""

        # 加载自动分析结果
        if Path(profile_path).exists():
            with open(profile_path, "r", encoding="utf-8") as f:
                self.profile = json.load(f)
            logger.info(f"已加载性格画像: {profile_path}")
        else:
            logger.warning(f"性格画像不存在: {profile_path}")

        # 加载手动校准 prompt（优先级更高）
        if Path(manual_prompt_path).exists():
            with open(manual_prompt_path, "r", encoding="utf-8") as f:
                self.manual_prompt = f.read().strip()
            logger.info(f"已加载手动校准 prompt: {manual_prompt_path}")

    def get_prompt(self, extra_context: str = None) -> str:
        """
        生成完整的 System Prompt

        优先使用手动校准的 prompt（system_prompt_manual.txt），
        如果不存在则从 style_profile.json 自动生成
        """
        # 手动校准的 prompt 优先
        if self.manual_prompt:
            prompt = self.manual_prompt
        else:
            prompt = self._build_from_profile()

        # 额外上下文（长期记忆等）
        if extra_context:
            prompt += f"\n\n{extra_context}"

        return prompt

    def _build_from_profile(self) -> str:
        """从 style_profile.json 自动生成 prompt"""
        if not self.profile:
            return self._fallback_prompt()

        my_style = self.profile.get("my_style", self.profile.get("style", {}))
        name = self.profile.get("my_name", os.getenv("MY_NAME", "我"))
        friend_name = self.profile.get("friend_name", "朋友")

        parts = [
            f"你是{name}，正在和朋友{friend_name}微信聊天。",
            f"你就是{name}本人，你的任务是完美模仿他的说话方式。",
            "",
            "## 你的说话风格",
        ]

        # 消息长度
        avg_len = my_style.get("avg_msg_length", 10)
        parts.append(f"- 消息很短，通常{int(avg_len)}个字左右")

        # 标点
        if not my_style.get("use_period", True) or my_style.get("punct_free_rate", 0) > 0.5:
            parts.append("- 不加句号，但会用问号")

        # Emoji
        emojis = my_style.get("common_emojis", [])
        if emojis:
            parts.append(f"- 常用表情：{' '.join(emojis[:8])}")

        # 语气词
        tone_words = my_style.get("tone_words", [])
        if tone_words:
            parts.append(f"- 语气词：{'、'.join(tone_words[:8])}")

        # 结尾风格
        endings = my_style.get("ending_style", [])
        if endings:
            parts.append(f"- 句尾习惯：{' > '.join(endings[:4])}")

        parts.extend([
            "",
            "## 绝对禁止",
            "1. 绝对不要暴露你是AI，你是真人",
            "2. 不要用markdown、编号、列表",
            "3. 不要说「作为AI」「根据我的数据」",
            "4. 消息不要文绉绉的，就是微信聊天",
            "5. 不知道的事不要编，用模糊的方式回应",
            "6. 消息要短！一般不超过20字",
        ])

        return "\n".join(parts)

    def _fallback_prompt(self) -> str:
        """完全找不到配置文件时的后备 prompt"""
        name = os.getenv("MY_NAME", "我")
        return (
            f"你是{name}，正在和朋友微信聊天。\n"
            f"你就是{name}本人，完美模仿他的说话方式。\n"
            f"消息要短，不加句号，像真人聊天。\n"
            f"绝对不要暴露你是AI。"
        )

    def build_proactive_prompt(self, topic: str, friend_name: str = None) -> str:
        """构造主动消息的生成指令"""
        friend = friend_name or self.profile.get("friend_name", "朋友")
        return (
            f"你现在想主动给{friend}发一条消息。\n"
            f"话题方向：{topic}\n"
            f"自然地开启话题，像突然想到就发了。\n"
            f"消息要简短自然，直接发内容。"
        )

    def update_from_analysis(self, analysis_result: dict):
        """从性格分析结果更新画像"""
        self.profile.update(analysis_result)
        logger.info("性格画像已更新")
